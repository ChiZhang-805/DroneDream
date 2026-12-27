"""Local research datasets. Keep complete flights, locations and objects together."""

import argparse
import csv
import hashlib
import json
import re
import zipfile
from collections import Counter
from itertools import islice
from pathlib import Path

import numpy as np

PARTS = ("train", "validation", "test")
OUTDOOR = {"alpine": ("kanderfirn", "validation"), "farm": ("tjotta", "train"),
           "circuits": ("inav-spain", "train"),
           "swarm": ("openswarm-forest", "train"), "valley": ("nafingalm", "test")}
TASKS = ("world", "vision", "localization", "driving", "mission")


def present(folder):
    """An empty destination can exist while ranges are still in the download cache."""
    return folder.is_dir() and any(folder.iterdir())


def verify(root):
    """Check downloaded bytes and licensor manifests offline, before building a split."""
    sources = {
        "reference": "", "reference/viral": "", "reference/forest": "",
        "scenes": "", "scenes/eth": "", "scenes/buildings": ".json.gz",
        "scenes/streets": ".osm.pbf", "scenes/forest": ".las",
        "scenes/weather": ".zip", "scenes/survey": ".tif", "scenes/appearance": ".zip",
        "scenes/aerial": ".zip", "scenes/bavaria": ".gml", "scenes/indoor": "",
    }
    sources.update({f"reference/{k}": "" for k in (*OUTDOOR, "canada", "wildlife",
                                                   "glacier", "transects")
                    if present(root/"reference"/k)})
    if present(root/"routes"):
        sources["routes"] = ""
    if present(root/"routes/indoor"):
        sources["routes/indoor"] = ""
    for name, suffix in sources.items():
        folder = root/name
        manifest = folder/"sources.json"
        if name == "reference/forest" and not manifest.is_file():
            continue
        catalog = json.loads(manifest.read_bytes())
        if not catalog:
            raise ValueError(f"Empty source list at {name}")
        paths = set()
        for key, info in catalog.items():
            path = folder/(key+suffix)
            if name == "scenes/appearance":
                path = folder/info["category"]/path.name
            if not path.resolve().is_relative_to(folder.resolve()) or path in paths:
                raise ValueError("Repeated or out-of-bounds source")
            paths.add(path)
            with path.open("rb") as fp:
                if hashlib.file_digest(fp, "sha256").hexdigest() != info["sha256"]:
                    raise ValueError(f"Modified raw source {path.name}")
        if suffix:
            observed = set(folder.rglob("*"+suffix))
            if paths != observed:
                raise ValueError(f"Unregistered sources at {name}: {paths ^ observed}")
        else:
            observed = {p for p in folder.iterdir() if p.is_file()
                        and p.suffix in {".zip", ".bag", ".7z", ".tgz", ".mat", ".bin", ".gz"}}
            if name in {"reference/farm", "reference/valley"}:
                observed.update(folder.glob("*.csv"))
                observed.update(folder.glob("*.nc"))
            if name == "routes":
                observed.update(set(folder.glob("*.json"))-{folder/"sources.json"})
            if name == "reference/glacier":
                observed.update(folder.glob("*.tif"))
            if observed-paths:
                raise ValueError(f"Missing original source registration: {observed-paths}")
        print(name, len(paths), "raw sources verified", flush=True)
    for kind, path, key, suffix in (
        ("terrain", "blocks.npz", "names", ".png"), ("objects", "surfaces.npz", "item", ".tar.gz"),
        ("ycb", "surfaces.npz", "item", ".tgz"),
    ):
        folder = root/kind
        with np.load(folder/path, allow_pickle=False) as packed:
            for item, digest in zip(packed[key], packed["sha256"], strict=True):
                with (folder/(item+suffix)).open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                        raise ValueError(f"Source no longer matches {item}")
            print(kind, len(packed[key]), "sources matched", flush=True)


def role(group, validation, test):
    if group in test:
        return "test"
    return "validation" if group in validation else "train"


def split(key):
    # Stable on append. Never use Python's process-dependent hash().
    index = hashlib.sha256(key.encode()).digest()[0] % 10
    return role(index, {0, 1}, {2, 3})


def bind(root):
    """Join six levels of MARVEL captions to GSO geometry by original asset ID."""
    folder = root / "scenes/language"
    expected = json.loads((folder/"sources.json").read_bytes())["sha256"]
    if hashlib.sha256((folder/"objects.csv").read_bytes()).hexdigest() != expected:
        raise ValueError("Changed object captions")
    with (folder / "objects.csv").open(encoding="utf-8-sig", newline="") as fp:
        raw = list(csv.DictReader(fp))
    records = {r["id"]: r for r in raw}
    with np.load(root / "objects/surfaces.npz", allow_pickle=False) as data:
        items = data["item"].tolist()
        categories = data["category"].tolist()
        digests = data["sha256"].tolist()
    catalog = json.loads((root / "objects/catalog.json").read_bytes())["assets"]
    if (len(records) != len(raw) or len(set(items)) != len(items)
            or set(records)-set(items) or len(set(digests)) != len(items)):
        raise ValueError("Ambiguous text or geometry identity")
    fields = ["marvel_dense_description"]+[f"marvel_level_{i}" for i in range(1, 6)]
    rows = []
    for i, key in enumerate(items):
        row = records.get(key)
        captions = [row[f].strip() for f in fields] if row else []
        if any(not c for c in captions):
            raise ValueError("Missing caption")
        # Match the category boundaries used in tools/maps/surface.py.
        part = role(categories[i], {"Toys", "Keyboard", "Media Cases"},
                    {"Bag", "Bottles and Cans and Cups", "Headphones", "YCB"})
        rows.append(dict(item=key, index=i, sha256=digests[i], category=categories[i],
                         label=catalog[key]["metadata"]["description"], generated=captions,
                         split=part))
    return rows


