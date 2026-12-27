"""Distil eroded radial landforms for the offline WebGL mesh generator."""

import argparse
import hashlib
import json
from pathlib import Path


def basins(n, device):
    import torch

    # Periodic in azimuth. A single summit and a common foot make the decoder
    # independent of a particular mesh resolution or tessellation.
    x = torch.arange(64, device=device)[None, None, :] * (torch.pi / 32)
    y = torch.linspace(0, 1, 25, device=device)[None, :, None]
    style = torch.randn(n, 8, device=device).clamp(-2, 2)
    a, b, c, d, e, f, g, k = style[:, :, None, None].unbind(1)
    slopes = .17 * (x * 2 + a + y).cos() + .09 * (x * 3 + b - y).sin()
    slopes += .07 * (x * 5 + c + y * d).cos() + .07 * e + .08 * (x + k).sin()
    slopes += .042 * torch.tanh(3 * (y * 18 + f + slopes * 6).sin())
    shoulders = (torch.pi * y).sin()
    h = (.5 - .5 * (torch.pi * y).cos() + shoulders * slopes).clamp(.0, 1.18)
    # Orographic precipitation varies with both windward slope and basin.
    # Vary sediment cohesion independently so cliffs and soft foothills coexist.
    rain = (.008 + .004 * (g + x).cos()) * (1 + .32 * k.tanh())
    cohesion = .05 + .024 * a.tanh()
    water = torch.zeros_like(h)
    # Route rainfall down the steepest slopes. Thermal relaxation moves
    # loose sediment into gullies. Do not wrap the radial axis.
    for _ in range(48):
        head = h + water
        drops = torch.stack([head - head.roll(i, j) for i, j in
                             [(1, 1), (-1, 1), (1, 2), (-1, 2)]]).relu()
        drops[0, :, 0] = 0
        drops[1, :, -1] = 0
        out = water * drops / drops.sum(0).clamp_min(.001)
        water = rain + .92 * (out[0].roll(-1, 1) + out[1].roll(1, 1)
                              + out[2].roll(-1, 2) + out[3].roll(1, 2))
        water[:, 0] = 0
        h = h - .15 * shoulders * water.sqrt() * drops.amax(0)
        diff = h.roll(1, 2) + h.roll(-1, 2) + h.roll(1, 1) + h.roll(-1, 1) - 4 * h
        h = (h + cohesion * shoulders * diff).clamp(0, 1.2)
    # One common summit, including on steep asymmetric slopes. The last
    # rings must approach the apex continuously at every mesh resolution.
    rim = ((y - .78) / .22).clamp(0, 1)
    h = torch.lerp(h, torch.ones_like(h), rim.square() * (3 - 2 * rim))
    # Train a small implicit network. Conditioning codes are learned with
    # the surface, and reused for the same mountain at all distances.
    coords = torch.cat([t.expand(1, 25, 64) for t in [
        y * 2 - 1, (y * 6).sin(), (y * 12).cos(),
        *[fn(x * m) for m in (1, 2, 3, 5, 8) for fn in (torch.cos, torch.sin)]
    ]]).flatten(1).T
    return style, coords, h.flatten(1)


def tiles(folder):
    """Decode Terrarium once per tile, preserving the original elevation datum."""
    import numpy as np
    from PIL import Image

    records = json.loads((folder / "sources.json").read_text(encoding="utf8"))
    seen = set()
    for name, info in sorted(records.items()):
        if not name.replace("-", "").isalpha():
            raise ValueError("Invalid tile name")
        path = folder / (name + ".png")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen or digest != info["sha256"]:
            raise ValueError("Repeated or changed elevation tile")
        seen.add(digest)
        with Image.open(path) as image:
            if image.mode != "RGB" or image.size != (256, 256):
                raise ValueError("Expected RGB Terrarium heights")
            r, g, b = np.asarray(image, dtype=np.float32).transpose(2, 0, 1)
        yield name, info, 256 * r + g + b / 256 - 32768


