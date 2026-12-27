"""Offline text to neural surfaces for Free Flight.

Use Python 3.11 with torch (CUDA by default or --cpu), diffusers==0.35.1, transformers<5,
accelerate, safetensors, numpy, scipy and websockets>=14. Supply a local Diffusers
openai/shap-e directory. For Chinese without a local language model, supply
Helsinki-NLP/opus-mt-zh-en in a sibling translator directory or --translator.
Install sentencepiece and sacremoses in this environment.
Optionally pass --vision with local openai/clip-vit-large-patch14 safetensors
to compare the subject to four views of each candidate before refinement.
By default load a sibling surface/surface.safetensors trained by surface.py if
present. Use --surface for a custom path or --no-surface to disable it.
Use --detail to select a matching thin-object specialist without replacing the base.
No weights are downloaded at runtime. CPU mode uses at most six inference threads.
"""

import argparse
import json
import math
import os
import re
import struct
from collections import OrderedDict
from contextlib import suppress
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic

ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173", "http://tauri.localhost",
           "https://tauri.localhost", "tauri://localhost")


def request(raw):
    if not isinstance(raw, str) or len(raw) > 2048:
        raise ValueError("Invalid local request")
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"subject", "seed"}:
        raise ValueError("Expected a subject and a seed")
    subject, seed = data["subject"], data["seed"]
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 240:
        raise ValueError("Invalid subject")
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("Invalid seed")
    return subject.strip(), seed


def directions(torch, device):
    # Uniform azimuth and approximately uniform solid angle, in model space.
    n = 16
    i = torch.arange(n, device=device)
    h = (2 * i + 1) / n - 1
    r = (1 - h.square()).sqrt()
    angle = i * (math.pi * (3 - math.sqrt(5)))
    return torch.stack((angle.cos() * r, angle.sin() * r, h), dim=-1)


def round_sections(field):
    """Regularize nearly circular solid shafts, leaving open sections alone."""
    import numpy as np

    solid = field > 0
    x, y, z = np.nonzero(solid)
    if not len(z) or np.ptp(z) < 1.5 * max(np.ptp(x), np.ptp(y)):
        return
    # Test the middle of the object first. A tall doorway, a rectangular
    # block or a hollow tube must not become a solid column.
    u, v = np.indices(field.shape[:2])
    low, high = np.quantile(z, [.25, .75])
    mid = (z >= low) & (z <= high)
    cx, cy = x[mid].mean(), y[mid].mean()
    radius = np.hypot(u - cx, v - cy)
    areas = solid.sum(axis=(0, 1))
    disks = radius[:, :, None] ** 2 * np.pi <= areas
    error = (solid ^ disks).sum(axis=(0, 1)) / np.maximum(areas, 1)
    axis = solid[round(cx), round(cy)]
    if np.mean((error < .18) & axis & (areas > 30)) < .44:
        return
    # Average in radial coordinates. Keep height-dependent mouldings and
    # taper, and reduce the correction where rotational symmetry is weak.
    bins = np.rint(radius * 2).astype(int).ravel()
    count = np.bincount(bins)
    valid = np.flatnonzero(count)
    for k in np.flatnonzero(axis & (areas > 20) & (error < .32)):
        row = field[:, :, k]
        profile = np.bincount(bins, weights=row.ravel())[valid] / count[valid]
        balanced = np.interp(radius * 2, valid, profile)
        strength = min(.90, (.32 - error[k]) * 5)
        row += strength * (balanced - row)


def solid_shaft(subject):
    """Use a structural prior only for closed shafts. Open structures are deliberate."""
    return bool(re.search(r"\b(lighthouse|silo|solid column|stone pillar)\b", subject, re.I)
                and not re.search(
                    r"\b(arches|arch|arched|ruins?|broken|open|hollow|stilts?|lattice|pierced|"
                    r"doorway|skeleton|skeletal|legs|bridge|floating)\b", subject, re.I,
                ))


def support(grid):
    """Fit a continuous load-bearing core to the model's own cross sections."""
    import numpy as np
    from scipy import ndimage

    x, y, z = np.nonzero(grid > 0)
    if not z.size or np.ptp(z) < 1.18 * max(np.ptp(x), np.ptp(y)):
        return
    low, high = z.min(), z.max()
    height = high - low
    section = (z > low + .14 * height) & (z < low + .68 * height)
    if not section.any():
        return
    cx, cy = np.median(x[section]), np.median(y[section])
    axis = np.hypot(x - cx, y - cy)
    span = np.arange(low, high + 1)
    profile = np.array([np.percentile(axis[z == k], 94) if np.any(z == k) else 0
                        for k in span])
    radius = np.median(profile[(span > low + .15 * height) & (span < low + .64 * height)])
    if radius < 2 or radius > height * .48:
        return
    u, v = np.indices(grid.shape[:2])
    distance = np.hypot(u - cx, v - cy)
    profile = ndimage.gaussian_filter1d(profile, 1.6)
    for layer, r in zip(span, profile, strict=True):
        t = (layer - low) / height
        if t >= .8:
            break
        # Taper the repair into the lantern / roof. Keep balconies, overhangs
        # and other original geometry outside the shaft.
        inner = max(radius * (.94 - .32 * t), min(r * .93, radius * 1.08))
        inner *= min(1., (.8 - t) / .14)
        row = grid[:, :, layer]
        np.maximum(row, np.clip((inner - distance) * .18, -1., 1.), out=row)


def coherence(field, opening=False):
    """Rank coarse SDFs without a category list or a preference for solid blocks."""
    import numpy as np
    from scipy import ndimage

    if not np.isfinite(field).all():
        return -math.inf
    inside = field > 0
    volume = inside.sum()
    if volume < 20:
        return -math.inf
    labels, count = ndimage.label(inside, ndimage.generate_binary_structure(3, 2))
    sizes = np.bincount(labels.ravel())[1:]
    bounds = np.ptp(np.nonzero(inside), axis=1) + 1
    # Preserve intentional openings and substantial separate parts. Penalise
    # dust, broken sheets and extensive truncation at the edge of the cube.
    dust = sizes[sizes < .012 * volume].sum() / volume
    shell = inside ^ ndimage.binary_erosion(inside)
    boundary = shell.copy()
    boundary[2:-2, 2:-2, 2:-2] = False
    cut = boundary.sum() / max(1, shell.sum())
    fill = volume / np.prod(bounds)
    sheets = max(0., shell.sum() / volume - .68)
    # Reward a readable silhouette in more than one projection.
    views = [inside.any(axis=i) for i in range(3)]
    profile = np.mean([np.std(view.sum(0)) + np.std(view.sum(1)) for view in views])
    loop = 0.
    if opening:
        # A handle or ring needs visible negative space. A tiny one-voxel
        # pinhole is not evidence. Do not cut or invent a hole in the object.
        for view in views:
            gap = ndimage.binary_fill_holes(view) & ~view
            if ndimage.binary_erosion(gap).sum() >= 4:
                loop = .32
                break
    return (loop + min(profile / len(field), .45) + .36 * sizes.max() / volume
            - .014 * min(count - 1, 12) - 3 * dust - 1.8 * cut - sheets
            - max(0., fill - .79) - max(0., .14 - bounds.min() / bounds.max()))


