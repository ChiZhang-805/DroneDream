"""Train small terrain classifiers from co-registered real observations.

Run inside core with: python -m training.habitat ../../Models/training/terrain
Needs the terrain collector output, ESA WorldCover v200 2021 N45E006 and
N45E009 in cover/, and the Hardangervidda survey archive in snow/.
Use --land with all REGIONS and UNSEEN WorldCover tiles to fit land.json.
Use --compare with only UNSEEN to evaluate both exports on the same pixels.
"""
import argparse
import base64
import json
import zipfile
from contextlib import ExitStack
from pathlib import Path

import cv2
import numpy as np
import rasterio
import torch
from pyproj import Transformer
from rasterio.windows import Window
from torch import nn

from .terrain import HELD


def slopes(z):
    # North is at the top of a survey grid. All distances here are metres.
    dx = (np.roll(z, -1, 1)-np.roll(z, 1, 1))/20
    dy = (np.roll(z, 1, 0)-np.roll(z, -1, 0))/20
    slope = np.hypot(dx, dy)

    def hollow(k):
        mean = sum(np.roll(z, s*k, a) for s in (-1, 1) for a in (0, 1))*.25
        return (mean-z)/(k*3)

    return [dx, dy, slope, hollow(1), hollow(3)]


def surveys(root, stands):
    project = Transformer.from_crs(2056, 4326, always_xy=True)
    row, col = np.mgrid[0:100, 0:100]
    with ExitStack() as stack:
        maps = [stack.enter_context(rasterio.open(p)) for p in
                sorted((root/"cover").glob("ESA_WorldCover_10m_2021_v200_N45E00[69]_Map.tif"))]
        if len(maps) != 2:
            raise ValueError("Missing WorldCover tiles")
        for path in sorted((root/"swiss").glob("*/*.npz")):
            with np.load(path) as data:
                x, y = data["origin"]
                z = cv2.resize(data["height"], (100, 100), interpolation=cv2.INTER_AREA)
                rgb = cv2.resize(data["rgb"], (100, 100), interpolation=cv2.INTER_AREA).astype("f")
            green = (2*rgb[..., 1]-rgb[..., 0]-rgb[..., 2])/(rgb.sum(2)+30)
            lon, lat = project.transform(x+col*10+5, y+995-row*10)
            labels = np.zeros(z.shape, dtype="u1")
            for src in maps:
                u, v = ~src.transform*(lon, lat)
                u, v = np.floor(u).astype(int), np.floor(v).astype(int)
                valid = (u >= 0) & (v >= 0) & (u < src.width) & (v < src.height)
                if not valid.any():
                    continue
                u, v = u[valid], v[valid]
                rect = Window(u.min(), v.min(), int(np.ptp(u))+1, int(np.ptp(v))+1)
                region = src.read(1, window=rect)
                labels[valid] = region[v-v.min(), u-u.min()]
            # No wraparound pixels in the labelled set. Exclude built, cultivated
            # and open water surfaces from the terrestrial comparison.
            keep = np.isin(labels, [10, 20, 30, 60, 70, 90])
            keep[:3] = keep[-3:] = keep[:, :3] = keep[:, -3:] = False
            held = path.parent.name in HELD
            # Retain spatial structure lost by pointwise classification. Each
            # region contributes at most one downsampled forest / opening mask.
            if not held and keep.sum() > 6800:
                forest = (labels == 10).astype("f")
                area = path.parent.name
                score = abs(forest.mean()-.55)
                if score < stands.get(area, (.23,))[0]:
                    patch = cv2.resize(forest, (40, 40), interpolation=cv2.INTER_AREA)
                    stands[area] = (score, base64.b64encode((patch*255).astype("u1")).decode())
            if keep.any():
                a = np.stack([*slopes(z), (z-1500)/1000, green*6, labels == 10, labels == 70], 2)
                yield held, a[keep]


