"""CPU-only source transfer and Gaussian payload checks."""

import argparse
import hashlib
import importlib.util
import io
import json
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

spec = importlib.util.spec_from_file_location(
    "photo_sources", Path(__file__).resolve().parents[1] / "photos/acquire-photos.py"
)
photo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(photo)


class CalibrationArchiveTest(unittest.TestCase):
    def test_packed_scene_only_unpacks_the_model_and_selected_images(self):
        spec = importlib.util.spec_from_file_location(
            "block", Path(photo.__file__).with_name("prepare-block.py")
        )
        block = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(block)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            scene = base / "road"
            model = scene / "sparse/0"
            out = base / "training"
            buf = io.BytesIO()
            Image.new("RGB", (8, 8), "red").save(buf, format="JPEG")
            with zipfile.ZipFile(base / "calibrated.zip", "w") as z:
                for name in ("cameras.bin", "images.bin", "points3D.bin"):
                    z.writestr("road/sparse/0/" + name, b"table")
                z.writestr("road/images/street/a.jpg", buf.getvalue())
                z.writestr("road/images/unused.jpg", b"unused")

            def reconstruction(folder):
                self.assertEqual(len(list(Path(folder).iterdir())), 3)
                view = SimpleNamespace(
                    name="street/a.jpg", has_pose=True, points2D=[], camera_id=1,
                    cam_from_world=lambda: SimpleNamespace(matrix=lambda: np.eye(4)[:3]),
                )
                camera = SimpleNamespace(
                    camera_id=1, width=8, height=8, model=SimpleNamespace(name="PINHOLE"),
                    calibration_matrix=lambda: np.eye(3),
                )
                return SimpleNamespace(images={1: view}, camera=lambda key: camera)

            colmap = SimpleNamespace(Reconstruction=reconstruction)
            with patch.dict("sys.modules", {"pycolmap": colmap}):
                block.prepare(model, scene / "images", out, "street", 0)
                self.assertEqual((out / "images/street__a.jpg").read_bytes(), buf.getvalue())
                self.assertEqual({p.name for p in base.iterdir()}, {"calibrated.zip", "training"})
                self.assertEqual(json.loads((out / "source.json").read_bytes())["publisher_model"],
                                 "road/sparse/0")
                (scene / "images").mkdir(parents=True)
                with self.assertRaises(FileNotFoundError):
                    block.prepare(model, scene / "images", out, "street", 0)


class PhotoSourcesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.payload = b"actual source payload" * 100
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                owner.requests.append(self.headers.get("Range"))
                start, end = map(int, self.headers["Range"].split("=")[1].split("-"))
                if self.path == "/ignore-range":
                    self.send_response(200)
                    body = owner.payload
                else:
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(owner.payload)}")
                    body = owner.payload[start : end + 1]
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.item = {
            "path": "image.jpg",
            "bytes": len(self.payload),
            "sha256": hashlib.sha256(self.payload).hexdigest(),
            "url": f"http://127.0.0.1:{self.server.server_port}/file",
        }

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def test_resume_and_reuse_verified_file(self):
        (self.root / "image.jpg.part").write_bytes(self.payload[:83])
        _, record = photo.fetch_file(self.root, self.item)
        self.assertEqual(self.requests, [f"bytes=83-{len(self.payload) - 1}"])
        self.assertEqual((self.root / "image.jpg").read_bytes(), self.payload)
        self.assertTrue(record["publisher_verified"])
        photo.fetch_file(self.root, self.item)
        self.assertEqual(len(self.requests), 1)

    def test_ignored_range_preserves_partial(self):
        partial = self.root / "image.jpg.part"
        partial.write_bytes(self.payload[:83])
        with self.assertRaisesRegex(ValueError, "cannot resume"):
            photo.fetch_file(
                self.root, {**self.item, "url": self.item["url"].replace("/file", "/ignore-range")}
            )
        self.assertEqual(partial.read_bytes(), self.payload[:83])
        self.assertFalse((self.root / "image.jpg").exists())

    def test_large_source_uses_bounded_ranges(self):
        self.payload = b"x" * (16 * 1024 * 1024 + 7)
        item = {
            **self.item,
            "bytes": len(self.payload),
            "sha256": hashlib.sha256(self.payload).hexdigest(),
        }
        photo.fetch_file(self.root, item)
        self.assertEqual(self.requests, ["bytes=0-16777215", "bytes=16777216-16777222"])
        self.assertTrue(photo.matches_source(self.root / "image.jpg", item))

    def test_corrupt_content_is_not_published(self):
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            photo.fetch_file(self.root, {**self.item, "sha256": "0" * 64})
        self.assertFalse((self.root / "image.jpg").exists())

    def test_external_path_cannot_escape_output(self):
        with self.assertRaisesRegex(ValueError, "escapes"):
            photo.fetch_file(self.root, {**self.item, "path": "../outside.jpg"})
        self.assertEqual(self.requests, [])

    def test_huggingface_small_file_git_digest(self):
        item = {k: v for k, v in self.item.items() if k != "sha256"}
        item["git_sha1"] = hashlib.sha1(
            f"blob {len(self.payload)}\0".encode() + self.payload
        ).hexdigest()
        photo.fetch_file(self.root, item)
        self.assertTrue(photo.matches_source(self.root / "image.jpg", item))

    def test_metadata_selection_does_not_extract_large_scene_members(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("opf/calibrated_cameras.json", '{"cameras": []}')
            archive.writestr("opf/sparse/points.bin", b"unselected geometry")
        args = argparse.Namespace(
            output=self.root,
            url="https://publisher/opf.zip",
            scene="opf",
            members=["calibrated_cameras.json"],
            license="CC-BY-4.0",
            license_url="https://publisher/license",
            attribution="Publisher",
            project_url="https://publisher",
            workers=1,
        )
        with patch.object(photo, "RemoteZip", side_effect=lambda _: io.BytesIO(data.getvalue())):
            photo.acquire(args)
        self.assertTrue((self.root / "calibrated_cameras.json").exists())
        self.assertFalse((self.root / "sparse").exists())
        receipt = json.loads((self.root / "source.json").read_text())
        self.assertEqual(len(receipt["files"]), 1)
        self.assertTrue(receipt["complete"])

    def test_gaussian_payload_and_truncation(self):
        names = [
            "x",
            "y",
            "z",
            "f_dc_0",
            "f_dc_1",
            "f_dc_2",
            "opacity",
            "scale_0",
            "scale_1",
            "scale_2",
            "rot_0",
            "rot_1",
            "rot_2",
            "rot_3",
        ]
        header = "ply\nformat binary_little_endian 1.0\nelement vertex 2\n"
        header += "".join(f"property float {name}\n" for name in names) + "end_header\n"
        points = np.zeros((2, len(names)), dtype="<f4")
        points[0, :3], points[1, :3] = [1, 2, 3], [4, 5, 6]
        path = self.root / "scene.ply"
        path.write_bytes(header.encode() + points.tobytes())
        result = photo.describe_gaussian_ply(path)
        self.assertEqual(result["gaussians"], 2)
        self.assertEqual(result["bounds_source_units"], [[1, 2, 3], [4, 5, 6]])
        with path.open("r+b") as stream:
            stream.truncate(path.stat().st_size - 1)
        with self.assertRaisesRegex(ValueError, "payload"):
            photo.describe_gaussian_ply(path)

    def test_photo_headers_match_calibration(self):
        (self.root / "images").mkdir()
        (self.root / "colmap").mkdir()
        Image.new("RGB", (16, 12)).save(self.root / "images/view.jpg")
        Image.new("RGB", (16, 12)).save(self.root / "images/unaligned.jpg")
        (self.root / "colmap/cameras.txt").write_text("1 PINHOLE 16 12 12 12 8 6\n")
        (self.root / "colmap/images.txt").write_text("1 1 0 0 0 0 0 0 1 view.jpg\n\n")
        source = {"images": "images", "reconstruction": "colmap"}
        result = photo.describe_photos(self.root, source)
        self.assertEqual(result["registered_images"], 1)
        self.assertEqual(result["unregistered_images"], ["unaligned.jpg"])
        self.assertFalse(result["undistortion_required"])
        Image.new("RGB", (8, 6)).save(self.root / "images/view.jpg")
        with self.assertRaisesRegex(ValueError, "dimensions disagree"):
            photo.describe_photos(self.root, source)


if __name__ == "__main__":
    unittest.main()
