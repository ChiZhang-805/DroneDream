"""Learn a local stereo correspondence filter from calibrated flights.

Use records.py first. Fit uses the images and gyroscope only. The reference
camera transform is reserved for labelling, never an input to the predictor.
This research model cannot supply flight-control or global position fixes.
"""

import argparse
import hashlib
import inspect
import json
import zipfile
from functools import lru_cache
from pathlib import Path

import numpy as np


class NoBaseline(ValueError):
    """The recording has no frame pair with measurable camera translation."""


def camera(path, source):
    """Bind each FPV recording to the correct venue, mount and Kalibr clock."""
    import yaml

    index = json.loads((path.parent / "sources.json").read_bytes())
    record = index[path.with_suffix(".zip").name]
    name = record["calibration"]
    if name != Path(name).name or not name.endswith(".zip") or record["sha256"] != source:
        raise ValueError("Invalid recording binding")
    archive = path.with_name(name)
    meta = index[name]
    rig = meta["url"].split("/")[-1].removesuffix("_calib_snapdragon.zip")
    if (rig not in ("outdoor_forward", "outdoor_45", "indoor_forward", "indoor_45")
            or not record["url"].split("/")[-1].startswith(rig + "_")
            or hashlib.sha256(archive.read_bytes()).hexdigest() != meta["sha256"]):
        raise ValueError("Incorrect FPV calibration")
    with zipfile.ZipFile(archive) as z:
        member, = [x for x in z.infolist() if x.filename.startswith(
            rig + "_calib_snapdragon/camchain-imucam-") and x.filename.endswith(".yaml")]
        if member.file_size > 65536:
            raise ValueError("Oversized calibration")
        info = yaml.safe_load(z.read(member))
    cams = [info["cam0"], info["cam1"]]
    k, d, mount = [], [], []
    for view in cams:
        if (view["resolution"] != [640, 480] or view["camera_model"] != "pinhole"
                or view["distortion_model"] != "equidistant"):
            raise ValueError("Unexpected FPV optics")
        fx, fy, cx, cy = view["intrinsics"]
        k.append([[fx, 0, cx], [0, fy, cy], [0, 0, 1]])
        d.append(view["distortion_coeffs"])
        mount.append(np.linalg.inv(view["T_cam_imu"]))
    shift = cams[0]["timeshift_cam_imu"]
    if not (abs(shift) < .04 and abs(shift - cams[1]["timeshift_cam_imu"]) < .00025
            and np.allclose(cams[1]["T_cn_cnm1"], np.linalg.inv(mount[1]) @ mount[0])):
        raise ValueError("Inconsistent camera clocks or extrinsics")
    return np.asarray(k), np.asarray(d), mount, round(shift * 1e9)


def windows(ticks, adjacent=False):
    """Keep consecutive-frame tracking distinct from a 100 ms revisit."""
    gaps = np.diff(ticks)
    if not len(gaps) or (gaps <= 0).any():
        raise ValueError("Non-monotonic frames")
    period = np.median(gaps)
    stride = int(round(100_000_000 / period))
    if stride not in (2, 3):
        raise ValueError("Unsupported camera rate")
    if adjacent:
        for i, dt in enumerate(gaps):
            if .8 * period <= dt <= 1.2 * period:
                yield i, i+1
        return
    for i in range(len(ticks) - stride):
        j = i + stride
        if 80_000_000 <= ticks[j] - ticks[i] <= 120_000_000 and max(gaps[i:j]) < 70_000_000:
            yield i, j


def consensus(xyz, next_xy, focal):
    """Estimate common translation after gyro rotation using only observed rays.

    Each match yields tx - u*tz and ty - v*tz constraints. Reweight in pixels
    so distant features and large outliers cannot dominate the estimate.
    """
    count = len(xyz)
    absent = np.full((count, 3), (3., 3., 0.))
    if count < 8:
        return absent
    a = np.empty((count, 2, 3))
    a[:, :, :2] = np.eye(2)
    a[:, :, 2] = -next_xy
    b = next_xy * xyz[:, 2:] - xyz[:, :2]
    scale = focal / xyz[:, 2:].clip(.1)
    error = np.zeros(count)
    for _ in range(6):
        w = scale / np.sqrt(1 + error[:, None]**2)
        design = (a * w[:, :, None]).reshape(-1, 3)
        solution, _, rank, singular = np.linalg.lstsq(design, (b * w).ravel(), rcond=None)
        if rank < 3 or singular[0] > singular[-1] * 100:
            return absent
        scale = focal / (xyz[:, 2:] + solution[2]).clip(.1)
        error = np.linalg.norm((a @ solution - b) * scale, axis=1)
    return np.column_stack([error, np.full(count, np.median(error)),
                            np.full(count, np.linalg.norm(solution))])


