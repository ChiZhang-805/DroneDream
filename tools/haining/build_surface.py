"""CPU plane-sweep reconstruction in local COLMAP coordinates. Each shot is a separate scene."""

import json
import os
import sys

from haining_paths import STUDY

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = ""

import cv2
import numpy as np
import pycolmap
from PIL import Image

cv2.setNumThreads(3)
ROOT = STUDY


def transform(img):
    pose = img.cam_from_world().matrix()
    return pose[:, :3], pose[:, 3]


def bilinear(image, xy):
    return cv2.remap(
        image,
        xy[..., 0].astype("f"),
        xy[..., 1].astype("f"),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )


def project(world, img, K):
    R, t = transform(img)
    cam = world @ R.T + t
    px = cam @ K.T
    return px[..., :2] / np.maximum(px[..., 2:3], 1e-6), cam[..., 2]


def solve(name):
    inp = ROOT / "video-models" / name
    out = ROOT / "gazebo" / name
    out.mkdir(parents=True, exist_ok=True)
    r = pycolmap.Reconstruction(str(inp / "sparse" / "0"))
    views = sorted(r.images.values(), key=lambda i: i.name)
    mid = len(views) // 2
    refs = [mid - 2, mid + 2, mid]
    held = mid + 1
    W, H = 640, 360
    K = views[mid].camera.calibration_matrix().copy()
    K[:2] *= 0.5
    Kinv = np.linalg.inv(K)
    colors = [cv2.imread(str(inp / "images" / i.name)) for i in views]
    small = [cv2.resize(c, (W, H), interpolation=cv2.INTER_AREA) for c in colors]

    # Retain chroma and suppress frame-to-frame exposure changes.
    def features(c):
        lab = cv2.cvtColor(c, cv2.COLOR_BGR2LAB).astype("f")
        local = cv2.GaussianBlur(lab[:, :, 0], (0, 0), 5)
        lab[:, :, 0] = lab[:, :, 0] - 0.65 * local
        return lab

    feats = [features(c) for c in small]
    y, x = np.mgrid[:H, :W]
    rays = np.stack((x, y, np.ones_like(x)), axis=-1) @ Kinv.T
    sparse = np.array([p.xyz for p in r.points3D.values()])

    def depthmap(idx):
        ref = views[idx]
        R, t = transform(ref)
        used = [
            j
            for j in (idx - 5, idx - 3, idx + 3, idx + 5, idx + 4, idx - 4)
            if 0 <= j < len(views) and j != held
        ][:4]
        if len(used) < 3:
            raise ValueError("insufficient neighbours")
        _, depths = project(sparse, ref, K)
        close, far = np.quantile(depths[depths > 0], [0.015, 0.99]) * np.array([0.86, 1.13])
        planes = 1 / np.linspace(1 / close, 1 / far, 104)
        pairs = []
        for j in used:
            Rj, tj = transform(views[j])
            rel = Rj @ R.T
            pairs.append((j, rel, tj - rel @ t))
        costs = []
        for depth in planes:
            cost = []
            for j, rel, tr in pairs:
                A = rel.copy()
                A[:, 2] += tr / depth
                warp = cv2.warpPerspective(
                    feats[j],
                    K @ A @ Kinv,
                    (W, H),
                    flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                    borderValue=(-1000, -1000, -1000),
                )
                diff = np.abs(feats[idx] - warp)
                residual = diff[:, :, 0] + 0.35 * (diff[:, :, 1] + diff[:, :, 2])
                cost.append(cv2.boxFilter(np.minimum(residual, 90), -1, (7, 7)))
            a = np.sort(np.asarray(cost), axis=0)
            costs.append(np.mean(a[: min(3, len(used))], axis=0))
        costs = np.stack(costs)
        best = costs.argmin(axis=0)
        val = np.take_along_axis(costs, best[None], 0)[0]
        second = np.min(
            np.where(abs(np.arange(len(planes))[:, None, None] - best) > 6, costs, 999), axis=0
        )
        image = small[idx]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype("f")
        var = cv2.blur(gray**2, (9, 9)) - cv2.blur(gray, (9, 9)) ** 2
        mask = (
            (val < 12) & (second - val > 0.40) & (best > 0) & (best < len(planes) - 1) & (var > 16)
        )
        mask[:7] = False
        mask[-8:] = False
        mask[:, :7] = False
        mask[:, -8:] = False
        return np.where(mask, planes[best], 0).astype("f")

    depths = {i: depthmap(i) for i in refs}
    ref = views[mid]
    R, t = transform(ref)
    d = depths[mid]
    local = rays * d[..., None]
    world = (local - t) @ R
    votes = np.zeros((H, W), dtype=np.uint8)
    for idx in refs[:2]:
        xy, z = project(world, views[idx], K)
        other = bilinear(depths[idx], xy)
        votes += ((other > 0) & (np.abs(other - z) < 0.045 * np.maximum(z, 0))).astype(np.uint8)
    mask = (votes > 0) & (d > 0)
    if mask.sum() < 500:
        raise ValueError(f"{name}: too few consistent pixels: {mask.sum()}")
    scale = 20 / np.median(d[mask])
    xyz = local[..., [2, 0, 1]] * np.array([1, -1, -1]) * scale
    stride = 3
    m = mask[::stride, ::stride]
    Z = d[::stride, ::stride]
    uv = np.stack((x / W, 1 - y / H), axis=-1)[::stride, ::stride][m]
    vertices = xyz[::stride, ::stride][m]
    ids = np.zeros(m.shape, int)
    ids[m] = np.arange(1, np.sum(m) + 1)

    def tri(offsets):
        row, col = np.indices((m.shape[0] - 1, m.shape[1] - 1))
        samples = tuple((row + dy, col + dx) for dy, dx in offsets)
        zz = np.stack([Z[v] for v in samples], axis=2)
        ok = (
            (zz.min(2) > 0)
            & ((zz.max(2) - zz.min(2)) < 0.06 * zz.min(2))
            & np.logical_and.reduce([m[v] for v in samples])
        )
        return np.stack([ids[v][ok] for v in samples], axis=1)

    faces = np.concatenate([tri([(0, 0), (1, 0), (0, 1)]), tri([(1, 0), (1, 1), (0, 1)])])
    Image.fromarray(cv2.cvtColor(colors[mid], cv2.COLOR_BGR2RGB)).save(
        out / "texture.jpg", quality=97
    )
    with (out / "surface.obj").open("w", encoding="ascii") as f:
        f.write("mtllib surface.mtl\no observed_surface\n")
        np.savetxt(f, vertices, fmt="v %.6f %.6f %.6f")
        np.savetxt(f, uv, fmt="vt %.7f %.7f")
        f.write("usemtl photo\n")
        for a, b, c in faces:
            f.write(f"f {a}/{a} {b}/{b} {c}/{c}\n")
    (out / "surface.mtl").write_text(
        "newmtl photo\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nd 1\nmap_Kd texture.jpg\n"
    )
    # Isotropic Gaussian seeds, linear RGB coefficients use the same convention as the project's
    # writer.
    names = ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", (
        'opacity'
    ), "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    count = int(mask.sum())
    splats = np.zeros((count, len(names)), dtype="<f4")
    splats[:, :3] = xyz[mask]
    rgb = small[mid][mask][:, ::-1].astype("f") / 255
    splats[:, 6:9] = (rgb - 0.5) / 0.28209479177387814
    splats[:, 9] = np.log(0.8 / 0.2)
    splats[:, 10:13] = np.log(d[mask, None] * scale / K[0, 0] * 0.80)
    splats[:, 13] = 1
    with (out / "gaussians.ply").open("wb") as f:
        header = (
            "ply\nformat binary_little_endian 1.0\nelement vertex "
            + str(count)
            + "\n"
            + "".join("property float " + s + "\n" for s in names)
            + "end_header\n"
        )
        f.write(header.encode("ascii"))
        splats.tofile(f)
    xy, z = project(world[mask], views[held], K)
    pos = np.rint(xy).astype(int)
    ok = (pos[:, 0] >= 0) & (pos[:, 0] < W) & (pos[:, 1] >= 0) & (pos[:, 1] < H) & (z > 0)
    pos = pos[ok]
    order = np.argsort(-z[ok])
    novel = np.zeros((H, W, 3), dtype=np.uint8)
    observed = np.zeros((H, W), bool)
    xx, yy = pos[order].T
    novel[yy, xx] = small[mid][mask][ok][order]
    observed[yy, xx] = True
    mae = np.abs(novel[observed].astype("f") - small[held][observed].astype("f")).mean()
    cv2.imwrite(str(out / "reprojection.jpg"), np.hstack((small[held], novel)))
    hfov = 2 * np.arctan(W / (2 * K[0, 0]))
    sdf = (
        '<sdf version="1.9"><world name="haining_'
        f"{name.replace('-', '_')}"
        '">\n<plugin filename="gz-sim-physics-system" '
        'name="gz::sim::systems::Physics"/><plugin '
        'filename="gz-sim-scene-broadcaster-system" '
        'name="gz::sim::systems::SceneBroadcaster"/><plugin '
        'filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>o'
        'gre2</render_engine></plugin>\n<scene><ambient>1 1 1 1</ambient><background>0.07 '
        '0.08 0.09 1</background><shadows>false</shadows></scene>\n<model '
        'name="observed_surface"><static>true</static><link name="surface"><visual '
        'name="photographed"><geometry><mesh><uri>surface.obj</uri></mesh></geometry><cast_'
        'shadows>false</cast_shadows><material><ambient>1 1 1 1</ambient><diffuse>1 1 1 '
        '1</diffuse><pbr><metal><albedo_map>texture.jpg</albedo_map><metalness>0</metalness'
        '><roughness>1</roughness></metal></pbr></material></visual></link></model>\n<model '
        'name="reference_camera"><static>true</static><link name="camera_link"><sensor '
        'name="reference" type="camera"><topic>/haining_preview/image</topic><always_on>tru'
        'e</always_on><update_rate>2</update_rate><camera><horizontal_fov>'
        f'{hfov}'
        '</horizontal_fov><image><width>640</width><height>360</height><format>R8G8B8</form'
        'at></image><clip><near>0.05</near><far>1000</far></clip></camera></sensor></link><'
        '/model>\n</world></sdf>'
    )
    if not (out / "surface.dae").is_file():
        (out / "scene.sdf").write_text(sdf)
    receipt = {
        "shot": name,
        "source_video": "spring.mp4",
        "source_frame": ref.name,
        "pose_only_validation_view": views[held].name,
        "valid_depth_pixels": count,
        "depth_map_size": [W, H],
        "gaussian_seeds": count,
        "mesh_faces": len(faces),
        "holdout_coverage": observed.mean(),
        "holdout_mae_rgb_0_to_255": float(mae),
        "display_scale_factor": float(scale),
        "scale": "normalized for display; median observed camera depth = 20, no metric reference",
        "gpu": False,
        "gaussians": "photo stereo initialization; unoptimized",
        "collision_geometry": False,
        "trainset_note": (
            'middle validation frame excluded from depth and texture estimation, used for '
            'SfM pose'
        ),
        "coordinate_frame": (
            'local Gazebo camera axes; these three reconstructions do not share a '
            'calibrated world frame'
        ),
    }
    (out / "result.json").write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt), flush=True)


for name in sys.argv[1:]:
    solve(name)
