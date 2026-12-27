"""Prepare measured city blocks, keeping roofs, walls and interior rings."""

import argparse
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np

SURFACES = ("GroundSurface", "WallSurface", "RoofSurface", "OuterCeilingSurface",
            "OuterFloorSurface")
HOLDOUT = {"groningen", "rotterdam", "texel", "woerden", "enschede", "hengelo", "deventer",
           "leiden", "vlissingen", "roermond", "assen", "hoorn", "venray", "lelystad",
           "prien", "mitterskirchen", "garmisch", "kempten", "olching", "passau"}


def solid(part, size):
    """Check each edge occurs exactly twice, with opposite directions."""
    geometry = [g for g in part["geometry"] if str(g["lod"]) == "2.2"]
    if len(geometry) != 1 or geometry[0]["type"] != "Solid":
        return None
    g = geometry[0]
    if len(g["boundaries"]) != 1:
        return None
    sem = g["semantics"]
    tags = [s["type"] for s in sem["surfaces"]]
    return closed(g["boundaries"][0], sem["values"][0], tags, size)


def closed(boundaries, values, tags, size):
    faces = []
    edges = set()
    for face, ref in zip(boundaries, values, strict=True):
        if not face or not isinstance(ref, int) or not 0 <= ref < len(tags):
            return None
        if tags[ref] not in SURFACES:
            return None
        for ring in face:
            if len(set(ring)) != len(ring) or len(ring) < 3 or min(ring) < 0 or max(ring) >= size:
                return None
            for edge in zip(ring, ring[1:] + ring[:1], strict=True):
                if edge in edges:
                    return None
                edges.add(edge)
        faces.append((SURFACES.index(tags[ref]), face))
    if not {0, 1, 2}.issubset(tag for tag, _ in faces):
        return None
    if not all((b, a) in edges for a, b in edges):
        return None
    return faces


def block(data):
    if (data["type"] != "CityJSON"
            or not data["metadata"]["referenceSystem"].endswith("/EPSG/0/7415")):
        raise ValueError("Expected 3DBAG RD coordinates and NAP heights")
    points = np.asarray(data["vertices"], dtype=np.float64)
    if "transform" in data:
        t = data["transform"]
        points = points * t["scale"] + t["translate"]
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise ValueError("Invalid city vertices")
    items = data["CityObjects"]
    accepted, errors = {}, []
    rejected = Counter()
    for key, item in sorted(items.items()):
        if item["type"] != "Building":
            continue
        attr = item["attributes"]
        error = attr.get("b3_rmse_lod22")
        if (attr.get("b3_kwaliteitsindicator") is not True
                or attr.get("b3_pw_onvoldoende") is not False
                or attr.get("b3_val3dity_lod22") not in ("[]", [])
                or error is None or not 0 <= error <= 1):
            rejected["quality"] += 1
            continue
        children = item.get("children", [])
        if not children or len(set(children)) != len(children):
            rejected["missing"] += 1
            continue
        shells = [solid(items[p], len(points)) if items[p]["type"] == "BuildingPart"
                  and items[p]["parents"] == [key] else None for p in children]
        if not all(shells):
            rejected["topology"] += 1
            continue
        # Discard an entire building if one of its wings cannot be represented.
        accepted[key] = shells
        errors.append(error)
    return dict(**pack(points, accepted), rmse_m=np.float32(errors)), rejected


def pack(points, accepted):
    buildings, parts, types, indices = [], [], [], []
    part_end, surface_end, ring_end = [0], [0], [0]
    for key, shells in accepted.items():
        buildings.append(key)
        for shell in shells:
            parts.append(len(buildings)-1)
            for tag, face in shell:
                types.append(tag)
                for ring in face:
                    indices.extend(ring)
                    ring_end.append(len(indices))
                surface_end.append(len(ring_end)-1)
            part_end.append(len(types))
    if not buildings:
        raise ValueError("No qualified closed building shells")
    ids, remapped = np.unique(np.asarray(indices), return_inverse=True)
    used = points[ids]
    origin = np.floor(used.mean(axis=0))
    local = (used-origin).astype(np.float32)
    if not np.allclose(local+origin, used, rtol=0, atol=.001):
        raise ValueError("Excessive precision loss in local coordinates")
    return dict(origin_m=origin, vertices_m=local, building=buildings,
                building_of_part=np.int32(parts),
                face_offsets=np.int32(part_end), ring_offsets=np.int32(surface_end),
                vertex_offsets=np.int32(ring_end), index=remapped.ravel().astype(np.int32),
                surface=np.uint8(types), vocabulary=SURFACES)