def tracks(path, adjacent=False):
    with np.load(path, allow_pickle=False) as data:
        if "sensor" in data and data["sensor"].item() == "snapdragon":
            with path.with_suffix(".zip").open("rb") as raw:
                if hashlib.file_digest(raw, "sha256").hexdigest() != data["source"].item():
                    raise ValueError("FPV source changed")
                with zipfile.ZipFile(raw) as archive:
                    return extract(path, data, archive, adjacent)
        return extract(path, data, adjacent=adjacent)


def extract(path, data, archive=None, adjacent=False):
    import cv2
    from scipy.spatial.transform import Rotation, Slerp

    cv2.setNumThreads(2)
    source = data["source"].item()
    fisheye = archive is not None
    factor = 4 if fisheye else 1
    if fisheye:
        k, d, (left, right), shift = camera(path, source)
        indices = []
        for side in ("left", "right"):
            rows = archive.read(side + "_images.txt").decode("ascii").splitlines()
            indices.append({round(float(r[1])*1e9): r[2] for line in rows
                            if line and not line.startswith("#") for r in [line.split()]})
        size = 640, 480
    else:
        k, d = data["intrinsics"], data["distortion"]
        left, right = data["body_from_camera"]
        shift = 0
        stereo = data["stereo"]
        size = stereo.shape[-1], stereo.shape[-2]
    imu, rates = data["imu_ns"], data["gyro_accel"][:, :3]
    points, xyzw = data["position"], data["quaternion_xyzw"]
    reference = data["pose_ns"]
    ticks = data["time_ns"] + shift
    valid = ((ticks >= max(reference[0], imu[0])) & (ticks <= min(reference[-1], imu[-1])))
    ticks = ticks[valid]
    if not fisheye:
        stereo = stereo[valid]
    if len(ticks) < 3 or (np.diff(imu) <= 0).any() or (np.diff(reference) <= 0).any():
        raise ValueError("Unsynchronised sensors")
    relative = np.linalg.inv(right) @ left
    optics = cv2.fisheye if fisheye else cv2
    options = {"flags": cv2.CALIB_ZERO_DISPARITY} if fisheye else {"alpha": 0}
    left_rot, right_rot, left_proj, right_proj, *_ = optics.stereoRectify(
        k[0], d[0], k[1], d[1], size, relative[:3, :3].copy(),
        relative[:3, 3:].copy(), **options,
    )
    maps = [optics.initUndistortRectifyMap(k[i], d[i], r, p, size, cv2.CV_32FC1)
            for i, (r, p) in enumerate(((left_rot, left_proj), (right_rot, right_proj)))]
    # Preserve the original resolution for the short-baseline FPV rig.
    @lru_cache(maxsize=10)
    def frame(t, eye):
        if archive is not None:
            key = indices[eye][int(ticks[t]) - shift]
            if archive.getinfo(key).file_size > 2*1024**2:
                raise ValueError("Oversized camera frame")
            raw = np.frombuffer(archive.read(key), np.uint8)
            image = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
            if image is None or image.shape != (480, 640) or image.dtype != np.uint8:
                raise ValueError("Invalid camera frame")
        else:
            image = stereo[t, eye]
        return cv2.remap(image, *maps[eye], cv2.INTER_LINEAR)

    focal, baseline = left_proj[0, 0], -right_proj[0, 3] / right_proj[0, 0]
    if not .02 < baseline < .5 or focal <= 0:
        raise ValueError("Expected horizontal metric stereo calibration")
    # Transform body poses to the rectified left optical frame.
    time = (reference - reference[0]) * 1e-9
    query = (ticks - reference[0]) * 1e-9
    body = Slerp(time, Rotation.from_quat(xyzw))(query).as_matrix()
    points = np.stack([np.interp(query, time, x) for x in points.T], 1)
    mount = left[:3, :3] @ left_rot.T
    poses = body @ mount
    origins = points + body @ left[:3, 3]
    rotation = np.cumsum((rates[:-1] + rates[1:]) * .5 * np.diff(imu)[:, None] * 1e-9, 0)
    rotation = np.vstack([np.zeros(3), rotation])
    times = (imu - imu[0]) * 1e-9
    gyro = np.stack([np.interp((ticks - imu[0]) * 1e-9, times, c) for c in rotation.T], 1)
    samples = []
    baselines = 0
    gaps = imu[1:][np.diff(imu) > 20_000_000]
    for i, j in windows(ticks, adjacent):
        if np.any((gaps > ticks[i]) & (gaps <= ticks[j])):
            continue
        # Reject near-stationary labels: even a bad depth explains pure rotation.
        if np.linalg.norm(origins[j] - origins[i]) < .06:
            continue
        baselines += 1
        a, b, c = frame(i, 0), frame(i, 1), frame(j, 0)
        u = cv2.goodFeaturesToTrack(a, 180 if fisheye else 96, .012, 14 if fisheye else 6,
                                    blockSize=5)
        if u is None:
            continue
        u = u.reshape(-1, 2)

        def follow(a, image, u):
            opts = (dict(winSize=(25, 25), maxLevel=3) if fisheye
                    else dict(winSize=(13, 13), maxLevel=2))
            v, ok, e = cv2.calcOpticalFlowPyrLK(a, image, u, None, **opts)
            back, good, _ = cv2.calcOpticalFlowPyrLK(image, a, v, None, **opts)
            valid = ok[:, 0].astype(bool) & good[:, 0].astype(bool)
            valid &= ((v >= 3) & (v < np.asarray(size) - 3)).all(1)
            # OpenCV leaves the error undefined when the track failed.
            return v, valid, np.where(valid, e[:, 0], 0), np.linalg.norm(back - u, axis=1)

        v, stereo_ok, photo, cycle = follow(a, b, u)
        w, motion_ok, change, drift = follow(a, c, u)
        disparity = u[:, 0] - v[:, 0]
        height = np.abs(u[:, 1] - v[:, 1])
        keep = (stereo_ok & motion_ok & (disparity > .45 * factor)
                & (disparity < 32 * factor) & (height < 3 * factor))
        if not keep.any():
            continue
        x = np.column_stack([photo / 24, cycle, height, disparity / 10, change / 24,
                             drift, np.linalg.norm(w - u, axis=1) / 24,
                             np.full(len(u), np.linalg.norm(gyro[j] - gyro[i]) * 6)])
        z = focal * baseline / disparity[keep]
        xyz = np.column_stack([(u[keep] - left_proj[:2, 2]) * z[:, None] / focal, z])
        turn = mount.T @ Rotation.from_rotvec(gyro[j] - gyro[i]).as_matrix() @ mount
        target = (w[keep] - left_proj[:2, 2]) / focal
        rotated = xyz @ turn
        flow = np.linalg.norm(rotated[:, :2] / rotated[:, 2:].clip(.1) - target, axis=1)
        support = consensus(rotated, target, focal)
        x[:, [1, 2, 3, 5, 6]] /= factor
        support[:, :2] /= factor
        x = np.column_stack([x[keep], support, flow * focal / disparity[keep],
                             np.full(len(z), baseline * focal / (10 * factor))]).clip(0, 3)
        # The reference pose is used only to form the target.
        future = (xyz @ poses[i].T + origins[i] - origins[j]) @ poses[j]
        prediction = future[:, :2] * focal / future[:, 2:].clip(.01) + left_proj[:2, 2]
        error = np.linalg.norm(prediction - w[keep], axis=1)
        y = (future[:, 2] > .01) & (error <= 1.25 * factor)
        samples.append(np.column_stack([x, y]))
    if not baselines:
        raise NoBaseline(f"No 6 cm baseline in {path.name}")
    if not samples:
        raise ValueError(f"No observable tracks in {path.name}")
    rows = np.concatenate(samples).astype(np.float32)
    if not np.isfinite(rows).all():
        raise ValueError("Nonfinite measurement")
    print(path.stem, len(rows), "tracks", round(float(rows[:, -1].mean()), 4), flush=True)
    frame.cache_clear()
    return source, rows


