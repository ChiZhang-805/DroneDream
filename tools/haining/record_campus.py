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
import xml.etree.ElementTree as ET
from collections import deque
from concurrent.futures import ThreadPoolExecutor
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
lakeside = "--lakeside" in sys.argv
grounds = "--grounds" in sys.argv
if grounds and lakeside:
    raise ValueError("Select one campus scene")
folder = here / "gazebo" / ("grounds" if grounds else "lakeside" if lakeside else "campus")
evidence = (
    Path(sys.argv[sys.argv.index("--evidence") + 1]).resolve()
    if "--evidence" in sys.argv
    else folder
)
if (lakeside or grounds) and ("--gaussian" in sys.argv or "--interactive" in sys.argv):
    raise ValueError("This capture path has no registered splat renderer for the selected mesh")
if (lakeside or grounds) and evidence == folder:
    raise ValueError("Choose a separate --evidence directory for the campus capture")
evidence.mkdir(parents=True, exist_ok=True)
os.environ["GZ_SIM_RESOURCE_PATH"] = str(folder)
# Frames are joined into a film afterwards. Every recorded frame comes directly from the sensor.
frames_dir = here.parents[2] / "Caches/maps/campus/haining/camera-frames"
if evidence != folder:
    frames_dir = evidence / "frames"
frames_dir.mkdir(exist_ok=evidence == folder)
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


if lakeside:
    # Survey only: these are external camera viewpoints, never aircraft commands.
    keys = [
        (0, (-190, -360, 350), (-110, 6, 0)),
        (40, (-132, -142, 63), (-47, 9, 12)),
        (74, (-69, -65, 32), (-28, 24, 17)),
        (102, (-36, -29, 9), (-35, 8, 8)),
        (136, (-19, -29, 16), (-1, 0, 20)),
        (169, (3, -27, 35), (-0.6, -0.5, 33)),
        (206, (29, 7, 39), (-0.6, -0.5, 36)),
        (254, (9, 24, 28), (-0.6, -0.5, 24)),
        (308, (-39, 5, 82), (-111, 0, 9)),
        (355, (-127, -25, 28), (-209, -46, 2)),
        (395, (-168, -48, 8), (-210, -46, 2)),
        (434, (-156, -113, 39), (-32, 19, 15)),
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


def follow(run):
    """Move only the external preview sensor in a running, local campus world."""
    session = run / "gazebo-session.json"
    deadline = time.monotonic() + 180
    while not session.exists() or not (run / "live-camera-spawn.json").exists():
        if time.monotonic() > deadline or (run / "mission_evidence.json").exists():
            raise RuntimeError("No live campus observer")
        time.sleep(0.2)
    info = json.loads(session.read_bytes())
    if info["world"] != "haining_campus" or not info["partition"].startswith("dronedream_agent_"):
        raise ValueError("Unexpected simulator session")
    os.environ.update(GZ_PARTITION=info["partition"], GZ_IP="127.0.0.1")
    mount = ET.parse(run / "live-camera.sdf").findtext("model/link/pose")
    x, y, z, roll, pitch, yaw = map(float, mount.split())
    if any((x, y, z, roll)):
        raise ValueError("Unsupported observer mount")
    # Cancel the fixed camera link before applying the chase angle in ENU.
    half = (math.radians(14) - pitch) / 2
    cp, sp = math.cos(half), math.sin(half)
    node = Node()
    lock = threading.Condition()
    current = frame = None

    def update(msg):
        nonlocal current
        for pose in msg.pose:
            if pose.name == info["vehicle"]:
                with lock:
                    ts = stamp(msg.header)
                    if current is None or ts > current[0]:
                        current = ts, pose
                        lock.notify()
                break

    def receive(msg):
        nonlocal frame
        if msg.width and msg.height and len(msg.data) == msg.width * msg.height * 3:
            with lock:
                ts = stamp(msg.header)
                if frame is None or ts > frame[0]:
                    frame = ts, msg.width, msg.height, msg.data, time.monotonic()

    poses = "/world/haining_campus/dynamic_pose/info"
    topic = "/dronedream/live/camera"
    node.subscribe(Pose_V, poses, update)
    node.subscribe(Msg, topic, receive)
    command = Pose(name="dronedream_live_camera")
    previous = heading = None
    records = []
    commands = deque(maxlen=64)
    writer = ThreadPoolExecutor(max_workers=1)
    pending = deque()

    def save(index, sample):
        _, w, h, pixels, _ = sample
        Image.frombytes("RGB", (w, h), pixels).save(
            frames_dir / f"{index:04d}.jpg", quality=92, subsampling=0
        )

    try:
        while not (run / "mission_evidence.json").exists():
            with lock:
                if not lock.wait_for(
                    lambda last=previous: current and (last is None or current[0] >= last + 0.018),
                    timeout=12,
                ):
                    break
                ts, target = current
                sample = frame
            q = target.orientation
            angle = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.z * q.z + q.y * q.y))
            if previous is None:
                heading = angle
            else:
                heading += math.remainder(angle - heading, math.tau) * (
                    1 - math.exp((previous - ts) / 0.16)
                )
            previous = ts
            pos = target.position
            command.position.x = pos.x - 3.6 * math.cos(heading)
            command.position.y = pos.y - 3.6 * math.sin(heading)
            command.position.z = pos.z + 1.38
            # Rz(heading) Ry(chase - mount_pitch) Rz(-mount_yaw)
            a, b = (heading - yaw) / 2, (heading + yaw) / 2
            rot = command.orientation
            rot.w, rot.x, rot.y, rot.z = (
                cp * math.cos(a),
                -sp * math.sin(b),
                sp * math.cos(b),
                cp * math.sin(a),
            )
            ok, result = node.request("/world/haining_campus/set_pose", command, Pose, Boolean, 500)
            if ok and result.data:
                commands.append(
                    (
                        ts,
                        [pos.x, pos.y, pos.z],
                        [command.position.x, command.position.y, command.position.z],
                    )
                )
            if not sample:
                continue
            at, _, _, _, received = sample
            if records and at <= records[-1]["time_s"]:
                continue
            # A received frame predates this RPC. Bind it to the last preceding
            # accepted command, never to the next (unseen) aircraft position.
            prior = next((item for item in reversed(commands) if item[0] < at), None)
            if prior is None or at - prior[0] > 0.25:
                continue
            while pending and pending[0].done():
                pending.popleft().result()
            if len(pending) >= 4:
                continue
            pending.append(writer.submit(save, len(records), sample))
            records.append(
                dict(
                    time_s=at,
                    received_s=received,
                    pose_time_s=prior[0],
                    vehicle_enu=prior[1],
                    camera_enu=prior[2],
                )
            )
    finally:
        node.unsubscribe(poses)
        node.unsubscribe(topic)
        writer.shutdown(wait=True)
        for item in pending:
            item.result()
        (evidence / "camera.json").write_text(json.dumps(records, indent=1))
    if not records:
        raise RuntimeError("No observer frames received")
    print(len(records), "live observer frames")


