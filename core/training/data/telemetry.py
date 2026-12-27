"""Site-separated outdoor telemetry. Estimates and payloads are not reference poses."""

import csv
import hashlib
import json
import zipfile
from datetime import datetime
from decimal import Decimal

import numpy as np


def series(ns, position, max_gap, **signals):
    """No windows across a dropout, position jump or backwards clock."""
    ns = np.asarray(ns, dtype=np.int64)
    position = np.asarray(position, dtype=np.float64)
    if (len(ns) < 2 or position.shape not in {(len(ns), 3), (len(ns), 1)}
            or not np.isfinite(position).all() or ns[0] <= 0 or (np.diff(ns) <= 0).any()):
        raise ValueError("Invalid flight trajectory or clock")
    dt = np.diff(ns) * 1e-9
    jumps = np.linalg.norm(np.diff(position, axis=0), axis=1) > 45 * dt + 2
    segment = np.r_[0, np.cumsum((dt > max_gap) | jumps)]
    data = dict(time_ns=ns, position_m=(position-position[0]).astype("f4"),
                segment=segment, origin_m=position[0])
    for name, values in signals.items():
        if len(values) != len(ns):
            raise ValueError("Misaligned sensor stream")
        values = np.asarray(values, dtype="f4")
        valid = np.isfinite(values)
        data[name] = np.where(valid, values, 0)
        data[name+"_valid"] = valid
    return data


def farm(path):
    """Norway. The authors interpolated relative height onto the payload clock."""
    from pyproj import Transformer

    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    ns = np.array([row["Time Stamp"] for row in rows], dtype="datetime64[ns]").astype("i8")
    keys = ("Longitude", "Latitude", "OSD.height [m]", "CH4 (ppm)", "H2O (ppm)",
            "P (mbars)", "T (degC)")
    raw = np.array([[float(row[k]) for k in keys] for row in rows])
    if not np.isfinite(raw).all() or (np.abs(raw[:, :2]) > [180, 90]).any():
        raise ValueError("Invalid farm payload")
    east, north = Transformer.from_crs(4326, 32633, always_xy=True).transform(*raw[:, :2].T)
    return series(ns, np.column_stack((east, north, raw[:, 2])), 1.6,
                  payload=raw[:, 3:]) | dict(
        frame="UTM 33N, height relative to home", clock="UTC",
        payload_columns=["CH4 ppm", "H2O ppm", "inlet mbar", "inlet degC"],
    )


def valley(path):
    """Keep the Mini's measured vertical profiles separate from the Mavic GPS tracks."""
    if path.suffix == ".nc":
        import h5py

        with h5py.File(path, "r") as h:
            sizes, ids = h["row_size"][:], h["flight_id"][:]
            if (len(ids) != 50 or len(set(ids)) != len(ids) or (sizes < 1).any()
                    or sizes.sum() != len(h["time"])
                    or not h["time"].attrs["units"].startswith(b"days since 1970-01-01")
                    or h["h"].attrs["units"] != b"m"):
                raise ValueError("Invalid ragged profile array or units")
            flight = np.repeat(ids, sizes)
            seconds = np.rint(h["time"][:] * 86400).astype("i8")
            position = h["h"][:].reshape(-1, 1)
            weather = np.stack([h[k][:] for k in ("p", "T", "rh")], axis=1)
            frame = "hypsometric height AGL only"
    else:
        from pyproj import Transformer

        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            columns = [x.removeprefix("XQ-iMet-XQ ") for x in next(reader)]
            if columns[4:10] != ["Date", "Time", "Longitude", "Latitude", "Altitude", "Sat Count"]:
                raise ValueError("Unrecognized iMet record")
            rows = [row for row in reader if row and int(row[9]) > 4]
        # The release filename disagrees with the year in the measurements.
        seconds = np.array([datetime.strptime(r[4]+" "+r[5], "%m/%d/%y %H:%M:%S")
                            for r in rows], dtype="datetime64[s]").astype("i8")
        raw = np.array([[float(r[i]) for i in (6, 7, 8, 0, 1, 2)] for r in rows])
        east, north = Transformer.from_crs(4326, 32632, always_xy=True).transform(*raw[:, :2].T)
        position = np.column_stack((east, north, raw[:, 2]))
        weather = raw[:, 3:]
        frame = "UTM 32N, GPS altitude"
        # These are contiguous logger blocks, not publisher-confirmed flights.
        flight = np.r_[0, np.cumsum(np.diff(seconds) > 10)]
    if (np.diff(seconds) < 0).any() or (np.diff(seconds)[np.diff(flight) != 0] <= 0).any():
        raise ValueError("Reversed or overlapping valley logs")
    # One timestamp has second precision. Never invent sub-second sample times.
    keep = np.r_[np.diff(seconds) > 0, True]
    data = series(seconds[keep]*10**9, position[keep], 1.5, weather=weather[keep])
    data["segment"] += np.r_[0, np.cumsum(np.diff(flight[keep]) != 0)]
    data.update(record=flight[keep], frame=frame, clock="UTC",
                weather_columns=["hPa", "degC", "RH percent"])
    if path.suffix == ".nc":
        data["flight_id"] = flight[keep]
    return data