def text_shapes(root, part):
    """Yield the real label and generated captions separately from a 32³ surface field."""
    with np.load(root / "objects/surfaces.npz", allow_pickle=False) as data:
        field, items, digests = (data[k] for k in ("field", "item", "sha256"))
    for row in select(root, "shape", part):
        i = row["index"]
        if items[i] != row["item"] or digests[i] != row["sha256"]:
            raise ValueError("Reordered or changed object collection")
        yield row["label"], row["generated"], field[i]


def validate(rows):
    owners = {}
    identities = set()
    for row in rows:
        name, part, group = row["dataset"], row["split"], row["group"]
        ident = (name, row["item"])
        if not group or part not in PARTS or ident in identities:
            raise ValueError(f"Duplicate or invalid item {ident}")
        identities.add(ident)
        keys = [group, row.get("sha256"), row.get("log")]
        if name == "indoor":
            keys.extend(("room", i) for i in row["views"])
        if name == "terrain":
            keys.extend(("tile", i) for i in row["tiles"])
        if name == "buildings":
            keys.extend(("block", row.get("epsg"), *xy) for xy in row["origins"])
        if name == "photos":
            keys.extend(row["originals"])
        for key in keys:
            if key and owners.setdefault(key, part) != part:
                raise ValueError(f"Data crosses splits: {group}")


def select(root, dataset, part):
    if part not in PARTS:
        raise ValueError("Expected train, validation or test")
    rows = json.loads((root/"dataset.json").read_bytes())
    validate(rows)
    return [r for r in rows if r["dataset"] == dataset and r["split"] == part
            and not r.get("excluded")]


def windows(root, row, *, supervised=True, visual_only=True):
    """Give the controller only past sensors. Keep reference position separate."""
    if row["dataset"] != "flight":
        raise ValueError("Expected a VIRAL flight")
    path = root/row["path"]
    reference = root/"reference/prism.npz"
    with (np.load(path, allow_pickle=False) as raw,
          np.load(root/row["aligned"], allow_pickle=False) as index,
          np.load(reference, allow_pickle=False) as gt, reference.open("rb") as stream):
        if (index["source"] != row["sha256"] or raw["source"] != row["sha256"]
                or index["reference"] != hashlib.file_digest(stream, "sha256").hexdigest()):
            raise ValueError("Changed flight or trajectory")
        ticks, xyz = gt[path.stem+"_ns"], gt[path.stem+"_xyz"]
        left, right = index["prism_bracket"].T
        pairs, times = index["pair"], index["time_ns"]
        visual = index["visual"]
        supported = visual[pairs-1] & visual[pairs]
        start, stop = index["imu_slice"].T
        horizontal, vertical = index["horizontal"], index["vertical"]
        mono, imu, stamps = raw["mono_pair"], raw["gyro_accel"], raw["imu_ns"]
        scans = raw["horizontal_cm"], raw["vertical_cm"]
        triggers = raw["camera_ns"] + raw["camera_to_imu_ns"]
        h_ns, v_ns = raw["horizontal_ns"], raw["vertical_ns"]
        rig = {key: raw[key] for key in raw.files
               if key.startswith("body_from_") or key in ("intrinsics", "distortion")}
        for i, pair in enumerate(pairs):
            if visual_only and not supported[i]:
                continue
            label = None
            if left[i] >= 0:
                a, b = left[i], right[i]
                weight = (times[i]-ticks[a]) / (ticks[b]-ticks[a])
                if not 0 <= weight <= 1:
                    raise ValueError("Misaligned reference")
                label = xyz[a]+weight*(xyz[b]-xyz[a])
            elif supervised:
                continue
            sl = slice(start[i], stop[i])
            yield dict(time_ns=times[i], stereo=mono[pair-1:pair+1], imu_ns=stamps[sl],
                       imu=imu[sl], rig=rig, camera_ns=triggers[pair-1:pair+1],
                       visual=supported[i], horizontal_ns=h_ns[horizontal[i]],
                       vertical_ns=v_ns[vertical[i]], horizontal_cm=scans[0][horizontal[i]],
                       vertical_cm=scans[1][vertical[i]]), label


