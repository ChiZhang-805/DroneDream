"""Train offline volume, finish and urban infill decoders for the world viewer."""

import argparse
import base64
import json
import sys
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from training.world import (
    PARTS,
    encode_plots,
    material,
    network,
    occupied,
    optimize,
    read_source,
    surround,
    swatch,
)


def pack(array):
    return base64.b64encode(array.tobytes()).decode("ascii")


@torch.no_grad()
def export(model):
    """Quantize per output channel. Measure with the same int8 weights the app loads."""
    layers = []
    for layer in model:
        if isinstance(layer, nn.Linear):
            w = layer.weight
            scale = w.abs().amax(1).clamp_min(1e-8) / 127
            q = (w/scale[:, None]).round().clamp(-127, 127).to(torch.int8)
            w.copy_(q * scale[:, None])
            gains = torch.stack([scale, layer.bias], dim=1).cpu().numpy().astype("<f4")
            layers.append([w.shape[1], w.shape[0], pack(gains), pack(q.cpu().numpy())])
    return layers


# Only training objects contribute to the application's latent library. Do not
# match on row number: catalogues are refreshed as acquisitions arrive.
OBJECTS = {
    "mug": ("Cole_Hardware_Mug_Classic_Blue", "Threshold_Porcelain_Coffee_Mug_All_Over_Bead_White",
            "Room_Essentials_Mug_White_Yellow"),
    "jug": ("Threshold_Porcelain_Pitcher_White",),
    "teapot": ("Threshold_Porcelain_Teapot_White",),
    "bowl": ("Cole_Hardware_Bowl_Scirocco_YellowBlue", "Threshold_Bead_Cereal_Bowl_White",
             "Threshold_Porcelain_Serving_Bowl_Coupe_White"),
    "pot": ("Cole_Hardware_Orchid_Pot_85", "Down_To_Earth_Orchid_Pot_Ceramic_Lime"),
    "hat": ("DPC_Handmade_Hat_Brown", "DPC_tropical_Trends_Hat"),
    "horse": ("Breyer_Horse_Of_The_Year_2015",),
    "elephant": ("Elephant",),
    "dog": ("Dog",),
    "boot": ("MARTIN_WEDGE_LACE_BOOT",),
    "bell": ("Cole_Hardware_School_Bell_Solid_Brass_38",),
    "hammer": ("Cole_Hardware_Hammer_Black",),
    "basket": ("Hefty_Waste_Basket_Decorative_Bronze_85_liter",),
}
MATERIALS = ("sparse_grass", "brown_mud_leaves_01", "brushed_concrete", "brick_gravel",
             "brick_moss_001", "brick_pavement_03", "old_wood_floor", "byzantine_stone_wall",
             "blue_floor_tiles_01", "terracotta_floor_tiles", "water", "snow_02")


def cells(field):
    """4³ patches in XYZ order, each with an extra sample at both ends."""
    if field.shape != (32, 32, 32) or not np.isfinite(field).all():
        raise ValueError("Invalid object field")
    v = np.pad(field, 1, constant_values=-3)
    window = np.lib.stride_tricks.sliding_window_view(v, (10, 10, 10))[::8, ::8, ::8]
    return (window.reshape(64, 1000) / 3).clip(-1, 1).astype("f4")


def volumes(root, rows):
    splits = [[], [], [], []]
    bank = {k: [] for k in OBJECTS}
    for dataset, folder in (("shape", "objects"), ("ycb", "ycb")):
        with np.load(root/folder/"surfaces.npz", allow_pickle=False) as f:
            names, digests, fields = f["item"], f["sha256"], f["field"]
        for r in rows:
            if r["dataset"] != dataset:
                continue
            i, name = r["index"], r["item"]
            if names[i] != name or r["sha256"] != digests[i]:
                raise ValueError("Object scan mismatch")
            part = PARTS.index(r["split"]) if dataset == "shape" else 3
            grid = cells(fields[i])
            splits[part].append(grid)
            if part == 0:
                for kind, labels in OBJECTS.items():
                    if name in labels:
                        bank[kind].append(grid)
    for kind, codes in bank.items():
        if len(codes) != len(OBJECTS[kind]):
            raise ValueError(f"Missing training exemplars for {kind}")
    return [np.stack(items) for items in splits], bank


