"""Learn short missing returns from aerial scans. Local scene reconstruction only.

Train on whole flights. Reserve another recording for validation and a separate
site for testing. Never substitute inferred geometry for a flight sensor.
"""

import argparse
import json
from pathlib import Path

import numpy as np


def neighbourhood(depth, row, col, gap):
    """No target access. Wrap azimuth, but never wrap top and bottom rings."""
    if depth.ndim != 2 or depth.shape != (16, 1024) or gap not in (1, 2, 3):
        raise ValueError("Expected an OS1-16 scan and a short gap")
    row, col = np.asarray(row), np.asarray(col)
    dy = np.repeat([-1, 0, 1], 6)
    dx = np.tile(np.array([-2, -1, 0, 0, 1, 2]) + gap*np.array([-1]*3+[1]*3), 3)
    iy = row[:, None] + dy
    values = depth[iy.clip(0, 15), (col[:, None] + dx) % 1024].astype(np.float32)
    values[(iy < 0) | (iy > 15)] = 0
    # The nearest brackets on this ring must both be observed.
    keep = (values[:, 8] > 0) & (values[:, 9] > 0)
    values = values[keep] / 100
    base = values[:, 8:10].mean(1)
    features = np.column_stack((
        (values / base[:, None] - 1).clip(-1, 2),
        np.log1p(base) / 5, np.full(len(base), gap/3, np.float32),
    ))
    return keep, features, base


def examples(path, *, stride=1):
    rng = np.random.default_rng(441)
    rows = []
    with np.load(path, allow_pickle=False) as data:
        source = data["source"].item()
        for direction in ("horizontal", "vertical"):
            scans = data[direction + "_cm"]
            clocks = data[direction + "_ns"]
            if (len(clocks) != len(scans) or scans.dtype != np.uint16
                    or (np.diff(clocks) <= 0).any()):
                raise ValueError("Invalid range stream")
            for j, frame in enumerate(scans[::stride]):
                row, col = np.nonzero(frame)
                ids = rng.choice(len(row), min(512, len(row)), replace=False)
                row, col = row[ids], col[ids]
                keep, x, base = neighbourhood(frame, row, col, 1 + j % 3)
                rows.append(np.column_stack((x, base, frame[row[keep], col[keep]] / 100)))
    samples = np.concatenate(rows).astype(np.float32)
    if len(samples) < 10000 or not np.isfinite(samples).all():
        raise ValueError("Insufficient valid laser returns")
    print(path.stem, len(samples), "masked returns", flush=True)
    return source, samples


def predict(layers, x, base):
    """Decode compact weights without PyTorch. Units are metres."""
    for k, (layer, shape) in enumerate(zip(layers, [(64, 21), (32, 65), (1, 33)], strict=True)):
        w = np.asarray(layer)
        if w.dtype.kind != "i" or w.shape != shape or np.any(np.abs(w.astype(float)) > 2**22):
            raise ValueError("Unexpected depth model")
        w = w.astype(np.float32) / 4096
        x = x @ w[:, :-1].T + w[:, -1]
        if k != 2:
            x = np.tanh(x)
    return (base * (1 + x[:, 0])).clip(.4, 120)


def fill(depth, layers):
    """Only fill single holes bracketed by real returns. Preserve the input and mask."""
    row, col = np.where(depth == 0)
    keep, x, base = neighbourhood(depth, row, col, 1)
    mask = np.zeros_like(depth, dtype=bool)
    mask[row[keep], col[keep]] = True
    output = depth.astype(np.float32) / 100
    output[mask] = predict(layers, x, base)
    return output, mask


def train(fit, valid, test, output, steps):
    import torch
    from torch import nn

    if output.exists() or not 1 <= steps <= 250000:
        raise ValueError("Use a fresh output and a finite training schedule")
    if test.stem.split("_")[0] in {p.stem.split("_")[0] for p in [*fit, valid]}:
        raise ValueError("Keep an independent site for final evaluation")
    sources = set()
    device = "cuda" if torch.cuda.is_available() else "cpu"

    def load(path, stride):
        key, rows = examples(path, stride=stride)
        if key in sources:
            raise ValueError("Repeated flight")
        sources.add(key)
        return torch.as_tensor(rows, device=device)

    training = torch.cat([load(p, 1) for p in fit])
    validation = load(valid, 6)
    torch.manual_seed(733)
    model = nn.Sequential(nn.Linear(20, 64), nn.Tanh(), nn.Linear(64, 32), nn.Tanh(),
                          nn.Linear(32, 1)).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=.002)
    decay = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.00005)
    best, chosen = float("inf"), None

    def residual(batch):
        value = model(batch[:, :20]).flatten()
        return value * batch[:, 20] + batch[:, 20] - batch[:, 21]

    for i in range(steps):
        batch = training[torch.randint(len(training), (2048,), device=device)]
        loss = (residual(batch) / batch[:, 20].sqrt()).abs().mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        decay.step()
        if (i+1) % 1024 == 0 or i+1 == steps:
            with torch.no_grad():
                score = residual(validation).abs().mean().item()
                if score < best:
                    best = score
                    chosen = [torch.cat([m.weight, m.bias[:, None]], 1).mul(4096).round().int()
                              .tolist() for m in model if isinstance(m, nn.Linear)]
    if chosen is None:
        raise ValueError("Invalid range fit")
    origins = sorted(sources)
    held = load(test, 2).cpu().numpy()
    predicted = predict(chosen, held[:, :20], held[:, 20])
    target = held[:, 21]
    for gap in (1, 2, 3):
        subset = np.isclose(held[:, 19], gap / 3)
        old, fitted = [np.abs(x[subset] - target[subset]) for x in (held[:, 20], predicted)]
        print("gap", gap, "baseline/model MAE", old.mean(), fitted.mean(),
              "within 25 cm", (old < .25).mean(), (fitted < .25).mean())
        if not (fitted.mean() < old.mean() and (fitted < .25).mean() >= (old < .25).mean()):
            raise ValueError("No gain over linear interpolation on unseen site")
    with output.open("x", encoding="utf8") as f:
        json.dump(dict(layers=chosen, sources=origins, steps=steps, use="local research"),
                  f, separators=(",", ":"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fit", type=Path, nargs="+", required=True)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=65536)
    args = parser.parse_args()
    train(args.fit, args.validation, args.test, args.output, args.steps)
