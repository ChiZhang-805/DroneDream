"""Local terrain training using registered elevations and imagery. No runtime network."""
import argparse
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import local

import numpy as np

# Independent survey areas in WGS84. Whole areas stay together for evaluation.
AREAS = {
    "matterhorn": (7.660, 45.985), "aletsch": (8.035, 46.455),
    "eiger": (8.006, 46.584), "gorner": (7.811, 45.974),
    "bernina": (9.939, 46.409), "trift": (8.360, 46.688),
    "zinal": (7.630, 46.100), "saentis": (9.343, 47.250),
    "rhine": (9.314, 46.810), "verzasca": (8.840, 46.310),
    "ticino": (8.973, 46.164), "maggia": (8.608, 46.266),
    "engadine": (9.878, 46.533), "sihl": (8.545, 47.256),
    "jura": (6.749, 46.929), "emmental": (7.788, 46.957),
    "broye": (6.917, 46.778), "areuse": (6.828, 46.962),
    "thurgau": (9.101, 47.566), "lavaux": (6.776, 46.49),
    "schwyz": (8.728, 47.033), "sarine": (7.134, 46.724),
    "napf": (7.942, 47.005), "toggenburg": (9.208, 47.209),
    "grimsel": (8.316, 46.571), "aare": (7.555, 46.853),
    "alpenrhein": (9.523, 47.076), "pilatus": (8.256, 46.973),
}
HELD = {"aletsch", "rhine", "sihl", "napf", "thurgau", "maggia", "gorner", "areuse"}
SOURCE = "© swisstopo, swissALTI3D and SWISSIMAGE, https://www.swisstopo.admin.ch/en/conditions-geodata"
POOL = local()


def get(url):
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    if not url.startswith("https://data.geo.admin.ch/"):
        raise ValueError("Invalid source")
    if not hasattr(POOL, "http"):
        POOL.http = requests.Session()
        retry = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
        POOL.http.mount("https://", HTTPAdapter(max_retries=retry))
    r = POOL.http.get(url, timeout=(10, 24))
    r.raise_for_status()
    return r.content


def catalogue(data, lon, lat):
    base = "https://data.geo.admin.ch/api/stac/v0.9/collections/ch.swisstopo."
    box = f"{lon-.024:.5f},{lat-.017:.5f},{lon+.024:.5f},{lat+.017:.5f}"
    records = json.loads(get(base + data + "/items?bbox=" + box + "&limit=200"))
    latest = {}
    for item in sorted(records["features"], key=lambda v: v["id"]):
        for name, asset in item["assets"].items():
            if name.endswith(("_2_2056_5728.tif", "_2_2056.tif")):
                latest[item["id"].split("_")[-1]] = asset["href"]
    return latest


def collect(root):
    os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
    import cv2

    def pair(cell, terrain, photo, dest):
        if dest.is_file():
            return
        urls = (terrain, photo)
        blobs = [get(url) for url in urls]
        z, rgb = (cv2.imdecode(np.frombuffer(b, np.uint8), -1) for b in blobs)
        if (z is None or rgb is None or z.shape != (500, 500) or rgb.shape != (500, 500, 3)
                or not np.isfinite(z).all() or z.min() < 0 or z.max() > 5000):
            return
        with dest.with_suffix(".part").open("wb") as file:
            np.savez_compressed(file, height=z, rgb=rgb[..., ::-1], url=urls, attribution=SOURCE,
                                sha256=[hashlib.sha256(b).hexdigest() for b in blobs],
                                origin=np.array(cell.split("-"), dtype=int)*1000)
        dest.with_suffix(".part").replace(dest)

    with ThreadPoolExecutor(6) as pool:
        seen = set()
        for key, (lon, lat) in AREAS.items():
            directory = root / "swiss" / key
            directory.mkdir(parents=True, exist_ok=True)
            try:
                a, b = pool.map(catalogue, ["swissalti3d", "swissimage-dop10"],
                                [lon, lon], [lat, lat])
                cells = sorted((a.keys() & b.keys()) - seen)
                seen.update(cells)
                pending = [pool.submit(pair, c, a[c], b[c], directory/(c+".npz")) for c in cells]
                for item in pending:
                    try:
                        item.result()
                    except Exception as exc:
                        print(key, "tile failed", str(exc)[:115], flush=True)
                print(key, len(list(directory.glob("*.npz"))), flush=True)
            except Exception as exc:
                print(key, "catalogue failed", str(exc)[:115], flush=True)


