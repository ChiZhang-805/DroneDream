"""Train the sparse surface restorer with disjoint scan categories and synthetic SDFs."""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file, save_file
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/maps"))
import surface

sys.path.pop(0)


def scans(root, device):
    rows = json.loads((root / "dataset.json").read_bytes())
    groups, seen = {}, set()
    pools = {key: [] for key in ("train", "validation", "test", "ycb")}
    for name, folder in (("shape", "objects"), ("ycb", "ycb")):
        with np.load(root / folder / "surfaces.npz", allow_pickle=False) as f:
            fields, digests, labels = f["field"], f["sha256"], f["item"]
            if (not np.isfinite(fields).all() or fields.shape != (len(labels), 32, 32, 32)
                    or (f["agreement"] < .85).any()):
                raise ValueError("Corrupt or ambiguous surface")
        for row in rows:
            if row["dataset"] != name:
                continue
            i, split, group = row["index"], row["split"], row["group"]
            if (labels[i] != row["item"] or digests[i] != row["sha256"] or digests[i] in seen
                    or groups.setdefault(group, split) != split
                    or (name == "ycb" and split != "test")):
                raise ValueError("Invalid scan identity or split")
            seen.add(digests[i])
            pools["ycb" if name == "ycb" else split].append(fields[i])
    print("distinct sources", len(seen), {k: len(v) for k, v in pools.items()}, flush=True)
    return {k: torch.tensor(np.stack(v), device=device)[:, None] for k, v in pools.items()}


def corrupt(truth, seed):
    device = truth.device
    gen = torch.Generator(device=device).manual_seed(seed)
    def noise(size):
        return torch.randn(len(truth), 1, size, size, size, device=device, generator=gen)
    level = torch.rand(len(truth), 1, 1, 1, 1, device=device, generator=gen)
    drift = F.interpolate(noise(9), size=32, mode="trilinear", align_corners=False)
    scars = (noise(32) > 2.33) * noise(32)
    return truth + noise(32) * (.03 + .36 * level) + .15 * drift + 1.25 * scars


