import hashlib
import json
from collections import Counter

import cv2
import numpy as np
from haining_paths import ASSETS, REVIEW, STUDY, WORKSPACE
from PIL import Image, ImageDraw, ImageFont

root = ASSETS / "tour-captures/outdoor"
out = STUDY
rows = json.loads((root / "views.json").read_text(encoding="utf-8-sig"))
thresholds = {
    "north-teaching": 100,
    "bridge-night": 100,
    "west-buildings": 16,
    "east-buildings": 8,
    "lake-east": 11,
    "south-teaching": 2,
}
chosen = []
excluded = Counter()
hashes = []
for row in rows:
    group = row["cameraCenterGroup"]
    i = row["viewIndex"]
    if i < thresholds.get(group, 1):
        excluded["scene_transition_or_unconfirmed"] += 1
        continue
    p = root / row["file"]
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ValueError(p)
    with Image.open(p) as img:
        w, h = img.size
        small = np.array(
            img.crop((60, 45, w - 125, h - 65))
            .convert("L")
            .resize((32, 32), Image.Resampling.LANCZOS),
            np.float32,
        )
    coeff = cv2.dct(small)[:8, :8].flatten()[1:]
    summary = coeff > np.median(coeff)
    if any(np.sum(old != summary) <= 4 for old in hashes):
        excluded["near_duplicate"] += 1
        continue
    hashes.append(summary)
    chosen.append(dict(row, width=w, height=h, light="night" if "night" in group else "day"))
meta = {
    "source": "https://www.720yun.com/vr/dd526aifcbw",
    "scope": "local visual references, no grant of redistribution inferred",
    "capture_root": root.relative_to(WORKSPACE).as_posix(),
    "raw": len(rows),
    "selected": len(chosen),
    "excluded": dict(excluded),
    "scene_groups": dict(Counter(r["cameraCenterGroup"] for r in chosen)),
    "station_note": (
        'A scene ID represents a panorama, not a surveyed independent camera position. '
        'Rotations share a center. Tour labels and stitching may remain in views.'
    ),
    "views": chosen,
}
(out / "tour-selection.json").write_text(
    json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf8"
)
print(
    meta["raw"],
    meta["selected"],
    meta["excluded"],
    meta["scene_groups"],
    Counter((r["width"], r["height"]) for r in chosen),
)
items = [
    ("library-exterior/06.jpg", "图书馆外与钟楼"),
    ("lake-aerial/07.jpg", "求真湖与校园"),
    ("west-lecture/04.jpg", "教学区庭院"),
    ("east-gate/05.jpg", "东门周边"),
]
sheet = Image.new("RGB", (1200, 720), "#16242d")
draw = ImageDraw.Draw(sheet)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 19)
for n, (name, label) in enumerate(items):
    with Image.open(root / name) as im:
        w, h = im.size
        crop = im.crop((int(w * 0.075), int(h * 0.11), int(w * 0.88), int(h * 0.86)))
        crop.thumbnail((600, 322))
        x = n % 2 * 600
        y = n // 2 * 360
        sheet.paste(crop, (x + (600 - crop.width) // 2, y + (322 - crop.height) // 2))
        draw.text((x + 15, y + 327), label, font=font, fill="white")
sheet.save(REVIEW / "campus-views.jpg", quality=93)
