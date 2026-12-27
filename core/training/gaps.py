"""Predict unseen land cells from observations only, without self-confirmation."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import torch

from .ecology import DEV, HELD, PACKAGE, REGIONS, attach, learn, path_score, transitions
from .scaling import DIRECTIONS, decode, prepare, read

ISOLATED = ("N51W009", "S42E174")
RADII = (0, 1, 2, 5, 10)
MISSING = 255


def evidence(patches):
    """Two pooled groups of four rays, axial then diagonal. No centre reads."""
    n = len(patches)
    p = np.arange(n)
    out = np.zeros((n, 7, 17), dtype="f")
    # The last feature records even a missing ray, shared across categories.
    for kind in range(2):
        rays = []
        start = kind*8
        for dy, dx in DIRECTIONS[kind::2]:
            line = patches[:, 10+dy*np.arange(1, 11), 10+dx*np.arange(1, 11)]
            present = line < 7
            dist = present.argmax(1)+1
            idx = p[present.any(1)]
            r = dist[idx]
            cat = line[idx, r-1]
            v, u = 10+dy*r, 10+dx*r
            strength = 1/r
            along = np.zeros(len(idx))
            across = np.zeros(len(idx))
            for i, j in ((dy, dx), (-dx, dy), (dx, -dy)):
                same = (r < 10) & (patches[idx, (v+i) % 21, (u+j) % 21] == cat)
                if (i, j) == (dy, dx):
                    along += same
                else:
                    across += same*.5
            out[idx, cat, start] += .25
            out[idx, cat, start+1] += .25*strength
            out[idx, cat, start+2] += .25*along*strength
            out[idx, cat, start+3] += .25*across*strength
            out[idx, cat, start+4] += .25*strength**2
            out[idx, :, start+7] += strength[:, None]*.25
            out[idx, :, 16] += .125
            rays.append((line[p, dist-1], dist))
        for i, (cat, dist) in enumerate(rays):
            for shift in (1, 2):
                other, d = rays[(i+shift) % 4]
                idx = p[(cat == other) & (cat < 7)]
                out[idx, cat[idx], start+4+shift] += .5/(dist[idx]+d[idx])
    return out


def examples(grid, y, x, base, training):
    # Vary the gap and position in it. The sample order is randomly drawn
    # without replacement by scaling.prepare, independently of its label.
    p = np.arange(len(y))
    dy, dx = np.ogrid[-10:11, -10:11]
    patch = grid[y[:, None, None]+dy, x[:, None, None]+dx]
    radius = np.array(RADII)[p % 5, None, None]
    slot = ((p//5) % 12)[:, None, None]
    patch[(np.abs(dy) <= radius) & (dx >= -slot) & (dx < 12-slot)] = MISSING
    return np.column_stack((evidence(patch).reshape(len(y), 119), grid[y, x]))


def inputs(rows):
    return torch.cat((rows, torch.eye(7, device=rows.device).expand(len(rows), 7, 7)), dim=2)


def train(cache, output, device):
    data = torch.as_tensor(np.concatenate(list(read(cache, "train"))), device=device)
    samples = inputs(data[:, :-1].reshape(-1, 7, 17))
    valid = torch.as_tensor(np.concatenate(list(read(cache, "valid"))), device=device)
    calibration = inputs(valid[:, :-1].reshape(-1, 7, 17)), valid[:, -1].long()
    model = learn(48, 47, samples, data[:, -1].long(), calibration)
    with (output/"gap.json").open("x") as f:
        json.dump(model, f, allow_nan=False)
    print("temperature", model["temperature"])


def forecast(model, tracks, radius):
    mask = tracks.copy()
    mask[:, 10-radius:11+radius, 10:22] = MISSING
    net = decode(model["layers"], "cpu")
    with torch.inference_mode():
        predictions = []
        for k in range(10, 22):
            data = inputs(torch.from_numpy(evidence(mask[:, :, k-10:k+11])))
            predictions.append(net(data).squeeze(-1)/model["temperature"])
        return torch.stack(predictions, 1)


def confirm(root, cache, output):
    codes = REGIONS+DEV+HELD+ISOLATED
    if len(set(codes)) != len(codes):
        raise ValueError("Overlapping regions")
    previous = json.loads((output/"confirmation.json").read_text())["model"]
    model = json.loads((output/"gap.json").read_text())
    prepare(root, cache, regions=ISOLATED)
    tracks = np.concatenate(list(read(cache, "tracks", ISOLATED)))
    result = {}
    for r in RADII:
        old = transitions(previous, tracks, radius=r)
        probe = path_score(tracks, forecast(model, tracks, r))
        result[2*r+1] = dict(previous=old, observation=probe)
        print(2*r+1, [(v["f1"], v["brier"], v["false"], v["missed"]) for v in (old, probe)])
    with (output/"observation.json").open("x") as f:
        json.dump(dict(model=model, paths=result), f, allow_nan=False, indent=2)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("prepare", "fit", "confirm", "attach"))
    cli.add_argument("--root", type=Path, default=Path("../../Models/training/terrain"))
    cli.add_argument("--cache", type=Path, default=Path("../../Caches/learning/gaps"))
    cli.add_argument("--output", type=Path, default=Path("../../TestRuns/scenes/ground/ecology"))
    args = cli.parse_args()
    torch.set_num_threads(2)
    cv2.setNumThreads(1)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if args.action == "prepare":
        prepare(args.root, args.cache, regions=REGIONS, describe=examples)
    elif args.action == "fit":
        train(args.cache, args.output, device)
    elif args.action == "confirm":
        confirm(args.root, args.cache, args.output)
    elif args.action == "attach":
        record = json.loads((args.output/"observation.json").read_text())
        attach(record["model"], PACKAGE, gap=True)
