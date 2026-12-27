"""Train the offline scene decoders. Only quantized generators go to the viewer."""

import argparse
import copy
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from training.control.guidance import quantize
from training.control.portable import encode_plots

PARTS = ("train", "validation", "test")


def network(*sizes):
    layers = []
    for i, (a, b) in enumerate(zip(sizes[:-1], sizes[1:], strict=True)):
        if i:
            layers.append(nn.Tanh())
        layers.append(nn.Linear(a, b))
    return nn.Sequential(*layers)


def optimize(model, loss, steps, batch=512, lr=.002):
    """Select by validation error before the test split is evaluated."""
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps, eta_min=.0001)
    best = float("inf")
    for step in range(steps):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        objective = loss(0, batch)
        objective.backward()
        optimizer.step()
        scheduler.step()
        if (step + 1) % max(1, steps // 10) == 0:
            model.eval()
            with torch.no_grad():
                error = loss(1, None).item()
            print(step + 1, "train", round(objective.item(), 6), "validation", round(error, 6))
            if error < best:
                best = error
                state = copy.deepcopy(model.state_dict())
    if not np.isfinite(best):
        raise ValueError("Training diverged")
    model.load_state_dict(state)
    model.eval()


def occupied(codes):
    """Select occupied interior lots with at least one measured cardinal neighbour."""
    valid = codes.ne(0).any(-1)
    return valid[:, 1:-1, 1:-1] & (valid[:, 1:-1, :-2] | valid[:, 1:-1, 2:]
                                  | valid[:, :-2, 1:-1] | valid[:, 2:, 1:-1])


def surround(codes):
    # North-up: W E S N SW SE NW NE. Never use the centre as input.
    around = torch.cat([codes[:, y:y+14, x:x+14] for x, y in
                        ((0, 1), (2, 1), (1, 2), (1, 0), (0, 2), (2, 2), (0, 0), (2, 0))], -1)
    middle = codes[:, 1:-1, 1:-1]
    valid = occupied(codes)
    return around[valid].float()/32, middle[valid].float()/32


def context(root, folder, device, steps):
    encoder = json.loads((root / "learn/roofs.json").read_bytes())["encoder"]
    old = json.loads((root / "learn/infill.json").read_bytes())["layers"]
    splits = []
    for name in PARTS:
        with np.load(folder / (name + ".npz"), allow_pickle=False) as stream:
            source = torch.from_numpy(stream["x"])
        if source.shape[1:] != (3, 128, 128) or source.dtype != torch.uint8:
            raise ValueError("Unexpected roof data")
        codes = [encode_plots(b.to(device).float()/127.5-1, encoder) for b in source.split(64)]
        splits.append(surround(torch.cat(codes)))
        print(name, len(source), "districts", len(splits[-1][0]), "occupied plots")
    # Keep the four-neighbour predictor intact for archived maps. Learn
    # only the correction supported by the wider context.
    for x, y in splits:
        base = x[:, :48]
        for layer in old:
            w = torch.tensor(layer, device=device) / 4096
            base = F.linear(base, w[:, :-1], w[:, -1])
            if layer is not old[-1]:
                base = base.tanh()
        y.sub_(base)
    net = network(96, 160, 96, 64, 12).to(device)
    net.insert(2, nn.Dropout(.24))
    net.insert(5, nn.Dropout(.16))

    def loss(part, count):
        x, y = splits[part]
        if count:
            idx = torch.randint(len(x), (count,), device=device)
            x, y = x[idx], y[idx]
            # Perturb only the measurements that are present.
            x = x + .06 * torch.randn_like(x) * x.ne(0)
        return F.mse_loss(net(x), y)

    optimize(net, loss, steps, 1024)
    layers = quantize(net)
    with torch.no_grad():
        print("Test MSE, four neighbours", splits[2][1].square().mean().item(),
              "eight neighbours", loss(2, None).item())
    return {"layers": layers}


def read_source(root, record):
    package = root / record["path"]
    with package.open("rb") as fp:
        digest = hashlib.sha256()
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            digest.update(chunk)
        if digest.hexdigest() != record["sha256"]:
            raise ValueError(f"Modified training sample: {package.name}")
    return zipfile.ZipFile(package)


def foliage(data):
    """Each root glTF node is a plant variant. Ignore catalogue translations."""
    from scipy.spatial.transform import Rotation

    doc = json.loads(data.read("plant.gltf"))
    buffers = [data.read(b["uri"]) for b in doc["buffers"]]
    for node in doc["nodes"]:
        if "mesh" not in node:
            continue
        points = []
        for primitive in doc["meshes"][node["mesh"]]["primitives"]:
            a = doc["accessors"][primitive["attributes"]["POSITION"]]
            view = doc["bufferViews"][a["bufferView"]]
            if a["componentType"] != 5126 or a["type"] != "VEC3":
                raise ValueError("Expected floating point vertices")
            vertices = np.ndarray((a["count"], 3), "<f4", buffers[view["buffer"]],
                                  view.get("byteOffset", 0) + a.get("byteOffset", 0),
                                  (view.get("byteStride", 12), 4))
            points.append(vertices)
        v = np.concatenate(points) * node.get("scale", [1, 1, 1])
        if "rotation" in node:
            v = Rotation.from_quat(node["rotation"]).apply(v)
        yield v[:, [0, 2, 1]]


def profile(points):
    """Periodic radial envelope in 24 azimuths and 16 vertical layers."""
    from scipy.ndimage import gaussian_filter

    xyz = points - (points.max(0) + points.min(0)) * .5
    if np.ptp(xyz[:, 2]) < 1e-6:
        raise ValueError("Flat shape")
    x, y, z = xyz.T
    theta = np.floor(np.arctan2(y, x) * (12 / np.pi)).astype(int) % 24
    level = np.clip(((z/np.ptp(z)+.5)*16).astype(int), 0, 15)
    radius = np.zeros((16, 24))
    np.maximum.at(radius, (level, theta), np.hypot(x, y))
    observed = radius > 0
    # No azimuth cut; carry evidence across the -pi/pi seam.
    def blur(v):
        return gaussian_filter(v.astype(float), (.85, 1.1), mode=("nearest", "wrap"))
    ring = blur(radius) / blur(observed).clip(.012)
    return (ring / ring.max().clip(1e-6) * 2 - 1).astype("f4")


def geometry(root, records):
    splits = [[], [], []]
    seeds = {k: [] for k in ("pine", "tree", "shrub", "vessel", "bowl", "sculpture")}
    with np.load(root / "objects/surfaces.npz", allow_pickle=False) as data:
        fields, items, digests = data["field"], data["item"], data["sha256"]
    for row in records:
        name, part = row["item"], PARTS.index(row["split"])
        style = None
        if row["dataset"] == "vegetation":
            if name.startswith("fir_"):
                style = "pine"
            elif name.startswith("island_tree"):
                style = "tree"
            elif name.startswith(("shrub_02", "shrub_03")):
                style = "shrub"
            with read_source(root, row) as data:
                meshes = list(foliage(data))
        elif row["dataset"] == "shape":
            i = row["index"]
            if items[i] != name or digests[i] != row["sha256"]:
                raise ValueError("Wrong shape index")
            points = np.argwhere(fields[i] > -.45)
            if min(np.ptp(points, axis=0)) < 2:
                continue
            meshes = [points]
            if "bowl" in name.lower():
                style = "bowl"
            elif "pot_" in name.lower() or "orchid_pot" in name.lower():
                style = "vessel"
            elif row["category"] in ("Action Figures", "Stuffed Toys", "Hat", "Camera"):
                style = "sculpture"
        else:
            continue
        for points in meshes:
            shape = profile(points)
            if not part and style:
                seeds[style].append(shape)
            for flip in (shape, shape[:, ::-1]):
                for turn in range(0, 24, 3):
                    splits[part].append(np.roll(flip, turn, axis=1))
    return [np.stack(s).reshape(-1, 384) for s in splits], seeds


def material(data):
    from PIL import Image

    def channel(keys, mode):
        path = next(f for f in data.namelist() if any(f.lower().endswith(k) for k in keys))
        with Image.open(io.BytesIO(data.read(path))) as image:
            return np.array(image.convert(mode).resize((512, 512), Image.Resampling.LANCZOS),
                            dtype="f4") / 255

    rgb = channel(("diffuse.jpg", "_color.jpg"), "RGB")
    relief = channel(("displacement.jpg", "_disp.png"), "L")
    rough = channel(("rough.jpg", "roughness.jpg"), "L")
    return np.dstack((rgb, relief, rough))


def swatch(texture, size):
    from PIL import Image

    planes = []
    for ch in texture.transpose(2, 0, 1):
        planes.append(np.array(Image.fromarray(ch).resize((size, size), Image.Resampling.LANCZOS)))
    tile = np.stack(planes, -1)
    # Preserve the artist's albedo by learning contrast around each material's
    # mean. Absolute microfacet roughness is retained in the last channel.
    tile[..., :4] -= tile[..., :4].mean((0, 1), keepdims=True)
    tile[..., :3] *= 3.5
    tile[..., 3] *= 3
    tile[..., 4] = tile[..., 4] * 2 - 1
    return tile.clip(-1, 1)


def patches(tile, offset=0):
    # 10x10 patches every 8 texels. The outer two texels overlap, even at
    # texture boundaries. This is the same torus resampled by the renderer.
    size = len(tile)
    ids = (np.arange(0, size, 8)[:, None]+np.arange(-1, 9)+offset) % size
    return tile[ids[:, None, :, None], ids[None, :, None, :]].reshape(-1, 500)


def fabrics(root, records):
    splits = [[], [], []]
    seeds = {}
    for row in records:
        if row["dataset"] != "material":
            continue
        with read_source(root, row) as data:
            tile = material(data)
        part = PARTS.index(row["split"])
        if not part and row["item"] in ("brick_pavement_03", "byzantine_stone_wall",
                                        "old_wood_floor", "sparse_grass", "brown_mud_leaves_01",
                                        "brushed_concrete", "brick_gravel"):
            seeds[row["item"]] = patches(swatch(tile, 128))
        for size in (128, 256, 512):
            splits[part].append(patches(swatch(tile, size), offset=3))
    return [np.concatenate(s) for s in splits], seeds


def autoencoder(data, seeds, device, steps, texture=False):
    tensors = [torch.tensor(s, device=device) for s in data]
    print("Patch splits" if texture else "Profile splits", [len(x) for x in tensors])
    n = 500 if texture else 384
    hidden = 48 if texture else 24
    encode = network(n, 192, 112, hidden)
    decode = network(hidden, 112, 192, n)
    model = nn.Sequential(encode, decode).to(device)

    def loss(part, count):
        x = tensors[part]
        if count:
            x = x[torch.randint(len(x), (count,), device=device)]
        code = encode(x)
        pred = decode(code + .03 * torch.randn_like(code) if count else code)
        error = pred-x
        mse = error.square().mean()
        if not count:
            return mse
        if texture:
            grid = error.view(-1, 10, 10, 5)
            edge = grid.diff(dim=1).abs().mean() + grid.diff(dim=2).abs().mean()
        else:
            grid = error.view(-1, 16, 24)
            edge = grid.diff(dim=1).abs().mean() + (grid-grid.roll(1, 2)).abs().mean()
        return mse + .045*edge + .0003*code.square().mean()

    optimize(model, loss, steps)
    layers = quantize(decode)
    with torch.no_grad():
        codes = {}
        for name, values in seeds.items():
            matrix = torch.tensor(np.stack(values).reshape(-1, n), device=device)
            codes[name] = (encode(matrix)*32).round().clamp(-127, 127).int().tolist()
        x = tensors[2]
        pred = decode((encode(x)*32).round().clamp(-127, 127)/32)
        print("Test MAE, mean vs compressed reconstruction",
              (tensors[0].mean(0)-x).abs().mean().item(), (pred-x).abs().mean().item())
    return dict(layers=layers, codes=codes)


def appearance(root, device, steps):
    rows = json.loads((root / "dataset.json").read_bytes())
    shapes = autoencoder(*geometry(root, rows), device, steps)
    surfaces = autoencoder(*fabrics(root, rows), device, steps, texture=True)
    return dict(shapes=shapes, surfaces=surfaces)


# Only aliases reach the app, not the underlying descriptions. English examples
# supervise shape. Mandarin terms are input aliases, not translated training data.
TERMS = """round 圆润 圆形 圆滚滚
rounded 浑圆 圆角 圆弧
spherical 球形 球状
circular 圆盘 环形
oval 椭圆
elongated 修长 长条
rectangular 长方
box 箱子 盒
square 方形
cube 立方
angular 棱角
straight 笔直
slender 纤细 细长
narrow 窄 狭窄
wide 宽
tall 高挑 高耸
short 矮
compact 紧凑
thick 厚实
thin 薄
flat 扁平
tapered 渐细 锥形
conical 圆锥
cylinder 圆柱
cylindrical 柱状 筒状
pointed 尖顶
triangular 三角
irregular 不规则
curved 弯曲
curves 曲线
hollow 空心
dome 穹顶
smooth 光滑
textured 纹理
rough 粗糙
vertical 竖直
horizontal 水平
spiral 螺旋
layered 分层
stacked 堆叠
base 底座
top 顶部
rim 边缘
opening 开口
neck 瓶颈
handle 把手
vase 花瓶 瓷瓶
pot 花盆 陶罐
bowl 碗
container 容器
cup 杯
shoe 鞋
boot 靴
hat 帽子
animal 动物
figure 人偶
head 头部
arms 手臂
legs 腿
body 躯干
tail 尾巴
wings 翅膀
wheel 轮子
car 汽车
metal 金属
wooden 木制 木质
ceramic 陶瓷
glass 琉璃 玻璃
plastic 塑料
stone 岩石 石头
organic 有机
abstract 抽象
asymmetrical 非对称
symmetrical 对称"""


def captions(root, records, device, steps):
    """Learn the inverse of the deployed decoder from each scan's own captions."""
    import re

    terms = [s.split() for s in TERMS.splitlines()]
    text = {words[0]: k for k, words in enumerate(terms)}
    saved = json.loads((root / "learn/appearance.json").read_bytes())["shapes"]
    decoder = network(24, 112, 192, 384)
    for layer, values in zip(decoder[::2], saved["layers"], strict=True):
        w = torch.tensor(values)/4096
        layer.weight.data.copy_(w[:, :-1])
        layer.bias.data.copy_(w[:, -1])
    decoder.to(device).requires_grad_(False)
    splits = [[], [], []]
    with np.load(root / "objects/surfaces.npz", allow_pickle=False) as data:
        fields, items, digests = data["field"], data["item"], data["sha256"]
    for row in records:
        if row["dataset"] != "shape":
            continue
        i = row["index"]
        if items[i] != row["item"] or digests[i] != row["sha256"]:
            raise ValueError("Mismatched caption")
        points = np.argwhere(fields[i] > -.45)
        if min(np.ptp(points, axis=0)) < 2:
            continue
        shape = profile(points).flatten()
        for sentence in [row["label"], *row["generated"]]:
            ids = {text[w] for w in re.findall("[a-z]+", sentence.lower()) if w in text}
            if not ids:
                continue
            x = np.zeros(len(terms), dtype="f4")
            x[list(ids)] = 1 / np.sqrt(len(ids))
            splits[PARTS.index(row["split"])].append((x, shape))
    print("Matched captions", [len(s) for s in splits])
    pairs = [tuple(torch.tensor(np.stack(t), device=device) for t in zip(*s, strict=True))
             for s in splits]
    net = network(len(terms), 112, 80, 24).to(device)

    def loss(part, count):
        x, y = pairs[part]
        if count:
            ids = torch.randint(len(x), (count,), device=device)
            x, y = x[ids], y[ids]
            x = F.normalize(x*(torch.rand_like(x) > .28))
        code = net(x)
        return F.smooth_l1_loss(decoder(code), y, beta=.15) + .001*code.square().mean()

    optimize(net, loss, steps, 192)
    layers = quantize(net)
    with torch.no_grad():
        x, y = pairs[2]
        pred = decoder((net(x)*32).round().clamp(-127, 127)/32)
        print("Test MAE, mean vs description", (pairs[0][1].mean(0)-y).abs().mean().item(),
              (pred-y).abs().mean().item())
    return dict(terms=terms, layers=layers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["context", "appearance", "captions"])
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--blocks", type=Path)
    parser.add_argument("--steps", type=int, default=8000)
    args = parser.parse_args()
    if args.steps < 1 or (args.task == "context" and not args.blocks):
        parser.error("Use positive steps and specify --blocks for context")
    torch.manual_seed(2945)
    # On Windows the packaged torch/OpenMP combination can produce incorrect
    # parallel reductions even on a constant tensor. CUDA runs independently.
    torch.set_num_threads(1 if sys.platform == "win32" else 4)
    torch.set_float32_matmul_precision("high")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    for backend in dict.fromkeys(("cpu", device)):
        if torch.ones((522, 384), device=backend).mean().item() != 1:
            raise RuntimeError(f"Invalid tensor reductions on {backend}")
    print(device, args.task)
    if args.task == "context":
        result = context(args.root, args.blocks, device, args.steps)
    elif args.task == "captions":
        rows = json.loads((args.root / "dataset.json").read_bytes())
        result = captions(args.root, rows, device, args.steps)
    else:
        result = appearance(args.root, device, args.steps)
    payload = json.dumps(result, separators=(",", ":"), allow_nan=False)
    args.output.write_text(payload+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
