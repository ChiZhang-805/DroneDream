"""Check published OPF camera poses against feature tracks in original photographs."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial.transform import Rotation


def perspective(sensor):
    if sensor["distortion_type"] != "radial3_tangential2":
        raise ValueError("Expected the OPF perspective radial3_tangential2 camera model")
    f = sensor["focal_length_px"]
    cx, cy = sensor["principal_point_px"]
    radial_first, radial_second, radial_third = sensor["radial_distortion"]
    t1, t2 = sensor["tangential_distortion"]
    return np.array([[f, 0, cx], [0, f, cy], [0, 0, 1.0]]), np.array(
        [radial_first, radial_second, t1, t2, radial_third]
    )


def camera_transform(pose):
    # OPF right/up/back -> pinhole right/down/forward. OPK is intrinsic XYZ.
    rotation = (
        np.diag([1.0, -1.0, -1.0])
        @ Rotation.from_euler("XYZ", pose["orientation_deg"], degrees=True).as_matrix().T
    )
    return np.column_stack((rotation, -rotation @ np.array(pose["position"])))


def measure(opf, photos, output):
    camera_data = json.loads((opf / "calibrated_cameras.json").read_text())
    poses = {c["id"]: c for c in camera_data["cameras"]}
    sensors = {s["id"]: s["internals"] for s in camera_data["sensors"]}
    listing = json.loads((opf / "camera_list.json").read_text())["cameras"]
    receipt = json.loads((photos / "source.json").read_text())
    selected = [c for c in listing if Path(c["uri"]).name in receipt["files"] and c["id"] in poses]
    sift = cv2.SIFT_create(nfeatures=5000)
    views = []
    for entry in sorted(selected, key=lambda c: c["uri"]):
        name = Path(entry["uri"]).name
        pose = poses[entry["id"]]
        sensor = sensors[pose["sensor_id"]]
        image = cv2.imread(str(photos / name), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
        small = cv2.resize(image, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
        keys, descriptors = sift.detectAndCompute(small, None)
        # Convert pixel centres back to full resolution. OPF uses the top-left pixel corner.
        pixels = (np.asarray([kp.pt for kp in keys]) + 0.5) * (
            np.array(image.shape[::-1]) / small.shape[::-1]
        )
        camera, distortion = perspective(sensor)
        undistorted = cv2.undistortPoints(pixels[:, None], camera, distortion).reshape(-1, 2)
        views.append((name, descriptors, undistorted, camera_transform(pose), camera[0, 0]))

    matcher = cv2.BFMatcher()

    def matches(left, right):
        def ratio(a, b):
            return {
                one.queryIdx: one.trainIdx
                for one, two in matcher.knnMatch(a, b, k=2)
                if one.distance < 0.75 * two.distance
            }

        direct, reverse = ratio(left[1], right[1]), ratio(right[1], left[1])
        return {a: b for a, b in direct.items() if reverse.get(b) == a}

    adjacent = [matches(a, b) for a, b in zip(views, views[1:], strict=False)]
    errors, triples = [], []
    for i, (a, b, c) in enumerate(zip(views, views[1:], views[2:], strict=False)):
        left, right = adjacent[i : i + 2]
        tracks = [(x, y, right[y]) for x, y in left.items() if y in right]
        sample = []
        if tracks:
            x, y, z = np.array(tracks).T
            points = cv2.triangulatePoints(a[3], b[3], a[2][x].T, b[2][y].T)
            valid = np.abs(points[3]) > 1e-10
            points = points[:, valid] / points[3, valid]
            depths = np.stack([(v[3] @ points)[2] for v in (a, b, c)])
            in_front = np.all(depths > 0, axis=0)
            pred = c[3] @ points[:, in_front]
            sample = (
                np.linalg.norm(pred[:2].T / pred[2, :, None] - c[2][z[valid][in_front]], axis=1)
                * c[4]
            ).tolist()
        errors.extend(sample)
        triples.append(
            dict(
                images=[a[0], b[0], c[0]],
                matches=len(tracks),
                in_front=len(sample),
                median_px=float(np.median(sample)) if sample else None,
            )
        )
    result = dict(
        images=len(views),
        method="two-view triangulation, independent third image; fixed published poses",
        error_units="full-resolution undistorted pixels",
        tracks=len(errors),
        triplets=triples,
        median_px=float(np.median(errors)) if errors else None,
        p90_px=float(np.percentile(errors, 90)) if errors else None,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2))
    print({key: value for key, value in result.items() if key != "triplets"})


def prepare_training(opf, photos, output, image_names=None):
    """Prepare real undistorted RGB views and the publisher's coloured tie points."""

    # The standalone photo environment only needs the stdlib storage helper.
    spec = importlib.util.spec_from_file_location(
        "reuse", Path(__file__).resolve().parents[2] / "core/src/dronedream_agent_core/reuse.py"
    )
    reuse = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reuse)

    def save(path, pixels):
        ok, encoded = cv2.imencode(path.suffix, pixels, [cv2.IMWRITE_JPEG_QUALITY, 96])
        if not ok:
            raise OSError(f"Unable to encode {path}")
        reuse.write_map(path, encoded.tobytes())

    def digest(path):
        checksum = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                checksum.update(block)
        return checksum.hexdigest()

    sparse = opf / "sparse"
    cloud = json.loads((sparse / "pcl.gltf").read_bytes())
    primitive = cloud["meshes"][0]["primitives"][0]

    def samples(name, kind, columns):
        accessor = cloud["accessors"][primitive["attributes"][name]]
        view = cloud["bufferViews"][accessor["bufferView"]]
        buffer = cloud["buffers"][view["buffer"]]
        path = (sparse / buffer["uri"]).resolve()
        if path.parent != sparse.resolve() or accessor["type"] != "VEC" + str(columns):
            raise ValueError("Unsupported OPF point buffer")
        dtype = np.dtype(kind)
        if view.get("byteStride", dtype.itemsize * columns) != dtype.itemsize * columns:
            raise ValueError("Interleaved point attributes require a stride-aware reader")
        return np.memmap(
            path,
            dtype=dtype,
            mode="r",
            shape=(accessor["count"], columns),
            offset=view.get("byteOffset", 0) + accessor.get("byteOffset", 0),
        )

    xyz, rgb = samples("POSITION", "<f4", 3), samples("COLOR_0", "u1", 4)
    data = json.loads((opf / "calibrated_cameras.json").read_bytes())
    poses = {item["id"]: item for item in data["cameras"]}
    sensors = {item["id"]: item["internals"] for item in data["sensors"]}
    listing = json.loads((opf / "camera_list.json").read_bytes())["cameras"]
    receipt = json.loads((photos / "source.json").read_bytes())
    if not receipt.get("complete"):
        raise ValueError("Complete the selected photo download before exporting training inputs")
    available = sorted(
        (Path(c["uri"]).name, poses[c["id"]])
        for c in listing
        if c["id"] in poses and Path(c["uri"]).name in receipt["files"]
    )
    if image_names is not None:
        selected = set(image_names)
        available = [(name, pose) for name, pose in available if name in selected]
        missing = selected.difference(name for name, _ in available)
        if missing:
            raise ValueError(f"Missing a downloaded, calibrated photograph: {sorted(missing)}")
    if len(available) < 8:
        raise ValueError("Need a training sequence and at least one held-out camera")
    image_dir = output / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    reduced_dir = output / "images_4"
    reduced_dir.mkdir(exist_ok=True)
    views, hashes, maps = [], {}, {}
    cv2.setNumThreads(2)
    for index, (name, pose) in enumerate(available):
        source_photo = photos / name
        if digest(source_photo) != receipt["files"][name]["sha256"]:
            raise ValueError(f"Original photograph differs from its acquisition receipt: {name}")
        image = cv2.imread(str(source_photo), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if image is None:
            raise ValueError(f"Unreadable source photograph {name}")
        size = (image.shape[1], image.shape[0])
        key = (pose["sensor_id"], size)
        if key not in maps:
            K, distortion = perspective(sensors[pose["sensor_id"]])
            # OPF uses pixel corners; OpenCV uses pixel centres.
            K[:2, 2] -= 0.5
            rectified, _ = cv2.getOptimalNewCameraMatrix(K, distortion, size, 0, size)
            mx, my = cv2.initUndistortRectifyMap(K, distortion, None, rectified, size, cv2.CV_16SC2)
            rectified[:2, 2] += 0.5
            maps[key] = mx, my, rectified
        mx, my, rectified = maps[key]
        path = image_dir / name
        pixels = cv2.remap(image, mx, my, cv2.INTER_LANCZOS4)
        save(path, pixels)
        reduced = cv2.resize(
            pixels, tuple((n + 3) // 4 for n in size), interpolation=cv2.INTER_AREA
        )
        save(reduced_dir / name, reduced)
        hashes[name] = digest(path)
        matrix = np.eye(4)
        matrix[:3] = camera_transform(pose)
        views.append(
            dict(
                name=name,
                w2c=matrix.tolist(),
                K=rectified.tolist(),
                size=size,
                split="test" if index % 8 == 0 else "train",
            )
        )

    # Keep measured seeds in the photographed volume, without inventing observations.
    # The published positions are in OPF axes prior to the glTF display-axis transform.
    rng = np.random.default_rng(42)
    chosen = rng.choice(len(xyz), min(400000, len(xyz)), replace=False)
    points = np.asarray(xyz[chosen])
    seen = np.zeros(len(points), dtype=bool)
    for v in views:
        if v["split"] != "train":
            continue
        m, k = np.asarray(v["w2c"]), np.asarray(v["K"])
        camera = points @ m[:3, :3].T + m[:3, 3]
        x, y, z = (camera @ k.T).T
        w, h = v["size"]
        seen |= (z > 0) & (z < 300) & (x > 0) & (x < z * w) & (y > 0) & (y < z * h)
    np.savez(output / "seeds.npz", positions=points[seen], colors=rgb[chosen[seen], :3])
    (output / "views.json").write_text(json.dumps(views), encoding="utf8")
    source = dict(
        complete=True,
        reference_frame=json.loads((opf / "scene_reference_frame.json").read_bytes()),
        project_url=receipt["project_url"],
        attribution=receipt["attribution"],
        license=receipt["license"],
        definition=dict(images="images", calibrated_views="views.json", seed_points="seeds.npz"),
        photos=len(views),
        seeds=int(seen.sum()),
        image_sha256=hashes,
        view_sha256=digest(output / "views.json"),
        seeds_sha256=digest(output / "seeds.npz"),
    )
    (output / "source.json").write_text(json.dumps(source, indent=2), encoding="utf8")
    print(f"{len(views)} rectified originals, {int(seen.sum())} measured colour seeds", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--training-input", action="store_true", help="Export inputs for train-gaussians.py"
    )
    parser.add_argument(
        "--images",
        nargs="+",
        help="Rectify these downloaded camera images for a local surface study",
    )
    for name in ("opf", "photos", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.training_input:
        prepare_training(args.opf, args.photos, args.output, args.images)
    else:
        if args.images:
            parser.error("--images requires --training-input")
        measure(args.opf, args.photos, args.output)
