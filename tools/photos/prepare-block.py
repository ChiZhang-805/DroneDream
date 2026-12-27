"""Prepare a block of overlapping real views from a publisher's COLMAP reconstruction."""

import argparse
import collections
import hashlib
import io
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image


def prepare(model, images, target, stream, limit, archive=None, compact=False):
    import pycolmap

    # For auto-discovery a loose dataset takes precedence. Explicit links
    # always read both the cameras and photographs from one archive.
    images, model = images.resolve(), model.resolve()
    linked = archive is not None
    if compact and not linked:
        raise ValueError("A compact block needs the publisher archive")
    if linked:
        archive = archive.resolve(strict=True)
        if ((not compact and archive.parent != target.resolve().parent)
                or archive.parent != images.parent.parent):
            raise ValueError("Keep the source ZIP next to its scene directories")
    else:
        archive = images.parent.parent / "calibrated.zip"
    if not linked and (model.exists() or images.exists() or not archive.is_file()):
        if not model.is_dir() or not images.is_dir():
            raise FileNotFoundError("Both the COLMAP model and the photo directory are required")
        rec = pycolmap.Reconstruction(str(model))
        return _prepare(rec, model, images, target, stream, limit)

    scene = images.parent
    if not model.is_relative_to(scene):
        raise ValueError("Camera model and photos must belong to the same archive scene")
    prefix = model.relative_to(scene.parent).as_posix()
    with zipfile.ZipFile(archive) as bundle:
        if len(bundle.namelist()) != len(set(bundle.namelist())):
            raise ValueError("Ambiguous duplicate entries in the calibration archive")
        # COLMAP needs real files. Keep only its three tables for the duration
        # of loading, and decompress just the selected photographs afterwards.
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
            for name in ("cameras.bin", "images.bin", "points3D.bin"):
                dest = Path(scratch) / name
                with bundle.open(f"{prefix}/{name}") as src, dest.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            rec = pycolmap.Reconstruction(scratch)
        photos = zipfile.Path(bundle, at=f"{scene.name}/{images.name}/")
        return _prepare(rec, model, photos, target, stream, limit, archive=archive, linked=linked,
                        compact=compact)


