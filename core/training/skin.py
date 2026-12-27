"""Build a single skinned surface around the fitted sagittal skeleton.

Run python -m training.skin after training.nature. Needs scikit-image and
fast-simplification. Axes are lateral, up, forward, in withers heights.
Cross sections are artist priors. Body length, landmarks and stance depend
on the fitted motion tracks. Only the compact indexed rest mesh is shipped.
"""

import base64
import json
from pathlib import Path

import numpy as np


def skeleton(model, horse):
    def landmark(key):
        x, y = model[key]
        return np.array([0.0, y[0], x[0]])

    poll, nose = landmark("poll"), landmark("nostril")
    front, back = landmark("withers"), landmark("croup")
    poll[2] += 0.05 if horse else -0.055
    nose[2] = poll[2] + (0.242 if horse else 0.134)
    nose[1] = poll[1] - (0.284 if horse else 0.337)
    base = [0.0, 0.825, 0.33 if horse else 0.42]
    tail = np.array([0, 0.923, back[2] - (0.269 if horse else 0.161)])
    mid = tail + [0, -0.32, -0.118 if horse else -0.194]
    bones = [
        ([0, 0, 0], [0, 1, 0]),
        (base, poll),
        (poll, nose),
        (tail, mid),
        (mid, mid + [0, -0.36, -0.047]),
    ]
    for side in [-1, 1]:
        for fore in [True, False]:
            hoof = landmark("Fhoof" if fore else "Hhoof")
            hoof[1] = 0.034
            hoof[2] = np.clip(hoof[2], 0.39, 0.45) if fore else -0.462
            ankle = landmark("Ffetlock" if fore else "Hfetlock")
            ankle[2] = hoof[2] - 0.035
            ankle[1] = 0.111
            knee = landmark("knee" if fore else "hock")
            knee[2] = hoof[2] + (-0.026 if fore else -0.08)
            elbow = landmark("elbow" if fore else "stifle")
            elbow[2] = (0.313 if horse else 0.35) if fore else (-0.28 if horse else -0.343)
            root = (front if fore else back).copy()
            root[1] -= 0.18 if fore else 0.125
            root[2] += 0.11 if fore else -0.057
            chain = [root, elbow, knee, ankle, hoof, hoof + [0, 0, 0.047]]
            for p in chain:
                p[0] = side * (0.12 if horse else 0.146)
            bones.extend(zip(chain[:-1], chain[1:], strict=True))
    return np.asarray(bones)


def field(points, bones, horse, skin=False):
    """Smooth implicit union. Transfer the union's derivative to the rig."""
    x, y, z = points.T
    dist = np.full(len(points), 8.0, np.float32)
    weights = np.zeros((len(points), len(bones)), np.float32) if skin else None

    def volume(center, sizes, tilt=0.0, bone=0, blend=0.041):
        cx, cy, cz = center
        rx, ry, rz = sizes
        dy, dz = y - cy, z - cz
        co, si = np.cos(tilt), np.sin(tilt)
        u = (x - cx) / rx
        v = (dy * co + dz * si) / ry
        w = (dz * co - dy * si) / rz
        d = (np.sqrt(u * u + v * v + w * w) - 1) * min(rx, ry, rz)
        fraction = np.clip(0.5 + 0.5 * (dist - d) / blend, 0.0, 1.0)
        if skin:
            weights[:] *= 1 - fraction[:, None]
            weights[:, bone] += fraction
        dist[:] += fraction * (d - dist) - blend * fraction * (1 - fraction)

    def link(k, low, high, thickness, lateral=1.0, softness=0.032):
        start, end = bones[k]
        delta = end - start
        length = np.linalg.norm(delta)
        center = start + (low + high) * 0.5 * delta
        volume(
            center,
            (thickness * lateral, length * (high - low) / 2, thickness),
            np.arctan2(delta[2], delta[1]),
            k,
            softness,
        )

    # Thorax, tucked flank, sacrum and shoulder blade. The neck narrows
    # from the breast into the poll. Keep the throat separate from the jaw.
    if horse:
        volume([0, 0.726, 0.018], [0.206, 0.244, 0.471], 0.04, blend=0.072)
        volume([0, 0.838, -0.328], [0.197, 0.179, 0.236], -0.14, blend=0.09)
        volume([0, 0.773, 0.293], [0.191, 0.226, 0.22], 0.34, blend=0.076)
        volume([0, 0.921, 0.22], [0.098, 0.088, 0.216], -0.16, blend=0.065)
        link(1, -0.46, 0.76, 0.173, 0.74, 0.095)
        link(1, 0.18, 1.083, 0.112, 0.735, 0.075)
        volume([0, 1.142, 0.519], [0.065, 0.094, 0.27], -0.83, 1, 0.057)
    else:
        volume([0, 0.70, -0.012], [0.246, 0.317, 0.614], 0.01, blend=0.08)
        volume([0, 0.802, -0.398], [0.228, 0.212, 0.248], -0.12, blend=0.061)
        volume([0, 0.795, 0.367], [0.197, 0.23, 0.244], 0.34, blend=0.07)
        volume([0, 0.944, -0.005], [0.134, 0.066, 0.576], blend=0.044)
        volume([0, 0.442, -0.346], [0.146, 0.122, 0.185], -0.25, blend=0.05)
        for s in [-1, 1]:
            for t in [-1, 1]:
                volume([s * 0.057, 0.325, -0.346 + t * 0.061], [0.016, 0.046, 0.017], blend=0.012)
        link(1, -0.51, 0.72, 0.196, 0.72, 0.081)
        link(1, 0.12, 1.063, 0.137, 0.693, 0.057)
    poll, nose = bones[2]
    link(2, -0.18, 0.65, 0.102 if horse else 0.122, 0.885, 0.034)
    link(2, 0.076, 1.113, 0.068 if horse else 0.093, 0.845, 0.04)
    volume(nose, [0.081, 0.064, 0.081] if horse else [0.106, 0.072, 0.075], bone=2, blend=0.022)
    for s in [-1, 1]:
        volume(
            poll + [s * 0.061, 0.09, -0.042] if horse else poll + [s * 0.132, 0.014, -0.038],
            [0.021, 0.102, 0.028] if horse else [0.106, 0.038, 0.035],
            -0.31 if horse else 0.0,
            2,
            0.013,
        )
    link(3, -0.13, 1.28, 0.039 if horse else 0.018, 0.88, 0.015)
    link(4, -0.22, 1.13, 0.047 if horse else 0.014, 0.88, 0.015)
    volume(bones[4, 1], [0.025, 0.088, 0.028], 0.17, 4, 0.014)
    for i in range(5, len(bones), 5):
        fore = i in (5, 15)
        link(i, -0.51, 1.17, 0.11 if fore else 0.153, 0.775 if fore else 0.652, 0.055)
        if not fore:
            root = bones[i, 0]
            volume(root + [0, -0.112, -0.088], [0.099, 0.225, 0.13], -0.28, i, 0.058)
        link(i + 1, -0.39, 0.69, 0.067 if fore else 0.084, 0.77, 0.047)
        link(i + 1, -0.16, 1.08, 0.043 if fore else 0.051, 0.85, 0.031)
        link(i + 2, -0.116, 1.14, 0.024 if horse else 0.028, 0.834, 0.019)
        volume(bones[i + 2, 0], [0.034, 0.043, 0.038], bone=i + 2, blend=0.015)
        volume(bones[i + 3, 0], [0.029, 0.038, 0.033], bone=i + 3, blend=0.014)
        link(i + 3, -0.22, 1.13, 0.025, 0.92, 0.019)
        volume(bones[i + 4, 0] + [0, -0.004, 0.008], [0.042, 0.043, 0.058], -0.28, i + 4, 0.012)
    return weights if skin else dist