def learn(rows, outputs, steps, binary=True):
    device = "cuda" if torch.cuda.is_available() else "cpu"
    train, check = (torch.tensor(np.concatenate([r for v, r in rows if v == valid]),
                                  device=device, dtype=torch.float32) for valid in (False, True))
    print("training / holdout", train.shape, check.shape, "means", train[:, -outputs:].mean(0))
    net = nn.Sequential(nn.Linear(train.shape[1]-outputs, 16), nn.Tanh(), nn.Linear(16, outputs))
    net.to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=.013)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.0006)
    for _ in range(steps):
        batch = train[torch.randint(len(train), (4096,), device=device)]
        x, y = batch[:, :-outputs], batch[:, -outputs:]
        if binary:
            # Synthetic cover cues are noisy. Learn relief and aspect even without them.
            x[:, -1] += .25*torch.randn_like(x[:, -1])
            x[::3, -1] = 0
        logits = net(x)
        loss = (nn.functional.binary_cross_entropy_with_logits(logits, y) if binary
                else nn.functional.smooth_l1_loss(logits, y, beta=.4))
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        scheduler.step()
    with torch.no_grad():
        y = check[:, -outputs:]
        pred = net(check[:, :-outputs])
        if binary:
            pred = pred.sigmoid()
        for tag, value in [("constant", train[:, -outputs:].mean(0)), ("model", pred)]:
            err = value-y
            print(tag, "MSE / MAE", err.square().mean(0).tolist(), err.abs().mean(0).tolist())
        if not torch.isfinite(pred).all():
            raise ValueError("Invalid predictions")
        return [(4096*torch.cat([layer.weight, layer.bias[:, None]], 1)).round().int().tolist()
                for layer in (net[0], net[2])]


def snow(root):
    # NVE BREMS, Hardangervidda. Both winters of a given transect belong
    # to the same fold. Use relative depth, not an invented weather forecast.
    with zipfile.ZipFile(next((root/"snow").glob("*Hardangervidda*.zip"))) as archive:
        def read(name):
            with rasterio.MemoryFile(archive.read(name)) as mem, mem.open() as ds:
                a = ds.read(1, masked=True)
                return np.where(a.mask, np.nan, a.data).astype("f"), ds.transform

        for line in range(1, 7):
            matches = sorted(p for p in archive.namelist()
                             if f"line_{line}_" in p.lower() and p.endswith(".tif"))
            dem, *depths = sorted(matches, key=lambda p: "DTM" not in p)
            z, grid = read(dem)
            if len(depths) != 2 or grid.a != 10 or grid.e != -10:
                raise ValueError("Unexpected flight geometry")
            valid = cv2.erode(np.isfinite(z).astype("u1"), np.ones((7, 7), "u1")).astype(bool)
            valid[:3] = valid[-3:] = valid[:, :3] = valid[:, -3:] = False
            features = np.stack([a[valid] for a in slopes(z)], 1)
            for name in depths:
                obs, other = read(name)
                if grid != other or z.shape != obs.shape:
                    raise ValueError("Unregistered snow depth")
                metres = obs[valid]/1000
                keep = np.isfinite(metres) & (metres >= 0)
                depth = np.log1p(metres[keep]/np.median(metres[keep]))
                yield line in (2, 5), np.column_stack((features[keep], depth))


def train(root, output):
    torch.manual_seed(841)
    cv2.setNumThreads(1)
    stands = {}
    cover = learn(list(surveys(root, stands)), 2, 5000)
    print("forest regions", sorted(stands))
    deposition = learn(list(snow(root)), 1, 4500, False)
    model = {
        "source": "© ESA WorldCover project 2021. Contains modified Copernicus Sentinel data "
                  "processed by ESA WorldCover consortium. doi:10.5281/zenodo.7254221 (CC BY 4.0). "
                  "Snow: Melvold & Skaugen, NVE, doi:10.5281/zenodo.2572732 (CC BY 4.0).",
        "cover": cover, "snow": deposition, "stands": [p for _, p in stands.values()],
    }
    output.write_text(json.dumps(model, separators=(",", ":"))+"\n", encoding="utf8")


