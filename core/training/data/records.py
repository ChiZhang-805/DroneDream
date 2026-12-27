"""Prepare local, non-publishable reference batches from original archives.

Keep sequences apart. TUM depth is metric, EuRoC contains stereo and IMU,
Stanford supplies a surface reference. Never fabricate range for a mono image.
"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import shutil
import tarfile
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import yaml


def nearest(source, target, tolerance):
    """Greedy chronological association with no reused observation or extrapolation."""
    source, target = np.asarray(source), np.asarray(target)
    if not len(source) or not len(target) or not all(
        np.isfinite(x).all() and (np.diff(x) > 0).all() for x in (source, target)
    ):
        raise ValueError("Empty, nonfinite or non-monotonic time base")
    right = np.searchsorted(target, source).clip(0, len(target) - 1)
    left = (right - 1).clip(0)
    best = np.where(abs(source - target[left]) < abs(source - target[right]), left, right)
    delta = abs(source - target[best])
    chosen = {}
    for index in np.flatnonzero(delta <= tolerance):
        match = best[index]
        if match not in chosen or delta[index] < delta[chosen[match]]:
            chosen[match] = index
    return {a: b for b, a in chosen.items()}


def image(data, mode, shape, dtype):
    import cv2

    frame = cv2.imdecode(np.frombuffer(data, np.uint8), mode)
    if frame is None or frame.shape != shape or frame.dtype != dtype:
        raise ValueError("Invalid sensor frame")
    return frame


def tum(path):
    import cv2

    # Read the tar sequentially, including its gzip trailer. Do not extract paths.
    rgb, depth, poses = {}, {}, []
    with gzip.open(path) as stream, tarfile.open(fileobj=stream, mode="r|") as archive:
        for member in archive:
            if not member.isfile():
                continue
            if member.size > 8 * 1024**2:
                raise ValueError("Unexpected image size")
            name = Path(member.name)
            if name.name == "groundtruth.txt":
                poses = np.loadtxt(io.BytesIO(archive.extractfile(member).read()), dtype=np.float64)
            elif name.suffix == ".png" and name.parent.name in {"rgb", "depth"}:
                data = archive.extractfile(member).read()
                clock = float(name.stem)
                if name.parent.name == "rgb":
                    px = image(data, cv2.IMREAD_COLOR, (480, 640, 3), np.uint8)
                    target = rgb
                    px = cv2.resize(px, (128, 96), interpolation=cv2.INTER_AREA)[:, :, ::-1]
                else:
                    px = image(data, cv2.IMREAD_UNCHANGED, (480, 640), np.uint16)
                    target = depth
                    # Preserve missing measurements and step edges.
                    px = px[2::5, 2::5].copy()
                if clock in target:
                    raise ValueError("Duplicate exposure")
                target[clock] = px
        while stream.read(1048576):
            pass  # Force gzip CRC and uncompressed length verification.
    if not len(poses) or poses.shape[1] != 8 or not np.isfinite(poses).all():
        raise ValueError("Missing TUM pose")
    a, b = np.array(sorted(rgb)), np.array(sorted(depth))
    ranges = nearest(a, b, .02)
    truth = nearest(a, poses[:, 0], .02)
    idx = sorted(ranges.keys() & truth.keys())
    if len(idx) < 100:
        raise ValueError("Insufficient matched observations")
    times = b[[ranges[i] for i in idx]]
    actual = poses[[truth[i] for i in idx]]
    values = np.stack([depth[t] for t in times])
    print(path.stem, "RGB/depth/matched", len(a), len(b), len(idx),
          "max RGB-depth ms", round(float(abs(a[idx] - times).max() * 1000), 2),
          "valid depth fraction", round(float((values > 0).mean()), 4))
    return dict(rgb=np.stack([rgb[a[i]] for i in idx]), time=a[idx], depth_time=times,
                depth_units=values, units_per_metre=5000, pose_time=actual[:, 0],
                position=actual[:, 1:4], quaternion_xyzw=actual[:, 4:8])


def stereo_pairs(left, right):
    """Require exact exposure times even when one camera dropped a frame."""
    if not all(len(t) and (np.diff(t) > 0).all() for t in (left, right)):
        raise ValueError("Invalid stereo clock")
    return np.intersect1d(left, right, assume_unique=True, return_indices=True)


def euroc(path):
    import cv2

    with zipfile.ZipFile(path) as archive:
        roots = [n[:-len("cam0/data.csv")] for n in archive.namelist()
                 if n.endswith("mav0/cam0/data.csv")]
        if len(roots) != 1:
            raise ValueError("Expected one MAV sequence")
        prefix = roots[0]

        def table(sensor):
            data = archive.read(prefix + sensor + "/data.csv").decode("utf8")
            rows = [r for r in csv.reader(data.splitlines()) if r and not r[0].startswith("#")]
            ticks = np.array([int(row[0]) for row in rows], dtype=np.int64)
            if not len(ticks) or not (np.diff(ticks) > 0).all():
                raise ValueError("Invalid sequence clock")
            return ticks, [row[1:] for row in rows]

        left, a = table("cam0")
        right, b = table("cam1")
        imu, readings = table("imu0")
        truth, poses = table("state_groundtruth_estimate0")
        # Some sequences end with a single unpaired exposure. Preserve exact
        # synchronisation across internal gaps too, never zip by row number.
        common, li, ri = stereo_pairs(left, right)
        print(path.stem, "left/right/exact pairs", len(left), len(right), len(common))
        a, b = [a[i] for i in li], [b[i] for i in ri]
        left = common
        pairs = nearest(left, truth, 5_000_000)
        selected = sorted(i for i in pairs if max(imu[0], truth[0]) <= left[i]
                          <= min(imu[-1], truth[-1]))
        if len(selected) < 100:
            raise ValueError("Insufficient simultaneous stereo, IMU and poses")
        times = left[selected]
        tx = [pairs[i] for i in selected]
        samples = np.asarray(readings, dtype=np.float64)
        states = np.asarray(poses, dtype=np.float64)[tx]
        if (samples.shape[1] != 6 or states.shape[1] != 16
                or not np.isfinite(samples).all() or not np.isfinite(states).all()):
            raise ValueError("Invalid IMU or pose")
        calib = []
        for cam in ["cam0", "cam1"]:
            info = yaml.safe_load(archive.read(prefix + cam + "/sensor.yaml"))
            if info["resolution"] != [752, 480] or info["distortion_model"] != "radial-tangential":
                raise ValueError("Unexpected camera calibration")
            fx, fy, cx, cy = info["intrinsics"]
            calib.append((np.array([[fx, 0., cx], [0., fy, cy], [0., 0., 1.]]),
                          np.array(info["distortion_coefficients"]),
                          np.array(info["T_BS"]["data"]).reshape(4, 4)))
        # Calibration is for the original images. Preserve both cameras and the
        # downsampling transform, including the half-pixel shift.
        stereo = []
        for i in selected:
            images = []
            for cam, row in enumerate((a[i], b[i])):
                if row[0] != f"{left[i]}.png":
                    raise ValueError("Image name does not match timestamp")
                data = archive.read(prefix + f"cam{cam}/data/" + row[0])
                px = image(data, cv2.IMREAD_GRAYSCALE, (480, 752), np.uint8)
                images.append(cv2.resize(px, (188, 120), interpolation=cv2.INTER_AREA))
            stereo.append(images)
        print(path.stem, "stereo/matched/imu", len(left), len(selected), len(imu),
              "max pose delta ms", float(abs(times - truth[tx]).max() / 1e6),
              "largest camera interval ms", float(np.diff(times).max() / 1e6))
        # Velocity and biases are reference labels only. Leave raw IMU untouched.
        return dict(time_ns=times, stereo=np.asarray(stereo), imu_ns=imu, gyro_accel=samples,
                    pose_ns=truth[tx], position=states[:, :3],
                    quaternion_xyzw=states[:, [4, 5, 6, 3]],
                    reference_velocity=states[:, 7:10], reference_bias=states[:, 10:16],
                    body_from_camera=np.stack([c[2] for c in calib]),
                    intrinsics=np.array([[.25, 0, -.375], [0, .25, -.375], [0, 0, 1]]) @
                    np.stack([c[0] for c in calib]), distortion=np.stack([c[1] for c in calib]))


def racing(archive):
    """UZH FPV Snapdragon. Ground truth covers only part of each flight."""
    import cv2

    def index(side):
        lines = archive.read(f"{side}_images.txt").decode("ascii").splitlines()
        rows = [line.split() for line in lines if line and not line.startswith("#")]
        if not all(len(r) == 3 and r[2] == f"img/image_{int(side == 'right')}_{int(r[0])}.png"
                   for r in rows):
            raise ValueError("Invalid FPV image table")
        return clock([float(row[1]) for row in rows]), [row[2] for row in rows]

    def clock(seconds):
        t = np.asarray(seconds, dtype=np.float64)
        # Some Snapdragon recordings use Unix seconds, others a rig clock.
        # Bound both signs before conversion, leaving room for int64 deltas.
        if not len(t) or not np.isfinite(t).all() or (np.abs(t) > 4e9).any():
            raise ValueError("Invalid FPV clock")
        ns = np.rint(t * 1e9).astype(np.int64)
        if (np.diff(ns) <= 0).any():
            raise ValueError("Non-monotonic FPV clock")
        return ns

    # The IMU table includes a leading id even though the header omits it.
    imu, poses = (np.loadtxt(io.BytesIO(archive.read(name + ".txt")))
                  for name in ("imu", "groundtruth"))
    if not all(a.ndim == 2 and a.shape[1] == 8 and np.isfinite(a).all() for a in (imu, poses)):
        raise ValueError("Invalid FPV sensor rows")
    samples, truth = clock(imu[:, 1]), clock(poses[:, 0])
    left, a = index("left")
    right, b = index("right")
    common, li, ri = stereo_pairs(left, right)
    pairs = nearest(common, truth, 2_000_000)
    selected = sorted(i for i in pairs if max(samples[0], truth[0]) <= common[i]
                      <= min(samples[-1], truth[-1]))
    if len(selected) < 100:
        raise ValueError("Insufficient FPV reference overlap")
    tx = [pairs[i] for i in selected]
    stereo = np.empty((len(tx), 2, 120, 160), dtype=np.uint8)
    for j, i in enumerate(selected):
        for cam, name in enumerate((a[li[i]], b[ri[i]])):
            if archive.getinfo(name).file_size > 2 * 1024**2:
                raise ValueError("Oversized FPV exposure")
            px = image(archive.read(name), cv2.IMREAD_UNCHANGED, (480, 640), np.uint8)
            stereo[j, cam] = cv2.resize(px, (160, 120), interpolation=cv2.INTER_AREA)
    print("FPV exact/with pose/imu", len(common), len(tx), len(samples), "max pose delta ms",
          float(abs(common[selected] - truth[tx]).max() / 1e6))
    return dict(time_ns=common[selected], stereo=stereo, imu_ns=samples,
                gyro_accel=imu[:, 2:], pose_ns=truth[tx], position=poses[tx, 1:4],
                quaternion_xyzw=poses[tx, 4:8], sensor="snapdragon")


def trajectory(ticks, xyz):
    """Clean NTU VIRAL prism observations without inventing a pose or attitude."""
    ticks = np.asarray(ticks)
    xyz = np.asarray(xyz)
    if (ticks.ndim != 1 or ticks.dtype.kind != "i" or xyz.shape != (len(ticks), 3)
            or not np.isfinite(xyz).all() or len(ticks) < 2):
        raise ValueError("Invalid prism measurements")
    delta = np.diff(ticks)
    if (delta < 0).any() or (np.diff(xyz, axis=0)[delta == 0] != 0).any():
        raise ValueError("Conflicting prism measurements")
    # rtp_01 repeats every sample. Keep one copy only if all coordinates agree.
    keep = np.r_[True, delta > 0]
    times = ticks[keep]
    points = xyz[keep]
    dt = np.diff(times) * 1e-9
    # The tracker runs at about 20 Hz. Do not interpolate through loss of
    # line of sight or a reacquisition jump. Keep both segment endpoints.
    jump = np.linalg.norm(np.diff(points, axis=0), axis=1) > dt * 12
    cuts = (dt > .095) | (dt < .02) | jump
    return times, points, np.r_[0, np.cumsum(cuts)]


def prism(source):
    """Collect independent half-second windows in metres with exact time offsets."""
    segments = {}
    with np.load(source, allow_pickle=False) as data:
        meta = json.loads(data["origin"].item())
        if meta["dataset"] != "NTU VIRAL":
            raise ValueError("Unsupported trajectories")
        for name, info in sorted(meta["files"].items()):
            ticks = data[name + "_ns"]
            if len(ticks) != info["rows"]:
                raise ValueError("Incomplete trajectory")
            t, p, seq = trajectory(ticks, data[name + "_xyz"])
            # Never mix measurements from distinct flights or reuse a sample.
            start = np.r_[0, np.flatnonzero(np.diff(seq)) + 1]
            indices = [np.arange(i, j - 10, 11) for i, j in
                       zip(start, np.r_[start[1:], len(t)], strict=True)]
            ix = np.concatenate(indices)[:, None] + np.arange(11)
            dt = (t[ix] - t[ix[:, :1]]) * 1e-9
            rows = np.concatenate([dt[:, :, None], p[ix] - p[ix[:, :1]]], axis=2)
            rows = rows[(dt[:, -1] >= .42) & (dt[:, -1] <= .58)]
            if not len(rows):
                raise ValueError("Insufficient continuous motion")
            segments[name] = rows
    target = source.with_name("motion.npz")
    with source.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if target.exists():
        with np.load(target, allow_pickle=False) as saved:
            if saved["source"].item() != digest or any(
                    not np.array_equal(saved[key], v) for key, v in segments.items()):
                raise ValueError("Different motion export already exists")
    else:
        with target.open("xb") as f:
            np.savez_compressed(f, source=digest, **segments)
    print(target.name, len(segments), "flights", sum(map(len, segments.values())), "windows")


SCULPTURES = {
    "bunny.tar.gz": "bunny/reconstruction/bun_zipper.ply",
    "dragon.tar.gz": "dragon_recon/dragon_vrip.ply",
    "buddha.tar.gz": "happy_recon/happy_vrip.ply",
    "armadillo.ply.gz": None,
}


def mesh(path):
    member = SCULPTURES[path.name]
    limit = 64 * 1024**2
    if member is None:
        with gzip.open(path) as f:
            buf = f.read(limit + 1)
    else:
        with tarfile.open(path) as archive:
            item = archive.getmember(member)
            if not item.isfile() or item.size > limit:
                raise ValueError("Invalid mesh archive")
            buf = archive.extractfile(item).read()
    if len(buf) > limit or b"end_header\n" not in buf[:4096]:
        raise ValueError("Invalid mesh header")
    header, text = buf.split(b"end_header\n", 1)
    n = int(header.split(b"element vertex ")[1].splitlines()[0])
    m = int(header.split(b"element face ")[1].splitlines()[0])
    if not (3 <= n <= 1_000_000 and 1 <= m <= 2_000_000):
        raise ValueError("Invalid mesh counts")
    if b"format ascii 1.0" in header:
        data = io.BytesIO(text)
        v = np.loadtxt(data, max_rows=n, dtype=np.float32)[:, :3]
        faces = np.loadtxt(data, dtype=np.int32)
        if faces.shape != (m, 4) or not (faces[:, 0] == 3).all():
            raise ValueError("Expected triangular mesh")
        triangles = faces[:, 1:]
    elif (member is None and b"format binary_big_endian 1.0" in header
          and b"property uchar intensity\nproperty list uchar int vertex_indices" in header):
        # Stanford Armadillo stores one intensity byte before each face.
        dtype = np.dtype([("intensity", "u1"), ("count", "u1"), ("indices", ">i4", 3)])
        if len(text) != 12*n + m*dtype.itemsize:
            raise ValueError("Incorrect binary mesh size")
        v = np.frombuffer(text, ">f4", n*3).reshape(n, 3).astype(np.float32)
        faces = np.frombuffer(text, dtype, offset=12*n)
        if not (faces["count"] == 3).all():
            raise ValueError("Expected triangular mesh")
        triangles = faces["indices"].astype(np.int32)
    else:
        raise ValueError("Unknown PLY")
    if (v.shape != (n, 3) or not np.isfinite(v).all()
            or triangles.min() < 0 or triangles.max() >= n):
        raise ValueError("Invalid reference mesh")
    print(path.name, "vertices/faces", n, m)
    return dict(vertices=v, triangles=triangles)


def crossings(points, size):
    """Parity rasterization along Z. Only enumerate pixels under each triangle."""
    low = np.ceil(points[:, :, :2].min(1)).astype(int)
    high = np.floor(points[:, :, :2].max(1)).astype(int)
    dims = high - low + 1
    lengths = dims.prod(1)
    if lengths.sum() > 4_000_000:
        raise ValueError("Excessive projected area")
    idx = np.repeat(np.arange(len(points)), lengths)
    offset = np.arange(len(idx)) - (lengths.cumsum() - lengths)[idx]
    x = low[idx, 0] + offset % dims[idx, 0]
    y = low[idx, 1] + offset // dims[idx, 0]
    origin, b, c = points[idx].transpose(1, 2, 0)
    u, v = b - origin, c - origin
    dx, dy = x - origin[0], y - origin[1]
    det = u[0]*v[1] - u[1]*v[0]
    det[abs(det) < 1e-10] = np.nan
    a = (dx*v[1] - dy*v[0]) / det
    b = (dy*u[0] - dx*u[1]) / det
    ok = (a >= 0) & (b >= 0) & (a+b <= 1)
    z = np.ceil((origin[2] + u[2]*a + v[2]*b)[ok]).astype(int)
    grid = np.zeros((size, size, size), dtype=np.uint8)
    np.add.at(grid, (x[ok], y[ok], z), 1)
    # Open mesh rays have an odd crossing count. Discard their entire prediction.
    parity = (np.cumsum(grid, axis=2, dtype=np.uint16) & 1).astype(bool)
    return parity & ~parity[:, :, -1:]


def volume(vertices, triangles, size=32):
    """Vote along all three axes, then resample a high-resolution distance field."""
    from scipy.ndimage import distance_transform_edt

    vertices = vertices.astype(np.float64)
    if (not np.isfinite(vertices).all() or triangles.min() < 0
            or triangles.max() >= len(vertices) or triangles.shape[1] != 3):
        raise ValueError("Invalid surface")
    extent = np.ptp(vertices, axis=0)
    if min(extent) <= 0:
        raise ValueError("Degenerate surface")
    n = size*3
    scale = (n-18) / max(extent)
    pos = (vertices - vertices.min(0) - extent/2)*scale + (n-1)/2
    # A subpixel offset avoids ties on axis-aligned triangle edges.
    points = (pos + [.0011, -.0023, .0017])[triangles]
    votes = np.zeros((n, n, n), dtype=np.uint8)
    for axis in range(3):
        order = [(axis+j) % 3 for j in range(3)]
        votes += crossings(points[:, :, order], n).transpose(np.argsort(order))
    inside = votes >= 2
    agreement = (votes == 3).sum() / max(1, (votes > 0).sum())
    if inside.sum() < 500 or agreement < .85:
        raise ValueError(f"Unreliable occupancy, agreement {agreement:.3f}")
    sdf = distance_transform_edt(inside) - distance_transform_edt(~inside)
    sdf = (sdf - .5*np.sign(sdf))/3
    field = sdf.reshape(size, 3, size, 3, size, 3).mean((1, 3, 5))
    return field.astype(np.float32), agreement


def _scan(pair):
    path, meta = pair
    laser = path.suffix == ".tgz"
    name = path.stem if laser else path.name.removesuffix(".tar.gz")
    source = hashlib.sha256(path.read_bytes()).hexdigest()
    with tarfile.open(path) as data:
        if laser:
            # The timer has an empty Google archive at all three resolutions.
            # Its YCB Berkeley release includes a closed Poisson reconstruction.
            suffix = ("/poisson/textured.obj" if "/berkeley/" in meta["url"]
                      else "/google_64k/textured.obj")
            if (meta["sha256"] != source or meta["bytes"] != path.stat().st_size
                    or not meta["member"].endswith(suffix)):
                raise ValueError("Incorrect YCB scan binding")
            member = data.getmember(meta["member"])
        else:
            if json.load(data.extractfile("data.json"))["id"] != name:
                raise ValueError("Wrong scan")
            member = data.getmember("visual_geometry.obj")
        if not member.isfile() or member.size > 32*1024**2:
            raise ValueError("Mesh over limit")
        rows = data.extractfile(member).read().splitlines()
    xyz = np.array([s.split()[1:4] for s in rows if s.startswith(b"v ")], float)
    faces = np.array([[x.split(b"/")[0] for x in s.split()[1:]]
                      for s in rows if s.startswith(b"f ")], int) - 1
    if not laser and (len(xyz) != meta["nr_vertices"] or len(faces) != meta["nr_faces"]):
        raise ValueError(f"Mesh inventory mismatch for {name}")
    try:
        grid, agreement = volume(xyz, faces)
    except ValueError as e:
        return name, str(e)
    return name, "YCB" if laser else meta["category"], grid, agreement, source


def objects(folder, workers=1):
    """Read in parallel but preserve deterministic sample order and splits."""
    from concurrent.futures import ProcessPoolExecutor
    from contextlib import nullcontext

    catalog = json.loads((folder / "catalog.json").read_bytes())["assets"]
    names, tags, fields, quality, digests = [], [], [], [], []
    fingerprints = set()
    jobs = [(p, catalog[p.name.removesuffix(".tar.gz")]["metadata"])
            for p in sorted(folder.glob("*.tar.gz"))]
    jobs.extend((p, catalog[p.name]) for p in sorted(folder.glob("*.tgz")))
    if not 1 <= workers <= 8:
        raise ValueError("Use between one and eight scan workers")
    with ProcessPoolExecutor(workers) if workers > 1 else nullcontext() as pool:
        results = pool.map(_scan, jobs) if pool else map(_scan, jobs)
        for i, row in enumerate(results, 1):
            if i % 100 == 0:
                print("Checked scans", i, "/", len(jobs), flush=True)
            if len(row) == 2:
                print("Excluded", *row)
                continue
            name, category, grid, agreement, source = row
            fingerprint = hashlib.sha256(grid.tobytes()).digest()
            if source in digests or fingerprint in fingerprints:
                print("Duplicate geometry", name)
                continue
            fingerprints.add(fingerprint)
            fields.append(grid)
            names.append(name)
            tags.append(category)
            quality.append(agreement)
            digests.append(source)
    if not fields:
        raise ValueError("No usable scans")
    target = folder / "surfaces.npz"
    temp = target.with_suffix(".building")
    with temp.open("wb") as f:
        np.savez_compressed(f, field=fields, category=tags, item=names, sha256=digests,
                            agreement=quality)
    with np.load(temp, allow_pickle=False) as saved:
        if not np.array_equal(saved["field"], fields):
            raise ValueError("Incorrect scan export")
    temp.replace(target)
    print(target.name, len(fields), "objects", len(set(tags)), "categories",
          "min agreement", round(min(quality), 4))


def sweep(message):
    """Destagger Ouster points by their measured azimuth in each sensor's frame."""
    fields = {f.name: (f.offset, f.datatype) for f in message.fields}
    if (message.is_bigendian or message.height != 16 or message.width not in (1024, 2048)
            or any(fields.get(axis) != (4*i, 7) for i, axis in enumerate("xyz"))
            or fields.get("ring") != (26, 2) or message.point_step < 27
            or message.row_step < message.width * message.point_step):
        raise ValueError("Unexpected Ouster PointCloud2 layout")
    strides = (message.row_step, message.point_step)
    # RTP, SPMS and TNP use twice the angular density. Read the whole scan,
    # then reduce by measured azimuth, never by truncating the second half.
    xyz = np.ndarray((16, message.width, 3), "<f4", message.data, strides=(*strides, 4))
    ring = np.ndarray((16, message.width), "u1", message.data, offset=26, strides=strides)
    dist = np.linalg.norm(xyz, axis=-1)
    valid = (dist >= .4) & (dist < 120) & (ring < 16)
    x, y, _ = xyz[valid].T
    heading = np.rint(np.arctan2(y, x) * (512 / np.pi)).astype(int) % 1024
    # Empty rays remain unknown. When two returns hit a bin, keep the nearer one.
    grid = np.full((16, 1024), 65535, dtype=np.uint16)
    np.minimum.at(grid, (ring[valid], heading), np.rint(100*dist[valid]).astype(np.uint16))
    grid[grid == 65535] = 0
    return grid


