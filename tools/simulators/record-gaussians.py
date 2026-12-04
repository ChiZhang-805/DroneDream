"Read an X500 Depth Gazebo camera clock and render its measured mount into a Gaussian RGB topic."

import argparse
import hashlib
import json
import os
import subprocess
import threading
import time
from collections import deque
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from defusedxml.ElementTree import parse as parse_xml
from gz.msgs10 import image_pb2
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node
from PIL import Image as PillowImage


def product(a, b):
    v = a[0] * b[1:] + b[0] * a[1:] + np.cross(a[1:], b[1:])
    return np.r_[a[0] * b[0] - a[1:] @ b[1:], v]


def rotate(q, vector):
    cross = np.cross(q[1:], vector)
    return vector + 2 * (q[0] * cross + np.cross(q[1:], cross))


def measured(entity):
    return (
        np.array([getattr(entity.position, c) for c in "xyz"]),
        np.array([getattr(entity.orientation, c) for c in "wxyz"]),
    )


def stamp(header):
    return header.stamp.sec * 10**9 + header.stamp.nsec


def wait_session(simulation, output):
    until = time.monotonic() + 300
    while time.monotonic() < until:
        path = simulation / "gazebo-session.json"
        if path.exists():
            return json.loads(path.read_bytes())
        if (output / "flight-ended").exists():
            raise RuntimeError("Simulator exited before camera startup")
        time.sleep(0.25)
    raise TimeoutError("Gazebo session was not created")


