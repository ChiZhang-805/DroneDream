"""Capture fresh Gazebo sensor frames after each confirmed camera pose (CPU Mesa)."""

import hashlib
import io
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from haining_paths import STUDY

os.environ.update(
    GZ_PARTITION="haining_campus_" + str(os.getpid()),
    LIBGL_ALWAYS_SOFTWARE="true",
    MESA_LOADER_DRIVER_OVERRIDE="swrast",
    GALLIUM_DRIVER="llvmpipe",
    EGL_PLATFORM="surfaceless",
    CUDA_VISIBLE_DEVICES="",
    LP_NUM_THREADS="3",
    OMP_NUM_THREADS="1",
    OPENBLAS_NUM_THREADS="1",
)
os.environ.pop("DISPLAY", None)
import numpy as np
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.image_pb2 import Image as Msg
from gz.msgs10.pose_pb2 import Pose
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node
from PIL import Image

here = STUDY
folder = here / "gazebo/campus"
os.environ["GZ_SIM_RESOURCE_PATH"] = str(folder)
# Frames are joined into a film afterwards. Every recorded frame comes directly from the sensor.
frames_dir = here.parents[2] / "Caches/maps/campus/haining/camera-frames"
frames_dir.mkdir(exist_ok=True)
keys = [
    (0, (-110, -1300, 1370), (-110, -105, 0)),
    (18, (-235, -835, 425), (-210, -420, 8)),
    (34, (-350, -582, 164), (-193, -399, 14)),
    (50, (-500, -385, 148), (-388, -210, 10)),
    (64, (-440, -179, 125), (-225, -34, 12)),
    (84, (-280, -90, 60), (-83, 9, 14)),
    (106, (-180, -85, 38), (-43, 26, 18)),
    (128, (-76, -77, 29), (-12, 16, 25)),
    (148, (-10, -77, 32), (-2, 3, 31)),
    (169, (55, -75, 36), (0, 5, 31)),
    (189, (85, -27, 34), (-4, 5, 31)),
    (209, (79, 36, 40), (-9, 0, 31)),
    (231, (15, 110, 79), (-30, 0, 22)),
    (252, (255, 26, 135), (185, -110, 9)),
    (275, (390, 190, 178), (220, 90, 8)),
    (297, (250, 405, 204), (15, 299, 8)),
    (319, (-15, 445, 231), (-219, 304, 10)),
    (342, (-355, 482, 270), (-415, 266, 12)),
    (369, (-635, 338, 412), (-312, 54, 7)),
    (392, (-980, 525, 1000), (-110, -97, 0)),
    (415, (-980, 680, 1530), (-110, -105, 0)),
]


def key_path():
    # Monotone piecewise cubic interpolation avoids corners or overshoot at close range.
    times = np.array([k[0] for k in keys])
    values = np.array([(*k[1], *k[2]) for k in keys], dtype=float)
    dt = np.diff(times)
    slopes = np.diff(values, axis=0) / dt[:, None]
    tangent = np.zeros_like(values)
    for i in range(1, len(times) - 1):
        a, b = slopes[i - 1], slopes[i]
        same = a * b > 0
        tangent[i, same] = 2 / (1 / a[same] + 1 / b[same])
    result = []
    for i, span in enumerate(dt):
        for f in np.arange(span) / span:
            result.append(
                (2 * f**3 - 3 * f**2 + 1) * values[i]
                + (f**3 - 2 * f**2 + f) * span * tangent[i]
                + (-2 * f**3 + 3 * f**2) * values[i + 1]
                + (f**3 - f**2) * span * tangent[i + 1]
            )
    return np.vstack([*result, values[-1]])


def stamp(h):
    return h.stamp.sec + h.stamp.nsec * 1e-9


class FrameStream:
    def __init__(self):
        self.cond = threading.Condition()
        self.last = None
        self.pose = None
        self.latest_pose = None
        self.sim_stamp = None

    def image(self, m):
        if m.width != 960 or m.height != 540 or len(m.data) != 960 * 540 * 3:
            return
        with self.cond:
            self.last = (stamp(m.header), m.data)
            self.sim_stamp = m.header.stamp
            self.cond.notify_all()

    def position(self, m):
        p = next((p for p in m.pose if p.name == "reference_camera"), None)
        if p is None:
            return
        with self.cond:
            self.pose = (stamp(m.header), np.array([p.position.x, p.position.y, p.position.z]))
            self.latest_pose = p
            self.cond.notify_all()

    def until(self, check, timeout):
        with self.cond:
            if not self.cond.wait_for(check, timeout):
                raise RuntimeError("timed out waiting for " + check.__name__)