def weave(tile, offset=0):
    """Stride 16 with periodic guard pixels. Retain all five PBR channels."""
    n = len(tile)
    ids = (np.arange(0, n, 16)[:, None] + np.arange(-1, 17) + offset) % n
    return tile[ids[:, None, :, None], ids[None, :, None, :]].reshape(-1, 1620)


def finishes(root, rows):
    splits, bank = [[], [], []], {}
    for r in rows:
        if r["dataset"] != "material":
            continue
        with read_source(root, r) as archive:
            scan = material(archive)
        part = PARTS.index(r["split"])
        if part == 0 and r["item"] in MATERIALS:
            bank[r["item"]] = [weave(swatch(scan, 256))]
        for size in (128, 256, 512):
            for offset in (3, 10) if part == 0 else (3,):
                splits[part].append(weave(swatch(scan, size), offset))
    if set(bank) != set(MATERIALS):
        raise ValueError("Missing training materials")
    return [np.concatenate(items) for items in splits], bank


def code(x):
    return (x*32).round().clamp(-127, 127)


def guide(x):
    # Preserve absolute colours and material edges at half resolution.
    # The learned residual predicts detail at twice the spatial resolution.
    small = F.avg_pool2d(x.reshape(-1, 18, 18, 5).permute(0, 3, 1, 2), 2)
    small = (small * 127).round().clamp(-127, 127)
    low = F.interpolate(small/127, scale_factor=2, mode="bilinear", align_corners=False)
    high = (x-low.permute(0, 2, 3, 1).reshape_as(x))*3
    return small.permute(0, 2, 3, 1).contiguous(), high.clamp(-2, 2)


def iou(x, pred):
    def interior(blocks):
        grid = blocks.reshape(-1, 4, 4, 4, 10, 10, 10)
        return grid[:, :, :, :, 1:-1, 1:-1, 1:-1].reshape(-1, 32768) > -.08

    truth, chosen = interior(x), interior(pred)
    return ((truth & chosen).sum(1) / (truth | chosen).sum(1).clamp_min(1)).mean().item()


def codec(root, task, device, steps):
    volume = task == "volumes"
    records = json.loads((root/"dataset.json").read_bytes())
    data, bank = (volumes if volume else finishes)(root, records)
    n, width = (1000, 64) if volume else (1620, 192)
    samples = [torch.from_numpy(x.reshape(-1, n)).to(device) for x in data]
    print("patch counts", [len(x) for x in samples])
    encoder = network(n, 320, 224, width)
    decoder = network(width, 224, 320, n)
    model = nn.Sequential(encoder, decoder).to(device)
    originals = samples
    if not volume:
        samples = [torch.cat([guide(b)[1] for b in x.split(1024)]) for x in samples]
    active = samples[0]
    if volume:
        active = active[active.amax(1) > -.94]

    def objective(part, batch):
        if not batch:
            with torch.no_grad():
                x = samples[part]
                return sum((decoder(code(encoder(b))/32)-b).abs().sum()
                           for b in x.split(1024)) / x.numel()
        x = active[torch.randint(len(active), (batch,), device=device)]
        if volume:
            x = x.reshape(-1, 10, 10, 10)
            x = x.rot90(np.random.randint(4), (1, 2))
            if np.random.random() < .5:
                x = x.flip(3)
            x = x.reshape(-1, n)
        else:
            x = x.reshape(-1, 18, 18, 5).rot90(np.random.randint(4), (1, 2)).reshape(-1, n)
        latent = encoder(x)
        pred = decoder(latent+.018*torch.randn_like(latent))
        delta = pred-x
        grid = delta.reshape((-1, 10, 10, 10) if volume else (-1, 18, 18, 5))
        edges = sum(grid.diff(dim=i).abs().mean() for i in range(1, 4 if volume else 3))
        if volume:
            weight = 1+4*(-(x+.07).abs()*8).exp()
            fit = (weight * delta.square()).mean()
        else:
            fit = delta.square().mean()
        return fit + .047*edges + .0004*latent.square().mean()

    optimize(model, objective, steps, 256, lr=.002 if volume else .00055)
    layers = export(decoder)
    with torch.no_grad():
        codes = {}
        for k, grids in bank.items():
            codes[k] = []
            for grid in grids:
                block = torch.tensor(grid, device=device)
                if volume:
                    packed = code(encoder(block))
                else:
                    low, high = guide(block)
                    packed = torch.cat([low.flatten(1), code(encoder(high))], dim=1)
                codes[k].append(pack(packed.to(torch.int8).cpu().numpy()))
        for part in range(2, len(samples)):
            x = samples[part]
            y = torch.cat([decoder(code(encoder(b))/32) for b in x.split(1024)])
            print("held out", part, "encoded MAE", (x-y).abs().mean().item())
            if volume:
                reduced = F.avg_pool3d(x.view(-1, 1, 10, 10, 10), 2)
                baseline = F.interpolate(reduced, scale_factor=2, mode="trilinear",
                                         align_corners=False)
                print("IoU, downsample vs learned", iou(x, baseline), iou(x, y))
            else:
                truth = originals[part]
                small, _ = guide(truth)
                low = F.interpolate(small.permute(0, 3, 1, 2)/127, scale_factor=2,
                                    mode="bilinear", align_corners=False)
                error = truth-low.permute(0, 2, 3, 1).reshape_as(y)
                print("MAE bilinear vs learned", error.abs().mean().item(),
                      (error-y/3).abs().mean().item())
    return dict(layers=layers, codes=codes)


