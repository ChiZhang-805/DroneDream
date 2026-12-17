"""Survey-foot conversion and source classification survive LAS import."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import laspy
import numpy as np
from pyproj import CRS

spec = importlib.util.spec_from_file_location(
    "city_lidar", Path(__file__).resolve().parents[1] / "maps/import-lidar.py"
)
city_lidar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(city_lidar)


class CityLidarTest(unittest.TestCase):
    def test_measurements_keep_metric_distances_and_source_classes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            header = laspy.LasHeader(point_format=6, version="1.4")
            header.scales = [0.01, 0.01, 0.01]
            header.add_crs(CRS("EPSG:6455+6360"))
            cloud = laspy.LasData(header)
            cloud.x = [1014000, 1014010, 1014020, 1014030, 1014040]
            cloud.y = [1254000] * 5
            cloud.z = [700, 710, 900, 400, 800]
            cloud.classification = [2, 6, 18, 7, 5]
            cloud.withheld = [0, 0, 0, 0, 1]
            cloud.intensity = [100, 900, 1, 2, 3]
            cloud.write(root / "input.las")
            result = city_lidar.import_lidar(root / "input.las", root / "output", "fixture")
            data = (root / "output/points.ply").read_bytes().split(b"end_header\n", 1)
            vertices = np.frombuffer(
                data[1],
                dtype=[
                    ("xyz", "<f4", 3),
                    ("intensity", "<u2"),
                    ("classification", "u1"),
                    ("return_number", "u1"),
                ],
            )
            # Ten US survey feet, not ten metres or international feet.
            np.testing.assert_allclose(
                vertices["xyz"][1] - vertices["xyz"][0], [12000 / 3937, 0, 12000 / 3937], atol=1e-6
            )
            np.testing.assert_array_equal(vertices["classification"], [2, 6])
            np.testing.assert_array_equal(vertices["intensity"], [100, 900])
            self.assertEqual(result["point_count"], 2)
            self.assertEqual(result["excluded_withheld_or_noise"], 3)
            self.assertNotIn(b"property uchar red", data[0])
            self.assertFalse(result["photographic_appearance"])
            self.assertFalse(result["flight_qualified"])
            self.assertEqual(
                json.loads((root / "output/source.json").read_text())["vertical_datum"],
                "NAVD88 height (ftUS)",
            )

    def test_unknown_vertical_units_are_not_guessed_from_filename(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cloud = laspy.create(point_format=6, file_version="1.4")
            cloud.x, cloud.y, cloud.z = [1], [2], [3]
            cloud.write(root / "uiuc-feet.las")
            with self.assertRaisesRegex(ValueError, "vertical coordinate"):
                city_lidar.import_lidar(root / "uiuc-feet.las", root / "output", "fixture")


if __name__ == "__main__":
    unittest.main()