def neighborhoods(coords):
    """Assign whole connected components to one split, including corner contacts."""
    positions = {tuple(pt): i for i, pt in enumerate(coords)}
    if len(positions) != len(coords):
        raise ValueError("Repeated terrain coordinates")

    def patch(x, y):
        return [(x+i, y+j) for j in (-1, 0, 1) for i in (-1, 0, 1)]

    unseen = set(positions)
    groups = {}
    while unseen:
        origin = min(unseen)
        todo = [origin]
        while todo:
            point = todo.pop()
            if point not in unseen:
                continue
            unseen.remove(point)
            groups[point] = origin
            todo.extend(p for p in patch(*point) if p in unseen)
    # NW to SE. Only use neighborhoods with nine actual measured tiles.
    for pt in sorted(positions):
        nearby = patch(*pt)
        if all(p in positions for p in nearby):
            yield groups[pt], [positions[p] for p in nearby]


def blocks(folder, output):
    """Cache a coarse context for predicting a missing tile from its neighbors."""
    import numpy as np

    coords, names, digests, heights = [], [], [], []
    for name, info, height in tiles(folder):
        zoom, x, y = info["url"].split("/")[-3:]
        if zoom != "12" or not y.endswith(".png"):
            raise ValueError("Expected a zoom 12 terrain tile")
        coords.append((int(x), int(y[:-4])))
        names.append(name)
        digests.append(info["sha256"])
        heights.append(height.reshape(64, 4, 64, 4).mean(axis=(1, 3)))
    samples = list(neighborhoods(coords))
    if not samples:
        raise ValueError("No continuous terrain")
    regions, patches = zip(*samples, strict=True)
    unique = sorted(set(regions), key=lambda r: hashlib.sha256(str(r).encode()).digest())
    if len(unique) < 2:
        raise ValueError("Need isolated regions to assess spatial generalization")
    hold = set(unique[::5])
    test = np.array([r in hold for r in regions])
    index = np.array(patches).reshape(-1, 3, 3)
    if np.intersect1d(index[test], index[~test]).size:
        raise ValueError("A measured tile occurs in both splits")
    tmp = output.with_suffix(".building")
    with tmp.open("xb") as stream:
        np.savez_compressed(stream, height_m=heights, xy=coords, zoom=12, names=names,
                            sha256=digests, region=regions, patch=index, test=test)
    with np.load(tmp, allow_pickle=False) as batch:
        if not np.array_equal(batch["height_m"], heights):
            raise ValueError("Changed terrain data")
    tmp.replace(output)
    print(len(unique), "regions", len(samples)-test.sum(), "train", test.sum(), "held out")


def mountains(folder, device):
    """Sample real summit profiles and join smoothly to the mesh footprint."""
    import numpy as np
    import torch
    from scipy.ndimage import map_coordinates, maximum_filter

    profiles, origins = [], set()
    y = np.linspace(0, 1, 25)[:, None]
    theta = np.arange(64)[None, :] * np.pi / 32
    radius = 42 * (1 - y)
    for name, _, height in tiles(folder):
        rows, cols = np.where(height == maximum_filter(height, size=41))
        peaks = []
        for j, i in zip(rows, cols, strict=True):
            if min(i, j, 255 - i, 255 - j) < 43:
                continue
            sample = map_coordinates(height, [j + radius * np.sin(theta),
                                              i + radius * np.cos(theta)], order=1)
            foot = np.percentile(sample[0], 20)
            rise = height[j, i] - foot
            if rise < 35 or sample.max() > height[j, i] + .12 * rise:
                continue
            normalized = np.clip((sample - foot) / rise, 0, 1)
            falloff = np.clip(y / .32, 0, 1)
            surface = normalized * falloff**2 * (3 - 2 * falloff)
            peaks.append((rise, i, j, surface))
        selected = []
        for _, i, j, surface in sorted(peaks, key=lambda p: -p[0]):
            if any(np.hypot(i - x, j - y0) < 64 for x, y0 in selected):
                continue
            profiles.append(surface)
            origins.add(name)
            selected.append((i, j))
            if len(selected) == 5:
                break
    if not profiles:
        raise ValueError("No valid relief samples")
    print("Real peaks", len(profiles), "across", len(origins), "tiles")
    return torch.tensor(np.stack(profiles), dtype=torch.float32, device=device).flatten(1)