@contextmanager
def flight_zip(source):
    """One NTU flight is a ZIP inside a ZIP. Never unpack member paths to disk."""
    with zipfile.ZipFile(source) as outer:
        if outer.namelist() != [source.name]:
            yield outer
            return
        if outer.infolist()[0].file_size > 12 * 1024**3:
            raise ValueError("Oversized inner flight archive")
        with tempfile.TemporaryFile(dir=source.parent) as fp:
            with outer.open(source.name) as payload:
                shutil.copyfileobj(payload, fp, 1024**2)
            with zipfile.ZipFile(fp) as inner:
                if (len(inner.namelist()) != len(set(inner.namelist()))
                        or f"{source.stem}/{source.stem}.bag" not in inner.namelist()):
                    raise ValueError("Unexpected inner flight layout")
                yield inner


def calibration(archive, flight):
    """Optical and laser mounts are relative to body, not to the Leica prism."""
    mounts, intrinsics, distortion, shift = {}, [], [], []
    legacy = f"{flight}/imu_v100.yaml" not in archive.namelist()
    if legacy:
        # These NTU sequences label the prism as Body2Imu in the prism file.
        # Verify *all* transforms against the same rig's explicit calibration
        # before accepting that alias or the IMU body-frame convention.
        if flight.split("_")[0] not in {"rtp", "spms", "tnp"}:
            raise ValueError("Missing IMU calibration")
        with zipfile.ZipFile(Path(archive.filename).with_name("eee_01.zip")) as ref:
            reference = calibration(ref, "eee_01")
    for sensor, kind in (("camera_left", "Cam"), ("camera_right", "Cam"),
                         ("lidar_horz", "Lidar"), ("lidar_vert", "Lidar"),
                         ("imu_v100", "Imu"), ("leica_prism", "Prism")):
        if legacy and sensor == "imu_v100":
            mounts["body_from_imu_v100"] = reference["body_from_imu_v100"]
            continue
        raw = archive.read(f"{flight}/{sensor}.yaml").decode("utf8")
        info = yaml.safe_load(raw.replace("%YAML:1.0", "").replace("!!opencv-matrix", ""))
        field = "T_Body_" + kind
        if legacy:
            field = "T_Body2" + ("Imu" if kind == "Prism" else kind)
        matrix = np.asarray(info[field]["data"], dtype=float).reshape(4, 4)
        r = matrix[:3, :3]
        if (not np.isfinite(matrix).all() or not np.allclose(matrix[3], [0, 0, 0, 1])
                or not np.allclose(r @ r.T, np.eye(3), atol=1e-4) or np.linalg.det(r) < .999):
            raise ValueError("Malformed sensor transform")
        mounts["body_from_" + sensor] = matrix
        if kind != "Cam":
            continue
        if (info["model_type"] != "PINHOLE" or info["distortion_model"] != "radial-tangential"
                or (info["image_width"], info["image_height"]) != (752, 480)):
            raise ValueError("Unexpected aerial optics")
        k, d = info["projection_parameters"], info["distortion_parameters"]
        # Four-to-one area sampling. Correct for pixel centres as well as scale.
        intrinsics.append([[k["fx"]/4, 0, (k["cx"]+.5)/4-.5],
                           [0, k["fy"]/4, (k["cy"]+.5)/4-.5], [0, 0, 1]])
        distortion.append([d[key] for key in ("k1", "k2", "p1", "p2")])
        shift.append(round(info["t_shift"]*1e9))
    if not np.isfinite(intrinsics).all() or not np.isfinite(distortion).all():
        raise ValueError("Invalid aerial calibration")
    values = dict(**mounts, intrinsics=np.asarray(intrinsics), distortion=np.asarray(distortion),
                  camera_to_imu_ns=np.asarray(shift, dtype=np.int64))
    if legacy:
        if any(not np.array_equal(value, reference[key]) for key, value in values.items()):
            raise ValueError("Conflicting NTU rig calibration")
        values["imu_reference"] = "eee_01"
    return values