def bavaria(path):
    """Read Bavarian LoD2 CityGML without inventing 3DBAG quality scores."""
    from defusedxml import ElementTree

    points, accepted, rejected = {}, {}, Counter()
    gml = "{http://www.opengis.net/gml}"
    href = "{http://www.w3.org/1999/xlink}href"

    def shell(node):
        refs = [ref.get(href, "").removeprefix("#") for ref in
                node.findall("./{*}lod2Solid//{*}surfaceMember")]
        if not refs or len(set(refs)) != len(refs):
            return None
        surfaces = {}
        for surface in node.findall("./{*}boundedBy/*"):
            tag = surface.tag.split("}")[-1]
            if tag not in SURFACES:
                return None
            for polygon in surface.findall(".//{*}Polygon"):
                face = []
                for sequence in polygon.findall(".//{*}posList"):
                    xyz = np.array(sequence.text.split(), dtype=float).reshape(-1, 3)
                    if (len(xyz) < 4 or not np.isfinite(xyz).all()
                            or not np.array_equal(xyz[0], xyz[-1])):
                        return None
                    face.append([points.setdefault(tuple(p), len(points)) for p in xyz[:-1]])
                name = polygon.get(gml+"id")
                if not name or name in surfaces:
                    return None
                surfaces[name] = face, SURFACES.index(tag)
        if set(refs) != set(surfaces):
            return None
        faces, tags = zip(*(surfaces[i] for i in refs), strict=True)
        return closed(faces, tags, SURFACES, len(points))

    projected = False
    for _, element in ElementTree.iterparse(path, events=("end",)):
        if element.tag == gml+"Envelope":
            projected = "ETRS89_UTM32" in element.get("srsName", "")
        if element.tag.endswith("}Building"):
            key = element.get(gml+"id")
            if not projected or not key or key in accepted:
                raise ValueError("Unexpected projection or building ID")
            parts = element.findall("./{*}consistsOfBuildingPart/{*}BuildingPart")
            shells = [shell(p) for p in parts or [element]]
            if all(shells):
                accepted[key] = shells
            else:
                rejected["topology"] += 1
            element.clear()
    return dict(**pack(np.asarray(list(points)), accepted), epsg=25832), rejected


def roof(rings, ground):
    """Evaluate a roof plane at metre cell centres. Interior rings remain empty."""
    import shapely

    outer = rings[0]
    normal = np.cross(outer-outer[0], np.roll(outer, -1, axis=0)-outer[0]).sum(0)
    if abs(normal[2]) < 1e-7:
        return None
    gradient = -normal[:2]/normal[2]
    polygon = shapely.Polygon(outer[:, :2], [hole[:, :2] for hole in rings[1:]])
    if not polygon.is_valid:
        return None
    lo = np.floor(outer[:, :2].min(0)).astype(int)
    hi = np.ceil(outer[:, :2].max(0)).astype(int)
    if np.prod(hi-lo) > 4_000_000:
        raise ValueError("Unexpected roof area")
    y, x = np.mgrid[lo[1]:hi[1], lo[0]:hi[0]]
    valid = shapely.intersects_xy(polygon, x+.5, y+.5)
    xy = np.column_stack((x[valid], y[valid]))
    z = outer[0, 2]+(xy+.5-outer[0, :2]) @ gradient
    z = np.clip(z, outer[:, 2].min(), outer[:, 2].max())-ground
    return xy, z, np.degrees(np.arctan(np.linalg.norm(gradient)))


