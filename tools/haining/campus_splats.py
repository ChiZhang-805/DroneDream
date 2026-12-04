"""Sample the measured map and rectified photos into tangent-plane Gaussian surfels."""

import json
import os

from haining_paths import STUDY

os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="")
import numpy as np
from PIL import Image

folder = STUDY / "gazebo/campus"
source = np.load(folder / "sampling.npz")
texture = np.asarray(Image.open(folder / "texture.jpg").convert("RGB"))
# Lift photographed midtones while preserving black and white. Bake the same
# display values into the model for the local CPU camera and GPU renderers.
daylight_gain = 1.4
values = np.arange(256, dtype=np.float64) / 255
daylight_lut = np.rint(255 * daylight_gain * values / (1 + (daylight_gain - 1) * values)).astype(
    np.uint8
)
texture = daylight_lut[texture]
points = source["vertices"][source["triangles"]].astype(np.float64)
uv = source["pixels"][source["triangles"]]
groups = source["groups"]
# Start rows along the longest edge of each triangle; align density on narrow roofs.
edges = np.roll(points, -1, axis=1) - points
edge_id = np.linalg.norm(edges, axis=2).argmax(axis=1)
idx = (edge_id[:, None] + np.arange(3)) % 3
points = points[np.arange(len(points))[:, None], idx]
uv = uv[np.arange(len(uv))[:, None], idx]
a, b, c = points.transpose(1, 0, 2)
length = np.linalg.norm(b - a, axis=1)
normals = np.cross(b - a, c - a)
twice_area = np.linalg.norm(normals, axis=1)
normals /= np.maximum(twice_area[:, None], 1e-12)
height = twice_area / np.maximum(length, 1e-12)
spacing = np.full(len(a), 0.64)
spacing[groups == "ground"] = 0.79
spacing[groups == "canopy"] = 1.25
spacing[groups == "tower"] = 0.105
spacing[groups == "bridge"] = 0.245
spacing[groups == "plaza"] = 0.16
spacing[np.isin(groups, ["549895315", "549895316", "549895317", "549895290"])] = 0.23
row_count = np.ceil(height / spacing).astype(int)
row_count[twice_area < 1e-7] = 0
ids = np.repeat(np.arange(len(a)), row_count)
starts = np.cumsum(row_count) - row_count
fraction = (np.arange(len(ids)) - starts[ids] + 0.5) / row_count[ids]
row_width = length[ids] * (1 - fraction)
samples = np.maximum(1, np.ceil(row_width / spacing[ids]).astype(int))
count = int(samples.sum())
fields = ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", (
    'opacity'
), "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
header = [
    "ply",
    "format binary_little_endian 1.0",
    "comment CPU surface initialization; mapped and approximate geometry",
    f"element vertex {count}",
]
header.extend(f"property float {field}" for field in fields)
outfile = folder / "campus.ply"
staged_file = outfile.with_suffix(".ply.tmp")
with staged_file.open("wb") as f:
    f.write(("\n".join(header + ["end_header", ""])).encode("ascii"))
    for first in range(0, len(ids), 2048):
        sl = slice(first, first + 2048)
        n = samples[sl]
        rows = np.repeat(np.arange(len(n)), n)
        tid = ids[sl][rows]
        v = fraction[sl][rows]
        u = (1 - v) * ((np.arange(len(tid)) - (np.cumsum(n) - n)[rows] + 0.5) / n[rows])
        weights = np.stack((1 - u - v, u, v), axis=1)
        xyz = np.einsum("ij,ijk->ik", weights, points[tid])
        pixels = np.einsum("ij,ijk->ik", weights, uv[tid]).clip(0, 4094.99)
        lo = pixels.astype(int)
        x, y = lo.T
        dx, dy = (pixels - lo).T
        color = ((1 - dx)[:, None] * texture[y, x] + dx[:, None] * texture[y, x + 1]) * (1 - dy)[
            :, None
        ]
        color += ((1 - dx)[:, None] * texture[y + 1, x] + dx[:, None] * texture[y + 1, x + 1]) * dy[
            :, None
        ]
        # Rotate a Gaussian's local thin Z axis onto the actual surface normal.
        normal = normals[tid]
        quat = np.c_[1 + normal[:, 2], -normal[:, 1], normal[:, 0], np.zeros(len(tid))]
        qnorm = np.linalg.norm(quat, axis=1)
        flipped = qnorm < 1e-8
        quat[flipped] = [0, 1, 0, 0]
        qnorm[flipped] = 1
        sigma = np.log(spacing[tid] * 0.70)
        out = np.empty((len(tid), 17), "<f4")
        out[:, :3] = xyz
        out[:, 3:6] = normal
        out[:, 6:9] = (color / 255 - 0.5) / 0.28209479177387814
        out[:, 9] = 3.55
        out[:, 10] = sigma
        out[:, 11] = sigma
        out[:, 12] = sigma + np.log(0.16)
        out[:, 13:17] = quat / qnorm[:, None]
        out.tofile(f)
staged_file.replace(outfile)
summary = {
    "file": outfile.name,
    "primitives": count,
    "source": (
        'sampled OSM outlines, estimated forms and photographed textures; no multiview '
        'optimization'
    ),
    "spacing_m": {
        "ground": 0.79,
        "tower": 0.105,
        "library_street_and_student_center": 0.23,
        "other_buildings": 0.64,
        "canopy": 1.25,
    },
    "fields": fields,
    "file_bytes": outfile.stat().st_size,
    "color": {
        "source": "original atlas",
        "midtone_gain": daylight_gain,
        "curve": "gain*x/(1+(gain-1)*x)",
    },
}
(folder / "splats.json").write_text(json.dumps(summary, indent=2))
print(count, outfile.stat().st_size, flush=True)
