import json
import os
import signal
import subprocess
import sys
import threading

from haining_paths import STUDY

os.environ.update(
    GZ_PARTITION="haining_photo_" + str(os.getpid()),
    LIBGL_ALWAYS_SOFTWARE="1",
    GALLIUM_DRIVER="llvmpipe",
    MESA_LOADER_DRIVER_OVERRIDE="swrast",
    EGL_PLATFORM="surfaceless",
    CUDA_VISIBLE_DEVICES="",
    OMP_NUM_THREADS="2",
    LP_NUM_THREADS="2",
)
os.environ.pop("DISPLAY", None)
from gz.msgs10.image_pb2 import Image as ImageMsg
from gz.transport13 import Node
from PIL import Image, ImageStat

for name in sys.argv[1:]:
    folder = STUDY / "gazebo" / name
    sdf = folder / "scene.sdf"
    subprocess.run(["gz", "sdf", "-k", str(sdf)], check=True)
    event = threading.Event()
    frames = []

    def recv(msg, *, event=event, frames=frames):
        if event.is_set() or not msg.width:
            return
        if len(msg.data) != msg.width * msg.height * 3:
            return
        im = Image.frombytes("RGB", (msg.width, msg.height), msg.data)
        frames.append(im)
        if len(frames) >= 3:
            event.set()

    os.environ["GZ_SIM_RESOURCE_PATH"] = str(folder)
    node = Node()
    node.subscribe(ImageMsg, "/haining_preview/image", recv)
    with (folder / "gazebo-test.log").open("w") as log:
        proc = subprocess.Popen(
            ["gz", "sim", "-s", "-r", "--headless-rendering", "-v", "3", str(sdf)],
            cwd=folder,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
        try:
            ok = event.wait(32)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGINT)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=5)
            node.unsubscribe("/haining_preview/image")
    stats = {
        "sdf_valid": True,
        "sensor_frame": ok,
        "requested_software_renderer": "llvmpipe",
        "static_surface": True,
    }
    if ok:
        im = frames[-1]
        im.save(folder / "gazebo-camera.png")
        stats.update(
            resolution=im.size,
            channel_stddev=ImageStat.Stat(im).stddev,
            colors=len(im.getcolors(1000000)),
        )
    (folder / "gazebo-test.json").write_text(json.dumps(stats, indent=2))
    print(name, stats, flush=True)
