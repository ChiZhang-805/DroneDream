"""Export the native world and the Gaussian layers used for a recorded Gazebo view."""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

from defusedxml import ElementTree


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def package_visual_layers(package, native_scene, destination):
    """Include the verified native scene's appearance in an importable desktop map."""
    from dronedream_agent_core.asset_packages import (
        AssetFile,
        inspect_ddpkg,
        open_verified_ddpkg,
        package_content_sha256,
    )

    if destination.resolve() in {package.resolve(), native_scene.resolve()}:
        raise ValueError("Choose a distinct output path for the desktop map")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open_verified_ddpkg(package) as (base, inspected), ZipFile(native_scene) as scene:
        ir, manifest = inspected.asset_ir, inspected.manifest
        entry = PurePosixPath(ir.simulation_targets[0].entrypoint)
        appearance = json.loads(scene.read("gaussians/appearance.json"))
        if (
            appearance["map_content_sha256"] != manifest.content_sha256
            or appearance["world"] != entry.name
        ):
            raise ValueError("The Gaussian layers belong to another map revision")
        if manifest.qualification or ir.readiness.runtime_validation_performed:
            raise ValueError("Build from the original, unqualified map source")
        required = {"gaussians/scene.ply", "gaussians/appearance.json", "gaussians/views.json"}
        optional = {"gaussians/survey.json", "gaussians/facade.json", "gaussians/facade.ply"}
        layers = {name for name in scene.namelist() if name.startswith("gaussians/")}
        if not required <= layers <= required | optional:
            raise ValueError("The native scene contains an incomplete or unknown appearance layer")
        if ("gaussians/facade.json" in layers) != ("gaussians/facade.ply" in layers):
            raise ValueError("The facade needs its calibration and point cloud")
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            pending = Path(temporary) / destination.name
            appearance_paths = {(entry.parent / name).as_posix() for name in required | optional}
            base_files = [item for item in ir.files if item.path not in appearance_paths]
            files = list(base_files)
            with ZipFile(pending, "w", ZIP_DEFLATED, compresslevel=1) as output:
                for item in base_files:
                    with (
                        base.open(item.path) as src,
                        output.open(item.path, "w", force_zip64=True) as dst,
                    ):
                        shutil.copyfileobj(src, dst, length=4 * 1024 * 1024)
                for name in sorted(layers):
                    path = (entry.parent / name).as_posix()
                    checksum = hashlib.sha256()
                    with scene.open(name) as src, output.open(path, "w", force_zip64=True) as dst:
                        while chunk := src.read(4 * 1024 * 1024):
                            checksum.update(chunk)
                            dst.write(chunk)
                    is_cloud = path.endswith(".ply")
                    files.append(
                        AssetFile(
                            path=path,
                            sha256=checksum.hexdigest(),
                            size_bytes=scene.getinfo(name).file_size,
                            role="visual" if is_cloud else "metadata",
                            media_type="application/octet-stream"
                            if is_cloud
                            else "application/json",
                        )
                    )
                updated_ir = ir.model_copy(update={"files": files})
                payload = updated_ir.model_dump_json().encode()
                output.writestr(manifest.asset_ir_path, payload)
                ir_file = next(
                    item for item in manifest.files if item.path == manifest.asset_ir_path
                )
                index = [
                    *files,
                    ir_file.model_copy(
                        update={
                            "size_bytes": len(payload),
                            "sha256": hashlib.sha256(payload).hexdigest(),
                        }
                    ),
                ]
                updated_manifest = manifest.model_copy(
                    update={
                        "files": index,
                        "content_sha256": package_content_sha256(index),
                    }
                )
                output.writestr("manifest.json", updated_manifest.model_dump_json())
            inspect_ddpkg(pending)
            pending.replace(destination)


