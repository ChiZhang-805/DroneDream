"""Exercise a packaged aircraft in the packaged Gazebo world, using local SITL IPC only.

This checks one takeoff, hover and landing. A passing result is not a task-route
qualification. The aircraft package, the world geometry and the chosen launch
surface are preserved; Gazebo and PX4 run in disposable, isolated state.
"""

import argparse
import asyncio
import csv
import hashlib
import importlib.metadata
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from defusedxml.ElementTree import parse as parse_xml

# Use the Runtime venv's protobuf for its MAVSDK client. Gazebo's bindings live
# in Ubuntu's dist-packages and also work with that protobuf.
if "/usr/lib/python3/dist-packages" in sys.path:
    sys.path.remove("/usr/lib/python3/dist-packages")
sys.path.append("/usr/lib/python3/dist-packages")

import school_mission as sitl
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node


def unpack(package, directory):
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        ir = json.loads(archive.read(manifest["asset_ir_path"]))
        for item in ir["files"]:
            path = item["path"]
            if not (directory / path).resolve().is_relative_to(directory):
                raise ValueError(f"Invalid package path: {path}")
            payload = archive.read(path)
            if hashlib.sha256(payload).hexdigest() != item["sha256"]:
                raise ValueError(f"File checksum differs: {path}")
            destination = directory / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
        target = next(
            target
            for target in ir["simulation_targets"]
            if target["simulator"] == "gazebo-harmonic"
        )
    return directory / target["entrypoint"], ir["asset_id"]


def wait_until(condition, seconds, message, processes):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("Simulator or SITL process exited")
        if condition():
            return
        time.sleep(0.5)
    raise TimeoutError(message)


async def connect(pxlog):
    """Load the gRPC client and establish telemetry before the flight clock starts."""
    from mavsdk import System

    match = re.search(r"Server set to listen on [^\s]+:(\d+)", pxlog.read_text(errors="replace"))
    if not match:
        raise RuntimeError("Cannot locate this SITL instance's MAVSDK server")
    system = System(mavsdk_server_address="127.0.0.1", port=int(match.group(1)))
    await asyncio.wait_for(system.connect(), timeout=10)
    await asyncio.wait_for(anext(system.telemetry.position()), timeout=10)
    return system


async def fly_short_track(system, samples, processes, start, stages):
    """Use fresh airborne telemetry for this isolated four-metre SITL check."""
    position = await asyncio.wait_for(anext(system.telemetry.position()), timeout=10)
    latitude = position.latitude_deg
    longitude = position.longitude_deg
    altitude = position.absolute_altitude_m
    degrees_per_metre = math.degrees(1 / (6378137 * math.cos(math.radians(latitude))))
    for label, east in (("outbound", 4.0), ("return", 0.0)):
        await asyncio.wait_for(
            system.action.goto_location(
                latitude, longitude + east * degrees_per_metre, altitude, float("nan")
            ),
            timeout=10,
        )
        target = (start[0] + east, start[1])

        def near_target(*, target=target):
            return math.dist(samples[-1][1:3], target) < 0.8 and samples[-1][3] > start[2] + 1.5

        await asyncio.to_thread(
            wait_until, near_target, 40, f"Gazebo did not observe the {label} target", processes
        )
        stages.append(label)


def timing(pairs):
    """Measure wall time independently of Gazebo's requested clock speed."""
    if len(pairs) < 2:
        return {"samples": len(pairs), "stable": False}
    duplicates = reversals = 0
    gaps, rates = [], []
    begin, origin = pairs[0]
    for (prev_wall, prev_sim), (wall, sim) in zip(pairs[:-1], pairs[1:], strict=True):
        gaps.append(wall - prev_wall)
        duplicates += sim == prev_sim
        reversals += sim < prev_sim
        if wall - begin >= 1:
            rates.append((sim - origin) / (wall - begin))
            begin, origin = wall, sim
    span = pairs[-1][0] - pairs[0][0]
    elapsed = pairs[-1][1] - pairs[0][1]
    ratio = elapsed / span if span > 0 else 0
    worst = max((abs(x - 1) for x in rates), default=1)
    return {
        "samples": len(pairs),
        "wall_s": span,
        "simulation_s": elapsed,
        "realtime_factor": ratio,
        "one_second_windows": rates,
        "max_wall_gap_s": max(gaps),
        "max_gap_at_s": pairs[gaps.index(max(gaps))][0] - pairs[0][0],
        "worst_window": max(range(len(rates)), key=lambda i: abs(rates[i] - 1), default=None),
        "duplicate_stamps": duplicates,
        "clock_reversals": reversals,
        "stable": len(rates) >= 5
        and not (duplicates or reversals)
        and abs(ratio - 1) <= 0.03
        and worst <= 0.1
        and max(gaps) <= 0.2,
    }


