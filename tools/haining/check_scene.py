"""Check a Haining Gazebo camera, optionally moving its Gaussian reference view."""

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from haining_paths import STUDY, WORKSPACE


@contextmanager
def running(command, folder, log):
    proc = subprocess.Popen(command, cwd=folder, stdout=log, stderr=log, start_new_session=True)
    try:
        yield
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            if proc.poll() is not None:
                break
            try:
                os.killpg(proc.pid, sig)
                proc.wait(timeout=5)
            except ProcessLookupError:
                break
            except subprocess.TimeoutExpired:
                continue


def check(folder: Path, output: Path, gaussian: bool):
    from gz.msgs10.boolean_pb2 import Boolean
    from gz.msgs10.image_pb2 import Image
    from gz.msgs10.pose_pb2 import Pose
    from gz.transport13 import Node
    from PIL import Image as Picture
    from PIL import ImageStat

    scene = folder / "scene.sdf"
    world = ElementTree.parse(scene).find("world")
    topic = world.findtext(".//sensor[@type='camera']/topic")
    if gaussian:
        if not (folder / "gaussian-validation.json").is_file():
            raise FileNotFoundError(f"No Gaussian camera calibration for {folder.name}")
        topic = "/haining_preview/gaussian/image"
    if not topic:
        raise ValueError(f"Missing RGB camera topic in {scene}")

    os.environ["GZ_SIM_RESOURCE_PATH"] = str(folder)
    os.environ["GZ_PARTITION"] = f"haining_{os.getpid()}_{folder.name}"
    subprocess.run(["gz", "sdf", "-k", str(scene)], cwd=folder, check=True)
    condition = threading.Condition()
    latest = None
    count = 0

    def receive(image):
        nonlocal latest, count
        if not image.width or not image.height or len(image.data) != image.width * image.height * 3:
            return
        with condition:
            latest = image
            count += 1
            condition.notify_all()

    node = Node()
    mode = "camera" if gaussian else "gazebo"
    output.mkdir(parents=True, exist_ok=False)
    with ExitStack() as stack:
        # Some early scenes lack the service for moving the reference camera.
        # Patch a temporary world only, leaving the source and its evidence intact.
        if gaussian and not any(
            "UserCommands" in p.get("name", "") for p in world.findall("plugin")
        ):
            temp = stack.enter_context(TemporaryDirectory(dir=output))
            document = ElementTree.parse(scene)
            ElementTree.SubElement(
                document.find("world"),
                "plugin",
                filename="gz-sim-user-commands-system",
                name="gz::sim::systems::UserCommands",
            )
            scene = Path(temp) / scene.name
            document.write(scene, encoding="utf-8")
        log = stack.enter_context((output / f"{mode}-test.log").open("w"))
        node.subscribe(Image, topic, receive)
        stack.callback(node.unsubscribe, topic)
        stack.enter_context(
            running(["gz", "sim", "-s", "-r", "--headless-rendering", str(scene)], folder, log)
        )
        if gaussian:
            script = Path(__file__).with_name("gaussian_camera.py").resolve()
            stack.enter_context(
                running([sys.executable, "-u", str(script), str(folder)], folder, log)
            )
        with condition:
            if not condition.wait_for(lambda: count >= (2 if gaussian else 3), timeout=32):
                raise RuntimeError(f"No usable camera frames on {topic}")
            baseline = latest

        if gaussian:
            msg = Pose(name="reference_camera")
            msg.orientation.w = 1
            msg.position.y = 0.5
            service = "/world/" + world.get("name") + "/set_pose"
            ok, answer = node.request(service, msg, Pose, Boolean, 3000)
            if not ok or not answer.data:
                raise RuntimeError("Gazebo did not apply camera displacement")
            with condition:
                if not condition.wait_for(lambda: latest.data != baseline.data, timeout=30):
                    raise RuntimeError("Image did not change after camera motion")
                moved = latest

    size = (baseline.width, baseline.height)
    picture = Picture.frombytes("RGB", size, baseline.data)
    if gaussian:
        from PIL import ImageChops

        after = Picture.frombytes("RGB", (moved.width, moved.height), moved.data)
        difference = ImageStat.Stat(ImageChops.difference(picture, after)).mean
        picture.save(output / "gazebo-gaussian.png")
        after.save(output / "gazebo-gaussian-moved.png")
        stats = {
            "transport": topic,
            "gazebo_pose_change_local_y": 0.5,
            "scale": "display units",
            "reference_sha256": sha256(baseline.data).hexdigest(),
            "after_move_sha256": sha256(moved.data).hexdigest(),
            "mean_absolute_image_change": sum(difference) / len(difference),
            "reference_sim_stamp": [baseline.header.stamp.sec, baseline.header.stamp.nsec],
            "moved_sim_stamp": [moved.header.stamp.sec, moved.header.stamp.nsec],
            "cpu_only": True,
            "resolution": size,
        }
    else:
        picture.save(output / "gazebo-camera.png")
        stats = {
            "sdf_valid": True,
            "sensor_frame": True,
            "requested_software_renderer": "llvmpipe",
            "static_surface": True,
            "resolution": size,
            "channel_stddev": ImageStat.Stat(picture).stddev,
            "colors": len(picture.getcolors(picture.width * picture.height)),
        }
    (output / f"{mode}-test.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(folder.name, stats, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scenes", nargs="+", help="Scene names under Build/PhotoScenes/haining/gazebo"
    )
    parser.add_argument(
        "--gaussian", action="store_true", help="Check response to camera displacement"
    )
    parser.add_argument("--output", type=Path, default=WORKSPACE / "TestRuns/scenes/haining/camera")
    args = parser.parse_args()
    os.environ.update(
        LIBGL_ALWAYS_SOFTWARE="1",
        GALLIUM_DRIVER="llvmpipe",
        MESA_LOADER_DRIVER_OVERRIDE="swrast",
        EGL_PLATFORM="surfaceless",
        CUDA_VISIBLE_DEVICES="",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        LP_NUM_THREADS="2",
    )
    os.environ.pop("DISPLAY", None)
    root = (STUDY / "gazebo").resolve()
    for name in args.scenes:
        folder = (root / name).resolve()
        if folder.parent != root or folder.name != name:
            parser.error("Specify a scene name without a directory")
        output = args.output.resolve() / name / ("gaussian" if args.gaussian else "rgb")
        check(folder, output, args.gaussian)


if __name__ == "__main__":
    main()