def tiles(path):
    """Sparse roof supervision. Each patch is 128 m square in its source metric CRS."""
    target = path.parent / "tiles" / path.name
    with path.open("rb") as fp:
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    if target.exists():
        with np.load(target, allow_pickle=False) as old:
            if old["source"] != digest:
                raise ValueError("Changed city block")
        return
    with np.load(path, allow_pickle=False) as data:
        xyz = data["vertices_m"].astype(float) + data["origin_m"]
        ids = data["index"]
        parts = data["building_of_part"]
        face, ring, vertex = (data[key+"_offsets"] for key in ("face", "ring", "vertex"))
        ground = np.minimum.reduceat(xyz[ids, 2], vertex[ring[face[:-1]]])
        surfaces = np.flatnonzero(data["surface"] == SURFACES.index("RoofSurface"))
    cells = []
    for i, part in zip(surfaces, np.searchsorted(face, surfaces, side="right")-1, strict=True):
        poly = [xyz[ids[vertex[j]:vertex[j+1]]] for j in range(ring[i], ring[i+1])]
        result = roof(poly, ground[part])
        if result is None:
            continue
        xy, h, tilt = result
        if len(h):
            cells.append(np.column_stack((xy, h, np.full(len(h), tilt),
                                          np.full(len(h), parts[part]))))
    grid = np.concatenate(cells)
    grid = grid[np.isfinite(grid).all(1) & (grid[:, 2] > .01)]
    xy = grid[:, :2].astype(int)
    # Highest surface wins where roof planes overlap. A cell is never repeated.
    order = np.lexsort((-grid[:, 2], xy[:, 0], xy[:, 1], xy[:, 0]//128, xy[:, 1]//128))
    rows = order[np.r_[True, np.any(np.diff(xy[order], axis=0), axis=1)]]
    base = xy[rows]//128
    starts = np.flatnonzero(np.r_[True, np.any(np.diff(base, axis=0), axis=1)])
    target.parent.mkdir(exist_ok=True)
    tmp = target.with_suffix(".building")
    with tmp.open("xb") as fp:
        np.savez_compressed(fp, origin_xy=np.int32(base[starts]*128), source=digest,
                            offsets=np.r_[starts, len(rows)], xy=np.uint8(xy[rows] % 128),
                            height_m=np.float32(grid[rows, 2]), slope_deg=np.uint8(
                                grid[rows, 3].round()), building=np.int32(grid[rows, 4]))
    tmp.rename(target)
    print(path.stem, len(starts), "patches", len(rows), "roof samples", flush=True)


def patches(path):
    """North-up roof mask, height (m) and inclination (degrees)."""
    with np.load(path, allow_pickle=False) as d:
        offsets, xy, height, slope = (d[k] for k in ("offsets", "xy", "height_m", "slope_deg"))
        for i, origin in enumerate(d["origin_xy"]):
            sl = slice(offsets[i], offsets[i+1])
            x, y = xy[sl].T
            out = np.zeros((3, 128, 128), np.float32)
            out[:, 127-y, x] = np.stack((np.ones_like(height[sl]), height[sl], slope[sl]))
            yield origin, out


def blocks(path):
    """Add street centerlines, public squares and waterways in the same RD grid.

    Use NaN (not zero) for cities without mapped context. Lines indicate
    observations, not driveable widths, free space or grade at crossings.
    """
    context = path.parent.parent / "layout" / path.name
    layers = origins = None
    if context.is_file():
        with (np.load(context, allow_pickle=False) as data,
              np.load(path, allow_pickle=False) as roof):
            if (data["buildings"] != roof["source"]
                    or not np.array_equal(data["origin_xy"], roof["origin_xy"])):
                raise ValueError("Street and roof grids disagree")
            origins, layers = data["origin_xy"], data["layers"]
            if layers.shape != (len(origins), 3, 128, 128):
                raise ValueError("Invalid layout grid")
    for i, (origin, roof) in enumerate(patches(path)):
        extra = np.full_like(roof, np.nan) if layers is None else layers[i]
        yield origin, np.concatenate((roof, extra))


def layout(folder, network):
    """Project street context onto measured 3DBAG blocks without duplicating roof data."""
    from PIL import Image, ImageDraw

    with np.load(network, allow_pickle=False) as graph:
        if int(graph["epsg"]) != 28992:
            raise ValueError("Street geometry must use RD New")
        xy = graph["xy_m"].astype(float)+graph["origin_m"]
        offsets, indices, tags = graph["offsets"], graph["index"], graph["kind"]
        digest = str(graph["source"])
    ids = np.flatnonzero(np.char.startswith(tags, "highway/")
                         | np.char.startswith(tags, "waterway/") | (tags == "place/square"))
    coords = xy[indices]
    lo = np.minimum.reduceat(coords, offsets[:-1], axis=0)[ids]
    hi = np.maximum.reduceat(coords, offsets[:-1], axis=0)[ids]
    output = folder / "layout"
    output.mkdir(exist_ok=True)
    for city in ("almere", "dronten", "ens", "lelystad"):
        with np.load(folder/"tiles"/(city+".npz"), allow_pickle=False) as roof:
            origins, buildings = roof["origin_xy"], str(roof["source"])
        target = output / (city+".npz")
        if target.exists():
            with np.load(target, allow_pickle=False) as saved:
                if (buildings != saved["buildings"] or digest != saved["streets"]
                        or not np.array_equal(origins, saved["origin_xy"])):
                    raise ValueError("Changed city layout sources")
            continue
        nearby = np.flatnonzero(((hi >= origins.min(0)) & (lo < origins.max(0)+128)).all(1))
        layers = np.empty((len(origins), 3, 128, 128), np.uint8)
        for index, origin in enumerate(origins):
            images = [Image.new("L", (128, 128)) for _ in range(3)]
            draw = [ImageDraw.Draw(img) for img in images]
            hit = ((hi[nearby] >= origin) & (lo[nearby] < origin+128)).all(1)
            for i in ids[nearby[hit]]:
                points = np.floor(coords[offsets[i]:offsets[i+1]] - origin).astype(int)
                points[:, 1] = 127-points[:, 1]
                pixels = points.ravel().tolist()
                if tags[i] == "place/square":
                    draw[1].polygon(pixels, fill=1)
                else:
                    draw[2 if tags[i].startswith("waterway/") else 0].line(pixels, fill=1)
            layers[index] = np.stack([np.asarray(im) for im in images])
        if not layers[:, 0].any():
            raise ValueError("No street overlap")
        tmp = target.with_suffix(".building")
        with tmp.open("xb") as fp:
            np.savez_compressed(fp, origin_xy=origins, layers=layers, buildings=buildings,
                                streets=digest, epsg=28992)
        tmp.rename(target)
        print(city, len(layers), layers.sum((0, 2, 3)).tolist(), flush=True)


def streets(folder):
    """Preserve street intersections by node ID, including grade-separated crossings."""
    import osmium
    from pyproj import Transformer

    class Map(osmium.SimpleHandler):
        def __init__(self):
            super().__init__()
            self.nodes = {}
            self.ways = []
            self.paths = []
            self.offsets = [0]
            self.kinds = []
            self.level = []

        def way(self, way):
            kind = next((t for t in ("highway", "building", "waterway", "landuse", "leisure")
                         if t in way.tags), None)
            if way.tags.get("place") == "square" and way.is_closed():
                kind = "place"
            if not kind or len(way.nodes) < 2 or any(not p.location.valid() for p in way.nodes):
                return
            if kind == "building" and not way.is_closed():
                return
            self.kinds.append(kind + "/" + way.tags[kind])
            self.level.append(way.tags.get("layer", "0"))
            self.ways.append(way.id)
            for p in way.nodes:
                if p.ref not in self.nodes:
                    self.nodes[p.ref] = (len(self.nodes), p.lon, p.lat)
                self.paths.append(self.nodes[p.ref][0])
            self.offsets.append(len(self.paths))

    for name, info in json.loads((folder / "sources.json").read_bytes()).items():
        if not name.isalpha():
            raise ValueError("Unexpected region")
        path = folder / (name + ".osm.pbf")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != info["sha256"]:
                raise ValueError("Changed street extract")
        dest = folder / (name + ".npz")
        if not dest.exists():
            data = Map()
            data.apply_file(str(path), locations=True)
            _, lon, lat = np.array(list(data.nodes.values())).T
            epsg = 28992 if name == "flevoland" else 32601 + int((lon.mean()+180)//6)
            project = Transformer.from_crs(4326, epsg, always_xy=True)
            xy = np.column_stack(project.transform(lon, lat))
            if not np.isfinite(xy).all() or min(lat) <= 0:
                raise ValueError("Expected a northern metric projection")
            origin = np.floor(xy.mean(axis=0))
            tmp = dest.with_suffix(".building")
            with tmp.open("xb") as fp:
                np.savez_compressed(fp, epsg=epsg, origin_m=origin, xy_m=np.float32(xy-origin),
                                    node_id=list(data.nodes), way_id=data.ways, kind=data.kinds,
                                    layer=data.level, offsets=np.int32(data.offsets),
                                    index=np.int32(data.paths), source=info["sha256"])
            tmp.rename(dest)
        with np.load(dest, allow_pickle=False) as d:
            if (d["source"] != info["sha256"] or d["offsets"][-1] != len(d["index"])
                    or len(d["xy_m"]) != len(d["node_id"])
                    or d["index"].max() >= len(d["node_id"])):
                raise ValueError("Invalid street topology")
            print(name, Counter(tag.split("/")[0] for tag in d["kind"]), flush=True)


def prepare(folder, *, raster=False):
    sources = json.loads((folder / "sources.json").read_bytes())
    seen, totals = set(), Counter()
    for name, info in sorted(sources.items()):
        if not name.isalpha():
            raise ValueError("Expected a city name")
        german = info.get("epsg") == 25832
        raw = folder / (name + (".gml" if german else ".json.gz"))
        dest = folder / (name + ".npz")
        with raw.open("rb") as fp:
            digest = hashlib.file_digest(fp, "sha256").hexdigest()
        if info["sha256"] != digest:
            raise ValueError(f"Changed input for {name}")
        if not dest.exists():
            if german:
                batch, rejected = bavaria(raw)
            else:
                with gzip.open(raw, "rb") as fp:
                    batch, rejected = block(json.load(fp))
            temp = dest.with_suffix(".building")
            with temp.open("xb") as fp:
                np.savez_compressed(fp, **batch, source=digest, test=name in HOLDOUT,
                                    rejected=json.dumps(rejected))
            with np.load(temp, allow_pickle=False) as check:
                if any(not np.array_equal(check[k], v) for k, v in batch.items()):
                    raise ValueError("Changed city geometry during export")
            temp.rename(dest)
        with np.load(dest, allow_pickle=False) as view:
            if view["source"] != digest or bool(view["test"]) != (name in HOLDOUT):
                raise ValueError("Stale city data")
            ids = set(view["building"])
            if seen & ids:
                raise ValueError("Duplicate building in different city blocks")
            seen.update(ids)
            totals["test" if name in HOLDOUT else "train"] += len(ids)
            totals["faces"] += len(view["surface"])
            totals.update(json.loads(view["rejected"].item()))
        if raster:
            tiles(dest)
    print(len(sources), "cities", dict(totals))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--tiles", action="store_true", help="Prepare world learning patches")
    parser.add_argument("--streets", action="store_true", help="Index the OSM street extracts")
    parser.add_argument("--layout", type=Path, help="Combine an RD street graph with roof tiles")
    args = parser.parse_args()
    if args.layout:
        layout(args.folder, args.layout)
    elif args.streets:
        streets(args.folder)
    else:
        prepare(args.folder, raster=args.tiles)