def _prepare(rec, model, images, target, stream, limit, *, archive=None, linked=False,
             compact=False):
    registered = sorted((im for im in rec.images.values() if im.has_pose), key=lambda im: im.name)
    if any(Path(im.name).anchor or ".." in Path(im.name).parts
           or "\\" in im.name or ":" in im.name for im in registered):
        raise ValueError("Expected relative photo names in the calibration")
    available = [im for im in registered if (images / im.name).is_file()]

    def observed(im):
        return {p.point3D_id for p in im.points2D if p.has_point3D()}

    candidates = [im for im in available if stream in im.name]
    if not candidates:
        raise ValueError(f"No available calibrated photo matches {stream!r}")
    anchor = candidates[len(candidates) // 2]
    reference = observed(anchor)
    common = {im.name: len(observed(im) & reference) for im in available}
    rank = sorted(available, key=lambda im: common[im.name], reverse=True)
    chosen = [im for im in rank if common[im.name] >= 16][:limit] if limit else available
    chosen.sort(key=lambda im: im.name)
    if len(chosen) < 2 or len({im.name for im in chosen}) != len(chosen):
        raise ValueError("At least two distinct registered views required")
    # A test camera cannot supply a point's second training observation.
    train = [im for i, im in enumerate(chosen) if i % 8] if len(chosen) > 2 else chosen
    counts = collections.Counter(p for im in train for p in observed(im))
    point_index = {pid: i for i, pid in enumerate(sorted(p for p, n in counts.items() if n >= 2))}
    points = [rec.point3D(p) for p in point_index]
    if not points:
        raise ValueError("No shared 3D seeds between cameras")
    xyz = np.array([p.xyz for p in points], dtype="f4")
    rgb = np.array([p.color for p in points], dtype="u1")
    if compact:
        # COLMAP's original point colours can include a held-out frame.
        # Re-estimate appearance exclusively from training photographs.
        color_sum = np.zeros((len(points), 3), dtype=np.float64)
        hits = np.zeros(len(points), dtype=np.int32)
    if not np.isfinite(xyz).all():
        raise ValueError("Invalid 3D coordinates")
    target.mkdir(parents=True, exist_ok=True)
    views, sizes = [], collections.Counter()
    cameras = {}
    binding = hashlib.sha256()
    for i, im in enumerate(chosen):
        cam = rec.camera(im.camera_id)
        if cam.camera_id not in cameras:
            K = cam.calibration_matrix()
            h, w = cam.height, cam.width
            maps = None
            if cam.model.name not in ("PINHOLE", "SIMPLE_PINHOLE"):
                if linked:
                    raise ValueError("Linked photos require an undistorted pinhole camera")
                import cv2

                # Use the publisher's precise camera model to map an ideal pinhole
                # pixel center to the corresponding distorted input pixel center.
                m = np.empty((h, w, 2), "f4")
                for y in range(0, h, 64):
                    yy, xx = np.mgrid[y : min(y + 64, h), :w]
                    rays = np.column_stack(
                        (
                            (xx.ravel() + 0.5 - K[0, 2]) / K[0, 0],
                            (yy.ravel() + 0.5 - K[1, 2]) / K[1, 1],
                            np.ones(xx.size),
                        )
                    )
                    m[y : y + len(yy)] = (cam.img_from_cam(rays) - 0.5).reshape(len(yy), w, 2)
                maps = cv2.convertMaps(m, None, cv2.CV_16SC2)
            cameras[cam.camera_id] = (K, maps)
        K, maps = cameras[cam.camera_id]
        path = images / im.name
        pose = np.eye(4)
        pose[:3] = im.cam_from_world().matrix()
        if (not np.isfinite(pose).all() or not np.isfinite(K).all()
                or min(K[0, 0], K[1, 1]) <= 0
                or not np.isclose(np.linalg.det(pose[:3, :3]), 1.0)):
            raise ValueError("Invalid calibrated projection")
        name = im.name if linked else im.name.replace("\\", "__").replace("/", "__")
        if compact:
            # One independent low-memory block. Keep COLMAP's pixel-corner
            # convention, including when the sensor dimensions are odd.
            with path.open("rb") as fp, Image.open(fp) as photo:
                if photo.size != (cam.width, cam.height):
                    raise ValueError(f"{im.name} has inconsistent calibration dimensions")
                width, height = (cam.width + 7) // 8, (cam.height + 7) // 8
                draft = photo.draft("RGB", (width * 2, height * 2))
                reduced = photo.convert("RGB").resize(
                    (width, height), Image.Resampling.LANCZOS, box=draft[1] if draft else None
                )
            name = Path(name).with_suffix(".png").as_posix()
            if i % 8:
                coords = np.asarray([(point_index[p.point3D_id], *p.xy)
                                     for p in im.points2D if p.point3D_id in point_index])
                if len(coords):
                    px = np.floor(coords[:, 1:] * [width / cam.width, height / cam.height])
                    visible = np.all((px >= 0) & (px < [width, height]), axis=1)
                    ids = coords[visible, 0].astype(int)
                    x, y = px[visible].astype(int).T
                    np.add.at(color_sum, ids, np.asarray(reduced)[y, x])
                    np.add.at(hits, ids, 1)
            dest = target / "images" / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            if dest.exists():
                with Image.open(dest) as existing:
                    if not np.array_equal(existing, reduced):
                        raise ValueError(f"Different camera frame at {dest}")
            else:
                with dest.open("xb") as f:
                    reduced.save(f, "PNG", compress_level=2)
            scaled = np.diag([width / cam.width, height / cam.height, 1]) @ K
            views.append(dict(name=name, original=im.name, w2c=pose.tolist(),
                              K=scaled.tolist(), size=[width, height],
                              split="test" if i % 8 == 0 else "train"))
            sizes[(width, height)] += 1
            continue
        views.append(dict(name=name, w2c=pose.tolist(), K=K.tolist(),
                          size=[cam.width, cam.height], split="test" if i % 8 == 0 else "train"))
        sizes[(cam.width, cam.height)] += 1
        if linked:
            with path.open("rb") as fp, Image.open(fp) as photo:
                if photo.size != (cam.width, cam.height):
                    raise ValueError(f"{im.name} has inconsistent calibration dimensions")
            continue
        uri = target / "images" / name
        uri.parent.mkdir(exist_ok=True)
        payload = path.read_bytes() if isinstance(path, zipfile.Path) else None
        with Image.open(io.BytesIO(payload) if payload is not None else path) as photo:
            if photo.size != (cam.width, cam.height):
                raise ValueError(f"{im.name} has inconsistent calibration dimensions")
        if maps:
            raw = payload if payload is not None else path.read_bytes()
            image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            image = cv2.remap(image, *maps, cv2.INTER_LINEAR)
            ok, encoded = cv2.imencode(uri.suffix, image, [cv2.IMWRITE_JPEG_QUALITY, 98])
            if not ok:
                raise OSError(f"Cannot encode {uri}")
            payload = encoded.tobytes()
        if payload is not None:
            if uri.exists() and uri.read_bytes() != payload:
                raise ValueError(f"Different photo already exists at {uri}")
            if not uri.exists():
                with uri.open("xb") as out:
                    out.write(payload)
        elif not uri.exists():
            os.link(path, uri)
        elif not uri.samefile(path) and uri.read_bytes() != path.read_bytes():
            raise ValueError(f"Different photo already exists at {uri}")
        if not (target / "images_4" / name).exists():
            small = target / "images_4" / name
            small.parent.mkdir(exist_ok=True)
            with Image.open(uri) as photo:
                photo.resize(
                    ((cam.width + 3) // 4, (cam.height + 3) // 4), Image.Resampling.LANCZOS
                ).save(small, quality=96)
    if compact:
        keep = hits >= 2
        if not keep.any():
            raise ValueError("Insufficient independent colour samples")
        xyz = xyz[keep]
        rgb = np.rint(color_sum[keep] / hits[keep, None]).astype("u1")
    (target / "views.json").write_text(json.dumps(views))
    np.savez(target / "seeds.npz", positions=xyz, colors=rgb)
    receipt = dict(
        complete=True,
        definition=dict(images="images", calibrated_views="views.json", seed_points="seeds.npz"),
        publisher_model=str(model.resolve()),
        registered_photos=len(registered),
        available_photos=len(available),
        anchor=anchor.name,
        selected=len(chosen),
        seed_points=len(xyz),
        dimensions={str(k): n for k, n in sizes.items()},
        independent_rgb_only=True,
        photo_groups=dict(collections.Counter(im.name.rpartition("/")[0] or "images"
                                              for im in chosen)),
    )
    if archive is not None:
        receipt["publisher_archive"] = archive.name if compact else str(archive.resolve())
        receipt["publisher_model"] = model.relative_to(archive.parent).as_posix()
    if linked:
        definition = receipt["definition"]
        if not compact:
            definition.update(archive=archive.name, images=images.at.rstrip("/"))
        else:
            receipt["downsample"] = 8
            receipt["seed_colors"] = "train"
        for entry in images.root.infolist():
            if entry.filename.startswith(images.at.split("/")[0] + "/"):
                binding.update(json.dumps([entry.filename, entry.file_size, entry.CRC]).encode())
        definition["index"] = binding.hexdigest()
    (target / "source.json").write_text(json.dumps(receipt, indent=2))
    print(receipt, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stream", default="")
    parser.add_argument("--limit", default=0, type=int)
    parser.add_argument("--archive", type=Path, help="Read calibrated pinhole photos in place")
    parser.add_argument("--compact", action="store_true", help="Export a standalone 1/8 RGB block")
    args = parser.parse_args()
    prepare(args.model, args.images, args.output, args.stream, args.limit, args.archive,
            args.compact)
