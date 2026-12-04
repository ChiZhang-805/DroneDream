"""Front-to-back CPU rasterizer for the isotope Gaussian photo seeds in the Gazebo local frame."""

from pathlib import Path

import numpy as np


def read_gaussians(p):
    with Path(p).open("rb") as f:
        while True:
            line = f.readline()
            if line == b"end_header\n":
                break
            if not line or line.startswith(b"format ") and b"binary_little_endian" not in line:
                raise ValueError(p)
        return np.fromfile(f, dtype="<f4").reshape(-1, 17)


def projection(splats, R, t, K, w, h):
    cam = splats[:, :3] @ R.T + t
    s = np.exp(splats[:, 10])
    ind = np.where(cam[:, 2] > 0.1)[0]
    x, y, z = cam[ind].T
    fx, fy = K[0, 0], K[1, 1]
    u = fx * x / z + K[0, 2]
    v = fy * y / z + K[1, 2]
    sx = (s[ind] * fx / z) ** 2
    sy = (s[ind] * fy / z) ** 2
    a = sx * (1 + (x / z) ** 2) + 0.16
    b = np.sqrt(sx * sy) * x * y / z**2
    c = sy * (1 + (y / z) ** 2) + 0.16
    det = np.maximum(a * c - b * b, 1e-8)
    radius = np.ceil(3 * np.sqrt(np.maximum(a, c) + np.abs(b))).clip(1, 10).astype(int)
    cx = np.rint(u).astype(int)
    cy = np.rint(v).astype(int)
    opacity = 1 / (1 + np.exp(-splats[ind, 9]))
    kept = (u >= -10) & (u < w + 10) & (v >= -10) & (v < h + 10)
    pixel = []
    ids = []
    weights = []
    for dy in range(-radius.max(), radius.max() + 1):
        for dx in range(-radius.max(), radius.max() + 1):
            px, py = cx + dx, cy + dy
            ddx, ddy = px - u, py - v
            power = (c * ddx**2 - 2 * b * ddx * ddy + a * ddy**2) / det
            good = (
                kept
                & (px >= 0)
                & (px < w)
                & (py >= 0)
                & (py < h)
                & (power < 9)
                & (abs(dx) <= radius)
                & (abs(dy) <= radius)
            )
            if np.any(good):
                pixel.append((py[good] * w + px[good]).astype(np.int32))
                ids.append(ind[good].astype(np.int32))
                weights.append((opacity[good] * np.exp(-0.5 * power[good])).astype("f"))
    if not pixel:
        return (
            np.array([], dtype="i"),
            np.array([], dtype="i"),
            np.array([], dtype="f"),
            np.zeros(h * w, "f"),
        )
    pix = np.concatenate(pixel)
    ids = np.concatenate(ids)
    alpha = np.concatenate(weights)
    order = np.lexsort((cam[ids, 2], pix))
    pix, ids, alpha = pix[order], ids[order], alpha[order]
    first = np.r_[True, pix[1:] != pix[:-1]]
    exclusive = np.empty(len(alpha), "d")
    exclusive[0] = 0
    np.cumsum(np.log1p(-alpha[:-1]).astype("d"), out=exclusive[1:])
    base = exclusive[np.where(first)[0]][np.cumsum(first) - 1]
    weights = (alpha * np.exp(exclusive - base)).astype("f")
    total = np.bincount(pix, weights, minlength=h * w).astype("f")
    return pix, ids, weights, total


def render(splats, R, t, K, w, h):
    pix, ids, weights, total = projection(splats, R, t, K, w, h)
    rgb = np.clip(splats[:, 6:9] * 0.28209479177387814 + 0.5, 0, 1)
    result = np.stack(
        [np.bincount(pix, weights * rgb[ids, i], minlength=w * h) for i in range(3)], axis=1
    )
    result += (1 - total[:, None]) * np.array([0.288, 0.308, 0.32])
    return np.clip(np.rint(result.reshape(h, w, 3) * 255), 0, 255).astype("uint8"), total.reshape(
        h, w
    )
