"""Distil collision-aware local manoeuvres for the offline flight simulator."""

import argparse
import hashlib
import json
from pathlib import Path

import torch
from torch import nn


def examples(n, device, walls=False, independent=False):
    """A 25-beam scanner sees a mixture of static and moving cylinders.

    The target uses the future obstacle positions, which are hidden from the
    student. Camera features simulate uncertain boundary support and centring.
    """
    a = torch.arange(-12, 13, device=device) * 0.105
    ux, uy = a.sin(), a.cos()
    r = torch.rand(9, n, 7, 1, device=device)
    x = (r[0] - 0.5) * 30
    y = r[1] * 31 + 2
    radius = 0.4 + r[2] * 3
    y = torch.maximum(y, radius + 1)
    vx = (r[3] - 0.5) * (r[4] < 0.25) * 6
    speed = 10 * r[5, :, 0]
    vy = (r[6] - 0.5) * (r[4] < 0.25) * 7 - speed[:, None]

    def scan(t):
        px, py = x + vx * t, y + vy * t
        project = px * ux + py * uy
        disc = radius.square() - (px * uy - py * ux).square()
        d = (project - disc.clamp_min(0).sqrt()).clamp(0.5, 32)
        return torch.where((disc > 0) & (project > 0), d, 32).amin(1)

    def bands(d):
        return d.reshape(n, 5, 5).amin(2)

    now = (scan(0) * 2).ceil() / 2
    prev = (scan(-0.2) * 2).ceil() / 2
    risk = bands(torch.minimum(now, scan(0.42) + speed * 0.22))
    horizon = (4 + speed * 1.6).clamp_min(8)
    ranges = (bands(now) / horizon).clamp_max(1)
    closing = ((bands(prev)[:, 2:3] - bands(now)[:, 2:3]) / 2).clamp(0, 1)
    closing *= r[8, :, 0] > 0.15
    heading = r[7, :, 0] * 2 - 1
    support = r[8, :, 1] * (r[8, :, 2] > 0.35)
    balance = (r[8, :, 3] * 2 - 1) * support
    inputs = torch.cat([ranges, heading, speed / 10, closing, support, balance], 1)
    free = (risk / horizon).clamp_max(1)
    if walls:
        # Openings in extended walls are rare among seven independent cylinders.
        # Include contiguous blocked sectors and mirrored side exits. On these
        # stationary scenes future clearance can only shrink with closing speed.
        rows = n // 8
        boundary = torch.randint(1, 3, (rows, 1), device=device)
        index = torch.arange(5, device=device)[None]
        right_exit = torch.rand(rows, 1, device=device) < 0.5
        open_side = torch.where(right_exit, index >= 5 - boundary, index < boundary)
        gap = torch.rand(rows, 1, device=device) * .65 + .09
        ranges[:rows] = torch.where(open_side, 1., gap)
        clear = (gap - speed[:rows] * .18 / horizon[:rows]).clamp_min(0)
        free[:rows] = torch.where(open_side, 1., clear)
        if independent:
            # Fresh acquisition, noisy approach estimates and stationary
            # walls must appear at the same speeds as established tracking.
            motion = torch.rand((rows, 1), device=device)
            closing[:rows] = torch.where(motion < .25, 0., (motion-.25)/.75)
        else:
            closing[:rows] = (speed[:rows] * .1).clamp(0, 1)
        inputs[:rows, :5] = ranges[:rows]
        inputs[:rows, 7:8] = closing[:rows]
    left, right = free[:, :2].mean(1, keepdim=True), free[:, 3:].mean(1, keepdim=True)
    front = free[:, 2:3]
    steer = (right - left) * (1 - front) - balance * 0.19 * (1 - front)
    move = front * (1 - 0.24 * support * (1 - front)) - 0.12 * closing
    throttle = (0.24 + 0.82 * move - 0.15 * heading.abs()).clamp(0.24, 1)
    target = torch.cat([(steer + heading * 0.12).clamp(-1, 1), throttle], 1)
    return inputs, target


def quantize(model):
    weights = []
    with torch.no_grad():
        for layer in model:
            if isinstance(layer, nn.Linear):
                matrix = torch.cat([layer.weight, layer.bias[:, None]], dim=1)
                quant = (matrix * 4096).round().int()
                weights.append(quant.tolist())
                layer.weight.copy_(quant[:, :-1] / 4096)
                layer.bias.copy_(quant[:, -1] / 4096)
    return weights


