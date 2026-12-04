"""Sample calibrated photographs and survey textures into metric surface Gaussians."""

import argparse
import hashlib
import json
import math
import tempfile
from pathlib import Path

import numpy as np
from city_gaussians import PROPERTIES, SH_C0, texture_rgb, triangle_batches
from PIL import Image


def sample(triangles, photo, spacing, rng):
    edges = triangles[:, 1:, :3] - triangles[:, :1, :3]
    cross = np.cross(edges[:, 0], edges[:, 1])
    area = np.linalg.norm(cross, axis=1) * 0.5
    counts = np.ceil(area / spacing**2).astype(int)
    face = np.repeat(np.arange(len(counts)), counts)
    # A stratified equal-area parameter and a rotated golden-angle sequence
    # cover each triangle without allocating a dense texture atlas.
    index = np.arange(len(face)) - np.repeat(np.cumsum(counts) - counts, counts)
    radial = np.sqrt((index + 0.5) / counts[face])
    angle = (index * 0.61803398875 + np.repeat(rng.random(len(counts)), counts)) % 1
    weights = np.stack((1 - radial, radial * (1 - angle), radial * angle), axis=1)
    samples = np.einsum("ni,nij->nj", weights, triangles[face])
    normal = cross[face] / (2 * area[face, None])
    # Isotropic tangent axes leave the choice of rotation about the normal free.
    normal = np.where(normal[:, 2:] < 0, -normal, normal)
    quat = np.column_stack((1 + normal[:, 2], -normal[:, 1], normal[:, 0], np.zeros(len(face))))
    quat /= np.linalg.norm(quat, axis=1)[:, None]
    radius = 0.83 * np.sqrt(area[face] / counts[face])
    rows = np.zeros((len(face), len(PROPERTIES)), dtype="<f4")
    rows[:, :3], rows[:, 3:6] = samples[:, :3], normal
    rows[:, 6:9] = (texture_rgb(photo, samples[:, 3:]) - 0.5) / SH_C0
    rows[:, 9] = math.log(0.96 / 0.04)
    rows[:, 10:13] = np.log(np.maximum(0.0004, np.column_stack((radius, radius, radius * 0.12))))
    rows[:, 13:] = quat
    return rows


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024**2), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_surface(mesh, materials, output, metadata):
    output.mkdir(parents=True, exist_ok=True)
    target = output / "scene.ply"
    count_marker = "0" * 20
    header = (
        "ply\nformat binary_little_endian 1.0\nelement vertex "
        + count_marker
        + "\n"
        + "".join("property float " + field + "\n" for field in PROPERTIES)
        + "end_header\n"
    ).encode()
    counts = {}
    atlas_prefix = 0
    current_material = None
    rng = np.random.default_rng(82)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        staged = Path(temp) / target.name
        with staged.open("wb") as out:
            out.write(header)
            for material, triangles in triangle_batches(mesh, batch_size=256, with_material=True):
                if material != current_material:
                    texture, spacing = materials[material]
                    with Image.open(texture) as image:
                        photo = np.asarray(image.convert("RGB"))
                    current_material = material
                rows = sample(triangles, photo, spacing, rng)
                out.write(rows.tobytes())
                if material == "photo0" and counts.keys() <= {"photo0"}:
                    atlas_prefix += len(rows)
                counts[material] = counts.get(material, 0) + len(rows)
            count = sum(counts.values())
            out.seek(header.index(count_marker.encode()))
            out.write(f"{count:020d}".encode())
        metadata.update(
            sha256=checksum(staged),
            gaussians=count,
            mesh_sha256=checksum(mesh),
            gaussians_per_material=counts,
        )
        if metadata.get("coordinate_system") == "Gazebo world metres":
            if atlas_prefix != counts.get("photo0", 0):
                raise ValueError(
                    "Expected the original survey atlas before the facade observations"
                )
            metadata["atlas_prefix_vertices"] = atlas_prefix
        receipt = staged.with_suffix(".json")
        receipt.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        staged.replace(target)
        receipt.replace(target.with_suffix(".json"))
    print(count, "metric surface Gaussians", flush=True)


def build(world, data, output, spacing):
    geometry = json.loads((world / "geometry.json").read_bytes())
    if geometry["photo_source_sha256"] != checksum(data / "source.json"):
        raise ValueError("World and photographs have different calibration receipts")
    materials = {
        f"photo{i}": (data / "images" / name, spacing)
        for i, name in enumerate(geometry["camera_textures"])
    }
    metadata = dict(
        representation="photo_coloured_laser_surface_gaussians",
        coordinate_system=geometry["coordinate_system"],
        photo_source_sha256=geometry["photo_source_sha256"],
        display_cell_m=geometry.get("display_cell_m", 0),
        spacing_m=spacing,
        camera_textures=geometry["camera_textures"],
        license="CC BY-NC-SA 4.0",
    )
    write_surface(world / "facade.obj", materials, output, metadata)


def build_facades(world, output, spacing, atlas_spacing):
    # The survey retexturer assigns photo0 to the original atlas and photo1+
    # to the full-resolution observations agreeing on the vertical surfaces.
    materials = {}
    for line in (world / "campus.mtl").read_text(encoding="utf-8").splitlines():
        kind, _, value = line.partition(" ")
        if kind == "newmtl":
            name = value.strip()
        elif kind == "map_Kd":
            materials[name] = (
                world / value.strip(),
                atlas_spacing if name == "photo0" else spacing,
            )
    metadata = dict(
        representation="photographed_survey_surface_gaussians",
        coordinate_system="Gazebo world metres",
        world_sha256=checksum(world / "world.sdf"),
        collision_sha256=checksum(world / "collision.stl"),
        textures={name: checksum(path) for name, (path, _) in materials.items()},
        facade_spacing_m=spacing,
        atlas_spacing_m=atlas_spacing,
        attribution=(world / "ATTRIBUTION.txt").read_text(encoding="utf-8"),
    )
    write_surface(world / "campus.obj", materials, output, metadata)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--world", type=Path, help="Laser-survey scene")
    inputs.add_argument("--facade-world", type=Path, help="Scene exported by retexture-survey.py")
    parser.add_argument("--data", type=Path, help="Calibrated photographs for a laser-survey scene")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--spacing", default=0.023, type=float)
    parser.add_argument(
        "--atlas-spacing",
        default=0.28,
        type=float,
        help="Spacing on original, lower-resolution atlas surfaces",
    )
    args = parser.parse_args()
    if args.spacing <= 0 or args.atlas_spacing <= 0:
        parser.error("Spacing must be positive")
    if args.facade_world:
        build_facades(args.facade_world, args.output, args.spacing, args.atlas_spacing)
    elif args.data:
        build(args.world, args.data, args.output, args.spacing)
    else:
        parser.error("--world requires --data")
