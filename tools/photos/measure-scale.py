"""Measure a known AprilTag bar in calibrated photos, using CPU only.

This records a local scale comparison; it neither transforms the scene nor
establishes georeferencing, collision geometry, or flight qualification.
"""

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


def load_projections(reconstruction):
    cameras = {}
    for line in (reconstruction / "cameras.txt").read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        values = line.split()
        if values[1] != "PINHOLE":
            raise ValueError("Scale measurement currently requires PINHOLE calibration")
        fx, fy, cx, cy = map(float, values[4:])
        cameras[int(values[0])] = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1.0]])
    views = {}
    with (reconstruction / "images.txt").open() as stream:
        for line in stream:
            if not line.strip() or line.startswith("#"):
                continue
            values = line.strip().split(maxsplit=9)
            quaternion = np.array(list(map(float, values[1:5])))
            rotation = Rotation.from_quat(quaternion[[1, 2, 3, 0]]).as_matrix()
            translation = np.array(list(map(float, values[5:8])))
            views[values[9]] = cameras[int(values[8])] @ np.column_stack((rotation, translation))
            next(stream)
    return views


def marker_center(corners):
    # A perspective square's centre is the intersection of its diagonals,
    # not the arithmetic mean of its projected corners.
    points = np.column_stack((corners, np.ones(4)))
    center = np.cross(np.cross(points[0], points[2]), np.cross(points[1], points[3]))
    return center[:2] / center[2]


def triangulate(projections, pixels):
    matrix = np.concatenate(
        [
            pixels[:, 0, None] * projections[:, 2] - projections[:, 0],
            pixels[:, 1, None] * projections[:, 2] - projections[:, 1],
        ]
    )
    _, _, vectors = np.linalg.svd(matrix, full_matrices=False)
    initial = vectors[-1, :3] / vectors[-1, 3]

    def residual(point):
        projected = projections @ np.r_[point, 1.0]
        return (projected[:, :2] / projected[:, 2, None] - pixels).ravel()

    fit = least_squares(residual, initial, loss="soft_l1", f_scale=1.0)
    errors = np.linalg.norm(residual(fit.x).reshape(-1, 2), axis=1)
    return fit.x, errors


def measure(args):
    cv2.setNumThreads(2)
    root = args.source.resolve()
    source = json.loads((root / "source.json").read_text())
    definition = source["definition"]
    reconstruction = root / definition["reconstruction"]
    views = load_projections(reconstruction)
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    detector = cv2.aruco.ArucoDetector(
        cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), params
    )
    observations = {tag: [] for tag in args.tags}
    for name in sorted(views)[: args.images]:
        relative = (Path(definition["images"]) / name).as_posix()
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or relative not in source["files"]:
            raise ValueError(f"Photo is not a verified source file: {name}")
        image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        corners, ids, _ = detector.detectMarkers(image)
        if ids is not None:
            for marker, corner in zip(ids.flatten(), corners, strict=True):
                if int(marker) in observations:
                    observations[int(marker)].append(
                        {"image": name, "center_px": marker_center(corner[0]).tolist()}
                    )
    results = {}
    for marker, items in observations.items():
        if len(items) < 3:
            raise ValueError(f"Tag {marker} needs at least three views; found {len(items)}")
        projections = np.stack([views[item["image"]] for item in items])
        pixels = np.array([item["center_px"] for item in items])
        point, errors = triangulate(projections, pixels)
        results[str(marker)] = {
            "position": point.tolist(),
            "observations": items,
            "positive_depth": bool(((projections @ np.r_[point, 1.0])[:, 2] > 0).all()),
            "reprojection_median_px": float(np.median(errors)),
            "reprojection_max_px": float(errors.max()),
        }
    length = float(
        np.linalg.norm(
            np.array(results[str(args.tags[0])]["position"])
            - results[str(args.tags[1])]["position"]
        )
    )
    usable = all(
        item["positive_depth"] and item["reprojection_max_px"] <= args.max_reprojection_px
        for item in results.values()
    )
    report = {
        "method": (
            'AprilTag 36h11 centres, multi-view triangulation, robust reprojection '
            'refinement'
        ),
        "source_revision": definition.get("revision"),
        "opencv": cv2.__version__,
        "calibration_sha256": {
            name: hashlib.sha256((reconstruction / name).read_bytes()).hexdigest()
            for name in ("cameras.txt", "images.txt")
        },
        "images_checked": min(args.images, len(views)),
        "markers": results,
        "reference_distance_m": args.distance,
        "fit_distance_source_units": length,
        "max_reprojection_px": args.max_reprojection_px,
        "usable_for_scale": usable,
        "status": "local_bar_measured" if usable else "inconsistent_camera_observations",
        "relative_difference": length / args.distance - 1 if usable else None,
        "metres_per_source_unit_from_bar": args.distance / length if usable else None,
        "georeferenced": False,
        "flight_qualified": False,
        "full_scene_alignment_verified": False,
    }
    (root / "scale.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "markers"}))
    print(
        json.dumps(
            {k: {a: b for a, b in v.items() if a != "observations"} for k, v in results.items()}
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--tags", type=int, nargs=2, required=True)
    parser.add_argument("--distance", type=float, required=True)
    parser.add_argument("--images", type=int, default=100)
    parser.add_argument("--max-reprojection-px", type=float, default=3.0)
    measure(parser.parse_args())
