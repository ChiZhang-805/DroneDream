"""Paired scaling probes for real terrain and synthetic rigid support.

Run as python -m training.scaling from core. Separate data construction,
validation sweeps and transfer evaluation. No automatic release of weights.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import rasterio
import torch
from rasterio.windows import Window
from torch import nn
from torch.nn import functional as F

from .habitat import REGIONS, UNSEEN, categories, rings

# Clockwise, axial cells first in each alternating pair. No centre access.
DIRECTIONS = ((0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1))
CONFIRM = ("N39W108", "S21E045", "N48E015", "N63W150")


def geometry(labels, y, x, gap=False):
    """Per-class adjacency, opposing paths, connected arcs and radial persistence."""
    neighbours = np.stack([labels[y+dy, x+dx] for dy, dx in DIRECTIONS], axis=1)
    outer = np.stack([labels[y+2*dy, x+2*dx] for dy, dx in DIRECTIONS], axis=1)
    if gap:
        neighbours[:, 0] = outer[:, 0] = 255
    # 255 represents missing cells on an advancing frontier.
    here = np.eye(8, dtype="f")[np.minimum(neighbours, 7), :7]
    axes = here[:, ::2].mean(1)
    through = (here[:, :4]*here[:, 4:]).mean(1)
    adjacent = (here*np.roll(here, -1, axis=1)).mean(1)
    deep = (here*(outer == neighbours)[:, :, None]).mean(1)
    return np.column_stack([axes, through, adjacent, deep])


def frontier(labels, y, x, base):
    """Hide all ten upcoming pixels inside the receptive field."""
    partial = base.copy()
    for offset in range(1, 11):
        band = 0 if offset == 1 else 1 if offset <= 4 else 2
        partial[np.arange(len(y)), labels[y, x+offset]*3+band] -= 1/(8, 72, 360)[band]
    return np.column_stack([partial, geometry(labels, y, x, True), labels[y, x]])


def prepare(root, folder, confirm=False, *, regions=None, describe=None):
    """Non-overlapping windows, with a buffer between development splits."""
    folder.mkdir(parents=True, exist_ok=True)
    if len(set(REGIONS+UNSEEN+CONFIRM)) != len(REGIONS+UNSEEN+CONFIRM):
        raise ValueError("Regions overlap")
    cv2.setNumThreads(1)
    lookup = categories()
    codes = regions if regions is not None else CONFIRM if confirm else REGIONS+UNSEEN
    for order, code in enumerate(codes):
        rng = np.random.default_rng(5909+order)
        held = code not in REGIONS
        parts = {"transfer": []} if held else {"train": [], "valid": [], "frontier": []}
        tracks = []
        with rasterio.open(root/"cover"/f"ESA_WorldCover_10m_2021_v200_{code}_Map.tif") as src:
            lat = int(code[1:3]) * (1 if code[0] == "N" else -1)
            lon = int(code[4:]) * (1 if code[3] == "E" else -1)
            if (src.shape != (36000, 36000) or src.crs.to_epsg() != 4326 or
                    not np.allclose(src.bounds, [lon, lat, lon+3, lat+3])):
                raise ValueError(f"Invalid georeference for {code}")
            for i in range(0, 35, 2):
                if i == 28:
                    continue
                split = "transfer" if held else "valid" if i >= 30 else "train"
                for j in range(0, 35, 2):
                    # Random centres are unique inside each disjoint 256 px crop.
                    dx, dy = rng.integers(0, 4, 2)*256
                    region = Window(1024*i+int(dx), 1024*j+int(dy), 256, 256)
                    a = lookup[src.read(1, window=region)]
                    if np.all(a == 255):
                        continue
                    n = 768 if split == "train" else 384
                    y, x = np.divmod(rng.choice(236**2, n, replace=False), 236)
                    y, x = y+10, x+10
                    base = rings(a, y, x)
                    good = (a[y, x] < 7) & (base.sum(1) > 2.999)
                    if describe:
                        values = describe(a, y[good], x[good], base[good], split == "train")
                        parts[split].append(values)
                    else:
                        rows = np.column_stack([base, geometry(a, y, x), a[y, x]])
                        parts[split].append(rows[good])
                        if split == "train":
                            parts["frontier"].append(frontier(a, y[good], x[good], base[good]))
                    if held:
                        for u, v in zip(x[:6], y[:6], strict=True):
                            patch = a[v-10:v+11, u-10:u+22]
                            if patch.shape == (21, 32) and patch.max() < 7:
                                tracks.append(patch.copy())
        arrays = {k: np.concatenate(v) for k, v in parts.items() if v}
        if held:
            arrays["tracks"] = np.stack(tracks)
        np.savez(folder/f"{code}.npz", **arrays)
        print(code, {k: len(v) for k, v in arrays.items()})


BATCH = 1024
WIDTHS = (8, 32, 128, 512)
SIZES = (16384, 131072, 1048576)
STEPS = (128, 512, 2048)
SEEDS = (13, 47, 89)


def read(folder, split, transfer_regions=UNSEEN):
    for code in transfer_regions if split in ("transfer", "tracks") else REGIONS:
        with np.load(folder/f"{code}.npz", allow_pickle=False) as shard:
            yield shard[split]


def network(inputs, width, outputs, device):
    return nn.Sequential(nn.Linear(inputs, width), nn.Tanh(), nn.Linear(width, outputs)).to(device)


def encode(net):
    return [(4096*torch.cat((layer.weight, layer.bias[:, None]), 1)).round().int().tolist()
            for layer in (net[0], net[2])]


def decode(layers, device):
    net = network(len(layers[0][0])-1, len(layers[0]), len(layers[1]), device)
    with torch.no_grad():
        for layer, data in zip((net[0], net[2]), layers, strict=True):
            params = torch.tensor(data, device=device)/4096
            layer.weight.copy_(params[:, :-1])
            layer.bias.copy_(params[:, -1])
    return net


@torch.inference_mode()
def metrics(layers, rows):
    net = decode(layers, rows.device)
    inputs = net[0].in_features
    x, y = rows[:, :inputs], rows[:, -1].long()
    logits = torch.cat([net(chunk) for chunk in x.split(16384)])
    losses = F.cross_entropy(logits, y, reduction="none")
    correct = logits.argmax(1) == y
    result = {"loss": losses.mean().item(), "accuracy": correct.float().mean().item()}
    if net[-1].out_features == 7:
        neighbours = x[:, :21:3]
        edge = neighbours.amax(1) <= 5/8
        # The distractor is defined from local observations, not model scores.
        rivals = (neighbours+.35*x[:, 1:21:3]+.1*x[:, 2:21:3]).clone()
        rivals.scatter_(1, y[:, None], -1)
        rival = rivals.argmax(1)
        gap = logits.gather(1, y[:, None])-logits.gather(1, rival[:, None])
        # A homogeneous scene has no boundary score. Never turn missing
        # observations into a failure, a perfect score or a JSON NaN.
        has_edge = bool(edge.any())
        result.update(edge_loss=losses[edge].mean().item() if has_edge else None,
                      edge=correct[edge].float().mean().item() if has_edge else None,
                      pair=(gap[edge] > 0).float().mean().item() if has_edge else None,
                      recall=[correct[y == k].float().mean().item() if (y == k).any() else None
                              for k in range(7)])
    return result


def fit(train, valid, variant, width, size, seed, stops=STEPS):
    """Same examples and SGD order within each paired ablation, including ties."""
    device = train.device
    physics = variant in ("raw", "ratios")
    inputs = train.shape[1]-1 if physics else 21 if variant == "rings" else 49
    outputs = 2 if physics else 7
    torch.manual_seed(seed)
    net = network(inputs, width, outputs, device)
    opt = torch.optim.AdamW(net.parameters(), lr=.008, fused=device.type == "cuda")
    # Independent RNG streams for data order and negatives. Changing width
    # must not change sample order; checkpoints share one learning schedule.
    order = torch.Generator(device=device).manual_seed(seed+119)
    torch.manual_seed(seed+241)
    count = sum(p.numel() for p in net.parameters())
    batches = size//BATCH
    for step in range(1, max(stops)+1):
        index = (step-1) % batches
        if not index:
            ids = torch.randperm(size, device=device, generator=order).view(-1, BATCH)
        row = train.index_select(0, ids[index])
        x, y = row[:, :inputs], row[:, -1].long()
        if not physics:
            x[::4, :21:3] = 0
            if inputs > 21:
                x[::4, 21:] = 0
        logits = net(x)
        loss = F.cross_entropy(logits, y)
        if not physics and variant != "plain":
            rivals = x[:, :21:3]+.35*x[:, 1:21:3]+.1*x[:, 2:21:3]
            rivals.scatter_(1, y[:, None], -1)
            likely = (rivals+.0001*torch.rand_like(rivals)).argmax(1)
            random = (y+torch.randint_like(y, 1, 7)) % 7
            hard = (rivals.amax(1) > .05) & (torch.rand_like(x[:, 0]) < .5)
            rival = torch.where(hard, likely, random)
            gap = logits.gather(1, y[:, None])-logits.gather(1, rival[:, None])
            loss = loss+.12*F.softplus(-gap).mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        if step in (385, 1025, 1793):
            opt.param_groups[0]["lr"] *= .5
        opt.step()
        if step in stops:
            layers = encode(net)
            # Proxy only. Dense multiply-adds for training, excluding optimizer,
            # activation functions, feature construction and evaluation.
            cost = 6*(inputs+outputs)*width*BATCH*step
            yield (dict(variant=variant, width=width, params=count, size=size, seed=seed,
                        steps=step, compute=cost, **metrics(layers, valid)), layers)


def sweep(folder, output, task, device):
    torch.set_num_threads(2)
    output.mkdir(parents=True, exist_ok=True)
    if task == "land":
        rows = np.concatenate(list(read(folder, "train")))
        check = np.concatenate(list(read(folder, "valid")))
        print("train", len(rows), "validation", len(check), "device", device)
        if len(rows) < max(SIZES):
            raise ValueError("Insufficient distinct training locations")
        valid = torch.as_tensor(check, device=device)
    with (output/f"{task}.jsonl").open("x", encoding="utf8") as log:
        for seed in SEEDS:
            if task == "land":
                ids = np.random.default_rng(seed).permutation(len(rows))[:max(SIZES)]
                train = torch.as_tensor(rows[ids], device=device)
            for variant in (("rings", "layout", "plain") if task == "land" else ("raw", "ratios")):
                if task != "land":
                    train = physics_data(max(SIZES), seed, variant, "train", device)
                    valid = physics_data(65536, 300, variant, "valid", device)
                for width in WIDTHS:
                    for size in (SIZES if variant in ("layout", "raw") else SIZES[-1:]):
                        for result, _ in fit(train, valid, variant, width, size, seed):
                            log.write(json.dumps(result, allow_nan=False)+"\n")
                        log.flush()
                        print(variant, seed, width, size, round(result["loss"], 5),
                              round(result.get("edge", result["accuracy"]), 5))
    if device == "cuda":
        print("peak CUDA MiB", torch.cuda.max_memory_allocated()//2**20)


def physics_data(size, seed, variant, split, device):
    """Two rigid loads on a level rectangular base with negligible base mass.

    Same shapes in test and enlarged. Lengths scale by s and masses by s**3.
    Inputs are locations, support half-extents and loads, never their resultant.
    """
    rng = np.random.default_rng(seed)
    dims = rng.uniform(.4, 1.4, (size, 2))
    arms = rng.uniform(-2, 2, (size, 2, 2))*dims[:, None]
    mass = rng.uniform(.3, 2, (size, 2))
    if split == "enlarged":
        factor = rng.uniform(4, 16, (size, 1))
        dims *= factor
        arms *= factor[:, None]
        mass *= factor**3
    centre = (arms*mass[:, :, None]).sum(1)/mass.sum(1, keepdims=True)
    stable = (np.abs(centre) < dims).all(1)
    if variant == "ratios":
        arms /= dims[:, None]
        mass /= mass.sum(1, keepdims=True)
        dims /= dims.sum(1, keepdims=True)
    features = np.column_stack((arms.reshape(size, 4), dims, mass, stable))
    return torch.as_tensor(features, dtype=torch.float32, device=device)


def curve(rows, variant, size):
    """Interpolate neither the fourth width nor the transfer set when fitting."""
    points = []
    for width in WIDTHS:
        repeated = [r for r in rows if r["variant"] == variant and r["width"] == width
                    and r["size"] == size and r["steps"] == STEPS[-1]]
        if sorted(r["seed"] for r in repeated) != list(SEEDS):
            raise ValueError("Missing or duplicate paired runs")
        losses = np.array([r["loss"] for r in repeated])
        points.append([repeated[0]["params"], losses.mean(), losses.std(ddof=1)])
    # L = E + A*(N/N_min)^-alpha. Profile the exponent on a bounded grid,
    # using the fourth scale only to measure extrapolation error.
    n, loss, _ = np.array(points).T
    best = None
    for exponent in np.linspace(.01, 3., 300):
        z = (n/n[0])**(-exponent)
        matrix = np.column_stack((np.ones_like(z), z))
        floor, slope = np.linalg.lstsq(matrix[:3], loss[:3], rcond=None)[0]
        if floor < 0 or slope <= 0:
            continue
        estimate = floor+slope*z
        error = np.square(estimate[:3]-loss[:3]).sum()
        if best is None or error < best[0]:
            best = error, dict(alpha=exponent, floor=floor, amplitude=slope, prediction=estimate[3],
                               miss=estimate[3]-loss[3])
    return {"points": points, "fit": None if not best else best[1]}


@torch.inference_mode()
def rollout(layers, tracks):
    """Reconstruct a 12-pixel gap along each transect. The flanks stay visible."""
    net = decode(layers, "cpu")
    count = len(tracks)
    masked = tracks.copy()
    masked[:, 10, 10:22] = 255
    truth = tracks[:, 10, 9:22]
    for offset in range(10, 22):
        patch = masked[:, :, offset-10:offset+11]
        labels = patch.reshape(-1, 21)
        y, x = np.arange(count)*21+10, np.full(count, 10)
        base = rings(labels, y, x)
        if net[0].in_features > 21:
            base = np.column_stack((base, geometry(labels, y, x)))
        masked[:, 10, offset] = net(torch.from_numpy(base)).argmax(1).numpy()
    predicted = masked[:, 10, 9:22]
    change = np.diff(truth, axis=1) != 0
    switch = np.diff(predicted, axis=1) != 0
    correct = predicted[:, 1:] == truth[:, 1:]
    return {"tracks": count, "accuracy": correct.mean(), "changes": int(change.sum()),
            "on_change": correct[change].mean() if change.any() else None,
            "false_changes": int((switch & ~change).sum()), "missed": int((~switch & change).sum()),
            "change_f1": 2*(change & switch).sum()/max(1, change.sum()+switch.sum())}


def results(output, task):
    rows = [json.loads(line) for line in (output/f"{task}.jsonl").read_text().splitlines()]
    for variant in sorted({r["variant"] for r in rows}):
        print(variant, json.dumps(curve(rows, variant, SIZES[-1])))
    return rows


def finalist(rows):
    """Pick configuration on validation only, then the median validation seed."""
    candidates = []
    for variant in ("layout", "plain"):
        for width in WIDTHS:
            group = [r for r in rows if r["variant"] == variant and r["width"] == width
                     and r["steps"] == STEPS[-1] and r["size"] == SIZES[-1] and r["params"] <= 8192]
            if group:
                if sorted(r["seed"] for r in group) != list(SEEDS):
                    raise ValueError("Incomplete sweep")
                candidates.append((np.mean([r["loss"] for r in group]),
                                   sorted(group, key=lambda r: r["loss"])[1]))
    return min(candidates, key=lambda item: item[0])[1]


def transfer(folder, output, device):
    torch.set_num_threads(2)
    cv2.setNumThreads(1)
    winner = finalist(results(output, "land"))
    print("selected", winner)
    train = np.concatenate(list(read(folder, "train")))
    ids = np.random.default_rng(winner["seed"]).permutation(len(train))[:winner["size"]]
    valid = torch.as_tensor(np.concatenate(list(read(folder, "valid"))), device=device)
    run = fit(torch.as_tensor(train[ids], device=device), valid, winner["variant"], winner["width"],
              winner["size"], winner["seed"])
    record, layers = list(run)[-1]
    if abs(record["loss"]-winner["loss"]) > .0001:
        raise ValueError("Selected training run did not reproduce")
    compare(folder, output/"transfer.json", device, record, layers, UNSEEN)
    with (output/"layout.json").open("x") as out:
        json.dump(layers, out, separators=(",", ":"))


def compare(folder, destination, device, record, layers, codes):
    package = Path(__file__).resolve().parents[2]/"apps/web/src/features/flight/models/land.json"
    current = json.loads(package.read_text(encoding="utf8"))["regional"]["layers"]
    regions = [torch.as_tensor(a, device=device) for a in read(folder, "transfer", codes)]
    data = torch.cat(regions)
    tracks = np.concatenate(list(read(folder, "tracks", codes)))
    report = {"selection": record, "transfer": len(data),
              "edges": int((data[:, :21:3].amax(1) <= 5/8).sum())}
    for label, weights in [("baseline", current), ("candidate", layers)]:
        local = {k: metrics(weights, v) for k, v in zip(codes, regions, strict=True)}
        report[label] = dict(**metrics(weights, data), path=rollout(weights, tracks), regions=local)
        print(label, {k: v for k, v in report[label].items() if k != "regions"})
    with destination.open("x") as out:
        json.dump(report, out, allow_nan=False, indent=2)


def counterfactual(output, device):
    """Compare two widths on paired examples in unfamiliar physical scales."""
    rows = results(output, "support")
    torch.set_num_threads(2)
    with (output/"counterfactual.jsonl").open("x") as report:
        for variant in ("raw", "ratios"):
            valid = physics_data(65536, 300, variant, "valid", device)
            test = physics_data(65536, 708, variant, "test", device)
            enlarged = physics_data(65536, 708, variant, "enlarged", device)
            if not torch.equal(test[:, -1], enlarged[:, -1]):
                raise ValueError("Scale changed the physical answer")
            for seed in SEEDS:
                train = physics_data(max(SIZES), seed, variant, "train", device)
                for width in (32, 512):
                    run = fit(train, valid, variant, width, max(SIZES), seed, [STEPS[-1]])
                    record, layers = next(run)
                    keys = ("width", "variant", "size", "seed", "steps")
                    if not any(all(r[k] == record[k] for k in keys)
                               and abs(r["loss"]-record["loss"]) < .0001 for r in rows):
                        raise ValueError("Support result did not reproduce")
                    net = decode(layers, device)
                    with torch.inference_mode():
                        a = net(test[:, :-1]).argmax(1)
                        b = net(enlarged[:, :-1]).argmax(1)
                    values = dict(variant=variant, width=width, seed=seed, params=record["params"],
                                  original=(a == test[:, -1]).float().mean().item(),
                                  enlarged=(b == enlarged[:, -1]).float().mean().item(),
                                  changed=(a != b).float().mean().item())
                    print(values)
                    report.write(json.dumps(values)+"\n")


def adapt(folder, output, device):
    """Extended budget control, then masked-track and class-remapping ablations."""
    device = torch.device(device)
    cv2.setNumThreads(1)
    torch.set_num_threads(2)
    data = torch.as_tensor(np.concatenate(list(read(folder, "train"))), device=device)
    gaps = torch.as_tensor(np.concatenate(list(read(folder, "frontier"))), device=device)
    if not torch.equal(data[:, -1], gaps[:, -1]):
        raise ValueError("Unpaired masks")
    valid = torch.as_tensor(np.concatenate(list(read(folder, "valid"))), device=device)
    # The first transfer regions have been inspected. Use them as development
    # diagnostics now. Hold the separate CONFIRM set for one final comparison.
    regions = torch.as_tensor(np.concatenate(list(read(folder, "transfer"))), device=device)
    tracks = np.concatenate(list(read(folder, "tracks")))
    candidates = []
    with (output/"context.jsonl").open("a") as out:
        if out.tell():
            raise FileExistsError(out.name)
        for seed in SEEDS:
            # Keep the optimizer's sequence paired across variants. Augmentation
            # changes evidence only. Each condition still has the same targets.
            generator = torch.Generator(device=device).manual_seed(seed+119)
            ids = torch.randint(len(data), (7200, 2048), generator=generator, device=device)
            rng = np.random.default_rng(seed)
            perm = np.stack([rng.permutation(7) for _ in range(256)])
            idx = torch.as_tensor(perm, device=device, dtype=torch.long)
            ring = (idx[:, :, None]*3+torch.arange(3, device=device)).flatten(1)
            local = (idx[:, None, :]+21+torch.arange(4, device=device)[None, :, None]*7).flatten(1)
            mapping = torch.cat([ring, local], dim=1)
            inverse = idx.argsort(1)
            for mode in ("extended", "masked", "shared"):
                torch.manual_seed(seed)
                net = network(49, 128, 7, device)
                opt = torch.optim.AdamW(net.parameters(), lr=.008, fused=device.type == "cuda")
                schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, len(ids), eta_min=.0003)
                for step, indices in enumerate(ids.unbind()):
                    row = data.index_select(0, indices)
                    if mode != "extended":
                        row[:512] = gaps.index_select(0, indices[:512])
                    x, y = row[:, :-1], row[:, -1].long()
                    x[-256:, :21:3] = 0
                    x[-256:, 21:] = 0
                    if mode == "shared":
                        # Re-label complete neighbourhoods with their targets.
                        # Preserve connectivity while varying the class prior.
                        key = step % len(mapping)
                        x[1::2] = x[1::2].index_select(1, mapping[key])
                        y[1::2] = inverse[key].index_select(0, y[1::2])
                    loss = F.cross_entropy(net(x), y)
                    opt.zero_grad(set_to_none=True)
                    loss.backward()
                    opt.step()
                    schedule.step()
                weights = encode(net)
                result = dict(mode=mode, seed=seed, validation=metrics(weights, valid),
                              dev=metrics(weights, regions), path=rollout(weights, tracks))
                print(mode, seed, result["dev"]["loss"], result["dev"]["edge"],
                      result["path"]["change_f1"], flush=True)
                out.write(json.dumps(result, allow_nan=False)+"\n")
                out.flush()
                candidates.append((result, weights))
    # Minimise a combined penalty on ambiguous points and successive transitions,
    # rather than optimising only the dominant homogeneous interior.
    def score(item):
        return item[0]["dev"]["edge_loss"]+1-item[0]["path"]["change_f1"]
    groups = [sorted([c for c in candidates if c[0]["mode"] == m], key=score)
              for m in ("extended", "masked", "shared")]
    choice, layers = min(groups, key=lambda g: np.mean([score(c) for c in g]))[1]
    with (output/"continuity.json").open("x") as out:
        json.dump(dict(selection=choice, layers=layers), out, separators=(",", ":"))


def budget(rows, variant):
    """Estimate L=E+A/N^a+B/D^b at fixed steps. Test the largest width.

    N and D use the smallest measured scale as a unit. These local exponents
    are descriptive. A constant extrapolation can outperform the fitted law.
    """
    samples = {}
    costs = {}
    for r in rows:
        if r["variant"] != variant:
            continue
        size, steps = r["size"], r["steps"]
        if size > steps*BATCH:
            continue  # some of the nominal data has never been visited
        if size == SIZES[1]:
            cost = costs.setdefault(r["compute"], {})
            cost.setdefault((r["params"], steps), []).append(r["loss"])
        if steps == STEPS[-1]:
            samples.setdefault((r["params"], size), []).append(r["loss"])
    if len(samples) != len(WIDTHS)*len(SIZES) or any(
            len(v) != len(SEEDS) for v in samples.values()):
        raise ValueError("Incomplete data grid")
    n, d = np.array(list(samples)).T
    learn = n < n.max()
    loss = np.array([np.mean(v) for v in samples.values()])
    best = None
    for alpha in np.arange(.05, 3.01, .05):
        for beta in np.arange(.05, 2.01, .05):
            features = np.column_stack((np.ones_like(n), (n/n.min())**-alpha, (d/d.min())**-beta))
            weights = np.linalg.lstsq(features[learn], loss[learn], rcond=None)[0]
            if min(weights) <= 0:
                continue
            predicted = features@weights
            err = np.square(predicted[learn]-loss[learn]).mean()
            if best is None or err < best[0]:
                best = err, alpha, beta, weights, predicted[~learn]
    if best is None:
        return None
    _, alpha, beta, weights, prediction = best
    previous = sorted(set(n))[-2]
    flat = np.array([np.mean(samples[previous, size]) for size in d[~learn]])
    iso = [[int(compute), min(group, key=lambda k: np.mean(group[k]))]
           for compute, group in sorted(costs.items()) if len(group) > 1]
    return dict(alpha=alpha, beta=beta, floor=weights[0], amplitude=weights[1:].tolist(),
                prediction=prediction.tolist(), observed=loss[~learn].tolist(),
                mae=np.abs(prediction-loss[~learn]).mean(),
                plateau_mae=np.abs(flat-loss[~learn]).mean(), iso_winners=iso)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("prepare", "land", "support", "transfer", "counterfactual",
                                        "adapt", "confirm", "budget"))
    cli.add_argument("--root", type=Path, default=Path("../../Models/training/terrain"))
    cli.add_argument("--cache", type=Path, default=Path("../../Caches/learning/terrain"))
    cli.add_argument("--output", type=Path, default=Path("../../TestRuns/scenes/ground/scaling"))
    args = cli.parse_args()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if args.action == "budget":
        for task, variant in (("land", "layout"), ("support", "raw")):
            print(task, json.dumps(budget(results(args.output, task), variant)))
    elif args.action == "prepare":
        prepare(args.root, args.cache)
    elif args.action == "transfer":
        transfer(args.cache, args.output, device)
    elif args.action == "counterfactual":
        counterfactual(args.output, device)
    elif args.action == "adapt":
        adapt(args.cache, args.output, device)
    elif args.action == "confirm":
        selected = json.loads((args.output/"continuity.json").read_text())
        torch.set_num_threads(2)
        prepare(args.root, args.cache, confirm=True)
        compare(args.cache, args.output/"confirmation.json", device, selected["selection"],
                selected["layers"], CONFIRM)
    else:
        sweep(args.cache, args.output, args.action, device)
