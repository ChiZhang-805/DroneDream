"""Build spatially streamed Gaussian LODs from a provenance-bound scene PLY.

Uses pinned PlayCanvas SplatTransform 3.11.2. Pass bin/cli.mjs from the package
in Tools/scene/splat-transform/node_modules/@playcanvas/splat-transform.
No installed map or qualification is changed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

from city_gaussians import digest


def pack(source: Path, output: Path, cli: Path, scratch: Path):
    source, output, cli, scratch = (p.resolve() for p in (source, output, cli, scratch))
    package = json.loads((cli.parent.parent / "package.json").read_text())
    if package["name"] != "@playcanvas/splat-transform" or package["version"] != "3.11.2":
        raise ValueError("This asset recipe requires SplatTransform 3.11.2")
    metadata = json.loads((source.parent / "scene.json").read_text())
    if digest(source) != metadata["sha256"]:
        raise ValueError("Source PLY differs from its scene manifest")
    started = time.monotonic()
    scratch.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    levels, commands = [source], []

    def run(arguments):
        command = [
            "node",
            str(cli),
            "--no-tty",
            "--memory",
            "--max-workers",
            "2",
            "--scratch-dir",
            str(scratch),
            *map(str, arguments),
        ]
        commands.append(command)
        subprocess.run(command, check=True)

    # Halve every step down to a cheap whole-map fallback. File names are LOD
    # levels, not parallel revisions of the same source.
    count, level = metadata["gaussians"], 0
    while count > 250_000:
        level += 1
        target = scratch / f"lod{level}.ply"
        run(["--overwrite", levels[-1], "-d", "50%", target])
        levels.append(target)
        count //= 2
    arguments = [
        "--overwrite",
        "--sog-version",
        "3",
        "--lod-chunk-count",
        "256",
        "--lod-chunk-extent",
        "32",
    ]
    for index, path in enumerate(levels):
        arguments += [path, "-l", str(index)]
    run([*arguments, output / "lod-meta.json"])
    files = {
        p.relative_to(output).as_posix(): {"sha256": digest(p), "bytes": p.stat().st_size}
        for p in sorted(output.rglob("*"))
        if p.is_file() and p.name != "scene.json"
    }
    receipt = {
        key: value
        for key, value in metadata.items()
        if key not in {"file", "sha256", "bytes", "source_hashes"}
    }
    receipt.update(
        format="streamed_sog",
        source_ply_sha256=metadata["sha256"],
        source_manifest_sha256=digest(source.parent / "scene.json"),
        packer_sha256=digest(__file__),
        splat_transform_version=package["version"],
        commands=commands,
        files=files,
        bytes=sum(p["bytes"] for p in files.values()),
        levels=len(levels),
        packing_seconds=time.monotonic() - started,
    )
    (output / "scene.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        json.dumps({k: v for k, v in receipt.items() if k not in {"files", "commands"}}), flush=True
    )
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output", "cli", "scratch"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    pack(args.source, args.output, args.cli, args.scratch)