def rooms(root, part):
    """Iterate measured frames and their original questions without crossing room IDs."""
    with np.load(root/"scenes/indoor/views.npz", allow_pickle=False) as data:
        rgb, z, labels = data["rgb"], data["depth_m"], data["labels"]
        qa = {}
        for i, question, answer in zip(data["question_view"], data["question"],
                                       data["answer"], strict=True):
            qa.setdefault(i, []).append((question, answer))
        for row in select(root, "indoor", part):
            for i in row["views"]:
                yield rgb[i], z[i], labels[i], qa.get(i, [])


def outdoor(root, row, length=8):
    """Observed motion history and next displacement, never a controller command."""
    if row["dataset"] != "outdoor" or row.get("excluded") or length < 2:
        raise ValueError("Expected an eligible outdoor flight and a motion history")
    with np.load(root/row["path"], allow_pickle=False) as data:
        if data["source"] != row["sha256"] or data["member"] != row["member"]:
            raise ValueError("Changed flight source")
        ticks, segment, pos = (data[k] for k in ("time_ns", "segment", "position_m"))
        channels = {name: data[name] for name in data.files
                    if name in {"weather", "gyro_accel", "payload", "speed"}
                    or name.endswith("_valid")}
        forest = "scan_index" in data
        sensors = {}
        if forest:
            ids = data["scan_index"]
            scans = data["lidar"]
            sensors = {name: (data[name+"_ns"], data[name], data[name+"_index"][ids])
                       for name in ("imu", "fix", "range", "pressure") if name in data}
        elif "inav" in data:
            sensors["inav"] = data["inav_ns"], data["inav"], data["inav_index"]
        for end in range(length, len(ticks)):
            if segment[end-length] != segment[end]:
                continue
            sl = slice(end-length, end)
            history = dict(time_ns=ticks[sl], offset_m=pos[sl]-pos[end-1])
            history.update({key: values[sl] for key, values in channels.items()})
            if forest:
                history["scan_cm"] = scans[ids[sl]]
            for name, (clock, values, idx) in sensors.items():
                first = clock.searchsorted(ticks[end-length])
                last = clock.searchsorted(ticks[end-1], side="right")
                history[name+"_ns"] = clock[first:last]
                history[name] = values[first:last]
                history[name+"_valid"] = idx[sl] >= first
            yield history, (ticks[end]-ticks[end-1], pos[end]-pos[end-1])


def continuation(block):
    """Fly east. Known roofs end exactly where the target begins, in one metric grid."""
    if block.shape != (6, 128, 128) or not np.isfinite(block[:3]).all():
        raise ValueError("Invalid roof supervision")
    context = block[3:]
    if np.isinf(context).any():
        raise ValueError("Invalid map context")
    return dict(west=block[:3, :, :64].copy(), layout=np.nan_to_num(context),
                measured=np.isfinite(context)), block[:3, :, 64:].copy()


def samples(root, task, part):
    """Stream (input, target) pairs. Each objective has its own units and supervision."""
    if task not in TASKS or part not in PARTS:
        raise ValueError("Unknown training objective or partition")
    if task == "world":
        from training.data.city import blocks

        for row in select(root, "buildings", part):
            for _, block in blocks(root/row["path"]):
                yield continuation(block)
    elif task == "localization":
        for row in select(root, "flight", part):
            yield from windows(root, row)
    elif task == "driving":
        from training.control.guidance import approach_rows

        sources = [root/"approaches.jsonl", *(root/"flight"/(k+".jsonl")
                   for k in ("crossings", "passages", "grove", "pass"))]
        groups, _, _ = approach_rows(sources, temporal=True)
        for values in groups["fit" if part == "train" else part]:
            yield dict(motion=values[:-1]), values[-1]
    else:
        for rgb, depth, labels, qa in rooms(root, part):
            if task == "vision":
                valid = np.isfinite(depth) & (depth > 0)
                target = dict(depth=np.where(valid, depth, 0), valid=valid, labels=labels)
                yield dict(rgb=rgb), target
            else:
                for question, answer in qa:
                    yield dict(rgb=rgb, question=str(question)), str(answer)


def pack(task, examples):
    """Collate a single objective. Keep text untokenized and timestamps at int64."""
    import torch
    from torch.nn.utils.rnn import pad_sequence
    from torch.utils.data import default_collate

    inputs, targets = zip(*examples, strict=True)
    if task == "localization":
        rows = [dict(x) for x in inputs]
        clocks = [torch.as_tensor(x.pop("imu_ns"), dtype=torch.int64) for x in rows]
        signals = [torch.as_tensor(x.pop("imu"), dtype=torch.float32) for x in rows]
        for row, clock, imu in zip(rows, clocks, signals, strict=True):
            if (not len(clock) or imu.shape != (len(clock), 6) or clock[-1] > int(row["time_ns"])
                    or (clock[1:] <= clock[:-1]).any() or not torch.isfinite(imu).all()):
                raise ValueError("Invalid IMU window")
        batch = default_collate(rows)
        batch["imu_ns"] = pad_sequence(clocks, batch_first=True)
        batch["imu"] = pad_sequence(signals, batch_first=True)
        lengths = torch.tensor([len(t) for t in clocks])
        batch["imu_valid"] = torch.arange(batch["imu"].shape[1]) < lengths[:, None]
        for name in ("horizontal_cm", "vertical_cm"):
            batch[name] = batch[name].to(torch.int32)
    else:
        batch = default_collate(inputs)
    target = default_collate(targets)
    if task == "vision":
        target["labels"] = target["labels"].long()
    return batch, target


