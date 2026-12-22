"""Build per-shot SfM inputs for the shared GPU trainer, without metric claims."""

import argparse
import hashlib
import os

os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["OMP_NUM_THREADS"] = "3"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import json

import cv2
import numpy as np
import pycolmap as pc
from haining_paths import ASSETS, STUDY

cv2.setNumThreads(2)
root = ASSETS / "video"
out = STUDY / "video-models"


def solve(name, source, lo, hi, step, *, focal_ratio=None, trim=0):
    if not all(x.replace("-", "").isalnum() for x in (name, source)):
        raise ValueError("Expected local shot and clip names")
    cap = cv2.VideoCapture(
        str(root / (source + ".mp4")),
        cv2.CAP_FFMPEG,
        [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE],
    )
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps:
        raise ValueError(f"Cannot read source video {source}")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if lo < 0 or lo > hi or step <= 0 or hi >= int(cap.get(cv2.CAP_PROP_FRAME_COUNT)):
        raise ValueError("Invalid inclusive frame range")
    if not 0 <= trim < height // 2 or (trim and not focal_ratio):
        raise ValueError(
            "Bottom crop requires an explicit camera prior and at least half the frame"
        )
    if focal_ratio is not None and not 0.35 <= focal_ratio <= 3:
        raise ValueError("Unsupported focal length prior")
    work = out / name
    images = work / "images"
    sparse = work / "sparse"
    images.mkdir(exist_ok=True, parents=True)
    sparse.mkdir(exist_ok=True)
    if (work / "result.json").is_file():
        cap.release()
        prior = json.loads((work / "result.json").read_bytes())
        if (
            (prior["source"], prior["first"], prior["last"], prior.get("focal_ratio"))
            != (
                source,
                lo,
                hi,
                focal_ratio,
            )
            or prior.get("step", step) != step
            or prior.get("trim", 0) != trim
        ):
            raise ValueError("Existing shot uses different source frames or intrinsics")
        if "step" in prior:
            summarize(work, source, lo, hi, step, focal_ratio, fps, width, trim)
        return
    frames = []
    for i in range(lo, hi + 1, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, f = cap.read()
        if not ok:
            raise ValueError(f"Missing frame {i}")
        filename = f"{i:07d}.jpg"
        # Leave the original clip untouched. Exclude the subtitle strip from
        # both feature matching and training, keeping the original principal point.
        if not cv2.imwrite(
            str(images / filename), f[: height - trim], [cv2.IMWRITE_JPEG_QUALITY, 97]
        ):
            raise OSError(f"Image write failed: {filename}")
        frames.append(filename)
    cap.release()
    if len(frames) < 6:
        return
    ex = pc.FeatureExtractionOptions()
    ex.use_gpu = False
    ex.num_threads = 3
    ex.max_image_size = 2048
    ex.sift.max_num_features = 8192
    ma = pc.FeatureMatchingOptions()
    ma.use_gpu = False
    ma.num_threads = 3
    seq = pc.SequentialPairingOptions()
    seq.overlap = 10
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
    reader = pc.ImageReaderOptions()
    if focal_ratio is not None:
        # Short, near-planar shots can drive free focal length to infinity.
        # Explicit priors stay marked as estimates, including after export.
        reader.camera_params = f"{width * focal_ratio},{width / 2},{height / 2}"
        opts.ba_refine_focal_length = False
        opts.mapper.init_min_tri_angle = 1.5
    db = str(work / "features.db")
    pc.extract_features(
        db,
        str(images),
        image_names=frames,
        camera_mode=pc.CameraMode.SINGLE,
        camera_model="SIMPLE_PINHOLE",
        reader_options=reader,
        extraction_options=ex,
        device=pc.Device.cpu,
    )
    pc.match_sequential(db, matching_options=ma, pairing_options=seq, device=pc.Device.cpu)
    pc.incremental_mapping(db, str(images), str(sparse), options=opts)
    summarize(work, source, lo, hi, step, focal_ratio, fps, width, trim)


def summarize(work, source, lo, hi, step, focal_ratio, fps, width, trim):
    # COLMAP can renumber connected components by size on export. The
    # trainer reopens the files, so choose by the *persisted* reconstruction.
    sparse, images = work / "sparse", work / "images"
    rows = []
    for directory in sorted(sparse.iterdir()):
        if not directory.name.isdecimal() or not (directory / "images.bin").is_file():
            continue
        k = int(directory.name)
        m = pc.Reconstruction(str(directory))
        m.export_PLY(str(work / ("component-" + str(k) + ".ply")))
        pts = list(m.points3D.values())
        cameras = [i for i in m.images.values() if i.has_pose]
        if not pts or not cameras:
            continue
        centers = np.array([i.projection_center() for i in cameras])
        baseline = np.linalg.norm(centers[None] - centers[:, None], axis=2).max()
        depth = np.median(np.linalg.norm([p.xyz for p in pts] - centers.mean(0), axis=1))
        focal = cameras[0].camera.focal_length
        rows.append(
            {
                "model": int(k),
                "registered": m.num_reg_images(),
                "focal_px": focal,
                "baseline_depth_ratio": float(baseline / depth),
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
        "step": step,
        "trim": trim,
        "focal_ratio": focal_ratio,
        "fps": fps,
        "images": len(list(images.glob("*.jpg"))),
        "models": rows,
        "gpu": False,
        "scale": "undetermined",
        "method": "CPU SIFT, per-shot shared pinhole, incremental SfM",
    }
    (work / "result.json").write_text(json.dumps(result, indent=2))
    supported = [
        r
        for r in rows
        if r["registered"] >= 10
        and 0.35 <= r["focal_px"] / width <= 3
        and r["mean_error_px"] < 2
        and r["baseline_depth_ratio"] > 0.02
        and r["points_seen_by_three_or_more"] >= 200
    ]
    if supported:
        best = max(supported, key=lambda r: (r["registered"], r["points_seen_by_three_or_more"]))
        model_dir = sparse / str(best["model"])
        files = list(model_dir.glob("*.bin")) + [images / n for n in best["views"]]
        receipt = dict(
            complete=True,
            source=source,
            focal_ratio_prior=focal_ratio,
            registered_views=best["registered"],
            seed_points=best["points"],
            scope="Local research only. Relative SfM frame, no ENU registration.",
            definition=dict(images="images", reconstruction=model_dir.relative_to(work).as_posix()),
            inputs={
                p.relative_to(work).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in files
            },
        )
        (work / "source.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        work.name,
        [(r["registered"], r["points"], r["points_seen_by_three_or_more"]) for r in rows],
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shots", nargs="+", metavar="name:source:first:last:step")
    parser.add_argument("--focal-ratio", type=float, help="Estimated focal length / frame width")
    parser.add_argument("--trim", type=int, default=0, help="Exclude lower caption rows in pixels")
    args = parser.parse_args()
    for spec in args.shots:
        name, source, lo, hi, step = spec.split(":")
        if not all(x.replace("-", "").isalnum() for x in (name, source)):
            parser.error("Use plain shot and source names")
        solve(
            name, source, int(lo), int(hi), int(step), focal_ratio=args.focal_ratio, trim=args.trim
        )
