"""Read camera evidence and navigation data on their original acquisition clocks."""

import csv
import hashlib
import io
import json
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

if __package__:
    from .sources import catalog
else:
    from sources import catalog


def pack(path, **values):
    tmp = path.with_suffix(".building")
    with tmp.open("wb") as fp:
        np.savez_compressed(fp, **values)
    tmp.replace(path)


def origin(path):
    expected = json.loads((path.parent/"sources.json").read_bytes())[path.name]["sha256"]
    with path.open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != expected:
            raise ValueError(f"Changed camera input {path.name}")
    return expected


def mesh(path):
    """Native OBJ axes only. Do not infer a geodetic offset from the image metadata."""
    source = origin(path)
    with zipfile.ZipFile(path) as archive:
        materials = next(n for n in archive.namelist() if n.endswith(".mtl"))
        image = archive.read(materials).split(b"map_Kd ")[-1].strip().decode()
        with Image.open(io.BytesIO(archive.read(image))) as texture:
            texture.verify()
            size = texture.size
        lines = archive.read(materials[:-3]+"obj").splitlines()
    if b"mtllib "+materials.encode() not in lines:
        raise ValueError("Missing model material binding")
    arrays = []
    for key, n in ((b"v ", 3), (b"vt ", 2), (b"vn ", 3)):
        values = np.asarray([line.split()[1:] for line in lines if line.startswith(key)], "f4")
        if values.ndim != 2 or values.shape[1] != n or not np.isfinite(values).all():
            raise ValueError("Invalid surface")
        arrays.append(values)
    triangles = [line[2:].replace(b"/", b" ").split() for line in lines if line.startswith(b"f ")]
    if not triangles or any(len(row) != 9 for row in triangles):
        raise ValueError("Expected textured triangles with normals")
    faces = np.asarray(triangles, "i4").reshape(-1, 3, 3)-1
    if (faces < 0).any() or (faces >= [len(a) for a in arrays]).any():
        raise ValueError("Invalid surface indices")
    a, b, c = arrays[0][faces[:, :, 0]].transpose(1, 0, 2)
    ok = np.linalg.norm(np.cross(b-a, c-a), axis=1) > 1e-7
    pack(path.with_suffix(".npz"), source=source, xyz=arrays[0], uv=arrays[1], normals=arrays[2],
         faces=faces[ok], texture=image, resolution=size, excluded=int((~ok).sum()))
    print(path.stem, len(a), int(ok.sum()), size, "extent", np.ptp(arrays[0], axis=0))


def preview(raw):
    if not raw.startswith(b"\xff\xd8\xff"):
        raise ValueError("Missing photograph")
    start = raw.index(b"\xff\xd8\xff", 3)
    stop = raw.index(b"\xff\xd9", start)+2
    with Image.open(io.BytesIO(raw[start:stop])) as im:
        if im.size not in {(160, 120), (160, 90)}:
            raise ValueError("Unexpected DJI preview")
        rgb = np.array(im.convert("RGB"))
    props = dict(re.findall(rb'drone-dji:(\w+)="([-.+0-9]+)"', raw[:65536]))
    props.setdefault(b"RtkFlag", b"-1")  # absent on wide-aspect photos, never infer an RTK fix
    names = ("GpsLatitude", "GpsLongitude", "AbsoluteAltitude", "GimbalRollDegree",
             "GimbalPitchDegree", "GimbalYawDegree", "FlightRollDegree", "FlightPitchDegree",
             "FlightYawDegree", "FlightXSpeed", "FlightYSpeed", "FlightZSpeed", "RtkFlag")
    obs = np.array([float(props[name.encode()]) for name in names])
    if not np.isfinite(obs).all() or abs(obs[0]) > 90 or abs(obs[1]) > 180:
        raise ValueError("Invalid camera metadata")
    return rgb, obs


def camera_time(name, raw):
    """DJI capture clock, to whole seconds. No invented UTC or subsecond precision."""
    clock = datetime.strptime(Path(name).name.split("_")[1], "%Y%m%d%H%M%S")
    exif = Image.Exif()
    exif.load(raw[6:4+int.from_bytes(raw[4:6], "big")])
    stamp = datetime.strptime(exif.get_ifd(34665)[36867], "%Y:%m:%d %H:%M:%S")
    if abs((clock-stamp).total_seconds()) > 1:
        raise ValueError("Filename and exposure time disagree")
    return stamp


