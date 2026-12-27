"""Continuous neighbourhoods, language-guided routes and relative flight motion."""

import argparse
import gzip
import hashlib
import json
import re
from collections import Counter

import numpy as np

from training.data import city, dataset


def neighbourhoods(root, part, *, dutch=False):
    """Four by four measured tiles. North is up, the origin is the SW corner."""
    for row in dataset.select(root, "buildings", part):
        if dutch and row["epsg"] != 7415:
            continue
        tiles = {}
        for origin, roof in city.patches(root/row["path"]):
            if not np.isfinite(roof).all() or tuple(origin) in tiles:
                raise ValueError("Bad or duplicate roof tile")
            # Four-metre cells store coverage, highest roof AGL and roof slope.
            patches = roof.reshape(3, 32, 4, 32, 4)
            coverage = patches[0].mean((1, 3))
            height = patches[1].max((1, 3))
            slope = patches[2].sum((1, 3)) / np.maximum(1, patches[0].sum((1, 3)))
            tiles[tuple(origin)] = np.stack((coverage, height, slope))
        for x, y in sorted(tiles):
            keys = [(x+128*i, y+128*j) for j in reversed(range(4)) for i in range(4)]
            if all(k in tiles for k in keys):
                grid = np.stack([tiles[k] for k in keys]).reshape(4, 4, 3, 32, 32)
                yield row["item"], (x, y), grid.transpose(2, 0, 3, 1, 4).reshape(3, 128, 128)


def tokens(text):
    return re.findall(r"[a-z]+(?:'[a-z]+)?|[0-9]+|[\u4e00-\u9fff]|[.,!?]", text.lower())


def route(item):
    """Reject truncated or contradictory paths and preserve terminal stop."""
    path = np.asarray(item["reference_path"], dtype="f8")
    actions = np.asarray(item["actions"])
    if (len(path) < 3 or path.shape != (len(actions), 6) or not np.isfinite(path).all()
            or actions.ndim != 1 or actions.dtype.kind not in "iu"
            or actions[-1] != 0 or not np.isin(actions[:-1], range(1, 10)).all()
            or not np.allclose(path[0, :3], item["start_position"], atol=1e-4, rtol=0)
            or not np.allclose(path[-1, :3], item["goals"][0]["position"], atol=1e-4, rtol=0)):
        raise ValueError("Invalid route or goal")
    return path, actions


def directions(folder):
    """Separate entire simulator scenes, including all paraphrases of each path."""
    meta = json.loads((folder/"sources.json").read_bytes())
    paths, phrases, scenes = {}, set(), {}
    refs, indices, words, labels, offsets, positions, segments = [], [], [], [], [0], [], []
    skipped = Counter()
    for name in ("train.json", "heldout.json"):
        with (folder/name).open("rb") as fp:
            if hashlib.file_digest(fp, "sha256").hexdigest() != meta[name]["sha256"]:
                raise ValueError("Changed instruction collection")
        for entry in json.loads((folder/name).read_bytes())["episodes"]:
            scene, route_id = entry["scene_id"], entry["trajectory_id"]
            split = "test" if name == "heldout.json" else (
                "validation" if scene in {5, 14, 26} else "train")
            if scenes.setdefault(scene, split) != split:
                raise ValueError("Route scene crosses splits")
            if len(entry["actions"]) < 3:
                skipped["single step"] += 1
                continue
            path, actions = route(entry)
            text = " ".join(entry["instruction"]["instruction_text"].split())
            t = tokens(text)
            if len(t) < 8 or len(t) > 256 or len(set(t)) < 5:
                skipped["length or repetition"] += 1
                continue
            signature = " ".join(t)
            if signature in phrases:
                skipped["duplicate instruction"] += 1
                continue
            phrases.add(signature)
            identity = (scene, route_id)
            if identity not in paths:
                paths[identity] = len(positions)
                labels.append(actions.astype("u1"))
                positions.append(path.astype("f4"))
                offsets.append(offsets[-1]+len(path))
            index = paths[identity]
            if (not np.array_equal(labels[index], actions)
                    or not np.array_equal(positions[index], path.astype("f4"))):
                raise ValueError("Path changed across paraphrases")
            indices.append(index)
            refs.append(scene)
            segments.append(split)
            words.append(text)
    result = dict(source=[meta[name]["sha256"] for name in ("train.json", "heldout.json")],
                  instruction=words, split=segments, scene=refs, path=indices, offsets=offsets,
                  poses=np.concatenate(positions), actions=np.concatenate(labels))
    tmp = folder/"steps.building"
    with tmp.open("wb") as fp:
        np.savez_compressed(fp, **result)
    tmp.replace(folder/"steps.npz")
    print("Route instructions", Counter(segments), "paths", len(paths), "steps", offsets[-1],
          "excluded", skipped, flush=True)


