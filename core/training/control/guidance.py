"""Distil collision-aware local manoeuvres for the offline flight simulator."""

import argparse
import json
from pathlib import Path

import torch
from torch import nn


def examples(n, device):
    """A 25-beam scanner sees a mixture of static and moving cylinders.

    The target uses the future obstacle positions, which are hidden from the
    student. Camera features simulate uncertain boundary support and centring.
    """
    a = torch.arange(-12, 13, device=device) * 0.105
    ux, uy = a.sin(), a.cos()
    r = torch.rand(9, n, 7, 1, device=device)
    x = (r[0] - 0.5) * 30
    y = r[1] * 31 + 2
    radius = 0.4 + r[2] * 3
    y = torch.maximum(y, radius + 1)
    vx = (r[3] - 0.5) * (r[4] < 0.25) * 6
    speed = 10 * r[5, :, 0]
    vy = (r[6] - 0.5) * (r[4] < 0.25) * 7 - speed[:, None]

    def scan(t):
        px, py = x + vx * t, y + vy * t
        project = px * ux + py * uy
        disc = radius.square() - (px * uy - py * ux).square()
        d = (project - disc.clamp_min(0).sqrt()).clamp(0.5, 32)
        return torch.where((disc > 0) & (project > 0), d, 32).amin(1)

    def bands(d):
        return d.reshape(n, 5, 5).amin(2)

    now = (scan(0) * 2).ceil() / 2
    prev = (scan(-0.2) * 2).ceil() / 2
    risk = bands(torch.minimum(now, scan(0.42) + speed * 0.22))
    horizon = (4 + speed * 1.6).clamp_min(8)
    ranges = (bands(now) / horizon).clamp_max(1)
    closing = ((bands(prev)[:, 2:3] - bands(now)[:, 2:3]) / 2).clamp(0, 1)
    closing *= (r[8, :, 0] > 0.15)
    heading = r[7, :, 0] * 2 - 1
    support = r[8, :, 1] * (r[8, :, 2] > 0.35)
    balance = (r[8, :, 3] * 2 - 1) * support
    inputs = torch.cat([ranges, heading, speed / 10, closing, support, balance], 1)
    free = (risk / horizon).clamp_max(1)
    left, right = free[:, :2].mean(1, keepdim=True), free[:, 3:].mean(1, keepdim=True)
    front = free[:, 2:3]
    steer = (right - left) * (1 - front) - balance * 0.19 * (1 - front)
    move = front * (1 - 0.24 * support * (1 - front)) - 0.12 * closing
    throttle = (0.24 + 0.82 * move - 0.15 * heading.abs()).clamp(0.24, 1)
    target = torch.cat([(steer + heading * 0.12).clamp(-1, 1), throttle], 1)
    return inputs, target


def quantize(model):
    weights = []
    with torch.no_grad():
        for layer in model:
            if isinstance(layer, nn.Linear):
                matrix = torch.cat([layer.weight, layer.bias[:, None]], dim=1)
                quant = (matrix * 4096).round().int()
                weights.append(quant.tolist())
                layer.weight.copy_(quant[:, :-1] / 4096)
                layer.bias.copy_(quant[:, -1] / 4096)
    return weights