def mapping(path):
    from pyproj import Transformer

    source = origin(path)
    slope = catalog("glacier")["slope.bin"]
    with zipfile.ZipFile(path) as archive:
        members = [n for n in archive.namelist() if path.suffix != ".bin"
                   or n.startswith(slope["prefix"])]
        if len(members) != (57 if path.suffix == ".bin" else 1042):
            raise ValueError("Incomplete mapping flight")
        for group in sorted({m.split("/")[0] for m in members}):
            images, rows, stamps, padding = [], [], [], []
            names = sorted(n for n in members if n.startswith(group+"/"))
            for name in names:
                raw = archive.read(name)
                image, obs = preview(raw)
                stamps.append(camera_time(name, raw))
                pad = (120-image.shape[0])//2
                images.append(np.pad(image, ((pad, pad), (0, 0), (0, 0))))
                padding.append(pad)
                rows.append(obs)
            data = np.stack(rows)
            time_ns = np.array([int((t-stamps[0]).total_seconds())*10**9 for t in stamps], "i8")
            xy = Transformer.from_crs(4326, 32633, always_xy=True).transform(data[:, 1], data[:, 0])
            pos = np.column_stack((*xy, data[:, 2]))
            gap = np.diff(time_ns)*1e-9
            if (gap < 0).any() or not np.isfinite(pos).all():
                raise ValueError("Inconsistent flight")
            speed = np.linalg.norm(np.diff(pos, axis=0), axis=1)/gap.clip(min=1)
            breaks = (gap <= 0) | (gap > 6) | (speed > 35) | (np.diff(padding) != 0)
            part = {"001": "outbound", "002": "crossing", "003": "return", "004": "slope"}
            item = part[group[-3:]]
            pack(path.parent/(item+".npz"), source=source, archive=path.name, frame=names,
                 camera_start=stamps[0].isoformat(), resolution_s=1, time_ns=time_ns,
                 rgb=images, vertical_padding=padding, position_m=pos, epsg_xy=32633,
                 lat_lon=data[:, :2],
                 gimbal_rpy=data[:, 3:6], aircraft_rpy=data[:, 6:9], native_speed=data[:, 9:12],
                 rtk=data[:, 12], segment=np.r_[0, np.cumsum(breaks)])
            print(item, len(names), "frames", int(breaks.sum()+1), "segments",
                  round(time_ns[-1]*1e-9), "seconds", flush=True)


def elevation(path):
    """Warp the public ellipsoidal DEM to the flight frame, keeping gaps explicit."""
    import rasterio
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    source = origin(path)
    with rasterio.open(path) as dataset:
        if dataset.crs.to_epsg() != 4326 or dataset.count != 1:
            raise ValueError("Unexpected glacier georeference")
        transform, width, height = calculate_default_transform(
            dataset.crs, "EPSG:32633", dataset.width, dataset.height, *dataset.bounds, resolution=4)
        grid = np.full((height, width), np.nan, "f4")
        reproject(source=rasterio.band(dataset, 1), destination=grid,
                  dst_crs="EPSG:32633", dst_transform=transform, dst_nodata=np.nan,
                  src_nodata=dataset.nodata, resampling=Resampling.average, num_threads=2)
    valid = np.isfinite(grid) & (grid > -200) & (grid < 3000)
    if valid.sum() < 100000:
        raise ValueError("Insufficient measured elevation support")
    pack(path.with_suffix(".npz"), source=source, epsg_xy=32633, affine=tuple(transform)[:6],
         height_m=np.where(valid, grid, 0), valid=valid)
    print("Borebreen DEM", grid.shape, "supported cells", int(valid.sum()), flush=True)


def altitude(grid, path):
    """Offline consistency check. Local surface altitude is not a drone control input."""
    from affine import Affine

    with np.load(path, allow_pickle=False) as frames, np.load(grid, allow_pickle=False) as data:
        if frames["epsg_xy"] != data["epsg_xy"]:
            raise ValueError("Mismatched camera and terrain projections")
        x, y, z = frames["position_m"].T
        col, row = np.floor((~Affine(*data["affine"]))*(x, y)).astype("i8")
        h = data["height_m"]
        inside = (row >= 0) & (col >= 0) & (row < h.shape[0]) & (col < h.shape[1])
        index = row[inside], col[inside]
        agl = np.full(len(z), np.nan)
        agl[inside] = np.where(data["valid"][index], z[inside]-h[index], np.nan)
        return agl


