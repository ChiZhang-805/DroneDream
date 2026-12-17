"""Register OSM landmarks in the frame of each measured Gazebo campus surface."""

import hashlib
import json
from xml.etree import ElementTree as ET

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

# Names in the campus maps supplied by their institutions. OSM IDs keep a bus
# stop, a building and a street with the same display name distinct.
NAMES = {
    "haining": {
        "way-549895317": ["图书馆", "海宁校区图书馆", "International Campus Library"],
        "way-549895309": ["钟楼", "校园钟楼", "Bell Tower", "Clock Tower"],
        "way-549895307": ["北教学楼B", "北教学楼B座", "北教学楼B幢", "North Teaching Building B"],
        "way-549895308": ["北教学楼A", "北教学楼A座", "北教学楼A幢", "North Teaching Building A"],
        "way-549926223": ["学术大讲堂", "大讲堂", "Auditorium"],
        "way-549926224": ["西讲堂", "Lecture Theatre West"],
        "way-549926225": ["东讲堂", "Lecture Theatre East"],
        "relation-7852206": ["求真湖", "Qiuzhen Lake"],
        "way-550040537": ["启尔桥", "Qi'er Bridge"],
        "way-549895290": ["学生服务中心", "Student Center", "食堂", "校园食堂"],
        "way-549926227": ["多功能厅", "Multimedia Hall"],
        "way-549926236": ["南门", "校区南门", "South Gate"],
        "way-549895315": ["商业街", "Commercial Street"],
        "way-549895316": ["商业街", "Commercial Street"],
    },
    "delft-aula-library": {
        "way-44383989": ["Aula Congress Centre", "Aula Congrescentrum", "Aula", "大会堂", "大礼堂"],
        "node-3064383215": ["Faculty Club", "教工俱乐部", "教职工俱乐部"],
        "relation-6737536": ["TU Delft Library", "代尔夫特理工大学图书馆", "图书馆"],
        "way-405302450": ["Prometheusplein", "Prometheus Square", "普罗米修斯广场"],
    },
    "uiuc-engineering": {
        "way-137624122": ["Engineering Hall", "工程馆"],
        "way-137624140": [
            "Grainger Engineering Library",
            "Grainger Library",
            "工程图书馆",
            "格兰杰工程图书馆",
            "Grainger 图书馆",
        ],
        "way-138183426": [
            "John Bardeen Engineering Quadrangle",
            "Bardeen Quad",
            "Engineering Quad",
            "巴丁广场",
            "工程四方院",
        ],
        "way-52158204": [
            "Mechanical Engineering Lab",
            "Mechanical Engineering Laboratory",
            "机械工程实验楼",
        ],
        "way-137624127": ["Talbot Laboratory", "Talbot Lab", "塔尔博特实验楼"],
    },
    "tum-downtown": {
        "way-10053349": ["Hauptgebäude", "Main Building", "主楼"],
        "way-50299848": ["Audimax", "Auditorium Maximum", "大礼堂", "大讲堂"],
        "node-1237345504": [
            "TUM Universitätsbibliothek (Stammgelände)",
            "Stammgelände Library",
            "主校区图书馆",
            "图书馆",
        ],
        "way-61408162": ["Theresianum", "特蕾西安楼"],
    },
}


def reference(key, source):
    scale = 1.0
    if key == "haining":
        data = json.loads((source / "geometry.json").read_bytes())
        lon, lat = data["origin_lon_lat"]
        crs = f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m"
        origin = (0.0, 0.0)
    elif key == "delft-aula-library":
        w, s, e, n = json.loads((source / "survey.json").read_bytes())["bbox_rd_m"]
        crs, origin = 28992, ((w + e) / 2, (s + n) / 2)
    elif key == "uiuc-engineering":
        data = json.loads((source / "source.json").read_bytes())
        crs, origin = 6455, data["origin_source_units"][:2]
        scale = data["source_unit_to_metre"][0]
    else:
        crs, origin = 32632, np.loadtxt(next(source.glob("*_offset.xyz")))[:2]
    return Transformer.from_crs(4326, crs, always_xy=True), origin, scale


