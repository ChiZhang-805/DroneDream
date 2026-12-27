"""Measured indoor RGB-D, fixed-camera sequences and forest LiDAR for local research."""

import argparse
import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image


def check(path, meta):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != meta["sha256"]:
        raise ValueError(f"Source has changed: {path.name}")
    return digest


def save(path, **data):
    tmp = path.with_suffix(".building")
    with tmp.open("xb") as stream:
        np.savez_compressed(stream, **data)
    with np.load(tmp, allow_pickle=False) as z:
        for name, expected in data.items():
            floating = np.asarray(expected).dtype.kind == "f"
            if not np.array_equal(z[name], expected, equal_nan=floating):
                raise ValueError(f"Invalid {name} in {path.name}")
    tmp.rename(path)


def questions(folder, count):
    """DAQUAR numbers the original NYU frames starting at one."""
    ids, prompts, answers, parts = [], [], [], []
    catalog = json.loads((folder/"questions.json").read_bytes())
    for part in ("train", "test"):
        path = folder / (part + ".txt")
        check(path, catalog[path.name])
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) != 3*catalog[path.name]["count"]:
            raise ValueError("Incomplete question triples")
        for prompt, answer, key in zip(lines[::3], lines[1::3], lines[2::3], strict=True):
            i = int(key.removeprefix("image"))-1
            if (key != f"image{i+1}" or not 0 <= i < count
                    or not prompt.strip() or not answer.strip()):
                raise ValueError("Invalid DAQUAR reference")
            ids.append(i)
            prompts.append(prompt)
            answers.append(answer)
            parts.append(part)
    return dict(question_view=np.int32(ids), question=prompts, answer=answers, partition=parts)


def indoor(folder):
    import h5py

    raw = folder/"rooms.mat"
    source = check(raw, json.loads((folder/"sources.json").read_bytes())[raw.name])
    qa = questions(folder.parent/"language", 1449)
    dest = folder/"views.npz"
    if dest.exists():
        with np.load(dest, allow_pickle=False) as old:
            if old["source"] != source or any(
                    not np.array_equal(old[k], a) for k, a in qa.items()):
                raise ValueError("Stale room data")
        return
    with h5py.File(raw, "r") as z:
        def strings(key):
            return ["".join(map(chr, z[r][:].ravel())).strip() for r in z[key][:].ravel()]

        location, kind, classes = (strings(k) for k in ("scenes", "sceneTypes", "names"))
        if (z["images"].shape != (1449, 3, 640, 480) or len(location) != 1449
                or len(kind) != 1449 or not all(location)):
            raise ValueError("Unexpected NYU camera array or location IDs")
        # Use observed Kinect depth and the very same pixel on all supervision maps.
        # MATLAB stores width before height in the HDF5 representation.
        rgb = np.empty((1449, 120, 160, 3), np.uint8)
        depth = np.empty(rgb.shape[:3], np.float32)
        labels = np.empty_like(depth, np.uint16)
        instances = np.empty_like(depth, np.uint16)
        for i in range(len(rgb)):
            rgb[i] = z["images"][i].T[2::4, 2::4]
            for key, target in (("rawDepths", depth), ("labels", labels),
                                ("instances", instances)):
                target[i] = z[key][i].T[2::4, 2::4]
    depth[~np.isfinite(depth) | (depth <= 0)] = np.nan
    if not np.isfinite(depth).any((1, 2)).all() or labels.max() > len(classes):
        raise ValueError("Invalid room depth or semantic IDs")
    save(dest, source=source, location=location, scene_type=kind, classes=classes,
         rgb=rgb, depth_m=depth, labels=labels, instances=instances, offset=2, stride=4, **qa)
    print(len(set(location)), "rooms", len(set(kind)), "types", len(qa["question"]), "questions")


def weather(folder):
    """Sort AMOS snapshots by source time. A change of light is not a weather label."""
    catalog = json.loads((folder/"sources.json").read_bytes())
    mask_id = check(folder/"masks.zip", catalog["masks"])
    with zipfile.ZipFile(folder/"masks.zip") as masks:
        for key, meta in sorted(catalog.items()):
            if key == "masks":
                continue
            camera = str(int(key.removeprefix("sky-")))
            path = folder/(key+".zip")
            digest = check(path, meta)
            target = path.with_suffix(".npz")
            if target.exists():
                with np.load(target, allow_pickle=False) as old:
                    if old["source"] != digest or old["masks"] != mask_id:
                        raise ValueError("Stale weather data")
                continue
            with masks.open(f"skyfinder_masks/{camera}.png") as stream, Image.open(stream) as im:
                size = im.size
                sky = np.asarray(im.convert("L").resize((160, 96), Image.Resampling.NEAREST)) > 127
            times, frames, names, rejected = [], [], [], []
            seen = set()
            with zipfile.ZipFile(path) as z:
                for name in sorted(z.namelist()):
                    if not name.startswith(camera+"/") or not name.lower().endswith(".jpg"):
                        continue
                    stamp = datetime.strptime(Path(name).stem, "%Y%m%d_%H%M%S")
                    try:
                        with z.open(name) as stream, Image.open(stream) as im:
                            if im.size != size:
                                rejected.append(name)
                                continue
                            frame = np.asarray(im.convert("RGB").resize(
                                (160, 96), Image.Resampling.BOX))
                    except OSError:
                        # Some upstream JPEGs are truncated despite a correct archive digest.
                        rejected.append(name)
                        continue
                    fingerprint = hashlib.sha256(frame.tobytes()).digest()
                    if fingerprint in seen or np.ptp(frame) < 8:
                        rejected.append(name)
                        continue
                    seen.add(fingerprint)
                    times.append(np.datetime64(stamp, "s"))
                    names.append(name)
                    frames.append(frame)
            if len(times) < 2 or not (np.diff(np.array(times).astype("i8")) > 0).all():
                raise ValueError(f"Invalid camera times: {key}")
            save(target, source=digest, masks=mask_id, sky=sky, time=times, names=names,
                 rgb=frames, excluded=np.asarray(rejected, dtype=str))
            print(key, len(times), "snapshots", len(rejected), "excluded", flush=True)