def measurements(stream, fields):
    """Merge complementary columns reported on the same GNSS tick."""
    table = np.genfromtxt(stream, names=True)
    table = table[(table["tsec"] > 0) & (table["gnss"] >= 3)]
    if not len(table) or (np.diff(table["tsec"]) < 0).any():
        raise ValueError("Missing or reversed sounding clock")
    ticks, inverse = np.unique(table["tsec"], return_inverse=True)
    out = np.full((len(ticks), len(fields)), np.nan)
    for column, key in enumerate(fields):
        values = table[key]
        valid = np.isfinite(values) & (values != -9999)
        last = np.full(len(ticks), -1)
        np.maximum.at(last, inverse[valid], np.flatnonzero(valid))
        mask = last >= 0
        out[mask, column] = values[last[mask]]
    if not np.isfinite(out[:, :3]).all():
        raise ValueError("Missing GNSS fix")
    return np.rint(ticks * 1000).astype("i8") * 1_000_000, out


def alpine(archive, member):
    """Take complete soundings once. The p1/p2 tables overlap those records."""
    coords = ("utme", "utmn", "height")
    with archive.open(member) as fp:
        ns, obs = measurements(fp, (*coords, "pres", "temodtemp", "shttemp", "shtrhum"))
    imu = np.full((len(ns), 6), np.nan)
    error = np.full(len(ns), np.nan)
    flight = member.replace("_pprz.tab", "_p2_fr.tab")
    if flight in archive.namelist():
        with archive.open(flight) as fp:
            channels = (*coords, "imup", "imuq", "imur", "accx", "accy", "accz")
            ticks, samples = measurements(fp, channels)
        _, a, b = np.intersect1d(ns, ticks, return_indices=True)
        if len(b) != len(ticks):
            raise ValueError("Unmatched recorder clock")
        error[a] = np.linalg.norm(obs[a, :3]-samples[b, :3], axis=1)
        if np.max(error[a]) > 1:
            raise ValueError("Recorder and meteorological tracks disagree")
        imu[a] = samples[b, 3:]
    return series(ns, obs[:, :3], .4, weather=obs[:, 3:], gyro_accel=imu,
                  recorder_error_m=error) | dict(
        frame="Kanderfirn UTM, MSL", clock="publisher tsec",
        weather_columns=["Pa", "TEMOD degC", "SHT degC", "SHT RH"],
    )


