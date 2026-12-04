"""Publish a CPU Gaussian RGB stream at the pose of the local Gazebo reference_camera model."""

import os

os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="")
import argparse
import json
import threading
from pathlib import Path

import numpy as np
from gaussian_cpu import read_gaussians, render
from gz.msgs10 import image_pb2
from gz.msgs10.empty_pb2 import Empty
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.msgs10.scene_pb2 import Scene
from gz.transport13 import Node


def rotation(q):
    w, x, y, z = q.w, q.x, q.y, q.z
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )


def run(folder):
    world = "haining_" + folder.name.replace("-", "_")
    validation = json.loads((folder / "gaussian-validation.json").read_text())
    splats = read_gaussians(folder / validation["file"])
    K = np.array(validation["intrinsics"])
    node = Node()
    published = node.advertise("/haining_preview/gaussian/image", Image)
    lock = threading.Lock()
    pending = threading.Event()
    state = {"camera": None, "stamp": None}

    def set_pose(p):
        q = p.orientation
        t = p.position
        state["camera"] = (rotation(q), np.array([t.x, t.y, t.z]))

    def pose_cb(msg):
        with lock:
            for p in msg.pose:
                if p.name == "reference_camera":
                    set_pose(p)

    def image_cb(msg):
        with lock:
            state["stamp"] = msg.header.stamp
        pending.set()

    node.subscribe(Pose_V, "/world/" + world + "/pose/info", pose_cb)
    node.subscribe(Image, "/haining_preview/image", image_cb)
    last = None
    payload = None
    while True:
        if state["camera"] is None:
            ok, scene = node.request("/world/" + world + "/scene/info", Empty(), Empty, Scene, 750)
            if ok:
                for m in scene.model:
                    if m.name == "reference_camera":
                        with lock:
                            set_pose(m.pose)
        if not pending.wait(1):
            continue
        pending.clear()
        with lock:
            camera = state["camera"]
            stamp = state["stamp"]
        if camera is None or stamp is None:
            continue
        orient, pos = camera
        key = np.concatenate((orient.ravel(), pos)).tobytes()
        if key != last:
            R = np.array([[0, -1, 0], [0, 0, -1], [1, 0, 0]]) @ orient.T
            color, _ = render(splats, R, -R @ pos, K, 640, 360)
            payload = color.tobytes()
            last = key
        message = Image(
            width=640, height=360, step=1920, pixel_format_type=image_pb2.RGB_INT8, data=payload
        )
        message.header.stamp.CopyFrom(stamp)
        field = message.header.data.add()
        field.key = "frame_id"
        field.value.append("reference_camera")
        published.publish(message)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("world_directory", type=Path)
    run(parser.parse_args().world_directory)