def main():
    if "--follow" in sys.argv:
        if evidence == folder:
            raise ValueError("Choose a separate --evidence directory")
        return follow(Path(sys.argv[sys.argv.index("--follow") + 1]))

    sdf = folder / "scene.sdf"
    subprocess.run(["gz", "sdf", "-k", str(sdf)], check=True)
    camera = FrameStream()
    node = Node()
    node.subscribe(Msg, "/haining/campus/camera", camera.image)
    node.subscribe(Pose_V, "/world/haining_campus/pose/info", camera.position)
    path = key_path()
    if "--sample" in sys.argv:
        if grounds:
            # Sample the original orbit and fixed detail views in Gazebo.
            # These are external camera poses, independent of mission evidence.
            path = np.vstack([path[[k[0] for k in keys]], [
                [-47, 211, 4, -61, 228, 4],
                [-129, 264, 35, -76, 296, 5],
                [-65, 286, 3, -90, 307, 4],
                [217, 60, 10, 210, 70, 8],
                [157, -278, 150, 157, -278, 1],
                [340, -159, 96, 228, -228, 10],
                [-345, 99, 29, -337, 99, 1],
                [-221, 61, 9, -209, 42, 1],
                [-261, -679, 55, -199, -635, 0],
                [-286, 147, 12, -270, 132, 0],
                [13, 24, 6, -25, 38, 7],
                # Street and courtyard sides of each mapped approach.
                [200, 135, 5, 183, 136, 3],
                [154, 135, 4, 166, 132, 3],
                [341, 132, 6, 327, 132, 3],
                [294, 132, 6, 309, 132, 3],
                [-352, 112, 4, -352, 99, 3],
                [-352, 81, 3, -352, 86, 2],
                [-352, 81, 3, -352, 75, 2],
                [-350, 54, 4, -351, 63, 3],
                # Bell tower from all sides, track ends, verges and shore.
                [-1, -15, 2, -0.678, -5.6, 2],
                [15, 0, 3, 4.3, 0, 2],
                [-14, -1, 3, -5.74, -1, 3],
                [-1, 14, 9, -1, 4, 9],
                [5, -21, 16, -0.678, -0.54, 14],
                [-4, 247, 8, 12, 235, 2],
                [50, 212, 5, 50, 245, 1],
                [5, 341, 2, 40, 329, 1],
                [28, 11, 2, 35, 5, 3],
                [60, 4, 1.1, 52, 8, 1],
                [-66, -4, 4, -46, -2, 1.4],
                [-185, 2, 2, -215, -12, 1],
                # Look up from public space. A top-down camera cannot see
                # missing or reversed faces under any of these roofs.
                [-65.1, 287, 2, -65.1, 293, 11],
                [-83, 303, 2.1, -83, 310, 10],
                [-65, 296, 2.3, -75, 298, 7],
                [-220, -603, 2, -219, -600, 7.1],
                [-220, -611, 3, -222, -592, 6],
                [-6, 284, 4.8, -10, 293, 10.9],
                [-7, 325, 5.2, -10, 301, 11],
                [-13, 301, 7, -9, 310, 12],
                [-327.92, 115.85, 1.8, -326.32, 117.3, 3.46],
                [-349.13, 104.76, 1.8, -347.5, 106.18, 3.46],
                [-348.53, 81.21, 1.8, -346.9, 82.61, 3.46],
                [-323.32, 64.98, 1.8, -321.72, 66.44, 3.46],
                [255.59, -136.35, 1.8, 257.18, -134.85, 3.46],
                [-62, 276, 12.8, -70, 302, 7],
                [-35, -4, 2, -34.8, 5.5, 4],
                [-218, -49, 4, -212, -54, 2.87],
                [-1, 238, 2, -4, 241, 2],
                [-5, 238, 3.7, -3, 242, 1.85],
                [-8.6, 238, 5.05, -6.1, 243, 3.4],
                [-14, 269, 7, -6, 273, 3],
                [-12, 315, 9, -10, 316, 9.8],
                [-62, 277, 7, -70, 296, 7],
                [-65, 318, 7, -69, 301, 7],
                [4, 276, 5, -7, 285, 4],
                # Street level, under the spring line and behind roof ornaments.
                [9, -25, 2, 49, -26, 4],
                [54, -25, 2, 50, -33, 3],
                [36, -25.4, 2.1, 40, -20, 3],
                [56, -28, 1.7, 55, -30, 4],
                [92, -19, 22, 56, -26, 5],
                [-30, 10, 18.4, -35, 5.5, 15.3],
                [-43, 12, 19, -42, 5.5, 15.5],
                [-10, 37, 19.5, -2.3, 38, 16],
                [126, 97, 35, 162, 130, 20],
                [-55, 217, 3, -49, 227, 3],
                [-20, 247, 5, -30, 251, 7],
                [99, 117, 3, 112, 112, 7],
                # Belt courses stop at the double-height doors. Look along
                # both reveals and back towards the two passage ends.
                [-90.71, -501, 3, -90.71, -512, 4.2],
                [-86, -508, 3, -91, -512, 4],
                [-264, -499, 4, -264, -509, 4],
                [-271, -503, 6, -264, -509, 4],
                [251, -135.8, 2, 247, -135, 1.8],
                [-350, 109.7, 2, -347.7, 111, 1.9],
            ]])
        else:
            path = path[[k[0] for k in keys]] if lakeside else path[[0, 84, 128, 169, 209, -1]]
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
    with (Path(os.devnull) if interactive else evidence / "capture.log").open("w") as log:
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
            (evidence / ("samples.json" if "--sample" in sys.argv else "camera.json")).write_text(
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
