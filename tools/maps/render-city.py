"""Fresh-import city GLB evidence using authored ENU views, without opening UI."""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--size", type=int, default=1200)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    args.input = args.input.resolve()
    args.output = args.output.resolve()
    with args.input.open("rb") as source:
        input_sha256 = hashlib.file_digest(source, "sha256").hexdigest()
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    started = time.monotonic()
    bpy.ops.import_scene.gltf(filepath=str(args.input))
    imported_seconds = time.monotonic() - started
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    corners = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
    low = Vector(tuple(min(c[i] for c in corners) for i in range(3)))
    high = Vector(tuple(max(c[i] for c in corners) for i in range(3)))
    center = (low + high) / 2
    width = max(high.x - low.x, high.y - low.y)
    camera_data = bpy.data.cameras.new("Evidence Camera")
    camera = bpy.data.objects.new("Evidence Camera", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    scene = bpy.context.scene
    scene.camera = camera
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = False
    # Photographic materials are unlit; modest samples preserve captured
    # appearance. Rendering time is evidence-render time, not simulator FPS.
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "CUDA"
    prefs.get_devices()
    gpu_devices = []
    for device in prefs.devices:
        device.use = device.type != "CPU"
        if device.use:
            gpu_devices.append(device.name)
    if gpu_devices:
        scene.cycles.device = "GPU"
    scene.render.resolution_x = args.size
    scene.render.resolution_y = round(args.size * 0.7)
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"
    scene.world.color = (0.18, 0.23, 0.30)
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = width * 1.45
    camera_data.clip_end = width * 10
    args.output.mkdir(parents=True, exist_ok=True)
    views = [
        ("perspective", (-0.8, -1.0, 1.0)),
        ("north", (0, 1.0, 0.65)),
        ("south", (0, -1.0, 0.65)),
        ("east", (1.0, 0, 0.65)),
        ("west", (-1.0, 0, 0.65)),
        ("top", (0, 0, 1.5)),
    ]
    evidence = []
    for name, offset in views:
        camera.location = center + Vector(offset) * width
        camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
        path = args.output / (name + ".png")
        scene.render.filepath = str(path)
        started = time.monotonic()
        bpy.ops.render.render(write_still=True)
        evidence.append(
            {"view": name, "path": path.name, "render_seconds": time.monotonic() - started}
        )
    metrics = {
        "input": str(args.input),
        "input_sha256": input_sha256,
        "representation": "textured_photogrammetry_mesh",
        "blender": bpy.app.version_string,
        "fresh_import_seconds": imported_seconds,
        "bounds_m": [list(low), list(high)],
        "mesh_objects": len(meshes),
        "triangles": sum(len(obj.data.loop_triangles) for obj in meshes),
        "vertices": sum(len(obj.data.vertices) for obj in meshes),
        "textures": len(
            [i for i in bpy.data.images if i.source in {"FILE", "GENERATED"} and i.size[0]]
        ),
        "devices": gpu_devices,
        "views": evidence,
    }
    (args.output / "evidence.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps(metrics), flush=True)


if __name__ == "__main__":
    main()