def split(record):
    """Keep whole locations outside optimisation, independent of local filenames."""
    member = record.get("member")
    if member:
        if member.startswith("V2_"):
            return "studio"
        if member.startswith(("V1_", "MH_")):
            return "validation" if member == "V1_02_medium.zip" else "fit"
    name = record["url"].split("/")[-1]
    if name.startswith("outdoor_"):
        return "outdoor"
    if name.startswith("indoor_"):
        return "validation" if name.startswith(("indoor_forward_10_", "indoor_45_14_")) else "fit"
    raise ValueError("Unknown stereo rig")


def features(path, record, cache=None, adjacent=False):
    if cache is None:
        return tracks(path, adjacent)
    if adjacent:
        cache = cache / "adjacent"
    cache.mkdir(exist_ok=True, parents=True)
    target = cache / path.name
    if target.resolve() == path.resolve():
        raise ValueError("Cache must be separate from the sensor records")
    # An edit to the learner or the model reader must not invalidate hours
    # of camera decoding. Bind only the measurement functions and inputs.
    stamp = hashlib.sha256()
    for fn in (camera, windows, consensus, tracks, extract):
        stamp.update(inspect.getsource(fn).encode())
    stamp.update(b"adjacent" if adjacent else b"revisit")
    with path.open("rb") as f:
        stamp.update(hashlib.file_digest(f, "sha256").digest())
    if record.get("calibration"):
        stamp.update(path.with_name(record["calibration"]).read_bytes())
    if target.exists():
        with np.load(target, allow_pickle=False) as prior:
            if prior["stamp"].item() == stamp.hexdigest():
                rows = prior["rows"]
                if (rows.ndim == 2 and rows.shape[1] == 14 and np.isfinite(rows).all()
                        and np.isin(rows[:, -1], (0, 1)).all()):
                    return prior["source"].item(), rows
    source, rows = tracks(path, adjacent)
    tmp = target.with_suffix(".building")
    with tmp.open("xb") as f:
        np.savez(f, rows=rows, source=source, stamp=stamp.hexdigest())
    tmp.replace(target)
    return source, rows