def captions(raw):
    """Read each camera's exposure clock independently of the other stream."""
    stamp, frames, media, coordinates = [], [], [], []
    for block in re.split(r"\n\s*\n", raw.decode("utf-8-sig").replace("\r", "").strip()):
        lines = block.splitlines()
        clock = datetime.strptime(lines[3].strip(), "%Y-%m-%d %H:%M:%S.%f")
        values = dict(re.findall(r"(\w+):\s*([-+.\d]+)", block))
        frames.append(int(values["FrameCnt"]))
        h, m, s, ms = map(int, re.split("[:,]", lines[1].split()[0]))
        media.append(((h*60+m)*60+s)*1000+ms)
        stamp.append(clock)
        coordinates.append([float(values[k]) for k in ("latitude", "longitude", "rel_alt",
                                                       "gb_roll", "gb_pitch", "gb_yaw")])
    delta = np.rint([(t-stamp[0]).total_seconds()*1000 for t in stamp]).astype("i8")
    if (not np.array_equal(frames, np.arange(1, len(frames)+1))
            or (np.diff(media) < 0).any()
            or not np.isfinite(coordinates).all()):
        raise ValueError("Unordered or incomplete exposure metadata")
    return stamp[0], delta, np.array(media), np.array(coordinates)


def decode(archive, name, media, thermal):
    """Check the stream clock against its own subtitle track before pairing cameras."""
    import av

    values, pts = [], []
    with archive.open(name) as reader, av.open(reader, mode="r", format="mp4") as container:
        stream = container.streams.video[0]
        stream.thread_count = 3
        size = stream.width, stream.height
        fmt = (160, 128, "gray") if thermal else (256, 144, "rgb24")
        for frame in container.decode(stream):
            pts.append(round(1000*frame.time))
            values.append(frame.reformat(*fmt).to_ndarray())
    n = min(len(pts), len(media))
    if (n < 100 or abs(len(pts)-len(media)) > 3 or (np.diff(pts) <= 0).any()
            or np.max(abs(np.asarray(pts[:n])-pts[0]-media[:n])) > 100):
        raise ValueError(f"Unreliable stream clock, {name}: {len(pts)} vs {len(media)}")
    return np.stack(values[:n]), size, np.array(pts[:n])


def flight_log(raw):
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    columns = ("latitude", "longitude", "height_above_takeoff(feet)", "xSpeed(mph)",
               "ySpeed(mph)", "zSpeed(mph)", "roll(degrees)", "pitch(degrees)",
               "compass_heading(degrees)", "gimbal_roll(degrees)", "gimbal_pitch(degrees)",
               "gimbal_heading(degrees)", "satellites", "gpslevel", "isVideo")
    ticks = np.array([int(row["time(millisecond)"]) for row in rows], "i8")
    values = np.array([[float(row[k]) for k in columns] for row in rows])
    if (np.diff(ticks) <= 0).any() or not np.isfinite(values).all():
        raise ValueError("Invalid AirData log")
    values[:, 2] *= .3048
    values[:, 3:6] *= .44704
    start = datetime.strptime(rows[0]["datetime(utc)"], "%Y-%m-%d %H:%M:%S")
    return start, ticks-ticks[0], values


def offset(ticks, xy, clock, positions):
    """Offline clock calibration only. Interpolated positions never become sensor inputs."""
    if np.linalg.norm(np.ptp(positions, axis=0)) < 8:
        raise ValueError("Insufficient motion for clock estimation")
    def measure(shift):
        t = clock+shift
        estimate = np.stack([np.interp(t, ticks, z) for z in xy.T], axis=1)
        return np.linalg.norm(positions-estimate, axis=1)

    def score(shift):
        err = measure(shift)
        return np.median(err) + np.percentile(err, 90)

    shift = min(range(-5000, 5001, 20), key=score)
    error = measure(shift)
    if abs(shift) == 5000 or np.percentile(error, 90) > 3:
        p90 = np.percentile(error, 90)
        raise ValueError(f"Unreliable camera alignment {shift} ms, p90 {p90} m")
    return shift, error


def previous(clock, sensor, age):
    index = np.searchsorted(sensor, clock, side="right")-1
    valid = (index >= 0) & (clock-sensor[index] <= age)
    return index.clip(min=0), valid