def views(torch, mesh):
    """Shaded previews, including elevated views of flat or winged shapes."""
    points = mesh.verts.float()
    faces = mesh.faces.long()
    colour = torch.stack([mesh.vertex_channels[k].reshape(-1) for k in "RGB"], dim=1)
    # Sample each triangle on a regular barycentric lattice. Resolve depth
    # before filtering so the far side cannot bleed through the front.
    grid = points.new_tensor([(i/6, j/6, 1-(i+j)/6) for i in range(7) for j in range(7-i)])
    tri = points[faces]
    samples = (grid @ tri).flatten(0, 1)
    albedo = (grid @ colour[faces]).flatten(0, 1).clamp(0, 1)
    normals = torch.linalg.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    normals = torch.nn.functional.normalize(normals, dim=-1)
    key = points.new_tensor([-.42, -.5, .76])
    light = (.5 + .58*(normals @ key).abs()).repeat_interleave(len(grid))
    pigment = (albedo * light[:, None]).clamp(0, 1).pow(1/2.2)
    up = points.new_tensor([0., 0., 1.])
    images = []
    for i in range(4):
        a = .46 + i*math.pi/2
        # Opposing pairs share elevation. Include the top silhouette without
        # adding a second CLIP batch or trusting a single flattering angle.
        z = .28 if i % 2 == 0 else .82
        horizontal = math.sqrt(1-z*z)
        eye = points.new_tensor([math.sin(a)*horizontal, -math.cos(a)*horizontal, z])
        right = torch.linalg.cross(up, eye)/horizontal
        axes = torch.stack([right, torch.linalg.cross(right, eye), eye])
        xy = points @ axes[:2].T
        center = (xy.amin(0) + xy.amax(0))*.5
        scale = 196/(xy.amax(0)-xy.amin(0)).max().clamp_min(.001)
        q = samples @ axes.T
        uv = ((q[:, :2]-center)*scale + 112).long().clamp(0, 223)
        addr = uv[:, 0] + 224*uv[:, 1]
        depth = points.new_full((224**2,), -math.inf)
        depth.scatter_reduce_(0, addr, q[:, 2], reduce="amax")
        visible = q[:, 2] == depth[addr]
        pixels = points.new_zeros((224**2, 4))
        pixels[addr[visible], :3] = pigment[visible]
        pixels[addr[visible], 3] = 1
        images.append(pixels.view(224, 224, 4))
    rgba = torch.stack(images).permute(0, 3, 1, 2)
    neighbours = torch.nn.functional.avg_pool2d(rgba, 3, 1, 1)
    filled = torch.where(rgba[:, 3:] > 0, rgba, neighbours)
    return torch.where(filled[:, 3:] > 0, filled[:, :3]/filled[:, 3:].clamp_min(.01), .91)


def candidates(renderer, batch, check, match=None, opening=False):
    """Preview competing shapes at low resolution before full colour extraction."""
    if len(batch) == 1:
        return [batch]
    scores = [-math.inf] * len(batch)

    def inspect_field(_module, args):
        scores[i] = coherence(args[0].float().cpu().numpy(), opening)
        if not math.isfinite(scores[i]):
            raise ValueError("Empty preview")

    hook = renderer.mesh_decoder.register_forward_pre_hook(inspect_field)
    try:
        for i, latent in enumerate(batch.split(1)):
            check()
            try:
                mesh = renderer.decode_to_mesh(latent, latent.device,
                                               grid_size=42, query_batch_size=8192)
            except (ValueError, IndexError):
                scores[i] = -math.inf
                continue
            if match and len(mesh.faces):
                check()
                scores[i] += 12 * match(mesh)
    finally:
        hook.remove()
    order = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
    return [batch[i:i+1] for i in order]


def same_shape(source, candidate):
    """Keep substantial openings even if they occupy little of the silhouette."""
    import numpy as np
    from scipy import ndimage

    if source.shape != candidate.shape or not np.isfinite(candidate).all():
        return False
    source, mask = source > 0, candidate > 0
    volume = source.sum()
    if not volume or not .82 * volume <= mask.sum() <= 1.18 * volume:
        return False
    for axis in range(3):
        a, b = source.any(axis), mask.any(axis)
        if (a & b).sum() < .8 * (a | b).sum():
            return False
        holes, count = ndimage.label(ndimage.binary_fill_holes(a) & ~a)
        if count:
            areas = np.bincount(holes.ravel())[1:]
            filled = np.bincount(holes[b], minlength=count + 1)[1:]
            if np.any((areas >= 9) & (filled > areas * .65)):
                return False
    return True


def smooth(grid):
    import numpy as np
    from scipy import ndimage

    # Bridge only narrow fissures, without filling intentional doors, arches
    # or ring interiors. Keep the exterior negative for a watertight boundary.
    brush = ndimage.iterate_structure(ndimage.generate_binary_structure(3, 1), 2)
    closed = ndimage.grey_closing(grid, footprint=brush)
    # Give thin members and concave detail a smaller filter radius. Limit
    # strong closing to cracks with material on several sides.
    occupancy = ndimage.uniform_filter((grid > 0).astype(np.float32), size=5)
    repair = np.clip((occupancy - .28) * 2.4, .0, .88)
    grid = grid + repair * (closed - grid)
    fine = ndimage.gaussian_filter(grid, sigma=.56)
    soft = ndimage.gaussian_filter(grid, sigma=.98)
    weight = np.clip((occupancy - .18) * 2.1, 0., 1.)
    return fine + weight * (soft - fine)


def struts(grid, labels, volumes):
    """Restore missing thin supports only between two measured, stacked wings."""
    import numpy as np
    from scipy import ndimage

    if len(volumes) < 2:
        return
    lower, upper = np.argsort(volumes)[-2:][::-1] + 1
    if volumes[upper - 1] < volumes.sum() * .1:
        return
    wing = labels == upper
    xy = np.argwhere(wing.any(axis=2))
    if len(xy) < 4:
        return
    axis = np.linalg.eigh(np.cov(xy.T))[1][:, -1]
    across = xy @ axis
    span = np.ptp(across)
    if (span < .54 * len(grid) or np.ptp(xy @ [-axis[1], axis[0]]) > span * .44
            or np.ptp(np.nonzero(wing)[2]) > .16 * span):
        return
    # Pick contacts well inside both footprints, not on a wingtip. A failed
    # match on either side leaves the field untouched for normal rejection.
    body = labels == lower
    depth = grid.shape[2]
    top = depth - 1 - body[:, :, ::-1].argmax(axis=2)
    bottom = wing.argmax(axis=2)
    gap = bottom - top
    contact = (body.any(axis=2) & wing.any(axis=2) & (gap > 0) & (gap < .21 * span))
    radius = ndimage.distance_transform_edt(contact)
    offset = (across - (across.max() + across.min()) * .5) / span
    supports = []
    for sign in (-1, 1):
        options = xy[(sign * offset > .20) & (sign * offset < .40)]
        if not len(options):
            return
        margins = radius[tuple(options.T)]
        if margins.max() < 2:
            return
        x, y = options[margins.argmax()]
        supports.append((x, y, top[x, y], bottom[x, y]))
    # On a one-voxel sheet a change of height by one cell leaves diagonal
    # contacts that open into cracks during triangulation. Interpolate the
    # measured centre line locally, keeping a minimum thickness only inside
    # the thin sheet. Do not smooth across the gap or flatten the fuselage.
    for layer in (wing, body):
        plane = layer.sum(axis=(0, 1)).argmax()
        a, b = max(1, plane-3), min(depth-1, plane+4)
        section = layer[:, :, a:b]
        sheet = section.any(axis=2)
        holes, _ = ndimage.label(ndimage.binary_fill_holes(sheet) & ~sheet)
        small = np.bincount(holes.ravel()) < .008 * span**2
        interior = sheet | ((holes > 0) & small[holes])
        heights = np.arange(b-a)
        mid = (section * heights).sum(axis=2) / section.sum(axis=2).clip(min=1)
        weight = ndimage.gaussian_filter(sheet.astype(float), 1.5)
        centre = ndimage.gaussian_filter(mid, 1.5) / weight.clip(min=1e-6)
        use = interior & (weight > .12)
        band = grid[:, :, a:b]
        surface = 1.06 - abs(heights - centre[use, None])
        band[use] = np.maximum(band[use], surface)
    dx, dy = np.ogrid[-1:2, -1:2]
    rod = (1.22 - np.hypot(dx, dy))[:, :, None]
    for x, y, a, b in supports:
        patch = grid[x-1:x+2, y-1:y+2, a:b+1]
        np.maximum(patch, rod, out=patch)


def connected(grid, labels, volumes):
    """Check the final resolution. Do not weld parts across real openings."""
    import numpy as np
    from scipy import ndimage

    # Only group almost touching parts for this measurement. Never write the
    # dilated mask back into the model: handles and latticework must stay open.
    filled = labels > 0
    if len(volumes) == 1:
        return
    clusters, n = ndimage.label(ndimage.binary_dilation(filled))
    if n <= 1:
        return
    size = np.bincount(clusters[filled])
    main = size.argmax()
    if size[main] < .88 * size.sum():
        raise ValueError("fragmented")
    # Remove detached flecks without fitting the output envelope to them.
    bits = filled & (clusters != main)
    grid[bits] = -np.maximum(grid[bits], 1e-5)


