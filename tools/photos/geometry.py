"""Make view correspondences for local multi-view supervision, without training."""

import argparse
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

import numpy as np


def save(output, **arrays):
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        with np.load(output, allow_pickle=False) as old:
            if set(arrays) != set(old.files) or any(
                    not np.array_equal(v, old[k]) for k, v in arrays.items()):
                raise ValueError(f"Conflicting view geometry at {output}")
        return
    tmp = output.with_suffix(".building")
    with tmp.open("xb") as stream:
        np.savez_compressed(stream, **arrays)
    tmp.rename(output)


def laser(path, output):
    import pycolmap
    from scipy.spatial.transform import Rotation

    with np.load(path, allow_pickle=False) as frame:
        depth = frame["depth"]
        names = frame["names"]
        cameras = json.loads(frame["cameras"].item())
        stride = int(frame["stride"])
        offset = float(frame["offset"])+.5
        sources = frame["sources"]
    poses = []
    for name in names:
        view = cameras[name]
        q = view["world_to_camera_qwxyz_xyz"]
        r = Rotation.from_quat([*q[1:4], q[0]]).as_matrix()
        cam = pycolmap.Camera(model=view["model"], width=view["size"][0],
                              height=view["size"][1], params=view["parameters"])
        poses.append((cam, r, np.array(q[4:])))
    stats, pairs, samples = [], [], []
    for i, (cam, r, t) in enumerate(poses):
        y, x = np.where(np.isfinite(depth[i]))
        ix = np.linspace(0, len(x)-1, min(len(x), 8000), dtype=int)
        x, y = x[ix], y[ix]
        rays = cam.cam_from_img(np.column_stack((x, y))*stride + offset)
        world = (np.column_stack((rays, np.ones(len(rays))))*depth[i, y, x, None] - t) @ r
        if not np.isfinite(world).all():
            raise ValueError(f"Invalid ray in {names[i]}")
        for j, (other, other_rot, other_shift) in enumerate(poses):
            if i == j:
                continue
            local = world@other_rot.T + other_shift
            front = np.flatnonzero(local[:, 2] > .05)
            if not len(front):
                continue
            uv = (other.img_from_cam(local[front])-offset)/stride
            ok = np.all((uv >= 0) & (uv <= np.array(depth.shape[1:][::-1])-1), axis=1)
            u, v = np.rint(uv[ok]).astype(int).T
            z = depth[j, v, u]
            good = np.isfinite(z)
            if good.sum() < 24:
                continue
            take = front[ok][good]
            rel = abs(local[take, 2]-z[good])/z[good]
            agree = rel < .05
            stats.append([i, j, len(rel), agree.sum(), np.median(rel)])
            # Keep unknowns and occlusions out of training targets, but count
            # discrepancies before filtering to avoid inflating the metric.
            if agree.sum() < 20 or agree.mean() < .7:
                continue
            ids = take[agree]
            cols = np.column_stack((x[ids], y[ids], u[good][agree], v[good][agree]))
            at = np.linspace(0, len(cols)-1, min(len(cols), 128), dtype=int)
            pairs.append((i, j))
            samples.append(np.column_stack((np.full(len(at), len(pairs)-1), cols[at])))
    a = np.asarray(stats)
    seen = np.unique(pairs)
    if not len(seen):
        raise ValueError(f"No consistent depth pairs for {path.stem}")
    save(output, names=names, pairs=np.int32(pairs), xyxy=np.int32(np.concatenate(samples)),
         comparisons=a, sources=sources, stride=stride, offset=offset-.5)
    print(path.stem, "views", len(seen), "/", len(names), "within 5%",
          int(a[:, 3].sum()), "/", int(a[:, 2].sum()), flush=True)


