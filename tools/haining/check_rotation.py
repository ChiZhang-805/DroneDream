"""Reproject other photographs at a tour station into a reserved view on CPU."""

import json

import cv2
import numpy as np
from haining_paths import REVIEW, STUDY
from PIL import Image, ImageDraw, ImageFont

cv2.setNumThreads(2)
root = STUDY
assets = root.parents[2] / "Caches/maps/campus/haining/tour-captures"
groups = [
    ("图书馆外景", "outdoor/library-exterior"),
    ("教学区庭院", "outdoor/west-lecture"),
    ("求真湖鸟瞰", "outdoor/lake-aerial"),
    ("钟楼广场", "campus/verified/147"),
    ("图书馆中庭", "campus/verified/075"),
]
sift = cv2.SIFT_create(nfeatures=3500)
matcher = cv2.BFMatcher()
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 20)
board = Image.new("RGB", (1040, len(groups) * 232), "#18232b")
draw = ImageDraw.Draw(board)
measures = []
for index, (name, group) in enumerate(groups):
    paths = sorted((assets / group).glob("*.jpg"))
    if not paths:
        continue

    def load(path):
        original = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        h, w = original.shape[:2]
        original = original[int(h * 0.08) : int(h * 0.93), int(w * 0.025) : int(w * 0.815)]
        return cv2.resize(
            original,
            (704, round(704 * original.shape[0] / original.shape[1])),
            interpolation=cv2.INTER_AREA,
        )

    # Target is reserved before fitting; its descriptors are used only to estimate the viewing
    # direction.
    target_index = len(paths) // 2
    target = load(paths[target_index])
    H, W = target.shape[:2]
    keys, desc = sift.detectAndCompute(target, None)
    weights = np.zeros((H, W), np.float32)
    total = np.zeros((H, W, 3), np.float32)
    used = []
    errors = []
    for i, path in enumerate(paths):
        if i == target_index:
            continue
        other = load(path)
        kk, dd = sift.detectAndCompute(other, None)
        if dd is None:
            continue
        matches = [a for a, b in matcher.knnMatch(dd, desc, k=2) if a.distance < 0.72 * b.distance]
        if len(matches) < 32:
            continue
        p = np.float32([kk[m.queryIdx].pt for m in matches])
        q = np.float32([keys[m.trainIdx].pt for m in matches])
        warp, fit = cv2.findHomography(p, q, cv2.USAC_MAGSAC, 2)
        if warp is None:
            continue
        good = fit.ravel().astype(bool)
        if sum(good) < 28 or cv2.contourArea(cv2.convexHull(q[good])) < 0.035 * W * H:
            continue
        change = np.median(np.linalg.norm(q[good] - p[good], axis=1))
        if change < 15:
            continue
        mask = np.zeros(other.shape[:2], np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(p[good]).astype("int32"), 255)
        mask = cv2.dilate(mask, np.ones((15, 15), np.uint8))
        norm = np.clip(cv2.distanceTransform(mask, cv2.DIST_L2, 3) / 24, 0, 1)
        sc = cv2.warpPerspective(norm, warp, (W, H))
        rgb = cv2.warpPerspective(other, warp, (W, H))
        total += rgb * sc[:, :, None]
        weights += sc
        used.append(path.name)
        errors.extend(
            np.linalg.norm(
                cv2.perspectiveTransform(p[good, None, :], warp)[:, 0, :] - q[good], axis=1
            )
        )
    valid = weights > 0.06
    estimate = np.full_like(target, 55)
    estimate[valid] = np.clip(total[valid] / weights[valid, None], 0, 255).astype("uint8")
    def metric(x):
        return round(float(x), 3)
    measures.append(
        dict(
            location=name,
            station=group,
            held_out=paths[target_index].name,
            inputs=used,
            covered_fraction=metric(np.mean(valid)),
            mean_abs_error_0_to_255=metric(
                np.mean(np.abs(estimate[valid].astype(float) - target[valid]))
            )
            if valid.any()
            else None,
            median_feature_error_px=metric(np.median(errors)) if errors else None,
        )
    )
    for j, im in enumerate([target, estimate]):
        im = Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB))
        im.thumbnail((510, 200))
        board.paste(im, (j * 520 + (520 - im.width) // 2, index * 232))
    draw.text((22, index * 232 + 200), name + " · 留出实景", font=font, fill="white")
    draw.text(
        (535, index * 232 + 200),
        f"其他朝向重投影 · 覆盖 {valid.mean():.0%}",
        font=font,
        fill="white",
    )
board.save(REVIEW / "rotation-comparison.jpg", quality=92)
(REVIEW / "rotation-comparison.json").write_text(
    json.dumps(measures, ensure_ascii=False, indent=2), encoding="utf8"
)
print([(r["location"], r["covered_fraction"], r["mean_abs_error_0_to_255"]) for r in measures])