def refine(field, shaft=False, denoise=None, whole=False, braced=False):
    """Repair the continuous field before triangulation and colour sampling."""
    import numpy as np
    from scipy import ndimage

    source = field.detach().float().cpu().numpy()
    if not np.isfinite(source).all():
        raise ValueError("Invalid distance field")
    grid = None
    if denoise is not None:
        import torch

        solid = getattr(denoise, "solid", None)
        for apply in ((solid, denoise) if shaft else (denoise, solid)):
            if apply is None:
                continue
            with suppress(torch.cuda.OutOfMemoryError):
                predicted = apply(field)
                if predicted is not None:
                    candidate = predicted.detach().float().cpu().numpy()
                    if same_shape(source, candidate):
                        grid = candidate.copy()
                        break
    if grid is None:
        grid = smooth(source)
    if shaft:
        support(grid)
        round_sections(grid)
    grid[[0, -1], :, :] = grid[:, [0, -1], :] = grid[:, :, [0, -1]] = -1
    labels, n = ndimage.label(grid > 0)
    if not n:
        raise ValueError("Empty surface")
    volumes = np.bincount(labels.ravel())[1:]
    if whole and braced and n > 1:
        struts(grid, labels, volumes)
        labels, n = ndimage.label(grid > 0)
        volumes = np.bincount(labels.ravel())[1:]
    # Retain meaningful separate parts. Suppress only isolated voxel debris.
    small = np.r_[False, volumes < max(6, volumes.max() * .002)]
    debris = small[labels]
    grid[debris] = -np.maximum(grid[debris], 1e-5)
    if whole:
        labels[debris] = 0
        if not labels.any():
            raise ValueError("fragmented")
        connected(grid, labels, volumes)
    return field.new_tensor(grid)


def polish(torch, points, faces, colours):
    """Non-shrinking mesh relaxation and colour-aware surface denoising."""
    links = torch.cat((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]])).long()
    src, dst = torch.cat((links, links.flip(1))).T
    degree = torch.bincount(src, minlength=len(points)).clamp_min(1)[:, None]
    for weight in (.48, -.49) * 4:
        mean = torch.zeros_like(points).index_add_(0, src, points[dst]) / degree
        points = points + weight * (mean - points)
    # Dampen texture speckle within a material without smearing colour edges.
    for _ in range(2):
        delta = colours[dst] - colours[src]
        delta *= torch.exp(-18 * delta.square().sum(dim=1, keepdim=True))
        colours = colours + .65 * torch.zeros_like(colours).index_add_(0, src, delta) / degree
    return points, colours


def pigment(torch, surface, subject):
    """Recover a requested hue on grey materials without flattening shading."""
    palette = {
        "turquoise": (.027, .66, .58), "jade": (.07, .59, .33),
        "emerald": (.035, .64, .23), "amber": (1., .38, .03),
        "violet": (.5, .09, .94), "purple": (.49, .1, .84), "blue": (.09, .33, 1.),
        "pink": (1., .28, .52), "crimson": (.83, .024, .105), "gold": (1., .53, .08),
        "copper": (.91, .33, .13), "red": (.91, .065, .043), "green": (.09, .62, .13),
    }
    tokens = set(re.findall(r"[a-z]+", subject.split(",")[0].lower()))
    if tokens & {"without", "no", "not", "rainbow", "multicolored"}:
        return surface
    if "golden" in tokens:
        tokens.add("gold")
    paints = [color for name, color in palette.items() if name in tokens]
    if len(paints) != 1:
        return surface
    light = surface.amax(dim=1, keepdim=True)
    grey = surface.amin(dim=1, keepdim=True)/light.clamp_min(.01)
    weight = (.77*grey.square()*(1-light.clamp(0, 1).pow(4))).clamp(0, .77)
    tint = surface.new_tensor(paints[0])
    return torch.lerp(surface, tint*(light*1.19+.035).clamp_max(1), weight)


def appearance(torch, teacher, points, surface, seed, check):
    """Distil fine NeRF queries into a per-surface, eight-unit view decoder.

    Direction means camera to surface. Keep the stable STF albedo and learn
    bounded logit residuals. No dependency on the user's flight or images.
    """
    device = points.device
    rays = directions(torch, device)
    samples = []
    with torch.no_grad():
        for ray in rays:
            check()
            values = []
            for pos in points.split(4096):
                batch = pos[None].to(teacher.dtype)
                result = teacher(position=batch, direction=ray.to(batch).expand_as(batch),
                                 ts=None, nerf_level="fine", rendering_mode="nerf")
                values.append(result.channels[0].float())
            samples.append(torch.cat(values))
        rgb = torch.stack(samples).clamp(.01, .99)
        if not torch.isfinite(rgb).all():
            raise ValueError("Invalid radiance")
        # Transfer view variation but prevent it from obliterating base colour.
        base = torch.logit(surface.clamp(.01, .99))
        # Diffusers decodes STF vertex colours in linear light. The NeRF
        # colour head returns sRGB, so fit both in the same linear space.
        linear = torch.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055).pow(2.4))
        residual = torch.logit(linear.clamp(.01, .99))
        target = (residual - residual.mean(dim=0)).clamp(-1.4, 1.4)
    gen = torch.Generator(device=device).manual_seed(seed)
    features = torch.randn((len(points), 8), device=device, generator=gen) * .3
    incoming = torch.randn((8, 3), device=device, generator=gen) * .55
    outgoing = torch.randn((8, 3), device=device, generator=gen) * .08
    params = [p.requires_grad_() for p in (features, incoming, outgoing)]
    opt = torch.optim.Adam(params, lr=.04)
    # Keep four unseen directions for the quality gate.
    train = torch.arange(16, device=device) % 4 != 0

    def predict(dirs):
        return torch.tanh(features[None] + (dirs @ incoming.T)[:, None, :]) @ outgoing

    best_loss, best = None, None
    for step in range(96):
        check()
        opt.zero_grad(set_to_none=True)
        loss = (predict(rays[train]) - target[train]).square().mean()
        loss.backward()
        opt.step()
        if step % 12 == 11:
            with torch.no_grad():
                err = (predict(rays[~train]) - target[~train]).square().mean().item()
                if math.isfinite(err) and (best_loss is None or err < best_loss):
                    best_loss, best = err, [p.detach().clone() for p in params]
    if best is None:
        raise ValueError("No stable surface decoder")
    features, incoming, outgoing = best
    # If a material is effectively diffuse, keep its neural surface colours
    # instead of introducing unsupported view-dependent flicker.
    if best_loss >= target[~train].square().mean().item():
        outgoing.zero_()
    return base, features, incoming, outgoing


def tower_profile(subject):
    """Only regularize a conventional, explicitly requested tower."""
    if re.search(r"\b(ruin\w*|floating|hollow|open|broken|abstract|surreal|bridge|"
                 r"sculpture|fantasy|turbine|pierced|skeletal|upside.down|without|no)\b",
                 subject, re.I):
        return None
    if re.search(r"\bwindmill\b", subject, re.I) and not re.search(
        r"\b(toy|paper|pinwheel|miniature|modern|futuristic|electric|offshore|"
        r"alien|tiny|cartoon|mechanical|heart|animal|inverted|powered)\b", subject, re.I
    ) and (re.fullmatch(r"(?:(?:a|an|the|blue|red|brown|green|golden|white|black|small|large|"
                        r"wooden|old|stone|brick|wind-powered) )*windmill[.]?",
                        subject.split(",")[0].strip(), re.I) or
           re.search(r"\b(dutch|traditional|masonry|sails|stucco)\b", subject, re.I)):
        return "mill"
    if solid_shaft(subject) and re.search(r"\blighthouse\b", subject, re.I):
        return "beacon"
    return None


