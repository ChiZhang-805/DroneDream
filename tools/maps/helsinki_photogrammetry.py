"""Acquire a bounded, reproducible Helsinki photogrammetry scene from 3D Tiles.

This downloads observed geometry, not procedural replacement buildings. The
result is a build input; importing it never changes an installed map or grants
flight qualification. City of Helsinki, CC BY 4.0, capture year 2024.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import struct
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

SOURCE = "https://kartta.hel.fi/3d/mesh/Helsinki_2024/tileset.json"
SOURCE_PAGE = "https://www.hel.fi/en/decision-making/information-on-helsinki/maps-and-geospatial-data/helsinki-3d"
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def multiply(a: list[float], b: list[float]) -> list[float]:
    """Column-major 3D Tiles affine matrices, parent before child."""
    return [
        sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
        for col in range(4)
        for row in range(4)
    ]


def intersects(region: list[float], bounds: list[float]) -> bool:
    return (
        region[2] >= bounds[0]
        and region[0] <= bounds[2]
        and region[3] >= bounds[1]
        and region[1] <= bounds[3]
    )


def unpack_b3dm(data: bytes) -> tuple[bytes, list[float]]:
    magic, version, size, fj, fb, bj, bb = struct.unpack_from("<4s6I", data)
    if magic != b"b3dm" or version != 1 or size != len(data):
        raise ValueError("Invalid 3D Tiles batched model")
    feature = json.loads(data[28 : 28 + fj]) if fj else {}
    center = feature.get("RTC_CENTER", [0.0, 0.0, 0.0])
    if isinstance(center, dict):
        center = list(struct.unpack_from("<3f", data, 28 + fj + center["byteOffset"]))
    start = 28 + fj + fb + bj + bb
    glb = data[start:]
    if glb[:4] != b"glTF":
        raise ValueError("3D Tiles payload is not a binary glTF")
    # B3DM can pad the embedded GLB to an eight-byte boundary.
    length = struct.unpack_from("<I", glb, 8)[0]
    if not 12 <= length <= len(glb):
        raise ValueError("Invalid embedded GLB length")
    return glb[:length], center


def tile_root(folder: Path) -> Path | None:
    folder = folder.resolve()
    if folder.parent.name == "interactive" and folder.parent.parent.name == "photogrammetry":
        return folder.parent.parent / "helsinki"
    return None


def read_glb(folder: Path, tile: dict) -> bytes:
    """Local city selections share B3DM data. Standalone exports carry loose GLBs."""
    name = tile["glb"]
    if Path(name).name != name or not name.endswith(".glb") or any(c in name for c in ":/\\"):
        raise ValueError("Invalid GLB filename")
    root = tile_root(folder)
    loose = folder / name
    if root is None or loose.is_file():
        return loose.read_bytes()
    path = TileSource(root).path(tile["url"])
    if path.suffix != ".b3dm":
        raise ValueError("Expected a city tile")
    data = path.read_bytes()
    if len(data) != tile["bytes"] or hashlib.sha256(data).hexdigest() != tile["sha256"]:
        raise ValueError(f"Source tile differs from the map manifest: {name}")
    glb, center = unpack_b3dm(data)
    if center != tile["rtc_center_ecef_m"]:
        raise ValueError(f"Tile origin differs from the map manifest: {name}")
    return glb


class TileSource:
    def __init__(self, cache: Path, source: str = SOURCE):
        self.cache = cache.resolve()
        self.source = source
        self.prefix = source.rsplit("/", 1)[0] + "/"
        self.connections = threading.local()

    @staticmethod
    def valid_payload(path: Path, data: bytes) -> bool:
        """A completed filename alone is not proof of an intact download."""
        try:
            if path.suffix == ".json":
                json.loads(data)
            elif path.suffix == ".b3dm":
                unpack_b3dm(data)
            return True
        except (ValueError, struct.error, UnicodeDecodeError):
            return False

    def path(self, url: str) -> Path:
        # Published tile documents are external input. Keep downloads confined
        # to this public dataset and this cache, including after redirects.
        if not url.startswith(self.prefix) or urlsplit(url).query:
            raise ValueError(f"Tile resource is outside the source dataset: {url}")
        relative = url[len(self.prefix) :]
        destination = (self.cache / relative).resolve()
        if not destination.is_relative_to(self.cache):
            raise ValueError("Tile path leaves the cache")
        return destination

    def fetch(self, url: str) -> Path:
        import requests

        destination = self.path(url)
        if destination.is_file() and self.valid_payload(destination, destination.read_bytes()):
            return destination
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not hasattr(self.connections, "session"):
            self.connections.session = requests.Session()
        for attempt in range(4):
            try:
                with self.connections.session.get(url, timeout=(20, 90)) as response:
                    if not response.url.startswith(self.prefix):
                        raise ValueError("Tile redirect leaves the source dataset")
                    response.raise_for_status()
                    payload = response.content
                if not self.valid_payload(destination, payload):
                    raise ValueError(f"Invalid city source download: {url}")
                # Several maps share tiles. Publish a complete immutable file
                # without replacing another download's file (which Windows may
                # already have open). Each writer owns only its temporary file.
                with tempfile.NamedTemporaryFile(
                    dir=destination.parent,
                    prefix=destination.name + ".",
                    suffix=".part",
                    delete=False,
                ) as handle:
                    temporary = Path(handle.name)
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                try:
                    try:
                        os.link(temporary, destination)
                    except FileExistsError:
                        # Retain a complete concurrent download; replace only
                        # an invalid cache entry left by an interrupted write.
                        if not self.valid_payload(destination, destination.read_bytes()):
                            os.replace(temporary, destination)
                finally:
                    temporary.unlink(missing_ok=True)
                return destination
            except requests.RequestException:
                if attempt == 3:
                    raise
                time.sleep(1 + attempt)
        raise RuntimeError("Unreachable download state")

    def select(self, bounds_degrees: list[float], error_m: float) -> list[dict]:
        bounds = list(map(math.radians, bounds_degrees))
        selected = []
        visited = set()

        def document(url, transform, inherited_refine):
            if url in visited:
                raise ValueError(f"Cyclic or repeated tileset reference: {url}")
            visited.add(url)
            value = json.loads(self.fetch(url).read_bytes())
            visit(value["root"], url, transform, inherited_refine)

        def visit(node, url, parent_transform, inherited_refine):
            # These official tilesets use geographic regions. Rejecting other
            # volumes prevents silently downloading an unbounded city.
            region = node["boundingVolume"]["region"]
            if not intersects(region, bounds):
                return
            transform = multiply(parent_transform, node.get("transform", IDENTITY))
            refine = node.get("refine", inherited_refine)
            content = node.get("content", {})
            uri = content.get("uri", content.get("url", ""))
            children = node.get("children", [])
            descend = children and (
                error_m == 0 or node.get("geometricError", 0) > error_m or not uri
            )
            if descend and refine == "REPLACE":
                for child in children:
                    visit(child, url, transform, refine)
                return
            if uri:
                target = urljoin(url, uri)
                if target.endswith(".json"):
                    document(target, transform, refine)
                else:
                    selected.append(
                        {
                            "url": target,
                            "transform": transform,
                            "region_radians": region,
                            "geometric_error_m": node.get("geometricError", 0),
                        }
                    )
            if descend and refine == "ADD":
                for child in children:
                    visit(child, url, transform, refine)

        document(self.source, IDENTITY, "REPLACE")
        return sorted(selected, key=lambda item: item["url"])


def acquire(
    cache: Path,
    output: Path,
    bounds: list[float],
    origin: list[float],
    error_m: float = 0.0,
    workers: int = 4,
) -> dict:
    source = TileSource(cache)
    header = (
        json.loads(source.fetch(SOURCE).read_bytes())
        .get("extensions", {})
        .get("SKYLINE_o3dml_Header", {})
    )
    tiles = source.select(bounds, error_m)
    selection = (
        "finest available leaves" if error_m == 0 else f"target geometric error {error_m:g} m"
    )
    print(f"Selected {len(tiles)} tiles: {selection}", flush=True)
    output.mkdir(parents=True, exist_ok=True)
    shared = tile_root(output) == source.cache

    def prepare(tile):
        path = source.fetch(tile["url"])
        data = path.read_bytes()
        glb, center = unpack_b3dm(data)
        identifier = hashlib.sha256(tile["url"].encode()).hexdigest()[:16]
        target = output / f"{identifier}.glb"
        if not shared or target.exists():
            target.write_bytes(glb)
        return {
            **tile,
            "glb": target.name,
            "rtc_center_ecef_m": center,
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        prepared = []
        for tile in executor.map(prepare, tiles):
            prepared.append(tile)
            if len(prepared) % 10 == 0:
                print(f"Prepared {len(prepared)}/{len(tiles)} tiles", flush=True)
    manifest = {
        "schema_version": "dronedream.photogrammetry-source.v1",
        "source_url": SOURCE,
        "source_page": SOURCE_PAGE,
        "attribution": "City of Helsinki",
        "license": "CC-BY-4.0",
        "capture_year": 2024,
        "bounds_wgs84": bounds,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
        "origin_wgs84": origin,
        "coordinate_frame": "ENU",
        "representation": "textured_photogrammetry_mesh",
        "height_reference": (
            'Published ECEF coordinates; source N2000 conversion requires independent '
            'verification'
        ),
        "source_coordinate_system": {
            key: header.get(key) for key in ("wkt", "original_wkt", "terrain_wkt")
        },
        "vertical_alignment_verified": False,
        "selection": selection,
        "requested_geometric_error_m": error_m,
        "selected_geometric_error_m": {
            "min": min(t["geometric_error_m"] for t in prepared),
            "max": max(t["geometric_error_m"] for t in prepared),
        },
        "tiles": prepared,
    }
    (output / "source.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "tiles": len(prepared),
                "download_bytes": sum(t["bytes"] for t in prepared),
                "manifest": str(output / "source.json"),
            }
        ),
        flush=True,
    )
    return manifest


def map_region(key: str) -> tuple[list[float], list[float], list[float]]:
    """Use existing product regions; acquire a margin around the ENU crop.

    Existing planner coordinates are projected GK25FIN, not this ENU frame.
    This helper does not migrate planner coordinates or grant qualification.
    """
    from pyproj import Geod, Transformer

    if key == "kumpula-campus":
        # Read constants without importing the legacy builder's dependencies.
        import ast

        module = ast.parse(Path(__file__).with_name("build-kumpula.py").read_text(encoding="utf-8"))
        constants = {
            node.targets[0].id: ast.literal_eval(node.value)
            for node in module.body
            if isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in {"ORIGIN_E", "ORIGIN_N", "MAP_BOUNDS"}
        }
        lon, lat = Transformer.from_crs(3879, 4326, always_xy=True).transform(
            constants["ORIGIN_E"], constants["ORIGIN_N"]
        )
        x0, y0, x1, y1 = constants["MAP_BOUNDS"]
        extent = [
            x0 - constants["ORIGIN_E"],
            y0 - constants["ORIGIN_N"],
            x1 - constants["ORIGIN_E"],
            y1 - constants["ORIGIN_N"],
        ]
    else:
        catalog = json.loads(
            (Path(__file__).parent / "data/helsinki-maps.json").read_text(encoding="utf-8")
        )
        spec = next(item for item in catalog["maps"] if item["key"] == key)
        lon, lat = spec["longitude"], spec["latitude"]
        extent = [
            -spec["width_m"] / 2,
            -spec["height_m"] / 2,
            spec["width_m"] / 2,
            spec["height_m"] / 2,
        ]
    geod = Geod(ellps="WGS84")
    corners = [
        geod.fwd(lon, lat, math.degrees(math.atan2(x, y)), math.hypot(x, y))[:2]
        for x in (extent[0] - 5, extent[2] + 5)
        for y in (extent[1] - 5, extent[3] + 5)
    ]
    bounds = [
        min(p[0] for p in corners),
        min(p[1] for p in corners),
        max(p[0] for p in corners),
        max(p[1] for p in corners),
    ]
    return bounds, [lon, lat, 0.0], extent


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tiles", "--cache", dest="tiles", type=Path,
        default=Path(__file__).resolve().parents[3] / "Assets/maps/photogrammetry/helsinki",
        help="Local Helsinki source tiles. Missing tiles are downloaded as needed.",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bounds", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    parser.add_argument("--origin", type=float, nargs=3, metavar=("LON", "LAT", "ELLIPSOID_HEIGHT"))
    parser.add_argument(
        "--map", help="Use an existing product map's region instead of explicit bounds and origin"
    )
    parser.add_argument(
        "--error",
        type=float,
        default=0.0,
        help="0 selects all available leaf detail (not zero-error data)",
    )
    args = parser.parse_args()
    if args.map:
        args.bounds, args.origin, extent = map_region(args.map)
    elif args.bounds is None or args.origin is None:
        parser.error("Specify --map or both --bounds and --origin")
    manifest = acquire(args.tiles, args.output, args.bounds, args.origin, args.error)
    if args.map:
        manifest.update(map_key=args.map, extent_enu_m=extent)
        (args.output / "source.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