def train(dest, steps, terrain=None):
    import torch
    from torch import nn

    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(8123)
    torch.set_float32_matmul_precision("high")
    style, xy, z = basins(96, device)
    if terrain:
        real = mountains(terrain, device)
        z = torch.cat([z, real])
        style = torch.cat([style, torch.randn((len(real), 8), device=device).clamp(-2, 2)])
    codes = nn.Parameter(style)
    # More catchments need more capacity. The offline decoder shares the
    # coordinate projection across all profiles in a bank.
    width, neck = (64, 48) if len(z) > 160 else (48, 32)
    net = nn.Sequential(nn.Linear(21, width), nn.Tanh(), nn.Linear(width, neck), nn.Tanh(),
                        nn.Linear(neck, 1)).to(device)
    opt = torch.optim.Adam([*net.parameters(), codes], lr=.004)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.00015)
    test = torch.rand_like(z) < .12
    pool = (~test).nonzero()
    # Only train finite differences when both endpoints are in the fit set.
    neighbour = torch.arange(z.size(1), device=device)
    across = neighbour - neighbour % 64 + (neighbour + 1) % 64
    up = (neighbour + 64).clamp_max(z.size(1) - 1)
    up = torch.where(neighbour >= 24 * 64, neighbour, up)
    for step in range(steps):
        i, j = pool[torch.randint(len(pool), (4096,), device=device)].T
        other = (across if step % 2 else up)[j]
        other = torch.where(test[i, other], j, other)
        features = torch.cat([xy[j], xy[other]])
        pred = net(torch.cat([features, codes[i].repeat(2, 1)], dim=1)).flatten()
        first, second = pred.chunk(2)
        error = first - z[i, j]
        slope_error = second - z[i, other] - error
        loss = error.square().mean() + .7 * slope_error.square().mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        schedule.step()
    with torch.no_grad():
        # Decode whole rings once so slope evaluation also covers the azimuth seam.
        i, j = test.nonzero().T
        x = torch.cat([xy.repeat(len(codes), 1),
                       (codes.mul(4096).round() / 4096).repeat_interleave(len(xy), 0)], dim=1)
        layers = []
        for m in net:
            if isinstance(m, nn.Linear):
                w = torch.cat([m.weight, m.bias[:, None]], dim=1).mul(4096).round()
                layers.append(w.int().tolist())
                x = nn.functional.linear(x, w[:, :-1] / 4096, w[:, -1] / 4096)
            else:
                x = m(x)
        residual = x.reshape_as(z) - z
        error = residual[i, j].abs().mean().item()
        print(device, "held-out vertices", len(i), "normalized MAE", error)
        if terrain:
            measured = residual[i, j].abs()[i >= 96].mean().item()
            print("Measured terrain, held-out vertices MAE", measured)
            for axis, partner in (("angular", across), ("radial", up)):
                valid = (i >= 96) & (partner[j] != j)
                delta = residual[i, j] - residual[i, partner[j]]
                print(axis, "slope MAE at held-out vertices", delta[valid].abs().mean().item())
            if not measured < .06:
                raise RuntimeError("Relief error too large on measured peaks")
        if not error < .06:
            raise RuntimeError("Terrain reconstruction error too large")
        data = {"codes": codes.mul(4096).round().int().tolist(), "layers": layers}
        tmp = dest.with_suffix(".building")
        tmp.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf8")
        tmp.replace(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--steps", type=int, default=14000)
    parser.add_argument("--terrain", type=Path, help="Verified Terrarium tile collection")
    parser.add_argument("--blocks", action="store_true", help="Only prepare spatial context")
    args = parser.parse_args()
    if args.blocks:
        if not args.terrain or args.dest.suffix != ".npz":
            parser.error("Use --terrain and an .npz destination for blocks")
        blocks(args.terrain, args.dest)
    else:
        train(args.dest, args.steps, args.terrain)