def architecture(torch, points, colours, subject, seed):
    """Fit straight walls and preserve fine members below the diffusion grid.

    The decoded height sections determine the footprint, taper and palette.
    Every component has closed faces. Keep the view-dependent neural decoder
    and the existing single bounded asset contract on both CPU and GPU.
    """
    import numpy as np
    from scipy.spatial import cKDTree

    mill = tower_profile(subject) == "mill"
    cloud = points.cpu().numpy()
    lo, hi = cloud.min(axis=0), cloud.max(axis=0)
    dims = np.maximum(.002, hi - lo)
    local = (cloud - lo) / dims - [.5, .5, 0.]
    radius = np.linalg.norm(local[:, :2] * dims[:2], axis=1) / dims[2]

    def section(at):
        sample = radius[np.abs(local[:, 2] - at) < .095]
        return float(np.median(sample)) if sample.size else .16

    foot = float(np.clip(section(.2), .16 if mill else .104, .205 if mill else .157))
    neck = foot * float(np.clip(section(.67) / max(.01, section(.2)), .59, .81))
    eaves = .77 if mill else .735
    white = re.search(r"\bwhite\b", subject, re.I)
    wall = (.94, .92, .84) if white else (.85, .765, .574)
    cap = (.47, .052, .021) if re.search(r"\bred\b", subject, re.I) else (.061, .082, .094)
    if re.search(r"\b(blue|azure|cobalt)\b", subject, re.I):
        cap = (.029, .14, .37)
        if not white and not re.search(r"blue[ -](roof|top|cap|sails)", subject, re.I):
            wall = (.04, .26, .57)
    wood, glass = (.121, .053, .023), (.026, .112, .19)
    trim, bronze = (.89, .838, .68), (.26, .157, .051)
    xyz, faces, paint = [], [], []

    def band(bottom, top, a, b, colour):
        start = len(xyz)
        sides = 44
        for j in range(sides):
            t = j * math.tau / sides
            c, s = math.cos(t), math.sin(t)
            xyz.extend(((a*c, a*s, bottom), (b*c, b*s, top)))
            paint.extend((colour, colour))
            m, n = start + j*2, start + (j+1) % sides*2
            faces.extend(((m, n, m+1), (m+1, n, n+1)))
        for j in range(1, sides-1):
            k = start + 2*j
            faces.extend(((start, k+2, k), (start+1, k+1, k+3)))

    def beam(x, y, z, w, d, h, colour, tilt=0., yaw=0.):
        start = len(xyz)
        c, s = math.cos(tilt), math.sin(tilt)
        u, v = math.cos(yaw), math.sin(yaw)
        for j in range(8):
            dx = w*(.5 if j & 1 else -.5)
            dy = d*(.5 if j & 2 else -.5)
            dz = h*(.5 if j & 4 else -.5)
            ex = x+c*dx-s*dz
            xyz.append((u*ex-v*(y+dy), v*ex+u*(y+dy), z+s*dx+c*dz))
            paint.append(colour)
        for a, b, c, d in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4),
                           (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)):
            faces.extend(((start+a, start+b, start+c), (start+c, start+d, start+a)))

    def width(z):
        return foot + (neck-foot)*z/eaves

    band(0., .045, foot*1.08, foot*1.056, wood)
    band(.042, eaves, width(.042), neck, wall)
    band(eaves-.024, eaves+.012, neck*1.22, neck*1.22, wood)
    for j in range(4):
        yaw = j*math.pi/2
        beam(0., -width(.092), .093, .064, .021, .104, wood, yaw=yaw)
        for z in (.247, .432, .617):
            if mill and not j and z > .5:
                continue
            r = width(z)
            beam(0., -r, z, .057, .023, .076, trim, yaw=yaw)
            beam(0., -r-.012, z, .045, .007, .063, glass, yaw=yaw)
            beam(0., -r-.017, z, .004, .005, .065, wood, yaw=yaw)
            beam(0., -r-.017, z, .047, .005, .005, wood, yaw=yaw)

    if mill:
        band(eaves+.009, .846, neck*1.3, neck*1.1, cap)
        band(.844, .956, neck*1.105, .016, cap)
        hub, reach = .596, .366
        front = -foot*1.16
        beam(0., front*.67, hub, .053, -front*.91, .053, bronze)
        phase = .46 + .36*(seed % 997)/996
        number = re.search(r"\b([3-8]|three|four|five|six|seven|eight)[ -](?:blades?|sails?)\b",
                           subject, re.I)
        names = ("three", "four", "five", "six", "seven", "eight")
        count = 4
        if number:
            value = number[1].lower()
            count = int(value) if value.isdigit() else 3 + names.index(value)
        for i in range(count):
            t = phase + i*math.tau/count

            def sail(r, offset, width, thick, length, colour, depth, t=t):
                x = offset*math.cos(t)-r*math.sin(t)
                z = hub+offset*math.sin(t)+r*math.cos(t)
                beam(x, front-depth, z, width, thick, length, colour, t)

            sail(reach*.5, 0., .015, .016, reach, wood, .002)
            sail(.23, .033, .059, .006, .257, trim, 0.)
            sail(.23, .064, .006, .011, .26, wood, .003)
            for k in range(8):
                sail(.104+k*.036, .033, .066, .006, .005, wood, .008)
    else:
        band(.744, .878, neck*.85, neck*.85, (.998, .603, .129))
        band(.875, .902, neck*1.25, neck*1.25, bronze)
        band(.9, .992, neck*1.32, .009, cap)
        band(.79, .8, neck*1.18, neck*1.18, bronze)
        for j in range(12):
            beam(0., -neck*1.13, .769, .007, .008, .06, bronze, yaw=j*math.pi/6)
            if j % 2 == 0:
                beam(0., -neck*.87, .81, .009, .01, .137, wood, yaw=j*math.pi/6)
        if re.search(r"red (?:stripe|band)|red.and.white", subject, re.I):
            band(.491, .552, width(.491)+.002, width(.552)+.002, (.744, .025, .017))

    mesh = np.asarray(xyz)
    scale = min(1.84, max(1., dims[2]))
    projected = (mesh - [0., 0., .5])*scale
    _, nearest = cKDTree(local).query(mesh, k=5)
    learned = colours.cpu().numpy()[nearest].mean(axis=1)
    shade = np.array(paint)
    plaster = np.all(shade == wall, axis=1)
    shade[plaster] = .68*shade[plaster] + .32*learned[plaster]
    shade *= .91 + .16*learned.mean(axis=1, keepdims=True)
    indices = torch.tensor(faces, device=points.device, dtype=torch.long)
    return points.new_tensor(projected), indices, colours.new_tensor(shade)


def conifer(torch, points, colours, seed):
    """Fit branch whorls to the decoded crown, retaining lean, colour and profile."""
    import numpy as np

    cloud = points.cpu().numpy()
    low, high = cloud.min(0), cloud.max(0)
    width, depth, height = high - low
    if height < max(width, depth) or min(width, depth) < .09*height:
        return
    rng = np.random.default_rng(seed)
    level = (cloud[:, 2]-low[2])/height
    rgb = colours.cpu().numpy()
    xyz, faces, tint = [], [], []

    def spray(start, end, radius, tone):
        # Taper the tip and vary the outer silhouette without alpha cards.
        k = len(xyz)
        delta = end-start
        along = delta / np.linalg.norm(delta)
        across = np.cross(along, [0., 0., 1.] if abs(along[2]) < .95 else [1., 0., 0.])
        across /= np.linalg.norm(across)
        up = np.cross(along, across)
        xyz.extend((start, end))
        tint.extend((tone*.63, tone*1.32))
        for n in range(6):
            a = n*math.tau/6
            pos = start+.44*delta+radius*(across*math.cos(a)+up*math.sin(a))
            xyz.append(pos)
            tint.append(tone*(.95+.24*math.sin(a)))
            i, j = k+2+n, k+2+(n+1)%6
            faces.extend(((k,j,i), (k+1,i,j)))

    middle = np.median(cloud[:, :2], axis=0)
    foot = np.r_[middle, low[2]]
    spray(foot - [0, 0, .17*height], foot + [0, 0, .91*height],
          .028*height, np.array([.17, .084, .036]))
    for i in range(16):
        t = .17+.8*i/15
        band = np.abs(level-t) < .066
        if band.sum() < 6:
            continue
        centre = .55*middle+.45*np.median(cloud[band, :2], axis=0)
        sample = cloud[band, :2]-centre
        hue = np.clip(np.median(rgb[band], axis=0), .016, .67)
        colour = .47*hue+.53*np.array([.032, .18+.08*t, .066])
        for j in range(11):
            angle = (j+rng.uniform(-.18,.18))*math.tau/11+i*2.4
            axis = np.array([math.cos(angle), math.sin(angle)])
            extent = np.percentile(sample@axis, 96)
            r = np.clip(extent, .042*height, (.49-.34*t)*height)*rng.uniform(.8,1.15)
            stem = np.r_[centre, low[2]+(t+rng.uniform(-.018,.018))*height]
            tip = stem + np.r_[axis*r, r*(.29*t-.37+rng.uniform(-.14,.13))]
            leaf = colour*rng.uniform(.77,1.38)
            spray(stem, tip, r*.26, leaf)
            for side in (-1, 1):
                tangent = side*np.array([-axis[1], axis[0]])
                for u in (.47,.71,.89):
                    start = stem+(tip-stem)*(u-.29)
                    end = stem+(tip-stem)*u+np.r_[tangent*r*(.48-.31*u), r*rng.uniform(.04,.22)]
                    spray(start, end, r*(.17-.076*u), leaf*rng.uniform(.77,1.32))
    if len(xyz)<2000:
        return
    mesh = np.asarray(xyz)
    mesh[:, 2] = np.clip(mesh[:, 2], low[2], high[2])
    return (points.new_tensor(mesh), torch.tensor(faces, device=points.device, dtype=torch.long),
            colours.new_tensor(np.clip(tint, .01, .98)))