# Forest, open vegetation, farmland, buildings, bare ground, ice, water.
# Learn the missing centre from disjoint rings. Neither the class of the
# centre nor its RGB value is supplied as a feature.
REGIONS = ("N45E006", "N45E009", "S06W063", "N69E018", "N15E015", "S45E168",
           "S03E036", "N27E087", "N30E120")
UNSEEN = ("N36W114", "S36E018", "S51W075")


def categories():
    lookup = np.full(256, 255, 'u1')
    lookup[[10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100]] = [0, 1, 1, 2, 3, 4, 5, 6, 1, 0, 1]
    return lookup


def rings(labels, y, x):
    """Mutually exclusive, centre-blind 3, 9 and 21 pixel neighbourhoods."""
    counts = []
    for category in range(7):
        sat = cv2.integral((labels == category).astype("u1"))
        inner = (labels[y, x] == category).astype(int)
        for radius, count in ((1, 8), (4, 72), (10, 360)):
            a, b = y-radius, y+radius+1
            c, d = x-radius, x+radius+1
            outer = sat[b, d]+sat[a, c]-sat[a, d]-sat[b, c]
            counts.append((outer-inner)/count)
            inner = outer
    return np.array(counts, dtype="f").T


def districts(root, regional=False, evaluate_only=False):
    lookup = categories()
    rng = np.random.default_rng(3761)
    patches = [[] for _ in range(7)]
    samples = [[], []]
    held_sizes = []
    sheets = REGIONS+UNSEEN if regional else REGIONS[:2]
    for code in (UNSEEN if evaluate_only else sheets):
        if code in UNSEEN:
            # Re-run transfer tests on exactly the same neighbourhoods
            # independently of the number or order of training sheets.
            rng = np.random.default_rng(int(code[1:3])*1000+int(code[4:]))
        start = len(samples[1])
        path = root/"cover"/f"ESA_WorldCover_10m_2021_v200_{code}_Map.tif"
        with rasterio.open(path) as src:
            lat = int(code[1:3]) * (1 if code[0] == "N" else -1)
            lon = int(code[4:]) * (1 if code[3] == "E" else -1)
            if (src.shape != (36000, 36000) or src.crs.to_epsg() != 4326 or
                    not np.allclose(src.bounds, [lon, lat, lon+3, lat+3])):
                raise ValueError(f"Invalid georeference for {code}")
            # Preserve the original spatial split. The wider model never
            # learns from any of the withheld transfer regions.
            for i in range(0, 35, 2):
                for j in range(0, 35, 2):
                    if i == 28 or (regional and code not in UNSEEN and i >= 30):
                        continue
                    labels = lookup[src.read(1, window=Window(1024*i, 1024*j, 1024, 1024))]
                    held = code in UNSEEN if regional else i >= 30
                    y, x = rng.integers(10, 1014, size=(2, 2048))
                    valid = labels[y, x] != 255
                    features = rings(labels, y, x)
                    valid &= features.sum(1) > 2.999
                    samples[held].append(np.column_stack((features[valid], labels[y, x][valid])))
                    if held:
                        continue
                    # Real training neighbourhoods provide initial context. Keep
                    # edges, paths and clearings. Exclude uniform samples.
                    for v, u in rng.integers(0, 976, size=(80, 2)):
                        block = labels[v:v+48, u:u+48]
                        if block.max() >= 7:
                            continue
                        dist = np.bincount(block.ravel(), minlength=7)/block.size
                        for k in np.where((dist > .17) & (dist < .91))[0]:
                            score = abs(dist[k]-(.38 if k == 3 else .64))+rng.random()*.08
                            patches[k].append((score, i, j, code, block.tobytes()))
        if code in UNSEEN:
            held_sizes.append(sum(map(len, samples[1][start:])))
    if evaluate_only:
        return [np.concatenate(samples[1])], [], held_sizes
    atlas = []
    for group in patches:
        chosen, seen, origins = [], set(), set()
        candidates = sorted(group)
        # Prefer a variety of real contexts before repeating a source.
        for unique in ([True, False] if regional else [False]):
            for _, x, y, source, raw in candidates:
                if (source, x, y) in seen or (unique and source in origins):
                    continue
                seen.add((source, x, y))
                origins.add(source)
                mask = base64.b64encode(raw).decode()
                chosen.append([source, mask] if regional else mask)
                if len(chosen) == 8:
                    break
            if len(chosen) == 8:
                break
        if len(chosen) != 8:
            raise ValueError("Insufficient regional variety")
        atlas.append(chosen)
    return [np.concatenate(rows) for rows in samples], atlas, held_sizes


