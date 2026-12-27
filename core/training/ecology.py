"""Learn land cover probabilities from shared local geometry. Run from core."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import torch
from torch.nn import functional as F

from .habitat import REGIONS, UNSEEN, rings, save_land
from .scaling import CONFIRM, SEEDS, decode, encode, frontier, geometry, network, prepare, read

# The earlier test sites are now development data, never final confirmation.
HELD = ("N33E135", "N51W120", "S24W048")
DEV = UNSEEN+CONFIRM
PACKAGE = Path(__file__).resolve().parents[2]/"apps/web/src/features/flight/models/land.json"
AXES = ((0, 1), (1, 0), (0, -1), (-1, 0))
ATTRS = 17


def context(grid, y, x, base, training=False):
    """Blind centre. Aggregate the same stencil along all four orientations.

    Half of a local corridor can be visible even if the forward ray is
    missing. A sentinel must never turn into evidence for any class.
    """
    partial = len(y)//4 if training else 0
    full = np.column_stack([base, geometry(grid, y, x)])
    if partial:
        p = slice(0, partial)
        full[p] = frontier(grid, y[p], x[p], base[p])[:, :-1]
    one = np.eye(8, dtype="f")[:, :7]
    offsets = {}

    def at(i, j):
        if (i, j) not in offsets:
            v = grid[y+i, x+j]
            if partial and not i and j > 0:
                v[:partial] = 255
            offsets[i, j] = one[np.minimum(v, 7)]
        return offsets[i, j]

    cues = np.zeros((len(y), ATTRS-7, 7), dtype="f")
    for i, j in AXES:
        a, b = at(i, j), at(-i, -j)
        near, far = at(2*i, 2*j), at(3*i, 3*j)
        left, right = at(i-j, j+i), at(i+j, j-i)
        flank = at(-j, i)
        # Persistent straight/turning edges and ribbons one cell to the side.
        cues[:, 0] += a*b
        cues[:, 1] += a*near
        cues[:, 2] += near
        cues[:, 3] += a*near*far
        cues[:, 4] += a*left*right
        cues[:, 5] += a*flank
        cues[:, 6] += a*flank*left
        cues[:, 7] += left*right
        cues[:, 8] += a*(at(2*i-j, 2*j+i)+at(2*i+j, 2*j-i))*.5
        cues[:, 9] += left*at(2*i-2*j, 2*j+2*i)
    return np.column_stack((full, cues.reshape(len(y), -1)*.25, grid[y, x]))


def features(rows):
    # Parameters are shared by all classes. Land type is supplied as a prior.
    n = len(rows)
    return torch.cat((rows[:, :21].view(n, 7, 3), rows[:, 21:-1].reshape(n, -1, 7).transpose(1, 2),
                      torch.eye(7, device=rows.device).expand(n, 7, 7)), dim=2)


def source(root, cache, codes):
    if len(set(REGIONS+DEV+HELD)) != len(REGIONS+DEV+HELD):
        raise ValueError("Overlapping regions")
    prepare(root, cache, regions=codes, describe=context)


@torch.inference_mode()
def logits(model, rows):
    net = decode(model["layers"], rows.device)
    if net[0].in_features == 49:
        return torch.cat([net(group[:, :49]) for group in rows.split(16384)])
    return torch.cat([net(features(group)).squeeze(-1) for group in rows.split(8192)])


def temperature(scores, labels):
    """Fit a scalar inverse temperature by convex log loss on validation only."""
    target = scores.gather(1, labels[:, None])
    lo, hi = .25, 4.
    for _ in range(18):
        mid = (hi+lo)*.5
        derivative = (F.softmax(scores*mid, 1)*(scores-target)).sum(1).mean()
        if derivative > 0:
            hi = mid
        else:
            lo = mid
    return 2/(hi+lo)


def reliability(model, scores, rows):
    if "temperatures" not in model:
        return scores/model.get("temperature", 1.)
    majority = rows[:, :21:3].amax(1)
    index = (majority*8).long().clamp_min(5)-5
    return scores/scores.new_tensor(model["temperatures"])[index, None]


def calibration(cache, output, device):
    """Compare recalibration out of region. Leave raw logits if it hurts loss."""
    chosen = json.loads((output/"prediction.json").read_text())
    model = chosen["model"]
    groups = []
    for data in read(cache, "transfer", DEV):
        rows = torch.as_tensor(data, device=device)
        groups.append((logits(model, rows), rows))

    def estimate(scores, rows):
        y = rows[:, -1].long()
        majority = rows[:, :21:3].amax(1)
        bins = (majority*8).long().clamp_min(5)-5
        shared = temperature(scores, y)
        bands = [temperature(scores[bins == i], y[bins == i])
                 if (bins == i).sum() >= 500 else shared for i in range(4)]
        return [[1.]*4, [shared]*4, bands]

    predictions = [[], [], []]
    for i, (test, sites) in enumerate(groups):
        train = [g for j, g in enumerate(groups) if i != j]
        scales = estimate(*(torch.cat(v) for v in zip(*train, strict=True)))
        for bucket, temps in zip(predictions, scales, strict=True):
            bucket.append(reliability({"temperatures": temps}, test, sites))
    raw, rows = (torch.cat(v) for v in zip(*groups, strict=True))
    edge = rows[:, :21:3].amax(1) <= 5/8
    y = rows[:, -1].long()
    scores = []
    for bucket in predictions:
        scaled = torch.cat(bucket)
        scores.append(dict(all=score(scaled, y), edge=score(scaled[edge], y[edge])))
    cost = [entry["all"]["loss"]+entry["all"]["brier"] for entry in scores]
    best = min(range(len(cost)), key=cost.__getitem__)
    del model["temperature"]
    model["temperatures"] = estimate(raw, rows)[best]
    chosen["calibration"] = dict(held_by_region=scores, selected=best)
    print(chosen["calibration"], model["temperatures"])
    with (output/"calibrated.json").open("x") as f:
        json.dump(chosen, f, allow_nan=False)


def score(scores, y):
    probs = scores.softmax(1)
    confidence, choice = probs.max(1)
    correct = (choice == y).float()
    # Fifteen equal-width confidence bins, with exact ones in the last bin.
    bins = (confidence*15).long().clamp_max(14)
    gap = scores.new_zeros(15).scatter_add_(0, bins, confidence-correct)
    brier = (probs-F.one_hot(y, 7)).square().sum(1)
    return dict(n=len(y), accuracy=correct.mean().item(), loss=F.cross_entropy(scores, y).item(),
                brier=brier.mean().item(), ece=(gap.abs().sum()/len(y)).item())


def evaluate(model, rows):
    out = logits(model, rows)
    y = rows[:, -1].long()
    edge = rows[:, :21:3].amax(1) <= 5/8
    calibrated = reliability(model, out, rows)
    result = score(calibrated, y)
    result["edge"] = score(calibrated[edge], y[edge]) if edge.any() else None
    if "temperature" in model or "temperatures" in model:
        result["uncalibrated"] = score(out, y)
    return result


def transitions(model, tracks, *, radius=0):
    """Forecast a hidden centre line. Optional missing flanks stay unknown."""
    if not 0 <= radius <= 10:
        raise ValueError("Invalid mask radius")
    mask = tracks.copy()
    mask[:, 10-radius:11+radius, 10:22] = 255
    y, x = np.arange(len(tracks))*21+10, np.full(len(tracks), 10)
    predictions = []
    for k in range(10, 22):
        patches = mask[:, :, k-10:k+11].reshape(-1, 21)
        rows = context(patches, y, x, rings(patches, y, x))
        evidence = torch.from_numpy(rows)
        out = reliability(model, logits(model, evidence), evidence)
        mask[:, 10, k] = out.argmax(1).numpy()
        predictions.append(out)
    return path_score(tracks, torch.stack(predictions, dim=1))


def path_score(tracks, scores):
    real = tracks[:, 10, 9:22]
    guess = np.column_stack((real[:, 0], scores.argmax(2).cpu().numpy()))
    event, switch = np.diff(real, axis=1) != 0, np.diff(guess, axis=1) != 0
    right = real[:, 1:] == guess[:, 1:]
    hit = int((event & switch).sum())
    result = score(scores.flatten(0, 1), torch.from_numpy(real[:, 1:].flatten()).long())
    result.update(tracks=len(tracks), events=int(event.sum()), detected=hit,
                  correct_change=int((right & event).sum()), false=int((~event & switch).sum()),
                  missed=int((event & ~switch).sum()),
                  f1=2*hit/max(1, int(event.sum()+switch.sum())))
    return result


def pooled(cache, part, codes, device):
    return torch.as_tensor(np.concatenate(list(read(cache, part, codes))), device=device)


def learn(width, seed, data, labels, valid):
    device = data.device
    torch.manual_seed(seed)
    net = network(ATTRS+7, width, 1, device)
    opt = torch.optim.AdamW(net.parameters(), lr=.009, fused=device.type == "cuda")
    steps = 7200
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.0003)
    rng = torch.Generator(device=device).manual_seed(seed+119)
    for _ in range(steps):
        ids = torch.randint(len(labels), (2048,), generator=rng, device=device)
        values = net(data.index_select(0, ids)).squeeze(-1)
        loss = F.cross_entropy(values, labels.index_select(0, ids))
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        schedule.step()
    model = dict(layers=encode(net))
    samples, labels = valid
    with torch.inference_mode():
        exact = decode(model["layers"], device)
        scores = torch.cat([exact(q).squeeze(-1) for q in samples.split(8192)])
        model["temperature"] = temperature(scores, labels)
    return model


def baseline():
    return json.loads(PACKAGE.read_text(encoding="utf8"))["topology"]


def fit(cache, output, device):
    train = pooled(cache, "train", REGIONS, device)
    data, labels = features(train), train[:, -1].long()
    del train
    valid = pooled(cache, "valid", REGIONS, device)
    validation = features(valid), valid[:, -1].long()
    dev = pooled(cache, "transfer", DEV, device)
    tracks = np.concatenate(list(read(cache, "tracks", DEV)))
    options = []
    with (output/"fit.jsonl").open("x") as stream:
        for width in (0, 16, 48, 96):
            for seed in SEEDS if width else (0,):
                model = learn(width, seed, data, labels, validation) if width else baseline()
                sample, path = evaluate(model, dev), transitions(model, tracks)
                row = dict(width=width, seed=seed, temperature=model.get("temperature", 1),
                           dev=sample, path=path)
                print(width, seed, sample["loss"], sample["edge"]["accuracy"], path["f1"],
                      path["false"], path["missed"], flush=True)
                stream.write(json.dumps(row, allow_nan=False)+"\n")
                stream.flush()
                if width:
                    cost = sample["edge"]["loss"]+path["loss"]+1-path["f1"]
                    options.append((cost, row, model))
    # Choose the best mean across seeds, then its median replicate.
    groups = [sorted((item for item in options if item[1]["width"] == w), key=lambda v: v[0])
              for w in (16, 48, 96)]
    _, row, model = min(groups, key=lambda group: np.mean([v[0] for v in group]))[1]
    with (output/"prediction.json").open("x") as stream:
        json.dump(dict(selection=row, model=model), stream, allow_nan=False)


def confirm(root, cache, output, device):
    chosen = json.loads((output/"calibrated.json").read_text())
    source(root, cache, HELD)
    rows = pooled(cache, "transfer", HELD, device)
    tracks = np.concatenate(list(read(cache, "tracks", HELD)))
    report = {}
    for name, model in (("baseline", baseline()), ("candidate", chosen["model"])):
        regions = {code: evaluate(model, torch.as_tensor(a, device=device))
                   for code, a in zip(HELD, read(cache, "transfer", HELD), strict=True)}
        report[name] = dict(points=evaluate(model, rows), path=transitions(model, tracks),
                            model=model,
                            regions=regions)
        print(name, report[name]["points"], report[name]["path"])
    with (output/"confirmation.json").open("x") as stream:
        json.dump(dict(**report, **chosen), stream, allow_nan=False, indent=2)


def visibility(cache, output):
    """Stress frozen weights with progressively less side information."""
    record = json.loads((output/"confirmation.json").read_text())
    tracks = np.concatenate(list(read(cache, "tracks", HELD)))
    models = {"baseline": record["baseline"].get("model", baseline()), "candidate": record["model"]}
    results = {}
    for name, model in models.items():
        results[name] = {}
        for radius in (0, 1, 2, 5, 10):
            stats = transitions(model, tracks, radius=radius)
            if not radius and stats["detected"] != record[name]["path"]["detected"]:
                raise ValueError("Different test sample or model")
            results[name][2*radius+1] = stats
            print(name, 2*radius+1, stats["f1"], stats["false"], stats["missed"], stats["brier"])
    with (output/"visibility.json").open("x") as f:
        json.dump(results, f, allow_nan=False, indent=2)


def attach(model, destination, *, gap=False):
    """Bundle the quantized expert alongside all previously saved layouts."""
    first, last = model["layers"]
    for data, shape in ((first, (len(first), ATTRS+8)), (last, (1, len(first)+1))):
        weights = np.asarray(data)
        if (not 1 <= len(first) <= 256 or weights.shape != shape or weights.dtype.kind != "i"
                or weights.min() < -2**31 or weights.max() >= 2**31):
            raise ValueError("Invalid shape or coefficient")
    values = [model["temperature"]]*4 if gap else model["temperatures"]
    if len(values) != 4 or any(type(t) not in (int, float) or not .25 <= t <= 4 for t in values):
        raise ValueError("Invalid temperature")
    data = json.loads(destination.read_text(encoding="utf8"))
    if gap:
        data["gap"] = dict(layers=[first, last], temperature=values[0])
    else:
        data["ecotone"] = dict(layers=[first, last], temperatures=values)
    save_land(data, destination)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("prepare", "fit", "calibrate", "confirm",
                                        "visibility", "attach"))
    cli.add_argument("--root", type=Path, default=Path("../../Models/training/terrain"))
    cli.add_argument("--cache", type=Path, default=Path("../../Caches/learning/ecology"))
    cli.add_argument("--output", type=Path, default=Path("../../TestRuns/scenes/ground/ecology"))
    args = cli.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(2)
    cv2.setNumThreads(1)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if args.action == "prepare":
        source(args.root, args.cache, REGIONS+DEV)
    elif args.action == "fit":
        fit(args.cache, args.output, device)
    elif args.action == "calibrate":
        calibration(args.cache, args.output, device)
    elif args.action == "visibility":
        visibility(args.cache, args.output)
    elif args.action == "attach":
        attach(json.loads((args.output/"confirmation.json").read_text())["model"], PACKAGE)
    else:
        confirm(args.root, args.cache, args.output, device)