def tracks(bundle, name, compact, output):
    import pycolmap

    with tempfile.TemporaryDirectory(dir=compact.parent) as folder:
        for table in ("cameras.bin", "images.bin", "points3D.bin"):
            with (bundle.open(f"{name}/sparse/0/{table}") as src,
                  (Path(folder)/table).open("xb") as dst):
                shutil.copyfileobj(src, dst)
        rec = pycolmap.Reconstruction(folder)
    views = {}
    if compact.is_dir():
        views = {v["original"]: v for v in json.loads((compact/"views.json").read_bytes())}
        if set(views) != {im.name for im in rec.images.values()}:
            raise ValueError("Missing compact views")
    rows, names, errors, point_ids = [], [], [], []
    for i, im in enumerate(sorted(rec.images.values(), key=lambda im: im.name)):
        camera = rec.camera(im.camera_id)
        if camera.model.name not in ("PINHOLE", "SIMPLE_PINHOLE"):
            raise ValueError("Expected pre-undistorted images")
        names.append(im.name)
        pose = im.cam_from_world().matrix()
        k = camera.calibration_matrix()
        scale = np.ones(2)
        if views:
            view = views[im.name]
            scale = np.array(view["size"])/[camera.width, camera.height]
            if (not np.allclose(view["w2c"][:3], pose)
                    or not np.allclose(np.diag([*scale, 1]) @ k, view["K"])):
                raise ValueError("Incorrectly scaled camera block")
            k = np.array(view["K"])
        points = [p for p in im.points2D if p.has_point3D()]
        ids = np.array([p.point3D_id for p in points], dtype=np.int64)
        xyz = np.stack([rec.point3D(pid).xyz for pid in ids])
        xy = np.stack([p.xy for p in points])*scale
        projected = (xyz @ pose[:, :3].T + pose[:, 3]) @ k.T
        positive = projected[:, 2] > 0
        pixel = projected[:, :2] / projected[:, 2:]
        err = np.linalg.norm((pixel-xy)/scale, axis=1)
        if not np.isfinite(err).all():
            raise ValueError("Non-finite calibration residual")
        errors.extend(err)
        keep = np.flatnonzero(positive & (err <= 4.0))
        if len(keep) < 16:
            raise ValueError(f"Insufficient inliers in {im.name}")
        # Rows share a point ID across frames. Keep the measured keypoint
        # coordinates, never replace them with the ideal camera projection.
        rows.append(np.column_stack((np.full(len(keep), i), xy[keep], err[keep])))
        point_ids.append(ids[keep])
    save(output, names=names, view_xy_error=np.concatenate(rows).astype("f4"),
         point_id=np.concatenate(point_ids), source_scale_errors=np.percentile(errors, [50, 95]))
    print(name, len(names), "views", len(errors), "observations, native pixel p50/p95",
          np.round(np.percentile(errors, [50, 95]), 3), flush=True)


def neighbors(folder, views, missing):
    """Use independently photographed neighbors only in the same metric frame."""
    path = folder / "source.json"
    if not path.exists():
        return []
    source = json.loads(path.read_bytes())
    options = {}
    for ref in sorted(folder.parent.glob("*/source.json")):
        if ref == path:
            continue
        other = json.loads(ref.read_bytes())
        if (not source.get("reference_frame") or not source.get("project_url")
                or other.get("reference_frame") != source["reference_frame"]
                or other.get("project_url") != source["project_url"]):
            continue
        for view in json.loads((ref.parent/"views.json").read_bytes()):
            digest = other["image_sha256"][view["name"]]
            if digest not in source["image_sha256"].values():
                options[digest] = (ref.parent, view)
    if not options:
        return []
    candidates = list(options.values())
    poses = np.array([v["w2c"] for _, v in candidates])
    centers = np.linalg.inv(poses)[:, :3, 3]
    indices = set()
    for i in sorted(missing):
        camera = np.array(views[i]["w2c"])
        ranges = np.linalg.norm(centers - np.linalg.inv(camera)[:3, 3], axis=1)
        score = ranges / max(1, np.median(ranges)) + 1 - poses[:, 2, :3] @ camera[2, :3]
        indices.update(np.argsort(score)[:16])
    return [candidates[i] for i in sorted(indices)]