def profile(subject):
    """Only constrain a single, unmodified silhouette. Hybrids keep the free-form decoder."""
    if re.fullmatch(r"(?:(?:an?|amber|clockwork|mechanical|golden|brass|copper|silver|blue|"
                    r"emerald|crystal|glass|glowing) )*(?:dragonfly|damselfly)"
                    r"(?:, \w+ form with [a-z ]+)?[.]?", subject, re.I):
        return "wings"
    noun = re.fullmatch(
        r"(?:(?:an?|blue|azure|crystal|glass|gold(?:en)?|silver|brass|copper|"
        r"bronze|vintage|antique) )*"
        r"(seahorse|gramophone|phonograph)(?:, \w+ form with [a-z ]+)?[.]?", subject, re.I,
    )
    if noun:
        return "curl" if noun[1].lower() == "seahorse" else "bell"


def sweep(torch, points, colours, kind, seed):
    """Fit curved silhouettes missing from low-resolution fields.

    Sweep a variable cross section along a planar spine. The dimensions and
    pigmentation come from the decoded mesh. Each sweep is a closed shell.
    """
    import numpy as np
    from scipy.spatial import cKDTree

    cloud = points.cpu().numpy()
    extent = np.ptp(cloud, axis=0)
    unit = max(float(extent.max()), .002)
    wide = float(np.clip(max(extent[:2])/unit, .32, .98))
    deep = float(np.clip(min(extent[:2])/unit, .12, .88))
    rng = np.random.default_rng(seed)
    verts, tint, tris = [], [], []
    count = 40
    theta = np.arange(count)*math.tau/count
    c, s = np.cos(theta), np.sin(theta)

    def tube(rows, rgb, *, depth=1., y=0., square=False, bell=False):
        path = np.asarray(rows)
        tangent = np.gradient(path[:, :2], axis=0)
        tangent /= np.maximum(np.linalg.norm(tangent, axis=1, keepdims=True), 1e-8)
        if bell:
            # Fold the lip back on itself. Follow the same normals on the
            # inside so the opening stays hollow when viewed from the front.
            path = np.vstack([path, path[::-1]])
            path[len(rows):, 2] *= .92
            tangent = np.vstack([tangent, tangent[::-1]])
        start = len(verts)
        shape = (c**8+s**8)**(-.125) if square else np.ones(count)
        for i, ((x, z, r), (tx, tz)) in enumerate(zip(path, tangent, strict=True)):
            ring = len(verts)
            radius = r*shape
            if bell:
                radius *= 1.+.041*np.cos(10*theta)*(r/path[:, 2].max())**2
            px, py = x+tz*radius*c, y+radius*s*depth
            pz = z-tx*radius*c
            if bell:
                px, py = .25+.8*(px-.25)-.6*py, .6*(px-.25)+.8*py
            verts.extend(np.stack((px, py, pz), axis=1))
            light = (.54 if bell and i>=len(rows) else 1.)*(.93+.07*np.cos(theta*10))
            tint.extend(light[:, None]*rgb)
            if i:
                for j in range(count):
                    a, b = ring+j, ring+(j+1)%count
                    tris.extend(((a-count, b-count, a), (a, b-count, b)))
        end = len(verts)-count
        for j in range(1, count-1):
            tris.extend(((start, start+j+1, start+j), (end, end+j, end+j+1)))

    gold = (.98, .54, .13)
    dark = (.038, .021, .018)
    if kind == "wings":
        # Fit the thorax and venation in a local plane before tilting the
        # sculpture toward nearby observers. Veins meet the body at the root.
        length = .55+.33*wide
        pad = .033+.018*deep
        shell = np.maximum(np.median(colours.cpu().numpy(), axis=0), .13)
        shell = shell/shell.max()*.83
        tube([(0, -.46*length, .008), (0, -.37*length, .019),
              (0, .035, .033), (0, .085, pad), (0, .18, pad), (0, .22, .027)], shell)
        for u in np.linspace(-.38*length, .015, 8):
            r = .027+.016*u/length
            tube([(0, u, r), (0, u+.009, r)], gold)
        for side in [-1, 1]:
            tube([(.033*side, .239+t*.041, .044*math.sqrt(1-t*t))
                  for t in np.linspace(-.995, .995, 11)], dark)
        for row, (base, angle, chord) in enumerate([(.15, .41, .051), (.101, -.34, .068)]):
            span = .43+(.08 if not row else .015)*wide
            for side in [-1, 1]:
                blade = []
                for t in np.linspace(0., 1., 24):
                    r = .005+chord*(math.sin(math.pi*t)**.59)*(.6+t*.76)
                    blade.append((side*t*span, base+angle*span*t+.031*t*t, r))
                tube(blade, .5*shell+.5*np.array([1., .73, .31]), depth=.18)
                for edge in [-.94, 0., .94]:
                    tube([(x, z+r*edge, .0032) for x, z, r in blade], gold,
                         y=-.004 if edge else -.008)
                for j in range(5, 22, 4):
                    x, z, r = blade[j]
                    tube([(x, z-.87*r, .002), (x+.017*side, z+.87*r, .002)], gold, y=-.009)
        pitch = rng.uniform(.68, .93)
        verts = [(x, y*math.cos(pitch)+z*math.sin(pitch),
                  z*math.cos(pitch)-y*math.sin(pitch)) for x, y, z in verts]
    elif kind == "bell":
        wood = (.29, .084, .033)
        width = .26+.11*wide
        thickness = .68+.26*deep
        tube([(0, 0, width), (0, .045, width), (0, .059, width-.03),
              (0, .22, width-.03), (0, .237, width), (0, .268, width)],
             wood, square=True, depth=thickness)
        tube([(0, .20, width-.026), (0, .214, width-.026)], gold, square=True, depth=thickness)
        tube([(-.054, .267, .205), (-.054, .287, .205)], dark)
        tube([(-.054, .286, .074), (-.054, .291, .074)], gold)
        tube([(.25, .261, .049), (.25, .365, .042)], gold)
        reach = .52+.14*wide
        arc = [(.25+.09*math.sin(t), .35+.094*math.sin(t*.5)+.16*t, .039+.008*t)
               for t in np.linspace(0, 1.6, 18)]
        first, top, radius = arc[-1]
        arc.extend((first-reach*t, top+.21*t, radius+(.176+.056*deep)*t**2.6)
                   for t in np.linspace(.018, 1, 30))
        tube(arc, (.94, .39+.11*rng.random(), .078), bell=True)
    else:
        # A narrow coiling tail, an arched neck and a forward pointing snout.
        tone = np.maximum(np.median(colours.cpu().numpy(), axis=0), .15)
        shell = tone/tone.max()*.67
        stretch = .74+.57*wide
        belly = .083+.032*deep
        spiral = [(stretch*(.13+r*math.cos(t)), .17+r*math.sin(t), .007+.20*r)
                  for t in np.linspace(-math.pi, math.pi, 56) for r in [.094+.019*t]]
        spine = [(-.031, .225, .047), (-.043, .31, .061), (-.087, .44, belly),
                 (-.094, .53, belly*1.13), (-.047, .64, .087), (.024, .74, .068),
                 (.006, .805, .076), (-.06, .86, .089), (-.145, .85, .091),
                 (-.20, .811, .04), (-.29, .754, .027), (-.312, .742, .035)]
        from scipy.interpolate import PchipInterpolator

        curve = np.asarray([(x*stretch, z, r) for x, z, r in spine])
        interp = PchipInterpolator(np.arange(len(spine)), curve)
        tube(spiral+list(interp(np.linspace(0, len(spine)-1, 60))), shell, depth=.73+.44*deep)
        for side in [-1, 1]:
            for radius, shade, offset in [(.031, gold, .061), (.018, dark, .079)]:
                tube([(-.141*stretch, .873+radius*t, radius*math.sqrt(1-t*t))
                      for t in np.linspace(-.99, .99, 9)], shade, y=side*offset)
        for i, (x, z, r) in enumerate(spine[1:9]):
            tube([(x*stretch+r*.48, z, .029), (x*stretch+r*1.5, z+.05+.02*rng.random(), .003)],
                 shell*(.73+.23*(i%2)), depth=.61)

    mesh = np.asarray(verts)
    mesh = (mesh-(mesh.max(0)+mesh.min(0))*.5)*(unit/np.ptp(mesh, axis=0).max())
    mesh += (cloud.max(0)+cloud.min(0))*.5
    _, index = cKDTree(cloud).query(mesh)
    pigment = np.asarray(tint)*.83+.17*colours.cpu().numpy()[index]
    return (points.new_tensor(mesh), points.new_tensor(tris, dtype=torch.long),
            colours.new_tensor(np.clip(pigment, .01, .98)))


