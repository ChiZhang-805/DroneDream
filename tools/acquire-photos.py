"""Acquire selected photo or Gaussian sources from a pinned publisher inventory.

Downloads resume in place and verify publisher digests (or ZIP member CRCs).
Receipts retain source attribution and keep acquisition separate from flight use.
"""

import argparse
import concurrent.futures
import fnmatch
import hashlib
import io
import json
import shutil
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

import requests


def write_json(path, value):
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    staged.replace(path)


def file_hash(path, algorithm="sha256", git_blob=False):
    digest = hashlib.new(algorithm)
    if git_blob:
        digest.update(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_files(source):
    """Resolve a pinned publisher inventory, without transferring scene assets."""
    if source["provider"] == "files":
        return source["files"]
    repo, revision = source["repository"], source["revision"]
    url = f"https://huggingface.co/api/datasets/{repo}/tree/{revision}?recursive=true&limit=1000"
    files = []
    while url:
        response = requests.get(url, timeout=45)
        response.raise_for_status()
        for item in response.json():
            name = item["path"]
            if item["type"] == "file" and any(
                fnmatch.fnmatchcase(name, p) for p in source["include"]
            ):
                lfs = item.get("lfs")
                files.append(
                    {
                        "path": name,
                        "bytes": item["size"],
                        "url": f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{quote(name)}",
                        "sha256" if lfs else "git_sha1": lfs["oid"] if lfs else item["oid"],
                    }
                )
        url = response.links.get("next", {}).get("url")
    # Fetch calibration and source notes first, so missing geometry is visible
    # before transferring the much larger original image collection.
    return sorted(files, key=lambda item: ("/images/" in item["path"], item["path"]))


def matches_source(path, item):
    if not path.is_file() or path.stat().st_size != item["bytes"]:
        return False
    if "sha256" in item:
        return file_hash(path) == item["sha256"]
    if "md5" in item:
        return file_hash(path, "md5") == item["md5"]
    return file_hash(path, "sha1", git_blob=True) == item["git_sha1"]


def fetch_file(output, item):
    """Resume into .part, verify the publisher digest, then expose the file."""
    target = (output / item["path"]).resolve()
    if not target.is_relative_to(output):
        raise ValueError("Publisher file escapes the scene directory")
    if target.exists():
        if not matches_source(target, item):
            raise ValueError(f"Existing source differs from publisher: {item['path']}")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(target.suffix + ".part")
        attempt = 0
        while True:
            start = partial.stat().st_size if partial.exists() else 0
            if start == item["bytes"]:
                break
            if start > item["bytes"]:
                raise ValueError(f"Partial source is larger than publisher file: {item['path']}")
            end = min(start + 16 * 1024 * 1024, item["bytes"]) - 1
            try:
                with requests.get(
                    item["url"],
                    headers={"Range": f"bytes={start}-{end}"},
                    stream=True,
                    timeout=(25, 90),
                ) as response:
                    response.raise_for_status()
                    expected = f"bytes {start}-{end}/{item['bytes']}"
                    if response.status_code == 206:
                        if response.headers.get("Content-Range") != expected:
                            raise ValueError("Publisher returned a different byte range")
                    elif start or end != item["bytes"] - 1 or response.status_code != 200:
                        raise ValueError("Publisher cannot resume the requested byte range")
                    count = start
                    with partial.open("ab" if start else "wb") as stream:
                        for block in response.iter_content(1024 * 1024):
                            count += len(block)
                            if count > end + 1:
                                raise ValueError(
                                    "Publisher response exceeded the declared file size"
                                )
                            stream.write(block)
                    if count != end + 1:
                        raise requests.ConnectionError("Incomplete publisher response")
                attempt = 0
                if item["bytes"] > 64 * 1024 * 1024:
                    print(f"{item['path']}: {count}/{item['bytes']} bytes", flush=True)
            except requests.RequestException:
                if attempt == 3:
                    raise
                print(f"Resuming {item['path']} after interrupted transfer", flush=True)
                time.sleep(2**attempt)
                attempt += 1
        if not matches_source(partial, item):
            raise ValueError(f"Publisher checksum mismatch: {item['path']}")
        partial.replace(target)
    return item["path"], {
        "bytes": item["bytes"],
        "sha256": file_hash(target),
        "publisher_verified": True,
    }


def describe_gaussian_ply(path):
    """Read Gaussian attributes on CPU; neither draw nor infer metric scale."""
    import numpy as np

    fields = []
    with path.open("rb") as stream:
        if stream.readline().strip() != b"ply":
            raise ValueError("Expected a PLY source")
        for raw in stream:
            line = raw.decode("ascii").strip().split()
            if line[:1] == ["format"] and line[1] != "binary_little_endian":
                raise ValueError("Expected a binary little-endian Gaussian PLY")
            if line[:2] == ["element", "vertex"]:
                count = int(line[2])
            elif line[:1] == ["property"]:
                if line[1] != "float":
                    raise ValueError("Expected float Gaussian properties")
                fields.append((line[2], "<f4"))
            elif line == ["end_header"]:
                offset = stream.tell()
                break
    dtype = np.dtype(fields)
    required = {
        "x",
        "y",
        "z",
        "opacity",
        "f_dc_0",
        "f_dc_1",
        "f_dc_2",
        "scale_0",
        "scale_1",
        "scale_2",
        "rot_0",
        "rot_1",
        "rot_2",
        "rot_3",
    }
    if not required.issubset(dtype.names) or path.stat().st_size != offset + count * dtype.itemsize:
        raise ValueError("Incomplete Gaussian PLY attributes or payload")
    points = np.memmap(path, dtype=dtype, mode="r", offset=offset, shape=(count,))
    lower, upper = np.full(3, np.inf), np.full(3, -np.inf)
    for first in range(0, count, 100000):
        rows = points[first : first + 100000]
        for name in dtype.names:
            if not np.isfinite(rows[name]).all():
                raise ValueError(f"Non-finite Gaussian attribute: {name}")
        for axis, name in enumerate(("x", "y", "z")):
            lower[axis] = min(lower[axis], float(rows[name].min()))
            upper[axis] = max(upper[axis], float(rows[name].max()))
    return {
        "gaussians": count,
        "bounds_source_units": [lower.tolist(), upper.tolist()],
        "properties": list(dtype.names),
        "format": "gaussian_ply",
    }


def describe_photos(output, source):
    """Match original image headers to the supplied COLMAP calibration on CPU."""
    from collections import Counter

    import numpy as np
    from PIL import Image

    image_root = output / source["images"]
    reconstruction = output / source["reconstruction"]
    cameras = {}
    for line in (reconstruction / "cameras.txt").read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split()
        cameras[int(fields[0])] = {"model": fields[1], "size": tuple(map(int, fields[2:4]))}
        if not np.isfinite(list(map(float, fields[4:]))).all():
            raise ValueError("Non-finite source calibration")
    registered, resolutions = set(), Counter()
    with (reconstruction / "images.txt").open() as stream:
        for line in stream:
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.rstrip().split(maxsplit=9)
            camera = cameras[int(fields[8])]
            name = fields[9]
            path = (image_root / name).resolve()
            if not path.is_relative_to(image_root.resolve()):
                raise ValueError("Calibrated image path escapes the photo directory")
            pose = np.asarray(list(map(float, fields[1:8])))
            if not np.isfinite(pose).all() or abs(np.linalg.norm(pose[:4]) - 1) > 1e-4:
                raise ValueError("Invalid calibrated camera pose")
            with Image.open(path) as image:
                if image.size != camera["size"]:
                    raise ValueError(f"Image dimensions disagree with calibration: {name}")
                resolutions[f"{image.width}x{image.height}"] += 1
            registered.add(name)
            next(stream)  # COLMAP's second line contains optional 2D tracks.
    originals = {
        p.relative_to(image_root).as_posix()
        for p in image_root.rglob("*")
        if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
    }
    models = dict(Counter(camera["model"] for camera in cameras.values()))
    return {
        "original_images": len(originals),
        "registered_images": len(registered),
        "unregistered_images": sorted(originals - registered),
        "camera_models": models,
        "registered_resolutions": dict(resolutions),
        "undistortion_required": bool(set(models) - {"PINHOLE", "SIMPLE_PINHOLE"}),
        "photometric_quality_evaluated": False,
        "metric_scale_independently_verified": False,
    }


def acquire_catalog(args):
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    source = catalog["scenes"][args.catalog_scene]
    output = args.output.resolve()
    files = source_files(source)
    size = sum(item["bytes"] for item in files)
    print(
        json.dumps(
            {
                "scene": args.catalog_scene,
                "files": len(files),
                "bytes": size,
                "gpu_required": False,
                "output": str(output),
            }
        ),
        flush=True,
    )
    if args.plan:
        return
    if not files:
        raise ValueError("Publisher inventory contains no selected assets")
    output.mkdir(parents=True, exist_ok=True)
    receipt_path = output / "source.json"
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        if receipt["inventory"] != files:
            raise ValueError("Output belongs to a different source revision")
        receipt["definition"] = source
    else:
        receipt = {"scene": args.catalog_scene, "definition": source, "files": {}}
    for item in files:
        if not (output / item["path"]).resolve().is_relative_to(output):
            raise ValueError("Publisher file escapes the scene directory")
    remaining = sum(
        max(
            0,
            item["bytes"]
            - sum(
                p.stat().st_size
                for p in [
                    output / item["path"],
                    (output / item["path"]).with_suffix(Path(item["path"]).suffix + ".part"),
                ]
                if p.exists()
            ),
        )
        for item in files
    )
    if shutil.disk_usage(output).free < remaining + args.reserve_gib * 1024**3:
        raise ValueError(
            f"Insufficient space for this source plus {args.reserve_gib:g} GiB workspace reserve"
        )
    receipt.update(
        complete=False,
        inventory=files,
        georeferenced=False,
        flight_qualified=False,
        installed_sensor_connected=False,
    )
    write_json(receipt_path, receipt)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(fetch_file, output, item) for item in files]
        for index, future in enumerate(concurrent.futures.as_completed(futures), 1):
            name, record = future.result()
            receipt["files"][name] = record
            write_json(receipt_path, receipt)
            if index == 1 or index % 25 == 0 or index == len(files):
                print(f"{args.catalog_scene}: {index}/{len(files)} files verified", flush=True)
    if source["representation"] == "calibrated_original_photos":
        receipt["calibration"] = describe_photos(output, source)
        print(json.dumps(receipt["calibration"]), flush=True)
    receipt["complete"] = True
    write_json(receipt_path, receipt)
    if source["representation"] == "pretrained_photo_gaussians":
        model = output / source["model"]
        description = describe_gaussian_ply(model)
        write_json(
            output / "scene.json",
            {
                **description,
                "representation": source["representation"],
                "trained_from_original_photos": True,
                "training_performed_here": False,
                "file": source["model"],
                "sha256": file_hash(model),
                "bytes": model.stat().st_size,
                "source": source,
                "complete": True,
                "coordinate_frame": "publisher-local-unverified",
                "units": "arbitrary source scale",
                "metric_scale_verified": False,
                "collision_verified": False,
                "flight_qualified": False,
                "installed_sensor_connected": False,
            },
        )
        print(json.dumps(description), flush=True)