def scan(msg):
    """Nearest return in each azimuth/ring bin. Zero means missing, never free."""
    layout = {f.name: (f.offset, f.datatype) for f in msg.fields}
    if (msg.is_bigendian or msg.height != 1 or msg.point_step != 32
            or not 0 < msg.width <= 200000 or len(msg.data) < msg.width * 32
            or any(layout.get(k) != (4*i, 7) for i, k in enumerate("xyz"))
            or layout.get("ring") != (20, 4) or layout.get("time") != (24, 7)):
        raise ValueError("Unexpected LS LiDAR point layout")
    xyz = np.ndarray((msg.width, 3), "<f4", msg.data, strides=(32, 4))
    ring = np.ndarray((msg.width,), "<u2", msg.data, strides=(32,), offset=20)
    offsets = np.ndarray((msg.width,), "<f4", msg.data, strides=(32,), offset=24)
    if not np.isfinite(offsets).all() or offsets.min() < 0 or not .05 <= offsets.max() <= .15:
        return None
    r = np.linalg.norm(xyz, axis=1)
    good = (r >= .1) & (r < 200) & (ring < 16)
    if not good.any():
        return None
    x, y, _ = xyz[good].T
    az = np.rint(np.arctan2(y, x) * (512/np.pi)).astype(int) % 1024
    grid = np.full((16, 1024), 65535, dtype="u2")
    np.minimum.at(grid, (ring[good], az), np.rint(100*r[good]).astype("u2"))
    grid[grid == 65535] = 0
    return grid, int(np.ceil(float(offsets.max()) * 1e9))


def vectors(message):
    a, b = message.angular_velocity, message.linear_acceleration
    return [a.x, a.y, a.z, b.x, b.y, b.z]


def forest(messages):
    """Align by sensor stamp only. Retain native-rate IMU and past-only indices."""
    keys = ("lidar", "pose", "imu", "pressure", "fix", "range")
    streams = {key: {} for key in keys}
    frames = {}
    duplicates = 0
    for key, msg in messages:
        stamp = msg.header.stamp
        t = stamp.sec*10**9 + stamp.nanosec
        if t <= 0:
            continue
        if frames.setdefault(key, msg.header.frame_id) != msg.header.frame_id:
            raise ValueError("Frame changed during flight")
        if key == "lidar":
            result = scan(msg)
            if result is None:
                continue
            value, duration = result
            # A packet spans about 100 ms. Its first return cannot stand for
            # a ready scan, even when the pose stream already has a match.
            t += duration
        elif key == "pose":
            p = msg.pose.position
            q = msg.pose.orientation
            value = [p.x, p.y, p.z, q.x, q.y, q.z, q.w]
            if abs(np.linalg.norm(value[3:])-1) > .01:
                continue
        elif key == "imu":
            value = vectors(msg)
        elif key == "pressure":
            value = [msg.fluid_pressure]
        elif key == "fix":
            if msg.status.status < 0 or abs(msg.latitude) > 90 or abs(msg.longitude) > 180:
                continue
            value = [msg.latitude, msg.longitude, msg.altitude]
        elif key == "range":
            if not msg.min_range <= msg.range <= msg.max_range:
                continue
            value = [msg.range]
        if value is None or not np.isfinite(value).all():
            continue
        if t in streams[key]:
            duplicates += 1
            if not np.array_equal(streams[key][t], value):
                streams[key][t] = None
        else:
            streams[key][t] = value
    packed = dict(duplicates=duplicates, clock="ROS header, lidar end of scan")
    for key, values in streams.items():
        ticks = np.array(sorted(t for t, v in values.items() if v is not None), dtype="i8")
        if not len(ticks) and key == "range":
            continue
        if not len(ticks):
            raise ValueError(f"No usable {key}")
        packed[key+"_ns"] = ticks
        packed[key+"_frame"] = frames[key]
        packed[key] = np.stack([values[t] for t in ticks])
    packed["frame"] = frames["pose"]
    times = packed["lidar_ns"]
    valid = np.ones(len(times), dtype=bool)
    for key, limit in (("pose", 50), ("imu", 40), ("pressure", 180), ("range", 100), ("fix", 400)):
        if key not in packed:
            continue
        ticks = packed[key+"_ns"]
        take = ticks.searchsorted(times, side="right") - 1
        ok = (take >= 0) & ((times-ticks[take]) <= limit*1_000_000)
        packed[key+"_index"] = np.where(ok, take, -1)
        if key in ("pose", "imu"):
            valid &= ok
    ids = np.flatnonzero(valid)
    xyz = packed["pose"][packed["pose_index"][ids], :3]
    data = series(times[ids], xyz, .16)
    imu = packed["imu_ns"]
    gaps = np.r_[0, np.cumsum(np.diff(imu) > 50_000_000)]
    data["segment"] += gaps[packed["imu_index"][ids]]
    data.update(packed, scan_index=ids)
    return data