def fits_packet(vertices, faces):
    # DDNR layout shared by WebGL, the desktop world store and world imports.
    # The individual vertex and index limits alone can exceed the byte limit.
    return (4 <= vertices <= 48000 and 4 <= faces <= 96000 and
            216 + 56*vertices + 6*faces <= 3_200_000)


def encode(torch, renderer, latent, seed, check, shaft=False, subject="", denoise=None):
    whole = not tower_profile(subject) and not re.search(
        r"\b(group|assembly|set of|several|multiple|pair|swarm|flock|cluster|fragments|"
        r"scattered|separate|exploded|shattered|archipelago|constellation)\b", subject, re.I,
    )
    braced = bool(re.search(r"\bbi[ -]?plane\b", subject, re.I) and not re.search(
        r"\b(broken|detached|without|unbraced|no|disassembled|floating wings|perforated|holes?)\b",
        subject, re.I,
    ))
    with torch.no_grad():
        def clean(_module, args):
            check()
            return (refine(args[0], shaft, denoise, whole, braced), *args[1:])

        hook = renderer.mesh_decoder.register_forward_pre_hook(clean)
        try:
            resolution = 84 if latent.device.type == "cpu" else 108
            for _ in range(3):
                mesh = renderer.decode_to_mesh(latent, latent.device, grid_size=resolution,
                                               query_batch_size=8192)
                v, f = len(mesh.verts), len(mesh.faces)
                if fits_packet(v, f) or resolution <= 72:
                    break
                # Surface area scales quadratically with linear resolution.
                # Preserve detail when only just over the interchange limit.
                scale = max(v/48000, f/96000, (216 + 56*v + 6*f)/3_200_000, 1)
                resolution = max(72, int(resolution*.97/math.sqrt(scale)))
        finally:
            hook.remove()
        points = mesh.verts.float()
        faces = mesh.faces
        if not fits_packet(len(points), len(faces)):
            raise ValueError("Unsupported surface complexity")
        if faces.min() < 0 or faces.max() >= len(points):
            raise ValueError("Invalid triangles")
        colours = torch.stack([mesh.vertex_channels[k].reshape(-1) for k in "RGB"], dim=1).float()
        if not torch.isfinite(points).all() or not torch.isfinite(colours).all():
            raise ValueError("Invalid surface")
        points, colours = polish(torch, points, faces, colours)
        if feature := profile(subject):
            check()
            points, faces, colours = sweep(torch, points, colours, feature, seed)
        elif tower_profile(subject):
            check()
            points, faces, colours = architecture(torch, points, colours, subject, seed)
        elif re.search(r"\b(?:pine|spruce|fir) tree\b", subject, re.I) and not re.search(
                r"\b(?:snow|snowy|bonsai|fantasy|metal|glass|dead|bare|sculpture|purple|pink)\b",
                subject, re.I):
            check()
            crown = conifer(torch, points, colours, seed)
            if crown:
                points, faces, colours = crown
        lo, hi = points.amin(0), points.amax(0)
        span = hi - lo
        if span.min() < .002 or span.max() > 3:
            raise ValueError("Degenerate surface")
    if not fits_packet(len(points), len(faces)):
        raise ValueError("Unsupported surface complexity")
    base, features, incoming, outgoing = appearance(
        torch, renderer.mlp, points, pigment(torch, colours, subject), seed, check
    )
    # Three coordinates are east, up, minus north. Rotate both the geometry
    # and the input weights so directional appearance follows instance yaw.
    xyz = (points - lo) / span - .5
    pos = torch.stack((xyz[:, 0], xyz[:, 2], -xyz[:, 1]), dim=-1)
    weights = torch.stack((incoming[:, 0], incoming[:, 2], -incoming[:, 1]), dim=-1)
    params = torch.cat((span, weights.flatten(), outgoing.flatten()))
    vertices = torch.cat((pos, base, features), dim=-1)
    header = struct.pack("<4sII", b"DDNR", len(points), faces.numel())
    return b"".join((header, params.cpu().numpy().astype("<f4").tobytes(),
                     vertices.cpu().numpy().astype("<f4").tobytes(),
                     faces.cpu().numpy().astype("<u2").tobytes()))


def translate(subject, convert):
    # Marian can silently drop the subject when the district's English style
    # follows a Chinese noun. Translate the description before adding the style.
    match = re.search(r"[,，]\s*(?=[a-zA-Z][\x20-\x7e]*$)", subject)
    text = subject[:match.start()] if match else subject
    suffix = ", " + subject[match.end():] if match else ""
    text = re.sub(r"^(?:星空|极光|月光|晚霞|夕阳|阳光)下的", "", text.strip())
    value = convert(text).strip().rstrip(".。")
    if not value or re.search(r"[\u3400-\u9fff]", value):
        raise ValueError("translation")
    # Short colour compounds can be mistranslated as possessive names.
    if re.match(r"^(?:一[只个座台架枚])?(?:琥珀|翡翠|珊瑚|紫罗兰|玫瑰|薄荷|金|银)", text):
        value = re.sub(r"\b(amber|jade|coral|violet|rose|mint|gold|silver)['’]s\b",
                       r"\1", value, flags=re.I)
    if not re.search(r"群|多只|一对|几只|成片|许多|很多|[2-9]只", text):
        value = re.sub(r"\b(\w+fl)ies\b", r"\1y", value, flags=re.I)
    # Preserve the model's modifiers. Only repair ambiguous nouns when the
    # source actually names that object; never rewrite a related English word
    # in a different prompt. The geometry still comes from the text prior.
    terms = (
        ("双翼飞机", r"(?:double|two)[ -]wing(?:ed)? (?:aircraft|airplane|plane)", "biplane"),
        ("热气球", r"hot balloons?", "hot air balloon"),
        ("蝠鲼", r"(?:thugs?|gills?|bats?)", "manta ray"),
        ("沙漏", r"(?:leaks?|sand leakage|hour[ -]glass)", "hourglass"),
        ("留声机", r"(?:recorder|phonograph|record player)", "gramophone"),
        ("千纸鹤", r"(?:paper )?crane", "origami crane"),
        ("海马", r"(?:seal|sea horse)", "seahorse"),
        ("天文仪", r"astronomer", "armillary sphere"),
        ("万花筒", r"(?:magnolia|macaroni|max)", "kaleidoscope"),
        ("绿松石", r"green pine[ -]stone", "turquoise"),
    )
    for source, mistake, noun in terms:
        if source in text and noun not in value.lower():
            value = re.sub(rf"\b{mistake}\b", noun, value, count=1, flags=re.I)
    if "珐琅" in text and "enamel" not in value.lower():
        value = "enamel " + re.sub(r"^(?:a|an) ", "", value, flags=re.I)
    return value + suffix


def frame(raw):
    """A short UTF-8 noun and one upright 96 by 54 RGBA sensor frame."""
    if not isinstance(raw, bytes):
        raise ValueError("frame")
    label, _, data = raw.partition(b"\n")
    name = label.decode("utf-8").strip()
    if len(data) != 96 * 54 * 4 or not re.fullmatch(r"[\w][\w '\u2019\-]{0,63}", name):
        raise ValueError("frame")
    return name, data