def missions(folder, part):
    if part not in dataset.PARTS:
        raise ValueError("Invalid split")
    meta = json.loads((folder/"sources.json").read_bytes())
    with np.load(folder/"steps.npz", allow_pickle=False) as data:
        if data["source"].tolist() != [meta[k]["sha256"] for k in ("train.json", "heldout.json")]:
            raise ValueError("Changed routes")
        actions, poses, offsets = data["actions"], data["poses"], data["offsets"]
        texts, paths = data["instruction"], data["path"]
        for i in np.flatnonzero(data["split"] == part):
            k = paths[i]
            sl = slice(offsets[k], offsets[k+1])
            yield str(texts[i]), poses[sl], actions[sl]


def indoor(folder):
    """Pair spoken directions with human demonstrations. Retain failures as negatives."""
    known = json.loads((folder/"sources.json").read_bytes())

    def stream(name):
        path = folder/name
        with path.open("rb") as fp:
            if hashlib.file_digest(fp, "sha256").hexdigest() != known[name]["sha256"]:
                raise ValueError("Changed navigation source")
        with gzip.open(path) as fp:
            yield from map(json.loads, fp)

    nodes, scenes, seen, texts = {}, {}, set(), set()
    parts, scans, languages, ids, quality = [], [], [], [], []
    guides, actual, pointers, steps = [], [], [0], [0]
    words, offsets = bytearray(), [0]
    for part in ("train", "unseen"):
        followers = {}
        for record in stream(part+"-follower.jsonl.gz"):
            key = record["instruction_id"]
            if key in followers:
                raise ValueError("Ambiguous demonstration")
            followers[key] = record
        for guide in stream(part+"-guide.jsonl.gz"):
            key, scene = guide["instruction_id"], guide["scan"]
            demo = followers.pop(key, None)
            if (not demo or key in seen or guide["path"][0] != demo["path"][0]
                    or guide["split"] != ("train" if part == "train" else "val_unseen")):
                raise ValueError("Wrong start, split or instruction ID")
            seen.add(key)
            split = "test" if part == "unseen" else (
                "validation" if hashlib.sha256(scene.encode()).digest()[0] < 38 else "train")
            if scenes.setdefault(scene, split) != split:
                raise ValueError("Interior crosses data splits")
            text = " ".join(guide["instruction"].split())
            signature = hashlib.sha256(text.casefold().encode()).digest()
            if not text or signature in texts or len(guide["path"]) < 3:
                continue
            texts.add(signature)
            scores = demo["metrics"]
            values = [scores[k] for k in ("sr", "spl", "ndtw")]
            if values[0] not in (0, 1) or not all(0 <= v <= 1 for v in values):
                raise ValueError("Invalid demonstration quality")
            ids.append(key)
            words.extend(text.encode())
            offsets.append(len(words))
            scans.append(scene)
            parts.append(split)
            languages.append(guide["language"])
            quality.append(values)
            for path, flat, index in ((guide["path"], guides, pointers),
                                      (demo["path"], actual, steps)):
                flat.extend(nodes.setdefault(n, len(nodes)) for n in path)
                index.append(len(flat))
        if followers:
            raise ValueError("Unpaired demonstration")
    tmp = folder/"paths.building"
    with tmp.open("wb") as fp:
        np.savez_compressed(fp, instruction_id=ids, text=np.frombuffer(words, "u1"),
                            offsets=offsets, scene=scans, language=languages, split=parts,
                            quality=np.array(quality, "f4"), nodes=list(nodes),
                            guide=np.array(guides, "i4"), guide_offsets=pointers,
                            follower=np.array(actual, "i4"), follower_offsets=steps,
                            sources=[known[k]["sha256"] for k in sorted(known)])
    tmp.replace(folder/"paths.npz")
    print("RxR", Counter(parts), "languages", Counter(languages), "scenes", len(scenes),
          "success", int(sum(q[0] for q in quality)), "excluded", len(seen)-len(ids))


