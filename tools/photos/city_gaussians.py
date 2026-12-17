"""Transcode observed, textured city surfaces into standard Gaussian PLY.

This is mesh-derived Gaussian splatting, not reconstruction from original
photographs. It cannot restore detail absent from the photogrammetry. The
original triangles remain the collision source; splats never grant flight
qualification. Coordinates stay in the source scene's ENU metres.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

PROPERTIES = ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", (
    'opacity'
), "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
SH_C0 = 0.28209479177387814


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def triangle_batches(path, batch_size=4096, with_material=False):
    """Read indexed, textured triangles without keeping a Python object per face."""
    vertices, uvs = [], []
    with Path(path).open("rb") as source:
        for line in source:
            if line.startswith(b"v "):
                vertices.append(line[2:])
            elif line.startswith(b"vt "):
                uvs.append(line[3:])
    xyz = np.fromstring(b" ".join(vertices), sep=" ").reshape(-1, 3)
    uv = np.fromstring(b" ".join(uvs), sep=" ").reshape(-1, 2)
    del vertices, uvs

    def unpack(lines, fields):
        indices = np.fromstring(
            b" ".join(lines).replace(b"/", b" "), sep=" ", dtype=np.int64
        ).reshape(len(lines), 3, fields)
        if (indices[:, :, :2] < 1).any():
            raise ValueError("Expected positive absolute OBJ indices in generated mesh")
        return np.concatenate((xyz[indices[:, :, 0] - 1], uv[indices[:, :, 1] - 1]), axis=2)

    faces, fields, material = [], 0, None
    with Path(path).open("rb") as source:
        for line in source:
            if with_material and line.startswith(b"usemtl "):
                if faces:
                    yield material, unpack(faces, fields)
                    faces.clear()
                material = line[7:].strip().decode("utf-8")
            if not line.startswith(b"f "):
                continue
            face = line[2:]
            columns = face.count(b"/")
            if columns not in (3, 6) or len(face.split()) != 3 or b"//" in face:
                raise ValueError("Expected three textured vertices per face")
            width = 1 + columns // 3
            if faces and (len(faces) == batch_size or fields != width):
                batch = unpack(faces, fields)
                yield (material, batch) if with_material else batch
                faces.clear()
            fields = width
            faces.append(face)
    if faces:
        batch = unpack(faces, fields)
        yield (material, batch) if with_material else batch


def subdivide(triangles, spacing, texture_size=None, texel_step=None):
    """Retain both geometric spacing and photographic texel detail.

    A fixed world-space spacing can discard sharp facade texture even on a
    small triangle. Split in the stricter of the two metrics, preserving UVs.
    """
    pending = triangles
    while len(pending):
        edge = pending[:, [1, 2, 0], :3] - pending[:, :, :3]
        lengths = np.sum(edge * edge, axis=2) / (spacing * spacing)
        if texel_step is not None:
            uv_edge = (pending[:, [1, 2, 0], 3:] - pending[:, :, 3:]) * texture_size
            lengths = np.maximum(lengths, np.sum(uv_edge * uv_edge, axis=2) / texel_step**2)
        split = np.max(lengths, axis=1) > 1
        yield pending[~split]
        pending = pending[split]
        if len(pending):
            longest = np.argmax(lengths[split], axis=1)
            ordered = pending[
                np.arange(len(pending))[:, None], (longest[:, None] + np.arange(3)) % 3
            ]
            a, b, c = ordered[:, 0], ordered[:, 1], ordered[:, 2]
            middle = (a + b) / 2
            pending = np.concatenate(
                (np.stack((a, middle, c), axis=1), np.stack((middle, b, c), axis=1))
            )


def texture_rgb(texture, uv):
    """Bilinear sRGB texture sampling, OBJ V upward, decoded image rows down."""
    height, width = texture.shape[:2]
    # Normalized GPU UVs address pixel centres at (i + .5) / size.
    # Using size - 1 shifts photographed details by up to half a pixel.
    x = np.clip(uv[:, 0] * width - 0.5, 0, width - 1)
    y = np.clip((1 - uv[:, 1]) * height - 0.5, 0, height - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    return (
        (1 - fy) * ((1 - fx) * texture[y0, x0] + fx * texture[y0, x1])
        + fy * ((1 - fx) * texture[y1, x0] + fx * texture[y1, x1])
    ) / 255.0


def quaternions(rotation):
    """Right-handed rotation matrices to normalized scalar-first quaternions."""
    r = rotation
    q = np.empty((len(r), 4))
    trace = np.trace(r, axis1=1, axis2=2)
    positive = trace > 0
    s = np.sqrt(trace[positive] + 1) * 2
    m = r[positive]
    q[positive] = np.stack(
        (
            s / 4,
            (m[:, 2, 1] - m[:, 1, 2]) / s,
            (m[:, 0, 2] - m[:, 2, 0]) / s,
            (m[:, 1, 0] - m[:, 0, 1]) / s,
        ),
        axis=1,
    )
    largest = np.argmax(np.diagonal(r, axis1=1, axis2=2), axis=1)
    for i in range(3):
        mask = ~positive & (largest == i)
        m = r[mask]
        j, k = (i + 1) % 3, (i + 2) % 3
        s = np.sqrt(1 + m[:, i, i] - m[:, j, j] - m[:, k, k]) * 2
        part = np.zeros((len(m), 4))
        part[:, 0] = (m[:, k, j] - m[:, j, k]) / s
        part[:, i + 1] = s / 4
        part[:, j + 1] = (m[:, j, i] + m[:, i, j]) / s
        part[:, k + 1] = (m[:, k, i] + m[:, i, k]) / s
        q[mask] = part
    return q / np.linalg.norm(q, axis=1)[:, None]


def surface_gaussians(triangles, texture):
    xyz = triangles[:, :, :3]
    normal = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
    area2 = np.linalg.norm(normal, axis=1)
    keep = area2 > 1e-10
    triangles, xyz, normal = triangles[keep], xyz[keep], normal[keep]
    normal /= area2[keep, None]
    center = xyz.mean(axis=1)
    delta = xyz - center[:, None]
    # Triangle second moment gives anisotropic surface axes. Overlap factor
    # covers neighbouring samples; small normal thickness avoids point discs.
    covariance = np.einsum("nvi,nvj->nij", delta, delta) / 12
    eigenvalues, rotation = np.linalg.eigh(covariance)
    rotation[:, :, 0] *= np.linalg.det(rotation)[:, None]
    scales = np.maximum(np.sqrt(np.maximum(eigenvalues, 0)) * 2.6, 0.003)
    colors = texture_rgb(texture, triangles[:, :, 3:].mean(axis=1))
    rows = np.empty((len(center), len(PROPERTIES)), dtype="<f4")
    rows[:, :3], rows[:, 3:6] = center, normal
    rows[:, 6:9] = (colors - 0.5) / SH_C0
    rows[:, 9] = math.log(0.98 / 0.02)
    rows[:, 10:13] = np.log(scales)
    rows[:, 13:] = quaternions(rotation)
    return rows


def convert(scene, output, spacing, bounds=None, texel_step=None):
    scene, output = Path(scene).resolve(), Path(output).resolve()
    metadata = json.loads((scene / "scene.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=True)
    path = output / "scene.ply"
    count_marker = "0" * 20
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        "comment textured surface sampling in the source map frame, metres\n"
        f"element vertex {count_marker}\n"
        + "".join(f"property float {p}\n" for p in PROPERTIES)
        + "end_header\n"
    )
    started = time.monotonic()
    source_hashes = {"scene.json": digest(scene / "scene.json")}
    if "package_content_sha256" in metadata:
        source_hashes["package_content_sha256"] = metadata["package_content_sha256"]
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        staged = Path(scratch) / path.name
        with staged.open("wb") as target:
            count = write_cloud(
                target,
                header,
                count_marker,
                scene,
                metadata,
                spacing,
                bounds,
                texel_step,
                source_hashes,
            )
        if not count:
            raise ValueError("No observed surface triangles in the requested extent")
        os.replace(staged, path)
    receipt = {
        "schema_version": "dronedream.city-gaussians.v1",
        "representation": "mesh_derived_3d_gaussians",
        "trained_from_original_photos": False,
        "map_key": metadata["source"].get("map_key", scene.parent.name),
        "coordinate_frame": metadata["source"].get("coordinate_frame", "ENU"),
        "origin_wgs84": metadata["source"]["origin_wgs84"],
        "extent_enu_m": bounds or metadata["extent_enu_m"],
        "attribution": metadata["source"]["attribution"],
        "license": metadata["source"]["license"],
        "source_url": metadata["source"]["source_url"],
        "capture_year": metadata["source"]["capture_year"],
        "source_hashes": source_hashes,
        "converter_sha256": digest(__file__),
        "max_triangle_edge_m": spacing,
        "gaussians": count,
        "max_triangle_texture_edge_px": texel_step,
        "file": path.name,
        "sha256": digest(path),
        "bytes": path.stat().st_size,
        "conversion_seconds": time.monotonic() - started,
        "flight_qualified": False,
        "limitations": [
            "Detail bounded by source imagery",
            "No original multi-view training",
            "Vertical alignment and flight qualification require separate verification",
            "Collision uses the observed mesh, not Gaussian opacity",
        ],
    }
    (output / "scene.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in receipt.items() if k != "source_hashes"}), flush=True)
    return receipt


def convert_campus(package, output, spacing, texel_step):
    """Sample the very same visual used by the packaged Gazebo world, in its frame."""
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp, zipfile.ZipFile(package) as archive:
        scratch = Path(tmp)
        manifest = json.loads(archive.read("manifest.json"))
        records = {f["path"]: f for f in manifest["files"]}

        def extract(member):
            record = records[member]
            destination = scratch / Path(member).name
            with archive.open(member) as src, destination.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if digest(destination) != record["sha256"]:
                raise ValueError(f"Package member digest mismatch: {member}")
            return destination

        ir = json.loads(extract(manifest["asset_ir_path"]).read_bytes())
        entry = ir["simulation_targets"][0]["entrypoint"]
        base = entry.rsplit("/", 1)[0] + "/"
        world = ET.parse(extract(entry)).getroot().find("world")
        model = world.find("model")
        link = model.find("link")
        visual = link.find("visual")
        geometry = visual.find("geometry/mesh")
        if (
            len(world.findall("model")) != 1
            or len(model.findall("link")) != 1
            or len(link.findall("visual")) != 1
        ):
            raise ValueError("Expected one surveyed visual surface")
        for element in (model, link, visual):
            if any(float(x) != 0 for x in element.findtext("pose", "0").split()):
                raise ValueError("The visual requires a pose transform into the world")
        if any(float(x) != 1 for x in geometry.findtext("scale", "1 1 1").split()):
            raise ValueError("The visual has a non-unit scale")
        mesh = extract(base + geometry.findtext("uri"))
        if mesh.suffix != ".obj":
            raise ValueError("Campus transcoding expects a textured OBJ")
        # Find the actual source texture referenced by that particular material.
        material_names = [p for p in records if p.startswith(base) and p.endswith(".mtl")]
        if len(material_names) != 1:
            raise ValueError("Expected one material library")
        diffuse = [
            line.partition(" ")[2].strip()
            for line in extract(material_names[0]).read_text().splitlines()
            if line.strip().startswith("map_Kd ")
        ]
        if len(diffuse) != 1:
            raise ValueError("Expected one diffuse texture")
        texture = extract(base + diffuse[0])
        ref = world.find("spherical_coordinates")
        origin = [float(ref.findtext(k)) for k in ("longitude_deg", "latitude_deg", "elevation")]
        with mesh.open("rb") as src:
            xyz = np.fromstring(
                b" ".join(line[2:] for line in src if line.startswith(b"v ")), sep=" "
            ).reshape(-1, 3)
        extent = [*xyz[:, :2].min(axis=0), *xyz[:, :2].max(axis=0)]
        del xyz
        source_url, capture_year = None, None
        if base + "survey.json" in records:
            survey = json.loads(extract(base + "survey.json").read_bytes())
            source_url = survey.get("sources", {}).get("photo") or survey.get("orthophoto", {}).get(
                "source"
            )
        elif ir["asset_id"] == "dronedream.tum-downtown":
            source_url, capture_year = "https://doi.org/10.5281/zenodo.15282970", 2024
        metadata = {
            "package_content_sha256": manifest["content_sha256"],
            "extent_enu_m": extent,
            "resources": [{"uri": mesh.name, "texture": texture.name}],
            "source": {
                "map_key": ir["asset_id"].removeprefix("dronedream."),
                "origin_wgs84": origin,
                "attribution": extract(base + "ATTRIBUTION.txt").read_text(encoding="utf-8"),
                "license": ir["license_expression"],
                "source_url": source_url,
                "capture_year": capture_year,
            },
        }
        (scratch / "scene.json").write_text(json.dumps(metadata), encoding="utf-8")
        return convert(scratch, output, spacing, texel_step=texel_step)


def write_cloud(
    target, header, count_marker, scene, metadata, spacing, bounds, texel_step, source_hashes
):
    count = 0
    texture_name, texture = None, None
    target.write(header.encode("ascii"))
    for index, resource in enumerate(metadata["resources"]):
        source_path = scene / resource["uri"]
        source_hashes[resource["uri"]] = digest(source_path)
        for triangles in triangle_batches(source_path):
            if bounds is not None:
                xy = triangles[:, :, :2]
                select = (xy.max(axis=1) >= bounds[:2]).all(axis=1) & (
                    xy.min(axis=1) <= bounds[2:]
                ).all(axis=1)
                triangles = triangles[select]
            if not len(triangles):
                continue
            if texture_name != resource["texture"]:
                texture_name = resource["texture"]
                texture_path = scene / texture_name
                source_hashes[texture_name] = digest(texture_path)
                with Image.open(texture_path) as image:
                    texture = np.asarray(image.convert("RGB"))
            for batch in subdivide(triangles, spacing, np.array(texture.shape[1::-1]), texel_step):
                rows = surface_gaussians(batch, texture)
                if bounds is not None:
                    rows = rows[
                        ((rows[:, :2] >= bounds[:2]) & (rows[:, :2] <= bounds[2:])).all(axis=1)
                    ]
                target.write(rows.tobytes())
                count += len(rows)
        if index % 25 == 0:
            print(
                f"Converted {index + 1}/{len(metadata['resources'])}: {count} Gaussians", flush=True
            )
    target.seek(header.index(count_marker))
    target.write(f"{count:020d}".encode("ascii"))
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--scene", type=Path)
    inputs.add_argument(
        "--package", type=Path, help="Campus .ddpkg with one georeferenced, textured OBJ"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--spacing", type=float, default=1.0)
    parser.add_argument("--bounds", type=float, nargs=4)
    parser.add_argument(
        "--texel-step",
        type=float,
        help="Also preserve texture detail at this maximum edge length in source pixels",
    )
    args = parser.parse_args()
    if not math.isfinite(args.spacing) or args.spacing <= 0:
        parser.error("spacing must be positive and finite")
    if args.texel_step is not None and (not math.isfinite(args.texel_step) or args.texel_step <= 0):
        parser.error("texel-step must be positive and finite")
    if args.package:
        if args.bounds:
            parser.error("Campus package conversion uses the full survey extent")
        convert_campus(args.package, args.output, args.spacing, args.texel_step)
    else:
        convert(args.scene, args.output, args.spacing, args.bounds, args.texel_step)
