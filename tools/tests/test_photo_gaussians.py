"""CPU photo input and GPU projection checks for Gaussian training patches."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch
from PIL import Image

spec = importlib.util.spec_from_file_location(
    "photo_gaussians", Path(__file__).resolve().parents[1] / "photos/train-gaussians.py"
)
photo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(photo)


class PhotoSceneInputTest(unittest.TestCase):
    def test_survey_mesh_and_trained_model_match_in_metres(self):
        script = Path(__file__).resolve().parents[1] / "simulators/benchmark-ply.py"
        spec = importlib.util.spec_from_file_location("ply_camera", script)
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        scene = {
            "coordinate_frame": "opf-normalized",
            "source_center": [3.0, 5.0, 7.0],
            "source_radius": 10.0,
            "source_reference_frame": {
                "base_to_canonical": {
                    "shift": [-100.0, -200.0, -300.0],
                    "scale": [1.0, 1.0, 1.0],
                    "swap_xy": False,
                }
            },
        }
        transform = renderer.opf_from_world(scene, np.array([101.0, 202.0, 303.0]))
        np.testing.assert_allclose(
            transform @ [2.0, 3.0, 4.0, 1.0], [0.0, 0.0, 0.0, 1.0], atol=1e-12
        )
        np.testing.assert_allclose(
            transform @ [2.0, 3.0, 14.0, 1.0], [0.0, 0.0, 1.0, 1.0], atol=1e-12
        )
        # A slightly anisotropic survey fit still gives an orthonormal optical frame.
        transform[:3, :3] = [[0, -0.10005, 0], [0.1, 0, 0], [0, 0, 0.09995]]
        axes, units_per_metre, _ = renderer.camera_axes(transform)
        np.testing.assert_allclose(axes, [[0, -1, 0], [1, 0, 0], [0, 0, 1]], atol=1e-12)
        self.assertAlmostEqual(units_per_metre, 0.1)

    def test_known_camera_mismatch_stops_before_training(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source.json").write_text(json.dumps({"complete": True}))
            (root / "scale.json").write_text(
                json.dumps({"status": "inconsistent_camera_observations"})
            )
            with self.assertRaisesRegex(ValueError, "repair calibration"):
                photo.PhotoScene(root)

    def test_native_photos_and_lazy_reduction_keep_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "flat-roof/images").mkdir(parents=True)
            original = root / "flat-roof/images/view.png"
            Image.new("RGB", (19, 13), (100, 150, 200)).save(original)
            before = original.read_bytes()
            scene = object.__new__(photo.PhotoScene)
            scene.root, scene.image_folder = root, "flat-roof/images"
            self.assertEqual(scene._read_image("view.png", 1).shape, (13, 19, 3))
            self.assertEqual(scene._read_image("view.png", 4).shape, (4, 5, 3))
            self.assertEqual(original.read_bytes(), before)
            self.assertFalse((root / "flat-roof/images_4").exists())

    def test_existing_publisher_reduction_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "images").mkdir()
            (root / "images_4").mkdir()
            Image.new("RGB", (20, 16), (100, 0, 0)).save(root / "images/view.png")
            Image.new("RGB", (5, 4), (0, 100, 0)).save(root / "images_4/view.png")
            scene = object.__new__(photo.PhotoScene)
            scene.root, scene.image_folder = root, "images"
            self.assertEqual(scene._read_image("view.png", 4)[0, 0].tolist(), [0, 100, 0])


class PhotoScaleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "photo_scale", Path(__file__).resolve().parents[1] / "photos/measure-scale.py"
        )
        cls.scale = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.scale)

    def test_perspective_square_center(self):
        corners = np.array([[-1.0, -1, 2], [1, -1, 4], [1, 1, 4], [-1, 1, 2]])
        pixels = corners[:, :2] / corners[:, 2, None]
        np.testing.assert_allclose(self.scale.marker_center(pixels), [0, 0], atol=1e-12)
        self.assertGreater(np.linalg.norm(pixels.mean(0)), 0.1)

    def test_triangulation_preserves_source_scale(self):
        K = np.array([[200.0, 0, 100], [0, 180, 90], [0, 0, 1]])
        projections = np.stack(
            [
                K @ np.column_stack((np.eye(3), t))
                for t in ([0.0, 0, 0], [-1.0, 0, 0], [0.0, -0.5, 0])
            ]
        )
        expected = np.array([0.2, -0.3, 5.0])
        projected = projections @ np.r_[expected, 1.0]
        point, errors = self.scale.triangulate(
            projections, projected[:, :2] / projected[:, 2, None]
        )
        np.testing.assert_allclose(point, expected, atol=1e-8)
        self.assertLess(errors.max(), 1e-8)


class PhotoSimilarityTest(unittest.TestCase):
    def test_ssim_identity_and_difference(self):
        torch.manual_seed(1)
        a = torch.rand((24, 30, 3), requires_grad=True)
        self.assertAlmostEqual(photo.ssim(a, a).item(), 1.0, places=5)
        score = photo.ssim(a, 1 - a)
        self.assertLess(score.item(), 0.5)
        score.backward()
        self.assertTrue(torch.isfinite(a.grad).all())


@unittest.skipUnless(
    torch.cuda.is_available() and importlib.util.find_spec("gsplat") is not None,
    "Gaussian projection requires the CUDA training environment with gsplat",
)
class PhotoGaussianTest(unittest.TestCase):
    def test_off_center_patch_matches_full_camera(self):
        # Includes anisotropic Gaussians crossing the requested patch boundary.
        torch.manual_seed(4)
        n = 40
        means = torch.rand(n, 3, device="cuda") * 2 - 1
        means[:, 2] += 3
        splats = {
            "means": means,
            "quats": torch.randn(n, 4, device="cuda"),
            "scales": torch.full((n, 3), -2.0, device="cuda"),
            "opacities": torch.zeros(n, device="cuda"),
            "sh0": torch.randn(n, 1, 3, device="cuda"),
            "shN": torch.zeros(n, 15, 3, device="cuda"),
        }
        splats["scales"][:, 1] = -1
        view = {"w2c": np.eye(4, dtype=np.float32)}
        K = torch.tensor([[150.0, 0, 160.0], [0, 150.0, 120.0], [0, 0, 1]], device="cuda")
        full = photo.render(splats, view, K, 320, 240)[0][0]
        patch = photo.render(splats, view, K, 320, 240, crop=(170, 70, 100, 120))[0][0]
        torch.testing.assert_close(patch, full[70:190, 170:270], atol=2e-5, rtol=2e-5)

    def test_crop_backward_matches_full_sensor(self):
        torch.manual_seed(2)
        n = 20
        splats = {
            "means": torch.randn(n, 3, device="cuda") * 0.3
            + torch.tensor([0, 0, 3], device="cuda"),
            "quats": torch.randn(n, 4, device="cuda"),
            "scales": torch.full((n, 3), -2.0, device="cuda"),
            "opacities": torch.zeros(n, device="cuda"),
            "sh0": torch.randn(n, 1, 3, device="cuda"),
            "shN": torch.zeros(n, 15, 3, device="cuda"),
        }
        splats = {k: v.requires_grad_() for k, v in splats.items()}
        view = {"w2c": np.eye(4, dtype=np.float32)}
        K = torch.tensor([[150.0, 0, 160.0], [0, 150.0, 120.0], [0, 0, 1]], device="cuda")
        photo.render(splats, view, K, 320, 240)[0][0, 70:190, 170:270].sum().backward()
        expected = {k: v.grad.clone() for k, v in splats.items()}
        for value in splats.values():
            value.grad = None
        photo.render(splats, view, K, 320, 240, crop=(170, 70, 100, 120))[0].sum().backward()
        for key, value in splats.items():
            torch.testing.assert_close(value.grad, expected[key], atol=2e-3, rtol=2e-4)


if __name__ == "__main__":
    unittest.main()