def main():

    sdf = folder / "scene.sdf"
    subprocess.run(["gz", "sdf", "-k", str(sdf)], check=True)
    camera = FrameStream()
    node = Node()
    node.subscribe(Msg, "/haining/campus/camera", camera.image)
    node.subscribe(Pose_V, "/world/haining_campus/pose/info", camera.position)
    path = key_path()
    if "--sample" in sys.argv:
        path = path[[0, 84, 128, 169, 209, -1]]
    interactive = "--interactive" in sys.argv
    using_gaussian = "--gaussian" in sys.argv or interactive
    if using_gaussian:
        from campus_sensor import CampusCamera, cache, gaussian_topic

        splats = CampusCamera()
        stream = FrameStream()
        node.subscribe(Msg, gaussian_topic, stream.image)
        splat_dir = cache / "camera-gaussian-frames"
        splat_dir.mkdir(exist_ok=True)
    meta = []
    if interactive:

        def requested_views():
            for line in sys.stdin:
                req = json.loads(line)
                row = np.array(req["view"], dtype=float)
                if row.shape != (6,) or not np.isfinite(row).all():
                    raise ValueError("invalid camera pose")
                yield row, req["mode"]

        views = requested_views()
    else:
        views = ((row, "gaussian" if using_gaussian else "mesh") for row in path)
    with (Path(os.devnull) if interactive else folder / "capture.log").open("w") as log:
        proc = subprocess.Popen(
            ["gz", "sim", "-s", "-r", "--headless-rendering", "-v", "3", str(sdf)],
            cwd=folder,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
        try:
            camera.until(lambda: camera.last is not None, 55)
            for i, (row, mode) in enumerate(views):
                pos, at = row[:3], row[3:]
                d = at - pos
                yaw = math.atan2(d[1], d[0])
                pitch = -math.atan2(d[2], math.hypot(d[0], d[1]))
                msg = Pose(name="reference_camera")
                msg.position.x, msg.position.y, msg.position.z = pos
                cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
                cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
                msg.orientation.w, msg.orientation.x, msg.orientation.y, msg.orientation.z = (
                    cy * cp,
                    -sy * sp,
                    cy * sp,
                    sy * cp,
                )
                before = camera.last[0]
                for _attempt in range(3):
                    ok, reply = node.request(
                        "/world/haining_campus/set_pose", msg, Pose, Boolean, 5000
                    )
                    if ok and reply.data:
                        break
                    time.sleep(0.2)
                else:
                    raise RuntimeError(
                        f"pose {i} rejected by Gazebo (transport={ok}, reply={reply})"
                    )

                def pose_arrived(*, msg=msg, pos=pos):
                    if camera.pose is None or np.linalg.norm(camera.pose[1] - pos) >= 1e-4:
                        return False
                    observed = camera.latest_pose.orientation
                    expected = msg.orientation
                    return (
                        abs(
                            observed.w * expected.w
                            + observed.x * expected.x
                            + observed.y * expected.y
                            + observed.z * expected.z
                        )
                        > 1 - 1e-7
                    )

                camera.until(pose_arrived, 9)
                after = max(before, camera.pose[0])

                def fresh_frame(*, after=after):
                    return camera.last[0] > after + 0.06

                camera.until(fresh_frame, 12)
                with camera.cond:
                    sim_time, data = camera.last
                    confirmed = camera.latest_pose
                    sim_stamp = camera.sim_stamp
                im = Image.frombytes("RGB", (960, 540), data)
                if not interactive:
                    im.save(frames_dir / f"{i:04d}.jpg", quality=94, subsampling=0)
                    meta.append(
                        dict(
                            frame=i,
                            xyz=pos.tolist(),
                            look_at=at.tolist(),
                            sim_time=sim_time,
                            sha256=hashlib.sha256(data).hexdigest(),
                        )
                    )
                if mode == "gaussian":
                    projected = splats.publish(confirmed, sim_stamp)

                    def received(*, sim_time=sim_time):
                        return stream.last is not None and abs(stream.last[0] - sim_time) < 1e-8

                    stream.until(received, 8)
                    gaussian = stream.last[1]
                    im = Image.frombytes("RGB", (960, 540), gaussian)
                    if not interactive:
                        im.save(splat_dir / f"{i:04d}.jpg", quality=94, subsampling=0)
                        meta[-1].update(
                            gaussian_sha256=hashlib.sha256(gaussian).hexdigest(),
                            projected=projected,
                            topic=gaussian_topic,
                        )
                if interactive:
                    buffer = io.BytesIO()
                    im.save(buffer, format="JPEG", quality=91)
                    payload = buffer.getvalue()
                    sys.stdout.buffer.write(f"FRAME {len(payload)}\n".encode() + payload)
                    sys.stdout.buffer.flush()
                    continue
                if i % 40 == 0:
                    print(i, len(path), round(sim_time, 2), flush=True)
            if interactive:
                return
            if len({r["sha256"] for r in meta}) != len(meta):
                raise RuntimeError("repeated sensor frames")
            (folder / ("samples.json" if "--sample" in sys.argv else "camera.json")).write_text(
                json.dumps(meta, indent=1)
            )
        finally:
            node.unsubscribe("/world/haining_campus/pose/info")
            node.unsubscribe("/haining/campus/camera")
            if using_gaussian:
                node.unsubscribe(gaussian_topic)
                splats.close()
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGINT)
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=6)


if __name__ == "__main__":
    main()
