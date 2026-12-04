"""Compare independent tour stations around the library and bell tower on CPU."""

import json

import cv2
import numpy as np
from haining_paths import REVIEW, STUDY
from PIL import Image, ImageDraw, ImageFont

here = STUDY
atlas = json.loads((here / "campus-photo-index.json").read_text(encoding="utf8"))["stations"]
cv2.setNumThreads(2)
cv2.setRNGSeed(19)
group = {row["id"]: row for row in atlas}
sift = cv2.SIFT_create(nfeatures=4000, contrastThreshold=0.025)


def extract(frame):
    source = cv2.imdecode(np.fromfile(here / frame["url"], np.uint8), cv2.IMREAD_COLOR)
    h, w = source.shape[:2]
    img = source[int(h * 0.08) : int(h * 0.93), int(w * 0.02) : int(w * 0.815)]
    img = cv2.resize(
        img, (900, int(900 * img.shape[0] / img.shape[1])), interpolation=cv2.INTER_AREA
    )
    kp, d = sift.detectAndCompute(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), None)
    if d is None:
        return None
    xy = np.float32([p.pt for p in kp])
    d = np.sqrt(d / (d.sum(1, keepdims=True) + 1e-8))
    return xy, d, img


left, right = 72, 147
data = {sid: [(f, extract(f)) for f in group[sid]["frames"]] for sid in [left, right]}
out = []
for fb, b in data[right]:
    if b is None:
        continue
    qb, db, ib = b
    idx = cv2.flann_Index(db, dict(algorithm=1, trees=4))
    for fa, a in data[left]:
        if a is None:
            continue
        qa, da, ia = a
        ids, dist = idx.knnSearch(da, 2, params=dict(checks=48))
        good = np.where(dist[:, 0] < 0.76**2 * dist[:, 1])[0]
        if len(good) < 16:
            continue
        good = good[np.argsort(dist[good, 0])]
        _, unique = np.unique(ids[good, 0], return_index=True)
        good = good[unique]
        p = qa[good]
        q = qb[ids[good, 0]]
        F, mask = cv2.findFundamentalMat(p, q, cv2.USAC_MAGSAC, 1.15, 0.999, 5000)
        if mask is None:
            continue
        ok = mask.ravel() > 0
        p = p[ok]
        q = q[ok]
        if len(p) < 16:
            continue
        H, plane = cv2.findHomography(p, q, cv2.USAC_MAGSAC, 2)
        hull = min(
            cv2.contourArea(cv2.convexHull(z)) / (im.shape[0] * im.shape[1])
            for z, im in [(p, ia), (q, ib)]
        )
        cells = min(len(set((int(x // 75), int(y // 75)) for x, y in z)) for z in (p, q))
        if cells < 3 or hull < 0.008:
            continue
        out.append(
            (
                len(p),
                hull,
                cells,
                round(float(plane.mean()), 3) if plane is not None else None,
                fa["url"],
                fb["url"],
                p,
                q,
                ia,
                ib,
            )
        )
out.sort(key=lambda x: (x[0] * min(x[1], 0.13), x[0]), reverse=True)
records = [
    dict(inliers=n, coverage=round(hull, 3), grid_cells=cells, homography_fraction=plan, a=fa, b=fb)
    for n, hull, cells, plan, fa, fb, *_ in out
]
(REVIEW / "tower-matches.json").write_text(
    json.dumps(dict(stations=[left, right], pairs=records), ensure_ascii=False, indent=2),
    encoding="utf8",
)
if out:
    n, hull, cells, plan, fa, fb, p, q, ia, ib = out[0]
    A = Image.fromarray(cv2.cvtColor(ia, cv2.COLOR_BGR2RGB))
    B = Image.fromarray(cv2.cvtColor(ib, cv2.COLOR_BGR2RGB))
    sheet = Image.new("RGB", (1800, max(A.height, B.height) + 46), "#18252c")
    sheet.paste(A)
    sheet.paste(B, (900, 0))
    pen = ImageDraw.Draw(sheet)
    colors = ["#ffbc32", "#e9ff87", "#64e2ff", "#fa88d1", "#71ffcc", "#fff6c2"]
    used = set()
    for (x, y), (u, v) in zip(p, q, strict=True):
        cell = (int(x // 70), int(y // 70))
        if cell in used:
            continue
        used.add(cell)
        c = colors[(len(used) - 1) % len(colors)]
        for a, b in [(x, y), (900 + u, v)]:
            pen.ellipse((a - 6, b - 6, a + 6, b + 6), outline=c, width=3)
            pen.text((a + 6, b - 12), str(len(used)), fill=c, stroke_width=1, stroke_fill="black")
        if len(used) == 16:
            break
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 22)
    for x, label in [(12, "图书馆外景"), (912, "钟楼广场")]:
        pen.text((x, sheet.height - 37), label, font=font, fill="white")
    sheet.thumbnail((1400, 800))
    sheet.save(REVIEW / "tower-matches.jpg", quality=95)
print("candidate image pairs", len(out), records[:2], flush=True)
