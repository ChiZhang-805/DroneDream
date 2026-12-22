"""Partition a large observed OBJ without reducing geometry or texture resolution.

Source-local coordinates are preserved. This importer does not infer metres,
georeferencing, collision validity or flight qualification from an OBJ filename.
The binary index is replaceable developer cache, not a second source asset.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import time
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def index_directory(path, cache=None):
    """Keep workspace indexes out of the publisher's extracted model."""
    path = Path(path).resolve()
    dataset = path.parent.parent
    if path.parent.name == "extracted" and dataset.parent.name == "photogrammetry":
        assets = dataset.parent.parent.parent
        if (
            assets.name == "Assets"
            and dataset.parent.parent.name == "maps"
            and (cache is None or Path(cache).resolve() == dataset / "index")
        ):
            return assets.parent / "Caches" / "geometry" / dataset.name
    if cache is None:
        raise ValueError("Specify --cache for an OBJ outside the workspace map inputs")
    return Path(cache)


def complete_index(data, cache, signature):
    sizes = {"v": 24, "vt": 8, "f": 24}
    try:
        arrays = data["arrays"]
        if data["source"] != signature or not {"v", "vt"}.issubset(arrays):
            return False
        for entry in arrays.values():
            path = cache / entry["file"]
            if (path.parent != cache or not path.is_file()
                    or path.stat().st_size != entry["count"] * sizes[entry["kind"]]):
                return False
    except (KeyError, OSError, TypeError, AttributeError):
        return False
    return True