def run(args):
    if args.warmup and (not args.camera_source or args.camera_profile == "native"):
        raise ValueError("Render warmup requires a source-bound camera profile")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    px4_root = Path("/opt/PX4-Autopilot")
    build = px4_root / "build/px4_sitl_default"
    samples = []
    stamps = []
    cameras = {}
    sizes = {}
    subscriptions = []
    begin = 0
    stages = []
    os.environ["GZ_PARTITION"] = f"map-flight-{os.getpid()}"
    os.environ["GZ_IP"] = "127.0.0.1"
    node = Node()
    processes = []
    passed = False
    receipt = {
        "test": "local PX4 SITL takeoff, hover and landing",
        "airframe": args.airframe,
        "route_qualified": False,
        "natural_language_acceptance": False,
        "stages": stages,
    }
    if args.short_track:
        receipt["test"] = "local PX4 SITL takeoff, hover, four-metre out-and-back and landing"
    for key, package in (("map", args.map), ("vehicle", args.vehicle)):
        with package.open("rb") as stream:
            receipt[key] = {
                "file": package.name,
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
            }

    with (
        asyncio.Runner() as loop,
        tempfile.TemporaryDirectory() as temp,
        (output / "gazebo.log").open("w") as gzlog,
        (output / "px4.log").open("w") as pxlog,
    ):
        root = Path(temp)
        world_path, receipt["map"]["id"] = unpack(args.map, root / "map")
        vehicle_path, receipt["vehicle"]["id"] = unpack(args.vehicle, root / "vehicle")
        vehicle_entity = parse_xml(vehicle_path).getroot().find("model").attrib["name"]
        # Use the package's physics world when supplied, as the released flight executor does.
        physics_world = world_path.with_name("world.physics.sdf")
        if physics_world.exists():
            world_path = physics_world
        tree = parse_xml(world_path)
        world = tree.getroot().find("world")
        sitl.WORLD_NAME = world.get("name")
        topic = f"/world/{sitl.WORLD_NAME}/dynamic_pose/info"
        semantic = world_path.with_name("semantic.json")
        if args.spawn:
            launch = tuple(args.spawn)
        else:
            binding = json.loads(semantic.read_text())["runtime_bindings"]["vehicle_spawn"]
            launch = tuple(binding[key] for key in ("x", "y", "z"))
        receipt["spawn_m"] = launch
        receipt["world"] = sitl.WORLD_NAME
        config = px4_root / "src/modules/simulation/gz_bridge/server.config"
        models = px4_root / "Tools/simulation/gz/models"
        paths = [world_path.parent, vehicle_path.parent, models]
        if args.camera_profile != "native" or args.camera_source:
            from dronedream_agent_core.sensors.camera_profile import (
                prepare_camera_profile,
                validate_camera_profile_choice,
            )

            validate_camera_profile_choice(args.camera_profile, args.camera_source)
            overlay = root / "control"
            prepared = prepare_camera_profile(
                source_models=models,
                output=overlay,
                expected_source_sha256=args.camera_source,
                profile=args.camera_profile,
            )
            paths.insert(0, overlay / "models")
        receipt["camera_profile"] = args.camera_profile
        receipt["camera_source"] = args.camera_source
        if args.camera_profile == "responsive-control":
            # This isolated check consumes Gazebo RGB/depth topics directly.
            # Do not additionally encode and broadcast a second H.264 stream.
            server = parse_xml(config)
            streams = server.findall(".//plugin[@filename='libGstCameraSystem.so']")
            for parent in server.findall(".//plugins"):
                for plugin in streams:
                    if plugin in parent:
                        parent.remove(plugin)
            if streams:
                config = root / "server.config"
                server.write(config, encoding="utf-8")
            receipt["unused_video_encoders_removed"] = len(streams)
        env = dict(
            os.environ,
            HEADLESS="1",
            PX4_GZ_STANDALONE="1",
            PX4_GZ_MODEL_NAME=vehicle_entity,
            PX4_SYS_AUTOSTART=str(args.airframe),
            # ROS Jazzy exports only transport and message vendors. Resolve
            # the installed simulator first, as the production adapter does.
            GZ_CONFIG_PATH=os.pathsep.join(
                dict.fromkeys(
                    [
                        "/usr/share/gz",
                        *filter(None, os.environ.get("GZ_CONFIG_PATH", "").split(os.pathsep)),
                    ]
                )
            ),
            GZ_SIM_SERVER_CONFIG_PATH=str(config),
            GZ_SIM_SYSTEM_PLUGIN_PATH=str(build / "src/modules/simulation/gz_plugins"),
            GZ_SIM_RESOURCE_PATH=os.pathsep.join(map(str, paths)),
            XDG_CACHE_HOME=str(root / "cache"),
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_DATA_HOME=str(root / "data"),
        )
        if args.camera_profile == "responsive-control":
            from dronedream_agent_core.graphics.selection import pace_camera

            pace_camera(env, os.environ, args.camera_profile)
            receipt["software_camera"] = {
                k: env[k]
                for k in (
                    "LP_NUM_THREADS",
                    "LP_NATIVE_VECTOR_WIDTH",
                    "GALLIVM_PERF",
                    "MESA_SHADER_CACHE_DISABLE",
                )
                if k in env
                and (
                    (k.startswith("LP_") and env[k].isdecimal() and len(env[k]) <= 4)
                    or (k == "GALLIVM_PERF" and env[k] == "nopt")
                    or (
                        k == "MESA_SHADER_CACHE_DISABLE"
                        and env[k].lower() in {"true", "false", "0", "1"}
                    )
                )
            }
        clock_start = time.monotonic()

        def observe(message):
            for pose in message.pose:
                if pose.name == vehicle_entity:
                    stamp = message.header.stamp
                    now = time.monotonic() - clock_start
                    stamps.append((now, stamp.sec + stamp.nsec * 1e-9))
                    samples.append(
                        (
                            now,
                            pose.position.x,
                            pose.position.y,
                            pose.position.z,
                        )
                    )

        def record_camera(key):
            def frame(message):
                stamp = message.header.stamp
                sizes[key] = (message.width, message.height)
                cameras[key].append((time.monotonic() - clock_start, stamp.sec + stamp.nsec * 1e-9))

            return frame

        def command(program, *argv):
            result = subprocess.run(  # noqa: S603 - explicit tool argv; no shell.
                [str(build / "bin" / ("px4-" + program)), "--instance", str(args.instance), *argv],
                cwd=root,
                env=env,
                text=True,
                capture_output=True,
                timeout=8,
            )
            return result.returncode, result.stdout + result.stderr

        try:
            rootfs, executable = sitl._prepare_isolated_px4_rootfs(px4_root, root)
            render_env = env
            if env.get("GALLIUM_DRIVER") == "d3d12":
                from dronedream_agent_core.graphics.lifetime import (
                    prepare_render_process_environment,
                )

                # Keep D3D12 alive for Ogre without loading it into PX4's
                # small-stack work queues or into the telemetry client.
                render_env, receipt["renderer_lifetime"] = prepare_render_process_environment(env)
            processes.append(
                subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
                    ["/usr/bin/gz", "sim", "-s", "-r", "--headless-rendering", str(world_path)],
                    cwd=world_path.parent,
                    env=render_env,
                    stdout=gzlog,
                    stderr=gzlog,
                    start_new_session=True,
                )
            )
            sitl._wait_for_world("gz", env, 90)
            if args.warmup:
                from dronedream_agent_core.graphics.warmup import warmup_receipt_ready

                camera = Path(prepared["model_resource_root"]) / "OakD-Lite/model.sdf"
                digest = prepared["receipt"]["profiled_model_sha256"]
                warmup = output / "render-warmup"
                subprocess.run(  # noqa: S603
                    [
                        sys.executable,
                        "-m",
                        "dronedream_agent_core.graphics.warmup",
                        "--gz",
                        "/usr/bin/gz",
                        "--world",
                        sitl.WORLD_NAME,
                        "--flight-vehicle",
                        vehicle_entity,
                        "--camera",
                        str(camera),
                        "--source-sha256",
                        digest,
                        "--position",
                        str(launch[0]),
                        str(launch[1]),
                        str(launch[2] + 1),
                        "--output",
                        str(warmup),
                    ],
                    check=True,
                    timeout=120,
                    env={**env, "PYTHONPATH": os.pathsep.join(sys.path)},
                )
                info = json.loads((warmup / "receipt.json").read_text())
                if not warmup_receipt_ready(info, source_sha256=digest, include_depth=False):
                    raise RuntimeError("Camera preparation could not be verified")
                stages.append("render-warmup")
            node.subscribe(Pose_V, topic, observe)
            sitl._create_gazebo_entity(
                "gz", env, sdf_filename=vehicle_path, entity_name=vehicle_entity, world_pose=launch
            )
            processes.append(
                subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
                    [
                        str(executable),
                        "-d",
                        "-i",
                        str(args.instance),
                        "-w",
                        str(rootfs),
                        str(rootfs),
                    ],
                    cwd=rootfs,
                    env=env,
                    stdout=pxlog,
                    stderr=pxlog,
                    start_new_session=True,
                )
            )
            ground_station = importlib.metadata.distribution("mavsdk").locate_file(
                "mavsdk/bin/mavsdk_server"
            )
            processes.append(
                subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
                    [
                        str(ground_station),
                        "-p",
                        "0",
                        "--sysid",
                        "255",
                        "--compid",
                        "190",
                        f"udpout://127.0.0.1:{18570 + args.instance}",
                    ],
                    cwd=root,
                    env=env,
                    stdout=pxlog,
                    stderr=pxlog,
                    start_new_session=True,
                )
            )
            wait_until(lambda: len(samples) > 8, 30, "Missing vehicle pose", processes)
            wait_until(
                lambda: "Preflight check: OK" in command("commander", "check")[1],
                100,
                "PX4 preflight did not become ready",
                processes,
            )
            if args.camera_profile != "native":
                listing = subprocess.check_output(  # noqa: S603
                    ["/usr/bin/gz", "topic", "-l"], env=env, timeout=10, text=True
                ).splitlines()
                topics = {"rgb": "/image", "depth": ("/depth_camera", "/depth_image")}
                for key, suffix in topics.items():
                    candidates = [t for t in listing if t.endswith(suffix)]
                    if len(candidates) != 1:
                        raise RuntimeError(f"Missing or ambiguous {key} stream: {listing[:45]}")
                    cameras[key] = []
                    stream = candidates[0]
                    subscriber = Node()
                    subscriptions.append((subscriber, stream))
                    subscriber.subscribe(Image, stream, record_camera(key))
                wait_until(
                    lambda: all(len(v) > 4 for v in cameras.values()),
                    16,
                    "Camera warmup failed",
                    processes,
                )
            if args.short_track:
                system = loop.run(connect(output / "px4.log"))
            start = samples[-1][1:]
            receipt["settled_start_m"] = start
            if math.dist(start, launch) > 1:
                raise RuntimeError("Aircraft did not settle near the map launch point")
            stages.append("preflight")
            begin = len(stamps)
            rc, info = command("commander", "takeoff")
            if rc:
                raise RuntimeError(info.strip())
            wait_until(
                lambda: samples[-1][3] > start[2] + 2,
                65,
                "No independently measured climb above two metres",
                processes,
            )
            stages.append("takeoff")

            def hovering():
                last = samples[-1][0]
                recent = [p for p in reversed(samples) if last - p[0] <= 2.1]
                return (
                    len(recent) >= 8
                    and last - recent[-1][0] >= 2
                    and min(p[3] for p in recent) > start[2] + 2
                    and max(p[3] for p in recent) - min(p[3] for p in recent) < 0.5
                    and max(math.dist(p[1:3], start[:2]) for p in recent) < 1.5
                )

            wait_until(hovering, 55, "No stable airborne hover", processes)
            stages.append("hover")
            if args.short_track:
                loop.run(fly_short_track(system, samples, processes, start, stages))
            rc, info = command("commander", "land")
            if rc:
                raise RuntimeError(info.strip())
            wait_until(
                lambda: (
                    abs(samples[-1][3] - start[2]) < 0.25
                    and any(
                        line.strip() == "landed: True"
                        for line in command("listener", "vehicle_land_detected", "-n", "1")[
                            1
                        ].splitlines()
                    )
                ),
                80,
                "Ground contact or PX4 landing detection missing",
                processes,
            )
            if math.dist(samples[-1][1:3], start[:2]) > 1:
                raise RuntimeError("Landing outside one-metre test tolerance")
            stages.append("landing")
            flight = stamps[begin:]
            receipt["clock"] = timing(flight)
            streams = {}
            for key, pairs in cameras.items():
                frames = [
                    row
                    for row in pairs.copy()
                    if flight and flight[0][0] <= row[0] <= flight[-1][0]
                ]
                metrics = timing(frames)
                freq = (len(frames) - 1) / max(receipt["clock"].get("simulation_s", 0), 0.001)
                metrics.update(size=sizes[key], hz=freq)
                streams[key] = metrics
            receipt["cameras"] = streams
            issues = []
            if args.realtime and not receipt["clock"]["stable"]:
                issues.append("clock")
            if streams:
                from dronedream_agent_core.sensors.camera_profile import CONTROL_PROFILES

                profile = CONTROL_PROFILES[args.camera_profile]
                for key, name in (("rgb", "IMX214"), ("depth", "StereoOV7251")):
                    _, width, height, rate = profile[name]
                    item = streams[key]
                    if item["size"] != (width, height) or abs(item["hz"] / rate - 1) >= 0.1:
                        issues.append(f"{key} size/rate")
                    if (
                        item.get("max_wall_gap_s", 1) > 0.2
                        or item.get("duplicate_stamps")
                        or item.get("clock_reversals")
                        or (args.realtime and not item["stable"])
                    ):
                        issues.append(f"{key} timing")
            passed = not issues
            if issues:
                receipt["error"] = "Flight outside tolerance (" + ", ".join(issues) + ")"
        except Exception as exc:
            # Gazebo, MAVSDK and gRPC expose different exception types; every
            # failed flight needs a receipt alongside the measured poses.
            receipt["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            for process in reversed(processes):
                sitl._terminate_process_group(process)
            for sub, stream in subscriptions:
                sub.unsubscribe(stream)
            node.unsubscribe(topic)
    receipt["passed"] = passed
    receipt["pose_samples"] = len(samples)
    if samples:
        receipt["final_m"] = samples[-1][1:]
        receipt["peak_z_m"] = max(p[3] for p in samples)
    with (output / "poses.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("elapsed_s", "x_m", "y_m", "z_m"))
        writer.writerows(samples)
    (output / "flight.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt), flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("map", "vehicle", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--airframe", type=int, default=4001)
    parser.add_argument("--realtime", action="store_true", help="Require measured 1x during flight")
    parser.add_argument("--camera-profile", default="native")
    parser.add_argument("--warmup", action="store_true", help="Prepare RGB before vehicle spawn")
    parser.add_argument("--camera-source", help="Expected SHA256 of the source OakD-Lite model")
    parser.add_argument("--short-track", action="store_true")
    parser.add_argument("--instance", type=int, default=7)
    parser.add_argument("--spawn", type=float, nargs=3, metavar=("X", "Y", "Z"))
    sys.exit(0 if run(parser.parse_args()) else 1)