def exposure_rows(clock):
    """Discard duplicate or late exposures without sorting frames or changing timestamps."""
    if not len(clock):
        raise ValueError("Missing exposure clock")
    # These DJI cameras record at 30 Hz. An isolated correction within one
    # frame is recoverable, a clock reset needs independent calibration.
    latest = np.maximum.accumulate(clock)
    if (latest-clock > 34).any():
        raise ValueError("Exposure clock reset")
    return np.flatnonzero(np.r_[True, np.diff(latest) > 0])


def camera_pair(names, channel):
    """Match the camera token with or without an optional DJI waypoint suffix."""
    videos = [n for n in names if re.fullmatch(
        rf"DJI_\d{{14}}_\d+_{channel}(?:_[^/]+)?\.MP4", n, re.IGNORECASE)]
    if len(videos) != 1:
        raise ValueError(f"Expected one {channel} camera video, found {len(videos)}")
    video = videos[0]
    sidecars = [n for n in names if n.casefold() == video[:-3].casefold()+"srt"]
    if len(sidecars) != 1:
        raise ValueError(f"Expected one subtitle track for {video}, found {len(sidecars)}")
    return video, sidecars[0]


def forest(path):
    from pyproj import Transformer

    source = origin(path)
    project = Transformer.from_crs(4326, 32633, always_xy=True)

    def utm(data):
        return np.stack(project.transform(data[:, 1], data[:, 0]), axis=1)

    with zipfile.ZipFile(path) as z:
        raw = z.read("air_data.csv")
        base, log_ms, log = flight_log(raw)
        nav = utm(log)
        calibration = {}
        cameras = []
        streams = [camera_pair(z.namelist(), channel) for channel in ("V", "T")]
        for (name, subtitle), key in zip(streams, ("W", "T"), strict=True):
            start, times, media, meta = captions(z.read(subtitle))
            # Local DJI clock differs from the CSV's UTC by a whole time zone plus
            # a small clock bias. Check the latter against movement along the log.
            delta = round((start-base).total_seconds()*1000)
            delta -= round((delta-log_ms[-1]/2)/3600000)*3600000
            frames, size, pts = decode(z, name, media, key == "T")
            n = len(frames)
            calib = json.loads(z.read(key+"_calib.json"))
            intrinsic, distortion = np.array(calib["mtx"]), np.array(calib["dist"]).ravel()
            if (intrinsic.shape != (3, 3) or len(distortion) != 5
                    or not np.isfinite(intrinsic).all() or not np.isfinite(distortion).all()):
                raise ValueError("Invalid camera calibration")
            calibration.update({key+"_size": size, key+"_intrinsics": intrinsic,
                                key+"_distortion": distortion, key+"_video": name,
                                key+"_start": start.isoformat()})
            cameras.append((frames, times[:n]+delta, meta[:n], pts))
        (rgb, t, visible, pts), (ir, t_ir, thermal, pts_ir) = cameras
        color_rows, thermal_rows = exposure_rows(t), exposure_rows(t_ir)
        shift, residual = offset(log_ms, nav, t[color_rows], utm(visible[color_rows]))
        t, t_ir = t+shift, t_ir+shift
        match, paired = previous(t[color_rows], t_ir[thermal_rows], 65)
        other = thermal_rows[match]
        sensor, fresh = previous(t[color_rows], log_ms, 250)
        dist = np.linalg.norm(utm(visible[color_rows])-utm(thermal[other]), axis=1)
        good = paired & fresh & (residual < 3) & (dist < 3) & (log[sensor, -1] > 0)
        rows = np.flatnonzero(good)
        if rows.size:
            rows = rows[np.r_[True, np.diff(other[rows]) > 0]]
        if len(rows) < .8*len(rgb):
            raise ValueError(f"Too few synchronized exposures: {len(rows)}/{len(rgb)}")
        keep, k, j = color_rows[rows], other[rows], sensor[rows]
        # Offset residuals are indexed by the filtered clock, not raw frame IDs.
        errors = residual[rows]
        pack(path.with_suffix(".npz"), source=source, archive=path.name, epsg_xy=32633,
             log_sha256=hashlib.sha256(raw).hexdigest(), log_start=base.isoformat(),
             rgb=rgb[keep], thermal=ir[k], frame=keep, thermal_frame=k, log_row=j,
             time_ns=t[keep]*10**6, thermal_ns=t_ir[k]*10**6, nav_ns=log_ms[j]*10**6,
             pts_ms=pts[keep], thermal_pts_ms=pts_ir[k], clock_offset_ms=shift,
             residual_m=errors, relative_altitude_m=visible[keep, 2],
             position_m=np.column_stack((nav[j], log[j, 2])), velocity_native_mps=log[j, 3:6],
             aircraft_rpy=log[j, 6:9], gimbal_rpy=log[j, 9:12], gps_quality=log[j, 12:14],
             camera_rpy=visible[keep, 3:], thermal_rpy=thermal[k, 3:],
             segment=np.r_[0, np.cumsum(np.diff(t[keep]) > 120)], **calibration)
        print(path.stem, len(keep), "/", len(rgb), "pairs, clock", shift, "ms, p90",
              round(np.percentile(errors, 90), 3), "m", flush=True)