def batches(root, task, part, size):
    """Stream CPU batches including the last partial batch, one site split at a time."""
    if size <= 0:
        raise ValueError("Expected a positive batch size")
    stream = samples(root, task, part)
    while examples := tuple(islice(stream, size)):
        yield pack(task, examples)


def preflight(root):
    """Exercise actual readers without training on, or scoring, held-out examples."""
    counts = {}
    for task in TASKS:
        for part in PARTS:
            n = 0
            probe = []
            for features, target in samples(root, task, part):
                if task == "localization":
                    if (not np.isfinite(target).all()
                            or features["imu_ns"][-1] > features["time_ns"]
                            or features["horizontal_ns"] > features["time_ns"]
                            or features["vertical_ns"] > features["time_ns"]):
                        raise ValueError("Invalid localization supervision")
                elif task == "mission":
                    if not features["question"].strip() or not target.strip():
                        raise ValueError("Empty spatial question or answer")
                elif task == "vision":
                    if not target["valid"].any() or target["labels"].shape != target["valid"].shape:
                        raise ValueError("Missing depth or semantic labels")
                elif not np.isfinite(target).all():
                    raise ValueError(f"Invalid {task} supervision")
                if n < 8:
                    probe.append((features, target))
                n += 1
            if not n:
                raise ValueError(f"No {task} samples in {part}")
            pack(task, probe)
            counts[task, part] = n
            print(task, part, n, flush=True)
    for part in PARTS:
        for row in select(root, "outdoor", part):
            count = sum(1 for _ in outdoor(root, row))
            if not count:
                raise ValueError("No contiguous outdoor motion")
            print(row["item"], part, count, "motion windows", flush=True)
        from training.data import sequences
        aerial = select(root, "directions", part)
        if aerial:
            count = sum(1 for _ in sequences.missions(root/"routes", part))
            if count != sum(row["instructions"] for row in aerial):
                raise ValueError("Mismatched flight language split")
            print("aerial instructions", part, count, flush=True)
        rooms = select(root, "demonstrations", part)
        if rooms:
            count = 0
            for text, _, guide, actual, scores in sequences.demonstrations(
                    root/"routes/indoor", part, successful=False):
                if (not text or len(guide) < 3 or guide[0] != actual[0]
                        or not np.isfinite(scores).all()):
                    raise ValueError("Mismatched human demonstration")
                count += 1
            if count != sum(row["instructions"] for row in rooms):
                raise ValueError("Incomplete guide split")
            print("indoor directions", part, count, flush=True)
        for row in select(root, "camera", part):
            count = sum(1 for _ in observations(root, row))
            if count != row["frames"]:
                raise ValueError("Incomplete camera sequence")
            print(row["item"], part, count, "observations", flush=True)
    return counts


def observations(root, row):
    """Padded preview rows, terrain and offline clock-fit residuals are not sensor inputs."""
    if row["dataset"] != "camera":
        raise ValueError("Expected a paired camera sequence")
    with np.load(root/row["path"], allow_pickle=False) as data:
        if row["sha256"] != data["source"]:
            raise ValueError("Camera archive changed")
        keys = ["time_ns", "segment", "position_m", "aircraft_rpy", "gimbal_rpy"]
        if "log" in row:
            keys += ["nav_ns", "thermal_ns", "thermal", "velocity_native_mps", "gps_quality"]
        else:
            keys += ["native_speed"]
        raw = {key: data[key] for key in keys}
        images = data["rgb"]
        pad = data["vertical_padding"] if "vertical_padding" in data else np.zeros(len(images), int)
        if not all(len(v) == len(images) for v in (*raw.values(), pad)):
            raise ValueError("Incomplete sensor alignment")
        for i, image in enumerate(images):
            frame = {key: values[i] for key, values in raw.items()}
            if "nav_ns" in frame and (
                    not 0 <= frame["time_ns"]-frame["nav_ns"] <= 250_000_000
                    or not 0 <= frame["time_ns"]-frame["thermal_ns"] <= 65_000_000):
                raise ValueError("Stale or future camera sensor")
            if not 0 <= 2*pad[i] < len(image):
                raise ValueError("No visible image")
            frame["rgb"] = image[pad[i]:len(image)-pad[i]]
            yield frame