def learn_land(root, regional):
    torch.manual_seed(176)
    cv2.setNumThreads(1)
    rows, atlas, held_sizes = districts(root, regional)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    train, check = [torch.as_tensor(a, device=device) for a in rows]
    print(device, "pixels train, held", len(train), len(check))
    prior = train[:, -1].long().bincount(minlength=7).float()
    prior = prior/prior.sum()
    model = nn.Sequential(nn.Linear(21, 32), nn.Tanh(), nn.Linear(32, 7)).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=.008)
    steps = 7200 if regional else 4200
    del rows
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.0003)
    for _ in range(steps):
        batch = train[torch.randint(len(train), (2048,), device=device)]
        x, y = batch[:, :-1], batch[:, -1].long()
        # Sometimes the nearest neighbours have not yet streamed in. Mask
        # them as a group. Train against all alternative classes at each site.
        x[::4, ::3] = 0
        logits = model(x)
        rival = (y+torch.randint(1, 7, y.shape, device=device)) % 7
        if regional:
            # At boundaries compare with plausible alternatives actually
            # present nearby. Break ties without favouring the first class.
            present = x[:, ::3]+.35*x[:, 1::3]+.1*x[:, 2::3]
            present.scatter_(1, y[:, None], -1.)
            competing = (present+.0001*torch.rand_like(present)).argmax(1)
            hard = (present.amax(1) > .05) & (torch.rand_like(x[:, 0]) < .5)
            rival = torch.where(hard, competing, rival)
        advantage = (logits.gather(1, y[:, None])-logits.gather(1, rival[:, None]))
        loss = nn.functional.cross_entropy(logits, y)+.12*nn.functional.softplus(-advantage).mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        schedule.step()
    with torch.no_grad():
        layers = []
        for layer in (model[0], model[2]):
            for param in (layer.weight, layer.bias):
                param.copy_((param*4096).round()/4096)
            layers.append((4096*torch.cat([layer.weight, layer.bias[:, None]], 1)).int().tolist())
        x, y = check[:, :-1].clone(), check[:, -1].long()
        def evaluate(label, logits, truth=y):
            ce = nn.functional.cross_entropy(logits, truth)
            correct = (logits.argmax(1) == truth).float()
            recall = [round(correct[truth == i].mean().item(), 3) if (truth == i).any() else None
                      for i in range(7)]
            print(label, "nll, accuracy", round(ce.item(), 5), round(correct.mean().item(), 5),
                  "recall", recall)
            return ce
        baseline = evaluate("global", prior.log().expand(len(y), -1))
        neighbours = (x[:, ::3]+.001).log()
        scores = model(x)
        evaluate("nearest", neighbours)
        real = evaluate("model", scores)
        if regional:
            regions = zip(UNSEEN, y.split(held_sizes), scores.split(held_sizes), strict=True)
            for code, truth, prediction in regions:
                evaluate(code, prediction, truth)
        # Homogeneous pixels swamp the harder decisions at habitat edges.
        # Select by context only, never by correctness or the missing label.
        edge = x[:, ::3].amax(1) <= 5/8
        print("ambiguous neighbourhoods", edge.sum().item())
        local = evaluate("edge nearest", neighbours[edge], y[edge])
        learned = evaluate("edge model", scores[edge], y[edge])
        x[:, ::3] = 0
        distant = evaluate("outer rings", model(x))
        wrong = evaluate("shuffled outer rings", model(x.roll(71, 0)))
        if not (real < baseline and distant < baseline and distant < wrong and learned < local):
            raise ValueError("No verified contextual gain")
    return {"layers": layers, "atlas": atlas}