def index_obj(path, cache):
    path, cache = Path(path), Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    signature = {"bytes": path.stat().st_size, "sha256": digest(path)}
    receipt = cache / "index.json"
    if receipt.exists():
        try:
            data = json.loads(receipt.read_bytes())
        except (ValueError, OSError):
            data = None
        if complete_index(data, cache, signature):
            return data
    streams, counts = {}, {}
    material, kind, rows, seen = None, None, [], set()

    def flush():
        if not rows:
            return
        key = material if kind == "f" else kind
        if key not in streams:
            name = "faces-" + str(len(counts)) if kind == "f" else kind
            streams[key] = (cache / (name + ".bin")).open("wb")
            counts[key] = {"file": name + ".bin", "count": 0, "kind": kind}
        if kind == "f":
            # RealityCapture triangulated OBJ has position/UV/normal triples.
            array = np.fromstring(
                " ".join(rows).replace("/", " "), sep=" ", dtype=np.int64
            ).reshape(-1, 3, 3)
            array = (array[:, :, :2] - 1).astype("<u4")
        else:
            width = 3 if kind == "v" else 2
            array = (
                np.fromstring(" ".join(rows), sep=" ")
                .reshape(-1, width)
                .astype("<f8" if kind == "v" else "<f4")
            )
        array.tofile(streams[key])
        counts[key]["count"] += len(array)
        rows.clear()

    try:
        with path.open(encoding="utf-8", buffering=8 * 1024 * 1024) as source:
            for line in source:
                if line.startswith("usemtl "):
                    flush()
                    material = line.split(maxsplit=1)[1].strip()
                elif line.startswith(("v ", "vt ", "f ")):
                    tag, value = line.split(maxsplit=1)
                    if tag != kind:
                        flush()
                        kind = tag
                        if tag not in seen:
                            print("Indexing", tag, flush=True)
                            seen.add(tag)
                    if kind == "v":
                        value = " ".join(value.split()[:3])  # optional RGB is not a position
                    rows.append(value.strip())
                    if len(rows) == 65536:
                        flush()
            flush()
    finally:
        for stream in streams.values():
            stream.close()
    result = {"source": signature, "arrays": counts}
    receipt.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def materials(path):
    result, name = {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("newmtl "):
            name = line.split(maxsplit=1)[1]
        elif line.startswith("map_Kd "):
            result[name] = line.split(maxsplit=1)[1]
    return result


def spatial_texture(uv, indices, image, gutter=2):
    """Repack connected UV islands by copying native source pixels.

    No triangle or photograph is resampled. Coordinates retain their exact
    fractional pixel position inside the copied crop. Gutters preserve native
    bilinear samples; mipmaps are regenerated for the spatial atlas.
    """
    triangles = indices.reshape(-1, 3)
    first, second = triangles.ravel(), np.roll(triangles, 1, axis=1).ravel()
    graph = coo_matrix(
        (np.ones(len(first), dtype=np.uint8), (first, second)), shape=(len(uv), len(uv))
    )
    count, labels = connected_components(graph, directed=False)
    pixels = uv.astype(np.float64).copy()
    pixels[:, 0] *= image.width
    pixels[:, 1] = (1 - pixels[:, 1]) * image.height
    low, high = np.full((count, 2), np.inf), np.full((count, 2), -np.inf)
    np.minimum.at(low, labels, pixels)
    np.maximum.at(high, labels, pixels)
    low = np.floor(low).astype(int) - gutter
    high = np.ceil(high).astype(int) + gutter
    sizes = np.maximum(high - low, 1)
    area = int(np.prod(sizes, axis=1).sum())
    # Height-sorted shelves are linear after sorting, even for thousands of
    # small camera-derived UV islands. They never rotate or scale a crop.
    width = 2 ** int(np.ceil(np.log2(max(np.sqrt(area) * 1.1, sizes[:, 0].max(), 1))))
    order = np.lexsort((-sizes[:, 0], -sizes[:, 1]))
    destinations = np.empty((count, 2), dtype=int)
    x, y, row_height = 0, 0, 0
    for island in order:
        w, h = sizes[island]
        if x + w > width:
            y += row_height
            x, row_height = 0, 0
        destinations[island] = x, y
        x += w
        row_height = max(row_height, h)
    height = 2 ** int(np.ceil(np.log2(max(y + row_height, 1))))
    atlas = Image.new(image.mode, (width, height))
    for island in range(count):
        left_top = np.maximum(low[island], 0)
        right_bottom = np.minimum(high[island], image.size)
        crop = image.crop((*left_top, *right_bottom))
        before, after = left_top - low[island], high[island] - right_bottom
        if np.any(before) or np.any(after):
            array = np.asarray(crop)
            padding = [(before[1], after[1]), (before[0], after[0])] + [(0, 0)] * (array.ndim - 2)
            crop = Image.fromarray(np.pad(array, padding, mode="edge"))
        atlas.paste(crop, tuple(destinations[island]))
    coords = ((pixels - low[labels] + destinations[labels]) / [width, height]).astype("<f4")
    return (
        atlas,
        coords,
        {
            "islands": count,
            "source_pixels_copied": area,
            "pixels": [width, height],
            "native_texels_preserved": True,
        },
    )


def write_glb(path, xyz, uv, indices, texture):
    """Source Y-up to glTF Y-up, original photographic PNG kept externally."""
    binary = bytearray()
    views, accessors = [], []
    for values, component, shape in [
        (xyz, 5126, "VEC3"),
        (uv, 5126, "VEC2"),
        (indices, 5125, "SCALAR"),
    ]:
        while len(binary) % 4:
            binary.append(0)
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": values.nbytes})
        binary.extend(values.tobytes())
        item = {
            "bufferView": len(views) - 1,
            "componentType": component,
            "count": len(values),
            "type": shape,
        }
        if shape == "VEC3":
            item.update(min=values.min(axis=0).tolist(), max=values.max(axis=0).tolist())
        accessors.append(item)
    doc = {
        "asset": {"version": "2.0", "generator": "DroneDream observed OBJ partitioner"},
        "extensionsUsed": ["KHR_materials_unlit"],
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [
            {
                "primitives": [
                    {"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}
                ]
            }
        ],
        "materials": [
            {
                "extensions": {"KHR_materials_unlit": {}},
                "doubleSided": True,
                "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0},
            }
        ],
        "textures": [{"source": 0, "sampler": 0}],
        "images": [{"uri": "../textures/" + texture}],
        "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": accessors,
    }
    raw = json.dumps(doc, separators=(",", ":")).encode()
    raw += b" " * (-len(raw) % 4)
    with path.open("wb") as out:
        out.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(raw) + 8 + len(binary)))
        out.write(struct.pack("<II", len(raw), 0x4E4F534A))
        out.write(raw)
        out.write(struct.pack("<II", len(binary), 0x004E4942))
        out.write(binary)


