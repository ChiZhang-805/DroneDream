"""Fit small browser policies with the same inputs as the flight worker."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from training.control.guidance import quantize
from training.learn import Route, Spatial, continue_blocks, identity


def matches(files):
    """Keep every perturbation of a physical sweep in the same split."""
    seen = set()
    groups = [[], [], []]
    for path in files:
        with path.open(encoding="utf8") as stream:
            for line in stream:
                key, rows = json.loads(line)
                if key in seen or not rows:
                    raise ValueError("Repeated flight or empty scan")
                seen.add(key)
                bucket = key // 10 % 10
                groups[2 if bucket == 0 else 1 if bucket == 1 else 0].extend(rows)
    result = []
    for group in groups:
        data = np.asarray(group, dtype=np.float32)
        if (data.ndim != 2 or data.shape[1] != 11 or not np.isfinite(data).all()
                or not np.isin(data[:, -1], [0, 1]).all()):
            raise ValueError("Invalid registration examples")
        result.append((data[:, :-1], data[:, -1:]))
    return result


def phrases(tokens, count):
    """Order-preserving four-part bag, exactly mirrored in the offline client."""
    result = np.zeros((len(tokens), 4 * count), dtype=np.float32)
    for i, row in enumerate(tokens):
        words = row[row > 0]
        if not len(words):
            raise ValueError("Missing instruction")
        index = (np.arange(len(words)) * 4 // len(words)) * count
        np.add.at(result[i], index + np.where(words < count, words, 1), 1)
    return np.minimum(result, 2)


@torch.no_grad()
def language(folder, teacher, device):
    model = torch.load(teacher, map_location="cpu", weights_only=True)
    if model["task"] != "mission" or model["sources"][:2] != identity(folder):
        raise ValueError("Wrong teacher or flight split")
    vocab = model["meta"]["vocabulary"]
    network = Route(len(vocab))
    network.ordered(torch.zeros(1, 8, 9))
    network.load_state_dict(model["model"])
    network.to(device).eval()
    groups = []
    for part in ("train", "validation", "test"):
        with np.load(folder / (part + ".npz"), allow_pickle=False) as rows:
            if rows["vocabulary"].tolist() != vocab:
                raise ValueError("Tokenizer mismatch")
            x, target = rows["x"], rows["y"]
        if part == "train":
            batches = torch.tensor(x, device=device).split(64)
            logits = [network(b).softmax(-1).cpu() for b in batches]
            target = .3 * target + .7 * torch.cat(logits).numpy()
        groups.append((phrases(x, 96), target))
    return groups, vocab[:96]


def patches(folder):
    """32 m parcels with three channels. Learn only from geographically split data."""
    groups = []
    for part in ("train", "validation", "test"):
        with np.load(folder / (part + ".npz"), allow_pickle=False) as data:
            raw = data["x"]
        parcels = raw.reshape(-1, 3, 16, 8, 16, 8).transpose(0, 2, 4, 1, 3, 5)
        matrix = parcels.reshape(-1, 192)
        x = matrix[matrix[:, :64].sum(1) > 6*255].astype("f4") / 127.5 - 1
        groups.append((x, x))
    return groups


@torch.no_grad()
def encode_plots(blocks, encoder):
    """Use identical scaling for measured training neighbours and generated blocks."""
    values = blocks.reshape(-1, 3, 16, 8, 16, 8).permute(0, 2, 4, 1, 3, 5).reshape(-1, 192)
    active = values[:, :64].mean(1) > 2*6/64-1
    encoded = values
    for i, layer in enumerate(encoder):
        matrix = torch.tensor(layer, device=blocks.device)/4096
        encoded = F.linear(encoded, matrix[:, :-1], matrix[:, -1])
        if i < len(encoder)-1:
            encoded = encoded.tanh()
    codes = (encoded[:, :12]*32).round().clamp(-127, 127).int()
    codes[~active] = 0
    return codes.reshape(-1, 16, 16, 12)


def neighbours(codes):
    """Predict an occupied plot from west, east and both row neighbours, never itself."""
    middle = codes[:, 1:-1, 1:-1]
    context = torch.cat((codes[:, 1:-1, :-2], codes[:, 1:-1, 2:],
                         codes[:, 2:, 1:-1], codes[:, :-2, 1:-1]), dim=-1)
    valid = middle.ne(0).any(-1) & context.ne(0).any(-1)
    return tuple((v[valid].float()/32).cpu().numpy() for v in (context, middle))


def infill(folder, parcels, device):
    encoder = json.loads(parcels.read_text(encoding="utf8"))["encoder"]
    groups = []
    for split in ("train", "validation", "test"):
        with np.load(folder / (split + ".npz"), allow_pickle=False) as data:
            batches = torch.from_numpy(data["x"]).split(64)
        codes = torch.cat([encode_plots(b.to(device).float()/127.5-1, encoder) for b in batches])
        groups.append(neighbours(codes))
    return groups


@torch.no_grad()
def district_codes(folder, weights, parcels, device):
    """Distil only newly generated cells. Do not ship the measured context."""
    checkpoint = torch.load(weights, map_location="cpu", weights_only=True)
    if checkpoint["task"] != "world" or checkpoint["sources"] != identity(folder):
        raise ValueError("Unrelated district model")
    net = Spatial(5, 3).to(device).eval()
    net.load_state_dict(checkpoint["model"])
    packed = json.loads(parcels.read_text(encoding="utf8"))
    torch.manual_seed(853)
    with np.load(folder / "train.npz", allow_pickle=False) as archive:
        inputs = archive["x"][..., 64:]
    order = np.argsort(inputs[:, 0].mean((1, 2)))
    choices = order[np.linspace(len(order)*.15, len(order)-1, 64).astype(int)]
    start = torch.tensor(inputs[choices], device=device).float()/127.5 - 1
    diagrams = []
    for seed in start.split(8):
        prior = seed
        pieces = []
        for _ in range(2):
            noise = torch.randn(3, len(seed), 3, 128, 128, device=device)
            completed = continue_blocks(net, prior, noise, reference=seed)
            if not torch.equal(completed[..., :64], prior):
                raise ValueError("Context changed")
            prior = completed[..., 64:]
            pieces.append(prior)
        diagrams.append(torch.cat(pieces, -1))
    blocks = torch.cat(diagrams)
    # Density can change during completion. Select the urban half by the
    # actual occupancy of completed blocks, independent of the seed ranking.
    blocks = blocks[blocks[:, 0].mean((1, 2)).argsort(stable=True)]
    codes = encode_plots(blocks, packed["encoder"])
    active = codes.ne(0).any(-1).reshape(-1)
    if not 0 < active.sum() < len(active):
        raise ValueError("Degenerate generated district")
    print("Generated plots", len(active), "with structures", int(active.sum()))
    return {"layers": packed["decoder"], "grids": codes.reshape(64, 256, 12).tolist()}


def fit(task, groups, steps, device):
    torch.manual_seed(463)
    x, y = [torch.as_tensor(a, device=device) for a in groups[0]]
    width = 48 if task in ("alignment", "infill") else 96
    def mlp(inputs, hidden, out):
        return nn.Sequential(nn.Linear(inputs, width), nn.Tanh(), nn.Linear(width, hidden),
                             nn.Tanh(), nn.Linear(hidden, out))

    decoder = mlp(12 if task == "roofs" else x.size(1), width // 2,
                  y[0].numel()).to(device)
    encoder = mlp(192, 64, 24).to(device) if task == "roofs" else None
    layers = nn.ModuleList([decoder, encoder] if encoder else [decoder])
    optimizer = torch.optim.AdamW(layers.parameters(), lr=.002, weight_decay=.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps, eta_min=.00007)

    def loss(a, b, train=False):
        if encoder:
            mu, logvar = encoder(a).chunk(2, dim=1)
            logvar = logvar.clamp(-7, 3)
            z = mu + torch.randn_like(mu)*(.5*logvar).exp() if train else mu
            kl = (mu.square() + logvar.exp() - 1 - logvar).mean() * .5
            return (decoder(z)-b).square().mean() + (.016*kl if train else 0)
        if task == "infill":
            return F.mse_loss(decoder(a), b)
        if task == "alignment":
            logits = decoder(a)
            return F.binary_cross_entropy_with_logits(logits, b) if train else (
                logits.sigmoid()-b).square().mean()
        pred = decoder(F.dropout(a, .12, training=train)).reshape_as(b).log_softmax(-1)
        return -(pred*b).sum()/b.sum().clamp_min(1)

    @torch.no_grad()
    def evaluate(data):
        total = 0.
        for i in range(0, len(data[0]), 4096):
            a, b = [torch.as_tensor(v[i:i+4096], device=device) for v in data]
            total += len(a)*float(loss(a, b))
        return total / len(data[0])

    print(task, "examples", [len(a) for a, _ in groups], flush=True)
    best, stale = float("inf"), 0
    for step in range(1, steps+1):
        size = 512 if encoder or task in ("alignment", "infill") else 128
        idx = torch.randint(len(x), (size,), device=device)
        optimizer.zero_grad(set_to_none=True)
        value = loss(x[idx], y[idx], True)
        value.backward()
        optimizer.step()
        scheduler.step()
        if step % 500 == 0 or step == steps:
            score = evaluate(groups[1])
            if not np.isfinite(score):
                raise ArithmeticError("Non-finite validation")
            if score < best - 1e-6:
                best, stale = score, 0
                saved = {k: v.detach().cpu().clone() for k, v in layers.state_dict().items()}
            else:
                stale += 1
            if stale >= 12:
                break
    layers.load_state_dict(saved)
    weights = quantize(decoder)
    score = evaluate(groups[2])
    mean = groups[0][1].mean(0)
    test = groups[2][1]
    if task == "directions":
        baseline = -(test*np.log(mean.clip(min=1e-8))).sum()/test.sum()
    else:
        baseline = np.mean((test-mean)**2)
    print("steps", step, "validation", best, "test", score, "constant", baseline)
    if not score < baseline:
        raise ValueError("Rejected model")
    if encoder:
        return {"decoder": weights, "encoder": quantize(encoder)}
    return {"layers": weights}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["roofs", "directions", "alignment", "districts", "infill"])
    parser.add_argument("output", type=Path)
    parser.add_argument("data", type=Path, nargs="+")
    parser.add_argument("--steps", type=int, default=40000)
    options = parser.parse_args()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if options.output.exists() or not 1 <= options.steps <= 500000:
        parser.error("Choose an unused path and 1 to 500000 steps")
    if options.task == "districts":
        pack = district_codes(*options.data, device)
    else:
        if options.task == "directions":
            arrays, words = language(*options.data, device)
        elif options.task == "roofs":
            arrays = patches(*options.data)
        elif options.task == "infill":
            arrays = infill(*options.data, device)
        else:
            arrays = matches(options.data)
        pack = fit(options.task, arrays, options.steps, device)
        if options.task == "directions":
            pack["words"] = words
    with options.output.open("x", encoding="utf8") as out:
        json.dump(pack, out, allow_nan=False, separators=(",", ":"))
        out.write("\n")