def contrast(x):
    """Expand near-zero reprojection and optical-flow residuals consistently."""
    return np.log1p(16 * x) * (3 / np.log(49.0))


def confidence(model, inputs, *, adjacent):
    """Run exported weights locally. Only the thirteen measured features are inputs."""
    interval = "adjacent" if adjacent else "revisit"
    if model.get("interval", "revisit") != interval or model.get("use") != "local research":
        raise ValueError("Wrong correspondence model for this time interval")
    x = np.asarray(inputs, dtype=np.float32)
    if (x.ndim != 2 or x.shape[1] != 13 or not np.isfinite(x).all()
            or (x < 0).any() or (x > 3).any()):
        raise ValueError("Expected calibrated stereo features without reference labels")
    if model.get("features") == "contrast":
        x = contrast(x).astype(np.float32)
    elif model.get("features") is not None:
        raise ValueError("Unknown stereo feature transform")
    for layer, shape in zip(model["layers"], ((32, 14), (16, 33), (1, 17)), strict=True):
        w = np.asarray(layer)
        if (w.shape != shape or w.dtype.kind != "i" or (w < -2**31).any() or (w >= 2**31).any()):
            raise ValueError("Invalid correspondence weights")
        w = w.astype(np.float32) / 4096
        x = x @ w[:, :-1].T + w[:, -1]
        if shape[0] > 1:
            x = np.tanh(x)
    return 1 / (1 + np.exp(-np.clip(x[:, 0], -50, 50)))


def evaluate(root, path, cache, adjacent):
    """Replay measured matches in held-out locations, with no Torch dependency."""
    if path.stat().st_size > 256 * 1024:
        raise ValueError("Unexpected correspondence model size")
    model = json.loads(path.read_bytes())
    index = json.loads((root / "sources.json").read_bytes())
    seen = set()
    totals = {}
    for name, meta in sorted(index.items()):
        if not name.endswith(".zip") or not meta.get("derived"):
            continue
        location = split(meta)
        if location not in ("studio", "outdoor"):
            continue
        recording = (root / name).with_suffix(".npz")
        if recording.parent != root or recording.name != meta["derived"]:
            raise ValueError("Incorrect reference filename")
        if meta.get("calibration"):
            camera(recording, meta["sha256"])
        try:
            key, rows = features(recording, meta, cache, adjacent)
        except NoBaseline:
            if adjacent:
                print(recording.stem, "no adjacent baseline")
                continue
            raise
        if key in seen or key != meta["sha256"]:
            raise ValueError("Duplicate or mislabeled flight")
        seen.add(key)
        accepted = confidence(model, rows[:, :-1], adjacent=adjacent) >= .85
        count = int(accepted.sum())
        hits = int(rows[accepted, -1].sum())
        print(recording.stem, hits, "correct of", count, "retained from", len(rows), flush=True)
        totals.setdefault(location, np.zeros(3, dtype=np.int64))
        totals[location] += [hits, count, len(rows)]
    if set(totals) != {"studio", "outdoor"}:
        raise ValueError("Missing held-out location")
    for location, (hits, count, total) in sorted(totals.items()):
        print(location, "retained", count/total, "precision", hits/count if count else "undefined")