def ros(path):
    from rosbags.rosbag1 import Reader
    from rosbags.typesys import Stores, get_typestore

    types = get_typestore(Stores.ROS1_NOETIC)
    names = {"lslidar/pcl_filtered": "lidar", "mavros/imu/data_raw": "imu",
             "mavros/local_position/pose": "pose", "mavros/imu/static_pressure": "pressure",
             "mavros/global_position/raw/fix": "fix", "mavros/distance_sensor/garmin": "range"}
    topics = {f"/{path.stem}/{key}": val for key, val in names.items()}
    with Reader(path) as reader:
        selected = [c for c in reader.connections if c.topic in topics]
        required = {topic for topic, name in topics.items() if name != "range"}
        if not required.issubset(c.topic for c in selected):
            raise ValueError("Missing forest sensor")
        return forest((topics[c.topic], types.deserialize_ros1(raw, c.msgtype))
                      for c, _, raw in reader.messages(connections=selected))


def field_run(archive, prefix):
    """CLOUD: retain original images and link only to samples already observed."""
    from PIL import Image
    from pyproj import Transformer

    def read(name, width):
        entry = archive.getinfo(f"{prefix}/{name}.csv")
        if entry.file_size > 32*1024**2:
            raise ValueError("Oversized field sensor table")
        table = csv.reader(archive.read(entry).decode("utf-8-sig").splitlines())
        head = next(table)
        if head[0] != "Timestamp" or len(head) != width + 1:
            raise ValueError(f"Unexpected {name} header")
        # Scientific notation, but full nanoseconds. Do not round through float64.
        stamps, readings = [], []
        for row in table:
            if row:
                stamps.append(int(Decimal(row[0])))
                readings.append([float(v) for v in row[1:]])
        tick = np.asarray(stamps, dtype="i8")
        values = np.asarray(readings)
        if values.shape != (len(tick), width) or not len(tick) or (np.diff(tick) < 0).any():
            raise ValueError(f"Invalid {name} time series")
        unique = np.diff(tick) > 0
        valid = np.r_[True, unique] & np.r_[unique, True] & np.isfinite(values).all(1)
        if name in ("attitude", "gimbal_state"):
            valid &= abs(np.linalg.norm(values[:, -4:], axis=1)-1) < .01
        if name == "gps":
            valid &= (abs(values[:, 0]) < 90) & (abs(values[:, 1]) < 180)
        if not valid.any():
            raise ValueError(f"Missing valid {name}")
        return tick[valid], values[valid]

    ns, ids = read("image_ids", 1)
    if (ids < 0).any() or not np.equal(ids, np.floor(ids)).all() or len(np.unique(ids)) != len(ids):
        raise ValueError("Invalid image references")
    valid = np.ones(len(ns), dtype=bool)
    names = set(archive.namelist())
    ids = ids[:, 0].astype("i8")
    for i, image in enumerate(ids):
        name = f"{prefix}/images/{image:06}.png"
        if name not in names:
            valid[i] = False
            continue
        with archive.open(name) as fp, Image.open(fp) as frame:
            if frame.format != "PNG" or frame.width*frame.height > 4096**2:
                raise ValueError("Invalid source image")
            frame.load()
    data = {}
    # acceleration.csv wraps at each second on Suffield. imu.csv has the complete clock.
    for name, width, age_ms in (("imu", 6, 25), ("gps", 3, 100), ("attitude", 4, 50),
                                ("gimbal_state", 7, 100), ("velocities", 3, 100),
                                ("gimbal_angles", 3, 100)):
        t, values = read(name, width)
        take = t.searchsorted(ns, side="right")-1
        valid &= (take >= 0) & (ns-t[take] <= age_ms*10**6)
        data[name+"_ns"] = t
        data[name] = values
        data[name+"_index"] = take
    for key in tuple(data):
        if key.endswith("_index"):
            data[key] = data[key][valid]
    gps = data["gps"][data["gps_index"]]
    epsg = 32600 + int((gps[0, 1]+180)//6)+1
    east, north = Transformer.from_crs(4326, epsg, always_xy=True).transform(gps[:, 1], gps[:, 0])
    track = series(ns[valid], np.column_stack((east, north, gps[:, 2])), .14)
    gaps = np.r_[0, np.cumsum(np.diff(data["imu_ns"]) > 50_000_000)]
    track["segment"] += gaps[data["imu_index"]]
    return track | data | dict(image_id=ids[valid], clock="UTC", frame=f"EPSG:{epsg}, WGS84 height",
                               image_count=len(ids))


def circuit(archive, member):
    """SpeedyBee. Pair an entire lap on the INAV microsecond clock, not by row."""
    from pyproj import Transformer

    def read(key, fields):
        if archive.getinfo(key).file_size > 96 * 1024**2:
            raise ValueError("Oversized INAV sensor table")
        with archive.open(key) as fp:
            names = fp.readline().decode("utf-8-sig").strip().split(",")
            cols = [names.index(k) for k in ("time (us)", *fields)]
            if key.endswith("_gps.csv") and not fp.peek(1):
                return np.empty(0, dtype="i8"), np.empty((0, len(fields)))
            values = np.loadtxt(fp, delimiter=",", usecols=cols, ndmin=2)
        time = values[:, 0]
        if (not len(time) or not np.isfinite(time).all() or (time != np.floor(time)).any()
                or time[0] <= 0 or (np.diff(time) < 0).any()):
            raise ValueError("Invalid INAV clock")
        unique = np.diff(time) > 0
        keep = np.r_[True, unique] & np.r_[unique, True] & np.isfinite(values).all(1)
        return time[keep].astype("i8") * 1000, values[keep, 1:]

    gps = member.replace("/telemetry/", "/GPS/").removesuffix(".csv") + "_gps.csv"
    times, fixes = read(gps, ("GPS_fixType", "GPS_numSat", "GPS_coord[0]", "GPS_coord[1]",
                              "GPS_altitude", "GPS_speed (m/s)"))
    # Keep native ADC and servo scales separate from SI IMUs and multirotor commands.
    channels = [f"{axis}[{i}]" for axis in ("gyroADC", "accSmooth", "magADC", "attitude")
                for i in range(3)] + ["BaroAlt (cm)", "motor[0]"] + [
        f"servo[{i}]" for i in range(6)
    ]
    ticks, table = read(member, (*channels, "navPos[1]", "navPos[0]", "navPos[2]"))
    if not len(ticks):
        raise ValueError("Missing onboard telemetry")
    onboard = dict(inav_ns=ticks, inav_columns=channels, clock="INAV log time",
                   inav=table[:, :-3].astype("f4"))
    if not len(times):
        # Some publisher GPS tables are header-only. Keep the onboard track
        # separately, never manufacture GNSS observations for these laps.
        local = series(ticks, table[:, -3:] * .01, .05)
        return local | onboard | dict(frame="INAV local ENU", position_source="onboard",
                                      inav_index=np.arange(len(ticks)))
    idx = ticks.searchsorted(times, side="right") - 1
    ok = ((fixes[:, 0] >= 2) & (fixes[:, 1] >= 5) & (abs(fixes[:, 2]) < 90)
          & (abs(fixes[:, 3]) < 180) & (idx >= 0) & (times-ticks[idx] <= 50000000))
    times, fixes, idx = times[ok], fixes[ok], idx[ok]
    if len(times) < 9:
        raise ValueError("GPS and INAV clocks do not overlap")
    lon, lat = fixes[:, 3], fixes[:, 2]
    local = f"+proj=aeqd +lat_0={lat[0]} +lon_0={lon[0]} +datum=WGS84 +units=m"
    x, y = Transformer.from_crs(4326, local, always_xy=True).transform(lon, lat)
    # Independently check that the navigation track belongs to this GPS trace.
    delta = table[idx, -3:-1] * .01 - np.column_stack((x, y))
    residual = np.linalg.norm(delta-np.median(delta, axis=0), axis=1)
    if np.percentile(residual, 95) > 10:
        raise ValueError(f"INAV and GPS tracks disagree for {member}")
    track = series(times, np.column_stack((x, y, fixes[:, 4])), .35, speed=fixes[:, 5])
    gaps = np.r_[0, np.cumsum(np.diff(ticks) > 50000000)]
    track["segment"] += gaps[idx]
    return track | onboard | dict(frame=local, position_source="gps", inav_index=idx,
                                  nav_residual_m=residual.astype("f4"))


def prepare(path):
    group = path.parent.name
    meta = json.loads((path.parent/"sources.json").read_bytes())[path.name]
    with path.open("rb") as fp:
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    if digest != meta["sha256"]:
        raise ValueError("Flight source changed")

    def save(target, data, member):
        temp = target.with_suffix(".building")
        with temp.open("wb") as fp:
            np.savez_compressed(fp, **data, source=digest, member=member)
        with np.load(temp, allow_pickle=False) as check:
            if not all(np.array_equal(check[k], v) for k, v in data.items()):
                raise ValueError("Flight conversion failed")
        temp.replace(target)
        print(target.name, len(data["time_ns"]), "observations", flush=True)

    if group == "circuits":
        with zipfile.ZipFile(path) as archive:
            for member in sorted(archive.namelist()):
                if not member.startswith("Speedybee DataSet/processed/telemetry/Lap"):
                    continue
                lap = member.split("/")[-1].removesuffix(".csv")
                if len(lap) != 6 or not lap[3:].isdigit() or not lap.startswith("Lap"):
                    raise ValueError("Unknown INAV lap")
                save(path.with_name(lap.lower()+".npz"), circuit(archive, member), member)
    elif group == "canada":
        with zipfile.ZipFile(path) as archive:
            base = meta["url"].rsplit("/", 1)[1].removesuffix(".zip")
            for run in ("teach", "repeat"):
                prefix = f"{base}/{run}"
                save(path.with_name(f"{path.stem}-{run}.npz"), field_run(archive, prefix), prefix)
    elif group == "alpine":
        labels = (f"sounding-{suffix}" for suffix in "abcdefgh")
        with zipfile.ZipFile(path) as archive:
            members = sorted(i for i in archive.namelist() if i.endswith("_pprz.tab")
                             and "_p1_" not in i and "_p2_" not in i)
            for stem, member in zip(labels, members, strict=True):
                save(path.with_name(stem+".npz"), alpine(archive, member), member)
    elif group in {"farm", "swarm", "valley"}:
        decoder = {"farm": farm, "swarm": ros, "valley": valley}[group]
        save(path.with_suffix(".npz"), decoder(path), path.name)
    else:
        raise ValueError("Not an outdoor flight source")
