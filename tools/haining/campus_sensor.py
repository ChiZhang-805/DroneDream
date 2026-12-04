(
    'Gazebo transport camera for the CPU campus splat renderer, including a one-shot '
    'calibration frame.'
)

import ctypes as ct
import threading

import numpy as np
from gaussian_camera import rotation
from gz.msgs10.image_pb2 import RGB_INT8, Image
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node
from haining_paths import STUDY

root = STUDY
cache = root.parents[2] / "Caches/maps/campus/haining"
gaussian_topic = "/haining/campus/gaussian/image"
height, width = 540, 960
focal = width / (2 * np.tan(1.18 / 2))
optical_basis = np.array([[0, -1, 0], [0, 0, -1], [1, 0, 0]])
ptr = ct.c_void_p


class CampusCamera:
    def __init__(self):
        self.lib = ct.CDLL(str(cache / "campus_raster.so"))
        self.lib.campus_open.argtypes = [ct.c_char_p]
        self.lib.campus_open.restype = ptr
        self.lib.campus_close.argtypes = [ptr]
        self.lib.campus_draw.argtypes = [ptr, ptr, ptr, ct.c_int, ct.c_int, ct.c_float, ptr]
        self.handle = self.lib.campus_open(bytes(root / "gazebo/campus/campus.ply"))
        if not self.handle:
            raise RuntimeError("Could not load campus.ply")
        self.publisher = Node().advertise(gaussian_topic, Image)

    def publish(self, p, stamp):
        pos = np.array([p.position.x, p.position.y, p.position.z], dtype="f")
        view = np.ascontiguousarray(optical_basis @ rotation(p.orientation).T, dtype="f")
        output = np.empty((height, width, 3), np.uint8)
        count = self.lib.campus_draw(
            self.handle, pos.ctypes.data, view.ctypes.data, width, height, focal, output.ctypes.data
        )
        msg = Image(
            width=width,
            height=height,
            step=width * 3,
            pixel_format_type=RGB_INT8,
            data=output.tobytes(),
        )
        msg.header.stamp.CopyFrom(stamp)
        item = msg.header.data.add()
        item.key = "frame_id"
        item.value.append("reference_camera")
        self.publisher.publish(msg)
        return count

    def close(self):
        self.lib.campus_close(self.handle)


def serve():
    camera = CampusCamera()
    node = Node()
    changed = threading.Condition()
    state = {"pose": None, "stamp": None}

    def handle_pose(msg):
        p = next((p for p in msg.pose if p.name == "reference_camera"), None)
        if p:
            with changed:
                state["pose"] = p
                changed.notify_all()

    def handle_image(msg):
        with changed:
            state["stamp"] = msg.header.stamp
            changed.notify_all()

    node.subscribe(Pose_V, "/world/haining_campus/pose/info", handle_pose)
    node.subscribe(Image, "/haining/campus/camera", handle_image)
    last = None
    try:
        while True:
            with changed:
                changed.wait_for(
                    lambda last=last: (
                        state["stamp"]
                        and state["pose"]
                        and state["stamp"].SerializeToString() != last
                    )
                )
                p, stamp = state["pose"], state["stamp"]
                last = stamp.SerializeToString()
            camera.publish(p, stamp)
    finally:
        camera.close()


if __name__ == "__main__":
    serve()
