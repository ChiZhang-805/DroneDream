"""Local ENU-like metre grid from OSM WGS84 nodes, with multipolygon holes."""

import os

from haining_paths import STUDY

os.environ.update(OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="")
import xml.etree.ElementTree as ET

import numpy as np
from pyproj import CRS, Transformer
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

HERE = STUDY
CACHE = HERE.parents[2] / "Caches/maps/campus/haining"
OUT = HERE / "gazebo/campus"


def load():
    root = ET.parse(CACHE / "campus-streets.osm").getroot()
    def tags(e):
        return {t.get("k"): t.get("v") for t in e.findall("tag")}
    ll = {e.get("id"): (float(e.get("lon")), float(e.get("lat"))) for e in root.findall("node")}
    ways = {
        w.get("id"): (tags(w), [n.get("ref") for n in w.findall("nd")]) for w in root.findall("way")
    }
    _, ids = next(v for v in ways.values() if v[0].get("name") == "钟楼")
    lon, lat = np.mean([ll[i] for i in ids[:-1]], axis=0)
    crs = CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m")
    project = Transformer.from_crs(4326, crs, always_xy=True)
    points = {k: project.transform(*v) for k, v in ll.items()}
    lines = {
        k: LineString([points[i] for i in ids]) for k, (_, ids) in ways.items() if len(ids) > 1
    }
    areas = {}
    member_ids = set()
    for rel in root.findall("relation"):
        t = tags(rel)
        if t.get("type") != "multipolygon":
            continue
        members = [
            (m.get("ref"), m.get("role"))
            for m in rel.findall("member")
            if m.get("type") == "way" and m.get("ref") in lines
        ]
        outer = [lines[i] for i, role in members if role in ("outer", "")]
        inside = [lines[i] for i, role in members if role == "inner"]
        area = unary_union(list(polygonize(outer)))
        if area.is_empty:
            continue
        area = area.difference(unary_union(list(polygonize(inside))))
        for i, role in members:
            if role == "outer":
                for key, value in ways[i][0].items():
                    t.setdefault(key, value)
        if "building" in t or "natural" in t or "landuse" in t:
            areas["r" + rel.get("id")] = (t, area)
            member_ids.update(i for i, _ in members)
    for i, (t, ids) in ways.items():
        if i in member_ids or len(ids) < 4 or ids[0] != ids[-1]:
            continue
        poly = Polygon(lines[i].coords)
        if not poly.is_valid:
            poly = poly.buffer(0)
        areas[i] = (t, poly)
    campus = Polygon(lines["549787945"].coords)
    return campus, areas, {i: (ways[i][0], line) for i, line in lines.items()}, (lon, lat)


if __name__ == "__main__":
    campus, areas, _, _ = load()
    print(campus.bounds, campus.area)
    for i, (t, p) in areas.items():
        if campus.covers(p.representative_point()) and (
            "building" in t or "natural" in t or t.get("leisure") == "track"
        ):
            print(
                i,
                t.get("name", ""),
                t.get("building", t.get("natural", "")),
                int(p.centroid.x),
                int(p.centroid.y),
                int(p.area),
                t.get("height", ""),
                t.get("building:levels", ""),
            )
