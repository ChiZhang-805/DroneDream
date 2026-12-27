"""Train offline candidates. Validation selects weights, test runs only on explicit request."""

import argparse
import hashlib
import math
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F


def blocks(rng):
    """Synthetic 4 m cells, matching the local roof coverage, height and slope encoding."""
    # A shared street frame, small distortions and a meandering undeveloped corridor.
    y, x = np.indices((128, 128), dtype="f4") - 64
    angle = rng.uniform(-math.pi, math.pi)
    u = x*math.cos(angle) - y*math.sin(angle)
    v = x*math.sin(angle) + y*math.cos(angle)
    u += rng.uniform(0, 6)*np.sin(v/rng.uniform(12, 65))
    v += rng.uniform(0, 4)*np.sin(u/rng.uniform(15, 60))
    u += rng.uniform(-12, 12)
    v += rng.uniform(-12, 12)
    w, h = rng.uniform(3, 12), rng.uniform(4, 14)
    i, j = np.floor(u/w).astype(int), np.floor(v/h).astype(int)
    lo = np.array([i.min(), j.min()])
    size = np.array([i.max(), j.max()]) - lo + 1
    i, j = i-lo[0], j-lo[1]
    params = rng.random((6, *size), dtype=np.float32)
    a, b, gap, level, pitch, vacant = params[:, i, j]
    dx = (w*(.36+.14*a)-abs(u-(i+lo[0]+.5)*w))
    dy = (h*(.27+.18*b)-abs(v-(j+lo[1]+.5)*h))
    dx -= np.where(i % 5 == 0, .6, 0) + .55*gap
    coverage = (dx+.5).clip(0, 1)*(dy+.5).clip(0, 1)
    core = np.exp(-((u-rng.uniform(-50, 50))**2+(v-rng.uniform(-50, 50))**2)/3000)
    coverage[vacant < rng.uniform(.03, .89)-.25*core] = 0
    if rng.random() < .65:
        coverage[abs(v-rng.uniform(-50, 50)-14*np.sin(u/22)) < rng.uniform(1, 10)] = 0
    storeys = 1 + np.floor((rng.uniform(1, 6)+rng.uniform(1, 24)*core)*level**2)
    slope = np.where((storeys > 5) | (pitch < .28), 0., .14+.42*pitch)
    height = 3*storeys + np.minimum(dx, dy).clip(0)*4*slope
    mask = coverage > .5/255
    stack = np.stack([coverage, mask*np.log1p(height.clip(0, 100))/np.log(101), mask*slope])
    return (stack*255).round().astype("u1")


def synthesize(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for seed, part, n in ((79, "train", 16384), (137, "validation", 512)):
        path = folder/(part+".npz")
        if path.exists():
            raise FileExistsError(path)
        rng = np.random.default_rng(seed)
        array = np.empty((n, 3, 128, 128), dtype="u1")
        for k in range(n):
            array[k] = blocks(rng)
        np.savez(path, x=array, source="synthetic blocks", derived="coverage, height, slope")
        print("generated", part, n, flush=True)


def conv(a, b):
    return nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.GroupNorm(8, b), nn.SiLU(),
                         nn.Conv2d(b, b, 3, padding=1), nn.GroupNorm(8, b), nn.SiLU())


