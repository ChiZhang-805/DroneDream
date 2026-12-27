"""Fit crown profiles and animal motion from local observations.

Run python -m training.nature ../../Models/training/nature inside core.
Keep the development scans as trees/<treeID>.laz (laspy with lazrs),
tree_metadata_dev.csv and the refineDLC data archive as locomotion.zip.
Only statistical parameters are exported. No scans or videos are bundled.
"""

import argparse
import csv
import json
from pathlib import Path

import numpy as np

TREES = {
    "Pinus_sylvestris": "pine",
    "Picea_abies": "spruce",
    "Fagus_sylvatica": "beech",
    "Quercus_petraea": "oak",
    "Betula_pendula": "birch",
    "Acer_pseudoplatanus": "maple",
}


def crown(points):
    """Align to the lower stem and dominant horizontal axis, in metres."""
    p = np.asarray(points, dtype=float)
    p = p[np.isfinite(p).all(axis=1)]
    if len(p) < 1200:
        return None
    bottom, top = np.quantile(p[:, 2], [0.002, 0.999])
    height = top - bottom
    if not 3 < height < 60:
        return None
    z = (p[:, 2] - bottom) / height
    stem = p[(z < 0.22) & (z >= 0), :2]
    if len(stem) < 20:
        return None
    xy = (p[:, :2] - np.median(stem, axis=0)) / height
    r = np.linalg.norm(xy, axis=1)
    width = np.quantile(r, 0.975)
    if not 0.035 < width < 0.79:
        return None
    # Locate the first supported layer of laterally extended branches.
    lateral = (r > 0.24 * width) & (z >= 0) & (z <= 1)
    count = np.histogram(z[lateral], np.linspace(0, 1, 21))[0]
    sustained = count >= max(4, 0.008 * count.sum())
    layers = np.flatnonzero(sustained[:-1] & sustained[1:])
    if not layers.size:
        return None
    start = np.clip(layers[0] / 20, 0.06, 0.68)
    axis = np.linalg.eigh(np.cov(xy[lateral].T))[1][:, -1]
    if xy[lateral].mean(axis=0) @ axis < 0:
        axis = -axis
    angle = np.arctan2(xy[:, 1], xy[:, 0]) - np.arctan2(axis[1], axis[0])
    band = (z - start) / (1 - start)
    profile = []
    for level in (np.arange(9) + 0.5) / 9:
        mask = (np.abs(band - level) <= 0.084) & (band >= 0) & (band <= 1)
        if mask.sum() < 16:
            return None
        theta, radius = angle[mask], r[mask]
        base = np.quantile(radius, 0.91)
        for side in range(8):
            section = radius[np.cos(theta - side * np.pi / 4) >= 0.84]
            edge = np.quantile(section, 0.94) if len(section) >= 5 else base * 0.54
            profile.append(min(1.28, (0.78 * edge + 0.22 * base) / width))
    return np.array([2 * width, start, *profile])


