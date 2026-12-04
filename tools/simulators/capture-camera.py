"""Record the Gazebo RGB sensor at several poses in a locally built campus package."""

import argparse
import hashlib
import json
import math
import os
import signal
import subprocess
import tempfile
import threading
import time
import zipfile
from collections import deque
from contextlib import ExitStack
from pathlib import Path
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring as xml_element
from defusedxml.ElementTree import parse as parse_xml
from gz.msgs10 import image_pb2
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_pb2 import Pose
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node
from PIL import Image as RGBImage
from PIL import ImageStat


def pose_for(position, target):
    dx, dy, dz = (goal - origin for origin, goal in zip(position, target, strict=True))
    pitch = -math.atan2(dz, math.hypot(dx, dy))
    yaw = math.atan2(dy, dx)
    pose = Pose(name="inspection_camera")
    pose.position.x, pose.position.y, pose.position.z = position
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    pose.orientation.w, pose.orientation.x = cp * cy, -sp * sy
    pose.orientation.y, pose.orientation.z = sp * cy, cp * sy
    return pose


def stop_renderer(process):
    process.stdin.close()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    process.stdout.close()


def capture(
    package, output, viewpoints, probe=None, path_frames=0, calibrated=None, gaussian_command=None
):
    os.environ["GZ_PARTITION"] = f"campus-preview-{os.getpid()}"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as cleanup:
        root = Path(tmp)
        standalone = package.suffix.lower() == ".sdf"
        scene = package
        if not standalone:
            archive = cleanup.enter_context(zipfile.ZipFile(package))
            manifest = json.loads(archive.read("manifest.json"))
            ir = json.loads(archive.read(manifest["asset_ir_path"]))
            for record in ir["files"]:
                filename = record["path"]
                if not (root / filename).resolve().is_relative_to(root):
                    raise ValueError(filename)
                archive.extract(filename, root)
            scene = root / ir["simulation_targets"][0]["entrypoint"]
        tree = parse_xml(scene)
        world = tree.getroot().find("world")
        for name, service in (
            ("Physics", "physics"),
            ("UserCommands", "user-commands"),
            ("SceneBroadcaster", "scene-broadcaster"),
            ("Sensors", "sensors"),
        ):
            plugin = ET.SubElement(
                world,
                "plugin",
                name="gz::sim::systems::" + name,
                filename="gz-sim-" + service + "-system",
            )
            if name == "Sensors":
                ET.SubElement(plugin, "render_engine").text = "ogre2"
        world.append(
            xml_element("""<model name="inspection_camera"><static>true</static>
            <link name="body"><sensor name="rgb" type="camera"><always_on>true</always_on>
            <update_rate>8</update_rate><topic>/campus_preview/image</topic><camera>
            <horizontal_fov>1.18</horizontal_fov><image><width>1280</width><height>720</height>
            <format>R8G8B8</format></image><clip><near>0.05</near><far>4500</far></clip>
            </camera></sensor></link></model>""")
        )
        if gaussian_command:
            world.find("model[@name='inspection_camera']").append(
                xml_element(
                    '\n                <plugin filename="gz-sim-pose-publisher-system" '
                    'name="gz::sim::systems::PosePublisher">\n                '
                    "<publish_model_pose>true</publish_model_pose><publish_link_pose>false<"
                    "/publish_link_pose>\n                "
                    "<use_pose_vector_msg>true</use_pose_vector_msg><update_frequency>20</u"
                    "pdate_frequency></plugin>"
                )
            )
        if probe:
            x, y, surface_z = probe
            world.append(
                xml_element(
                    '<model name="floor_probe"><pose>'
                    f"{x}"
                    " "
                    f"{y}"
                    " "
                    f"{surface_z + 3}"
                    " 0 0 0</pose>\n                <link "
                    'name="body"><inertial><mass>1</mass><inertia><ixx>0.02</ixx><iyy>0.02<'
                    "/iyy><izz>0.02</izz></inertia></inertial>\n                <collision "
                    'name="base"><geometry><box><size>0.4 0.4 '
                    "0.4</size></box></geometry></collision></link>\n                "
                    '<plugin filename="gz-sim-pose-publisher-system" '
                    'name="gz::sim::systems::PosePublisher">\n                '
                    "<publish_model_pose>true</publish_model_pose><publish_link_pose>false<"
                    "/publish_link_pose>\n                "
                    "<use_pose_vector_msg>true</use_pose_vector_msg><update_frequency>20</u"
                    "pdate_frequency></plugin></model>"
                )
            )
        test_world = root / "capture.sdf" if standalone else scene.with_name("capture.sdf")
        if standalone:
            for uri in world.iter("uri"):
                if uri.text and "://" not in uri.text and (scene.parent / uri.text).is_file():
                    uri.text = str((scene.parent / uri.text).resolve())
        tree.write(test_world, encoding="utf-8", xml_declaration=True)
        os.environ["GZ_SIM_RESOURCE_PATH"] = str(scene.parent)
        node = Node()
        condition = threading.Condition()
        frame_count = 0
        current = None
        positions = []
        gaussian_samples = []
        received_gaussian = None
        measured_poses = deque(maxlen=128)

        if gaussian_command:
            renderer = subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
                gaussian_command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=cleanup.enter_context((output / "gaussian-renderer.log").open("w")),
            )
            cleanup.callback(stop_renderer, renderer)
            renderer_info = json.loads(renderer.stdout.readline())
            gaussian_topic = "/campus_preview/gaussian/image"
            published = node.advertise(gaussian_topic, Image)

            def receive_gaussian(message):
                nonlocal received_gaussian
                with condition:
                    received_gaussian = message
                    condition.notify_all()

            node.subscribe(Image, gaussian_topic, receive_gaussian)
            cleanup.callback(node.unsubscribe, gaussian_topic)

            def receive_pose(message):
                for p in message.pose:
                    if p.name == "inspection_camera":
                        with condition:
                            stamp = (
                                p.header.stamp
                                if p.header.HasField("stamp")
                                else message.header.stamp
                            )
                            measured_poses.append((stamp.sec * 1_000_000_000 + stamp.nsec, p))
                            condition.notify_all()

            pose_topic = "/model/inspection_camera/pose"
            node.subscribe(Pose_V, pose_topic, receive_pose)
            cleanup.callback(node.unsubscribe, pose_topic)

        def receive_probe(message):
            for item in message.pose:
                if item.name == "floor_probe":
                    with condition:
                        positions.append(
                            (time.monotonic(), item.position.x, item.position.y, item.position.z)
                        )
                        condition.notify_all()

        if probe:
            node.subscribe(Pose_V, "/model/floor_probe/pose", receive_probe)

        def receive(message):
            nonlocal frame_count, current
            if message.width == 1280 and len(message.data) == 1280 * 720 * 3:
                with condition:
                    current = bytes(message.data), message.header
                    frame_count += 1
                    condition.notify_all()

        node.subscribe(Image, "/campus_preview/image", receive)
        samples = []
        animation = []
        with (output / "gazebo.log").open("w") as log:
            process = subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
                [
                    "/usr/bin/gz",
                    "sim",
                    "-s",
                    "-r",
                    "--headless-rendering",
                    "-v",
                    "3",
                    str(test_world),
                ],
                cwd=scene.parent,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                with condition:
                    if not condition.wait_for(lambda: frame_count > 0, timeout=120):
                        raise RuntimeError("Gazebo RGB sensor did not start")
                frames = calibrated or [
                    dict(position=xyz, target=target) for xyz, target in viewpoints
                ]
                for index, view in enumerate(frames):
                    xyz = view["position"]
                    service = "/world/" + world.get("name") + "/set_pose"
                    if calibrated:
                        pose = Pose(name="inspection_camera")
                        pose.position.x, pose.position.y, pose.position.z = xyz
                        (
                            pose.orientation.x,
                            pose.orientation.y,
                            pose.orientation.z,
                            pose.orientation.w,
                        ) = view["orientation_xyzw"]
                    else:
                        pose = pose_for(xyz, view["target"])
                    for _ in range(3):
                        ok, answer = node.request(service, pose, Pose, Boolean, 10000)
                        if ok and answer.data:
                            break
                    else:
                        raise RuntimeError(f"Gazebo did not apply camera pose {index + 1} at {xyz}")
                    with condition:
                        start = frame_count
                        if not condition.wait_for(
                            lambda start=start: frame_count >= start + 5, timeout=30
                        ):
                            raise RuntimeError("Camera stopped after pose change")
                        data, header = current
                    photo = RGBImage.frombytes("RGB", (1280, 720), data)
                    deviation = ImageStat.Stat(photo).stddev
                    digest = hashlib.sha256(data).hexdigest()
                    if max(deviation) < 4 or any(item["sha256"] == digest for item in samples):
                        photo.save(output / f"rejected-camera-{index + 1}.png")
                        raise RuntimeError("Camera frame is flat or repeats a previous viewpoint")
                    if path_frames:
                        animation.append(photo.resize((960, 540), RGBImage.Resampling.LANCZOS))
                    else:
                        photo.save(output / f"camera-{index + 1}.jpg", quality=95)
                    samples.append(dict(view, sha256=digest, rgb_stddev=deviation))
                    if gaussian_command:
                        stamp = header.stamp
                        image_time_ns = stamp.sec * 1_000_000_000 + stamp.nsec
                        with condition:
                            if not condition.wait_for(
                                lambda image_time_ns=image_time_ns: (
                                    measured_poses and measured_poses[-1][0] >= image_time_ns
                                ),
                                timeout=5,
                            ):
                                raise RuntimeError(
                                    "Gazebo did not publish the inspection camera pose"
                                )
                            pose_time_ns, actual = min(
                                measured_poses, key=lambda item: abs(item[0] - image_time_ns)
                            )
                        pos = [actual.position.x, actual.position.y, actual.position.z]
                        quat = [
                            actual.orientation.x,
                            actual.orientation.y,
                            actual.orientation.z,
                            actual.orientation.w,
                        ]
                        commanded = [
                            pose.orientation.x,
                            pose.orientation.y,
                            pose.orientation.z,
                            pose.orientation.w,
                        ]
                        if (
                            math.dist(pos, xyz) > 0.005
                            or abs(sum(a * b for a, b in zip(quat, commanded, strict=True)))
                            < 0.99999
                        ):
                            raise RuntimeError(
                                "Inspection camera pose readback differs from the requested view"
                            )
                        frame = dict(
                            position=pos,
                            orientation_xyzw=quat,
                            horizontal_fov=1.18,
                            simulation_time_ns=image_time_ns,
                            pose_time_ns=pose_time_ns,
                        )
                        if abs(frame["simulation_time_ns"] - frame["pose_time_ns"]) > 250_000_000:
                            raise RuntimeError(
                                "Gazebo camera at "
                                f"{image_time_ns}"
                                " and pose at "
                                f"{pose_time_ns}"
                                " differ"
                            )
                        renderer.stdin.write((json.dumps(frame) + "\n").encode())
                        renderer.stdin.flush()
                        raw = renderer.stdout.read(1280 * 720 * 3)
                        if len(raw) != 1280 * 720 * 3:
                            raise RuntimeError(
                                "Gaussian renderer ended before delivering a complete RGB frame"
                            )
                        packet = Image(
                            width=1280,
                            height=720,
                            step=3840,
                            pixel_format_type=image_pb2.RGB_INT8,
                            data=raw,
                        )
                        packet.header.CopyFrom(header)
                        with condition:
                            received_gaussian = None
                            published.publish(packet)
                            if not condition.wait_for(
                                lambda received_gaussian=received_gaussian: (
                                    received_gaussian is not None
                                ),
                                timeout=5,
                            ):
                                raise RuntimeError("Gazebo did not receive the Gaussian RGB image")
                            observed = received_gaussian
                        if observed.header != header or observed.data != raw:
                            raise RuntimeError("Gazebo Gaussian RGB frame or camera stamp changed")
                        gaussian_image = RGBImage.frombytes("RGB", (1280, 720), observed.data)
                        gaussian_hash = hashlib.sha256(observed.data).hexdigest()
                        if (
                            gaussian_hash == digest
                            or max(ImageStat.Stat(gaussian_image).stddev) < 4
                        ):
                            raise RuntimeError(
                                "Gaussian camera returned a flat frame or the native mesh frame"
                            )
                        gaussian_image.save(output / f"gaussian-{index + 1}.jpg", quality=95)
                        if index == 0:
                            gaussian_image.save(output / "first-gaussian-rgb.png")
                        gaussian_samples.append(
                            dict(frame, sha256=gaussian_hash, native_mesh_sha256=digest)
                        )
                if probe:
                    with condition:
                        if not condition.wait_for(
                            lambda: len(positions) > 10 and positions[-1][0] - positions[0][0] >= 5,
                            timeout=30,
                        ):
                            raise RuntimeError("Missing Gazebo gravity probe observations")
                        last, px, py, pz = positions[-1]
                        tail = [item[3] for item in positions if last - item[0] <= 1]
                    contact_error = abs(pz - 0.2 - surface_z)
                    spread = max(tail) - min(tail)
                    passed = (
                        contact_error < 0.15 and spread < 0.04 and math.hypot(px - x, py - y) < 0.5
                    )
                    contact = dict(
                        sample_xy=[x, y],
                        expected_surface_z=surface_z,
                        probe_size_m=0.4,
                        initial_z=surface_z + 3,
                        final_xyz=[px, py, pz],
                        final_surface_error_m=contact_error,
                        last_second_height_range_m=spread,
                        last_second_samples=len(tail),
                        passed=passed,
                    )
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGINT)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                node.unsubscribe("/campus_preview/image")
                if probe:
                    node.unsubscribe("/model/floor_probe/pose")
        with package.open("rb") as stream:
            package_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        receipt = dict(
            package=package.name,
            sha256=package_hash,
            resolution=[1280, 720],
            gazebo_world=world.get("name"),
            topic="/campus_preview/image",
            frames=samples,
        )
        if standalone:
            receipt["source_world"] = str(scene)
            receipt["world_sha256"] = receipt.pop("sha256")
            del receipt["package"]
        else:
            receipt["map_content_sha256"] = manifest["content_sha256"]
            receipt["world_sha256"] = hashlib.sha256(scene.read_bytes()).hexdigest()
        if probe:
            receipt["gravity_contact"] = contact
        if gaussian_command:
            receipt["gaussian_camera"] = dict(
                renderer_info,
                topic=gaussian_topic,
                frames=gaussian_samples,
                camera_model="inspection_camera",
                consumes_flight_control=False,
            )
        if animation:
            rate = 8
            animation[0].save(
                output / "camera.webp",
                save_all=True,
                append_images=animation[1:],
                quality=90,
                duration=1000 // rate,
                loop=0,
                method=3,
            )
            receipt["animation"] = {
                "file": "camera.webp",
                "fps": rate,
                "frames": len(animation),
                "type": "Gazebo sensor sampled along interpolated camera poses",
            }
        (output / "camera.json").write_text(json.dumps(receipt, indent=2))
        print(f"{package.name}: captured {len(samples)} camera poses", flush=True)
        if probe and not contact["passed"]:
            raise RuntimeError(f"Gravity probe did not settle on the expected surface: {contact}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="A local map package or native Gazebo world.sdf")
    parser.add_argument("output", type=Path)
    cameras = parser.add_mutually_exclusive_group(required=True)
    cameras.add_argument(
        "--view",
        action="append",
        type=float,
        nargs=6,
        metavar=("X", "Y", "Z", "LOOK_X", "LOOK_Y", "LOOK_Z"),
    )
    cameras.add_argument(
        "--camera-poses",
        type=Path,
        help="JSON array of calibrated Gazebo poses with position and orientation_xyzw",
    )
    parser.add_argument(
        "--path-frames",
        type=int,
        default=0,
        help="Render this many camera samples per segment as an animated WebP",
    )
    parser.add_argument(
        "--probe",
        type=float,
        nargs=3,
        metavar=("X", "Y", "SURFACE_Z"),
        help="Drop a 0.4 m cube three metres above this known surface and measure contact",
    )
    parser.add_argument(
        "--gaussian-renderer",
        nargs=argparse.REMAINDER,
        help="Local OPF renderer command, consuming a stationary camera pose and returning raw RGB",
    )
    args = parser.parse_args()
    views = args.view or []
    calibrated = json.loads(args.camera_poses.read_bytes()) if args.camera_poses else None
    if args.camera_poses and not calibrated:
        parser.error("At least one calibrated camera pose is required")
    if args.path_frames:
        if len(views) < 2 or args.path_frames < 2:
            parser.error("A camera path requires at least two poses and two samples per segment")
        views = [
            [x + (y - x) * i / args.path_frames for x, y in zip(start, end, strict=True)]
            for start, end in zip(views, views[1:], strict=False)
            for i in range(args.path_frames)
        ] + [views[-1]]
    capture(
        args.package.resolve(),
        args.output.resolve(),
        [(view[:3], view[3:]) for view in views],
        args.probe,
        args.path_frames,
        calibrated,
        args.gaussian_renderer,
    )