def parcels(root, folder, device, steps):
    """Recover each measured footprint from its code and eight *source* neighbours."""
    roof = json.loads((root/"learn/roofs.json").read_bytes())
    decoder = roof["decoder"]

    def groups(part):
        with np.load(folder/(part+".npz"), allow_pickle=False) as f:
            rasters = torch.from_numpy(f["x"])
        pairs = []
        for images in rasters.split(64):
            normalized = images.to(device).float()/127.5-1
            grid = encode_plots(normalized, roof["encoder"])
            neighbours, centre = surround(grid)
            # Use the exact selection mask from surround. Centre is a known,
            # lossy code here, never the uncompressed target or an inferred peer.
            raw = normalized.reshape(-1, 3, 16, 8, 16, 8).permute(0, 2, 4, 1, 3, 5)
            truth = raw[:, 1:-1, 1:-1][occupied(grid)].reshape(-1, 192)
            base = centre
            for i, layer in enumerate(decoder):
                w = torch.tensor(layer, device=device) / 4096
                base = F.linear(base, w[:, :-1], w[:, -1])
                if i+1 < len(decoder):
                    base = base.tanh()
            pairs.append((torch.cat((centre, neighbours), 1), truth-base))
        return tuple(torch.cat(items) for items in zip(*pairs, strict=True))

    parts = [groups(part) for part in PARTS]
    print("buildings", [len(x) for x, _ in parts])
    net = network(108, 256, 192, 192).to(device)

    def objective(part, batch):
        x, residual = parts[part]
        if batch:
            ids = torch.randint(len(x), (batch,), device=device)
            x, residual = x[ids], residual[ids]
            context = x[:, 12:].reshape(batch, 8, 12)
            masked = context*(torch.rand(batch, 8, 1, device=device) > .13)
            x = torch.cat((x[:, :12], masked.flatten(1)), dim=1)
            x = x + torch.randn_like(x)*.06*x.ne(0)
        return F.mse_loss(net(x), residual)

    optimize(net, objective, steps, 768)
    layers = export(net)
    with torch.no_grad():
        x, residual = parts[2]
        print("test MSE base/full/shuffled", residual.square().mean().item(),
              objective(2, None).item(),
              F.mse_loss(net(torch.cat([x[:, :12], x[:, 12:].roll(521, 0)], 1)), residual).item())
    return dict(layers=layers)