def observer(torch, device, pipe, encoder, convert):
    from functools import lru_cache

    normalize = torch.nn.functional.normalize

    @lru_cache(maxsize=16)
    def vocabulary(name):
        subject = name
        if re.search(r"[\u3400-\u9fff]", name):
            if convert is None:
                raise ValueError("translation")
            subject = translate(name, convert)
        others = ("a grassy meadow", "the sky", "a forest", "a rocky mountain", "a lake",
                  "a building", "a person", "a featureless block", "a tree", "a drone",
                  "a clock tower", "a bridge", "a windmill", "a lighthouse", "a hot air balloon",
                  "a jellyfish", "an octopus", "a whale", "a biplane", "a teapot", "a seahorse")
        words = set(re.findall(r"\w+", subject.lower())) - {"a", "the", "of", "an"}
        negatives = [n for n in others if not words.intersection(n.split())]
        descriptions = [subject, *negatives]
        prompts = [f"{prefix}{noun}" for noun in descriptions for prefix in
                   ("a photo of ", "a 3D model of ", "a video game screenshot of ")]
        tokens = pipe.tokenizer(prompts, truncation=True, padding=True,
                                max_length=77, return_tensors="pt").to(device)
        text = pipe.text_encoder(**tokens).text_embeds.float()
        keys = normalize(normalize(text).reshape(len(descriptions), 3, -1).mean(1))
        # A near-synonym of the translated noun must not compete with itself.
        # Retain visually similar but semantically distinct distractors.
        keep = (keys[1:] @ keys[0]) < .94
        return torch.cat((keys[:1], keys[1:][keep]))

    @torch.inference_mode()
    def observe(name, data):
        # Independent of the generator, map and pose. Compare the centre at
        # three scales. Three crops are still ONE observation, never three fixes.
        rgb = torch.frombuffer(bytearray(data), dtype=torch.uint8).view(54, 96, 4)[..., :3]
        rgb = rgb.permute(2, 0, 1)[None].to(device).float() / 255
        if rgb.std(dim=(-1, -2)).max() < .035:
            return dict(similarity=0., margin=0., agreement=0)
        crops = torch.cat([torch.nn.functional.interpolate(
            rgb[:, :, 27-r:27+r, 48-r:48+r], size=224, mode="bicubic", align_corners=False)
            for r in (27, 21, 16)]).clamp_(0, 1)
        mean = crops.new_tensor([.48145466, .4578275, .40821073])
        std = crops.new_tensor([.26862954, .26130258, .27577711])
        images = encoder(((crops - mean[:, None, None]) / std[:, None, None]).half())
        scores = normalize(images.image_embeds.float()) @ vocabulary(name).T
        positive = scores[:, 0]
        gap = positive - scores[:, 1:].amax(dim=1)
        return dict(similarity=positive.median().item(), margin=gap.median().item(),
                    agreement=int(((positive >= .21) & (gap >= .01)).sum()))

    return observe


def prompts_for(subject, count, retry=False):
    if retry:
        noun = re.sub(r"^(?:a|an|the)\s+", "", subject, flags=re.I)
        prompts = [f"a single complete {noun}, one connected sculpture"]*count
        if count > 1:
            prompts[-1] = f"a detailed scale model of {noun}, fully assembled in one piece"
        return prompts
    prompts = [subject]*count
    if len(subject) >= 110 or tower_profile(subject):
        return prompts
    # Keep the literal prompt alongside a concrete alternative. Alternate
    # readings affect the prior only, never the semantic ranking target.
    if count > 1:
        prompts[-1] = f"a detailed 3D model of {subject}, full object"
        if re.fullmatch(r"(?:(?:an?|copper|brass|vintage|antique) )*gramophone", subject, re.I):
            prompts[-1] = "a detailed 3D model of a phonograph with a brass horn, full object"
    return prompts


def remember(build, capacity=32*1024**2):
    """Reuse identical, successful local requests. No prompt or cache file on disk."""
    recent = OrderedDict()
    used = 0

    def cached(subject, seed, check):
        nonlocal used
        check()
        key = subject, seed
        if key in recent:
            recent.move_to_end(key)
            return recent[key]
        payload = build(subject, seed, check)
        check()
        if len(payload) <= capacity:
            while recent and (used + len(payload) > capacity or len(recent) >= 24):
                used -= len(recent.popitem(last=False)[1])
            recent[key] = payload
            used += len(payload)
        return payload

    return cached


def accelerated(scheduler):
    """Use one prior evaluation per step, retaining Shap-E's noise and x0 limits."""
    from diffusers import DPMSolverMultistepScheduler, HeunDiscreteScheduler

    if not isinstance(scheduler, HeunDiscreteScheduler):
        return scheduler
    config = scheduler.config
    if config.prediction_type != "sample" or not config.use_karras_sigmas:
        return scheduler

    class BoundedSolver(DPMSolverMultistepScheduler):
        def convert_model_output(self, *args, **kwargs):
            prediction = super().convert_model_output(*args, **kwargs)
            if config.clip_sample:
                return prediction.clamp(-config.clip_sample_range, config.clip_sample_range)
            return prediction

    return BoundedSolver(
        trained_betas=scheduler.betas.detach().cpu().numpy(),
        num_train_timesteps=config.num_train_timesteps, prediction_type="sample",
        algorithm_type="dpmsolver++", solver_order=2, use_karras_sigmas=True,
    )


