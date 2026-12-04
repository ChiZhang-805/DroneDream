import os

os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["OMP_NUM_THREADS"] = "3"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import json
import sys

import cv2
import numpy as np
import pycolmap as pc
from haining_paths import CACHE, STUDY

cv2.setNumThreads(2)
root = CACHE / "video"
out = STUDY / "video-models"


def solve(name, source, lo, hi, step):
    cap = cv2.VideoCapture(
        str(root / (source + ".mp4")),
        cv2.CAP_FFMPEG,
        [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE],
    )
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps:
        return
    work = out / name
    images = work / "images"
    sparse = work / "sparse"
    images.mkdir(exist_ok=True, parents=True)
    sparse.mkdir(exist_ok=True)
    if (work / "result.json").is_file():
        return
    frames = []
    for i in range(lo, hi + 1, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, f = cap.read()
        if not ok:
            continue
        filename = f"{i:07d}.jpg"
        cv2.imwrite(str(images / filename), f, [cv2.IMWRITE_JPEG_QUALITY, 97])
        frames.append(filename)
    cap.release()
    if len(frames) < 6:
        return
    ex = pc.FeatureExtractionOptions()
    ex.use_gpu = False
    ex.num_threads = 3
    ex.max_image_size = 1500
    ex.sift.max_num_features = 4000
    ma = pc.FeatureMatchingOptions()
    ma.use_gpu = False
    ma.num_threads = 3
    seq = pc.SequentialPairingOptions()
    seq.overlap = 5
    seq.quadratic_overlap = True
    seq.loop_detection = False
    seq.num_threads = 3
    opts = pc.IncrementalPipelineOptions()
    opts.num_threads = 3
    opts.mapper.num_threads = 3
    opts.ba_use_gpu = False
    opts.random_seed = 31
    opts.mapper.random_seed = 31
    opts.max_runtime_seconds = 95
    opts.min_model_size = 4
    db = str(work / "features.db")
    pc.extract_features(
        db,
        str(images),
        image_names=frames,
        camera_mode=pc.CameraMode.SINGLE,
        camera_model="SIMPLE_PINHOLE",
        extraction_options=ex,
        device=pc.Device.cpu,
    )
    pc.match_sequential(db, matching_options=ma, pairing_options=seq, device=pc.Device.cpu)
    models = pc.incremental_mapping(db, str(images), str(sparse), options=opts)
    rows = []
    for k, m in models.items():
        m.export_PLY(str(work / ("component-" + str(k) + ".ply")))
        pts = list(m.points3D.values())
        rows.append(
            {
                "model": int(k),
                "registered": m.num_reg_images(),
                "points": len(pts),
                "mean_error_px": m.compute_mean_reprojection_error(),
                "points_seen_by_three_or_more": sum(p.track.length() >= 3 for p in pts),
                "median_track_length": float(np.median([p.track.length() for p in pts]))
                if pts
                else 0,
                "views": sorted(i.name for i in m.images.values() if i.has_pose),
            }
        )
    result = {
        "source": source,
        "first": lo,
        "last": hi,
        "fps": fps,
        "images": len(frames),
        "models": rows,
        "gpu": False,
        "scale": "undetermined",
        "method": "CPU SIFT, per-shot shared pinhole, incremental SfM",
        "gaussian_trained": False,
    }
    (work / "result.json").write_text(json.dumps(result, indent=2))
    print(
        name,
        [(r["registered"], r["points"], r["points_seen_by_three_or_more"]) for r in rows],
        flush=True,
    )


for spec in sys.argv[1:]:
    name, source, lo, hi, step = spec.split(":")
    solve(name, source, int(lo), int(hi), int(step))
