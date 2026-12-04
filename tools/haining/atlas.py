"""Build an offline, source-linked campus photo index, merging repeated tour station IDs."""

import hashlib
import json
import os
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from haining_paths import REVIEW, STUDY
from PIL import Image, ImageDraw, ImageFont, ImageOps

here = STUDY
ws = here.parents[2]
source = ws / "Caches/maps/campus/haining/tour-captures"
survey = source / "campus"
outdoor = json.loads((here / "tour-selection.json").read_text(encoding="utf8"))
previous_labels = {
    r["id"]: r["label"] for r in json.loads((survey / "stations.json").read_text(encoding="utf8"))
}
previous_labels[72] = "图书馆外景"
omit = {
    (137, "01.jpg"),
    (137, "02.jpg"),
    (137, "03.jpg"),
    (137, "04.jpg"),
    (138, "02.jpg"),
    (138, "03.jpg"),
}
stations = {}
signatures = []
drops = Counter()
inputs = Counter()
cv2.setNumThreads(1)


def register(sid, label, region, path, expected, batch):
    inputs[batch] += 1
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Missing or changed source file: {path}")
    if (sid, path.name) in omit:
        drops["unconfirmed"] += 1
        return
    img = Image.open(path).convert("L")
    width, height = img.size
    im = np.array(
        img.crop((int(width * 0.07), int(height * 0.18), int(width * 0.8), int(height * 0.86)))
    )
    area = cv2.resize(im, (32, 32), interpolation=cv2.INTER_AREA)
    coeff = cv2.dct(area.astype("float32"))[:8, :8].flatten()[1:]
    sig = coeff > np.median(coeff)
    if any(np.count_nonzero(old != sig) <= 5 for old in signatures):
        drops["near duplicate"] += 1
        return
    # Score real detail in multiple patches, avoiding the minimap and edges.
    cell = []
    for line in np.array_split(im, 3, axis=0):
        for tile in np.array_split(line, 3, axis=1):
            cell.append(float(cv2.Laplacian(tile, cv2.CV_32F).var()))
    if np.median(cell) < 18 and batch == "walkthrough":
        drops["soft or transitioning"] += 1
        return
    signatures.append(sig)
    item = stations.setdefault(sid, dict(id=sid, label=label, region=region, frames=[]))
    if batch == "walkthrough":
        item.update(label=label, region=region)
    item["frames"].append(
        dict(
            url=Path(os.path.relpath(path, here)).as_posix(),
            width=width,
            height=height,
            sharp=round(float(np.median(cell)), 1),
        )
    )


for view in outdoor["views"]:
    sid = view["scene"]
    cat = {66: "学术大讲堂", 72: "图书馆"}.get(sid, "校园风光")
    register(
        sid,
        previous_labels.get(sid, view["cameraCenterGroup"]),
        cat,
        source / "outdoor" / view["file"],
        view["sha256"],
        "outdoor",
    )
for path in sorted((survey / "verified").glob("*/source.json")):
    data = json.loads(path.read_text(encoding="utf8"))
    s = data["station"]
    region = s["categories"][-1] if s["categories"] else "校园风光"
    for record in data["records"]:
        register(
            s["id"],
            s["label"],
            region,
            path.parent / record["file"],
            record["sha256"],
            "walkthrough",
        )
catalog = sorted(stations.values(), key=lambda i: i["id"])
for item in catalog:
    panorama = Path("panoramas") / (str(item["id"]).zfill(3) + ".jpg")
    if (here / panorama).is_file():
        item["panorama"] = panorama.as_posix()
stats = dict(
    entries=len(catalog),
    captures=sum(len(s["frames"]) for s in catalog),
    input=dict(inputs),
    excluded=dict(drops),
    regions=dict(Counter(s["region"] for s in catalog)),
)
payload = json.dumps(catalog, ensure_ascii=False).replace("</", "<\\/")
(here / "campus-photo-index.json").write_text(
    json.dumps(
        dict(source=outdoor["source"], stats=stats, stations=catalog), ensure_ascii=False, indent=2
    ),
    encoding="utf-8",
)
html = (
    (Path(__file__).with_name("atlas-template.html"))
    .read_text(encoding="utf8")
    .replace("CATALOG_DATA", payload)
)
(here / "campus.html").write_text(html, encoding="utf8")
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 19)
targets = [(72, 6), (147, 6), (111, 4), (137, 1), (95, 3), (75, 3), (69, 3), (189, 4), (153, 3)]
selected = [(sid, angle) for sid, angle in targets if sid in stations]
board = Image.new("RGB", (1200, ((len(selected) + 2) // 3) * 234), "#132128")
pen = ImageDraw.Draw(board)
for k, (sid, angle) in enumerate(selected):
    item = stations[sid]
    rec = item["frames"][min(angle - 1, len(item["frames"]) - 1)]
    with Image.open(here / rec["url"]) as image:
        w, h = image.size
        crop = image.crop((int(w * 0.03), int(h * 0.065), int(w * 0.825), int(h * 0.93)))
        crop = ImageOps.fit(crop, (390, 195), method=Image.Resampling.LANCZOS)
    x = (k % 3) * 400 + 5
    y = (k // 3) * 234 + 2
    board.paste(crop, (x, y))
    pen.text((x + 6, y + 199), item["label"], font=font, fill="#ffffff")
board.save(REVIEW / "campus-places.jpg", quality=94)
print(json.dumps(stats, ensure_ascii=False))