def example(pools, step, device):
    seed = 73246 + step
    if step % 2 == 0:
        bank = pools["train"]
        clean = bank[torch.randint(len(bank), (10,), device=device)]
        clean = clean.rot90(step // 2 % 4, (-2, -1))
        if step % 3:
            clean = clean.transpose(-1, -3)
        if step % 5 < 2:
            clean = clean.flip(-2)
        raw = corrupt(clean, seed)
        slices = tuple(slice(i, i+24) for i in np.random.randint(9, size=3))
        return raw[(..., *slices)], clean[(..., *slices)]
    return surface.samples(seed, device, 10, curved=step % 6 == 1, detail=step % 6 != 5)


@torch.no_grad()
def evaluate(model, teacher, data):
    # Compare to the same four-orientation teacher on the same voxel grid.
    raw, truth = data
    def ensemble(x):
        return sum(surface.restore(teacher, x.rot90(i, (-2, -1))).rot90(-i, (-2, -1))
                   for i in range(4)) / 4
    old = torch.cat([ensemble(t) for t in raw.split(6)])
    new = torch.cat([surface.restore(model, t) for t in raw.split(6)])
    return [surface.metrics(t, truth) for t in (raw, old, new)]


def silhouettes(pred, truth):
    """Penalize silhouettes and occlusion depths from opposite sides of each scan."""
    crop = (..., slice(3, -3), slice(3, -3), slice(3, -3))
    p, t = pred[crop], truth[crop]
    loss = 0
    for axis in (-3, -2, -1):
        # The maximum signed distance along a ray is positive iff it hits.
        a, b = p.amax(axis), t.amax(axis)
        loss = loss + ((a*3).tanh() - (b*3).tanh()).square().mean()
        # Compare both visible surfaces. Coordinates in voxel units.
        for x, y in ((p, t), (p.flip(axis), t.flip(axis))):
            opacity = (x*5).sigmoid()
            first = (1-opacity).cumprod(axis).sum(axis)
            depth = (1-(y*5).sigmoid()).cumprod(axis).sum(axis)
            loss = loss + .05 * F.smooth_l1_loss(first, depth)
    return loss / 3


def train(root, base, out, steps, device, refine=None):
    torch.manual_seed(522)
    np.random.seed(522)
    torch.set_float32_matmul_precision("high")
    pools = scans(root, device)
    model = surface.Experts().to(device, memory_format=torch.channels_last_3d)
    if refine:
        from safetensors import safe_open
        with safe_open(refine, framework="pt") as f:
            metadata = f.metadata() or {}
        if (metadata.get("router") != "normalized" or
                metadata.get("parent") != hashlib.sha256(base.read_bytes()).hexdigest()):
            raise ValueError("Incompatible warm start")
        model.load_state_dict(load_file(refine))
    teacher = surface.network()
    teacher.load_state_dict(load_file(base))
    teacher.to(device).eval().requires_grad_(False)
    opt = torch.optim.AdamW(model.parameters(), lr=.00012 if refine else .00065,
                            fused=device == "cuda")
    minimum = .00003 if refine else .00015
    rate = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=minimum)
    val = pools["validation"]
    reference = (corrupt(val, 2691), val)
    challenge = surface.samples(2843, device, 24, size=32, unseen=True, curved=True)
    solids = surface.samples(71542, device, 36, size=32)
    best = float("inf")
    chosen = 0
    routed = torch.zeros(8, device=device)
    start = time.monotonic()
    out.parent.mkdir(parents=True, exist_ok=True)
    for step in range(1, steps+1):
        x, truth = example(pools, step, device)
        z = (x/3).clamp(-1, 1)
        opt.zero_grad(set_to_none=True)
        delta, expert, scores = model(z, True)
        pred = x + 1.25 * delta.float().tanh() * (1 - z.square())
        diff = pred - truth
        band = (truth.abs() < 1.6).float()
        band[:, :, :3] = band[:, :, -3:] = 0
        band[:, :, :, :3] = band[:, :, :, -3:] = 0
        band[..., :3] = band[..., -3:] = 0
        error = diff.square() + .07 * ((pred*2).tanh() - (truth*2).tanh()).square()
        for dim in (-1, -2, -3):
            error += .15 * (diff - diff.roll(1, dim)).square()
        # Distil rotational averaging on synthetic shapes. Scan ground truth
        # stays independent of any earlier training runs.
        if step % 2:
            with torch.no_grad():
                guide = sum(surface.restore(teacher, x.rot90(k, (-2, -1))).rot90(-k, (-2, -1))
                            for k in range(4)) * .25
            error += .45 * (guide - pred).square()
        usage = (expert[..., None] == torch.arange(8, device=device)).float().mean((0, 1))
        routed += usage
        balance = 8 * (usage * scores.softmax(-1).mean(0)).sum()
        loss = (error*band).sum()/band.sum().clamp_min(1)
        loss += .004*balance + .0004*scores.square().mean()
        if refine:
            # A different view changes both spatial tile assignment and
            # corruption. Equivariance is learnt, not assumed at inference.
            axes = [(-1, -2), (-2, -3), (-1, -3)][step % 3]
            other = x.rot90(1, axes) + .025*torch.randn_like(x)
            back = surface.restore(model, other).rot90(-1, axes)
            paired = ((pred-back).square() + (truth-back).square())*band
            loss += .2*paired.sum()/band.sum().clamp_min(1) + .14*silhouettes(pred, truth)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), .5, error_if_nonfinite=True)
        opt.step()
        rate.step()
        if step % 500 == 0 or step in (1, 100, steps):
            datasets = (reference, challenge, solids)
            valid, curves, solid = (evaluate(model, teacher, d) for d in datasets)
            score = sum(d[-1][0] - .5*d[-1][1] - .3*d[-1][2] for d in (valid, curves, solid))
            print(step, round(time.monotonic()-start, 1), "seconds", "scan", valid[2],
                  "solid", solid[2], "curved", curves[2],
                  "routing %", (usage*100).round().tolist(), flush=True)
            traffic = routed / routed.sum()
            routed.zero_()
            if score < best and traffic.min() > .01 and traffic.max() < .35:
                chosen = step
                best = score
                tmp = out.with_suffix(".partial")
                state = {k: v.contiguous() for k, v in model.state_dict().items()}
                save_file(state, tmp, metadata={
                    "warm_start": hashlib.sha256(refine.read_bytes()).hexdigest() if refine else "",
                    "parent": hashlib.sha256(base.read_bytes()).hexdigest(),
                    "steps": str(step), "router": "normalized",
                    "training": "scans+procedural", "experts": "8", "active": "2"})
                tmp.replace(out)
            if chosen and step - chosen >= 3000:
                break
    if not chosen:
        raise ValueError("No balanced checkpoint")
    print("validation selected", chosen, "parameters", sum(p.numel() for p in model.parameters()))
    model.load_state_dict(load_file(out))
    print("raw, base ensemble, routed (surface MAE, IoU, projection IoU)")
    for key in ("test", "ycb"):
        t = pools[key]
        print(key, evaluate(model, teacher, (corrupt(t, 59271), t)))
    for curved in (False, True):
        print("reserved synthetic", curved, evaluate(model, teacher, surface.samples(
            9716, device, 42, size=32, unseen=True, curved=curved)))
    if device == "cuda":
        print("peak MiB", torch.cuda.max_memory_reserved()/2**20)