def photos(folder, output):
    """Re-measure keypoints when only calibrated RGB and poses were retained."""
    import cv2

    cv2.setNumThreads(1)
    cv2.setRNGSeed(637)
    views = json.loads((folder / "views.json").read_bytes())
    primary = len(views)
    folders = [folder] * primary
    prior = None
    if output.exists():
        with np.load(output, allow_pickle=False) as data:
            if data["names"][:primary].tolist() != [v["name"] for v in views]:
                raise ValueError("Changed photograph list")
            prior = data["matches"]
            previous_counts = data["candidates"]
            missing = set(range(len(views)))-set(np.unique(prior[:, :2]).astype(int))
            if not missing:
                print(folder.name, len(views), "already linked")
                return
        for other, view in neighbors(folder, views, missing):
            views.append(view)
            folders.append(other)
    poses = np.asarray([v["w2c"] for v in views])
    centers = np.linalg.inv(poses)[:, :3, 3]
    sift = cv2.SIFT_create(nfeatures=7500 if prior is not None else 2200, contrastThreshold=.02)
    features, projections, names, scales = [], [], [], []
    for source, view in zip(folders, views, strict=True):
        name = view["name"]
        if Path(name).name != name:
            raise ValueError("Expected a flat photo block")
        path = source / "images_4" / name
        if prior is not None and (source/"images"/name).exists():
            image = cv2.imread(str(source / "images" / name), cv2.IMREAD_GRAYSCALE)
        elif path.exists():
            image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        else:
            image = cv2.imread(str(source / "images" / name), cv2.IMREAD_REDUCED_GRAYSCALE_4)
        if image is None:
            raise ValueError(f"Missing reduced photo {name}")
        scale = np.asarray(image.shape[::-1]) / view["size"]
        keypoints, desc = sift.detectAndCompute(image, None)
        xy = np.array([p.pt for p in keypoints]).reshape(-1, 2)+.5
        if prior is not None:
            with np.load(output, allow_pickle=False) as old:
                dest = old["scale"][len(names)] if len(names) < primary else scale / 4
            xy *= dest / scale
            scale = dest
        k = np.diag([*scale, 1]) @ view["K"]
        features.append((xy, desc))
        projections.append(k @ np.asarray(view["w2c"])[:3])
        names.append(name)
        scales.append(scale)
    matcher = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=80))
    candidates = set()
    for i in range(len(views)):
        distance = np.linalg.norm(centers-centers[i], axis=1)
        score = distance/(np.median(distance)+1e-9) + 3*(1-poses[:, 2, :3]@poses[i, 2, :3])
        for j in np.argsort(score)[1:11]:
            if i != j and distance[j] > 1e-8:
                candidates.add(tuple(sorted((i, int(j)))))
    if prior is not None:
        candidates = {(min(i, j), max(i, j)) for i in missing for j in range(len(views))
                      if i != j and np.linalg.norm(centers[i]-centers[j]) > 1e-8}
    rows = [prior] if prior is not None else []
    counts = previous_counts.tolist() if prior is not None else []
    for i, j in sorted(candidates):
        a, b = features[i], features[j]
        if a[1] is None or b[1] is None or len(b[1]) < 2:
            continue
        matches = [m for m, n in matcher.knnMatch(a[1], b[1], k=2) if m.distance < .72*n.distance]
        if prior is not None and len(a[1]) >= 2:
            reverse = {(m.trainIdx, m.queryIdx) for m, n in matcher.knnMatch(b[1], a[1], k=2)
                       if m.distance < .72*n.distance}
            matches = [m for m in matches if (m.queryIdx, m.trainIdx) in reverse]
        if len(matches) < 8:
            continue
        left = a[0][[m.queryIdx for m in matches]]
        right = b[0][[m.trainIdx for m in matches]]
        pt = cv2.triangulatePoints(projections[i], projections[j], left.T, right.T)
        with np.errstate(divide="ignore", invalid="ignore"):
            p = projections[i] @ (pt/pt[3])
            q = projections[j] @ (pt/pt[3])
            error = np.maximum(np.linalg.norm((p[:2]/p[2]).T-left, axis=1),
                               np.linalg.norm((q[:2]/q[2]).T-right, axis=1))
        ok = (p[2] > 0) & (q[2] > 0) & (error <= 2)
        counts.append([i, j, len(matches), ok.sum()])
        if ok.sum() >= 8 and (prior is None or ok.mean() >= .5):
            rows.append(np.column_stack((np.tile([i, j], (ok.sum(), 1)), left[ok],
                                         right[ok], error[ok])))
    if not rows:
        raise ValueError(f"No overlapping views in {folder}")
    xy = np.concatenate(rows)
    if prior is None:
        save(output, names=names, scale=scales, matches=xy.astype("f4"), candidates=counts)
    elif len(xy) > len(prior):
        tmp = output.with_suffix(".building")
        with tmp.open("xb") as fp:
            np.savez_compressed(fp, names=names, scale=scales, matches=xy.astype("f4"),
                                folders=[p.name for p in folders], candidates=counts)
        with np.load(tmp, allow_pickle=False) as check:
            if not np.array_equal(check["matches"][:len(prior)], prior):
                raise ValueError("Lost existing correspondences")
        tmp.replace(output)
    if prior is None and len(np.unique(xy[:, :2])) < len(names):
        return photos(folder, output)
    covered = np.unique(xy[:, :2]).astype(int)
    print(folder.name, sum(covered < primary), "/", primary, "matches", len(xy),
          "missing", sorted(set(range(primary))-set(covered))[:24], flush=True)


def check(root, group):
    output = root / "links" / group
    if group == "eth":
        for path in sorted((root / "eth").glob("*.npz")):
            laser(path, output / path.name)
    elif group == "photos":
        for folder in sorted((root.parent / "photos").iterdir()):
            if (folder / "views.json").is_file():
                photos(folder, output / (folder.name + ".npz"))
    elif group == "multiview":
        path = root / "multiview.zip"
        source = json.loads((root / "sources.json").read_bytes())[path.name]
        with path.open("rb") as fp:
            digest = hashlib.sha256()
            for piece in iter(lambda: fp.read(2**20), b""):
                digest.update(piece)
            if digest.hexdigest() != source["sha256"]:
                raise ValueError("Changed multiview archive")
        with zipfile.ZipFile(path) as bundle:
            for name in sorted({p.split("/")[0] for p in bundle.namelist()
                                if p.endswith("/sparse/0/images.bin")}):
                tracks(bundle, name, root/"compact"/name, output/(name+".npz"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("group", choices=("eth", "multiview", "photos"))
    args = parser.parse_args()
    check(args.root, args.group)
