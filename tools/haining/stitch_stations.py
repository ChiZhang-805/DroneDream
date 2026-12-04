"""Stitch individual tour camera stations on CPU using their overlapping headings."""

import json

import cv2
import numpy as np
from haining_paths import STUDY

here = STUDY
stations = json.loads((here / "campus-photo-index.json").read_text(encoding="utf8"))["stations"]
dst = here / "panoramas"
dst.mkdir(exist_ok=True)
cv2.ocl.setUseOpenCL(False)
cv2.setNumThreads(3)
cv2.setRNGSeed(31)
results = []
for s in stations:
    if s["id"] not in {6, 8, 66, 72, 75, 95, 111, 134, 137, 147, 153, 162, 210}:
        continue
    batches = {}
    for rec in s["frames"]:
        p = here / rec["url"]
        batches.setdefault(p.parent, []).append(p)
    paths = max(batches.values(), key=len)
    imgs = []
    for p in paths:
        image = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
        h, w = image.shape[:2]
        image = image[int(h * 0.075) : int(h * 0.90), int(w * 0.02) : int(w * 0.82)]
        imgs.append(image)
    if len(imgs) < 3:
        continue
    stitch = cv2.Stitcher_create(cv2.Stitcher_PANORAMA)
    stitch.setPanoConfidenceThresh(0.7)
    stitch.setRegistrationResol(0.48)
    stitch.setCompositingResol(-1)
    try:
        status, pano = stitch.stitch(imgs)
        if status:
            continue
        used = stitch.component()
        if len(used) < 3:
            continue
        mask = np.any(pano > 3, axis=2)
        if mask is None or not mask.any():
            continue
        result = dst / (str(s["id"]).zfill(3) + ".jpg")
        ok, encoded = cv2.imencode(".jpg", pano, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise RuntimeError("encoding failed")
        result.write_bytes(encoded.tobytes())
        row = dict(
            id=s["id"],
            label=s["label"],
            size=[pano.shape[1], pano.shape[0]],
            sources=[paths[i].name for i in used],
            folder=str(paths[0].resolve().parent.relative_to(here.parents[2])),
            valid_area_fraction=round(np.count_nonzero(mask) / mask.size, 3),
        )
        results.append(row)
        print(row["id"], row["size"], len(used), flush=True)
    except cv2.error as error:
        print(s["id"], str(error)[:200], flush=True)
(dst / "stations.json").write_text(
    json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8"
)
