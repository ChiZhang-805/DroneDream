import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
from haining_paths import STUDY
from PIL import Image as PILImage

os.environ.update(
    GZ_PARTITION="haining_splats_" + str(os.getpid()),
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
from hashlib import sha256

from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_pb2 import Pose
from gz.transport13 import Node

root = STUDY
for name in sys.argv[1:]:
    folder = root / "gazebo" / name
    world = "haining_" + name.replace("-", "_")
    scene = folder / "scene.sdf"
    s = scene.read_text()
    if "UserCommands" not in s:
        s = s.replace(
            "<scene>",
            (
                '<plugin filename="gz-sim-user-commands-system" '
                'name="gz::sim::systems::UserCommands"/><scene>'
            ),
        )
        scene.write_text(s)
    os.environ["GZ_SIM_RESOURCE_PATH"] = str(folder)
    frames = []
    stamps = []
    node = Node()
    condition = threading.Condition()

    def on_frame(im, *, condition=condition, frames=frames, stamps=stamps):
        arr = np.frombuffer(im.data, "B").reshape(im.height, im.width, 3)
        with condition:
            frames.append((sha256(im.data).hexdigest(), arr))
            stamps.append([im.header.stamp.sec, im.header.stamp.nsec])
            condition.notify_all()

    node.subscribe(Image, "/haining_preview/gaussian/image", on_frame)

    def wait(check, timeout=30, *, condition=condition):
        end = time.monotonic() + timeout
        with condition:
            while not check():
                rem = end - time.monotonic()
                if rem <= 0:
                    return False
                condition.wait(rem)
            return True

    processes = []
    with (folder / "camera-test.log").open("w") as log:
        try:
            processes.append(
                subprocess.Popen(
                    ["gz", "sim", "-s", "-r", "--headless-rendering", "-v", "2", str(scene)],
                    cwd=folder,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
            )
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-u",
                        str(Path(__file__).with_name("gaussian_camera.py")),
                        str(folder),
                    ],
                    cwd=folder,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
            )
            if not wait(lambda frames=frames: len(frames) > 1):
                raise RuntimeError("no reference camera images received")
            baseline = frames[-1]
            startstamp = stamps[-1]
            msg = Pose(name="reference_camera")
            msg.orientation.w = 1
            msg.position.y = 0.5
            ok, answer = node.request("/world/" + world + "/set_pose", msg, Pose, Boolean, 3000)
            if not ok or not answer.data:
                raise RuntimeError("Gazebo did not apply camera displacement")
            if not wait(lambda baseline=baseline, frames=frames: frames[-1][0] != baseline[0]):
                raise RuntimeError("image did not change after camera motion")
            moved = frames[-1]
            endstamp = stamps[-1]
            difference = float(np.mean(np.abs(baseline[1].astype("f") - moved[1])))
            PILImage.fromarray(baseline[1]).save(folder / "gazebo-gaussian.png")
            PILImage.fromarray(moved[1]).save(folder / "gazebo-gaussian-moved.png")
            print(name, difference, flush=True)
            (folder / "camera-test.json").write_text(
                json.dumps(
                    {
                        "transport": "/haining_preview/gaussian/image",
                        "gazebo_pose_change_local_y": 0.5,
                        "scale": "display units",
                        "reference_sha256": baseline[0],
                        "after_move_sha256": moved[0],
                        "mean_absolute_image_change": difference,
                        "reference_sim_stamp": startstamp,
                        "moved_sim_stamp": endstamp,
                        "cpu_only": True,
                        "resolution": [640, 360],
                    },
                    indent=2,
                )
            )
        finally:
            node.unsubscribe("/haining_preview/gaussian/image")
            for p in reversed(processes):
                if p.poll() is None:
                    os.killpg(p.pid, signal.SIGTERM)
                    try:
                        p.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        os.killpg(p.pid, signal.SIGKILL)
                        p.wait(timeout=2)