def demonstrations(folder, part, *, successful=True):
    """The node IDs refer to indoor viewpoints, never drone waypoints."""
    known = json.loads((folder/"sources.json").read_bytes())
    with np.load(folder/"paths.npz", allow_pickle=False) as data:
        if data["sources"].tolist() != [known[k]["sha256"] for k in sorted(known)]:
            raise ValueError("Changed indoor directions")
        if part not in dataset.PARTS:
            raise ValueError("Invalid data partition")
        packed, offsets = data["text"].tobytes(), data["offsets"]
        guide, g, demo, d = (data[k] for k in ("guide", "guide_offsets",
                                               "follower", "follower_offsets"))
        scores, languages = data["quality"], data["language"]
        for i in np.flatnonzero(data["split"] == part):
            if successful and not scores[i, 0]:
                continue
            text = packed[offsets[i]:offsets[i+1]].decode()
            yield text, languages[i], guide[g[i]:g[i+1]], demo[d[i]:d[i+1]], scores[i]


def displacement(obs):
    """Stereo scale and gyro-corrected optical flow, with no reference trajectory."""
    import cv2

    (left, right), (current, _) = obs["stereo"]
    dt = (obs["camera_ns"][1, 0]-obs["camera_ns"][0, 0])*1e-9
    blank = np.zeros(27)
    if not .075 <= dt <= .125:
        return blank
    pts = cv2.goodFeaturesToTrack(left, 120, .009, 5)
    if pts is None or len(pts) < 6:
        return blank
    settings = dict(winSize=(13, 13), maxLevel=2)
    good = np.ones(len(pts), bool)
    rig = obs["rig"]
    body = rig["body_from_camera_left"]
    relative = np.linalg.inv(rig["body_from_camera_right"]) @ body
    gyro = rig["body_from_imu_v100"][:3, :3] @ obs["imu"][:, :3].mean(0)
    turn = cv2.Rodrigues(-body[:3, :3].T @ gyro*dt)[0]
    lens, dist = rig["intrinsics"], rig["distortion"]
    left_rays = cv2.undistortPoints(pts, lens[0], dist[0])[:, 0].astype("f8")
    xyz = np.c_[left_rays, np.ones(len(pts))]
    # Initial optical positions from the calibrated rotations avoid confusing
    # the cameras' principal-point offset with physical disparity.
    for camera, image in ((0, current), (1, right)):
        guess = (xyz @ relative[:3, :3].T + relative[:3, 3]/10 if camera
                 else xyz @ turn.T)
        initial = cv2.projectPoints(guess, np.zeros(3), np.zeros(3),
                                    lens[camera], dist[camera])[0].astype("f4")
        q, ok, err = cv2.calcOpticalFlowPyrLK(left, image, pts, initial, **settings,
                                              flags=cv2.OPTFLOW_USE_INITIAL_FLOW)
        p, back, _ = cv2.calcOpticalFlowPyrLK(image, left, q, pts.copy(), **settings,
                                            flags=cv2.OPTFLOW_USE_INITIAL_FLOW)
        good &= ((ok[:, 0] > 0) & (back[:, 0] > 0) & (err[:, 0] < 25)
                 & (np.linalg.norm(p[:, 0]-pts[:, 0], axis=1) < .65))
        if good.sum() < 6:
            return blank
        rays = cv2.undistortPoints(q, lens[camera], dist[camera])[:, 0].astype("f8")
        if not camera:
            end = rays
            change = (end[good]-guess[good, :2]/guess[good, 2:])/dt
            blank[20:] = np.r_[np.median(abs(change), axis=0), np.median(change, axis=0),
                               np.percentile(np.linalg.norm(change, axis=1), [20, 50, 80])]
    p, q, end = left_rays[good], rays[good], end[good]
    homogeneous = cv2.triangulatePoints(np.eye(3, 4), relative[:3], p.T, q.T)
    xyz = homogeneous[:3]/np.where(abs(homogeneous[3]) > 1e-7, homogeneous[3], np.nan)
    other = relative[:3, :3] @ xyz + relative[:3, 3:]
    valid = ((xyz[2] > .7) & (xyz[2] < 35) & (other[2] > .5)
             & (np.linalg.norm(other[:2]/other[2]-q.T, axis=0) < .008))
    if valid.sum() < 5:
        return blank
    points = turn @ xyz[:, valid]
    flow = (points[:2]-end[valid].T*points[2])/dt
    # Two constraints per feature on the common camera translation. Downweight
    # correspondences with inconsistent depths or independent object motion.
    a = np.zeros((len(end[valid]), 2, 3))
    a[:, :, :2] = np.eye(2)
    a[:, :, 2] = -end[valid]
    weight = np.ones((len(a), 1))
    for _ in range(3):
        velocity = np.linalg.lstsq((a*weight[:, :, None]).reshape(-1, 3),
                                    (flow.T*weight).ravel(), rcond=1e-4)[0]
        residual = np.linalg.norm(a@velocity-flow.T, axis=1)
        weight = (1 / (1+(residual/.35)**2)**.5)[:, None]
    features = np.r_[velocity, abs(velocity), np.linalg.norm(velocity),
                     np.percentile(np.linalg.norm(flow, axis=0), [10, 25, 50, 75, 90]),
                     np.median(flow, 1), np.median(abs(flow), 1),
                     np.median(residual), weight.mean(), valid.mean(), len(a)/120]
    if np.isfinite(features).all():
        blank[:20] = np.clip(features, -12, 12)
    return blank