def train_land(root, output):
    # The original Alpine model and masks reproduce previously saved layouts.
    alpine = learn_land(root, False)
    regional = learn_land(root, True)
    data = {"source": "© ESA WorldCover project 2021. Contains modified Copernicus Sentinel data "
            "processed by ESA WorldCover consortium. doi:10.5281/zenodo.7254221 (CC BY 4.0). "
            "Grouped, sampled and modelled by DroneDream.", **alpine, "regional": regional}
    if output.exists():
        previous = json.loads(output.read_text(encoding="utf8"))
        for name in ("topology", "ecotone", "gap"):
            if name in previous:
                data[name] = previous[name]
    save_land(data, output)


def save_land(data, output):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    output.write_bytes((raw+"\n").encode("utf8"))


def attach_topology(path, output):
    """Add the selected neighbour model without modifying either legacy model."""
    layers = json.loads(path.read_text(encoding="utf8"))["layers"]
    for layer, shape in zip(layers, ((128, 50), (7, 129)), strict=True):
        weights = np.asarray(layer)
        if (weights.shape != shape or weights.dtype.kind != "i" or
                weights.min() < -2**31 or weights.max() >= 2**31):
            raise ValueError("Invalid connectivity weights")
    data = json.loads(output.read_text(encoding="utf8"))
    data["topology"] = {"layers": layers}
    save_land(data, output)


def compare_land(root, output):
    """Test both shipped quantized predictors on identical unseen locations."""
    model = json.loads(output.read_text(encoding="utf8"))
    cv2.setNumThreads(1)
    rows, _, sizes = districts(root, regional=True, evaluate_only=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    check = torch.as_tensor(rows[0], device=device)
    x, y = check[:, :-1], check[:, -1].long()
    edge = x[:, ::3].amax(1) <= 5/8
    print("transfer", len(y), "ambiguous", edge.sum().item())
    for label, net in (("nearest", None), ("alpine", model), ("regional", model["regional"])):
        scores = x
        if net is None:
            scores = (x[:, ::3]+.001).log()
        else:
            for i, layer in enumerate(net["layers"]):
                weights = torch.tensor(layer, device=device)/4096
                scores = nn.functional.linear(scores, weights[:, :-1], weights[:, -1])
                if not i:
                    scores = scores.tanh()
        correct = (scores.argmax(1) == y).float()
        print(label, "accuracy", correct.mean().item(), "edge", correct[edge].mean().item(),
              "loss", nn.functional.cross_entropy(scores, y).item())
        for code, values in zip(UNSEEN, correct.split(sizes), strict=True):
            print(code, len(values), round(values.mean().item(), 5))
        print("class recall", [round(correct[y == i].mean().item(), 4) for i in range(7)])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--land", action="store_true", help="train the spatial cover model")
    action.add_argument("--compare", action="store_true", help="test exported cover models")
    action.add_argument("--topology", type=Path, help="attach a selected connectivity model")
    args = cli.parse_args()
    folder = Path(__file__).resolve().parents[2]/"apps/web/src/features/flight/models"
    if args.topology:
        attach_topology(args.topology, folder/"land.json")
    elif args.compare:
        compare_land(args.root, folder/"land.json")
    elif args.land:
        train_land(args.root, folder/"land.json")
    else:
        train(args.root, folder/"habitat.json")