def train(root, output, cache=None, adjacent=False, *, balanced=False, steps=16384):
    import torch
    from guidance import quantize
    from torch import nn

    if output.exists():
        raise FileExistsError(output)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    groups = {"fit": [], "validation": [], "studio": [], "outdoor": []}
    seen, training = set(), []
    index = json.loads((root / "sources.json").read_bytes())
    for path in sorted(root.glob("*.npz")):
        with np.load(path, allow_pickle=False) as data:
            if "stereo" not in data.files:
                continue
        record = index[path.with_suffix(".zip").name]
        group = split(record)
        if record.get("calibration"):
            camera(path, record["sha256"])
        try:
            key, rows = features(path, record, cache, adjacent)
        except NoBaseline as error:
            if not adjacent:
                raise
            print("Excluded from adjacent tracking:", error)
            continue
        if key in seen or key != record["sha256"]:
            raise ValueError("Duplicate or mislabeled flight")
        seen.add(key)
        if group in ("fit", "validation"):
            training.append(key)
        groups[group].append(rows)
    if not all(groups.values()):
        raise ValueError("Need separate flights and both held-out venues")
    pools = {}
    for k, observations in groups.items():
        raw = np.concatenate(observations)
        if balanced:
            raw[:, :-1] = contrast(raw[:, :-1])
        pools[k] = torch.as_tensor(raw, device=device)
    print("Measured matches", {k: len(v) for k, v in pools.items()})
    fit, val = pools["fit"], pools["validation"]
    torch.manual_seed(703)
    model = nn.Sequential(nn.Linear(fit.size(1)-1, 32), nn.Tanh(), nn.Linear(32, 16), nn.Tanh(),
                          nn.Linear(16, 1)).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=.002)
    if balanced:
        # Equal probability per recording. A long, easy sequence must not
        # overwhelm shorter flights with high angular velocity.
        lengths = torch.tensor([len(rows) for rows in groups["fit"]], device=device)
        offsets = lengths.cumsum(0) - lengths
        schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.0001)
    best, chosen = float("inf"), None
    for step in range(steps):
        if balanced:
            which = torch.randint(len(lengths), (1024,), device=device)
            batch = fit[offsets[which] + (torch.rand(1024, device=device) * lengths[which]).long()]
        else:
            batch = fit[torch.randint(len(fit), (1024,), device=device)]
        error = nn.functional.binary_cross_entropy_with_logits(
            model(batch[:, :-1]), batch[:, -1:])
        opt.zero_grad(set_to_none=True)
        error.backward()
        opt.step()
        if balanced:
            schedule.step()
        if step % 256 == 255 or step + 1 == steps:
            with torch.no_grad():
                errors = (model(val[:, :-1]).sigmoid() - val[:, -1:]).square()
                if balanced:
                    parts = errors.split([len(rows) for rows in groups["validation"]])
                    score = torch.stack([part.mean() for part in parts]).mean().item()
                else:
                    score = errors.mean().item()
                if score < best:
                    best = score
                    chosen = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    if chosen is None:
        raise ValueError("Invalid training")
    model.load_state_dict(chosen)
    weights = quantize(model)
    with torch.no_grad():
        for name in ("studio", "outdoor"):
            test = pools[name]
            p = model(test[:, :-1]).sigmoid()[:, 0]
            y = test[:, -1]
            prior = y.var(unbiased=False).item()
            brier = (y - p).square().mean().item()
            accepted = p >= .85
            print(device, "adjacent" if adjacent else "revisit", name, "Brier vs constant",
                  brier, prior, "retained", int(accepted.sum()), "of", len(y),
                  "precision", float(y[accepted].mean()))
            if not brier < prior or not accepted.any() or not y[accepted].mean() > y.mean():
                raise ValueError("Unreliable matches on held-out scene")
    payload = dict(
        layers=weights, interval="adjacent" if adjacent else "revisit",
        training_digest=hashlib.sha256("".join(sorted(training)).encode()).hexdigest(),
        use="local research",
    )
    if balanced:
        payload["features"] = "contrast"
    payload["steps"] = steps
    with output.open("x", encoding="utf8") as f:
        json.dump(payload, f, separators=(",", ":"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--evaluate", action="store_true",
                        help="Read the exported model and evaluate only held-out locations")
    parser.add_argument("--adjacent", action="store_true",
                        help="Train frame-to-frame correspondence separately from 100 ms matches")
    parser.add_argument("--balanced", action="store_true", help="Give each flight equal weight")
    parser.add_argument("--steps", type=int, default=16384)
    args = parser.parse_args()
    if not 1 <= args.steps <= 1000000 or (args.evaluate and args.balanced):
        parser.error("Use 1 to 1000000 steps. Evaluation reads the stored feature transform.")
    if args.evaluate:
        evaluate(args.root, args.output, args.cache, args.adjacent)
    else:
        train(args.root, args.output, args.cache, args.adjacent,
              balanced=args.balanced, steps=args.steps)