def bake(model, horse):
    import fast_simplification
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from skimage.measure import marching_cubes

    bones = skeleton(model, horse)
    scale = 100
    start = np.array([-34, -7, -104])
    grid = np.mgrid[-34:35, -7:166, -104:137].astype("f")
    points = (grid.reshape(3, -1).T / scale).copy()
    data = np.concatenate([field(p, bones, horse) for p in np.array_split(points, 12)])
    verts, faces, _, _ = marching_cubes(data.reshape(grid.shape[1:]), 0, allow_degenerate=False)
    verts, faces = fast_simplification.simplify(
        (verts + start) / scale,
        faces,
        target_count=11996,
        agg=5,
    )
    verts[:, 1] = np.maximum(verts[:, 1], 0.0)
    # Count all three edges, including the connection from the last to the first.
    edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    graph = coo_matrix((np.ones(len(edges)), edges.T), shape=(len(verts), len(verts)))
    count, _ = connected_components(graph, directed=False)
    if count != 1:
        raise ValueError(f"Detached geometry: {count} components")
    unique, incidence = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
    if (incidence != 2).any() or len(verts) - len(unique) + len(faces) != 2:
        raise ValueError(f"Non-manifold skin around {verts[unique[incidence != 2]][:3]}")
    # Positive signed volume gives outward triangle winding.
    p, q, r = verts[faces].transpose(1, 0, 2)
    if (np.cross(p, q) * r).sum() < 0:
        faces = faces[:, ::-1]
    weights = field(verts, bones, horse, True)
    chosen = np.argsort(-weights, axis=1)[:, :4]
    influence = np.take_along_axis(weights, chosen, axis=1)
    influence = np.rint(255 * influence / influence.sum(axis=1, keepdims=True))
    influence[:, 0] += 255 - influence.sum(axis=1)
    print(len(verts), "vertices,", len(faces), "faces,", count, "connected component")

    def encode(array):
        return base64.b64encode(array.tobytes()).decode("ascii")

    return dict(
        position=encode(np.round(verts * 16000).astype("<i2")),
        faces=encode(faces.astype("<u2")),
        joints=encode(chosen.astype("u1")),
        weights=encode(influence.astype("u1")),
        rest=bones.round(6).tolist(),
    )


def main():
    folder = Path("../apps/web/src/features/flight/models")
    gait = json.loads((folder / "nature.json").read_text(encoding="utf8"))["gait"]
    meshes = {k: bake(model["joints"], k == "horse") for k, model in gait.items()}
    (folder / "skin.json").write_text(
        json.dumps(meshes, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    main()
