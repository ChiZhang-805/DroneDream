"""Fit a square tower to hand-identified architectural corners in two tour photographs.
Dimensions use the shaft width as one unit. Only observed surfaces are reconstructed.
"""

import os

from haining_paths import STUDY

os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2", CUDA_VISIBLE_DEVICES="")
import json

import cv2
import numpy as np
from gaussian_cpu import render
from PIL import Image
from scipy.optimize import least_squares
from tower_mesh import export_tower_mesh

here = STUDY
root = here.parents[2] / "Caches/maps/campus/haining/tour-captures/campus/verified"
dst = here / "gazebo" / "bell-tower"
dst.mkdir(exist_ok=True)
files = [root / "library-and-lake.jpg", root / "147/06.jpg"]
colors = [np.array(Image.open(p).convert("RGB")) for p in files]
# Three visible footprint corners, corresponding belt corners, clock centers,
# belfry eaves, gable peaks and tip. Native tour pixels, no metric survey.
observations = np.array(
    [
        [
            (722, 551),
            (764, 581),
            (842, 583),
            (725, 337),
            (765, 324),
            (843, 323),
            (745, 355),
            (805, 350),
            (731, 273),
            (770, 276),
            (836, 278),
            (745, 262),
            (803, 247),
            (781, 176),
        ],
        [
            (629, 392),
            (670, 394),
            (731, 392),
            (633, 164),
            (673, 137),
            (731, 151),
            (652, 177),
            (701, 169),
            (636, 113),
            (674, 92),
            (727, 105),
            (650, 79),
            (704, 68),
            (684, 2),
        ],
    ],
    dtype=float,
)


def nodes(h):
    belt, eave, gable, tip, clock = h
    return np.array(
        [
            (-1, 0, 0),
            (0, 0, 0),
            (0, 1, 0),
            (-1, 0, belt),
            (0, 0, belt),
            (0, 1, belt),
            (-0.5, 0, clock),
            (0, 0.5, clock),
            (-1, 0, eave),
            (0, 0, eave),
            (0, 1, eave),
            (-0.5, 0, gable),
            (0, 0.5, gable),
            (-0.5, 0.5, tip),
        ]
    )


def camera_pose(pos, target):
    f = target - pos
    f /= np.linalg.norm(f)
    right = np.cross(f, [0, 0, 1])
    right /= np.linalg.norm(right)
    down = np.cross(f, right)
    R = np.stack([right, down, f])
    return cv2.Rodrigues(R)[0].flatten(), -R @ pos


def project(points, cam):
    rot, trans, f = cam[:3], cam[3:6], cam[6]
    v = points @ cv2.Rodrigues(rot)[0].T + trans
    return v[:, :2] * f / v[:, 2, None] + [546, 409]


initial = [2.9, 3.75, 3.95, 4.85, 2.5]
for pos in [[4, -6, 3.8], [6, -6, 0.55]]:
    a, b = camera_pose(np.array(pos, dtype=float), np.array([-0.5, 0.5, 2.2]))
    initial.extend([*a, *b, 640])


def errors(p):
    pts = nodes(p[:5])
    parts = [
        (project(pts, p[5 + 7 * i : 12 + 7 * i]) - observations[i]).flatten() for i in range(2)
    ]
    return np.concatenate([*parts, [(p[11] - p[18]) * 0.008]])


lo = [1, 2.4, 2.6, 3.0, 1] + ([-12] * 6 + [300]) * 2
hi = [5, 6.5, 7, 9, 5] + ([25] * 6 + [1500]) * 2
result = least_squares(errors, initial, bounds=(lo, hi), loss="soft_l1", f_scale=3, max_nfev=2500)
param = result.x
belt, eave, gable, tip, clock = param[:5]
cams = [param[5:12], param[12:19]]
# For each face use the four observed corners as a perspective texture map.
# Primary ground photograph: native close-up. All pixels sampled directly.
width = 128
faces = []
uv = []
xyz = []
normals = []
rgb = []


def patch(vertices, texcoords, camid, triangular=False, remove_sky=False):
    pts = np.array(vertices, dtype=float)
    pix = np.float32(texcoords)
    horiz = np.linalg.norm(pts[1] - pts[0])
    vert = np.linalg.norm(pts[-1] - pts[0])
    nx = max(12, round(width * horiz))
    ny = max(12, round(width * vert))
    x, y = np.meshgrid((np.arange(nx) + 0.5) / nx, (np.arange(ny) + 0.5) / ny)
    u = x.ravel()
    v = y.ravel()
    # Triangle barycentric clipping for roof and pediment pieces.
    if triangular:
        good = u + v < 1
        u = u[good]
        v = v[good]
        pos = pts[0] + u[:, None] * (pts[1] - pts[0]) + v[:, None] * (pts[2] - pts[0])
        sample = pix[0] + u[:, None] * (pix[1] - pix[0]) + v[:, None] * (pix[2] - pix[0])
    else:
        pos = pts[0] + u[:, None] * (pts[1] - pts[0]) + v[:, None] * (pts[3] - pts[0])
        H = cv2.getPerspectiveTransform(np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]), pix)
        sample = cv2.perspectiveTransform(np.float32(np.stack([u, v], axis=1))[:, None, :], H)[
            :, 0, :
        ]
    im = colors[camid]
    px = np.clip(np.rint(sample).astype(int), [0, 0], [im.shape[1] - 1, im.shape[0] - 1])
    col = im[px[:, 1], px[:, 0]]
    if remove_sky:
        ci = col.astype(float)
        keep = ~((ci[:, 2] > ci[:, 0] * 1.32) & (ci[:, 1] > ci[:, 0] * 1.12) & (ci[:, 2] > 85))
        pos = pos[keep]
        col = col[keep]
    faces.append((pts, pix, camid, triangular, remove_sky))
    n = np.cross(pts[1] - pts[0], pts[-1] - pts[0])
    n /= np.linalg.norm(n)
    xyz.append(pos)
    rgb.append(col)
    normals.append(np.broadcast_to(n, pos.shape))


