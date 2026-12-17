"""Coordinate, appearance and geometry preservation during surface transcoding."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photos"))
from city_gaussians import SH_C0, quaternions, subdivide, surface_gaussians, texture_rgb


class CityGaussiansTest(unittest.TestCase):
    def test_texture_detail_can_require_more_samples_than_geometry(self):
        triangle = np.array([[[0, 0, 0, 0, 0], [0.1, 0, 0, 1, 0], [0, 0.1, 0, 0, 1]]])
        size = np.array([16, 32])
        pieces = np.concatenate(list(subdivide(triangle, 1.0, size, 1.0)))
        texture_edges = (pieces[:, [1, 2, 0], 3:] - pieces[:, :, 3:]) * size
        self.assertLessEqual(np.linalg.norm(texture_edges, axis=2).max(), 1.0)
        edges = pieces[:, [1, 2, 0], :3] - pieces[:, :, :3]
        self.assertAlmostEqual(
            np.linalg.norm(np.cross(edges[:, 0], -edges[:, 2]), axis=1).sum() / 2, 0.005
        )
        np.testing.assert_allclose(pieces[:, :, :2] * 10, pieces[:, :, 3:])

    def test_subdivision_preserves_area_and_uv_coordinates(self):
        triangle = np.array([[[0, 0, 5, 0, 0], [4, 0, 5, 1, 0], [0, 4, 5, 0, 1]]], dtype=float)
        pieces = np.concatenate(list(subdivide(triangle, 0.6)))
        edge = pieces[:, [1, 2, 0], :3] - pieces[:, :, :3]
        self.assertLessEqual(np.linalg.norm(edge, axis=2).max(), 0.6)
        area = np.linalg.norm(np.cross(edge[:, 0], -edge[:, 2]), axis=1).sum() / 2
        self.assertAlmostEqual(area, 8.0)
        np.testing.assert_allclose(pieces[:, :, :2] / 4, pieces[:, :, 3:])
        np.testing.assert_allclose(pieces[:, :, 2], 5)

    def test_obj_v_origin_and_bilinear_texture_sampling(self):
        texture = np.array(
            [[[255, 0, 0], [0, 255, 0]], [[0, 0, 255], [255, 255, 255]]], dtype=float
        )
        result = texture_rgb(
            texture, np.array([[0, 0], [0, 1], [0.5, 0.5], [0.25, 0.75], [0.75, 0.25]])
        )
        np.testing.assert_allclose(
            result, [[0, 0, 1], [1, 0, 0], [0.5, 0.5, 0.5], [1, 0, 0], [1, 1, 1]]
        )

    def test_ply_color_centroid_and_unit_quaternion(self):
        triangle = np.array([[[0, 0, 5, 0, 0], [1, 0, 5, 1, 0], [0, 1, 5, 0, 1]]], dtype=float)
        rows = surface_gaussians(triangle, np.full((2, 2, 3), [40.0, 120.0, 200.0]))
        np.testing.assert_allclose(rows[0, :3], [1 / 3, 1 / 3, 5])
        np.testing.assert_allclose((rows[0, 6:9] * SH_C0 + 0.5) * 255, [40, 120, 200], atol=1e-4)
        self.assertAlmostEqual(np.linalg.norm(rows[0, 13:]), 1.0)
        self.assertTrue(np.isfinite(rows).all())

    def test_quaternion_handles_half_turns_and_arbitrary_rotation(self):
        bases = np.array(
            [np.eye(3), np.diag([1, -1, -1]), np.diag([-1, 1, -1]), np.diag([-1, -1, 1])]
        )
        np.testing.assert_allclose(abs(quaternions(bases)), np.eye(4), atol=1e-7)
        theta = 0.72
        matrix = np.array(
            [[[np.cos(theta), -np.sin(theta), 0], [np.sin(theta), np.cos(theta), 0], [0, 0, 1]]]
        )
        np.testing.assert_allclose(
            quaternions(matrix)[0], [np.cos(theta / 2), 0, 0, np.sin(theta / 2)]
        )
