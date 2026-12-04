"""Screen distinct tour stations for common, spatially distributed local features."""

import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from haining_paths import REVIEW, STUDY, WORKSPACE

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import cv2
import numpy as np

out = STUDY
m = json.loads((out / "tour-selection.json").read_text(encoding="utf8"))
root = WORKSPACE / m["capture_root"].replace(chr(92), "/")
groups = defaultdict(list)
for r in m["views"]:
    if r["light"] == "day":
        groups[r["cameraCenterGroup"]].append(r["file"])
cv2.setNumThreads(1)
cv2.setRNGSeed(516)


def extract(name):
    gray = cv2.imread(str(root / name), 0)
    gray = cv2.resize(
        gray, (800, round(gray.shape[0] * 800 / gray.shape[1])), interpolation=cv2.INTER_AREA
    )
    h, w = gray.shape
    mask = np.full((h, w), 255, np.uint8)
    mask[:20, :] = 0
    mask[-40:, :] = 0
    mask[:75, -105:] = 0
    mask[:, :8] = 0
    mask[:, -8:] = 0
    # Exclude hotspot labels with a horizontal, low-texture dark translucent container.
    lines = cv2.Canny(gray, 60, 100)
    lines = cv2.morphologyEx(lines, cv2.MORPH_OPEN, np.ones((1, 21), "B"))
    for cont in cv2.findContours(lines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, ww, hh = cv2.boundingRect(cont)
        if 26 <= ww <= 220 and hh < 5:
            mask[max(0, y - 10) : y + 12, max(0, x - 3) : x + ww + 3] = 0
    k, d = cv2.SIFT_create(nfeatures=1250).detectAndCompute(gray, mask)
    if d is None:
        return np.empty((0, 2)), None
    xy = np.asarray([p.pt for p in k], np.float32)
    d = np.sqrt(d / (d.sum(1, keepdims=True) + 1e-7))
    return xy, d


def evenly(a, n):
    return [a[i] for i in np.linspace(0, len(a) - 1, min(n, len(a))).astype(int)]


names = [p for group in groups.values() for p in evenly(group, 10)]
with ThreadPoolExecutor(3) as pool:
    features = dict(zip(names, pool.map(extract, names), strict=True))
print("matching", len(names), "frames", flush=True)


def targets(j):
    tgt = names[j]
    xy2, d2 = features[tgt]
    index = cv2.flann_Index(d2, dict(algorithm=1, trees=4))
    result = []
    for src in names[:j]:
        if Path(src).parent == Path(tgt).parent:
            continue
        xy1, d1 = features[src]
        ids, ds = index.knnSearch(d1, 2, params=dict(checks=30))
        ok = ds[:, 0] < (0.73**2) * ds[:, 1]
        if sum(ok) < 24:
            continue
        # Enforce unique target features before estimating epipolar geometry.
        oi = np.where(ok)[0]
        order = np.argsort(ds[oi, 0])
        oi = oi[order]
        _, unique = np.unique(ids[oi, 0], return_index=True)
        oi = oi[unique]
        if len(oi) < 24:
            continue
        p, q = xy1[oi], xy2[ids[oi, 0]]
        F, inside = cv2.findFundamentalMat(p, q, cv2.USAC_MAGSAC, 1.25, 0.999, 2500)
        if inside is None:
            continue
        good = inside.ravel().astype(bool)
        p, q = p[good], q[good]
        if len(p) < 22:
            continue
        coverage = min(cv2.contourArea(cv2.convexHull(t)) / 360000 for t in (p, q))
        if coverage < 0.06:
            continue
        H, planar = cv2.findHomography(p, q, cv2.RANSAC, 2.5)
        result.append(
            {
                "a": src,
                "b": tgt,
                "inliers": len(p),
                "coverage": round(coverage, 3),
                "explained_by_homography": round(float(planar.mean()), 3)
                if planar is not None
                else None,
            }
        )
    return result


with ThreadPoolExecutor(3) as pool:
    rows = [e for run in pool.map(targets, range(len(names))) for e in run]
rows.sort(key=lambda r: r["inliers"], reverse=True)
(REVIEW / "cross-station.json").write_text(
    json.dumps(
        {
            "source_manifest": "tour-selection.json",
            "images_screened": names,
            "pairs": rows,
            "meaning": (
                'Robust feature correspondences only. Matches alone do not establish '
                'metric scale, translation, or a usable scene.'
            ),
        },
        indent=2,
    )
)
print("verified pairs", len(rows), rows[:8], flush=True)