def survey(cache, folder):
    """Obtain original EXIF thumbnails and XMP from the three mapping transects."""
    import requests

    source = catalog("glacier")["slope.bin"]
    total = source["size"]+source["offset"]
    cache.mkdir(parents=True, exist_ok=True)

    def fetch(offset, length):
        span = f"{offset}-{offset+length-1}"
        for attempt in range(7):
            try:
                with requests.get(source["url"], headers={"Range": "bytes="+span},
                                  stream=True, timeout=(15, 45)) as response:
                    if response.status_code == 429:
                        time.sleep(max(60, int(response.headers.get("Retry-After", "60"))))
                        continue
                    if (response.status_code == 206
                            and response.headers.get("Content-Range") == f"bytes {span}/{total}"
                            and len(response.content) == length):
                        return response.content
            except requests.RequestException:
                pass
            time.sleep(2**attempt)
        raise OSError("Missing image header at "+span)

    tail = fetch(total-262144, 262144)
    if hashlib.sha256(tail).hexdigest() != source["directory"]:
        raise ValueError("Changed image directory")
    with zipfile.ZipFile(io.BytesIO(tail)) as directory:
        items = [i for i in directory.infolist() if not i.filename.startswith(source["prefix"])]
    if len(items) != 1042:
        raise ValueError("Unexpected image inventory")

    def retrieve(item):
        if item.compress_type != 0 or not re.fullmatch(
                r"DJI_\d+_00[123]/DJI_\d{14}_\d{4}_V.JPG", item.filename):
            raise ValueError("Unrecognized camera entry: "+item.filename)
        path = cache/Path(item.filename).with_suffix(".bin").name
        if not path.exists():
            time.sleep(4)
            raw = fetch(total-262144+item.header_offset, 65536)
            start = 30+int.from_bytes(raw[26:28], "little")
            if raw[:4] != b"PK\x03\x04" or raw[30:start] != item.filename.encode():
                raise ValueError("Mismatched photograph")
            header = raw[start+int.from_bytes(raw[28:30], "little"):]
            preview(header)
            tmp = path.with_suffix(".building")
            tmp.write_bytes(header)
            tmp.replace(path)
        return path

    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(retrieve, item) for item in items]
        for i, job in enumerate(jobs):
            job.result()
            if (i+1) % 200 == 0:
                print(i+1, "camera headers checked", flush=True)
    folder.mkdir(exist_ok=True, parents=True)
    result = folder/"transects.zip"
    if not result.exists():
        with zipfile.ZipFile(result.with_suffix(".building"), "w", zipfile.ZIP_DEFLATED) as z:
            for item in items:
                z.writestr(item.filename+".header", retrieve(item).read_bytes())
        result.with_suffix(".building").replace(result)
    with zipfile.ZipFile(result) as z:
        if z.namelist() != [i.filename+".header" for i in items] or z.testzip():
            raise ValueError("Incomplete survey")
    with result.open("rb") as fp:
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    meta = dict(url=source["url"], doi=source["doi"], license=source["license"],
                directory=source["directory"], images=len(items), size=result.stat().st_size,
                sha256=digest, use="local research", role="embedded previews and camera metadata")
    manifest = folder/"sources.json"
    if manifest.exists() and json.loads(manifest.read_bytes()) != {result.name: meta}:
        raise ValueError("Changed survey")
    manifest.write_text(json.dumps({result.name: meta}, indent=2)+"\n", encoding="utf8")
