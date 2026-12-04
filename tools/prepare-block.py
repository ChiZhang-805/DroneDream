"""Prepare a block of overlapping real views from a publisher's COLMAP reconstruction."""

import argparse
import collections
import json
import os
from pathlib import Path

import cv2
import numpy as np
import pycolmap
from PIL import Image


def prepare(model, images, target, stream, limit):
    rec = pycolmap.Reconstruction(str(model))
    registered = sorted((im for im in rec.images.values() if im.has_pose), key=lambda im: im.name)
    available = [im for im in registered if (images / im.name).is_file()]
    observed = {im.name: {p.point3D_id for p in im.points2D if p.has_point3D()} for im in available}
    candidates = [im for im in available if stream in im.name]
    if not candidates:
        raise ValueError(f"No available calibrated photo matches {stream!r}")
    anchor = candidates[len(candidates) // 2]
    common = {im.name: len(observed[im.name] & observed[anchor.name]) for im in available}
    rank = sorted(available, key=lambda im: common[im.name], reverse=True)
    chosen = [im for im in rank if common[im.name] >= 16][:limit] if limit else available
    chosen.sort(key=lambda im: im.name)
    counts = collections.Counter(p for im in chosen for p in observed[im.name])
    points = [rec.point3D(p) for p, n in counts.items() if n >= 2]
    xyz = np.array([p.xyz for p in points], dtype="f4")
    rgb = np.array([p.color for p in points], dtype="u1")
    target.mkdir(parents=True, exist_ok=True)
    views, sizes = [], collections.Counter()
    cameras = {}
    for i, im in enumerate(chosen):
        cam = rec.camera(im.camera_id)
        if cam.camera_id not in cameras:
            K = cam.calibration_matrix()
            h, w = cam.height, cam.width
            maps = None
            if cam.model.name not in ("PINHOLE", "SIMPLE_PINHOLE"):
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
        name = im.name.replace("\\", "__").replace("/", "__")
        uri = target / "images" / name
        uri.parent.mkdir(exist_ok=True)
        with Image.open(path) as photo:
            if photo.size != (cam.width, cam.height):
                raise ValueError(f"{im.name} has inconsistent calibration dimensions")
        if maps:
            image = cv2.remap(cv2.imread(str(path)), *maps, cv2.INTER_LINEAR)
            cv2.imwrite(str(uri), image, [cv2.IMWRITE_JPEG_QUALITY, 98])
        elif not uri.exists():
            os.link(path, uri)
        if not (target / "images_4" / name).exists():
            small = target / "images_4" / name
            small.parent.mkdir(exist_ok=True)
            with Image.open(uri) as photo:
                photo.resize(
                    ((cam.width + 3) // 4, (cam.height + 3) // 4), Image.Resampling.LANCZOS
                ).save(small, quality=96)
        pose = np.eye(4)
        pose[:3] = im.cam_from_world().matrix()
        views.append(
            dict(
                name=name,
                w2c=pose.tolist(),
                K=K.tolist(),
                size=[cam.width, cam.height],
                split="test" if i % 8 == 0 else "train",
            )
        )
        sizes[(cam.width, cam.height)] += 1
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
        seed_points=len(points),
        dimensions={str(k): n for k, n in sizes.items()},
        independent_rgb_only=True,
        photo_groups=dict(collections.Counter(im.name.split("/")[0] for im in chosen)),
    )
    (target / "source.json").write_text(json.dumps(receipt, indent=2))
    print(receipt, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stream", default="")
    parser.add_argument("--limit", default=0, type=int)
    args = parser.parse_args()
    prepare(args.model, args.images, args.output, args.stream, args.limit)