def fields(root):
    import cv2

    groups = {name: [] for name in ("train", "validation", "test")}
    used = {}
    for path in sorted((root/"swiss").glob("*/*.npz")):
        key = path.parent.name
        with np.load(path, allow_pickle=False) as f:
            rgb, z = f["rgb"], f["height"]
            origin = tuple(f["origin"])
            if key not in AREAS or origin in used or not np.isfinite(z).all():
                raise ValueError(f"Duplicate or invalid tile {path}")
            used[origin] = key
            # Downsample in image space. Greenness is a spectral cue, not a tree label.
            photo = cv2.resize(rgb, (96, 96), interpolation=cv2.INTER_AREA).astype("f")
            green = (2*photo[:, :, 1]-photo[:, :, 0]-photo[:, :, 2])/(photo.sum(2)+30)
            small = cv2.resize(z, (96, 96), interpolation=cv2.INTER_AREA)
            groups["validation" if key in HELD else "train"].append((small, green, key))
    swiss = len(groups["train"])
    with np.load(root/"blocks.npz", allow_pickle=False) as data:
        heights, patches = data["height_m"], data["patch"]
        existing = json.loads((root.parent/"dataset.json").read_bytes())
        ids = set()
        for row in existing:
            if row["dataset"] != "terrain":
                continue
            a = row["tiles"]
            if ids.intersection(a) or not np.isfinite(heights[a]).all():
                raise ValueError("Overlapping source tiles")
            ids.update(a)
            if row["split"] == "validation":
                continue
            for i in row["patches"]:
                section = heights[patches[i]].transpose(0, 2, 1, 3)
                z = cv2.resize(section.reshape(192, 192), (96, 96), interpolation=cv2.INTER_AREA)
                groups[row["split"]].append((z, None, row["item"]))
    print("registered", len(used), "Swiss pairs,", swiss, "in train,", len(groups["validation"]),
          "held out;", len(groups["train"])-swiss, "regional mosaics in train", flush=True)
    return groups


def tensors(rows, device):
    import torch

    z = np.stack([item[0] for item in rows])
    scale = np.percentile(z, 99, axis=(1, 2))-np.percentile(z, 1, axis=(1, 2))
    green = np.stack([np.zeros_like(h) if g is None else g for h, g, _ in rows])
    elevation = (z - z.mean((1, 2), keepdims=True))/np.maximum(scale[:, None, None], 10)
    signal = np.stack([elevation.clip(-1, 1), (green*6).clip(-1, 1)], 1)
    valid = np.array([g is not None for _, g, _ in rows])[:, None, None, None]
    return (torch.tensor(signal, device=device, dtype=torch.float32),
            torch.tensor(valid, device=device), scale)


def network():
    from torch import nn

    def layer(inputs, outputs, d=1):
        return nn.Sequential(nn.Conv2d(inputs, outputs, 3, padding=d, dilation=d), nn.SiLU())

    return nn.Sequential(layer(6, 32), layer(32, 32), layer(32, 48, 2), layer(48, 48, 3),
                         layer(48, 32, 2), layer(32, 32), nn.Conv2d(32, 2, 3, padding=1))


def coarse(x, scale=5):
    from torch.nn import functional as F

    return F.interpolate(F.avg_pool2d(x, scale, ceil_mode=True), size=x.shape[-2:],
                         mode="bicubic", align_corners=False)