def export(package, camera, cloud, destination, survey=None, detail=None, desktop_package=None):
    outputs = [destination.resolve()]
    if desktop_package:
        outputs.append(desktop_package.resolve())
    inputs = {p.resolve() for p in (package, camera, cloud, survey, detail) if p}
    if len(set(outputs)) != len(outputs) or inputs.intersection(outputs):
        raise ValueError("Use distinct paths for scene inputs and exported archives")
    record = json.loads(camera.read_bytes())
    sensor = record["gaussian_camera"]
    if (
        not sensor["frames"]
        or not record["frames"]
        or bool(sensor["surface_layer"]) != bool(detail)
    ):
        raise ValueError("The input layers must match the recorded Gazebo view")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        pending = Path(temporary) / destination.name
        with (
            ZipFile(package) as source,
            ZipFile(pending, "w", ZIP_DEFLATED, compresslevel=1) as output,
        ):
            hashes = {}

            def copy(stream, name, expected):
                with output.open(name, "w", force_zip64=True) as target:
                    shutil.copyfileobj(stream, target, length=4 * 1024 * 1024)
                hashes[name] = expected

            manifest = json.loads(source.read("manifest.json"))
            if (
                "map_content_sha256" in record
                and record["map_content_sha256"] != manifest["content_sha256"]
            ):
                raise ValueError("The camera was recorded on a different map revision")
            ir = json.loads(source.read(manifest["asset_ir_path"]))
            entry = PurePosixPath(ir["simulation_targets"][0]["entrypoint"])
            world = ElementTree.fromstring(source.read(entry.as_posix())).find("world")
            if world.get("name") != record["gazebo_world"]:
                raise ValueError("The Gazebo recording belongs to a different world")
            resources = {}
            for item in manifest["files"]:
                full = PurePosixPath(item["path"])
                if not full.is_relative_to(entry.parent):
                    continue
                name = full.relative_to(entry.parent)
                if name.is_absolute() or ".." in name.parts or "\\" in str(name):
                    raise ValueError(f"Unexpected scene resource path: {name}")
                if name.suffix.lower() not in {
                    ".sdf",
                    ".obj",
                    ".mtl",
                    ".stl",
                    ".dae",
                    ".jpg",
                    ".png",
                    ".xyz",
                    ".txt",
                }:
                    continue
                with source.open(item["path"]) as stream:
                    copy(stream, name.as_posix(), item["sha256"])
                resources[name.as_posix()] = item["sha256"]
            if "world_sha256" in record and resources[entry.name] != record["world_sha256"]:
                raise ValueError("The native world differs from the camera recording")
            renderer = ["gaussians/scene.ply", "--gazebo-stdio"]
            with cloud.open("rb") as stream:
                copy(stream, renderer[0], sensor["model_sha256"])
            if survey:
                scene = json.loads(survey.read_bytes())
                offset = next(
                    name for name, sha in resources.items() if sha == scene["mesh_offset_sha256"]
                )
                if scene["sha256"] != sensor["model_sha256"]:
                    raise ValueError("Gaussian survey calibration differs from the recorded model")
                fields = (
                    "coordinate_frame",
                    "source_reference_frame",
                    "source_center",
                    "source_radius",
                    "sha256",
                )
                output.writestr("gaussians/survey.json", json.dumps({k: scene[k] for k in fields}))
                renderer += ["--opf-scene", "gaussians/survey.json", "--mesh-offset", offset]
            else:
                identity = [[float(row == col) for col in range(4)] for row in range(4)]
                if sensor["model_from_world"] != identity:
                    raise ValueError("This recorded view requires its original survey calibration")
                renderer += ["--world-sha256", sensor["model_sha256"]]
            if detail:
                layer = json.loads(detail.with_suffix(".json").read_bytes())
                if (
                    layer["world_sha256"] != resources[entry.name]
                    or layer["sha256"] != sensor["surface_sha256"]
                    or layer["world_sha256"] != sensor["detail_world_sha256"]
                ):
                    raise ValueError(
                        "The detail layer does not match this native world and recording"
                    )
                with detail.open("rb") as stream:
                    copy(stream, "gaussians/facade.ply", layer["sha256"])
                output.writestr("gaussians/facade.json", json.dumps(layer, ensure_ascii=False))
                renderer += ["--detail-layer", "gaussians/facade.ply", "--detail-world", entry.name]
            metadata = {
                "world": entry.name,
                "map_content_sha256": manifest["content_sha256"],
                "model_from_world": sensor["model_from_world"],
                "renderer_args": renderer,
            }
            output.writestr("gaussians/appearance.json", json.dumps(metadata, indent=2))
            output.writestr(
                "gaussians/views.json",
                json.dumps(
                    [
                        {k: frame[k] for k in ("position", "orientation_xyzw", "horizontal_fov")}
                        for frame in sensor["frames"]
                    ],
                    indent=2,
                ),
            )
        with ZipFile(pending) as check:
            for name, expected in hashes.items():
                with check.open(name) as stream:
                    if digest(stream) != expected:
                        raise ValueError(f"Scene export differs from recorded source for {name}")
        pending.replace(destination)
    print(destination, destination.stat().st_size, "bytes", flush=True)
    if desktop_package:
        package_visual_layers(package, destination, desktop_package)
        print(desktop_package, desktop_package.stat().st_size, "bytes", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("package", "camera", "cloud", "destination"):
        parser.add_argument(arg, type=Path)
    parser.add_argument(
        "--survey", type=Path, help="OPF calibration for a normalized photogrammetry scene"
    )
    parser.add_argument(
        "--detail", type=Path, help="Registered facade PLY from the recorded sensor"
    )
    parser.add_argument(
        "--desktop-package",
        type=Path,
        help="Also export a desktop map containing these visual layers",
    )
    args = parser.parse_args()
    export(**vars(args))