def coverage(kind, link, path):
    with np.load(link, allow_pickle=False) as view:
        count = len(view["names"])
        info = {}
        if kind == "photos":
            names = [v["name"] for v in json.loads(path.read_bytes())]
            count = len(names)
            if view["names"][:count].tolist() != names:
                raise ValueError("Reordered camera views")
            sources = json.loads((path.parent/"source.json").read_bytes())
            info["originals"] = list(sources.get("image_sha256", {}).values())
            matches = view["matches"]
            if not np.isfinite(matches).all() or (matches[:, -1] > 2).any():
                raise ValueError("Invalid triangulated observation")
            used = matches[:, :2]
            if "folders" in view.files:
                for folder, name in zip(view["folders"], view["names"], strict=True):
                    if folder == path.parent.name:
                        continue
                    other = path.parent.parent/folder
                    ref = json.loads((other/"source.json").read_bytes())
                    if (ref["reference_frame"] != sources["reference_frame"]
                            or ref["project_url"] != sources["project_url"]):
                        raise ValueError("Cross-frame photo link")
                    info["originals"].append(ref["image_sha256"][name])
        elif kind == "eth":
            with np.load(path, allow_pickle=False) as scene:
                if (not np.array_equal(scene["sources"], view["sources"])
                        or not np.array_equal(scene["names"], view["names"])):
                    raise ValueError("Laser data no longer match their camera links")
            used = view["pairs"]
        else:
            tracks = view["view_xy_error"]
            _, ix, size = np.unique(view["point_id"], return_inverse=True, return_counts=True)
            used = tracks[size[ix] > 1, 0]
            if (not np.isfinite(tracks).all() or (tracks[:, -1] > 4).any()
                    or (np.bincount(used.astype(int), minlength=count) < 16).any()):
                raise ValueError("Insufficient multi-view supervision")
        if not count or not np.isin(np.arange(count), used).all():
            raise ValueError(f"Incomplete view links for {link.name}")
        return dict(views=count, **info)


def camera_rows(reference):
    """Keep all sorties of a survey together, including shared AirData logs."""
    for area, site, part in (("wildlife", "bambi", "train"), ("glacier", "borebreen", "test"),
                             ("transects", "borebreen", "test")):
        folder = reference/area
        if not present(folder):
            continue
        known = json.loads((folder/"sources.json").read_bytes())
        expected = {Path(k).stem for k in known}
        if area == "transects":
            expected = {"outbound", "crossing", "return"}
        actual = {p.stem for p in folder.glob("*.npz")}
        if actual != expected:
            raise ValueError(f"Prepare camera archive {area}: {expected ^ actual}")
        for item in sorted(actual):
            path = folder/(item+".npz")
            with np.load(path, allow_pickle=False) as data:
                source = str(data["source"])
                if item == "elevation":
                    if source != known["elevation.tif"]["sha256"]:
                        raise ValueError("Changed elevation data")
                    yield ("dem", item, site, part, path,
                           dict(sha256=source, supported=int(data["valid"].sum())))
                    continue
                if item == "surface":
                    if source != known["surface.zip"]["sha256"]:
                        raise ValueError("Changed glacier mesh")
                    yield ("terrain_mesh", item, site, part, path,
                           dict(sha256=source, triangles=len(data["faces"])))
                    continue
                t, pos, seg, rgb = (data[k] for k in ("time_ns", "position_m", "segment", "rgb"))
                if (source != known[str(data["archive"])]["sha256"] or not len(t)
                        or pos.shape != (len(t), 3) or rgb.shape[0] != len(t) or rgb.shape[-1] != 3
                        or not np.isfinite(pos).all() or seg.shape != t.shape
                        or (np.diff(seg) < 0).any() or (np.diff(t) < 0).any()
                        or ((np.diff(t) == 0) & (np.diff(seg) == 0)).any()):
                    raise ValueError(f"Invalid camera alignment in {area}/{item}")
                meta = dict(sha256=source, frames=len(t), segments=int(seg[-1]+1))
                if area == "wildlife":
                    for key, limit in (("thermal_ns", 65000000), ("nav_ns", 250000000)):
                        age = t-data[key]
                        if (age < 0).any() or (age > limit).any():
                            raise ValueError("Stale or future sensor")
                    if (data["thermal"].shape != (len(t), 128, 160)
                            or (np.diff(data["thermal_frame"]) <= 0).any()
                            or not np.isfinite(data["residual_m"]).all()
                            or (data["residual_m"] >= 3).any()):
                        raise ValueError("Repeated or invalid thermal observation")
                    meta.update(log=str(data["log_sha256"]), modality="rgb, thermal, telemetry")
                else:
                    meta.update(modality="geotagged RGB previews", precision_s=1)
                    grid = reference/"glacier/elevation.npz"
                    if grid.exists():
                        from training.data.imaging import altitude
                        agl = altitude(grid, path)
                        meta.update(terrain_support=int(np.isfinite(agl).sum()),
                                    above_surface=int((agl > 0).sum()))
                yield "camera", item, site, part, path, meta