def load(root: Path, translator: Path | None, cpu: bool = False, vision: Path | None = None,
         surface: Path | None = None, detail: Path | None = None):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from diffusers import ShapEPipeline
    from diffusers.pipelines.shap_e.renderer import ShapERenderer

    device = "cpu" if cpu else "cuda"
    if cpu:
        torch.set_num_threads(min(6, max(1, (os.cpu_count() or 4) // 2)))
    elif not torch.cuda.is_available():
        raise RuntimeError("Select --cpu or use a CUDA GPU for local generation")
    if not (root / "model_index.json").is_file():
        raise ValueError("Expected an installed local Shap-E package")
    variant = "fp16" if any(root.rglob("*.fp16.safetensors")) else None
    # The official snapshot ships the renderer separately as a tensor
    # state dict, even when the prior and text encoder use safetensors.
    folder = root / "shap_e_renderer"
    config = ShapERenderer.load_config(str(folder), local_files_only=True)
    renderer = ShapERenderer.from_config(config)
    binary = folder / "diffusion_pytorch_model.bin"
    if binary.is_file():
        renderer.load_state_dict(torch.load(binary, map_location="cpu", weights_only=True))
    else:
        renderer = ShapERenderer.from_pretrained(
            str(folder), local_files_only=True, use_safetensors=True,
        )
    pipe = ShapEPipeline.from_pretrained(
        str(root), local_files_only=True, torch_dtype=torch.float32 if cpu else torch.float16,
        shap_e_renderer=renderer,
        use_safetensors=True, variant=variant,
    ).to(device)
    renderer.float().eval()
    pipe.set_progress_bar_config(disable=True)
    original = pipe.scheduler
    if not cpu:
        pipe.scheduler = accelerated(original)
    steps = 16 if cpu else (32 if pipe.scheduler is not original else 64)
    denoise = None
    if surface:
        if __package__:
            from .surface import load_filter
        else:
            from surface import load_filter
        denoise = load_filter(surface, device, detail_path=detail)
    image_encoder = None
    if vision and not cpu:
        from transformers import CLIPVisionModelWithProjection

        image_encoder = CLIPVisionModelWithProjection.from_pretrained(
            str(vision), torch_dtype=torch.float16, use_safetensors=True, local_files_only=True,
        ).to(device).eval()
        if (image_encoder.config.image_size != 224 or
                image_encoder.config.projection_dim != pipe.text_encoder.config.projection_dim):
            raise ValueError("Expected CLIP ViT-L/14 matching the Shap-E text encoder")
    if translator:
        from functools import lru_cache

        from transformers import MarianMTModel, MarianTokenizer

        tokenizer = MarianTokenizer.from_pretrained(str(translator), local_files_only=True)
        model = MarianMTModel.from_pretrained(
            str(translator), local_files_only=True, weights_only=True,
        ).eval()

        @lru_cache(maxsize=64)
        def convert(text):
            # Supply grammatical context to disambiguate short compounds.
            # Reject a reply that retains the surrounding sentence.
            plural = re.search(r"群|多只|一对|几只|成片|许多|很多|[2-9]只", text)
            singular = len(text) <= 30 and not plural
            prompts = [text, f"这是一件{text}。"] if singular else [text]
            tokens = tokenizer(prompts, padding=True, return_tensors="pt", max_length=180,
                               truncation=True)
            results = tokenizer.batch_decode(model.generate(**tokens, max_new_tokens=72),
                                             skip_special_tokens=True)
            if singular:
                clause = re.fullmatch(r"(?:it['’]s|this is|it is) (?:an? |the )?([^.!?]+)[.]?",
                                      results[1].strip(), re.I)
                if clause and not re.search(r"[\u3400-\u9fff]", clause[1]):
                    return clause[1]
            return results[0]

    def generate(subject, seed, check):
        check()
        if any("\u3400" <= c <= "\u9fff" for c in subject):
            if not translator:
                raise ValueError("translation")
            subject = translate(subject, convert)
            check()
        def sample(count, offset=0):
            generators = [torch.Generator(device=device).manual_seed(
                              (seed + (offset+i)*2654435769) % 2**32)
                          for i in range(count)]
            prompts = prompts_for(subject, count, bool(offset))
            return pipe(prompt=prompts, generator=generators, guidance_scale=15.,
                        num_inference_steps=steps, output_type="latent").images.float()

        # Stop scheduling further diffusion steps or surface queries after
        # a cancellation. A kernel already submitted to CUDA can finish.
        handles = [module.register_forward_pre_hook(check)
                   for module in (pipe.prior, pipe.shap_e_renderer.mlp)]
        try:
            # Keep CPU, small GPUs and engineered tower profiles on one sample.
            opening = bool(re.search(
                r"\b(loop|ring|hoop|teapot|mug|eyelet|torus|looped handle|curled handle)\b",
                subject, re.I,
            ) and not re.search(r"\b(without|no|broken|open|handleless)\b", subject, re.I))
            available = 0 if cpu else torch.cuda.mem_get_info()[0] / 1024**3
            multiple = not tower_profile(subject) and available > 3
            batch = None
            if multiple:
                with suppress(torch.cuda.OutOfMemoryError):
                    batch = sample(3 if opening and available > 4 else 2)
            if batch is None:
                check()
                if multiple:
                    torch.cuda.empty_cache()
                batch = sample(1)
            with torch.no_grad():
                match = None
                if image_encoder is not None and len(batch) > 1:
                    descriptions = [subject, f"a photo of {subject}"]
                    plain = r"\b(abstract|amorphous|blob|block|cube|box|rock)\b"
                    if not re.search(plain, subject, re.I):
                        descriptions.extend(["a featureless solid block", "an unrecognizable lump"])
                    tokens = pipe.tokenizer(descriptions, truncation=True, padding=True,
                                            max_length=77, return_tensors="pt").to(device)
                    text = pipe.text_encoder(**tokens).text_embeds.float()
                    text = torch.nn.functional.normalize(text, dim=1)

                    def match(mesh):
                        pixels = views(torch, mesh)
                        mean = pixels.new_tensor([.48145466, .4578275, .40821073])
                        std = pixels.new_tensor([.26862954, .26130258, .27577711])
                        norm = (pixels - mean[:, None, None]) / std[:, None, None]
                        images = image_encoder(norm.half()).image_embeds.float()
                        similarity = torch.nn.functional.normalize(images, dim=1) @ text.T
                        scores = similarity[:, :2].mean(1)
                        if similarity.shape[1] > 2:
                            scores -= .55*similarity[:, 2:].amax(1)
                        # Prefer a readable silhouette from more than the
                        # luckiest viewing direction in a moving camera.
                        return (.65*scores.mean()+.35*scores.median()).item()

            offset = len(batch)
            for attempt in range(2):
                # One bounded retry. Retain the semantic target and seed
                # sequence, never exceed the initial batch size.
                if attempt:
                    check()
                    batch = None
                    if offset > 1:
                        with suppress(torch.cuda.OutOfMemoryError):
                            batch = sample(2, offset)
                        if batch is None:
                            torch.cuda.empty_cache()
                            check()
                    if batch is None:
                        batch = sample(1, offset)
                with torch.no_grad():
                    ranked = candidates(renderer, batch, check, match, opening)
                for i, latent in enumerate(ranked):
                    check()
                    try:
                        return encode(torch, renderer, latent, seed, check,
                                      solid_shaft(subject), subject, denoise)
                    except ValueError:
                        if attempt and i == len(ranked) - 1:
                            raise
        finally:
            for handle in handles:
                handle.remove()

    generate.observe = None
    if image_encoder is not None:
        generate.observe = observer(torch, device, pipe, image_encoder,
                                    convert if translator else None)
    generate.routed = getattr(denoise, "routed", False)
    return generate


def main():
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.server import serve

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", type=Path)
    languages = parser.add_mutually_exclusive_group()
    languages.add_argument("--translator", type=Path)
    languages.add_argument("--no-translator", action="store_true")
    parser.add_argument("--vision", type=Path)
    filters = parser.add_mutually_exclusive_group()
    filters.add_argument("--surface", type=Path)
    filters.add_argument("--no-surface", action="store_true")
    parser.add_argument("--detail", type=Path)
    parser.add_argument(
        "--cpu", action="store_true", help="Use the lighter CPU sampling schedule instead of CUDA",
    )
    parser.add_argument(
        "--idle", type=int, default=0,
        help="Release the model after idle seconds (0 keeps it loaded)",
    )
    args = parser.parse_args()
    language = args.weights.parent / "translator"
    if not args.no_translator and not args.translator and (language / "source.spm").is_file():
        args.translator = language
    local = args.weights.parent / "surface" / "surface.safetensors"
    if not args.no_surface and not args.surface and local.is_file():
        args.surface = local
    if args.detail and not args.surface:
        parser.error("A detail specialist requires its base surface filter")
    engine = load(args.weights, args.translator, args.cpu, args.vision, args.surface, args.detail)
    generate = remember(engine)
    optical = Lock()
    lock = Lock()
    stopped = Event()
    last_use = monotonic()

    def handle(socket):
        # A frame may expire while the GPU is still processing it. Treat
        # a closing peer as cancellation, without hiding inference errors.
        try:
            respond(socket)
        except ConnectionClosed:
            return

    def respond(socket):
        nonlocal last_use
        host = socket.request.headers.get("Host")
        if socket.request.path == "/status" and host == "127.0.0.1:17487":
            socket.send(json.dumps({
                "device": "cpu" if args.cpu else "cuda",
                "busy": lock.locked(),
                "translator": bool(args.translator),
                "surface": bool(args.surface),
                "detail": bool(args.detail),
                "vision": engine.observe is not None,
                "routed": engine.routed,
            }))
            return
        if socket.request.path == "/recognize" and host == "127.0.0.1:17487" and engine.observe:
            try:
                name, pixels = frame(socket.recv(timeout=3))
            except (TimeoutError, ValueError):
                socket.close(1008)
                return
            # Do not queue a live sensor behind a diffusion job or keep a backlog of stale images.
            if not optical.acquire(blocking=False):
                socket.send("busy")
                return
            try:
                socket.send(json.dumps(engine.observe(name, pixels), allow_nan=False))
            except (RuntimeError, ValueError):
                socket.close(1011)
            finally:
                last_use = monotonic()
                optical.release()
            return
        if socket.request.path != "/surface" or host != "127.0.0.1:17487":
            socket.close(1008)
            return
        try:
            subject, seed = request(socket.recv(timeout=5))
        except (TimeoutError, ValueError):
            socket.close(1008)
            return
        if not lock.acquire(blocking=False):
            socket.send("busy")
            return
        try:
            # The renderer installs the current latent into one shared MLP.
            # Keep extraction and distillation in the same critical section.
            try:
                def check(*_args):
                    if socket.state.name != "OPEN":
                        raise InterruptedError

                payload = generate(subject, seed, check)
                check()
            except InterruptedError:
                return
            except ValueError as exc:
                socket.send(str(exc) if str(exc) in ("translation", "fragmented") else "invalid")
            except (RuntimeError, ArithmeticError, IndexError, KeyError):
                socket.send("failed")
            else:
                socket.send(payload)
        finally:
            last_use = monotonic()
            lock.release()

    def readiness(connection, incoming):
        if incoming.path == "/ready" and incoming.headers.get("Host") == "127.0.0.1:17487":
            return connection.respond(200, "ready\n")
        return None

    with serve(handle, "127.0.0.1", 17487, origins=ORIGINS, compression=None,
               process_request=readiness, max_size=21000, open_timeout=4,
               close_timeout=2) as server:
        def release_idle():
            while not stopped.wait(min(5, args.idle)):
                # Never interrupt inference. The last-use clock restarts only
                # after delivery, cancellation or failure.
                if lock.acquire(blocking=False):
                    try:
                        if not optical.locked() and monotonic() - last_use >= args.idle:
                            server.shutdown()
                            return
                    finally:
                        lock.release()

        if args.idle > 0:
            Thread(target=release_idle, daemon=True).start()
        try:
            server.serve_forever()
        finally:
            stopped.set()


if __name__ == "__main__":
    main()