def forms(root, device, steps):
    """A conditional prior for subjects without a matching scan in the viewer."""
    import re

    saved = json.loads((root/"learn/captions.json").read_bytes())
    terms = {terms[0]: i for i, terms in enumerate(saved["terms"])}
    rows = json.loads((root/"dataset.json").read_bytes())
    with np.load(root/"objects/surfaces.npz", allow_pickle=False) as data:
        fields, names, digests = data["field"], data["item"], data["sha256"]
    grids, pairs = [], [[], [], []]
    for r in rows:
        if r["dataset"] != "shape":
            continue
        i = r["index"]
        if names[i] != r["item"] or digests[i] != r["sha256"]:
            raise ValueError("Description and field disagree")
        v = fields[i]
        occupied_points = np.argwhere(v > -.45)
        if min(np.ptp(occupied_points, axis=0)) < 2:
            continue
        if np.ptp(occupied_points[:, 0]) < np.ptp(occupied_points[:, 1]):
            v = np.rot90(v, axes=(0, 1))
        # As in the viewer, elevations, widths and depths are provided by
        # the scene. Learn the shape *inside* that envelope. Otherwise a
        # thin object averaged with a tall one can vanish altogether.
        bounds = np.argwhere(v > -.45)
        start = np.maximum(0, bounds.min(0)-1)
        end = np.minimum(32, bounds.max(0)+2)
        sub = v[tuple(slice(a, b) for a, b in zip(start, end, strict=True))]
        from scipy.ndimage import zoom
        cube = zoom(sub, 28/np.array(sub.shape), order=1)
        index = len(grids)
        grids.append(np.pad(cube, 2, constant_values=-2))
        for text in [r["label"], *r["generated"]]:
            ids = {terms[t] for t in re.findall("[a-z]+", text.lower()) if t in terms}
            if ids:
                x = np.zeros(len(terms), dtype="f4")
                x[list(ids)] = 1/np.sqrt(len(ids))
                pairs[PARTS.index(r["split"])].append((x, index))
    fields = torch.tensor(np.stack(grids), device=device)
    sdf = F.avg_pool3d(fields.unsqueeze(1), 2).flatten(1)
    target = ((sdf+.65)/5).clamp(-1, 1)
    groups = []
    for items in pairs:
        features, ix = zip(*items, strict=True)
        h = torch.tensor(np.stack(features), device=device)
        for i, layer in enumerate(saved["layers"]):
            w = torch.tensor(layer, device=device)/4096
            h = F.linear(h, w[:, :-1], w[:, -1])
            if i+1 < len(saved["layers"]):
                h = h.tanh()
        groups.append((code(h)/32, target[list(ix)]))
    print("paired volumes", [len(x) for x, _ in groups])
    encoder = network(4096, 160, 16)
    decoder = network(32, 160, 160, 4096)
    model = nn.ModuleList([encoder, decoder]).to(device)

    def objective(part, batch):
        h, y = groups[part]
        if not batch:
            pred = decoder(F.pad(h, (0, 8)))
            return (pred-y).abs().mean()
        ix = torch.randint(len(y), (batch,), device=device)
        h, y = h[ix], y[ix]
        mu, scale = encoder(y).chunk(2, 1)
        scale = scale.clamp(-5, 2)
        z = mu+torch.randn_like(mu)*scale.exp()
        z = z*(torch.rand(len(z), 1, device=device) > .46)
        x = torch.cat([h+.018*torch.randn_like(h), z], 1)
        residual = decoder(x)-y
        kl = .5*(mu.square()+(2*scale).exp()-2*scale-1).mean()
        return .35*residual.square().mean()+.65*residual.abs().mean()+.002*kl

    optimize(model, objective, steps, 192, lr=.00042)
    layers = export(decoder)
    with torch.no_grad():
        h, y = groups[2]
        pred = decoder(F.pad(h, (0, 8)))
        centre = groups[0][1].mean(0)
        print("test MAE mean/shuffled/conditioned", (centre-y).abs().mean().item(),
              (pred.roll(len(h)//2, 0)-y).abs().mean().item(), (pred-y).abs().mean().item())
        print("range", pred.amax(1).min().item(), pred.amax(1).max().item())
    return dict(layers=layers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["volumes", "finishes", "parcels", "forms"])
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--blocks", type=Path)
    parser.add_argument("--steps", type=int, default=6400)
    args = parser.parse_args()
    if args.steps < 1 or (args.task == "parcels" and not args.blocks):
        parser.error("Supply positive steps and --blocks for parcels")
    torch.set_num_threads(1 if sys.platform == "win32" else 4)
    torch.manual_seed(2843)
    np.random.seed(2843)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    for backend in dict.fromkeys(("cpu", device)):
        if torch.ones((522, 384), device=backend).mean().item() != 1:
            raise RuntimeError(f"Invalid tensor reductions on {backend}")
    print(device, args.task)
    if args.task == "parcels":
        out = parcels(args.root, args.blocks, device, args.steps)
    elif args.task == "forms":
        out = forms(args.root, device, args.steps)
    else:
        out = codec(args.root, args.task, device, args.steps)
    text = json.dumps(out, separators=(",", ":"), allow_nan=False)
    args.output.write_text(text+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
