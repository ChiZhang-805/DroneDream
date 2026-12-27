"""Train and evaluate a small, local 3D surface filter using synthetic or scanned geometry.

python tools/maps/surface.py <output-directory> --steps 24000
Add --resume to continue to an absolute step count, including after preemption.
Only a validated tensor file is used at inference. No assets or network needed.
"""

import argparse
import hashlib
import math
import os
import time
from pathlib import Path

import torch
from torch import nn
from torch.nn import functional as F


def network():
    # Predict a correction in voxel units. Share one volume across all views.
    return nn.Sequential(
        nn.Conv3d(1, 12, 3, padding=1), nn.SiLU(),
        nn.Conv3d(12, 16, 3, padding=1), nn.SiLU(),
        nn.Conv3d(16, 12, 3, padding=1), nn.SiLU(),
        nn.Conv3d(12, 1, 1),
    )


class Experts(nn.Module):
    """One shared 3D encoder, two of eight local residual heads per spatial tile."""

    def __init__(self):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv3d(1, 24, 3, padding=1), nn.SiLU(),
            nn.Conv3d(24, 24, 3, padding=1), nn.SiLU(),
            nn.Conv3d(24, 24, 3, padding=1), nn.SiLU(),
        )
        self.route = nn.Sequential(nn.Linear(48, 32), nn.SiLU(), nn.Linear(32, 8))
        self.shared = nn.Linear(24, 1)
        self.up = nn.Parameter(torch.randn(8, 24, 32) * .14)
        self.down = nn.Parameter(torch.randn(8, 32, 1) * .06)
        self.bias = nn.Parameter(torch.zeros(8, 1, 32))

    def dispatch(self, blocks):
        summary = torch.cat((blocks.mean(1), blocks.amax(1)), dim=-1)
        logits = self.route(F.layer_norm(summary.detach(), (48,))).float()
        scores, indices = logits.topk(2, dim=-1)
        weights = scores.softmax(-1)
        y = self.shared(blocks)
        for key, weight in zip(indices.unbind(-1), weights.unbind(-1), strict=True):
            # Gather weights before multiplication. No inactive head is evaluated.
            h = torch.bmm(blocks, self.up.index_select(0, key)) + self.bias.index_select(0, key)
            residual = torch.bmm(F.silu(h), self.down.index_select(0, key))
            y = y + weight[:, None, None] * residual
        return y, indices, logits

    def forward(self, x, training_info=False):
        b, _, d, h, w = x.shape
        # Pad on the far side only. Keep the tiling anchored to the input.
        tile = 4
        a, c, e = ((n+tile-1)//tile for n in (d, h, w))
        encoded = self.features(x)
        padded = F.pad(encoded, (0, e*tile-w, 0, c*tile-h, 0, a*tile-d))
        blocks = padded.reshape(b, 24, a, tile, c, tile, e, tile)
        blocks = blocks.permute(0, 2, 4, 6, 3, 5, 7, 1).reshape(-1, tile**3, 24)
        if not training_info and len(blocks) > 2048:
            y = torch.cat([self.dispatch(chunk)[0] for chunk in blocks.split(2048)])
        else:
            y, indices, logits = self.dispatch(blocks)
        y = y.view(b, a, c, e, tile, tile, tile).permute(0, 1, 4, 2, 5, 3, 6)
        y = y.reshape(b, 1, a*tile, c*tile, e*tile)[:, :, :d, :h, :w]
        if training_info:
            return y, indices, logits
        return y


def restore(model, field):
    x = (field / 3).clamp(-1, 1)
    return field + model(x).tanh() * 1.25 * (1 - x.abs().square())


def thin_weight(field):
    # A 7-voxel neighbourhood matches the receptive field. A thick interior
    # nearby protects wall faces and corners. Blend through the transition.
    depth = field
    for axis in range(3):
        kernel = [1, 1, 1]
        kernel[axis] = 7
        depth = F.max_pool3d(depth, kernel, stride=1, padding=[k//2 for k in kernel])
    return ((2.35-depth)/.7).clamp(0, 1)


class Blend(nn.Module):
    """Estimate local reliability without changing a surface beyond either prediction."""

    def __init__(self):
        super().__init__()
        self.local = nn.Sequential(
            nn.Conv3d(5, 12, 3, padding=1), nn.SiLU(),
            nn.Conv3d(12, 8, 3, padding=1), nn.SiLU(),
            nn.Conv3d(8, 1, 1),
        )

    def forward(self, raw, stable, routed):
        z = (raw / 3).clamp(-1, 1)
        features = torch.cat((z, z.abs(), raw - stable, raw - routed, (stable - routed).abs()), 1)
        weight = F.avg_pool3d(self.local(features).float(), 3, 1, 1, count_include_pad=False)
        return torch.lerp(stable.float(), routed.float(), weight.sigmoid())


def extension(path, device, name, constructor, required):
    """Only enable compatible, bounded, local tensor extensions."""
    from safetensors import SafetensorError, safe_open
    from safetensors.torch import load_file

    extra = path.with_name(name)
    try:
        if not extra.is_file() or extra.stat().st_size > 2**20:
            return None
        with safe_open(extra, framework="pt") as f:
            meta = f.metadata() or {}
        if (meta.get("parent") != hashlib.sha256(path.read_bytes()).hexdigest()
                or any(meta.get(k) != v for k, v in required.items())):
            return None
        net = constructor()
        net.load_state_dict(load_file(extra), strict=True)
        net.digest = hashlib.sha256(extra.read_bytes()).hexdigest()
        if all(torch.isfinite(p).all() for p in net.parameters()):
            return net.to(device, memory_format=torch.channels_last_3d).eval()
    except (SafetensorError, RuntimeError, OSError, ValueError):
        return None
    return None


def load_experts(path, device):
    return extension(path, device, "experts.safetensors", Experts,
                     {"experts": "8", "active": "2", "router": "normalized"})


def load_filter(path, device, *, ensemble=True, curves=True, detail_path=None):
    """Recover distances in voxel units without shifting the source grid."""
    from safetensors.torch import load_file

    model = network()
    model.load_state_dict(load_file(path), strict=True)
    if not all(torch.isfinite(p).all() for p in model.parameters()):
        raise ValueError("Non-finite surface weights")
    model.to(device).eval()
    def specialist(name, override=None):
        from safetensors import safe_open

        extra = override or path.parent / name / "surface.safetensors"
        if not curves or not extra.is_file():
            return None
        with safe_open(extra, framework="pt") as handle:
            parent = (handle.metadata() or {}).get("parent")
        if parent != hashlib.sha256(path.read_bytes()).hexdigest():
            return None
        detail = network()
        detail.load_state_dict(load_file(extra), strict=True)
        if all(torch.isfinite(p).all() for p in detail.parameters()):
            return detail.to(device).eval()
        return None

    regular = specialist("curves", detail_path)
    if detail_path and regular is None:
        raise ValueError("Detail weights are invalid or trained from a different base")
    contour = specialist("contour")
    routed = load_experts(path, device) if curves and not detail_path else None
    calibrator = None
    if routed is not None and ensemble:
        calibrator = extension(path, device, "blend.safetensors", Blend, {"routed": routed.digest})

    @torch.no_grad()
    def denoise(field, *, base=False):
        # A single slope cannot convert tanh logits to distance. Rebuild
        # distances from the two sides of the zero set and use the original
        # local gradient to keep sub-voxel detail at the interface.
        import numpy as np
        from scipy.ndimage import distance_transform_edt

        core = field[1:-1, 1:-1, 1:-1].float().cpu().numpy()
        inside = core > 0
        if not inside.any() or inside.all():
            return None
        distance = distance_transform_edt(inside) - distance_transform_edt(~inside)
        slope = np.sqrt(sum(g*g for g in np.gradient(core)))
        local = core / np.maximum(slope, 1e-7)
        # Exact distance for locally linear fields. Fall back towards the
        # voxel centre if a nearly flat region saturates on one side.
        metric = distance - np.sign(distance)*.5
        lower = np.maximum(0, np.abs(metric) - .5)
        estimate = np.sign(distance) * np.clip(np.abs(local), lower, lower+1)
        blend = np.clip(1 - np.abs(metric)/3, 0, 1)
        calibrated = metric + blend*(estimate-metric)
        # Preserve metric data when the field has a consistent unit scale.
        # A saturated field can change slope by orders of magnitude along a
        # single facade. In that case only use the local calibration above.
        band = slope[np.abs(distance) == 1]
        low, unit, high = np.quantile(band, [.15, .5, .85])
        if low > 1e-6 and high < 1.9*low:
            calibrated = np.clip(core/unit, -3, 3)
        raw = torch.as_tensor(calibrated, dtype=torch.float32, device=device)[None, None]
        # The network has a three-voxel receptive radius. Pad with outside
        # values rather than the zero crossing, which would hallucinate a cap.
        full = F.pad(raw, (3,)*6, value=-3.)
        def predict(net):
            out = restore(net, full)
            if ensemble:
                for quarter in (1, 2, 3):
                    turned = restore(net, full.rot90(quarter, (-3, -2)))
                    out.add_(turned.rot90(-quarter, (-3, -2)))
                out.mul_(.25)
            return out

        if not base and routed is not None:
            with torch.autocast("cuda", enabled=full.is_cuda):
                pred = restore(routed, full)
            if calibrator is not None:
                pred = calibrator(full, predict(model), pred)
        else:
            pred = predict(model)
        if not base and routed is None and (regular is not None or contour is not None):
            ratio = (calibrated > 2).sum() / inside.sum()
            # Extremely thin shells have almost no deep interior. Run only
            # one expert. Keep solid surfaces and the legacy fallback intact.
            expert = contour if contour is not None and ratio < .001 else regular
            if ratio < .06 and expert is not None:
                pred.lerp_(predict(expert), thin_weight(full))
        pred = pred[0, 0, 3:-3, 3:-3, 3:-3]
        if not torch.isfinite(pred).all():
            return None
        result = field.float().clone()
        result[1:-1, 1:-1, 1:-1] = pred
        return result

    denoise.routed = routed is not None
    denoise.calibrated = calibrator is not None
    if routed is not None or regular is not None or contour is not None:
        denoise.solid = lambda field: denoise(field, base=True)
    return denoise


def samples(seed, device, count=12, size=24, unseen=False, detail=False, curved=False):
    """Sample exact signed distances, then corrupt the field before meshing."""
    rng = torch.Generator(device=device).manual_seed(seed)
    shape = (count, 1, 1, 1, 1)

    def random(low, high):
        return low + (high - low) * torch.rand(shape, generator=rng, device=device)

    axis = torch.arange(size, device=device) - (size - 1) / 2
    a, b, c = torch.meshgrid(axis, axis, axis, indexing="ij")
    a, b, c = [v + random(-2, 2) for v in (a, b, c)]
    yaw, roll = random(-math.pi, math.pi), random(-math.pi, math.pi)
    x, u = a*yaw.cos()+b*yaw.sin(), b*yaw.cos()-a*yaw.sin()
    y, z = u*roll.cos()+c*roll.sin(), c*roll.cos()-u*roll.sin()
    r = torch.hypot(x, y)
    if curved and unseen:
        # Reserved challenge set: a handled vessel and a curved, perforated fin.
        shell = torch.minimum(1.1-(r-5.7).abs(), 7-z.abs())
        handle = 1.22-torch.hypot(torch.hypot(x-6, z)-4, y)
        lip = 1.48-torch.hypot(r-5.7, z-7)
        vessel = torch.maximum(shell, torch.maximum(handle, lip))
        sheet = torch.minimum(1.05-(z-.045*(x*x-y*y)).abs(), 10-r)
        hole = torch.hypot(x.abs()-4, y) - 2.25
        clean = torch.where(random(0, 1) < .5, vessel, torch.minimum(sheet, hole))
    elif unseen:
        # Never use these composites in the training distribution.
        outer = torch.minimum(9 - x.abs(), 9 - z.abs())
        door = torch.hypot(x, z.clamp_min(0)) - random(3, 6)
        arch = torch.minimum(torch.minimum(outer, door), random(2, 5) - y.abs())
        body = 6 - .18*z - r
        brim = torch.minimum(8 - r, 1.3 - (z-6).abs())
        tower = torch.minimum(9-z.abs(), torch.maximum(body, brim))
        clean = torch.where(random(0, 1) < .5, arch, tower)
    else:
        box = torch.minimum(random(2, 9)-y.abs(), random(2, 9)-x.abs())
        slab = torch.minimum(box, random(1, 9)-z.abs())
        cylinder = torch.minimum(random(1, 9)-r, random(3, 10)-z.abs())
        sphere = random(3, 10)-torch.hypot(r, z)
        torus = random(1, 3)-torch.hypot(r-random(4, 7), z)
        wall = torch.minimum(slab, r-random(1.5, 4))
        shapes = (slab, cylinder, sphere, torus, wall, torch.maximum(slab, cylinder))
        if curved:
            # Mix hollow bodies, coiled filaments, branching stems and bent
            # edges at different orientations. None uses the validation forms.
            radius = random(4, 8)
            skin = random(.72, 1.8) - (torch.hypot(r, z)-radius).abs()
            curl = (z + torch.atan2(y, x)*(.5/math.pi)*6 + 3).remainder(6)-3
            spiral = random(.83, 1.9) - torch.hypot(r-radius, curl)
            branch = torch.maximum(1.45-r, 1.07-torch.hypot(z-.83*x.abs(), y))
            vein = torch.hypot(x, y) - random(1.4, 4.5)
            plate = torch.minimum(9-r, random(.75, 1.9)-(z-1.4*(x*.68).sin()).abs())
            shapes = (skin, spiral, branch, torch.minimum(vein, plate))
        elif detail:
            # Thin rails, spaced fins and fluted walls. Leave the validation
            # arches and towers out of both training distributions.
            rail = random(.7, 1.6) - torch.hypot(x, y.abs()-random(3, 6))
            rung = torch.minimum(rail, 10-z.abs())
            spacing = random(4, 7)
            offset = (z + spacing/2).remainder(spacing) - spacing/2
            fins = torch.minimum(random(.7, 1.5)-offset.abs(), 8-r)
            flute = torch.minimum(8-z.abs(), 6-r+.7*(8*torch.atan2(x, y)).cos())
            shapes += (torch.maximum(rung, torus), torch.maximum(fins, cylinder), flute)
        order = torch.arange(count, device=device).reshape(shape)
        clean = shapes[0]
        for i, form in enumerate(shapes[1:], 1):
            clean = torch.where(order % len(shapes) == i, form, clean)

    def noise(n):
        return torch.randn((count, 1, n, n, n), generator=rng, device=device)

    jitter = random(.01, .39)*noise(size)
    drift = F.interpolate(noise(size//3), size=size, mode="trilinear", align_corners=False)
    scars = (torch.rand(clean.shape, generator=rng, device=device) < .009) * noise(size)
    noisy = clean + jitter + drift*random(0, .27) + scars*1.25
    return noisy, clean


def loss_for(model, field, truth, rotation=0, contour=False):
    predicted = restore(model, field)
    band = (truth.abs() < 1.6).float()
    residual = predicted - truth
    error = residual.square()
    if contour:
        # Weight near-surface zero crossings without hard occupancy labels
        # at the sub-voxel boundary. Preserve distances farther from it.
        error = error + .14 * (predicted.mul(2).tanh() - truth.mul(2).tanh()).square()
    # Match both the zero crossing and the normals. Avoid forcing the
    # direction of a crease to match a neighbouring flat surface.
    for axis in (-3, -2, -1):
        error = error + .13 * (residual.roll(1, axis) - residual).square()
    if rotation:
        # The same shape seen from a different orientation must give the
        # same surface after transforming the second prediction back.
        dims = ((-3, -2), (-2, -1), (-1, -3))[(rotation-1) % 3]
        turned = restore(model, field.rot90(1, dims)).rot90(-1, dims)
        error = error + .5 * (turned - predicted).square()
    centre = (..., slice(3, -3), slice(3, -3), slice(3, -3))
    return (band*error)[centre].sum() / band[centre].sum().clamp_min(1)


def metrics(values, truth):
    crop = (..., slice(3, -3), slice(3, -3), slice(3, -3))
    mask, target = values[crop] > 0, truth[crop] > 0
    boundary = truth[crop].abs() < 1
    mae = (values[crop] - truth[crop]).abs()[boundary].mean()
    iou = (mask & target).sum() / (mask | target).sum()
    projections = []
    for axis in (-3, -2, -1):
        a, b = mask.any(axis), target.any(axis)
        projections.append((a & b).sum() / (a | b).sum())
    return [round(x.item(), 6) for x in (mae, iou, torch.stack(projections).mean())]


@torch.no_grad()
def measure(model, device, seed, curved=False, anchor=None):
    field, truth = samples(seed, device, count=32, size=32, unseen=True, curved=curved)
    result = restore(model, field)
    if anchor is not None:
        dims = (-3, -2, -1)
        thin = (field > 2).sum(dims, keepdim=True) < .06 * (field > 0).sum(dims, keepdim=True)
        result = torch.lerp(restore(anchor, field), result, thin_weight(field)*thin)
    return metrics(field, truth), metrics(result, truth)


@torch.no_grad()
def evaluate(root, device, curved=False, base_only=False):
    """Exercise calibration, topology checks and fallback in the actual meshing path."""
    if __package__:
        from . import neural
    else:
        import neural

    scale = .08
    x, truth = samples(8327, device, count=96, size=36, unseen=True, curved=curved)
    fields = x[:, 0] * scale
    baseline = torch.stack([neural.refine(raw) for raw in fields])
    print("classical", metrics(baseline[:, None] / scale, truth))
    for ensemble in (False, True):
        apply = load_filter(root / "surface.safetensors", device, ensemble=ensemble,
                            curves=not base_only)
        filtered = torch.stack([neural.refine(raw, denoise=apply) for raw in fields])
        # Rejected candidates retain the input scale. A learned field is
        # already in voxel units and must not be divided by the scale again.
        fallback = (filtered == baseline).flatten(1).all(1)
        filtered[fallback] /= scale
        print("four rotations" if ensemble else "single", metrics(filtered[:, None], truth),
              "fallback", int(fallback.sum()), "of", len(fields))


def save(path, payload):
    tmp = path.with_suffix(".tmp")
    torch.save(payload, tmp)
    os.replace(tmp, path)


def scan_batches(path, device):
    """Disjoint categories. Never put the same scan or a rotation in two pools."""
    import numpy as np

    with np.load(path, allow_pickle=False) as data:
        fields = data["field"]
        tags = data["category"].tolist()
        sources = data["sha256"].tolist()
        if (len(tags) != len(sources) or len(sources) != len(set(sources))
                or fields.shape != (len(tags), 32, 32, 32)
                or not np.isfinite(fields).all() or (data["agreement"] < .85).any()):
            raise ValueError("Invalid scan collection")
    groups = {"fit": [], "validation": [], "test": []}
    for i, name in enumerate(tags):
        split = ("test" if name in {"Bag", "Bottles and Cans and Cups", "Headphones", "YCB"}
                 else "validation" if name in {"Toys", "Keyboard", "Media Cases"} else "fit")
        groups[split].append(i)
    if any(len(rows) < 4 for rows in groups.values()):
        raise ValueError("Insufficient independent categories")
    print("Scans fit/validation/test", *map(len, groups.values()), flush=True)
    pools = {k: torch.tensor(fields[v], device=device)[:, None] for k, v in groups.items()}

    def batch(part, seed):
        clean = pools[part]
        rng = torch.Generator(device=device).manual_seed(seed)
        if part == "fit":
            idx = torch.randint(len(clean), (12,), device=device, generator=rng)
            clean = clean[idx].rot90((seed // 4) % 4, (-2, -1))
            if seed % 3:
                clean = clean.transpose(-1, -3)
            if seed % 5 < 2:
                clean = clean.flip(-2)
        def noise(n):
            shape = (len(clean), 1, n, n, n)
            return torch.randn(shape, generator=rng, device=device)
        sigma = torch.rand((len(clean), 1, 1, 1, 1), generator=rng, device=device)
        drift = F.interpolate(noise(10), size=32, mode="trilinear", align_corners=False)
        scars = torch.rand(clean.shape, generator=rng, device=device) < .01
        field = clean + noise(32)*(.03 + sigma*.36) + drift*.15 + scars*noise(32)*1.25
        return field, clean
    return batch


def train(root, steps, device, resume=False, adapt=None, offset=0, contour=False, patience=0,
          scans=None):
    from safetensors.torch import load_file, save_file

    root.mkdir(exist_ok=True, parents=True)
    state = root / "training.pt"
    weights = root / "surface.safetensors"
    if not resume and (state.exists() or weights.exists()):
        raise FileExistsError("Use --resume to continue this run")
    torch.manual_seed(734)
    model = network().to(device)
    torch.backends.cudnn.allow_tf32 = True
    optimizer = torch.optim.AdamW(model.parameters(), lr=.002)
    start, best, chosen, stale = 0, math.inf, None, 0
    guard = parent = anchor = digest = None
    scan_digest = hashlib.sha256(scans.read_bytes()).hexdigest() if scans else None
    batch = scan_batches(scans, device) if scans else None
    if batch:
        validation, target = batch("validation", 9191)

    @torch.no_grad()
    def measured_scores():
        return metrics(restore(model, validation), target)
    if adapt is not None and not resume:
        digest = hashlib.sha256(adapt.read_bytes()).hexdigest()
        chosen = load_file(adapt)
        parent = chosen
        model.load_state_dict(chosen)
        guard = measure(model, device, 791)[1]
        best = measure(model, device, 791, curved=True)[1][0]
        print("initial solids", guard, "curved MAE", best, flush=True)
        if batch:
            best = measured_scores()[0]
            print("initial scan validation", measured_scores(), flush=True)
    if resume:
        prior = torch.load(state, map_location="cpu", weights_only=True)
        if prior.get("scans") != scan_digest or (scans and not prior.get("distill")):
            raise ValueError("Resume with the exact same scan dataset")
        model.load_state_dict(prior["model"])
        optimizer.load_state_dict(prior["optimizer"])
        start, best = prior["step"], prior["best"]
        offset = prior.get("offset", 0)
        contour = prior.get("contour", False)
        if prior.get("patience", 0) != patience:
            raise ValueError("Resume the same early stopping schedule")
        stale = prior.get("stale", 0)
        if start > steps:
            raise ValueError("The checkpoint already exceeds the requested training length")
        chosen = prior.get("chosen")
        guard = prior.get("guard")
        parent = prior.get("parent")
        digest = prior.get("digest")
        if chosen is None and math.isfinite(best):
            chosen = load_file(weights)

    teacher = None
    if guard is not None:
        if parent is None:
            raise ValueError("Missing reference weights for this training run")
        if batch:
            teacher = network().to(device).eval().requires_grad_(False)
            teacher.load_state_dict(parent)
            scan_guard = metrics(restore(teacher, validation), target)
        else:
            anchor = network().to(device).eval()
            anchor.load_state_dict(parent)

    def export():
        tmp = weights.with_suffix(".tmp")
        metadata = {"parent": digest} if digest else {}
        if scan_digest:
            metadata.update(scans=scan_digest, distribution="local research")
        save_file(chosen, tmp, metadata=metadata or None)
        os.replace(tmp, weights)

    # A single checkpoint includes the best inference weights as well as
    # optimizer state. Restore the export even after an interrupted write.
    if chosen is not None:
        export()
    now = time.monotonic()
    for step in range(start, steps):
        if patience and stale >= patience:
            break
        if guard is not None:
            optimizer.param_groups[0]["lr"] = max(.00005, .00032 * .5**(step/3600))
        elif step >= 9600:
            optimizer.param_groups[0]["lr"] = max(.00015, .001 * .5**((step-9600)/5000))
        paired = batch and step % 4 == 1
        if paired:
            source, clean = batch("fit", 3000000 + offset + step)
        else:
            source, clean = samples((10000 if guard is None else 2000000) + offset + step, device,
                                    detail=(step >= 9600 or guard is not None) and step % 3 == 0,
                                    curved=guard is not None and step % 2 == 0)
        optimizer.zero_grad(set_to_none=True)
        rotate = (step >= 2400 or guard is not None) and step % 2
        loss = loss_for(model, source, clean, rotation=step+1 if rotate else 0, contour=contour)
        if teacher is not None and not paired:
            # Regularize on analytic solids to avoid learning the voxelizer's
            # sampling pattern. No teacher or test categories in the scan loss.
            mask = (clean.abs() < 1.6).float()
            error = (restore(model, source) - restore(teacher, source)).square()
            loss = loss + 2 * (error*mask).sum() / mask.sum().clamp_min(1)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
        optimizer.step()
        if (step + 1) % 200 and step + 1 != steps:
            continue
        raw, scores = measure(model, device, 791, anchor=anchor)
        eligible = True
        if guard is not None:
            # Select on thin structures without trading away solid geometry.
            eligible = (scores[0] <= guard[0]*1.035 and scores[1] >= guard[1]-.002
                        and scores[2] >= guard[2]-.002)
            raw, scores = measure(model, device, 791, curved=True, anchor=anchor)
        if batch:
            raw, scores = metrics(validation, target), measured_scores()
            if teacher is not None:
                eligible &= all(scores[i] >= scan_guard[i]-.001 for i in (1, 2))
        print(f"step={step+1} seconds={time.monotonic()-now:.1f} "
              f"raw={raw} restored={scores}", flush=True)
        improved = scores[0] < min(best, raw[0]) and scores[1] >= raw[1] and scores[2] >= raw[2]
        if improved and eligible:
            chosen = {k: v.detach().to("cpu", copy=True) for k, v in model.state_dict().items()}
            best = scores[0]
        stale = 0 if improved and eligible else stale + 1
        save(state, {"offset": offset, "contour": contour, "step": step + 1, "best": best,
                     "patience": patience, "stale": stale, "scans": scan_digest,
                     "distill": teacher is not None or bool(batch),
                     "model": model.state_dict(),
                     "chosen": chosen, "guard": guard, "parent": parent, "digest": digest,
                     "optimizer": optimizer.state_dict()})
        if improved and eligible:
            export()
    if chosen is None:
        raise RuntimeError("No model improved the held-out surface and silhouettes")
    model.load_state_dict(load_file(weights))
    if batch:
        with torch.no_grad():
            test, truth = batch("test", 7271)
            print("Unseen scan categories noisy/filtered", metrics(test, truth),
                  metrics(restore(model, test), truth), flush=True)
            if parent:
                print("Same scans before adaptation", metrics(restore(teacher, test), truth))
                if all(torch.equal(parent[k], v) for k, v in chosen.items()):
                    print("No accepted scan update. Retained the reference weights.")
    print("independent test (distance MAE, volume IoU, projection IoU):",
          measure(model, device, 4853, anchor=anchor), flush=True)
    if guard is not None:
        print("independent curved test:", measure(model, device, 4853, curved=True, anchor=anchor),
              flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--steps", type=int, default=24000)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--evaluate", action="store_true", help="Compare existing weights")
    parser.add_argument("--adapt", type=Path, help="Fine-tune in a separate output directory")
    parser.add_argument("--scans", type=Path, help="Locally prepared scan fields from records.py")
    parser.add_argument("--curved", action="store_true", help="Evaluate thin, curved objects")
    parser.add_argument("--base-only", action="store_true", help="Evaluate without the specialist")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    parser.add_argument("--patience", type=int, default=0, help="Stop after stale validations")
    parser.add_argument("--offset", type=int, default=0, help="Start a new sample stream")
    parser.add_argument("--contour", action="store_true", help="Supervise sub-voxel zero crossings")
    args = parser.parse_args()
    if not 0 <= args.patience <= 1000:
        parser.error("Invalid patience")
    if args.offset < 0 or args.offset > 10**9 or (args.offset and (args.resume or args.evaluate)):
        parser.error("Set sample offset only for a fresh training run")
    if not 1 <= args.steps <= 1000000:
        parser.error("Specify a positive, bounded training length")
    if args.adapt and (args.resume or args.evaluate):
        parser.error("Use --adapt only when beginning a separate training run")
    if args.evaluate:
        evaluate(args.output, args.device, args.curved, args.base_only)
    else:
        train(args.output, args.steps, args.device, args.resume, args.adapt, args.offset,
              args.contour, args.patience, args.scans)