class Spatial(nn.Module):
    """U-Net for metric scene completion or per-pixel depth and object classes."""

    def __init__(self, channels, outputs):
        super().__init__()
        self.near = conv(channels, 32)
        self.middle = conv(32, 64)
        self.far = nn.Sequential(conv(64, 96), conv(96, 96))
        self.up = conv(160, 64)
        self.out = nn.Sequential(conv(96, 32), nn.Conv2d(32, outputs, 1))

    def forward(self, x):
        a = self.near(x)
        b = self.middle(F.avg_pool2d(a, 2))
        c = self.far(F.avg_pool2d(b, 2))
        d = self.up(torch.cat([b, F.interpolate(c, size=b.shape[-2:])], 1))
        return self.out(torch.cat([a, F.interpolate(d, size=a.shape[-2:])], 1))

    def features(self, x):
        a = self.near(x)
        b = self.middle(F.avg_pool2d(a, 2))
        c = self.far(F.avg_pool2d(b, 2))
        return F.normalize(c.float().mean(dim=(2, 3)), dim=1)

    def paired_loss(self, batch):
        rgb = batch["x"].float()/127.5-1
        thermal = batch["thermal"].float().expand(-1, 3, -1, -1)/127.5-1
        similarity = self.features(rgb) @ self.features(thermal).T
        labels = torch.arange(len(rgb), device=rgb.device)
        # Nearby observations can depict the same trees. Never label them as negatives.
        close = torch.cdist(batch["position"], batch["position"]) < 12
        seconds, flight = batch["seconds"], batch["flight"]
        adjacent = ((flight[:, None] == flight) & (abs(seconds[:, None]-seconds) < 4))
        ignore = (close | adjacent) & (labels[:, None] != labels)
        logits = (similarity.float()/.08).masked_fill(ignore, -1e6)
        return (F.cross_entropy(logits, labels)+F.cross_entropy(logits.T, labels))/2