def record(simulation, output, renderer, stack, partition=None, max_width=None):
    log = stack.enter_context((output / "renderer.log").open("x"))
    process = subprocess.Popen(renderer, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)  # noqa: S603 - explicit tool argv; no shell.

    def close_renderer():
        process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()

    stack.callback(close_renderer)
    handshake = process.stdout.readline()
    if not handshake:
        raise RuntimeError(f"Gaussian renderer exited before startup; see {log.name}")
    model = json.loads(handshake)
    (output / "renderer.json").write_text(json.dumps(model))
    if partition:
        mount = json.loads((simulation / "simulation-sensor-frames.json").read_bytes())
        vehicle = mount["vehicle_model_name"]
        suffix = f"/model/{vehicle}/link/camera_link/sensor/IMX214/image"
        discovery_env = {**os.environ, "GZ_PARTITION": partition, "GZ_IP": "127.0.0.1"}
        until = time.monotonic() + 60
        while True:
            topics = subprocess.check_output(
                ["/usr/bin/gz", "topic", "-l"], text=True, timeout=15, env=discovery_env
            )
            cameras = [
                t for t in topics.splitlines() if t.startswith("/world/") and t.endswith(suffix)
            ]
            if len(cameras) == 1:
                break
            if cameras or (output / "flight-ended").exists() or time.monotonic() >= until:
                raise RuntimeError(
                    "Could not identify one live onboard RGB topic in this Gazebo session"
                )
            time.sleep(0.5)
        session = dict(world=cameras[0].split("/")[2], vehicle=vehicle, partition=partition)
    else:
        session = wait_session(simulation, output)
    os.environ.update(GZ_PARTITION=session["partition"], GZ_IP="127.0.0.1")
    vehicle = session["vehicle"]
    world = session["world"]
    mount = json.loads((simulation / "simulation-sensor-frames.json").read_bytes())
    profiles = [
        Path(p) for p in mount["sources_sha256"] if Path(p).parts[-2:] == ("OakD-Lite", "model.sdf")
    ]
    if len(profiles) != 1:
        raise ValueError("No unique calibrated OakD-Lite model in this run")
    profile = profiles[0]
    sensors = parse_xml(profile)
    rgb = sensors.find(".//sensor[@name='IMX214']")
    depth = sensors.find(".//sensor[@name='StereoOV7251']")
    if (
        mount["vehicle_model_name"] != vehicle
        or not mount["depth_mount_verified"]
        or rgb.findtext("pose").split() != depth.findtext("pose").split()
        or hashlib.sha256(profile.read_bytes()).hexdigest()
        != mount["sources_sha256"].get(str(profile))
    ):
        raise ValueError("RGB mount differs from the calibrated rigid mount")
    native_size = tuple(int(rgb.findtext("camera/image/" + axis)) for axis in ("width", "height"))
    width, height = native_size
    if max_width and max_width < width:
        height = max(1, round(height * max_width / width))
        width = max_width
    optics = dict(
        horizontal_fov=float(rgb.findtext("camera/horizontal_fov")),
        resolution=[width, height],
        near_m=float(rgb.findtext("camera/clip/near")),
        far_m=float(rgb.findtext("camera/clip/far")),
    )
    reference, optical = mount["canonical_at_rest"], mount["optical_at_rest"]
    inv = np.array(reference["orientation_wxyz"]) * [1.0, -1.0, -1.0, -1.0]
    offset = rotate(inv, np.array(optical["position_m"]) - reference["position_m"])
    rotation = product(inv, np.array(optical["orientation_wxyz"]))
    link = mount["canonical_link_name"]
    aliases = {link, vehicle + "::" + link, vehicle + "/" + link}
    node = Node()
    lock = threading.Condition()
    poses = deque(maxlen=256)
    headers = deque(maxlen=64)
    returned = {}
    counts = dict(poses=0, rgb=0, published=0)

    def on_pose(msg):
        body = next((p for p in msg.pose if p.name == vehicle), None)
        canonical = next((p for p in msg.pose if p.name in aliases), None)
        if body is not None and canonical is not None:
            with lock:
                poses.append((stamp(msg.header), measured(body), measured(canonical)))
                counts["poses"] += 1
                lock.notify_all()

    def on_rgb(msg):
        if (msg.width, msg.height) == native_size:
            with lock:
                headers.append(msg.header)
                counts["rgb"] += 1
                lock.notify_all()

    def on_gaussian(msg):
        with lock:
            returned[stamp(msg.header)] = msg
            lock.notify_all()

    topic = "/dronedream/simulation/gaussian_rgb"
    camera_topic = f"/world/{world}/model/{vehicle}/link/camera_link/sensor/IMX214/image"
    for cls, name, callback in (
        (Pose_V, f"/world/{world}/dynamic_pose/info", on_pose),
        (Image, camera_topic, on_rgb),
        (Image, topic, on_gaussian),
    ):
        node.subscribe(cls, name, callback)
        stack.callback(node.unsubscribe, name)
    pub = node.advertise(topic, Image)
    (output / "camera.json").write_text(
        json.dumps(
            dict(
                session=session,
                camera=camera_topic,
                output=topic,
                mount_sha256=mount["record_sha256"],
                model=model,
                optics=optics,
                native_resolution=native_size,
            )
        )
    )
    last = -(10**9)
    deadline = time.monotonic() + 130
    phase_file = simulation / "runtime-phase.json"
    phase = "PREFLIGHT"
    with (output / "frames.jsonl").open("x", buffering=1) as records:
        while True:
            with lock:
                header = next(
                    (
                        h
                        for h in reversed(headers)
                        if stamp(h) >= last + 250_000_000
                        and poses
                        and poses[-1][0] >= stamp(h) >= poses[0][0]
                    ),
                    None,
                )
                if header is not None:
                    source = stamp(header)
                    t, (pos, q), (local, r) = min(poses, key=lambda p: abs(p[0] - source))
                else:
                    lock.wait(0.15)
            if header is None or abs(t - source) > 50_000_000:
                if (simulation / "native-terminal-lifecycle.json").exists() or (
                    output / "flight-ended"
                ).exists():
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError(f"No synchronized RGB and pose: {counts}")
                continue
            last = source
            deadline = time.monotonic() + 35
            xyz = pos + rotate(q, local + rotate(r, offset))
            quat = product(product(q, r), rotation)
            body_quat = product(product(q, r), inv)
            body_xyz = (
                pos + rotate(q, local) - rotate(body_quat, np.asarray(reference["position_m"]))
            )
            frame = dict(
                position=xyz.tolist(),
                orientation_xyzw=quat[[1, 2, 3, 0]].tolist(),
                body_position=body_xyz.tolist(),
                body_orientation_xyzw=body_quat[[1, 2, 3, 0]].tolist(),
                simulation_time_ns=source,
                pose_time_ns=t,
                **optics,
            )
            process.stdin.write((json.dumps(frame) + "\n").encode())
            process.stdin.flush()
            raw = process.stdout.read(width * height * 3)
            if len(raw) != width * height * 3:
                raise RuntimeError("Gaussian RGB renderer disconnected")
            packet = Image(
                width=width,
                height=height,
                step=width * 3,
                pixel_format_type=image_pb2.RGB_INT8,
                data=raw,
            )
            packet.header.CopyFrom(header)
            with lock:
                pub.publish(packet)
                if not lock.wait_for(lambda source=source: source in returned, timeout=5):
                    raise TimeoutError("No Gaussian Gazebo topic readback")
                observed = returned.pop(source)
            if raw != observed.data:
                raise ValueError("Gazebo RGB readback differs from the Gaussian render")
            name = f"{counts['published']:05d}.png"
            PillowImage.frombytes("RGB", (width, height), observed.data).save(
                output / name, compress_level=1
            )
            # The phase snapshot may be replaced while WSL reads the Windows mount.
            try:
                phase = json.loads(phase_file.read_bytes())["phase"]
                phase_sampled = True
            except (FileNotFoundError, json.JSONDecodeError):
                phase_sampled = False
            records.write(
                json.dumps(
                    dict(
                        frame,
                        png=name,
                        phase=phase,
                        phase_sampled=phase_sampled,
                        rgb_sha256=hashlib.sha256(observed.data).hexdigest(),
                        host_unix_ms=time.time_ns() // 10**6,
                    )
                )
                + "\n"
            )
            counts["published"] += 1
            if (simulation / "native-terminal-lifecycle.json").exists():
                break
    (output / "complete.json").write_text(json.dumps(counts))
    print(counts, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--partition", help="Active Gazebo partition for installed builds without a session receipt"
    )
    parser.add_argument(
        "--max-width",
        type=int,
        help="Limit the rendered width while preserving camera field of view",
    )
    parser.add_argument("simulation", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("renderer", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.max_width is not None and args.max_width < 1:
        parser.error("--max-width must be a positive number of pixels")
    args.output.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        record(
            args.simulation.resolve(),
            args.output,
            args.renderer,
            stack,
            args.partition,
            args.max_width,
        )