def read_places(key, source, osm, bounds):
    root = ET.parse(osm).getroot()
    nodes = root.findall("node")
    transformer, origin, scale = reference(key, source)
    x, y = transformer.transform(
        [float(n.get("lon")) for n in nodes], [float(n.get("lat")) for n in nodes]
    )
    coordinates = dict(
        zip(
            (n.get("id") for n in nodes),
            zip(
                (np.asarray(x) - origin[0]) * scale,
                (np.asarray(y) - origin[1]) * scale,
                strict=True,
            ),
            strict=True,
        )
    )
    lines = {}
    for way in root.findall("way"):
        points = [coordinates.get(nd.get("ref")) for nd in way.findall("nd")]
        if len(points) >= 2 and None not in points:
            lines[way.get("id")] = LineString(points)
    extent = box(*bounds)
    if key == "haining":
        extent = extent.intersection(Polygon(lines["549787945"]))
    landmarks, obstacles = {}, []
    for item in root:
        tags = {t.get("k"): t.get("v") for t in item.findall("tag")}
        identity = f"{item.tag}-{item.get('id')}"
        curated = NAMES[key].get(identity, [])
        building = tags.get("building") not in {None, "no"} or tags.get("building:part") not in {
            None,
            "no",
        }
        water = (
            tags.get("natural") in {"water", "wood", "tree_row"} or tags.get("landuse") == "forest"
        )
        interesting = any(
            k in tags
            for k in (
                "building",
                "leisure",
                "amenity",
                "place",
                "tourism",
                "historic",
                "shop",
                "man_made",
                "landuse",
                "natural",
                "bridge",
            )
        )
        if not (building or water or curated or (interesting and tags.get("name"))):
            continue
        if item.tag == "node":
            shape = Point(coordinates[item.get("id")])
        elif item.tag == "way" and item.get("id") in lines:
            line = lines[item.get("id")]
            shape = Polygon(line).buffer(0) if line.is_ring else line
        elif item.tag == "relation":
            members = [
                (m.get("role"), lines.get(m.get("ref")))
                for m in item.findall("member")
                if m.get("type") == "way" and m.get("role") in {"outer", "inner", "outline"}
            ]
            if not members or any(line is None for _, line in members):
                continue
            shell = unary_union(
                list(polygonize([line for role, line in members if role != "inner"]))
            )
            holes = unary_union(
                list(polygonize([line for role, line in members if role == "inner"]))
            )
            shape = shell.difference(holes)
        else:
            continue
        if shape.is_empty or not shape.intersects(extent):
            continue
        if (water or building) and shape.area > 0:
            obstacles.append(shape)
        anchor = (
            shape.interpolate(0.5, normalized=True)
            if shape.geom_type == "LineString"
            else shape.representative_point()
        )
        names = list(curated)
        for field in ("name", "name:en", "name:zh", "short_name", "alt_name", "official_name"):
            value = tags.get(field, "")
            if key == "haining" and field == "name:en" and tags.get("name") == "2号书院":
                value = "Residential College No. 2"
            names.extend(part.strip() for part in value.split(";") if part.strip())
        names = list(dict.fromkeys(names))[:20]
        if not names or not extent.covers(anchor):
            continue
        position = [round(anchor.x, 3), round(anchor.y, 3)]
        landmarks[identity] = (
            dict(
                entity_id=identity,
                name=names[0],
                aliases=names[1:],
                semantic="landmark",
                position_m=position,
                source_pointer=f"/roads/facility_anchors/{identity}",
                source_url=f"https://www.openstreetmap.org/{item.tag}/{item.get('id')}",
            ),
            shape,
        )
    missing = set(NAMES[key]) - set(landmarks)
    if missing:
        raise ValueError(f"Named campus landmarks outside the source or extent: {sorted(missing)}")
    return landmarks, unary_union(obstacles), extent, hashlib.sha256(osm.read_bytes()).hexdigest()