def routes(folder):
    """Bind each simulator scene, including paraphrases, to exactly one partition."""
    known = json.loads((folder/"sources.json").read_bytes())
    with np.load(folder/"steps.npz", allow_pickle=False) as data:
        if data["source"].tolist() != [known[k]["sha256"] for k in ("train.json", "heldout.json")]:
            raise ValueError("Changed directions")
        scene, part, route = data["scene"], data["split"], data["path"]
        offsets, actions = data["offsets"], data["actions"]
        if (len(scene) != len(data["instruction"]) or route.shape != scene.shape
                or part.shape != scene.shape or offsets[0] != 0 or offsets[-1] != len(actions)
                or len(actions) != len(data["poses"]) or (np.diff(offsets) < 3).any()
                or (actions[offsets[1:]-1] != 0).any()
                or not np.array_equal(np.unique(route), np.arange(len(offsets)-1))):
            raise ValueError("Invalid route index")
        seen = set()
        for name in np.unique(scene):
            mask = scene == name
            split, = np.unique(part[mask]).tolist()
            ids = set(route[mask].tolist())
            if seen & ids:
                raise ValueError("Shared trajectory across scenes")
            seen.update(ids)
            yield str(name), split, dict(instructions=int(mask.sum()), paths=len(ids),
                                         steps=int(np.diff(offsets)[list(ids)].sum()))