def calibrate(root, base, frozen, out, steps, device):
    """Freeze both networks and fit the local mixing field on new perturbations."""
    torch.manual_seed(6183)
    torch.set_float32_matmul_precision("high")
    pools = scans(root, device)
    from safetensors import safe_open
    parent = hashlib.sha256(base.read_bytes()).hexdigest()
    with safe_open(frozen, framework="pt") as f:
        meta = f.metadata() or {}
    if meta.get("parent") != parent or meta.get("router") != "normalized":
        raise ValueError("Calibration needs the matching frozen router")
    key = hashlib.sha256(frozen.read_bytes()).hexdigest()
    model = surface.Experts()
    model.load_state_dict(load_file(frozen))
    model.to(device).eval().requires_grad_(False)
    teacher = surface.network()
    teacher.load_state_dict(load_file(base))
    teacher.to(device).eval().requires_grad_(False)
    gate = surface.Blend().to(device, memory_format=torch.channels_last_3d)
    opt = torch.optim.AdamW(gate.parameters(), lr=.003, fused=device == "cuda")
    rate = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.00025)

    @torch.no_grad()
    def frozen_pair(x):
        with torch.autocast("cuda", enabled=device == "cuda"):
            routed = surface.restore(model, x)
        stable = sum(surface.restore(teacher, x.rot90(k, (-3, -2))).rot90(-k, (-3, -2))
                     for k in range(4)) * .25
        return stable, routed

    def prepare(batch):
        x, truth = batch
        old, new = zip(*(frozen_pair(chunk) for chunk in x.split(8)), strict=True)
        return x, torch.cat(old), torch.cat(new), truth

    @torch.no_grad()
    def compare(batch):
        x, old, new, truth = batch
        batches = zip(x.split(8), old.split(8), new.split(8), strict=True)
        pred = torch.cat([gate(*chunk) for chunk in batches])
        return [surface.metrics(t, truth) for t in (old, new, pred)]

    val = pools["validation"]
    sets = [prepare((corrupt(val, 16581), val)),
            prepare(surface.samples(4651, device, 72, size=32, detail=False)),
            prepare(surface.samples(36212, device, 72, size=32, curved=True))]
    best = float("inf")
    chosen = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    for step in range(1, steps+1):
        if step % 3 == 0:
            truth = pools["train"][torch.randint(len(pools["train"]), (8,), device=device)]
            truth = truth.rot90(step % 4, (-2, -1))
            x = corrupt(truth, 63487 + step)
        else:
            x, truth = surface.samples(step+241735, device, 8, size=32, curved=step % 3 == 1,
                                       detail=step % 6 == 4)
        old, new = frozen_pair(x)
        opt.zero_grad(set_to_none=True)
        prediction = gate(x, old, new)
        band = (truth.abs() < 1).float()
        diff = prediction - truth
        error = diff.abs() + diff.square() + .1*((prediction*3).tanh() - (truth*3).tanh()).abs()
        crop = (..., slice(3, -3), slice(3, -3), slice(3, -3))
        loss = (error*band)[crop].sum() / band[crop].sum().clamp_min(1)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(gate.parameters(), 1., error_if_nonfinite=True)
        opt.step()
        rate.step()
        if step == 1 or step % 500 == 0 or step == steps:
            scores = [compare(data) for data in sets]
            print(step, round(time.monotonic()-start, 1), "seconds",
                  scores if step == 1 else [s[2] for s in scores], flush=True)
            score = sum(s[2][0] - .5*s[2][1] - .3*s[2][2] for s in scores)
            if score < best:
                best, chosen = score, step
                tmp = out.with_suffix(".partial")
                save_file({k: v.contiguous() for k, v in gate.state_dict().items()}, tmp,
                          metadata={"parent": parent, "routed": key, "steps": str(step)})
                tmp.replace(out)
    if not chosen:
        raise ValueError("No finite calibration checkpoint")
    print("selected", chosen)
    gate.load_state_dict(load_file(out))
    for name in ["test", "ycb"]:
        truth = pools[name]
        print(name, compare(prepare((corrupt(truth, 59271), truth))))
    for curved in (False, True):
        data = surface.samples(9716, device, 42, size=32, unseen=True, curved=curved)
        print("synthetic", curved, compare(prepare(data)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("base", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--steps", type=int, default=8000)
    cli.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--refine", type=Path, help="Learn paired views from a trained router")
    mode.add_argument("--calibrate", type=Path, help="Fit local weights for frozen networks")
    args = cli.parse_args()
    inputs = (args.base, args.refine, args.calibrate)
    if args.steps < 1 or any(p and args.output.resolve() == p.resolve() for p in inputs):
        cli.error("Use a positive step count and a distinct output file")
    if args.calibrate:
        calibrate(args.root, args.base, args.calibrate, args.output, args.steps, args.device)
    else:
        train(args.root, args.base, args.output, args.steps, args.device, args.refine)