class Route(nn.Module):
    """Learn which manoeuvres occur in each phase from the whole instruction."""

    def __init__(self, size):
        super().__init__()
        self.embed = nn.Embedding(size, 128, padding_idx=0)
        self.position = nn.Parameter(torch.randn(1, 256, 128)*.02)
        layer = nn.TransformerEncoderLayer(128, 4, 256, batch_first=True, norm_first=True)
        self.encoder = nn.TransformerEncoder(layer, 2, enable_nested_tensor=False)
        self.phases = nn.Parameter(torch.randn(1, 8, 128)*.2)
        self.attend = nn.MultiheadAttention(128, 4, batch_first=True)
        self.out = nn.Sequential(nn.LayerNorm(128), nn.Linear(128, 9))

    def ordered(self, target):
        """Start from phase frequencies learned solely from training trajectories."""
        prior = (target.sum(0)+1).log()
        self.register_buffer("prior", prior-prior.logsumexp(-1, keepdim=True))
        with torch.no_grad():
            self.out[-1].weight.mul_(.1)
            self.out[-1].bias.zero_()

    def encode(self, x):
        pad = x == 0
        length = (~pad).sum(1).clamp_min(1)
        pos = torch.arange(x.shape[1], device=x.device) * 255
        pos = (pos[None, :] // length[:, None]).clamp_max(255)
        sequence = self.embed(x) + self.position[0, pos]
        return self.encoder(sequence, src_key_padding_mask=pad), pad

    def masked_loss(self, x):
        mask = (x > 1) & (torch.rand(x.shape, device=x.device) < .15)
        encoded, _ = self.encode(x.masked_fill(mask, 1))
        scores = F.linear(encoded[mask], self.embed.weight)/math.sqrt(self.embed.embedding_dim)
        loss = F.cross_entropy(scores.float(), x[mask].long(), reduction="sum")
        return loss/mask.sum().clamp_min(1)

    def forward(self, x):
        enc, pad = self.encode(x)
        q = self.phases.expand(len(x), -1, -1)
        if not hasattr(self, "prior"):
            context, _ = self.attend(q, enc, enc, key_padding_mask=pad, need_weights=False)
            return self.out(q + context)
        # A soft ordering cue, so the final command can still refer to the start.
        words = (torch.arange(x.shape[1], device=x.device)+.5)/(~pad).sum(1, keepdim=True)
        phases = (torch.arange(8, device=x.device)+.5)/8
        bias = -12*(words[:, None, :]-phases[None, :, None]).square()
        mask = bias.masked_fill(pad[:, None, :], -torch.inf).repeat_interleave(4, dim=0)
        context, _ = self.attend(q, enc, enc, attn_mask=mask, need_weights=False)
        return self.prior + self.out(q + context)


def network(task, data, meta):
    if task == "mission":
        return Route(len(meta["vocabulary"]))
    if task == "localization":
        return nn.Sequential(nn.Linear(data["x"].shape[1], 160), nn.SiLU(), nn.Dropout(.1),
                             nn.Linear(160, 96), nn.SiLU(), nn.Linear(96, 1), nn.Softplus())
    if task == "vision":
        return Spatial(3, 1+len(meta["classes"]))
    if task == "world":
        return Spatial(5, 3)
    raise ValueError("Unknown objective")


def denoise(model, image, known, angle):
    level = angle.expand_as(known)
    return model(torch.cat([image, known.float(), level], dim=1))


@torch.no_grad()
def extend(model, context, known, noise, steps=40):
    """Velocity-prediction DDIM. Freeze measured cells at every integration step."""
    if (steps <= 0 or context.shape != noise.shape or known.shape != context[:, :1].shape
            or known.dtype != torch.bool or context.shape[1] != 3
            or not torch.isfinite(context.masked_select(known)).all()
            or not torch.isfinite(noise).all()):
        raise ValueError("Invalid context or mask")
    current = torch.where(known, context, noise)
    times = torch.linspace(math.pi/2, 0, steps+1, device=current.device)
    for i in range(steps):
        t, s = times[i:i+2]
        velocity = denoise(model, current, known, t)
        clean = (t.cos()*current-t.sin()*velocity).clamp(-1, 1)
        eps = t.sin()*current+t.cos()*velocity
        current = torch.where(known, context, s.cos()*clean+s.sin()*eps)
    if not torch.isfinite(current).all():
        raise ValueError("Nonfinite continuation")
    # One 4 m cell summarizes 16 measured 1 m samples. Quantize only generated
    # coverage and suppress unsupported elevation/slope together with empty cells.
    coverage, height, slope = ((current+1)*.5).unbind(1)
    count = (coverage*16).round()
    occupied = (count > 0) & (height >= 1/255)
    values = torch.stack((count/16, height, slope), dim=1)
    projected = torch.where(occupied[:, None], values*2-1, -1.)
    return torch.where(known, context, projected)


@torch.no_grad()
def continue_blocks(model, measured, noise, steps=40, *, reference=None):
    """Keep the previous half-block, favour natural transitions at the shared edge."""
    if (measured.ndim != 4 or measured.shape[1:] != (3, 128, 64) or noise.ndim != 5
            or not len(noise) or noise.shape[1:] != (*measured.shape[:-1], 128)):
        raise ValueError("Expected a 256 m overlap and full 512 m noise fields")
    window = torch.cat((measured, torch.zeros_like(measured)), -1)
    known = torch.zeros_like(window[:, :1], dtype=torch.bool)
    known[..., :64] = True
    candidates = torch.stack([extend(model, window, known, field, steps) for field in noise])
    before = measured[..., -24:]
    after = candidates[..., 64:88]
    # Compare neighbourhood-scale statistics, not pixel equality across a road.
    drift = abs(after.mean((-2, -1))-before.mean((-2, -1))).mean(-1)
    seam = abs(after[..., 0]-before[..., -1]).mean((-1, -2))
    variation = abs(before[..., 1:]-before[..., :-1]).mean((-1, -2, -3))
    scores = drift + .5*abs(seam-variation)
    if reference is not None:
        if reference.shape != measured.shape:
            raise ValueError("Reference should cover one measured half-block")
        # Retain a district's character over long continuations. Keep this
        # optional so an intentional transition into open country is possible.
        target = reference.mean((-2, -1))
        area = candidates[..., 64:].mean((-2, -1))
        scores += 2*abs(area-target).mean(-1)
    return candidates[scores.argmin(0), torch.arange(len(measured), device=measured.device)]


def objective(task, model, batch, train):
    x = batch["x"]
    if task == "world":
        x = x.float()/127.5-1
        if train:
            x = torch.rot90(x, int(torch.randint(4, ()).item()), (-2, -1))
            if torch.rand(()) < .5:
                x = x.flip(-1)
        n = len(x)
        grid = torch.arange(x.shape[-1], device=x.device)
        shape = (n, 1, 1, 1)
        cut = torch.randint(32, 97, shape, device=x.device) if train else 64
        known = (grid < cut).expand_as(x[:, :1])
        if train and getattr(model, "district", False):
            # Also train empty starts and two-sided context. At a corner of
            # a growing district both neighbours already own their overlap.
            mode = torch.rand(shape, device=x.device)
            north = grid[:, None] < torch.randint(16, 65, shape, device=x.device)
            known = ((mode > .18) & known) | ((mode > .76) & north)
        t = torch.rand(shape, device=x.device)*math.pi/2
        noise = torch.randn_like(x)
        mixed = torch.where(known, x, t.cos()*x+t.sin()*noise)
        prediction = denoise(model, mixed, known, t)
        error = (prediction - (t.cos()*noise-t.sin()*x)).square()
        if train and getattr(model, "district", False):
            edge = F.max_pool2d(known.float(), 5, 1, 2)
            weight = (1 + edge + .35*(x[:, :1] > -.9)) * (~known)
            return (error*weight).sum() / (3*weight.sum())
        return (error*(~known)).sum() / (3*(~known).sum())
    if task == "mission":
        target = batch["y"]
        logp = model(x).float().log_softmax(-1)
        return -(target*logp).sum() / target.sum().clamp_min(1)
    if task == "localization":
        speed = model(x).float().squeeze(-1)
        if train:
            return F.smooth_l1_loss(speed, batch["y"], beta=.15)
        return (speed-batch["y"]).abs().mean()
    rgb = x.float()/255
    depth, labels = batch["depth"], batch["labels"].long()
    if train:
        if torch.rand(()) < .5:
            rgb, depth, labels = (t.flip(-1) for t in (rgb, depth, labels))
        rgb = (rgb * (.85 + torch.rand((len(x), 3, 1, 1), device=x.device)*.3)).clamp(0, 1)
    pred = model(rgb*2-1).float()
    ok = depth > 0
    delta = (pred[:, 0] - depth.clamp_min(.1).log()).abs()
    return (delta*ok).sum()/ok.sum().clamp_min(1) + .25*F.cross_entropy(pred[:, 1:], labels)


def read(folder, split, device, *, fingerprints=None):
    # Optional supervision can change independently of the base splits.
    # Fingerprint the same open file we decode, even if a cache is refreshed.
    with (folder/(split+".npz")).open("rb") as fp:
        if fingerprints is not None:
            fingerprints.append(digest(fp))
            fp.seek(0)
        return tensors(fp, device)


def tensors(fp, device):
    with np.load(fp, allow_pickle=False) as data:
        keys = {"x", "y", "labels", "depth", "thermal", "seconds", "flight", "position"}
        arrays = {k: torch.as_tensor(data[k], device=device) for k in data.files if k in keys}
        meta = {k: data[k].tolist() for k in data.files if k not in arrays}
    if not len(arrays["x"]) or len({len(v) for v in arrays.values()}) != 1:
        raise ValueError("Empty or unpaired supervision")
    return arrays, meta


def digest(fp):
    # DLVM's system PyTorch still runs under Python 3.10.
    value = hashlib.sha256()
    for chunk in iter(lambda: fp.read(4 << 20), b""):
        value.update(chunk)
    return value.hexdigest()


def identity(folder):
    values = []
    for part in ("train", "validation"):
        with (folder/(part+".npz")).open("rb") as fp:
            values.append(digest(fp))
    return values


@torch.no_grad()
def evaluate(model, task, data, size):
    model.eval()
    total = 0.
    n = len(data["x"])
    with torch.random.fork_rng(devices=[0] if data["x"].is_cuda else []):
        torch.manual_seed(1729)
        for start in range(0, n, size):
            batch = {k: v[start:start+size] for k, v in data.items()}
            loss = objective(task, model, batch, False)
            total += float(loss)*len(batch["x"])
    if not math.isfinite(total):
        raise ValueError("Nonfinite evaluation")
    return total/n


def save(path, obj):
    tmp = path.with_suffix(".partial")
    torch.save(obj, tmp)
    tmp.replace(path)


def run(args):
    if not torch.cuda.is_available() and not args.test:
        raise RuntimeError("Training requires a visible GPU")
    torch.set_float32_matmul_precision("high")
    torch.manual_seed(405)
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    task, folder = args.task, args.data
    if args.synthetic:
        if task != "world" or args.resume or args.test or args.pretrain:
            raise ValueError("Synthetic generation is for fresh world pretraining only")
        synthesize(folder)
    output = args.output/(task+".pt")
    resume = args.output/(task+".state")
    fingerprints = []
    train, meta = read(folder, "train", device, fingerprints=fingerprints)
    if args.test:
        with (folder/"validation.npz").open("rb") as fp:
            fingerprints.append(digest(fp))
    else:
        valid, val_meta = read(folder, "validation", device, fingerprints=fingerprints)
    if args.reading:
        if task != "mission":
            raise ValueError("Reading supervision is only for mission language")
        auxiliary, words = read(folder, "reading", device, fingerprints=fingerprints)
        if words != meta:
            raise ValueError("Different instruction vocabulary")
    if args.paired:
        if task != "vision":
            raise ValueError("Paired observations require the vision model")
        pair_folder = folder if args.paired is True else args.paired
        pairs, _ = read(pair_folder, "paired", device, fingerprints=fingerprints)
    model = network(task, train, meta).to(device)
    district = getattr(args, "district", False)
    if district:
        if task != "world":
            raise ValueError("District masks require world data")
        model.district = True
    if args.ordered:
        if task != "mission":
            raise ValueError("Ordered attention requires mission phases")
        model.ordered(train["y"])
        meta["ordered"] = True
    parent = None
    if args.pretrain:
        if (task != "world" and not args.paired) or args.test or args.resume:
            raise ValueError("Transfer only applies to fresh world or paired vision training")
        with args.pretrain.open("rb") as fp:
            parent = digest(fp)
            fp.seek(0)
            initial = torch.load(fp, map_location="cpu", weights_only=True)
        if initial["task"] != task:
            raise ValueError("Different pretraining task")
        if args.paired:
            if initial["sources"] != fingerprints[:2] or initial["meta"] != meta:
                raise ValueError("Use the base model trained with matching splits and labels")
        elif initial["meta"].get("source") != "synthetic blocks" and not (
            district and initial["sources"] == fingerprints and initial["meta"] == meta
        ):
            raise ValueError("Unexpected pretraining source")
        model.load_state_dict(initial["model"])
    if args.test:
        best = torch.load(output, map_location=device, weights_only=True)
        if best["sources"] != fingerprints or best["task"] != task:
            raise ValueError("Model and data disagree")
        model.load_state_dict(best["model"])
        test, test_meta = read(folder, "test", device)
        if args.ordered:
            test_meta["ordered"] = True
        if meta != test_meta or best["meta"] != meta:
            raise ValueError("Test preprocessing mismatch")
        print(task, "test", evaluate(model, task, test, args.batch), "n", len(test["x"]))
        return
    if not args.resume and (resume.exists() or output.exists()):
        raise FileExistsError("Use --resume for a matching run")
    if args.ordered:
        val_meta["ordered"] = True
    if meta != val_meta:
        raise ValueError("Mismatched preprocessing")
    args.output.mkdir(parents=True, exist_ok=True)
    optim = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=.01, fused=True)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(optim, args.steps, eta_min=args.lr*.05)
    config = (task, args.steps, args.lr, args.batch, args.interval, args.patience)
    start, best, stale = 0, math.inf, 0
    if args.resume:
        prev = torch.load(resume, map_location="cpu", weights_only=True)
        if (prev["config"] != config or prev["sources"] != fingerprints or not output.is_file()
                or prev.get("ordered", False) != args.ordered
                or prev.get("district", False) != district):
            raise ValueError("Resume requires matching data, schedule and best candidate")
        model.load_state_dict(prev["model"])
        optim.load_state_dict(prev["optim"])
        sched.load_state_dict(prev["schedule"])
        torch.set_rng_state(prev["cpu"])
        torch.cuda.set_rng_state(prev["gpu"])
        start, best, stale = prev["step"], prev["best"], prev["stale"]
        parent = prev.get("parent")
    print("device", torch.cuda.get_device_name(), "task", task, "parameters",
          sum(p.numel() for p in model.parameters()), "n", len(train["x"]), "start", start)
    if not start:
        print("initial validation", evaluate(model, task, valid, args.batch))
    model.train()
    began = time.monotonic()
    for step in range(start+1, args.steps+1):
        if args.patience and stale >= args.patience:
            break
        idx = torch.randint(len(train["x"]), (args.batch,), device=device)
        batch = {k: v[idx] for k, v in train.items()}
        optim.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16, enabled=torch.cuda.is_bf16_supported()):
            loss = objective(task, model, batch, True)
            if args.reading and step % 2 == 0:
                text = auxiliary["x"]
                random = torch.randint(len(text), (args.batch//2+1,), device=device)
                loss = loss + .08*model.masked_loss(text[random])
            if args.paired and step % 2 == 0:
                random = torch.randint(len(pairs["x"]), (args.batch,), device=device)
                loss = loss + .03*model.paired_loss({k: v[random] for k, v in pairs.items()})
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
        optim.step()
        sched.step()
        if step % args.interval and step != args.steps:
            continue
        score = evaluate(model, task, valid, args.batch)
        if score < best:
            stale, best = 0, score
            save(output, dict(model=model.state_dict(), task=task, step=step,
                              validation=best, sources=fingerprints, meta=meta, parent=parent))
        else:
            stale += 1
        save(resume, dict(model=model.state_dict(), optim=optim.state_dict(),
                          schedule=sched.state_dict(), config=config, sources=fingerprints,
                          step=step, best=best, stale=stale, cpu=torch.get_rng_state(),
                          gpu=torch.cuda.get_rng_state(), parent=parent, ordered=args.ordered,
                          district=district))
        print(step, "valid", round(score, 6), "best", round(best, 6),
              "elapsed", round(time.monotonic()-began, 1), flush=True)
        model.train()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["mission", "world", "localization", "vision"])
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--steps", type=int, default=10000)
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--lr", type=float, default=.0005)
    parser.add_argument("--interval", type=int, default=250)
    parser.add_argument("--patience", type=int, default=8)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--pretrain", type=Path)
    parser.add_argument("--reading", action="store_true")
    parser.add_argument("--ordered", action="store_true")
    pairs = parser.add_mutually_exclusive_group()
    pairs.add_argument("--paired", action="store_true",
                       help="Use paired.npz alongside the base splits")
    pairs.add_argument("--pairs", type=Path, dest="paired", metavar="FOLDER",
                       help="Use a separate paired.npz without duplicating the base splits")
    parser.add_argument("--district", action="store_true")
    opts = parser.parse_args()
    if min(opts.batch, opts.interval, opts.steps) < 1 or opts.patience < 0 or not 0 < opts.lr < 1:
        parser.error("Invalid training schedule")
    run(opts)
