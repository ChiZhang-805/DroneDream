import json
import os
import sys

from haining_paths import STUDY

os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2", CUDA_VISIBLE_DEVICES="")
import cv2
import numpy as np
import pycolmap
from gaussian_cpu import projection, read_gaussians, render
from PIL import Image
from scipy.sparse import csr_matrix

ROOT = STUDY
cv2.setNumThreads(2)
for shot in sys.argv[1:]:
    folder = ROOT / "gazebo" / shot
    inp = ROOT / "video-models" / shot
    info = json.loads((folder / "result.json").read_text())
    model = pycolmap.Reconstruction(str(inp / "sparse/0"))
    views = sorted(model.images.values(), key=lambda v: v.name)
    ref = next(i for i in views if i.name == info["source_frame"])
    C = np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]])

    def originalpose(i):
        matrix = i.cam_from_world().matrix()
        return matrix[:, :3], matrix[:, 3]

    reference_rotation, t0 = originalpose(ref)
    raw = read_gaussians(folder / "gaussians.ply")
    colors = np.clip((raw[:, 6:9] * 0.28209479177387814 + 0.5), 0, 1)
    # Recover the exact display-scale factor saved by the builder.
    scale = info["display_scale_factor"]

    def pose(v, *, C=C, reference_rotation=reference_rotation, scale=scale, t0=t0):
        Ri, ti = originalpose(v)
        rot = Ri @ reference_rotation.T
        return rot @ C.T, (ti - rot @ t0) * scale

    train = [
        i for i in views if i.name != info["pose_only_validation_view"] and i.name != ref.name
    ][::2]
    val = next(i for i in views if i.name == info["pose_only_validation_view"])

    def view(v, w, h):
        R, t = pose(v)
        K = v.camera.calibration_matrix().copy()
        K[0] *= w / v.camera.width
        K[1] *= h / v.camera.height
        return R, t, K

    def rgb(v, w, h, *, inp=inp):
        im = cv2.cvtColor(cv2.imread(str(inp / "images" / v.name)), cv2.COLOR_BGR2RGB)
        return cv2.resize(im, (w, h), interpolation=cv2.INTER_AREA)

    w, h = 320, 180
    tables = []
    den = np.zeros(len(raw), "f")
    for v in train + [ref]:
        P = projection(raw, *view(v, w, h), w, h)
        pix, ids, weights, alpha = P
        good = alpha > 0.87
        ok = good[pix]
        mat = csr_matrix((weights[ok], (pix[ok], ids[ok])), shape=(w * h, len(raw)), dtype="f")
        den += np.asarray(mat.sum(0)).reshape(-1)
        targets = rgb(v, w, h).reshape(-1, 3).astype("f") / 255 * alpha[:, None]
        tables.append((mat, targets, good))
    seed = colors.copy()
    for _iteration in range(12):
        grad = np.zeros_like(colors)
        for mat, targets, good in tables:
            delta = np.clip((mat @ colors - targets), -0.08, 0.08)
            delta[~good] = 0
            grad += mat.T @ delta
        colors = np.clip(
            colors - 0.65 * (grad + 0.08 * (colors - seed)) / np.maximum(0.1, den[:, None] + 0.08),
            0,
            1,
        )
    W, H = 640, 360
    rt = view(val, W, H)
    base, alp = render(raw, *rt, W, H)
    raw[:, 6:9] = (colors - 0.5) / 0.28209479177387814
    rendered, alp = render(raw, *rt, W, H)
    target = rgb(val, W, H)
    valid = alp > 0.85

    def mae(im, *, target=target, valid=valid):
        return float(np.mean(np.abs(im[valid].astype(float) - target[valid])))

    dest = folder / "photo-gaussians.ply"
    with (folder / "gaussians.ply").open("rb") as src, dest.open("wb") as out:
        while line := src.readline():
            out.write(line)
            if line == b"end_header\n":
                break
        raw.tofile(out)
    Image.fromarray(rendered).save(folder / "gaussian-heldout.png")
    reference, alpha_ref = render(raw, *view(ref, W, H), W, H)
    Image.fromarray(reference).save(folder / "gaussian-reference.png")
    summary = {
        "method": (
            'CPU alpha-composited isotropic Gaussian splatting, optimized DC color. 3D '
            'centers, covariances and opacity fixed from stereo.'
        ),
        "primitives": len(raw),
        "holdout_view": val.name,
        "train_color_views": [v.name for v in train + [ref]],
        "holdout_percent_with_opacity_gt_0.85": round(100 * float(valid.mean()), 2),
        "holdout_mae_seed_rgb255": mae(base),
        "holdout_mae_optimized_rgb255": mae(rendered),
        "size": [W, H],
        "intrinsics": rt[2].tolist(),
        "heldout_w2c": [rt[0].tolist(), rt[1].tolist()],
        "reference_w2c": [C.T.tolist(), [0, 0, 0]],
        "file": dest.name,
    }
    (folder / "gaussian-validation.json").write_text(json.dumps(summary, indent=2))
    print(
        shot,
        len(raw),
        summary["holdout_percent_with_opacity_gt_0.85"],
        mae(base),
        mae(rendered),
        flush=True,
    )