def identify(sources: list[Path], output: Path, steps: int, wide=False):
    """Train a pixel-only classifier. World identifiers only determine the partition."""
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    torch.manual_seed(207)
    rows = []
    worlds = set()
    for source in sources:
        with source.open(encoding="utf8") as stream:
            captured = [json.loads(row) for row in stream]
        ids_in_file = {row[0] for row in captured}
        if not ids_in_file or worlds.intersection(ids_in_file):
            raise ValueError("Empty or overlapping landmark capture")
        worlds.update(ids_in_file)
        rows.extend(captured)
    ids, labels, cells = zip(*rows, strict=True)
    raw = torch.tensor(cells, device=device, dtype=torch.float32).reshape(len(ids), 9, 12, 5)
    y = torch.tensor(labels, device=device)
    if not torch.isfinite(raw).all() or y.min() < 0 or y.max() > 4:
        raise ValueError("Invalid image measurements")
    # Whole, independently seeded worlds. Every block of eight covers all subjects.
    part = torch.tensor([i//8 % 11 for i in ids], device=device)
    fit, valid, test = part < 8, part == 8, part > 8
    for mask in (fit, valid, test):
        if len(y[mask].unique()) != 5:
            raise ValueError("Missing landmark class in a split")
    x = raw.clone()
    # Match the browser's 108-cell luminance mean exactly, including on
    # CPU runtimes that reduce interleaved channel strides incorrectly.
    means = x.new_tensor([sum(row[::5]) / 108 for row in cells])
    x[..., 0] -= means[:, None, None]
    x /= x.new_tensor([64, 48, 48, 24, 24])
    x.clamp_(-3, 3)
    train = torch.cat([x[fit], x[fit].flip(2)]).flatten(1)
    truth = y[fit].repeat(2)
    hidden = 96 if wide else 48
    net = nn.Sequential(nn.Linear(540, hidden), nn.Tanh(), nn.Dropout(.2),
                        nn.Linear(hidden, 5)).to(device)
    optimizer = torch.optim.AdamW(net.parameters(), lr=.002)
    best = float("inf")
    sample = x[valid].flatten(1)
    for step in range(steps):
        batch = torch.randint(len(train), (96,), device=device)
        values = train[batch] + torch.randn_like(train[batch]) * .035
        if wide:
            # Vary contrast and colour response consistently across the image.
            gain = torch.empty(len(batch), 1, 5, device=device).uniform_(.84, 1.16)
            values = (values.view(len(batch), -1, 5) * gain).clamp_(-3, 3).flatten(1)
        loss = nn.functional.cross_entropy(net(values), truth[batch])
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        if (step+1) % 25 == 0:
            net.eval()
            with torch.no_grad():
                score = nn.functional.cross_entropy(net(sample), y[valid]).item()
                if score < best:
                    best = score
                    weights = {k: v.clone() for k, v in net.state_dict().items()}
            net.train()
    net.load_state_dict(weights)
    net.eval()
    layers = quantize(net)
    with torch.no_grad():
        for split, mask in (("validation", valid), ("test", test)):
            a = net(x[mask].flatten(1)).softmax(1)
            b = net(x[mask].flip(2).flatten(1)).softmax(1)
            score, prediction = torch.minimum(a, b).max(1)
            found = (prediction > 0) & (score >= .88)
            target = y[mask]
            correct = found & (prediction == target)
            print(split, "frames", len(target), "accepted", found.sum().item(),
                  "correct", correct.sum().item(), "positive", (target > 0).sum().item(),
                  "by class", torch.bincount(target[correct], minlength=5).tolist())
            if correct.sum() < .95*found.sum() or correct.sum() < .55*(target > 0).sum():
                raise ValueError("Unreliable landmark predictions")
    output.write_text(json.dumps(layers, separators=(",", ":"))+"\n", encoding="utf8", newline="\n")


def optics(sources: list[Path], output: Path, steps: int, resume=False, patience=0, wide=False):
    """Learn three obstacle probabilities from 96x54 onboard RGB and simultaneous range.

    One JSON line per frame: [scene, station, retina(), distances, seasonal?, sceneKey?].
    Use standard optics. Rows with scene index >= 5 are held out of both fits.
    Separate weather captures without a flag can follow the primary file.
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(905)
    state = output.with_suffix(".pt")
    if not resume and (state.exists() or output.exists()):
        raise FileExistsError("Select a fresh output or use --resume")
    captures, fingerprints = [], []
    for source in sources:
        raw = source.read_bytes()
        fingerprints.append(hashlib.sha256(raw).hexdigest())
        captures.append([json.loads(line) for line in raw.splitlines()])
    if len(set(fingerprints)) != len(sources):
        raise ValueError("Repeated capture file")
    identity = (fingerprints, steps, device) + (("station", patience) if patience else ())
    if wide:
        identity += ("wide",)
    prior = torch.load(state, map_location="cpu", weights_only=True) if resume else None
    if prior and prior["identity"] != identity:
        raise ValueError("Cannot resume after changing input, schedule or device")
    rows = [row for capture in captures for row in capture]
    if not rows or not all(
        len(row) in (4, 5, 6)
        and len(row[2]) == 192
        and len(row[3]) == 3
        and type(row[0]) is int
        and row[0] >= 0
        and type(row[1]) is int
        and row[1] >= 0
        for row in rows
    ):
        raise ValueError("Expected RGB cells and three measured distances per frame")
    if not any(row[0] >= 5 for row in rows) or not any(row[0] < 5 for row in rows):
        raise ValueError("Training and held-out scenes are both required")
    groups = {}
    for row in rows:
        if len(row) == 6:
            key = row[5]
            if (
                not isinstance(key, str)
                or not key
                or groups.setdefault(key, row[0] >= 5) != (row[0] >= 5)
            ):
                raise ValueError("Invalid scene key or scene shared across the split")
    if groups:
        if any(len(row) != 6 for row in rows):
            raise ValueError("Do not mix legacy captures with identified scenes")
        stations = {}
        for row in rows:
            key = (row[5], row[1])
            stations[key] = stations.get(key, 0) + 1
        if any(n != 10 for n in stations.values()):
            raise ValueError("Each camera station needs ten distinct heading slots")
        print("Unique worlds", len(groups), "stations", len(stations))
    if not groups:
        print("Legacy scene IDs only. Do not treat this as independent map validation.")
    frame = torch.tensor([r[2] for r in rows], device=device).float().reshape(-1, 12, 16)
    x = torch.stack([frame[:, i : i + 6] for i in (0, 3, 6)], 1).flatten(0, 1)
    x = (x / 128 - 1).flatten(1)
    depth = torch.tensor([r[3] for r in rows], device=device).flatten()
    if not ((frame >= 0) & (frame <= 255)).all() or not ((depth > 0) & depth.isfinite()).all():
        raise ValueError("Invalid pixel statistics or non-positive range")
    y = (depth < 12).float()
    test = torch.tensor([r[0] >= 5 for r in rows], device=device).repeat_interleave(3)
    # Validate across all training climates. Keep a station's ten headings
    # together and reserve entire unseen worlds for the separate final test.
    development = [r[0] < 5 and bool(patience) and r[1] % 7 == 1 for r in rows]
    validation = torch.tensor(development, device=device).repeat_interleave(3)
    train = (~test & ~validation).nonzero().flatten()
    if patience and (not groups or not validation.any() or not len(train)):
        raise ValueError("Early stopping requires identified fit and validation scenes")
    valid = x[validation]
    flipped = valid.reshape(-1, 6, 16).flip(1).flatten(1)

    def fit(candidates, iterations, augment):
        torch.manual_seed(905)
        width, neck = (128, 48) if wide else (48, 16)
        model = nn.Sequential(
            nn.Linear(96, width), nn.Tanh(), nn.Linear(width, neck), nn.Tanh(), nn.Linear(neck, 1)
        ).to(device)
        optimizer = torch.optim.AdamW(model.parameters(), lr=0.003, weight_decay=0.007)
        decay = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, iterations)
        start, stale, best, chosen = 0, 0, float("inf"), None
        if prior and prior["augment"] == augment:
            model.load_state_dict(prior["model"])
            optimizer.load_state_dict(prior["optimizer"])
            decay.load_state_dict(prior["decay"])
            start = prior["step"]
            if patience:
                stale, best, chosen = prior["stale"], prior["best"], prior["chosen"]
        for step in range(start, iterations):
            if patience and stale >= patience:
                break
            if not step % 512:
                torch.manual_seed(451000 + step + int(augment))
            index = candidates[torch.randint(len(candidates), (256,), device=device)]
            batch = x[index].reshape(-1, 6, 16)
            if step % 2:
                batch = batch.flip(1)
            if augment:
                # Simulate a frame-wide exposure adjustment and small channel shifts.
                # Contrast scales with gain but never receives an RGB offset.
                gain = 0.91 + 0.18 * torch.rand((len(batch), 1, 1, 1), device=device)
                bias = torch.randn((len(batch), 1, 1, 4), device=device) * 0.035
                bias[..., 3] = 0
                patch = (batch.reshape(-1, 6, 4, 4) + 1) * gain - 1 + bias
                batch = patch.clamp(-1, 1).flatten(1) + 0.018 * torch.randn_like(x[index])
            else:
                batch = batch.flatten(1) + 0.023 * torch.randn_like(x[index])
            logits = model(batch).flatten()
            # Missed close returns are more costly than cautious slowdown.
            weight = 1 + 0.45 * y[index] if augment else None
            loss = nn.functional.binary_cross_entropy_with_logits(logits, y[index], weight=weight)
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            decay.step()
            if not (step + 1) % 512 or step + 1 == iterations:
                if not loss.isfinite():
                    raise ArithmeticError("Nonfinite visual loss")
                if patience:
                    with torch.no_grad():
                        probs = ((model(valid) + model(flipped)) * 0.5).flatten().sigmoid()
                        error = (y[validation] - probs).square().mean().item()
                    if error < best - 0.00001:
                        best, stale = error, 0
                        chosen = {
                            k: v.detach().cpu().clone() for k, v in model.state_dict().items()
                        }
                    else:
                        stale += 1
                    print(
                        "weather" if augment else "daylight",
                        step + 1,
                        "validation",
                        round(error, 6),
                        "stale",
                        stale,
                        flush=True,
                    )
                tmp = state.with_suffix(".partial")
                torch.save(
                    dict(
                        identity=identity,
                        step=step + 1,
                        augment=augment,
                        model=model.state_dict(),
                        optimizer=optimizer.state_dict(),
                        stale=stale,
                        best=best,
                        chosen=chosen,
                        decay=decay.state_dict(),
                        standard=None if not augment else plain,
                    ),
                    tmp,
                )
                tmp.replace(state)
        if chosen is not None:
            model.load_state_dict(chosen)
        weights = quantize(model)
        with torch.no_grad():
            raw = x[test]
            mirror = raw.reshape(-1, 6, 16).flip(1).flatten(1)
            probability = ((model(raw) + model(mirror)) * 0.5).flatten().sigmoid()
        return weights, probability

    # Identified shards carry weather flags. Legacy files label only the
    # first capture as daylight.
    standard = [
        j
        for j, row in enumerate(rows if groups else captures[0])
        if row[0] < 5 and not development[j] and (len(row) == 4 or not row[4])
    ]
    daylight = (
        torch.tensor(standard, dtype=torch.long, device=device)[:, None] * 3
        + torch.arange(3, device=device)
    ).flatten()
    if not len(daylight):
        raise ValueError("The first capture must include training scenes")
    if prior and prior["augment"]:
        plain = prior["standard"]
        raw = x[test]
        mirror = raw.reshape(-1, 6, 16).flip(1).flatten(1)

        def logits(data):
            for i, layer in enumerate(plain):
                w = torch.tensor(layer, device=device) / 4096
                data = data @ w[:, :-1].T + w[:, -1]
                if i + 1 < len(plain):
                    data = data.tanh()
            return data

        a = ((logits(raw) + logits(mirror)) * 0.5).flatten().sigmoid()
    else:
        plain, a = fit(daylight, max(1, steps * 2 // 3), False)
    adaptive, b = fit(train, steps, True)
    members = [plain, adaptive]
    with torch.no_grad():
        probability = (a + b) * 0.5
        truth = y[test]
        baseline = (truth - y[train].mean()).square().mean().item()
        score = (truth - probability).square().mean().item()
        positives = probability > 0.65
        precision = (truth * positives).sum().item() / max(1, positives.sum().item())
        recall = (truth * positives).sum().item() / max(1, truth.sum().item())
        print(
            device,
            "frames",
            len(rows),
            "holdout",
            len(truth) // 3,
            "Brier",
            score,
            "baseline",
            baseline,
            "precision",
            precision,
            "recall",
            recall,
        )
        if not (score < 0.8 * baseline and precision > 0.68 and recall > 0.4):
            raise ValueError("Visual proximity model failed scene holdout")
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(members, separators=(",", ":")) + "\n", encoding="utf8")
    tmp.replace(output)


def district(n, device):
    """Distil neighbourhood suitability over spatially correlated land-use fields."""
    x = torch.rand(n, 8, device=device)
    belt, reach, moisture, slope, street, density, trees, urban = x.unbind(1)
    trees = (trees > 0.68).float()
    urban = (urban > 0.55).float() * (1 - trees)
    x[:, 6], x[:, 7] = trees, urban
    return x, suitability(x)


def suitability(x):
    belt, reach, moisture, slope, street, density, trees, urban = x.unbind(1)
    build = street * (0.45 + 0.55 * density) - 0.7 * slope.square() - 0.6 * moisture.square()
    forest = moisture * (1 - 0.35 * slope) + (1 - density) * 0.25 - 0.4 * street
    region = (1 - (belt - reach).abs()).square()
    score = region * 0.63 + 0.37 * (
        trees * forest + (1 - trees) * build + urban * (street - 0.5) * 0.55
    )
    return score[:, None]


def neighbourhoods(source, device, *, grouped=False):
    """Reconstruct the renderer's land-use probes for independent groups of briefs."""
    pools = {part: [] for part in ("fit", "validation", "test")}
    seen, seeds = set(), set()
    signatures = {}
    for path in source if isinstance(source, list) else [source]:
        records = path.read_text(encoding="utf8").splitlines()
        for line in records:
            row = json.loads(line)
            seed, text = row["seed"], row["prompt"]
            if (seed in seeds or text in seen or not text.strip() or len(row["profile"]) != 64
                    or row["split"] not in pools or not row["families"]
                    or not all(type(h) is int and h >= 0 for h in row["profile"])):
                raise ValueError("Repeated scene or missing height profile")
            seen.add(text)
            seeds.add(seed)
            # Multiple natural-language prompts (including translations) can
            # produce the same spatial inputs. Keep the complete family intact.
            signature = json.dumps([row[k] for k in
                ("cover", "relief", "water", "street", "families")], allow_nan=False)
            part = row["split"]
            if grouped:
                bucket = int(hashlib.sha256(signature.encode()).hexdigest()[:8], 16) % 10
                part = "test" if bucket == 0 else "validation" if bucket == 1 else "fit"
            signatures.setdefault(signature, set()).add(part)
            for reach, family in row["families"]:
                pools[part].append(
                    [
                        row["u"] * 96,
                        row["v"] * 96,
                        seed % 991,
                        seed % 91,
                        row["water"],
                        row["relief"],
                        row["street"],
                        row["cover"],
                        reach,
                        float(family == "grove"),
                        float(family == "city"),
                    ]
                )
    print("Layout briefs", len(seen), "motifs", {k: len(v) for k, v in pools.items()})
    print("Spatial families", len(signatures), "shared across partitions",
          sum(len(parts) > 1 for parts in signatures.values()))
    if not all(pools.values()):
        raise ValueError("Missing scene partition")
    pools = {k: torch.tensor(v, device=device) for k, v in pools.items()}
    if any(not pool.isfinite().all() for pool in pools.values()):
        raise ValueError("Nonfinite scene parameter")

    def generate(n, part):
        pool = pools[part]
        x, y, angle, drift, water, relief, street, cover, reach, trees, urban = pool[
            torch.randint(len(pool), (n,), device=device)
        ].unbind(1)
        x = x + torch.rand(n, device=device) * 96 - 48
        y = y + torch.rand(n, device=device) * 96 - 48
        belt = 0.5 + 0.27 * torch.sin(x / 147 + angle) + 0.23 * torch.cos(y / 116 + x / 218)
        wet = water * (0.55 + 0.45 * torch.cos(y / 73 + drift))
        grade = relief * (0.5 + 0.5 * torch.sin(x / 68 + y / 52))
        road = street * (0.6 + 0.4 * torch.cos(x / 32))
        data = torch.stack([belt, reach, wet, grade, road, cover, trees, urban], 1)
        return data, suitability(data)

    return generate


def relocalize(n, device, structured=False):
    """Range fans in rectangular rooms with viewpoint jitter, clutter and missing rays."""
    a = torch.arange(-12, 13, device=device) * 0.105
    r = torch.rand(n, 15, device=device)
    walls = 1.4 + r[:, :4] * 22
    same = r[:, 4] > 0.5
    yaw = r[:, 5:6] * 6.28
    turn = (r[:, 6:7] - 0.5) * 0.24
    dx, dy = ((r[:, 7:9] - 0.5) * 0.85).unbind(1)
    other = torch.where(same[:, None], walls, 1.4 + r[:, 9:13] * 22)
    other = other + torch.stack([dx, -dx, dy, -dy], 1)

    if structured:
        # Local poles are fixed in the world, not in the camera. Translate
        # and rotate the second sweep before adding a transient occluder.
        poles = torch.rand((2, n, 5, 3), device=device)
        poles[1] = torch.where(same[:, None, None], poles[0], poles[1])
        extent = torch.rand((n, 1), device=device)
        reach = torch.where(extent < .65, 36., 10 + 26 * (extent - .65) / .35)
        old = torch.where(torch.rand_like(reach) < .8, reach, 36.)

    def sweep(room, heading, index, limit):
        angles = a + heading
        u, v = angles.cos(), angles.sin()
        rays = torch.stack([u, -u, v, -v], 1)
        depth = (room[:, :, None] / rays.clamp_min(0.001)).amin(1)
        if structured:
            angle, radius, width = poles[index].unbind(-1)
            theta = angle * 6.283185
            px = (radius * 14 + 2) * theta.cos() + index * dx[:, None]
            py = (radius * 14 + 2) * theta.sin() + index * dy[:, None]
            along = px[:, :, None] * u[:, None] + py[:, :, None] * v[:, None]
            side = py[:, :, None] * u[:, None] - px[:, :, None] * v[:, None]
            disc = (width[:, :, None] + .18).square() - side.square()
            hits = torch.where((along > 0) & (disc > 0), along - disc.relu().sqrt(), 36.)
            depth = torch.minimum(depth, hits.amin(1))
            depth = (depth * 2).ceil() / 2
        noise = torch.randn_like(depth) * 0.07
        hide = torch.rand_like(depth) < 0.07
        return torch.where(hide, limit, torch.minimum((depth + noise).clamp_min(.25), limit))

    if not structured:
        old = reach = torch.full((n, 1), 32., device=device)
    first, second = sweep(walls, yaw, 0, old), sweep(other, yaw + turn, 1, reach)
    second = torch.where(
        (a - (r[:, 13:14] - 0.5) * 2).abs() < 0.19,
        torch.minimum(second, r[:, 14:15] * 15 + 1),
        second,
    )
    if structured:
        # Fog or an empty ray is not a shared landmark. Preserve both
        # evidence of agreement and evidence of an asymmetric disappearance.
        limit = torch.minimum(old, reach) - .1
        overlap = (first < limit) & (second < limit)
        delta = ((first - second).abs() / 3).clamp_max(1)
        missing = (first < limit) ^ (second < limit)
        features = [delta * overlap, overlap.float(), missing.float()]
        x = torch.cat([v.reshape(n, 5, 5).mean(2) for v in features] + [turn.abs() / .12], 1)
        return x, same.float()[:, None]
    delta = ((first - second).abs() / 3).clamp_max(1)
    x = torch.cat(
        [
            delta.view(n, 5, 5).mean(2),
            turn.abs() / 0.12,
            ((first < 31.9) & (second < 31.9)).float().mean(1, keepdim=True),
        ],
        1,
    )
    return x, same.float()[:, None]


def landmarks(n, device):
    return relocalize(n, device, structured=True)


def approach_rows(files, temporal=False):
    """Predict an impact within 1.2 s with the current stick held.

    Keep whole runs separate. Intervened flights are counterfactuals with
    unknown outcomes. They must not teach that a braking manoeuvre was safe
    without the intervention. Censor the final 1.2 s of uncompleted runs.
    """
    import numpy as np

    groups = {name: [] for name in ("fit", "validation", "test")}
    seen = set()
    impacts = 0
    for file in files:
        with file.open(encoding="utf8") as rows:
            for line in rows:
                seed, manual, result, frames = json.loads(line)
                if (
                    seed in seen
                    or not isinstance(manual, bool)
                    or result not in ("impact", "brake", "clear")
                ):
                    raise ValueError("Duplicate flight or invalid outcome")
                seen.add(seed)
                if not manual or result == "brake":
                    continue
                bucket = (seed // 10) % 10
                part = "test" if bucket == 0 else "validation" if bucket == 1 else "fit"
                impact = result == "impact"
                impacts += int(impact)
                scan = np.asarray(frames, dtype=np.float32)
                if scan.ndim != 2 or scan.shape[1] != 8 or not np.isfinite(scan).all():
                    raise ValueError("Expected five range bands and three motion channels")
                if (scan[:, :5] <= 0).any() or (scan[:, 5] < 0).any() or scan[:, 7].any():
                    raise ValueError("Invalid manual scan or intervention")
                limit = len(scan) if impact else len(scan) - 6
                if limit < 1:
                    continue
                x = scan[:limit, :6] / np.array([2000.0] * 5 + [1000.0], dtype=np.float32)
                y = (np.arange(limit) >= len(scan) - 6).astype(np.float32)
                x = np.minimum(x, 1)
                if temporal:
                    # 24 physics ticks = 200 ms. Never bridge a launch, split
                    # or data file. Keep both windows on the same trajectory.
                    if limit < 2:
                        continue
                    x, y = np.column_stack([x[1:], x[:-1]]), y[1:]
                groups[part].append(np.column_stack([x, y]))
    if not all(groups.values()):
        raise ValueError("Missing episode split")
    return {k: np.concatenate(v) for k, v in groups.items()}, len(seen), impacts


def approaches(files, device, temporal=False):
    groups, runs, impacts = approach_rows(files, temporal)
    pools = {k: torch.tensor(v, device=device) for k, v in groups.items()}
    print(
        "Approach flights",
        runs,
        "manual impacts",
        impacts,
        "fit/validation/test frames",
        *[len(v) for v in pools.values()],
    )

    def generate(n, part):
        data = pools[part]
        if part == "fit":
            data = data[torch.randint(len(data), (n,), device=device)]
        return data[:, :-1], data[:, -1:]

    return generate


def paired(model, x):
    """Match the two reflected evaluations in the flight worker."""
    mirror = x.clone()
    mirror[:, :5] = x[:, :5].flip(1)
    mirror[:, 5] *= -1
    mirror[:, 9] *= -1
    a, b = model(torch.cat([x, mirror])).chunk(2)
    return torch.stack([(a[:, 0] - b[:, 0]) * .5, (a[:, 1] + b[:, 1]) * .5], 1)


def train(
    output: Path,
    steps: int,
    task="guidance",
    resume=False,
    baseline=None,
    patience=0,
    scenes=None,
    flights=None,
    wide=False,
    mirror=False,
    stream=0,
):
    if not 0 <= stream < 1024:
        raise ValueError("Invalid training stream")
    if mirror and (task != "guidance" or not wide or steps % 16):
        raise ValueError("Mirrored guidance requires complete wide batches")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    generate = {"guidance": examples, "layout": district, "revisit": relocalize,
                "landmarks": landmarks}.get(task)
    state = output.with_suffix(".pt")
    prior = torch.load(state, map_location="cpu", weights_only=True) if resume else None
    if (prior and isinstance(scenes, list) and len(scenes) == 1
            and isinstance(prior.get("dataset"), str)):
        # A legacy checkpoint uses the original split. Keep its validation set fixed.
        scenes = scenes[0]
    if isinstance(scenes, list):
        dataset = ("spatial", *(hashlib.sha256(f.read_bytes()).hexdigest() for f in scenes))
    else:
        dataset = hashlib.sha256(scenes.read_bytes()).hexdigest() if scenes else None
    probes = neighbourhoods(scenes, device, grouped=isinstance(scenes, list)) if scenes else None
    if flights:
        dataset = tuple(hashlib.sha256(f.read_bytes()).hexdigest() for f in flights)
        probes = approaches(flights, device, temporal=task == "motion")
    torch.manual_seed(911)
    valid, labels = probes(8192, "validation") if probes else generate(8192, device)
    if mirror:
        valid, labels = (torch.cat(pair) for pair in zip(
            examples(8192, device, walls=True),
            examples(8192, device, walls=True, independent=True), strict=True))
    torch.manual_seed(912)
    val, expected = probes(32768, "test") if probes else generate(32768, device)
    width, neck = (96, 48) if wide else (48, 24)
    model = nn.Sequential(
        nn.Linear(val.size(1), width),
        nn.Tanh(),
        nn.Linear(width, neck),
        nn.Tanh(),
        nn.Linear(neck, expected.size(1)),
    ).to(device)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=0.002 if wide else 0.004, weight_decay=0.001
    )
    decay = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps)
    start, stale, best, chosen = 0, 0, float("inf"), None
    if prior is not None:
        if prior.get("stream", 0) != stream:
            raise ValueError("Resume the same training stream")
        schedule = (prior["task"], prior["steps"], prior["device"])
        if ((wide and task == "guidance" and not prior.get("walls"))
                or prior.get("mirror", False) != mirror
                or (mirror and prior.get("approaches") != "mixed")
                or prior.get("wide", False) != wide or schedule != (task, steps, device)):
            raise ValueError("Resume the same task, schedule and device")
        model.load_state_dict(prior["model"])
        optimizer.load_state_dict(prior["optimizer"])
        decay.load_state_dict(prior["schedule"])
        if (prior.get("patience", 0), prior.get("dataset")) != (patience, dataset):
            raise ValueError("Resume the same dataset and validation schedule")
        start = prior["step"]
        if patience:
            stale, best, chosen = prior["stale"], prior["best"], prior["chosen"]
    elif state.exists() or output.exists():
        raise FileExistsError("Choose an unused output or resume the same run")
    completed = start
    for step in range(start, steps):
        if patience and stale >= patience:
            break
        completed = step + 1
        if step % 16 == 0:
            # Keep all evaluation and initialisation seeds fixed across replicas.
            torch.manual_seed((3000000 if mirror else 100000) + stream * 4000000 + step)
            if flights:
                x, y = probes(8192, "fit")
                x[::2, :5] = x[::2, :5].flip(1)
                if task == "motion":
                    x[::2, 6:11] = x[::2, 6:11].flip(1)
            elif probes:
                # Keep extremes in the fit even if a terrain type is rare.
                x, y = (
                    torch.cat(pair)
                    for pair in zip(probes(6144, "fit"), generate(2048, device), strict=True)
                )
                order = torch.randperm(8192, device=device)
                x, y = x[order], y[order]
            elif task == "guidance" and wide:
                # Balance established tracking and fresh/noisy observations.
                # Never let the network infer a wall from closing rate alone.
                x, y = generate(8192, device, walls=True, independent=mirror and step % 32 == 0)
                order = torch.randperm(8192, device=device)
                x, y = x[order], y[order]
            else:
                x, y = generate(8192, device)
        i = step % 16 * 512
        batch, truth = x[i : i + 512], y[i : i + 512]
        pred = paired(model, batch) if mirror else model(batch)
        loss = (
            nn.functional.binary_cross_entropy_with_logits(pred, truth)
            if task in ("revisit", "landmarks", "braking", "motion")
            else nn.functional.smooth_l1_loss(pred, truth, beta=0.03)
            if wide and task == "guidance"
            else (pred - truth).square().mean()
        )
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        decay.step()
        if (step + 1) % 1024 == 0 or step + 1 == steps:
            if not loss.isfinite():
                raise ArithmeticError("Nonfinite loss")
            if patience:
                with torch.no_grad():
                    prediction = paired(model, valid) if mirror else model(valid)
                    if task in ("revisit", "landmarks", "braking", "motion"):
                        prediction = prediction.sigmoid()
                    difference = prediction - labels
                    squared = task in ("landmarks", "motion")
                    error = (difference.square() if squared else difference.abs()).mean().item()
                if error < best - 1e-6:
                    stale, best = 0, error
                    chosen = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
                else:
                    stale += 1
            tmp = state.with_suffix(".partial")
            torch.save(
                dict(
                    stale=stale,
                    best=best,
                    chosen=chosen,
                    patience=patience,
                    dataset=dataset,
                    model=model.state_dict(),
                    optimizer=optimizer.state_dict(),
                    schedule=decay.state_dict(),
                    step=step + 1,
                    task=task,
                    stream=stream,
                    wide=wide,
                    walls=wide and task == "guidance",
                    mirror=mirror,
                    approaches="mixed" if mirror else None,
                    steps=steps,
                    device=device,
                ),
                tmp,
            )
            tmp.replace(state)
    if chosen is not None:
        model.load_state_dict(chosen)
    weights = quantize(model)

    def evaluate(layers, data, expected):
        def forward(batch):
            for j, layer in enumerate(layers):
                w = torch.tensor(layer, device=device) / 4096
                batch = batch @ w[:, :-1].T + w[:, -1]
                if j + 1 < len(layers):
                    batch = batch.tanh()
            return batch
        data = paired(forward, data) if mirror else forward(data)
        if task in ("revisit", "landmarks", "braking", "motion"):
            data = data.sigmoid()
        if flights:
            positive = data >= 0.65
            hits = (positive * expected).sum().item()
            precision = hits / max(1, positive.sum().item())
            recall = hits / max(1, expected.sum().item())
            print("1.2s forward risk precision", precision, "recall", recall)
            if precision < 0.8 or recall < 0.75:
                raise ValueError("Early warning unreliable on unseen approaches")
        return (data - expected).abs().mean(0)

    with torch.no_grad():
        mae = evaluate(weights, val, expected)
        print(device, task, completed * 512, "held-out MAE", mae.tolist())
        if mirror:
            for independent in (False, True):
                torch.manual_seed(928 + int(independent))
                wall, target = examples(32768, device, walls=True, independent=independent)
                print("reacquired" if independent else "tracked", "wall MAE",
                      evaluate(weights, wall[:4096], target[:4096]).tolist())
        if baseline:
            current = json.loads(baseline.read_text(encoding="utf8"))
            if task == "layout" and isinstance(current, dict):
                current = current["spatial"]
            old = evaluate(current, val, expected)
            print("incumbent", old.tolist())
            if not (mae <= old).all():
                raise ValueError("Existing model performs better")
        if not (
            mae < {"guidance": 0.09, "layout": 0.03, "revisit": 0.19, "landmarks": 0.19,
                   "braking": 0.1, "motion": 0.1}[task]
        ).all():
            raise ValueError("Rejected weights")
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(weights, separators=(",", ":")) + "\n", encoding="utf8")
    tmp.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--steps", type=int, default=8192)
    parser.add_argument("--stream", type=int, default=0,
                        help="Independent training samples with fixed evaluation sets")
    parser.add_argument("--optics", type=Path, nargs="+")
    parser.add_argument("--sites", type=Path, nargs="+")
    parser.add_argument("--flights", type=Path, nargs="+")
    parser.add_argument("--wide", action="store_true", help="Use a wider student network")
    parser.add_argument("--mirror", action="store_true", help="Fit reflected manoeuvres jointly")
    parser.add_argument(
        "--task", choices=["layout", "revisit", "landmarks", "braking", "motion", "guidance"],
        default="guidance"
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--patience", type=int, default=0, help="Stop after stale validations")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument(
        "--scenes", type=Path, nargs="+", help="Group matching layouts across all briefs"
    )
    args = parser.parse_args()
    if args.sites:
        if (args.steps < 25 or args.steps > 100000 or args.output.suffix != ".json"
                or args.task != "guidance" or args.optics or args.resume or args.flights):
            parser.error("Use --sites with 25 to 100000 steps and a JSON output")
        identify(args.sites, args.output, args.steps, args.wide)
        raise SystemExit
    if not 1 <= args.steps <= 1000000 or args.output.suffix != ".json":
        parser.error("Provide a .json output and 1 to 1000000 steps")
    if bool(args.flights) != (args.task in ("braking", "motion")):
        parser.error("Use --task braking or motion with --flights")
    if args.scenes and args.task != "layout":
        parser.error("Scene records are only used by layout")
    if args.optics and (args.baseline or args.task != "guidance"):
        parser.error("Optics uses a separate schedule")
    if not 0 <= args.stream < 1024 or (args.optics and args.stream):
        parser.error("Choose a stream from 0 to 1023 for non-optics training only")
    if args.mirror and args.optics:
        parser.error("Optics uses its own mirrored patches")
    if not 0 <= args.patience <= 1000:
        parser.error("Invalid patience")
    if args.optics:
        optics(args.optics, args.output, args.steps, args.resume, args.patience, args.wide)
    else:
        train(
            args.output,
            args.steps,
            args.task,
            args.resume,
            args.baseline,
            args.patience,
            args.scenes,
            args.flights,
            args.wide,
            args.mirror,
            args.stream,
        )