def convert(path, cache, output, cell_size, wait_textures=False, spatial_textures=False):
    path, cache, output = Path(path), index_directory(path, cache), Path(output)
    index = index_obj(path, cache)
    arrays = index["arrays"]
    xyz = np.memmap(cache / arrays["v"]["file"], dtype="<f8", mode="r").reshape(-1, 3)
    uv = np.memmap(cache / arrays["vt"]["file"], dtype="<f4", mode="r").reshape(-1, 2)
    material_textures = materials(path.with_suffix(".mtl"))
    (output / "tiles").mkdir(parents=True, exist_ok=True)
    (output / "textures").mkdir(exist_ok=True)
    parts, textures, total = [], {}, 0
    for material, entry in sorted(
        arrays.items(), key=lambda item: material_textures.get(item[0], "")
    ):
        if entry["kind"] != "f":
            continue
        texture = path.parent / material_textures[material]
        while wait_textures and not texture.exists():
            print("Waiting for source texture", texture.name, flush=True)
            time.sleep(30)
        if not texture.exists():
            raise FileNotFoundError(texture)
        with Image.open(texture) as image:
            size = list(image.size)
        if spatial_textures:
            image = Image.open(texture)
            image.load()
            source_texture_hash = digest(texture)
        else:
            target = output / "textures" / texture.name
            if not target.exists():
                os.link(texture, target)  # unchanged original bytes, no extra disk copy
            textures["textures/" + texture.name] = {
                "sha256": digest(texture),
                "bytes": texture.stat().st_size,
                "pixels": size,
            }
        faces = np.memmap(cache / entry["file"], dtype="<u4", mode="r").reshape(-1, 3, 2)
        # Disjoint centroid partitions preserve crossing triangles exactly.
        centres = xyz[faces[:, :, 0]].mean(axis=1)
        cells = np.floor(centres[:, [0, 2]] / cell_size).astype(np.int32)
        _, labels = np.unique(cells, axis=0, return_inverse=True)
        order = np.argsort(labels, kind="stable")
        cuts = np.r_[0, np.flatnonzero(np.diff(labels[order])) + 1, len(order)]
        for first, last in zip(cuts[:-1], cuts[1:], strict=True):
            for start in range(first, last, 250000):
                batch = faces[order[start : min(start + 250000, last)]]
                pairs, inverse = np.unique(batch.reshape(-1, 2), axis=0, return_inverse=True)
                positions = xyz[pairs[:, 0]].astype("<f4")
                coords = uv[pairs[:, 1]].copy()
                texture_name = texture.name
                if spatial_textures:
                    atlas, coords, atlas_info = spatial_texture(coords, inverse, image)
                    texture_name = str(len(parts)) + ".png"
                    target = output / "textures" / texture_name
                    atlas.save(target, compress_level=3)
                    atlas.close()
                    textures["textures/" + texture_name] = {
                        **atlas_info,
                        "sha256": digest(target),
                        "bytes": target.stat().st_size,
                        "source_file": texture.name,
                        "source_sha256": source_texture_hash,
                        "source_pixels": size,
                    }
                else:
                    # glTF image UV origin is top-left, whereas OBJ V points up.
                    coords[:, 1] = 1 - coords[:, 1]
                uri = "tiles/" + str(len(parts)) + ".glb"
                write_glb(output / uri, positions, coords, inverse.astype("<u4"), texture_name)
                local = positions[:, [0, 2, 1]].copy()
                local[:, 1] *= -1
                parts.append(
                    {
                        "uri": uri,
                        "sha256": digest(output / uri),
                        "triangles": len(batch),
                        "bounds_local": [local.min(axis=0).tolist(), local.max(axis=0).tolist()],
                    }
                )
                total += len(batch)
        if spatial_textures:
            image.close()
        print(
            json.dumps({"material": material, "triangles": len(faces), "partitions": len(parts)}),
            flush=True,
        )
        manifest = {
            "source": index["source"],
            "source_path": str(path),
            "partitioned": True,
            "coordinate_frame": "source-local-z-up",
            "units": "unverified source units",
            "georeferencing_verified": False,
            "qualified_for_flight": False,
            "complete": total == sum(e["count"] for e in arrays.values() if e["kind"] == "f"),
            "texture_layout": "spatial_native_texels" if spatial_textures else "source_atlases",
            "triangles": total,
            "partitions": parts,
            "files": textures,
        }
        temporary = output / "scene.json.part"
        temporary.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        temporary.replace(output / "scene.json")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument(
        "--cache", type=Path, help="Binary index directory (automatic for workspace maps)"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--cell-size", type=float, required=True, help="In original OBJ units, not assumed metres"
    )
    parser.add_argument("--wait-textures", action="store_true")
    parser.add_argument(
        "--spatial-textures",
        action="store_true",
        help="Copy native-resolution UV islands into spatially loadable texture atlases",
    )
    args = parser.parse_args()
    convert(
        args.source,
        args.cache,
        args.output,
        args.cell_size,
        args.wait_textures,
        args.spatial_textures,
    )