def range_rate(older, newer):
    """Observed radial changes in each lidar. Exclude repeated scans and missing beams."""
    output = []
    for name in ("horizontal", "vertical"):
        dt = (newer[name+"_ns"]-older[name+"_ns"])*1e-9
        before, after = (row[name+"_cm"][:, ::4].astype("f4") for row in (older, newer))
        ok = (before > 50) & (after > 50) & (before < 6500) & (after < 6500)
        if .04 < dt <= .6 and ok.sum() >= 80:
            rates = abs(before[ok]-after[ok])*(.01/dt)
            output.extend(np.percentile(rates, [15, 30, 45, 60, 75]).clip(0, 15))
        else:
            output.extend([0.]*5)
    return output


def motion(root, part):
    """Predict short-range prism speed. No absolute position, time or site in features."""
    import cv2

    cv2.setNumThreads(1)
    for record in dataset.select(root, "flight", part):
        previous = None
        history = []
        for obs, position in dataset.windows(root, record):
            now = obs["time_ns"]
            prior = previous
            previous = now, position
            if (not prior or prior[0] != obs["camera_ns"][0].max()
                    or not 80000000 < now-prior[0] < 120000000):
                history = [obs]
                continue
            then, last = prior
            imu = obs["imu"]
            features = np.concatenate((displacement(obs), range_rate(history[-1], obs),
                                       range_rate(history[0], obs), imu.mean(0), imu.std(0)))
            history = [*history[-3:], obs]
            yield features, np.linalg.norm(position-last)/((now-then)*1e-9)


def language(folder, part, vocab):
    """Predict action distributions in eight successive phases of an instruction."""
    for text, _, actions in missions(folder, part):
        ids = np.zeros(256, dtype="i4")
        terms = tokens(text)
        ids[:len(terms)] = [vocab.get(k, 1) for k in terms]
        # Ignore terminal stop. Short sequences leave some phases unobserved.
        phases = np.arange(len(actions)-1)*8//(len(actions)-1)
        target = np.zeros((8, 9), "f4")
        np.add.at(target, (phases, actions[:-1]-1), 1)
        yield ids, target / target.sum(1, keepdims=True).clip(min=1)


def reading(root, folder):
    """Train-only masked language examples. Do not treat walking as flight control."""
    with np.load(folder/"train.npz", allow_pickle=False) as mission:
        words = mission["vocabulary"]
    vocab = {word: i for i, word in enumerate(words)}
    examples = []
    for text, locale, _, _, _ in demonstrations(root/"routes/indoor", "train"):
        if not locale.startswith("en-"):
            continue
        ids = [vocab.get(word, 1) for word in tokens(text)]
        for i in range(0, len(ids), 256):
            part = ids[i:i+256]
            if sum(k > 1 for k in part) >= 8:
                examples.append(part+[0]*(256-len(part)))
    if not examples:
        raise ValueError("No usable direction tokens")
    with (folder/"reading.building").open("wb") as fp:
        np.savez_compressed(fp, x=np.array(examples, "i4"), vocabulary=words)
    (folder/"reading.building").replace(folder/"reading.npz")
    print("Train-only indoor reading examples", len(examples), flush=True)


def spectral(root, folder):
    """Two fields of view, no pixel correspondence. Positions are for negative mining only."""
    import cv2

    rgb, ir, log, time, pos = [], [], [], [], []
    ids = {}
    for kind, _, _, split, path, row in dataset.camera_rows(root/"reference"):
        if kind != "camera" or split != "train" or "log" not in row:
            continue
        with np.load(path, allow_pickle=False) as data:
            if row["log"] != data["log_sha256"] or row["sha256"] != data["source"]:
                raise ValueError("Changed camera pairing")
            clock, nav, roll = data["time_ns"], data["position_m"], data["camera_rpy"]
            visible, thermal = data["rgb"], data["thermal"]
            delta = abs((roll-data["thermal_rpy"]+180) % 360-180)
            last = -10**12
            for i, t in enumerate(clock):
                if t-last < 250000000 or delta[i].max() > 4 or roll[i, 1] > -45:
                    continue
                a = cv2.resize(visible[i], (128, 72), interpolation=cv2.INTER_AREA)
                b = cv2.resize(thermal[i], (100, 80), interpolation=cv2.INTER_AREA)
                if a.std() < 5 or b.std() < 5:
                    continue
                last = t
                rgb.append(a.transpose(2, 0, 1))
                ir.append(b[None])
                log.append(ids.setdefault(row["log"], len(ids)))
                time.append(t*1e-9)
                pos.append(nav[i])
    if len(rgb) < 16:
        raise ValueError("Insufficient paired observations")
    with (folder/"paired.building").open("wb") as fp:
        np.savez_compressed(fp, x=np.stack(rgb), thermal=np.stack(ir), flight=log,
                            seconds=np.float32(time), position=np.float32(pos-np.mean(pos, axis=0)))
    (folder/"paired.building").replace(folder/"paired.npz")
    print("Paired training views", len(rgb), "distinct logs", len(ids))


