"""3D Tiles selection must not duplicate LODs or lose georeferencing."""

import hashlib
import json
import struct
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maps"))
from helsinki_photogrammetry import (
    IDENTITY,
    TileSource,
    map_region,
    multiply,
    read_glb,
    unpack_b3dm,
)


class PhotogrammetryTest(unittest.TestCase):
    def test_workspace_selection_reuses_only_the_exact_local_tile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "photogrammetry"
            folder = root / "interactive/park"
            folder.mkdir(parents=True)
            source = root / "helsinki/leaf.b3dm"
            source.parent.mkdir()
            glb = struct.pack("<4sII", b"glTF", 2, 12)
            raw = struct.pack("<4s6I", b"b3dm", 1, 40, 0, 0, 0, 0) + glb
            source.write_bytes(raw)
            tile = {
                "glb": "park.glb",
                "url": "https://kartta.hel.fi/3d/mesh/Helsinki_2024/leaf.b3dm",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
                "rtc_center_ecef_m": [0, 0, 0],
            }
            self.assertEqual(read_glb(folder, tile), glb)
            self.assertFalse((folder / "park.glb").exists())
            for key, value in (
                ("sha256", "0" * 64), ("rtc_center_ecef_m", [1, 0, 0]),
                ("url", tile["url"].replace("leaf", "../leaf")), ("glb", "../park.glb"),
            ):
                with self.subTest(field=key), self.assertRaises(ValueError):
                    read_glb(folder, {**tile, key: value})
            source.unlink()
            with self.assertRaises(FileNotFoundError):
                read_glb(folder, tile)
            (root / "park.glb").write_bytes(glb)
            self.assertEqual(read_glb(root, tile), glb)

    def test_finest_selection_descends_even_when_parent_reports_zero_error(self):
        region = [-0.01, -0.01, 0.01, 0.01, 0, 100]
        leaf = {
            "boundingVolume": {"region": region},
            "geometricError": 0.25,
            "content": {"uri": "leaf.b3dm"},
        }
        root = {
            "boundingVolume": {"region": region},
            "geometricError": 0,
            "content": {"uri": "parent.b3dm"},
            "children": [leaf],
        }
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            (cache / "tileset.json").write_text(json.dumps({"root": root}))
            selected = TileSource(cache).select([-0.1, -0.1, 0.1, 0.1], 0)
        self.assertEqual(len(selected), 1)
        self.assertTrue(selected[0]["url"].endswith("leaf.b3dm"))
        self.assertEqual(selected[0]["geometric_error_m"], 0.25)

    def test_concurrent_fetchers_publish_complete_shared_tile(self):
        barrier = threading.Barrier(2)
        glb = struct.pack("<4sII", b"glTF", 2, 12)
        payload = struct.pack("<4s6I", b"b3dm", 1, 40, 0, 0, 0, 0) + glb

        class Response:
            url = "https://kartta.hel.fi/3d/mesh/Helsinki_2024/shared.b3dm"
            content = payload

            def __enter__(self):
                barrier.wait(timeout=5)
                return self

            def __exit__(self, *args):
                pass

            def raise_for_status(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            with (
                patch("requests.Session.get", return_value=Response()),
                ThreadPoolExecutor(max_workers=2) as executor,
            ):
                paths = list(
                    executor.map(lambda _: TileSource(cache).fetch(Response.url), range(2))
                )
            self.assertEqual(paths[0], paths[1])
            self.assertEqual(paths[0].read_bytes(), payload)
            self.assertEqual(list(cache.glob("*.part")), [])

    def test_zeroed_interrupted_cache_is_replaced_from_the_source(self):
        glb = struct.pack("<4sII", b"glTF", 2, 12)
        payload = struct.pack("<4s6I", b"b3dm", 1, 40, 0, 0, 0, 0) + glb
        from unittest.mock import MagicMock

        url = "https://kartta.hel.fi/3d/mesh/Helsinki_2024/recovered.b3dm"
        response = MagicMock(url=url, content=payload)
        response.__enter__.return_value = response
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            (cache / "recovered.b3dm").write_bytes(bytes(len(payload)))
            with patch("requests.Session.get", return_value=response):
                path = TileSource(cache).fetch(url)
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual(list(cache.glob("*.part")), [])

    def test_b3dm_retains_rtc_center_and_removes_padding(self):
        feature = json.dumps({"RTC_CENTER": [2879917.46, 1341090.02, 5512141.55]}).encode()
        feature += b" " * (-len(feature) % 8)
        glb = struct.pack("<4sII", b"glTF", 2, 12)
        body = feature + glb + b"    "
        raw = struct.pack("<4s6I", b"b3dm", 1, 28 + len(body), len(feature), 0, 0, 0) + body
        payload, center = unpack_b3dm(raw)
        self.assertEqual(payload, glb)
        self.assertEqual(center, [2879917.46, 1341090.02, 5512141.55])

    def test_nested_replacement_selects_one_lod_and_crops(self):
        region = [-0.01, -0.01, 0.01, 0.01, -10, 100]

        def node(uri, error=0, children=None, **extra):
            return {
                "boundingVolume": {"region": region},
                "content": {"uri": uri},
                "geometricError": error,
                "children": children or [],
                **extra,
            }

        transform = [*IDENTITY]
        transform[12] = 30
        root = node("coarse.b3dm", 100, [node("detail.json", 5)], transform=transform)
        detail = node(
            "medium.b3dm",
            5,
            [
                node("fine.b3dm", 0.5),
                {**node("outside.b3dm"), "boundingVolume": {"region": [1, 1, 2, 2, 0, 10]}},
            ],
        )
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            (cache / "tileset.json").write_text(json.dumps({"root": root}))
            (cache / "detail.json").write_text(json.dumps({"root": detail}))
            selected = TileSource(cache).select([-0.1, -0.1, 0.1, 0.1], 1)
        self.assertEqual([entry["url"].rsplit("/", 1)[-1] for entry in selected], ["fine.b3dm"])
        self.assertEqual(selected[0]["transform"][12], 30)

    def test_parent_scale_applies_to_child_translation(self):
        parent, child = [*IDENTITY], [*IDENTITY]
        parent[0] = 2
        parent[12] = 100
        child[12] = 3
        self.assertEqual(multiply(parent, child)[12], 106)

    def test_external_resource_cannot_escape_dataset_or_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            source = TileSource(Path(directory))
            for url in ["https://example.com/secret", source.prefix + "../../outside"]:
                with self.assertRaises(ValueError):
                    source.fetch(url)

    def test_existing_map_regions_cover_their_geographic_origin(self):
        catalog = json.loads(
            (Path(__file__).resolve().parents[1] / "maps/data/helsinki-maps.json").read_text()
        )
        for key in ["kumpula-campus", *(item["key"] for item in catalog["maps"])]:
            with self.subTest(map=key):
                bounds, origin, extent = map_region(key)
                self.assertLess(bounds[0], origin[0])
                self.assertLess(origin[0], bounds[2])
                self.assertLess(bounds[1], origin[1])
                self.assertLess(origin[1], bounds[3])
                self.assertLess(extent[0], extent[2])
                self.assertLess(extent[1], extent[3])
        _, harbour_origin, harbour_extent = map_region("vuosaari-harbour")
        self.assertEqual(harbour_origin[:2], [25.18, 60.2178])
        self.assertEqual(harbour_extent, [-600, -600, 600, 600])


if __name__ == "__main__":
    unittest.main()