def index(root):
    scenes = root / "scenes"
    rows = []

    def add(dataset, name, group, part, path, **kwargs):
        if not path.is_file():
            raise FileNotFoundError(path)
        rows.append(dict(dataset=dataset, item=name, group=group, split=part,
                         path=path.relative_to(root).as_posix(), **kwargs))

    for row in bind(root):
        add("shape", row.pop("item"), "object/"+row["category"], row.pop("split"),
            root/"objects/surfaces.npz", **row)
    ycb = root/"ycb/surfaces.npz"
    with np.load(ycb, allow_pickle=False) as data:
        for i, (item, digest) in enumerate(zip(data["item"], data["sha256"], strict=True)):
            add("ycb", str(item), "object/YCB", "test", ycb, sha256=str(digest), index=i)
    reference = root / "reference"
    for name, item, site, part, path, fields in camera_rows(reference):
        add(name, item, site, part, path, **fields)
    if present(root/"routes"):
        for name, part, fields in routes(root/"routes"):
            add("directions", name, "aerial/"+name, part, root/"routes/steps.npz", **fields)
    if present(root/"routes/indoor"):
        folder = root/"routes/indoor"
        known = json.loads((folder/"sources.json").read_bytes())
        with np.load(folder/"paths.npz", allow_pickle=False) as data:
            if data["sources"].tolist() != [known[k]["sha256"] for k in sorted(known)]:
                raise ValueError("Changed RxR archive")
            scans, splits, success = data["scene"], data["split"], data["quality"][:, 0]
            for name in np.unique(scans):
                mask = scans == name
                part, = np.unique(splits[mask]).tolist()
                add("demonstrations", str(name), "rxr/"+str(name), part, folder/"paths.npz",
                    instructions=int(mask.sum()), successful=int(success[mask].sum()))
    for file, meta in json.loads((reference/"sources.json").read_bytes()).items():
        name = file.split(".")[0]
        path = reference / (name+".npz")
        if not path.is_file() or name == "prism":
            continue
        with np.load(path, allow_pickle=False) as data:
            if data["source"] != meta["sha256"]:
                raise ValueError("Reference source changed")
            if "stereo" in data:
                if "UZH" in meta["dataset"]:
                    group = "uzh-" + meta["dataset"].split()[3].split("_")[0]
                else:
                    group = "euroc-" + name.split("-")[0]
                add("stereo", name, group, role(group, {"euroc-vicon", "uzh-indoor"},
                                                {"uzh-outdoor", "euroc-studio"}),
                    path, sha256=meta["sha256"], frames=len(data["time_ns"]))
            elif "rgb" in data:
                add("rgbd", name, "freiburg", "test", path, sha256=meta["sha256"])
            else:
                add("mesh", name, "stanford/"+name, role(name, {"dragon"}, {"bunny"}),
                    path, sha256=meta["sha256"])
    flights = reference / "viral"
    origins = json.loads((flights / "sources.json").read_bytes())
    with (reference/"prism.npz").open("rb") as fp:
        prism = hashlib.file_digest(fp, "sha256").hexdigest()
    for file, meta in sorted(origins.items()):
        if meta["role"] != "flight":
            continue
        item = Path(file).stem
        site = item.split("_")[0]
        path = flights / (item+".npz")
        link = flights / "aligned" / path.name
        with np.load(link, allow_pickle=False) as samples, np.load(path, allow_pickle=False) as raw:
            if (samples["source"] != meta["sha256"] or raw["source"] != meta["sha256"]
                    or samples["reference"] != prism):
                raise ValueError(f"Changed flight {item}")
            pairs = samples["pair"]
            support = samples["visual"]
            if len(support) != len(raw["camera_ns"]) or pairs.min() < 1:
                raise ValueError("Misaligned stereo checks")
            keep = support[pairs] & support[pairs-1]
            labels = samples["prism_bracket"][:, 0] >= 0
            add("flight", item, "viral/"+site, role(site, {"rtp", "sbs"}, {"tnp"}), path,
                sha256=meta["sha256"], aligned=link.relative_to(root).as_posix(),
                windows=len(pairs), labels=int(labels.sum()), visual=int(keep.sum()),
                scored=int((keep & labels).sum()))
    if len([r for r in rows if r["dataset"] == "flight"]) != 18:
        raise ValueError("Incomplete VIRAL collection")
    canada = reference / "canada"
    if present(canada):
        for file, info in sorted(json.loads((canada/"sources.json").read_bytes()).items()):
            site = Path(file).stem
            for run in ("teach", "repeat"):
                path = canada/f"{site}-{run}.npz"
                with np.load(path, allow_pickle=False) as field:
                    if field["source"] != info["sha256"] or not str(field["member"]).endswith(
                        "/"+run
                    ):
                        raise ValueError("Changed Canadian flight")
                    add("field", path.stem, "cloud/"+site, "test", path,
                        sha256=info["sha256"], frames=len(field["time_ns"]),
                        images=int(field["image_count"]),
                        excluded="Local review only, training and distribution rights unconfirmed")
    for family, (site, part) in OUTDOOR.items():
        folder = reference/family
        if not present(folder):
            continue
        sources = json.loads((folder/"sources.json").read_bytes())
        paths = sorted(folder.glob("*.npz"))
        # The wind product has elapsed times only, not a verified UTC clock.
        expected = set(sources) - {"wind.zip"}
        archive = {"alpine": "soundings.zip", "circuits": "inav.zip"}.get(family)
        if archive:
            with zipfile.ZipFile(folder/archive) as z:
                if family == "circuits":
                    expected = {k for k in z.namelist()
                                if k.startswith("Speedybee DataSet/processed/telemetry/Lap")}
                else:
                    expected = {k for k in z.namelist() if k.endswith("_pprz.tab")
                                and "_p1_" not in k and "_p2_" not in k}
        if not expected or len(paths) != len(expected):
            raise ValueError(f"Unprepared {family} flights")
        members = set()
        for path in paths:
            with np.load(path, allow_pickle=False) as flight:
                member = str(flight["member"])
                key = archive or member
                meta = sources[key]
                t = flight["time_ns"]
                if (member not in expected or member in members
                        or meta["sha256"] != flight["source"]
                        or (np.diff(t) <= 0).any() or not np.isfinite(flight["position_m"]).all()):
                    raise ValueError(f"Invalid {family} flight")
                members.add(member)
                provenance = {}
                if family == "circuits":
                    provenance["position_source"] = str(flight["position_source"])
                    if provenance["position_source"] == "onboard":
                        provenance["excluded"] = "INAV estimate only, no GPS samples"
                    elif (provenance["position_source"] != "gps"
                          or "nav_residual_m" not in flight):
                        raise ValueError("Unverified INAV track")
                add("outdoor", family+"/"+path.stem, "site/"+site, part, path,
                    sha256=meta["sha256"], member=member, frames=len(t), doi=meta["doi"],
                    axes=flight["position_m"].shape[1],
                    flights=(int(len(np.unique(flight["flight_id"]))) if "flight_id" in flight
                             else None if family == "valley" else 1),
                    sensors=sorted(set(flight.files) & {"weather", "payload", "imu",
                                   "fix", "pressure", "range", "lidar", "pose", "inav", "speed"})
                    + (["gyro_accel"] if "gyro_accel_valid" in flight
                       and flight["gyro_accel_valid"].any() else []), **provenance)
    forest = reference / "forest"
    if (forest/"sources.json").is_file():
        for file, info in json.loads((forest/"sources.json").read_bytes()).items():
            if file == "index.bin":
                continue
            path = forest/(Path(file).stem+".npz")
            with np.load(path, allow_pickle=False) as clip:
                if clip["source"] != info["sha256"]:
                    raise ValueError("Changed flight clip")
                add("woodland", path.stem, "ctu/forest", "test", path,
                    sha256=info["sha256"], pairs=len(clip["rgb_depth"]),
                    excluded="research review only, redistribution terms unconfirmed")
    for kind, required in (("eth", 13), ("photos", 5), ("multiview", 7)):
        links = sorted((scenes/"links"/kind).glob("*.npz"))
        if len(links) < required:
            raise ValueError(f"Missing {kind} camera groups")
        for link in links:
            name = link.stem
            group = {"relief_2": "relief", "eth3d-facade": "facade"}.get(name, name)
            if group.startswith("tum-"):
                group = "munich"
            part = role(group, {"relief", "kitchen", "horizon-road", "pipes"},
                        {"facade", "room", "terrains", "playground"})
            if kind == "eth":
                path = scenes/"eth"/link.name
            elif kind == "multiview":
                path = scenes/"multiview.zip"
            else:
                path = root/"photos"/name/"views.json"
            info = coverage(kind, link, path)
            if name in {"tum-campus", "eth3d-facade"}:
                # Repeated photographs, with independent camera checks but not extra inputs.
                info["excluded"] = "subset of tum-downtown or ETH3D facade"
            add(kind, name, "place/"+group, part, path,
                links=link.relative_to(root).as_posix(), **info)
    buildings = []
    for region in ("buildings", "bavaria"):
        folder = scenes/region
        catalog = json.loads((folder/"sources.json").read_bytes())
        buildings.extend(folder/"tiles"/(k+".npz") for k in sorted(catalog))
    for path in buildings:
        name = path.stem
        with np.load(path.parent.parent/path.name, allow_pickle=False) as block:
            epsg = int(block["epsg"]) if "epsg" in block else 7415
            part = "test" if bool(block["test"]) else role(name, {
                "maastricht", "alkmaar", "kampen", "eindhoven", "hoorn", "emmen",
                "zaandam", "sneek", "venlo", "breda", "almere", "ede", "fuessen",
                "murnau", "miesbach", "ingolstadt", "sonthofen"
            }, set())
        with (np.load(path, allow_pickle=False) as tiles,
              (path.parent.parent/path.name).open("rb") as stream):
            if hashlib.file_digest(stream, "sha256").hexdigest() != tiles["source"]:
                raise ValueError("Roof targets no longer match source geometry")
            add("buildings", name, "place/"+name, part, path, sha256=str(tiles["source"]),
                epsg=epsg, origins=tiles["origin_xy"].tolist())
    for path in sorted((scenes/"streets").glob("*.npz")):
        if path.stem == "flevoland":
            # The full graph spans several roles. Expose only cropped context via city.blocks.
            continue
        add("streets", path.stem, "place/"+path.stem,
            role(path.stem, {"andorra"}, {"malta"}), path)
    path = root/"terrain/blocks.npz"
    with np.load(path, allow_pickle=False) as terrain:
        regions = terrain["region"]
        held, grid = terrain["test"], terrain["patch"]
        for xy in np.unique(regions, axis=0):
            group = "terrain/"+"-".join(map(str, xy))
            ix = np.flatnonzero((regions == xy).all(axis=1))
            if np.unique(held[ix]).size != 1:
                raise ValueError("Overlapping terrain splits")
            part = "test" if held[ix[0]] else "train"
            if part == "train" and split(group) == "validation":
                part = "validation"
            add("terrain", group, group, part, path, patches=ix.tolist(),
                tiles=np.unique(grid[ix]).tolist())
    for source in ("appearance", "aerial"):
        folder = scenes/source
        for key, info in sorted(json.loads((folder/"sources.json").read_bytes()).items()):
            group = re.sub(r"_\d+$", "", key)
            usage = {}
            if source == "appearance":
                kind = info["category"]
                path = folder / kind / (key+".zip")
                for prefix in ("newman", "school", "glasshouse", "autumn_forest",
                               "quiver_tree", "pine_sapling", "alkantstrand", "fir_sapling",
                               "courtyard", "Facade", "wood_floor"):
                    if group.startswith(prefix):
                        group = prefix
                part = split("asset/"+group)
            else:
                kind = info["kind"]
                if kind == "terrain":
                    kind = "landscape"
                    usage["excluded"] = "license not declared by source"
                usage["frames"] = info["frames"]
                path = folder / (key+".zip")
                part = role(key, {"traffic-uav0000305", "gradistei", "street-seq3",
                                  "street-seq5", "street-seq8", "street-seq14"},
                            {"traffic-uav0000339", "slanic"})
                if info.get("source_split") == "val":
                    part = "test"
            add(kind, key, source+"/"+group, part, path, sha256=info["sha256"], **usage)
    for kind in ("forest", "weather", "survey"):
        folder = scenes/kind
        for name, source in json.loads((folder/"sources.json").read_bytes()).items():
            if name == "masks":
                continue
            group = source.get("region", name)
            part = split(kind+"/"+group)
            if kind == "survey":
                part = role(group, {"japan", "peru"}, {"italy", "haiti"})
            if kind == "forest":
                part = role(group, {"nelder"}, {"natural"})
            path = folder/(name+".npz")
            with np.load(path, allow_pickle=False) as prepared:
                if prepared["source"] != source["sha256"]:
                    raise ValueError(f"Changed scene {name}")
            add(kind, name, kind+"/"+group, part, path, sha256=source["sha256"])
    indoor = scenes/"indoor/views.npz"
    with np.load(indoor, allow_pickle=False) as indoor_data:
        locations = indoor_data["location"]
        test = set(locations[indoor_data["question_view"][indoor_data["partition"] == "test"]])
        for place in np.unique(locations):
            part = "test" if place in test else "train"
            if part == "train" and split("nyu/"+place) == "validation":
                part = "validation"
            add("indoor", str(place), "nyu/"+str(place), part, indoor,
                views=np.flatnonzero(locations == place).tolist())
    validate(rows)
    target = root/"dataset.json"
    tmp = target.with_suffix(".building")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf8")
    tmp.replace(target)
    for name in sorted({r["dataset"] for r in rows}):
        print(name, Counter("excluded" if r.get("excluded") else r["split"]
                            for r in rows if r["dataset"] == name))


if __name__ == "__main__":
    if not __package__:
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--verify", action="store_true", help="Also rehash raw inputs")
    parser.add_argument("--preflight", action="store_true", help="Exercise all five data readers")
    options = parser.parse_args()
    if options.verify:
        verify(options.root)
    index(options.root)
    if options.preflight:
        preflight(options.root)
