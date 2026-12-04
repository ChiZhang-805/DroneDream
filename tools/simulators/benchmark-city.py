"""Measure an actual Gazebo city scene, cameras and falling collision probe.

Runs a separate Transport partition, never opens a GUI or connects to a vehicle.
This is a scene benchmark, not a flight or natural-language mission acceptance.
"""

import argparse
import hashlib
import json
import math
import os
import re
import signal
import statistics
import struct
import subprocess
import threading
import time
import uuid
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import parse as parse_xml


def process_group_rss_kib(group):
    """RSS sum includes shared pages; use its trend, not as unique RAM usage."""
    total = 0
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(") ", 1)[1].split()
            if int(fields[2]) == group:
                total += int(fields[21]) * os.sysconf("SC_PAGE_SIZE") // 1024
        except (FileNotFoundError, ProcessLookupError):
            continue
    return total


def png_rgb(path, width, height, data, step):
    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload))
        )

    scanlines = b"".join(b"\0" + data[row * step : row * step + width * 3] for row in range(height))
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(scanlines))
        + chunk(b"IEND", b"")
    )


def prepare_world(
    source,
    destination,
    camera_xyz,
    target_xyz,
    probe_xyz,
    width,
    height,
    sensors,
    depth_width,
    depth_height,
    sensor_hz,
    probe_shape="sphere",
):
    document = parse_xml(source)
    world = document.getroot().find("world")
    world.set("name", "city_benchmark")
    for element in document.iter():
        if element.tag in {"uri", "albedo_map"}:
            element.text = str((source.parent / element.text).resolve())
    camera_model = ET.SubElement(world, "model", name="benchmark_camera")
    ET.SubElement(camera_model, "static").text = "true"
    dx, dy, dz = (target_xyz[i] - camera_xyz[i] for i in range(3))
    yaw, pitch = math.atan2(dy, dx), -math.atan2(dz, math.hypot(dx, dy))
    ET.SubElement(camera_model, "pose").text = " ".join(map(str, [*camera_xyz, 0, pitch, yaw]))
    camera_link = ET.SubElement(camera_model, "link", name="view")
    for name, kind, w, h in [
        ("rgb", "camera", width, height),
        ("depth", "depth_camera", depth_width, depth_height),
    ]:
        if name not in sensors:
            continue
        sensor = ET.SubElement(camera_link, "sensor", name=name, type=kind)
        ET.SubElement(sensor, "always_on").text = "true"
        ET.SubElement(sensor, "update_rate").text = str(sensor_hz)
        ET.SubElement(sensor, "topic").text = f"/city_benchmark/{name}"
        camera = ET.SubElement(sensor, "camera")
        ET.SubElement(camera, "horizontal_fov").text = "1.3"
        image = ET.SubElement(camera, "image")
        for tag, value in [("width", w), ("height", h), ("format", "R8G8B8")]:
            ET.SubElement(image, tag).text = str(value)
        clip = ET.SubElement(camera, "clip")
        ET.SubElement(clip, "near").text = "0.1"
        ET.SubElement(clip, "far").text = "1000"
    probe = ET.SubElement(world, "model", name="collision_probe")
    ET.SubElement(probe, "pose").text = " ".join(map(str, [*probe_xyz, 0, 0, 0]))
    link = ET.SubElement(probe, "link", name="body")
    inertia = ET.SubElement(link, "inertial")
    ET.SubElement(inertia, "mass").text = "1"
    tensor = ET.SubElement(inertia, "inertia")
    for axis in ("ixx", "iyy", "izz"):
        ET.SubElement(tensor, axis).text = "0.016" if probe_shape == "sphere" else str(0.4**2 / 6)
    for kind in ("visual", "collision"):
        geometry = ET.SubElement(ET.SubElement(link, kind, name="probe"), "geometry")
        shape = ET.SubElement(geometry, probe_shape)
        if probe_shape == "sphere":
            ET.SubElement(shape, "radius").text = "0.2"
        else:
            ET.SubElement(shape, "size").text = "0.4 0.4 0.4"
    plugin = ET.SubElement(
        probe,
        "plugin",
        filename="gz-sim-pose-publisher-system",
        name="gz::sim::systems::PosePublisher",
    )
    for tag, value in [
        ("publish_link_pose", "false"),
        ("publish_model_pose", "true"),
        ("use_pose_vector_msg", "true"),
        ("update_frequency", "20"),
    ]:
        ET.SubElement(plugin, tag).text = value
    ET.indent(document)
    document.write(destination, encoding="unicode")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--sensors", choices=["both", "rgb", "depth"], default="both")
    parser.add_argument("--depth-width", type=int, default=640)
    parser.add_argument("--depth-height", type=int, default=480)
    parser.add_argument("--sensor-hz", type=float, default=20.0)
    parser.add_argument("--camera", type=float, nargs=3, default=[-200, -220, 230])
    parser.add_argument("--target", type=float, nargs=3, default=[0, 0, 25])
    parser.add_argument("--probe", type=float, nargs=3, required=True)
    parser.add_argument(
        "--probe-surface", type=float, help="Expected height of the flat support below the probe"
    )
    parser.add_argument("--probe-shape", choices=["sphere", "box"], default="sphere")
    parser.add_argument(
        "--render-mode",
        choices=["egl", "display"],
        default="display",
        help="display uses WSLg GPU rendering without opening a GUI; egl needs a compatible device",
    )
    args = parser.parse_args()
    sensors = ("rgb", "depth") if args.sensors == "both" else (args.sensors,)
    args.output.mkdir(parents=True, exist_ok=True)
    world = args.output / "benchmark.sdf"
    prepare_world(
        args.scene / "world.sdf",
        world,
        args.camera,
        args.target,
        args.probe,
        args.width,
        args.height,
        sensors,
        args.depth_width,
        args.depth_height,
        args.sensor_hz,
        args.probe_shape,
    )
    scene_manifest = json.loads((args.scene / "scene.json").read_text())
    input_files = {"world.sdf", "scene.json"}
    for resource in scene_manifest["resources"]:
        input_files.add(resource["uri"])
        input_files.add(str(Path(resource["uri"]).with_suffix(".mtl")))
        if resource.get("texture"):
            input_files.add(resource["texture"])
    input_hashes = {}
    for name in sorted(input_files):
        with (args.scene / name).open("rb") as stream:
            input_hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    os.environ["GZ_PARTITION"] = "city-benchmark-" + uuid.uuid4().hex
    os.environ["GZ_SIM_RESOURCE_PATH"] = str(args.scene.resolve())
    from gz.msgs10.image_pb2 import Image
    from gz.msgs10.pose_v_pb2 import Pose_V
    from gz.msgs10.world_stats_pb2 import WorldStatistics
    from gz.transport13 import Node

    lock = threading.Lock()
    state = {"rgb": [], "depth": [], "rtf": [], "poses": [], "clock": []}
    latest = {}
    node = Node()

    def rgb(message):
        with lock:
            state["rgb"].append(time.monotonic())
            latest["rgb"] = (message.width, message.height, bytes(message.data), message.step)

    def depth(message):
        with lock:
            state["depth"].append(time.monotonic())
            latest["depth"] = bytes(message.data)

    def stats(message):
        with lock:
            state["rtf"].append(message.real_time_factor)
            state["clock"].append(
                (time.monotonic(), message.sim_time.sec + message.sim_time.nsec * 1.0e-9)
            )

    def pose(message):
        with lock:
            for item in message.pose:
                if item.name == "collision_probe":
                    state["poses"].append([item.position.x, item.position.y, item.position.z])

    if "rgb" in sensors:
        node.subscribe(Image, "/city_benchmark/rgb", rgb)
    if "depth" in sensors:
        node.subscribe(Image, "/city_benchmark/depth", depth)
    node.subscribe(WorldStatistics, "/world/city_benchmark/stats", stats)
    node.subscribe(Pose_V, "/model/collision_probe/pose", pose)
    started = time.monotonic()
    process = None
    ready_at = None
    memory = []
    next_memory = started
    with (args.output / "gazebo.log").open("w") as log:
        try:
            command = ["/usr/bin/gz", "sim", "-s", "-r", "-v", "3", str(world)]
            if args.render_mode == "egl":
                command.append("--headless-rendering")
            process = subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
                command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
            )
            while time.monotonic() - started < 180 + args.seconds:
                now = time.monotonic()
                if now >= next_memory:
                    memory.append([now - started, process_group_rss_kib(process.pid)])
                    next_memory = now + 1
                with lock:
                    ready = all(state[name] for name in sensors) and bool(state["rtf"])
                if ready and ready_at is None:
                    ready_at = time.monotonic()
                    print(f"Sensors ready after {ready_at - started:.2f} s", flush=True)
                if ready_at is not None and time.monotonic() - ready_at >= args.seconds:
                    break
                if process.poll() is not None:
                    break
                time.sleep(0.2)
        finally:
            if process and process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
    with lock:
        result = {
            "scene": str(args.scene),
            "benchmark": "static-city-rgb-depth-and-collision",
            "flight_acceptance": False,
            "startup_seconds": ready_at - started if ready_at else None,
            "render_mode": args.render_mode,
            "wall_seconds": time.monotonic() - started,
            "sensors": sensors,
            "camera_position_enu_m": args.camera,
            "camera_target_enu_m": args.target,
            "rgb_resolution": [args.width, args.height] if "rgb" in sensors else None,
            "depth_resolution": [args.depth_width, args.depth_height]
            if "depth" in sensors
            else None,
            "requested_sensor_hz": args.sensor_hz,
            "rtf_median": statistics.median(state["rtf"][5:]) if len(state["rtf"]) > 5 else None,
            "probe_shape": args.probe_shape,
            "probe_start": args.probe,
            "probe_final": state["poses"][-1] if state["poses"] else None,
        }
        if args.probe_surface is not None:
            poses = state["poses"]
            contact = {"expected_height_m": args.probe_surface, "supported": False}
            if len(poses) >= 10:
                x, y, z = poses[-1]
                gap = z - 0.2 - args.probe_surface
                drift = math.hypot(x - args.probe[0], y - args.probe[1])
                z_span = max(p[2] for p in poses[-10:]) - min(p[2] for p in poses[-10:])
                contact.update(
                    bottom_gap_m=gap,
                    xy_drift_m=drift,
                    final_z_span_m=z_span,
                    supported=abs(gap) < 0.12
                    and drift < 2
                    and z_span < 0.03
                    and args.probe[2] - z > 0.5,
                )
            result["probe_contact"] = contact
        result["process_group_rss_kib"] = memory
        result["input_files_sha256"] = input_hashes
        result["memory_measurement"] = (
            "process group RSS sum; shared pages may be counted more than once"
        )
        result["render_environment"] = {
            key: os.environ[key]
            for key in (
                "GALLIUM_DRIVER",
                "MESA_D3D12_DEFAULT_ADAPTER_NAME",
                "LIBGL_ALWAYS_SOFTWARE",
                "LP_NUM_THREADS",
            )
            if key in os.environ
        }
        render_log = Path.home() / ".gz/rendering/ogre2.log"
        if (
            render_log.exists()
            and render_log.stat().st_mtime >= time.time() - result["wall_seconds"] - 5
        ):
            render_text = render_log.read_text(errors="replace")
            result["renderer"] = re.findall(r"GL_RENDERER = ([^\r\n]+)", render_text)
        clocks = [
            (wall, sim) for wall, sim in state["clock"] if ready_at is not None and wall >= ready_at
        ]
        if len(clocks) > 1:
            result["measured_real_time_factor"] = (clocks[-1][1] - clocks[0][1]) / (
                clocks[-1][0] - clocks[0][0]
            )
        for kind in sensors:
            times = [t for t in state[kind] if ready_at is not None and t >= ready_at]
            result[kind + "_frames"] = len(times)
            result[kind + "_wall_hz"] = (
                (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 else 0.0
            )
        if "rgb" in latest:
            png_rgb(args.output / "camera.png", *latest["rgb"])
        if "depth" in latest:
            values = [
                v[0]
                for v in struct.iter_unpack("<f", latest["depth"])
                if math.isfinite(v[0]) and v[0] > 0
            ]
            result["finite_depth_pixels"] = len(values)
            result["depth_min_max_m"] = [min(values), max(values)] if values else None
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {
                key: value
                for key, value in result.items()
                if key not in {"process_group_rss_kib", "input_files_sha256"}
            }
        ),
        flush=True,
    )
    if not ready_at:
        raise SystemExit(
            "Gazebo did not produce the requested camera streams and world statistics; "
            "see gazebo.log"
        )
    if args.probe_surface is not None and not result["probe_contact"]["supported"]:
        raise SystemExit(
            "Falling probe did not settle on the expected local surface; see result.json"
        )


if __name__ == "__main__":
    main()