p = nodes(param[:5])
ground = observations[1]


def quad(ii, j=1, remove=False):
    patch(p[ii], observations[j][ii], j, remove_sky=remove)


quad([0, 1, 4, 3])
quad([1, 2, 5, 4])
quad([3, 4, 9, 8], remove=True)
quad([4, 5, 10, 9], remove=True)
for ii in [[8, 9, 11], [9, 10, 12]]:
    patch(p[ii], ground[ii], 1, triangular=True, remove_sky=True)
# Roof pixels from the aerial camera. The two visible slopes meet at the bell tower apex.
foot_z = eave - 0.04
L = (-1, 0, foot_z)
C = (0, 0, foot_z)
R = (0, 1, foot_z)
ap = p[13]
for points, pixels in [
    ([L, C, ap], [(757, 257), (771, 247), (780, 182)]),
    ([C, R, ap], [(779, 242), (799, 245), (783, 183)]),
]:
    patch(points, pixels, 0, triangular=True, remove_sky=True)
pts = np.vstack(xyz)
col = np.vstack(rgb).astype(float) / 255
nr = np.vstack(normals)
n = len(pts)
# Transform local tower into the Gazebo reference camera frame (+X forward).
pos = np.array([5, -8, 2.2])
tgt = np.array([-0.5, 0.5, tip * 0.52])
r, t = camera_pose(pos, tgt)
Rmat = cv2.Rodrigues(r)[0]
axis = np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]], float)
s = np.zeros((n, 17), np.float32)
s[:, :3] = (pts @ Rmat.T + t) @ axis.T
s[:, 3:6] = nr @ Rmat.T @ axis.T
s[:, 6:9] = (col - 0.5) / 0.28209479177387814
s[:, 9] = 2.5
s[:, 10:13] = np.log(0.008)
s[:, 13] = 1
keys = ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", (
    'opacity'
), "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
head = (
    "ply\nformat binary_little_endian 1.0\nelement vertex "
    + str(n)
    + "\n"
    + "".join("property float " + q + "\n" for q in keys)
    + "end_header\n"
)
with (dst / "photo-gaussians.ply").open("wb") as f:
    f.write(head.encode())
    s.astype("<f4").tofile(f)
K = np.array([[425, 0, 320], [0, 425, 180], [0, 0, 1]], float)
mat = np.array([[0, -1, 0], [0, 0, -1], [1, 0, 0]], float)
views = []
for ang in [0, -18, 18]:
    camPos = np.array([-0.5, 0.5, 2.35]) + np.array(
        [8 * np.sin(np.deg2rad(32 + ang)), -8 * np.cos(np.deg2rad(32 + ang)), 1.2]
    )
    rv, tv = camera_pose(camPos, tgt)
    rotation = cv2.Rodrigues(rv)[0] @ Rmat.T @ axis.T
    offset = tv - rotation @ (axis @ t)
    im, alpha = render(s, rotation, offset, K, 640, 360)
    views.append(im)
board = Image.new("RGB", (3 * 256, 350), "#485052")
for i, v in enumerate(views):
    im = Image.fromarray(v)
    box = im.crop((192, 5, 448, 355))
    board.paste(box, (i * 256, 0))
board.save(dst / "tower-views.jpg", quality=96)
metadata = dict(
    file="photo-gaussians.ply",
    intrinsics=K.tolist(),
    count=n,
    method="photo-constrained approximate tower exterior, two visible faces only",
    metric_scale=False,
    stations=[72, 147],
    images=[p.name for p in files],
    width_units=1,
    estimated_heights=list(param[:5]),
    median_landmark_error_px=[
        round(float(np.median(np.linalg.norm(project(p, c) - obs, axis=1))), 1)
        for c, obs in zip(cams, observations, strict=True)
    ],
    unseen=(
        'Back surfaces and belfry interior have no measured geometry; no full campus or '
        'collision surface represented.'
    ),
)
(dst / "gaussian-validation.json").write_text(json.dumps(metadata, indent=2))
sdf = (
    "<sdf version='1.9'><world name='haining_bell_tower'><plugin "
    "filename='gz-sim-physics-system' name='gz::sim::systems::Physics'/><plugin "
    "filename='gz-sim-scene-broadcaster-system' name='gz::sim::systems::SceneBroadcaster'/>"
    "<plugin filename='gz-sim-user-commands-system' "
    "name='gz::sim::systems::UserCommands'/><plugin filename='gz-sim-sensors-system' "
    "name='gz::sim::systems::Sensors'><render_engine>ogre2</render_engine></plugin><scene><"
    "ambient>.6 .6 .6 1</ambient></scene><model name='reference_camera'><static>true</stati"
    "c><link name='body'><sensor name='rgb' type='camera'><always_on>true</always_on><updat"
    'e_rate>4</update_rate><topic>/haining_preview/image</topic><camera><image><width>640</'
    'width><height>360</height></image><clip><near>.05</near><far>500</far></clip></camera>'
    '</sensor></link></model></world></sdf>'
)
(dst / "scene.sdf").write_text(sdf)

export_tower_mesh(dst, faces, colors, Rmat, t, axis, K)
print(metadata)