def survey(folder):
    """Metric, north-up aerial views. No scene depth or drone poses are inferred."""
    import rasterio
    from rasterio.enums import ColorInterp, Resampling
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window

    side, spacing = 256, .2
    extent = side*spacing
    for name, meta in sorted(json.loads((folder/"sources.json").read_bytes()).items()):
        path = folder/(name+".tif")
        source = check(path, meta)
        target = path.with_suffix(".npz")
        if target.exists():
            with np.load(target, allow_pickle=False) as old:
                if old["source"] != source:
                    raise ValueError("Changed aerial photograph")
            continue
        west, south, east, north = meta["bbox"]
        epsg = (32601 if south+north >= 0 else 32701) + int(((east+west)/2+180)//6)
        origins, tiles, masks = [], [], []
        with rasterio.open(path) as src:
            if not src.crs or src.dtypes[:3] != ("uint8",)*3:
                raise ValueError(f"Missing RGB or geographic reference: {name}")
            bounds = transform_bounds(src.crs, f"EPSG:{epsg}", *src.bounds)
            x0, y0 = np.floor(np.array(bounds[:2])/extent).astype(int)
            x1, y1 = np.ceil(np.array(bounds[2:])/extent).astype(int)
            if not 0 < (x1-x0)*(y1-y0) <= 10000:
                raise ValueError(f"Unexpected survey bounds: {name}")
            transform = from_origin(x0*extent, y1*extent, spacing, spacing)
            with WarpedVRT(src, crs=f"EPSG:{epsg}", width=int((x1-x0)*side),
                           height=int((y1-y0)*side), transform=transform,
                           add_alpha=ColorInterp.alpha not in src.colorinterp,
                           resampling=Resampling.average) as view:
                for x in range(x0, x1):
                    for y in range(y0, y1):
                        window = Window((x-x0)*side, (y1-1-y)*side, side, side)
                        image = view.read([1, 2, 3], window=window).transpose(1, 2, 0)
                        valid = (view.dataset_mask(window=window) > 0) & (image.max(2) > 1)
                        valid &= image.min(2) < 254
                        if valid.mean() < .25 or image[valid].std() < 4:
                            continue
                        tiles.append(image)
                        masks.append(valid)
                        origins.append([x*extent, y*extent])
        if not tiles:
            raise ValueError(f"No valid aerial patches: {name}")
        save(target, source=source, epsg=epsg, southwest_m=origins, spacing_m=spacing,
             rgb=tiles, valid=masks)
        print(name, len(tiles), "orthophoto patches", flush=True)


def forest(folder):
    """Keep return counts and reflectance at 20 cm; no filled-in or inferred trees."""
    import laspy

    for key, meta in json.loads((folder/"sources.json").read_bytes()).items():
        if key not in {"row", "natural", "nelder"}:
            raise ValueError("Unknown forest plot")
        path = folder/(key+".las")
        source = check(path, meta)
        target = path.with_suffix(".npz")
        if target.exists():
            with np.load(target, allow_pickle=False) as old:
                if old["source"] != source:
                    raise ValueError("Changed forest scan")
            continue
        with laspy.open(path) as z:
            origin = np.floor(z.header.mins)
            shape = np.floor((z.header.maxs-origin)*5).astype(int)+1
            if min(shape) <= 0 or max(shape) > 1024 or shape.prod() > 65_000_000:
                raise ValueError("Unexpected plot extent")
            count = np.zeros(shape.prod(), np.uint32)
            signal = np.zeros(len(count), np.float64)
            for chunk in z.chunk_iterator(250_000):
                coords = np.column_stack((chunk.x, chunk.y, chunk.z))
                xyz = np.floor((coords-origin)*5).astype(int)
                ix = np.ravel_multi_index(xyz.T, shape)
                np.add.at(count, ix, 1)
                np.add.at(signal, ix, chunk.intensity)
            if count.sum() != z.header.point_count or not count.any():
                raise ValueError("Lost forest returns")
        active = np.flatnonzero(count)
        cells = np.column_stack(np.unravel_index(active, shape)).astype(np.uint16)
        save(target, source=source, origin_m=origin, xyz=cells, spacing_m=.2, hits=count[active],
             intensity=(signal[active]/count[active]).astype(np.float32))
        print(key, int(count.sum()), "returns", len(active), "voxels", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    readers = {"indoor": indoor, "weather": weather, "forest": forest, "survey": survey}
    readers[args.folder.name](args.folder)