class RemoteZip(io.RawIOBase):
    def __init__(self, url):
        self.url = url
        self.session = requests.Session()
        response = self.session.head(url, timeout=40)
        response.raise_for_status()
        self.size = int(response.headers["Content-Length"])
        self.position = 0

    def seekable(self):
        return True

    def seek(self, offset, whence=0):
        self.position = offset + (0 if whence == 0 else self.position if whence == 1 else self.size)
        return self.position

    def tell(self):
        return self.position

    def read(self, count=-1):
        start = self.position
        end = self.size if count < 0 else min(self.size, start + count)
        if end <= start:
            return b""
        for attempt in range(4):
            try:
                response = self.session.get(
                    self.url, headers={"Range": f"bytes={start}-{end - 1}"}, timeout=(20, 120)
                )
                response.raise_for_status()
                if response.status_code != 206 or len(response.content) != end - start:
                    raise OSError("Publisher did not return the requested ZIP range")
                self.position = end
                return response.content
            except requests.RequestException:
                if attempt == 3:
                    raise
                time.sleep(2**attempt)


def acquire(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    archive = zipfile.ZipFile(RemoteZip(args.url))
    prefixes = (f"{args.scene}/images/", f"{args.scene}/images_4/", f"{args.scene}/sparse/")
    selected = {f"{args.scene}/{name}" for name in args.members} if args.members else None
    members = [
        m
        for m in archive.infolist()
        if not m.is_dir()
        and (
            m.filename in selected
            if selected is not None
            else m.filename.startswith(prefixes) or m.filename == f"{args.scene}/poses_bounds.npy"
        )
    ]
    if selected is not None and {m.filename for m in members} != selected:
        raise ValueError("A selected source member is absent from the archive")
    receipt_path = output / "source.json"
    receipt = (
        json.loads(receipt_path.read_text())
        if receipt_path.exists()
        else {
            "url": args.url,
            "scene": args.scene,
            "license": args.license,
            "license_url": args.license_url,
            "files": {},
            "complete": False,
            "georeferenced": False,
            "flight_qualified": False,
        }
    )
    if receipt["url"] != args.url or receipt["scene"] != args.scene:
        raise ValueError("Output already belongs to a different photo source")
    receipt.update({"attribution": args.attribution, "project_url": args.project_url})
    if selected is not None:
        receipt["selected_members"] = [m.filename for m in members]
    worker = threading.local()

    def fetch(member):
        relative = Path(member.filename).relative_to(args.scene)
        target = (output / relative).resolve()
        if not target.is_relative_to(output):
            raise ValueError("ZIP member escapes the scene directory")
        key = relative.as_posix()
        old = receipt["files"].get(key)
        if (
            old
            and target.exists()
            and target.stat().st_size == old["bytes"]
            and hashlib.sha256(target.read_bytes()).hexdigest() == old["sha256"]
        ):
            return key, old
        # Each worker owns its seek position and network session.
        if not hasattr(worker, "archive"):
            worker.archive = zipfile.ZipFile(RemoteZip(args.url))
        data = worker.archive.read(member)  # zipfile verifies the publisher's CRC32.
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_suffix(target.suffix + ".part")
        staged.write_bytes(data)
        staged.replace(target)
        return key, {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "crc32": f"{member.CRC:08x}",
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for index, (name, record) in enumerate(pool.map(fetch, members), 1):
            receipt["files"][name] = record
            receipt["complete"] = index == len(members)
            staged = receipt_path.with_suffix(".tmp")
            staged.write_text(json.dumps(receipt, indent=2) + "\n")
            staged.replace(receipt_path)
            print(f"Photo scene: {index}/{len(members)} {name}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog", type=Path, default=Path(__file__).parent / "data/photo-scenes.json"
    )
    parser.add_argument("--catalog-scene")
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--reserve-gib", type=float, default=8)
    parser.add_argument("--url")
    parser.add_argument("--scene")
    parser.add_argument(
        "--members",
        nargs="+",
        help="Selected ZIP paths relative to --scene; omit for the full photo scene",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--license")
    parser.add_argument("--license-url")
    parser.add_argument("--attribution")
    parser.add_argument("--project-url")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.catalog_scene:
        acquire_catalog(args)
    else:
        for name in ("url", "scene", "license", "license_url", "attribution", "project_url"):
            if not getattr(args, name):
                parser.error(f"--{name.replace('_', '-')} is required for remote ZIP acquisition")
        acquire(args)