def fit_crowns(folder):
    import laspy

    with (folder / "tree_metadata_dev.csv").open(encoding="utf8") as file:
        labels = {int(row["treeID"]): row["species"] for row in csv.DictReader(file)}
    # A separate scan, never points from the same tree, is the unit of validation.
    samples = {name: [] for name in TREES.values()}
    for path in sorted((folder / "trees").glob("*.laz")):
        name = TREES.get(labels[int(path.stem)])
        if name:
            shape = crown(laspy.read(path).xyz)
            if shape is not None:
                samples[name].append(shape)
    models = {}
    for name, rows in samples.items():
        if len(rows) < 10:
            raise ValueError(f"Insufficient complete scans for {name}: {len(rows)}")
        indices = np.random.default_rng(112).permutation(len(rows))
        test, train = np.split(np.asarray(rows)[indices], [max(2, len(rows) // 5)])
        # Robust location plus two joint modes. Live crown depth, breadth and
        # directional taper vary together instead of drawing independent noise.
        center = np.median(train, axis=0)
        delta = np.clip(train - center, -0.4, 0.4)
        _, amplitude, basis = np.linalg.svd(delta, full_matrices=False)
        modes = basis[:2] * (amplitude[:2, None] / np.sqrt(len(train) - 1))
        for mode in modes:
            if mode[np.argmax(np.abs(mode))] < 0:
                mode *= -1
        models[name] = dict(
            scans=len(train), mean=center.round(5).tolist(), modes=modes.round(5).tolist()
        )
        samples[name] = test
    pooled = np.median([m["mean"] for m in models.values()], axis=0)
    for name, test in samples.items():
        mae = np.abs(test - models[name]["mean"]).mean()
        print(
            name,
            models[name]["scans"],
            len(test),
            "MAE",
            round(mae, 4),
            "pooled",
            round(np.abs(test - pooled).mean(), 4),
        )
    return models


BODY = ("withers", "croup", "shoulder", "elbow", "hip", "stifle", "poll", "nostril")
LEG = ("Fhoof", "knee", "Ffetlock", "Hhoof", "hock", "Hfetlock")


def harmonics(phase):
    return np.stack(
        [np.ones_like(phase)] + [f(phase * k) for k in (1, 2, 3) for f in (np.cos, np.sin)], axis=-1
    )


def gait(content):
    """Recover a continuous phase from alternating forefeet, independent of FPS."""
    import io

    lines = content.decode("utf-8-sig").splitlines()
    names = lines[1].split(",")[1::3]
    raw = np.loadtxt(io.StringIO("\n".join(lines[3:])), delimiter=",", ndmin=2)
    if len(raw) < 20:
        return None
    data = dict(zip(names, raw[:, 1:].reshape(len(raw), -1, 3).transpose(1, 0, 2), strict=True))
    series = np.stack(
        [data[k] for k in BODY] + [data[side + k] for side in ("right", "left") for k in LEG],
        axis=1,
    )
    x, y, score = series.transpose(2, 0, 1)
    ok = np.isfinite(series).all(axis=-1) & (score >= 0.52)
    feet = [8, 11, 14, 17]
    floor = np.max(np.where(ok[:, feet], y[:, feet], -np.inf), axis=1)
    height = floor - y[:, 0]
    valid = ok[:, 0] & ok[:, 1] & (height > 40)
    if valid.sum() < 18:
        return None
    direction = np.sign(np.median((x[:, 0] - x[:, 1])[valid]))
    valid &= (x[:, 0] - x[:, 1]) * direction > height * 0.38
    height = np.where(valid, height, 1)
    x = (x - (x[:, :1] + x[:, 1:2]) / 2) * direction / height[:, None]
    y = (floor[:, None] - y) / height[:, None]
    ok &= valid[:, None] & (np.abs(x) < 1.9) & (y >= -0.03) & (y < 1.9)
    paired = ok[:, 8] & ok[:, 14]
    if paired.sum() < max(18, len(raw) * 0.4):
        return None
    t = np.arange(len(raw))
    swing = x[paired, 8] - x[paired, 14]
    signal = np.zeros(len(t))
    signal[paired] = swing - swing.mean()
    size = max(2048, len(t) * 4)
    spectrum = np.fft.rfft(signal, n=size)
    start = int(np.ceil(size * max(1 / 80, 1.32 / len(t))))
    k = start + np.argmax(np.abs(spectrum[start : size // 7]))
    if np.abs(spectrum[k]) < 0.093 * paired.sum():
        return None
    phase = 2 * np.pi * k / size * t + np.angle(spectrum[k])
    if np.corrcoef(swing, np.cos(phase[paired]))[0, 1] < 0.70:
        return None
    # Fold bilateral observations half a stride apart. Train both sides of
    # one animal together and never mix frames from one clip across splits.
    values = np.stack([x, y], axis=-1)
    basis = harmonics(np.r_[phase, phase + np.pi])
    coeff = []
    for i in range(len(BODY) + len(LEG)):
        j = i if i < len(BODY) else i + len(LEG)
        keep = np.r_[ok[:, i], ok[:, j]]
        if keep.sum() < 12 or np.linalg.matrix_rank(basis[keep]) < 7:
            return None
        target = np.concatenate([values[:, i], values[:, j]])[keep]
        design = basis[keep]
        fit = np.linalg.solve(design.T @ design + 0.08 * np.eye(7), design.T @ target)
        coeff.append(fit.T)
    return np.array(coeff)


def fit_gaits(folder):
    import zipfile

    result = {}
    with zipfile.ZipFile(folder / "locomotion.zip") as clips:
        for animal, prefix in (("horse", "horses"), ("cow", "cattle")):
            tracks = []
            for path in sorted(clips.namelist()):
                if path.startswith(f"data/{prefix}/") and path.endswith(".csv"):
                    fit = gait(clips.read(path))
                    if fit is not None:
                        tracks.append(fit)
            if len(tracks) < 5:
                raise ValueError(f"Not enough reliable motion clips for {animal}: {len(tracks)}")
            held = np.arange(len(tracks)) % 5 == 0
            train, test = np.array(tracks)[~held], np.array(tracks)[held]
            median = np.median(train, axis=0)
            cycle = harmonics(np.arange(48) * np.pi / 24).T
            reference = test[:, 8:] @ cycle
            error = np.abs(reference - median[8:] @ cycle).mean()
            idle = np.abs(reference - median[8:, :, :1]).mean()
            print(
                animal, len(train), len(test), "limb MAE", round(error, 4), "static", round(idle, 4)
            )
            result[animal] = dict(
                clips=len(train),
                joints={
                    key: row.round(5).tolist() for key, row in zip(BODY + LEG, median, strict=True)
                },
            )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--out", type=Path, default=Path("../apps/web/src/features/flight/models/nature.json")
    )
    args = parser.parse_args()
    model = {
        "sources": [
            "Puliti et al., FOR-species20K, doi:10.5281/zenodo.13255198 (GPL-3.0-or-later)",
            "Klecel, Rahael & Brooks, refineDLC, doi:10.5281/zenodo.15232548 (CC BY 4.0)",
        ],
        "trees": fit_crowns(args.folder),
        "gait": fit_gaits(args.folder),
    }
    args.out.write_text(
        json.dumps(model, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    main()