def prepare(root, folder, objective, *, dutch=False):
    folder.mkdir(exist_ok=True, parents=True)
    info = {}
    if objective == "mission":
        counts = Counter(t for s, _, _ in missions(root/"routes", "train") for t in tokens(s))
        terms = [k for k, count in counts.most_common(8190) if count >= 3]
        info["vocabulary"] = ["<pad>", "<unknown>", *terms]
        vocab = {k: i+2 for i, k in enumerate(terms)}
    elif objective == "vision":
        classes = [3, 4, 5, 11, 19, 21, 28, 36, 59, 83, 88, 144, 157]
        with np.load(root/"scenes/indoor/views.npz") as data:
            lookup = np.zeros(len(data["classes"])+1, "u1")
            lookup[classes] = np.arange(1, len(classes)+1)
            info["classes"] = ["other"] + data["classes"][np.array(classes)-1].tolist()
    elif objective == "world":
        info.update(source="3DBAG by 3D geoinformation research group and 3DGI, "
                    "https://3dbag.nl, CC BY 4.0 https://creativecommons.org/licenses/by/4.0/",
                    derived="4m coverage, metres AGL, slope, 512m continuous neighbourhoods")
        if not dutch:
            info["source"] += (" and Bayerische Vermessungsverwaltung, LoD2, CC BY 4.0, "
                               "https://geodaten.bayern.de/opengeodata/OpenDataDetail.html?pn=lod2")
    for part in dataset.PARTS:
        if objective == "world":
            windows = [x for _, _, x in neighbourhoods(root, part, dutch=dutch)]
            x = np.stack(windows)
            x[:, 1] = np.log1p(x[:, 1].clip(0, 100)) / np.log(101)
            x[:, 2] = x[:, 2].clip(0, 90)/90
            arrays = dict(x=np.rint(x*255).astype("u1"))
        elif objective == "vision":
            rgb, d, labels, _ = zip(*dataset.rooms(root, part), strict=True)
            arrays = dict(x=np.stack(rgb).transpose(0, 3, 1, 2),
                          depth=np.nan_to_num(np.stack(d), nan=0, posinf=0, neginf=0),
                          labels=lookup[np.stack(labels)])
        else:
            pairs = (language(root/"routes", part, vocab) if objective == "mission"
                     else motion(root, part))
            x, y = zip(*pairs, strict=True)
            arrays = dict(x=np.stack(x), y=np.asarray(y, "f4"))
            if objective == "localization":
                if part == "train":
                    info.update(mean=arrays["x"].mean(0), std=arrays["x"].std(0).clip(min=1e-4))
                arrays["x"] = ((arrays["x"]-info["mean"])/info["std"]).clip(-8, 8).astype("f4")
        if not len(arrays["x"]) or any(not np.isfinite(v).all() for v in arrays.values()):
            raise ValueError(f"Invalid training array in {part}")
        path = folder/f"{part}.npz"
        with path.with_suffix(".building").open("wb") as fp:
            np.savez_compressed(fp, **arrays, **info)
        path.with_suffix(".building").replace(path)
        print(objective, part, arrays["x"].shape, flush=True)
    if objective == "mission" and (root/"routes/indoor/paths.npz").exists():
        reading(root, folder)
    if objective == "vision" and any(
            "log" in row for row in dataset.select(root, "camera", "train")):
        spectral(root, folder)


if __name__ == "__main__":
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("tasks", nargs="+", choices=["mission", "localization", "world", "vision"])
    parser.add_argument("--dutch", action="store_true", help="3DBAG only for comparison")
    args = parser.parse_args()
    for task in args.tasks:
        prepare(args.root, args.cache/task, task, dutch=args.dutch)
