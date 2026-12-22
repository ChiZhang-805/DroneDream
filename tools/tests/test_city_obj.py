"""Native-pixel preservation in spatially partitioned city photograph atlases."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from defusedxml.common import EntitiesForbidden
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photos"))
from city_gaussians import texture_rgb

spec = importlib.util.spec_from_file_location(
    "city_obj", Path(__file__).resolve().parents[1] / "maps/import-obj.py"
)
city_obj = importlib.util.module_from_spec(spec)
spec.loader.exec_module(city_obj)


class SceneParsingTest(unittest.TestCase):
    def test_map_index_lives_outside_inputs_and_recovers_missing_arrays(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            scene = root / "Assets/maps/photogrammetry/shore"
            source = scene / "extracted/shore.obj"
            source.parent.mkdir(parents=True)
            source.write_text("v 0 0 0\nvt 0 0\nusemtl wall\nf 1/1/1 1/1/1 1/1/1\n")
            cache = root / "Caches/geometry/shore"
            self.assertEqual(city_obj.index_directory(source), cache)
            self.assertEqual(city_obj.index_directory(source, scene / "index"), cache)
            self.assertEqual(city_obj.index_directory(source, root / "custom"), root / "custom")
            expected = city_obj.index_obj(source, cache)
            (cache / "v.bin").unlink()
            (cache / "vt.bin").write_bytes(b"x")
            self.assertEqual(city_obj.index_obj(source, cache), expected)
            self.assertEqual((cache / "v.bin").stat().st_size, 24)
            self.assertEqual((cache / "vt.bin").stat().st_size, 8)
            self.assertFalse((scene / "index").exists())

    def test_external_scene_cannot_expand_xml_entities(self):
        path = Path(__file__).resolve().parents[1] / "simulators/benchmark-city.py"
        spec = importlib.util.spec_from_file_location("city_benchmark", path)
        benchmark = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(benchmark)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.sdf"
            destination = Path(directory) / "benchmark.sdf"
            source.write_text(
                '<!DOCTYPE sdf [<!ENTITY injected "expanded">]>'
                '<sdf><world name="&injected;"/></sdf>',
                encoding="utf-8",
            )
            with self.assertRaises(EntitiesForbidden):
                benchmark.prepare_world(
                    source,
                    destination,
                    [0, 0, 2],
                    [1, 0, 2],
                    [0, 0, 3],
                    320,
                    240,
                    ["rgb"],
                    160,
                    120,
                    10,
                )
            self.assertFalse(destination.exists())


class SpatialTextureTest(unittest.TestCase):
    def test_native_bilinear_samples_survive_island_repacking_and_edges(self):
        random = np.random.default_rng(42)
        pixels = random.integers(0, 256, (128, 256, 3), dtype=np.uint8)
        uv = np.array(
            [
                [0, 0],
                [0.05, 0],
                [0, 0.12],
                [1, 1],
                [0.93, 1],
                [1, 0.85],
                [0.41, 0.36],
                [0.47, 0.37],
                [0.43, 0.42],
            ],
            dtype=np.float32,
        )
        indices = np.arange(len(uv))
        atlas, converted, info = city_obj.spatial_texture(uv, indices, Image.fromarray(pixels))
        weights = random.dirichlet([1, 1, 1], 200)
        weights = np.concatenate([weights, np.eye(3)])
        original_points = np.einsum("nj,tjk->tnk", weights, uv.reshape(-1, 3, 2)).reshape(-1, 2)
        atlas_points = np.einsum("nj,tjk->tnk", weights, converted.reshape(-1, 3, 2)).reshape(-1, 2)
        atlas_points[:, 1] = 1 - atlas_points[:, 1]
        np.testing.assert_allclose(
            texture_rgb(np.asarray(atlas, dtype=float), atlas_points),
            texture_rgb(pixels.astype(float), original_points),
            atol=3e-6,
        )
        self.assertEqual(info["islands"], 3)
        self.assertLess(atlas.width * atlas.height, pixels.shape[0] * pixels.shape[1] / 8)

    def test_connected_faces_share_one_crop_without_geometry_changes(self):
        uv = np.array([[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.4]], dtype=np.float32)
        indices = np.array([0, 1, 2, 0, 2, 3])
        old_indices = indices.copy()
        atlas, mapped, info = city_obj.spatial_texture(
            uv, indices, Image.new("RGB", (256, 128), "red")
        )
        self.assertEqual(info["islands"], 1)
        np.testing.assert_array_equal(indices, old_indices)
        np.testing.assert_allclose(
            np.diff(mapped[[0, 1]], axis=0) * atlas.size,
            np.diff(uv[[0, 1]], axis=0) * [256, -128],
            atol=1e-5,
        )


if __name__ == "__main__":
    unittest.main()
