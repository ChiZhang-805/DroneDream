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


async def fly_short_track(pxlog, samples, processes, start, stages):
    """Check a fixed four-metre lateral translation inside this local SITL test."""
    from mavsdk import System

    match = re.search(r"Server set to listen on [^\s]+:(\d+)", pxlog.read_text(errors="replace"))
    if not match:
        raise RuntimeError("Cannot locate this SITL instance's MAVSDK server")
    system = System(mavsdk_server_address="127.0.0.1", port=int(match.group(1)))
    await asyncio.wait_for(system.connect(), timeout=10)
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


def run(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    px4_root = Path("/opt/PX4-Autopilot")
    build = px4_root / "build/px4_sitl_default"
    samples = []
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
        env = dict(
            os.environ,
            HEADLESS="1",
            PX4_GZ_STANDALONE="1",
            PX4_GZ_MODEL_NAME=vehicle_entity,
            PX4_SYS_AUTOSTART=str(args.airframe),
            GZ_SIM_SERVER_CONFIG_PATH=str(config),
            GZ_SIM_SYSTEM_PLUGIN_PATH=str(build / "src/modules/simulation/gz_plugins"),
            GZ_SIM_RESOURCE_PATH=os.pathsep.join(
                str(p)
                for p in (
                    world_path.parent,
                    vehicle_path.parent,
                    px4_root / "Tools/simulation/gz/models",
                )
            ),
            XDG_CACHE_HOME=str(root / "cache"),
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_DATA_HOME=str(root / "data"),
        )
        clock_start = time.monotonic()

        def observe(message):
            for pose in message.pose:
                if pose.name == vehicle_entity:
                    samples.append(
                        (
                            time.monotonic() - clock_start,
                            pose.position.x,
                            pose.position.y,
                            pose.position.z,
                        )
                    )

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
            processes.append(
                subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
                    ["/usr/bin/gz", "sim", "-s", "-r", "--headless-rendering", str(world_path)],
                    cwd=world_path.parent,
                    env=env,
                    stdout=gzlog,
                    stderr=gzlog,
                    start_new_session=True,
                )
            )
            sitl._wait_for_world("gz", env, 90)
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
            start = samples[-1][1:]
            receipt["settled_start_m"] = start
            if math.dist(start, launch) > 1:
                raise RuntimeError("Aircraft did not settle near the map launch point")
            stages.append("preflight")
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
                asyncio.run(fly_short_track(output / "px4.log", samples, processes, start, stages))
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
            passed = True
        except Exception as exc:
            # Gazebo, MAVSDK and gRPC expose different exception types; every
            # failed flight needs a receipt alongside the measured poses.
            receipt["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            for process in reversed(processes):
                sitl._terminate_process_group(process)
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
    parser.add_argument("--short-track", action="store_true")
    parser.add_argument("--instance", type=int, default=7)
    parser.add_argument("--spawn", type=float, nargs=3, metavar=("X", "Y", "Z"))
    sys.exit(0 if run(parser.parse_args()) else 1)