def estimate(net, x, condition, noise, valid):
    import torch

    plane = x[:, :1]
    inp = torch.cat([condition, 10*(x-condition), noise.expand_as(plane)*10,
                     valid.float().expand_as(plane)], 1)
    return condition + .1*net(inp).float()


def train(root, output, steps):
    import torch
    from safetensors.torch import save_file

    torch.manual_seed(9472)
    device = "cuda"
    torch.backends.cudnn.allow_tf32 = True
    groups = fields(root)
    sources, paired, _ = tensors(groups["train"], device)
    target, valid, _ = tensors(groups["validation"], device)
    net = network().to(device, memory_format=torch.channels_last)
    opt = torch.optim.AdamW(net.parameters(), lr=.0015, fused=True)
    lr = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.00007)
    noise = torch.full_like(target[:, :1, :1, :1], .04)
    prior = coarse(target, 6)
    perturbed = target + torch.randn_like(target)*noise
    def metric(x):
        error = (x-target)[:, :, 9:-9, 9:-9]
        return [round(t.item(), 6) for t in (error[:, 0].abs().mean(),
                error[:, 0].diff(dim=-1).abs().mean(), error[:, 1].abs().mean())]
    print("validation coarse and noisy", metric(prior), metric(perturbed), flush=True)
    best = float("inf")
    output.parent.mkdir(parents=True, exist_ok=True)
    for step in range(1, steps+1):
        ix = torch.randint(len(sources), (20,), device=device)
        mask = paired[ix]
        i, j = np.random.default_rng(7254+step).integers(0, 41, 2)
        y = sources[ix].rot90(step % 4, (-1, -2))
        if step % 8 < 4:
            y = y.flip(-1)
        condition = coarse(y, (3, 4, 6, 8)[(step//8) % 4])[:, :, i:i+56, j:j+56]
        y = y[:, :, i:i+56, j:j+56]
        sigma = torch.rand(len(y), 1, 1, 1, device=device)**2*.156 + .004
        x = y + torch.randn_like(y)*sigma
        # Half the batch sees only the coarse guide, exactly as at deployment.
        sigma[:10] = 0
        x[:10] = condition[:10]
        opt.zero_grad(set_to_none=True)
        with torch.autocast(device, dtype=torch.bfloat16):
            result = estimate(net, x, condition, sigma, mask)
        err = (result-y)[:, :, 5:-5, 5:-5]
        dh = err[:, :1]
        loss = dh.abs().mean() + .35*(dh.diff(dim=2).abs().mean()+dh.diff(dim=3).abs().mean())
        loss += .12*(mask * err[:, 1:].abs()).mean()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1., error_if_nonfinite=True)
        opt.step()
        lr.step()
        if step % 500 == 0 or step in (1, 100, steps):
            with torch.no_grad():
                pred = torch.cat([estimate(net, *chunk) for chunk in zip(
                    perturbed.split(8), prior.split(8), noise.split(8), valid.split(8),
                    strict=True)])
                guide = estimate(net, prior, prior, noise*0, valid)
                scores = metric(pred)
            blind = metric(guide)
            score = scores[0] + .7*scores[1] + .12*scores[2] + 2*blind[0]+blind[1]
            print("step", step, scores, blind, torch.cuda.max_memory_reserved()//2**20,
                  flush=True)
            if score < best:
                best = score
                tmp = output.with_suffix(".partial")
                save_file({k: v.contiguous() for k, v in net.state_dict().items()}, tmp,
                          metadata={"step": str(step), "source": SOURCE})
                tmp.replace(output)


def sample(net, prior, valid):
    """Reverse the noise schedule from a low-resolution guide, without clean detail."""
    import torch

    levels = [.13, .09, .055, .032, .017, .008, .004, 0.]
    state = prior + torch.randn_like(prior)*levels[0]
    for current, following in zip(levels[:-1], levels[1:], strict=True):
        sigma = torch.full_like(state[:, :1, :1, :1], current)
        clean = estimate(net, state, prior, sigma, valid)
        state = clean + (state-clean)*(following/current)
    direct = estimate(net, prior, prior, sigma*0, valid)
    return direct.lerp(state, .18)


def export(root, weights, output):
    import base64

    import torch
    from safetensors.torch import load_file

    device = "cuda" if torch.cuda.is_available() else "cpu"
    groups = fields(root)
    net = network().to(device).eval()
    net.load_state_dict(load_file(weights))
    torch.manual_seed(1738)
    with torch.inference_mode():
        rows = groups["train"]
        x, mask, scales = tensors(rows, device)
        # Stratify by local slope changes, limiting each area to avoid a single range dominating.
        scores = np.array([np.std(np.diff(h, axis=1))+np.std(np.diff(h, axis=0))
                           for h, _, _ in rows])/np.maximum(scales, 10)
        selected = []
        for low, high, paired, count in [(0, 160, True, 8), (160, 5000, True, 16),
                                         (10, 5000, False, 8)]:
            used = {}
            for i in np.argsort(-scores):
                _, g, key = rows[i]
                if ((g is not None) != paired or not low <= scales[i] < high
                        or used.get(key, 0) >= 3):
                    continue
                selected.append(int(i))
                used[key] = used.get(key, 0) + 1
                if sum(used.values()) == count:
                    break
            if sum(used.values()) < count:
                raise ValueError("Insufficient diversity for terrain export")
        pred = sample(net, coarse(x[selected], 4), mask[selected])
        # Remove the padded edges before runtime overlap blending.
        h, g = pred[:, :, 4:-4, 4:-4].unbind(1)
        h = h-h.amin((1, 2), keepdim=True)
        h /= h.amax((1, 2), keepdim=True).clamp_min(.001)
        g = torch.where(mask[selected, 0], g, .0)
        if not torch.isfinite(pred).all():
            raise ValueError("Invalid model output")
        data = torch.stack([h, (.5+.5*g).clamp(0, 1)], -1).mul(255).round().byte().cpu().numpy()
        bank = dict(credit=SOURCE, side=h.shape[1], rolling=8, fields=[
            base64.b64encode(a.tobytes()).decode("ascii") for a in data])
        output.write_text(json.dumps(bank, separators=(",", ":"))+"\n", encoding="utf8")
        print("exported", data.shape, len(set(rows[i][2] for i in selected)), "areas")
        for group in ("validation", "test"):
            target, valid, _ = tensors(groups[group], device)
            prior = coarse(target, 6)
            alt = sample(net, prior, valid)
            sigma = torch.full_like(target[:, :1, :1, :1], .04)
            noisy = estimate(net, target + torch.randn_like(target)*sigma, prior, sigma, valid)
            print(group, len(target), "normalized height MAE / slope MAE / slope strength")
            for name, value in [("coarse", prior), ("denoised", noisy), ("sample", alt),
                                ("truth", target)]:
                v = value[:, 0, 9:-9, 9:-9]
                e = v-target[:, 0, 9:-9, 9:-9]
                print(name, *(round(t.abs().mean().item(), 6) for t in
                              (e, e.diff(dim=2), v.diff(dim=2))))


if __name__ == "__main__":
    import cv2

    cv2.setNumThreads(1)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["collect", "train", "export"])
    cli.add_argument("root", type=Path, help="training/terrain directory with blocks.npz")
    cli.add_argument("--steps", type=int, default=10500)
    cli.add_argument("--weights", type=Path)
    args = cli.parse_args()
    path = args.weights or args.root.parent/"learn"/"relief.safetensors"
    if args.action == "collect":
        collect(args.root)
    elif args.action == "train":
        train(args.root, path, args.steps)
    else:
        export(args.root, path, Path(__file__).resolve().parents[2] /
               "apps/web/src/features/flight/models/geology.json")