def optics(sources: list[Path], output: Path, steps: int):
    """Learn three obstacle probabilities from 96x54 onboard RGB and simultaneous range.

    One JSON line per frame: [scene, station, retina(), distances, seasonal?].
    Use standard optics. Rows with scene index >= 5 are held out of both fits.
    Separate weather captures without a flag can follow the primary file.
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(905)
    captures = [[json.loads(line) for line in source.read_text(encoding="utf8").splitlines()]
                for source in sources]
    rows = [row for capture in captures for row in capture]
    if not rows or not all(len(row) in (4, 5) and len(row[2]) == 192 and len(row[3]) == 3
                            for row in rows):
        raise ValueError("Expected RGB cells and three measured distances per frame")
    if not any(row[0] >= 5 for row in rows) or not any(row[0] < 5 for row in rows):
        raise ValueError("Training and held-out scenes are both required")
    frame = torch.tensor([r[2] for r in rows], device=device).float().reshape(-1, 12, 16)
    x = torch.stack([frame[:, i:i+6] for i in (0, 3, 6)], 1).flatten(0, 1)
    x = (x / 128 - 1).flatten(1)
    depth = torch.tensor([r[3] for r in rows], device=device).flatten()
    if not ((frame >= 0) & (frame <= 255)).all() or not ((depth > 0) & depth.isfinite()).all():
        raise ValueError("Invalid pixel statistics or non-positive range")
    y = (depth < 12).float()
    test = torch.tensor([r[0] >= 5 for r in rows], device=device).repeat_interleave(3)
    train = (~test).nonzero().flatten()

    def fit(candidates, iterations, augment):
        torch.manual_seed(905)
        model = nn.Sequential(nn.Linear(96, 48), nn.Tanh(), nn.Linear(48, 16),
                              nn.Tanh(), nn.Linear(16, 1)).to(device)
        optimizer = torch.optim.AdamW(model.parameters(), lr=.003, weight_decay=.007)
        decay = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, iterations)
        for step in range(iterations):
            index = candidates[torch.randint(len(candidates), (256,), device=device)]
            batch = x[index].reshape(-1, 6, 16)
            if step % 2:
                batch = batch.flip(1)
            if augment:
                # Simulate a frame-wide exposure adjustment and small channel shifts.
                # Contrast scales with gain but never receives an RGB offset.
                gain = .91 + .18 * torch.rand((len(batch), 1, 1, 1), device=device)
                bias = torch.randn((len(batch), 1, 1, 4), device=device) * .035
                bias[..., 3] = 0
                patch = (batch.reshape(-1, 6, 4, 4) + 1) * gain - 1 + bias
                batch = patch.clamp(-1, 1).flatten(1) + .018 * torch.randn_like(x[index])
            else:
                batch = batch.flatten(1) + .023 * torch.randn_like(x[index])
            logits = model(batch).flatten()
            # Missed close returns are more costly than cautious slowdown.
            weight = 1 + .45 * y[index] if augment else None
            loss = nn.functional.binary_cross_entropy_with_logits(logits, y[index], weight=weight)
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            decay.step()
        weights = quantize(model)
        with torch.no_grad():
            raw = x[test]
            mirror = raw.reshape(-1, 6, 16).flip(1).flatten(1)
            probability = ((model(raw) + model(mirror)) * .5).flatten().sigmoid()
        return weights, probability

    # The first capture covers the standard lighting distribution. Keep a
    # calibrated branch alongside the weather-augmented close-range branch.
    standard = [j for j, row in enumerate(captures[0])
                if row[0] < 5 and (len(row) == 4 or not row[4])]
    daylight = (torch.tensor(standard, dtype=torch.long, device=device)[:, None] * 3
                + torch.arange(3, device=device)).flatten()
    if not len(daylight):
        raise ValueError("The first capture must include training scenes")
    plain, a = fit(daylight, max(1, steps * 2 // 3), False)
    adaptive, b = fit(train, steps, True)
    members = [plain, adaptive]
    with torch.no_grad():
        probability = (a + b) * .5
        truth = y[test]
        baseline = (truth - y[train].mean()).square().mean().item()
        score = (truth - probability).square().mean().item()
        positives = probability > .65
        precision = truth[positives].mean().item()
        recall = (truth * positives).sum().item() / truth.sum().item()
        print(device, "frames", len(rows), "holdout", len(truth)//3,
              "Brier", score, "baseline", baseline, "precision", precision, "recall", recall)
        if not (score < .8 * baseline and precision > .68 and recall > .4):
            raise ValueError("Visual proximity model failed scene holdout")
    output.write_text(json.dumps(members, separators=(",", ":")) + "\n", encoding="utf8")


def train(output: Path, steps: int):
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(912)
    val, expected = examples(8192, device)
    model = nn.Sequential(nn.Linear(10, 32), nn.Tanh(), nn.Linear(32, 16),
                          nn.Tanh(), nn.Linear(16, 2)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.004, weight_decay=0.001)
    decay = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps)
    for step in range(steps):
        if step % 16 == 0:
            x, y = examples(8192, device)
        i = step % 16 * 512
        loss = (model(x[i:i+512]) - y[i:i+512]).square().mean()
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        decay.step()
    weights = quantize(model)
    with torch.no_grad():
        mae = (model(val) - expected).abs().mean(0).tolist()
    print(device, steps * 512, "held-out MAE (steer, throttle)", mae)
    if not (mae[0] < 0.1 and mae[1] < 0.09):
        raise ValueError("Rejected guidance weights")
    output.write_text(json.dumps(weights, separators=(",", ":")) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--steps", type=int, default=8192)
    parser.add_argument("--optics", type=Path, nargs="+")
    args = parser.parse_args()
    if args.optics:
        optics(args.optics, args.output, args.steps)
    else:
        train(args.output, args.steps)