def aerial(bag):
    """Keep both scans independent. Pair camera headers, never ROS arrival times."""
    from rosbags.rosbag1 import Reader
    from rosbags.typesys import Stores, get_typestore

    types = get_typestore(Stores.ROS1_NOETIC)
    lidars = {"/os1_cloud_node1/points": "horizontal", "/os1_cloud_node2/points": "vertical"}
    clocks = {k: [] for k in (*lidars, "/left/image_raw", "/right/image_raw", "/imu/imu")}
    scans = {k: [] for k in lidars}
    readings = []
    cameras = {"/left/image_raw": [], "/right/image_raw": []}
    with Reader(bag) as reader:
        sources = [c for c in reader.connections if c.topic in clocks]
        for conn, _, raw in reader.messages(connections=sources):
            msg = types.deserialize_ros1(raw, conn.msgtype)
            topic = conn.topic
            t = msg.header.stamp
            clocks[topic].append(t.sec * 10**9 + t.nanosec)
            if topic in lidars:
                scans[topic].append(sweep(msg))
            elif topic == "/imu/imu":
                a, b = msg.angular_velocity, msg.linear_acceleration
                readings.append([a.x, a.y, a.z, b.x, b.y, b.z])
            elif (msg.encoding != "mono8" or (msg.height, msg.width) != (480, 752)
                  or msg.step < msg.width or len(msg.data) != msg.height * msg.step):
                raise ValueError("Invalid stereo image")
            else:
                image = np.frombuffer(msg.data, np.uint8).reshape(480, msg.step)[:, :752]
                block = image.reshape(120, 4, 188, 4).sum((1, 3), dtype=np.uint16)
                cameras[topic].append(((block + 8) // 16).astype(np.uint8))
    out = {}
    for topic, name in lidars.items():
        times = np.asarray(clocks[topic], dtype=np.int64)
        if len(times) < 2 or (np.diff(times) <= 0).any():
            raise ValueError("Missing or repeated scan times")
        out[name + "_cm"] = np.stack(scans[topic])
        out[name + "_ns"] = times
    left, right = (np.asarray(clocks[f"/{side}/image_raw"]) for side in ("left", "right"))
    pairs = sorted(nearest(left, right, 3_000_000).items())
    if not pairs or not readings or not np.isfinite(readings).all():
        raise ValueError("Missing stereo pairs or inertial records")
    imu = np.asarray(clocks["/imu/imu"], dtype=np.int64)
    if (np.diff(imu) <= 0).any():
        raise ValueError("Non-monotonic inertial records")
    a, b = cameras.values()
    out.update(camera_ns=np.array([(left[i], right[j]) for i, j in pairs]),
               mono_pair=np.stack([(a[i], b[j]) for i, j in pairs]),
               imu_ns=imu, gyro_accel=np.asarray(readings))
    print("Scans, paired images and IMU", *(len(out[n + "_ns"]) for n in lidars.values()),
          len(pairs), len(imu), flush=True)
    return out


def synchronized(data, ticks, positions):
    """Index past sensor samples. The prism brackets are for scoring only."""
    pair = data["camera_ns"] + data["camera_to_imu_ns"]
    if (pair.ndim != 2 or pair.shape[1] != 2 or len(pair) < 2
            or (np.diff(pair, axis=0) <= 0).any()):
        raise ValueError("Unordered camera time")
    # The pair is usable only once both shutters have fired.
    time = pair.max(axis=1)
    step = np.diff(time)
    imu = data["imu_ns"]
    if len(imu) < 2 or (np.diff(imu) <= 0).any():
        raise ValueError("Invalid IMU time")
    stop = np.searchsorted(imu, time, side="right")
    good = (step >= 75_000_000) & (step <= 125_000_000) & (np.diff(stop) >= 20)
    # Reject gaps inside a window, not just a missing last sample.
    gaps = np.r_[0, np.cumsum(np.diff(imu) > 12_000_000)]
    last = np.maximum(stop - 1, 0)
    fresh = (stop > 0) & (time - imu[last] <= 10_000_000)
    good &= fresh[1:] & fresh[:-1] & (np.diff(gaps[last]) == 0)
    result = {}
    for orientation in ("horizontal", "vertical"):
        stamps = data[orientation + "_ns"]
        if len(stamps) < 2 or (np.diff(stamps) <= 0).any():
            raise ValueError("Unordered lidar time")
        # A header can mark the beginning of a revolution. Require a following
        # header already on the clock, and never use a stale scan after a gap.
        ix = np.searchsorted(stamps, time[1:], side="right") - 2
        valid = (ix >= 0) & (time[1:] - stamps[ix.clip(0)] <= 220_000_000)
        result[orientation] = np.where(valid, ix, -1)
        good &= valid
    prism_ns, _, segment = trajectory(ticks, positions)
    raw = np.flatnonzero(np.r_[True, np.diff(ticks) > 0])
    upper = np.searchsorted(prism_ns, time[1:]).clip(1, len(prism_ns) - 1)
    lower = upper - 1
    label = ((prism_ns[lower] <= time[1:]) & (time[1:] <= prism_ns[upper])
             & (segment[lower] == segment[upper]))
    result.update(pair=np.arange(1, len(time)), time_ns=time[1:],
                  imu_slice=np.column_stack((stop[:-1], stop[1:])),
                  prism_bracket=np.where(label[:, None],
                                         np.column_stack((raw[lower], raw[upper])), -1))
    if not good.any():
        raise ValueError("No continuous camera, lidar and IMU intervals")
    return {k: v[good] for k, v in result.items()}


def stereo_quality(data):
    """Measure texture and physical epipolar support without fitting the supplied rig."""
    import cv2

    cv2.setNumThreads(1)
    sift = cv2.SIFT_create(nfeatures=320, contrastThreshold=.015)
    matcher = cv2.BFMatcher()
    transform = np.linalg.inv(data["body_from_camera_right"]) @ data["body_from_camera_left"]
    x, y, z = transform[:3, 3]
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    k, distortion = data["intrinsics"], data["distortion"]
    matrix = np.linalg.inv(k[1]).T @ cross @ transform[:3, :3] @ np.linalg.inv(k[0])
    if np.linalg.norm(matrix) < 1e-10:
        raise ValueError("No calibrated stereo baseline")
    images = data["mono_pair"]
    support = np.zeros((len(images), 2), np.uint16)
    usable = np.zeros(len(images), bool)
    saturated = np.empty((len(images), 2), np.float32)
    for i, pair in enumerate(images):
        saturated[i] = ((pair >= 253) | (pair <= 2)).mean((1, 2))
        if saturated[i].max() > .95 or pair.std((1, 2)).min() < 5:
            continue
        (left, a), (right, b) = [sift.detectAndCompute(im, None) for im in pair]
        if a is None or b is None or min(len(a), len(b)) < 8:
            continue
        backward = {(m.trainIdx, m.queryIdx) for m, n in matcher.knnMatch(b, a, k=2)
                    if m.distance < .72*n.distance}
        hits = [(m.queryIdx, m.trainIdx) for m, n in matcher.knnMatch(a, b, k=2)
                if m.distance < .72*n.distance and (m.queryIdx, m.trainIdx) in backward]
        if not hits:
            continue
        points = []
        for j, keys in enumerate((left, right)):
            xy = np.float64([keys[h[j]].pt for h in hits])
            uv = cv2.undistortPoints(xy[:, None], k[j], distortion[j], P=k[j])[:, 0]
            points.append(np.c_[uv, np.ones(len(hits))].T)
        p, q = points
        l1, l2 = matrix @ p, matrix.T @ q
        norm = np.minimum(np.linalg.norm(l1[:2], axis=0), np.linalg.norm(l2[:2], axis=0))
        good = (norm > 1e-12) & (abs((l1*q).sum(0)) <= 2*norm)
        support[i] = len(hits), good.sum()
        usable[i] = good.sum() >= 8 and good.mean() >= .5
    return dict(visual=usable, saturated=saturated, stereo_support=support)


def align(path):
    """Build a small local index without copying pixels or leaking position into inputs."""
    reference = path.parent.parent / "prism.npz"
    with np.load(path, allow_pickle=False) as data, np.load(reference, allow_pickle=False) as gt:
        record = synchronized(data, gt[path.stem+"_ns"], gt[path.stem+"_xyz"])
        record["source"] = data["source"]
    with reference.open("rb") as stream:
        record["reference"] = hashlib.file_digest(stream, "sha256").hexdigest()
    dest = path.parent / "aligned" / path.name
    dest.parent.mkdir(exist_ok=True)
    complete = False
    if dest.exists():
        with np.load(dest, allow_pickle=False) as check:
            if any(not np.array_equal(check[k], v) for k, v in record.items()):
                raise ValueError("Stale sensor index")
            complete = {"visual", "saturated", "stereo_support"}.issubset(check.files)
            if not complete and set(check.files) != set(record):
                raise ValueError("Unexpected sensor fields")
    if not complete:
        with np.load(path, allow_pickle=False) as data:
            record.update(stereo_quality(data))
        tmp = dest.with_suffix(".building")
        with tmp.open("xb") as fp:
            np.savez_compressed(fp, **record)
        with np.load(tmp, allow_pickle=False) as saved:
            if any(not np.array_equal(saved[k], a) for k, a in record.items()):
                raise ValueError("Invalid joint index")
        tmp.replace(dest)
    with np.load(dest, allow_pickle=False) as check:
        if any(not np.array_equal(check[k], v) for k, v in record.items()):
            raise ValueError("Stale sensor index")
    print(path.stem, len(record["pair"]), "aligned windows",
          int((record["prism_bracket"][:, 0] >= 0).sum()), "prism references")


def laser_image(raw, width, height):
    """ETH3D laser maps have image names but contain little-endian float32 depth."""
    if len(raw) != width * height * 4:
        raise ValueError("Depth buffer size disagrees with calibration")
    depth = np.frombuffer(raw, dtype="<f4").reshape(height, width)
    # Sample identical pixel centres in both sensors. A block average could
    # smear a nearby branch onto a wall or create depth where there is none.
    selected = depth[2::4, 2::4].copy()
    selected[~np.isfinite(selected) | (selected <= 0)] = np.nan
    return selected


def laser(folder, scene):
    """Pair original DSLR photographs with registered laser depths, scene by scene."""
    import py7zr
    from PIL import Image

    photos, depths, calibration = {}, {}, {}
    origins = {}
    target = folder / (scene + ".npz")

    class Member(io.BytesIO):
        def __init__(self, filename):
            super().__init__()
            self.path = Path(filename)

        def size(self):
            return self.getbuffer().nbytes

        def close(self):
            if self.closed:
                return
            self.seek(0)
            name = self.path.name
            if name in ("cameras.txt", "images.txt"):
                calibration[name] = self.read().decode("utf8")
            elif "ground_truth_depth" in self.path.parts:
                if name not in photos or name in depths:
                    raise ValueError("Missing or ambiguous DSLR photograph")
                size = photos[name][1]
                depths[name] = laser_image(self.getbuffer(), *size)
            else:
                if name in photos:
                    raise ValueError("Duplicate DSLR photograph")
                with Image.open(self) as image:
                    rgb = np.asarray(image.convert("RGB"))[2::4, 2::4].copy()
                    photos[name] = (rgb, image.size)
            super().close()

    class Factory:
        def create(self, filename):
            return Member(filename)

    for kind in ("jpg", "depth"):
        path = folder / f"{scene}_dslr_{kind}.7z"
        with path.open("rb") as stream:
            origins[kind] = hashlib.file_digest(stream, "sha256").hexdigest()
    if target.exists():
        with np.load(target, allow_pickle=False) as prev:
            if json.loads(prev["sources"].item()) != origins:
                raise ValueError("Changed ETH3D scene")
            print(scene, "registered RGB/depth", len(prev["names"]))
            return
    for kind in ("jpg", "depth"):
        with py7zr.SevenZipFile(folder / f"{scene}_dslr_{kind}.7z") as z:
            entries = [f for f in z.list() if not f.is_directory and (
                f.filename.lower().endswith(".jpg") or f.filename.endswith(
                    ("/cameras.txt", "/images.txt")))]
            if any(f.uncompressed > 128 * 1024**2 for f in entries):
                raise ValueError("Oversized ETH3D member")
            z.extract(targets=[f.filename for f in entries], factory=Factory())
    names = sorted(depths)
    if not names or set(photos) != set(depths) or len(calibration) != 2:
        raise ValueError("Missing ETH3D photo, laser return or calibration")
    cameras = {line.split()[0]: line.split()[1:] for line in calibration["cameras.txt"].splitlines()
               if line.strip() and not line.startswith("#")}
    poses = {}
    for line in calibration["images.txt"].splitlines():
        parts = line.split()
        if len(parts) != 10 or not parts[-1].lower().endswith(".jpg"):
            continue
        name = Path(parts[-1]).name
        model, width, height, *params = cameras[parts[8]]
        pose = np.asarray(parts[1:8], dtype=float)
        if (name in poses or photos[name][1] != (int(width), int(height))
                or not np.isfinite(pose).all() or abs(np.linalg.norm(pose[:4])-1) > .0001):
            raise ValueError("Invalid camera registration")
        poses[name] = dict(model=model, parameters=list(map(float, params)),
                           size=photos[name][1], world_to_camera_qwxyz_xyz=pose.tolist())
    if set(poses) != set(names):
        raise ValueError("Incomplete pose table")
    valid = [int(np.isfinite(depths[n]).sum()) for n in names]
    if not min(valid):
        raise ValueError("No valid depth for a view")
    temp = target.with_suffix(".building")
    with temp.open("xb") as fp:
        np.savez_compressed(fp, rgb=np.stack([photos[n][0] for n in names]),
                            depth=np.stack([depths[n] for n in names]), names=names,
                            cameras=json.dumps(poses, allow_nan=False), stride=4, offset=2,
                            sources=json.dumps(origins))
    with np.load(temp, allow_pickle=False) as result:
        if int(np.isfinite(result["depth"]).sum()) != sum(valid):
            raise ValueError("Depth coverage changed during export")
    temp.rename(target)
    print(scene, len(names), "registered photos", sum(valid), "valid depth samples")


def forest_clip(path):
    """Read complete uncompressed ROS chunks selected from the CTU forest bag."""
    import cv2
    from rosbags.rosbag1.reader import Header, RecordType, read_bytes, read_uint32
    from rosbags.typesys import Stores, get_typestore

    catalog = json.loads((path.parent/"sources.json").read_bytes())
    meta = catalog[path.name]
    topics = {
        "/uav11/mavros/imu/data_raw": "imu",
        "/uav11/rgbd/color/camera_info": "calibration",
        "/uav11/rgbd/color/image_raw/compressed": "rgb",
        "/uav11/rgbd/aligned_depth_to_color/image_raw/compressedDepth": "depth",
        "/uav11/odometry/odom_rtk_int": "rtk",
    }
    store = get_typestore(Stores.ROS1_NOETIC)
    channels = {}
    directory = path.parent/"index.bin"
    with directory.open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != catalog[directory.name]["sha256"]:
            raise ValueError("Changed forest archive index")
        fp.seek(0)
        while True:
            connection = Header.read(fp)
            if connection.get_uint8("op") != RecordType.CONNECTION:
                break
            tag = topics.get(connection.get_string("topic"))
            spec = Header.read(fp)
            if tag:
                channels[connection.get_uint32("conn")] = (
                    tag, spec.get_string("type").replace("/", "/msg/"))
    rows = {k: [] for k in topics.values()}
    with path.open("rb") as fp:
        for offset in meta["chunk_offsets"]:
            fp.seek(offset)
            head = Header.read(fp, RecordType.CHUNK)
            size = read_uint32(fp)
            if (head.get_string("compression") != "none" or size != head.get_uint32("size")
                    or size > 16*1024**2):
                raise ValueError("Unexpected forest chunk")
            raw = io.BytesIO(read_bytes(fp, size))
            while raw.tell() < size:
                msg = Header.read(raw)
                packet = read_bytes(raw, read_uint32(raw))
                if msg.get_uint8("op") != RecordType.MSGDATA:
                    continue
                channel = channels.get(msg.get_uint32("conn"))
                if not channel:
                    continue
                name, datatype = channel
                m = store.deserialize_ros1(packet, datatype)
                t = m.header.stamp.sec*10**9 + m.header.stamp.nanosec
                if name == "imu":
                    a, b = m.angular_velocity, m.linear_acceleration
                    value = [a.x, a.y, a.z, b.x, b.y, b.z]
                elif name == "calibration":
                    if (m.width, m.height) != (1280, 720):
                        raise ValueError("Unexpected forest camera")
                    value = np.r_[m.K, m.D]
                elif name == "rtk":
                    p = m.pose.pose.position
                    value = [p.x, p.y, p.z]
                elif name == "rgb":
                    frame = cv2.imdecode(m.data, cv2.IMREAD_COLOR)
                    if frame is None or frame.shape != (720, 1280, 3):
                        raise ValueError("Invalid forest color stream")
                    value = frame[2::4, 2::4, ::-1].copy()
                else:
                    if not m.format.startswith("16UC1; compressedDepth png"):
                        raise ValueError("Unsupported forest depth encoding")
                    frame = cv2.imdecode(m.data[12:], cv2.IMREAD_UNCHANGED)
                    if frame is None or frame.shape != (720, 1280) or frame.dtype != np.uint16:
                        raise ValueError("Invalid forest depth stream")
                    value = frame[2::4, 2::4].copy()
                rows[name].append((t, value))
    out = {}
    for tag, data in rows.items():
        if not data and tag == "rtk":
            out["rtk_ns"], out["rtk"] = np.empty(0, np.int64), np.empty((0, 3))
            continue
        if not data:
            raise ValueError(f"Missing forest channel {tag}")
        stamps, values = zip(*data, strict=True)
        if not np.isfinite(values).all() or (np.diff(stamps) <= 0).any():
            raise ValueError(f"Invalid forest measurements: {tag}")
        out[tag+"_ns"], out[tag] = np.array(stamps), np.array(values)
    # Color and aligned depth share a camera clock. Exact pairs only.
    _, rgb, depth = np.intersect1d(out["rgb_ns"], out["depth_ns"], return_indices=True)
    times = out["rgb_ns"][rgb]
    keep = (times >= out["imu_ns"][0]) & (times <= out["imu_ns"][-1])
    if not keep.any():
        raise ValueError("Missing synchronized forest frames")
    out["rgb_depth"] = np.column_stack((rgb[keep], depth[keep]))
    out["depth_raw"] = out.pop("depth")
    out["stride"], out["offset"] = 4, 2
    out["directory"] = catalog[directory.name]["sha256"]
    return out


def prepare(source, workers=1):
    if source.is_dir():
        return objects(source, workers)
    if source.name == "prism.npz":
        return prism(source)
    with source.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    clip = source.suffix == ".bin" and source.parent.name == "forest"
    if clip:
        manifest = json.loads((source.parent/"sources.json").read_bytes())
        if manifest[source.name]["sha256"] != digest or source.name == "index.bin":
            raise ValueError("Invalid flight sample")
    target = source.with_suffix("").with_suffix(".npz")
    if target.exists():
        with np.load(target, allow_pickle=False) as data:
            if data["source"] != digest:
                raise ValueError("Input changed")
            for key in data.files:
                _ = data[key]
            ready = (source.suffix != ".zip" or "reference_bias" in data.files or
                     ("horizontal_cm" in data.files and "mono_pair" in data.files) or
                     ("sensor" in data.files and data["sensor"] == "snapdragon"))
        if ready:
            print(target.name, "verified")
            return
    if clip:
        items = forest_clip(source)
    elif source.suffix == ".tgz":
        items = tum(source)
    elif source.suffix == ".zip":
        with flight_zip(source) as archive:
            name = f"{source.stem}/{source.stem}.bag"
            if name in archive.namelist():
                items = calibration(archive, source.stem)
                if archive.getinfo(name).file_size > 32 * 1024**3:
                    raise ValueError("Oversized flight record")
                # ROS indexes require random access. Never persist a second raw copy.
                with tempfile.TemporaryDirectory(dir=source.parent) as scratch:
                    bag = Path(scratch) / "flight.bag"
                    with archive.open(name) as src, bag.open("xb") as dst:
                        shutil.copyfileobj(src, dst, 1024**2)
                    items.update(aerial(bag))
            else:
                racing_log = "left_images.txt" in archive.namelist()
                items = racing(archive) if racing_log else euroc(source)
    elif source.name in SCULPTURES:
        items = mesh(source)
    else:
        raise ValueError("Unsupported archive")
    if "quaternion_xyzw" in items:
        norm = np.linalg.norm(items["quaternion_xyzw"], axis=1)
        if np.max(abs(norm - 1)) > .01:
            raise ValueError("Non-unit rotation")
    tmp = target.with_suffix(".building")
    with tmp.open("wb") as f:
        np.savez_compressed(f, source=digest, **items)
    with np.load(tmp, allow_pickle=False) as result:
        for key, value in items.items():
            if not np.array_equal(value, result[key]):
                raise ValueError("Failed to verify sensor record")
    tmp.replace(target)
    print(source.name, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="+")
    parser.add_argument("--workers", type=int, default=1, help="Parallel object decoders")
    args = parser.parse_args()
    for archive in args.archive:
        prepare(archive, args.workers)
