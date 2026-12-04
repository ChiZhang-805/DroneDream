"""Construct the entire Haining outdoor visual study from mapped outlines and photographs."""

import json
import math
import xml.etree.ElementTree as E

import cv2
import mapbox_earcut
import numpy as np
from campus_geometry import CACHE, HERE, OUT, load
from pack_gazebo import export
from PIL import Image
from pyproj import CRS, Transformer
from scipy.ndimage import gaussian_filter, maximum_filter
from shapely import contains_xy
from shapely.geometry import Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

OUT.mkdir(parents=True, exist_ok=True)
campus, areas, lines, origin = load()
ortho = json.loads((CACHE / "campus-aerial.json").read_text())
geo = CRS.from_proj4(f"+proj=aeqd +lat_0={origin[1]} +lon_0={origin[0]} +datum=WGS84 +units=m")
merc = Transformer.from_crs(geo, 3857, always_xy=True)


def image_xy(xy):
    xy = np.asarray(xy)
    x, y = merc.transform(xy[..., 0], xy[..., 1])
    return np.stack(
        [
            (x - ortho["west"]) / ortho["projected_m_per_pixel"],
            (ortho["north"] - y) / ortho["projected_m_per_pixel"],
        ],
        axis=-1,
    )


atlas = Image.new("RGB", (4096, 4096))
atlas.paste(Image.open(CACHE / "campus-aerial.jpg"), (0, 0))
tour = "tour-captures/campus/verified/"


def warp(file, quad, w, h):
    im = np.array(Image.open(CACHE / file).convert("RGB"))
    matrix = cv2.getPerspectiveTransform(
        np.float32(quad), np.float32([[0, h - 1], [w - 1, h - 1], [w - 1, 0], [0, 0]])
    )
    return Image.fromarray(
        cv2.warpPerspective(
            im, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
        )
    )


materials = {}
material_sources = {}
material_sizes = {}
# The aerial mosaic occupies the upper left. Use both remaining strips for
# photographs so the source pixels of a facade survive the atlas packing.
free = [(0, 3072, 4096, 1024), (3072, 0, 1024, 3072)]


def add(name, img, src):
    w, h = img.size
    pad = 3
    width, height = w + 2 * pad, h + 2 * pad
    fits = [r for r in free if r[2] >= width and r[3] >= height]
    if not fits:
        raise ValueError(f"No atlas space for {name}: {w} x {h}")
    rect = min(fits, key=lambda r: (min(r[2] - width, r[3] - height), r[2] * r[3]))
    x, y, rw, rh = rect
    # Keep all maximal empty rectangles. Overlaps between empty rectangles
    # are fine; every placement subtracts its footprint from all of them.
    remainder = []
    for ox, oy, ow, oh in free:
        if ox >= x + width or oy >= y + height or ox + ow <= x or oy + oh <= y:
            remainder.append((ox, oy, ow, oh))
            continue
        if ox < x:
            remainder.append((ox, oy, x - ox, oh))
        if oy < y:
            remainder.append((ox, oy, ow, y - oy))
        if ox + ow > x + width:
            remainder.append((x + width, oy, ox + ow - x - width, oh))
        if oy + oh > y + height:
            remainder.append((ox, y + height, ow, oy + oh - y - height))
    free[:] = [
        r
        for r in set(remainder)
        if not any(
            r != s
            and s[0] <= r[0]
            and s[1] <= r[1]
            and r[0] + r[2] <= s[0] + s[2]
            and r[1] + r[3] <= s[1] + s[3]
            for s in remainder
        )
    ]
    padded = cv2.copyMakeBorder(np.asarray(img), pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    atlas.paste(Image.fromarray(padded), (x, y))
    x += pad
    y += pad
    materials[name] = np.array(
        [
            [x + 0.5, y + h - 0.5],
            [x + w - 0.5, y + h - 0.5],
            [x + w - 0.5, y + 0.5],
            [x + 0.5, y + 0.5],
        ]
    )
    material_sources[name] = src
    material_sizes[name] = [w, h]


def photo(name, src, quad, w, h):
    q = np.asarray(quad, float)
    edges = np.linalg.norm(q - np.roll(q, -1, axis=0), axis=1)
    w = max(w, round(max(edges[0], edges[2])))
    h = max(h, round(max(edges[1], edges[3])))
    add(name, warp(src, quad, w, h), src)


# Quadrilaterals run from the photographed lower left around the real facade.
library = "official/3bbeb3c9-f524-4140-b90f-2c9c7b2a537c.jpg"
photo(
    "library",
    library,
    np.array([(149, 324), (431, 324), (430, 168), (149, 168)]) * (1800 / 585),
    800,
    450,
)
photo(
    "brick",
    tour + "153/03.jpg",
    np.array([(120, 165), (281, 179), (280, -1), (120, 47)]) * 3,
    300,
    305,
)
photo(
    "shops",
    tour + "160/02.jpg",
    np.array([(89, 155), (215, 151), (215, 70), (89, 67)]) * 3,
    340,
    190,
)
photo(
    "canteen",
    tour + "148/05.jpg",
    np.array([(115, 147), (259, 151), (259, 89), (115, 110)]) * 3,
    480,
    188,
)
photo(
    "residence",
    tour + "137/01.jpg",
    np.array([(103, 150), (168, 145), (168, 73), (103, 77)]) * 3,
    220,
    270,
)
photo("stone", tour + "147/06.jpg", [(679, 389), (722, 389), (722, 249), (679, 249)], 90, 280)
# Tower clock walls are assembled in elevation bands. Source 160 faces west
# from the commercial street. Its broad plane is the east elevation.
photo("east-base", tour + "160/03.jpg", [(708, 399), (797, 399), (811, 89), (719, 87)], 170, 365)
photo("south-base", tour + "160/03.jpg", [(634, 392), (707, 399), (718, 86), (639, 103)], 165, 365)
photo(
    "east-upper",
    "commons/high-street.jpg",
    np.array([(300, 260), (379, 264), (376, 119), (299, 106)]) * 4,
    222,
    360,
)
photo(
    "south-upper", tour + "153/06.jpg", [(453, 379), (510, 376), (510, 297), (453, 309)], 155, 315
)
photo(
    "north-upper",
    "commons/library-north.jpg",
    np.array([(484, 297), (556, 294), (549, 245), (485, 249)]) * (4032 / 806),
    190,
    150,
)
photo(
    "north-clock",
    "commons/library-north.jpg",
    np.array([(490, 410), (563, 408), (557, 298), (485, 301)]) * (4032 / 806),
    170,
    220,
)
photo("west-wall", tour + "147/06.jpg", [(631, 390), (670, 393), (673, 137), (633, 164)], 148, 394)
photo("west-upper", tour + "147/06.jpg", [(674, 137), (731, 151), (727, 105), (674, 93)], 155, 110)
# Canteen photograph leaves the right-hand jamb and the upper arcade clear.
photo(
    "canteen-belfry",
    tour + "148/04.jpg",
    [(783, 293), (831, 285), (829, 259), (786, 269)],
    145,
    100,
)
photo(
    "spire",
    tour + "library-and-lake.jpg",
    [(777, 240), (791, 242), (782, 188), (780, 190)],
    64,
    104,
)
photo(
    "leaves",
    tour + "library-and-lake.jpg",
    [(287, 575), (338, 573), (338, 545), (287, 545)],
    80,
    60,
)
photo(
    "gable",
    library,
    np.array([(258, 170), (332, 170), (332, 126), (258, 126)]) * (1800 / 585),
    145,
    78,
)
photo(
    "bridge-side",
    "official/DSC_6710.jpg",
    np.array([(0.318, 0.552), (0.350, 0.552), (0.350, 0.505), (0.318, 0.505)])
    * Image.open(CACHE / "official/DSC_6710.jpg").size,
    95,
    74,
)
add("cream", Image.new("RGB", (8, 8), (191, 177, 144)), "approximate architectural trim")


# Dedicated exteriors for buildings away from the lake. These are samples of
# each named building, not separate observations of all four of its elevations.
def elevation(name, file, corners):
    w, h = Image.open(CACHE / file).size
    photo(name, file, np.array(corners) * [w / 320, h / 240], 225, 176)


elevation("ZJE", tour + "024/03.jpg", [(86, 194), (245, 192), (246, 63), (86, 70)])
elevation("ZJUI", tour + "042/01.jpg", [(99, 180), (227, 180), (220, 3), (106, 3)])
elevation("business", tour + "053/01.jpg", [(55, 178), (265, 179), (256, 66), (67, 71)])
elevation("administration", tour + "109/01.jpg", [(72, 184), (242, 184), (236, 72), (68, 73)])
elevation("north_teaching", tour + "095/01.jpg", [(195, 147), (258, 147), (259, 54), (198, 55)])
elevation(
    "residential_college", tour + "130/04.jpg", [(23, 231), (166, 225), (166, 162), (24, 165)]
)
elevation("sports", tour + "184/06.jpg", [(14, 187), (265, 188), (259, 2), (22, 2)])
elevation("exchange", tour + "179/06.jpg", [(70, 169), (281, 169), (274, 78), (75, 82)])
elevation(
    "arts_science",
    "tour-captures/outdoor/arts-science/11.jpg",
    [(34, 211), (244, 211), (219, 83), (55, 55)],
)
elevation(
    "faculty_apartments",
    "tour-captures/outdoor/faculty-street/14.jpg",
    [(8, 172), (48, 161), (58, 62), (22, 38)],
)
named_material = {
    "550494425": "ZJE",
    "550494428": "ZJUI",
    "r7869571": "business",
    "r7869570": "administration",
    "549895308": "north_teaching",
    "549895307": "north_teaching",
    "r7852892": "residential_college",
    "549895323": "sports",
    "549895324": "sports",
    "549926248": "exchange",
    "549926249": "exchange",
    "r7852895": "arts_science",
    "550212032": "faculty_apartments",
}

vs = []
uvs = []
faces = []
groups = []
current = ""


def geom(points, tex, tri):
    start = len(vs)
    vs.extend(points)
    uvs.extend(tex)
    faces.extend(np.asarray(tri) + start + 1)
    groups.extend([current] * len(tri))


def plane(points, mat):
    geom(points, materials[mat], [[0, 1, 2], [0, 2, 3]])


def quad_strip(a, b, low, high, mat, repeat=1):
    a, b = np.array(a), np.array(b)
    for k in range(repeat):
        left = a + (b - a) * k / repeat
        right = a + (b - a) * (k + 1) / repeat
        plane([(*left, low), (*right, low), (*right, high), (*left, high)], mat)


def surface(poly, h):
    poly = orient(poly, 1)
    rings = [np.array(r.coords[:-1]) for r in [poly.exterior, *poly.interiors]]
    xy = np.vstack(rings)
    tri = mapbox_earcut.triangulate_float64(
        xy, np.cumsum([len(r) for r in rings], dtype=np.uint32)
    ).reshape(-1, 3)
    geom(np.c_[xy, np.full(len(xy), h)], image_xy(xy), tri)


def walls(poly, h, mat, pitch):
    for ring in [poly.exterior, *poly.interiors]:
        coords = np.asarray(ring.coords)
        for a, b in zip(coords[:-1], coords[1:], strict=True):
            quad_strip(a, b, 0, h, mat, max(1, round(np.linalg.norm(b - a) / pitch)))


def roof_ring(xy, inside, base, top):
    for a, b, c, d in zip(
        xy, np.roll(xy, -1, axis=0), np.roll(inside, -1, axis=0), inside, strict=True
    ):
        pts = np.array([(*a, base), (*b, base), (*c, top), (*d, top)])
        geom(pts, image_xy(pts[:, :2]), [[0, 1, 2], [0, 2, 3]])


current = "ground"
# Register the aerial-station paving to visible bases on the library and tower.
# A perspective cut of a single photograph does not add a second camera position.

ground_control = np.float32(
    [[-5.72, -5.61], [4.4, -5.61], [-5.72, 4.51], [-47.83, 5.73], [-21.91, 5.33]]
)
photo_control = np.float32([[764, 581], [842, 583], [722, 551], [466, 550], [625, 551]])
H, _ = cv2.findHomography(ground_control, photo_control)
ground_picture = Image.open(CACHE / (tour + "library-and-lake.jpg")).convert("RGB")
patch = ground_picture.crop((290, 547, 1092, 705))
add("plaza", patch, tour + "library-and-lake.jpg")
box_uv = materials["plaza"]
offset = box_uv[3] - [290.5, 547.5]
invert = np.linalg.inv(H)
floor_border = np.float32(
    [
        [310, 703],
        [1090, 703],
        [1090, 568],
        [905, 548],
        [846, 586],
        [765, 586],
        [721, 554],
        [651, 555],
        [437, 578],
        [400, 638],
    ]
)
polygon = Polygon(cv2.perspectiveTransform(floor_border[:, None], invert)[:, 0])
shrubs = [Point(-30, -13).buffer(4.0), Point(-39, -5).buffer(2.7)]
ground_patch = polygon
for shrub in shrubs:
    ground_patch = ground_patch.difference(shrub)
base_ground = box(-790, -795, 557, 583).difference(ground_patch)
for part in getattr(base_ground, "geoms", [base_ground]):
    surface(part, -0.05)
for y in range(math.floor(polygon.bounds[1]), math.ceil(polygon.bounds[3]), 2):
    for x in range(math.floor(polygon.bounds[0]), math.ceil(polygon.bounds[2]), 2):
        tile = ground_patch.intersection(box(x, y, x + 2, y + 2))
        for piece in getattr(tile, "geoms", [tile]):
            if piece.geom_type != "Polygon" or piece.area < 1e-4:
                continue
            xy = np.array(orient(piece, 1).exterior.coords[:-1])
            uv = cv2.perspectiveTransform(xy[:, None], H)[:, 0] + offset
            tri = mapbox_earcut.triangulate_float64(
                xy, np.array([len(xy)], dtype=np.uint32)
            ).reshape(-1, 3)
            current = "plaza"
            geom(np.c_[xy, np.zeros(len(xy))], uv, tri)
counts = {}
buildings = []
for k, (t, p) in areas.items():
    if "building" not in t or not campus.covers(p.representative_point()):
        continue
    current = k
    name = t.get("name", "")
    kind = t["building"]
    buildings.append({"osm": k, "name": name, "height_source": "estimate"})
    if k == "549895309":
        continue
    if "building:levels" in t:
        height = float(t["building:levels"]) * 3.5
        buildings[-1]["height_source"] = "mapped floors; assumed floor height"
    else:
        height = {
            "apartments": 16,
            "residential": 11,
            "hotel": 18,
            "college": 15,
            "university": 15,
            "dormitory": 23,
        }.get(kind, 12)
    mat = "residence" if kind in ("dormitory", "apartments", "residential") else "brick"
    if k in ("549895315", "549895316"):
        height = 7.6
        mat = "shops"
    if k == "549895290":
        mat = "canteen"
    if k == "549926236":
        height = 8
        mat = "cream"
    if k == "549895317":
        height = 13.5
        mat = "library"
    if k == "549926223":
        height = 19
    mat = named_material.get(k, mat)
    buildings[-1].update(eaves_m=height, wall_texture=mat)
    for pp in list(p.geoms) if p.geom_type == "MultiPolygon" else [p]:
        poly = orient(pp.simplify(0.30, preserve_topology=True), 1)
        # Shallow angular changes along a single straight library wall must
        # not repeat the whole photographed front over each OSM vertex.
        if k == "549895317":
            poly = orient(pp.simplify(1.15, preserve_topology=True), 1)
        if k == "549926236":
            # The portico is open on both long sides. Its OSM footprint includes
            # the overhang, which must not become an opaque exterior wall.
            base = np.asarray(poly.minimum_rotated_rectangle.exterior.coords[:-1])
            axis = np.array([1.0, -0.008])
            span_axis = np.array([0.008, 1.0])
            center = np.array(poly.centroid.coords[0])
            stretch = base @ axis
            begin, end = stretch.min() - center @ axis, stretch.max() - center @ axis
            for j in range(7):
                s = begin + (end - begin) * j / 6
                for depth in (-4.5, 4.5):
                    pt = center + s * axis + depth * span_axis
                    from shapely.geometry import Point

                    pillar = Point(*pt).buffer(1.05, quad_segs=4)
                    walls(pillar, height - 0.9, "cream", 12)
            for ring in [poly.exterior]:
                xy = np.array(ring.coords)
                for a, b in zip(xy[:-1], xy[1:], strict=True):
                    quad_strip(a, b, height - 0.9, height, "cream")
            surface(poly, height)
            continue
        walls(poly, height, mat, 26 if mat == "library" else 33 if k in named_material else 16)
        if mat == "residence" and not poly.interiors and poly.area > 100:
            ctr = np.array(poly.centroid.coords)[0]
            xy = np.array(poly.exterior.coords[:-1])
            inner = ctr + 0.56 * (xy - ctr)
            roof_ring(xy, inner, height, height + 2.35)
            from shapely.geometry import Polygon

            surface(Polygon(inner), height + 2.35)
            continue
        if k not in ("549895317", "549926223"):
            surface(poly, height)
            continue
        ctr = np.array(poly.centroid.coords)[0]
        xy = np.array(poly.exterior.coords[:-1])
        if k == "549895317":
            inner = ctr + (xy - ctr) * 0.77
            roof_ring(xy, inner, height, height + 3.7)
            for a, b in zip(xy, np.roll(xy, -1, axis=0), strict=True):
                if np.linalg.norm(b - a) < 12:
                    continue
                mid = (a + b) * 0.5
                v = (b - a) * 0.125
                outward = mid - ctr
                outward /= np.linalg.norm(outward)
                verts = [
                    (*(mid - v + outward * 0.1), height),
                    (*(mid + v + outward * 0.1), height),
                    (*(mid + outward * 0.1), height + 3.5),
                ]
                q = materials["gable"]
                tex = [q[0], q[1], (q[2] + q[3]) * 0.5]
                geom(verts, tex, [[0, 1, 2]])
            from shapely.geometry import Polygon

            surface(Polygon(inner), height + 3.7)
            theta = np.linspace(0, 2 * np.pi, 49)[:-1]
            unit = np.c_[np.cos(theta), np.sin(theta)]
            for j in range(9):
                a = j * np.pi / 18
                b = (j + 1) * np.pi / 18
                roof_ring(
                    ctr + unit * 11.8 * np.cos(a),
                    ctr + unit * 11.8 * np.cos(b),
                    height + 3.7 + 4.2 * np.sin(a),
                    height + 3.7 + 4.2 * np.sin(b),
                )
        else:
            inner = ctr + (xy - ctr) * 0.78
            roof_ring(xy, inner, height, height + 2.3)
            from shapely.geometry import Polygon

            surface(Polygon(inner), height + 2.3)

current = "tower"
tower = areas["549895309"][1]
cx, cy = tower.centroid.coords[0]
zscale = 57 / 5.633459699843461
corners = np.array([[-5.06, -5.06], [5.06, -5.06], [5.06, 5.06], [-5.06, 5.06]]) + [cx, cy]


def band(i, a, b, texture):
    quad_strip(corners[i], corners[(i + 1) % 4], a, b, texture)


belt = 3.408 * zscale
eave = 4.046 * zscale
for i in range(4):
    # East and south carry the commercial-street view. An unobserved
    # lower north wall uses neutral stone and remains explicitly marked.
    if i == 0:
        band(i, 0, 2.30 * zscale, "south-base")
        band(i, 2.30 * zscale, belt, "south-upper")
        band(i, belt, eave, "canteen-belfry")
    elif i == 1:
        band(i, 0, 2.30 * zscale, "east-base")
        band(i, 2.30 * zscale, eave, "east-upper")
    elif i == 2:
        band(i, 0, 2.30 * zscale, "cream")
        band(i, 2.30 * zscale, belt, "north-clock")
        band(i, belt, eave, "north-upper")
    else:
        band(i, 0, belt, "west-wall")
        band(i, belt, eave, "west-upper")
    a, b = corners[i], corners[(i + 1) % 4]
    mid = (a + b) / 2
    geom(
        [(*a, eave), (*b, eave), (*mid, 4.419 * zscale)], materials["cream"][[0, 1, 2]], [[0, 1, 2]]
    )
    inset_a = np.array([cx, cy]) + 0.78 * (a - [cx, cy])
    inset_b = np.array([cx, cy]) + 0.78 * (b - [cx, cy])
    plane([(*a, eave), (*b, eave), (*inset_b, eave + 1.7), (*inset_a, eave + 1.7)], "cream")
    geom(
        [(*inset_a, eave + 1.7), (*inset_b, eave + 1.7), (cx, cy, 57)],
        materials["spire"][[0, 1, 2]],
        [[0, 1, 2]],
    )
    # Four stone pinnacles are visible in the ground and aerial photographs.
    foot = a + 0.06 * (np.array([cx, cy]) - a)
    for j in range(4):
        sector = j * np.pi / 2 + np.pi / 4
        p0 = foot + 0.68 * np.array([math.cos(sector), math.sin(sector)])
        p1 = foot + 0.68 * np.array([math.cos(sector + np.pi / 2), math.sin(sector + np.pi / 2)])
        geom(
            [(*p0, eave), (*p1, eave), (*foot, eave + 4.3)],
            materials["cream"][[0, 1, 2]],
            [[0, 1, 2]],
        )
buildings[[b["osm"] for b in buildings].index("549895309")].update(
    height_m=57,
    height_source="field reporting by Hangzhou.com.cn, 2017",
    unobserved="north lower wall and hidden belfry interior",
)

current = "bridge"
bridge = np.asarray(lines["550040537"][1].coords)
a, b = bridge[0], bridge[-1]
axis = (b - a) / np.linalg.norm(b - a)
cross = np.array([-axis[1], axis[0]])
# Fifteen actual bridge openings are reported by ZJU. The arch dimensions
# and gradual rise are approximations, with end positions fixed by OSM.
length = np.linalg.norm(b - a)
span = length / 15
for j in range(15 * 10):
    s0 = j / 10 * span
    s1 = (j + 1) / 10 * span
    xy0 = a + s0 * axis
    xy1 = a + s1 * axis

    def crown(s):
        return 1.65 + 2.1 * np.sin(np.pi * s / length)

    z0, z1 = crown(s0), crown(s1)
    w = 4
    q = np.array(
        [
            (*(xy0 - cross * w), z0),
            (*(xy1 - cross * w), z1),
            (*(xy1 + cross * w), z1),
            (*(xy0 + cross * w), z0),
        ]
    )
    geom(q, image_xy(q[:, :2]), [[0, 1, 2], [0, 2, 3]])

    def arch(s):
        return -0.35 + max(0, crown(s) - 0.35) * max(0, math.sin(math.pi * (s / span % 1))) ** 0.55

    for side in (-1, 1):
        lft = xy0 + cross * w * side
        rgt = xy1 + cross * w * side
        if side > 0:
            lft, rgt = rgt, lft
            low0, low1 = arch(s1), arch(s0)
            high0, high1 = z1, z0
        else:
            low0, low1 = arch(s0), arch(s1)
            high0, high1 = z0, z1
        plane([(*lft, low0), (*rgt, low1), (*rgt, high1 + 0.25), (*lft, high0 + 0.25)], "cream")


# Locate crowns only where a green radiometric peak is surrounded by darker
# vegetation. Reject sports fields, roofs and open water before adding geometry.
study_vegetation = campus.difference(
    unary_union(
        [
            p.buffer(1.5)
            for t, p in areas.values()
            if "building" in t
            or t.get("natural") == "water"
            or t.get("leisure") in ("pitch", "track")
        ]
    )
)
image = np.asarray(atlas)[:3072, :3072, :].astype("float32")[::2, ::2, :]
r, g, b = image.transpose(2, 0, 1)
greenness = g - (r + b) * 0.5
score = gaussian_filter(greenness, 1.6) - gaussian_filter(greenness, 5)
forest = (
    (score == maximum_filter(score, 11)) & (score > 2.7) & (greenness > 8) & (g < 158) & (g > 37)
)
v, u = np.nonzero(forest)
inverse = Transformer.from_crs(3857, geo, always_xy=True)
x, y = inverse.transform(
    ortho["west"] + 2 * u * ortho["projected_m_per_pixel"],
    ortho["north"] - 2 * v * ortho["projected_m_per_pixel"],
)
mask = contains_xy(study_vegetation, x, y)
v, u, x, y = v[mask], u[mask], x[mask], y[mask]
current = "canopy"
tree_count = 0
theta = np.arange(8) * np.pi / 4
occupied = set()
for idx in np.argsort(-score[v, u]):
    xo, yo, uu, vv = x[idx], y[idx], u[idx], v[idx]
    cell = (int(xo // 15), int(yo // 15))
    if cell in occupied:
        continue
    occupied.add(cell)
    radius = float(np.clip(2 + 0.14 * score[vv, uu], 2.1, 4.0))
    height = radius * 2.05
    center = np.array([xo, yo])
    unit = np.c_[np.cos(theta + 0.4 * math.sin(xo)), np.sin(theta + 0.4 * math.sin(xo))]
    rings = [center + radius * unit * f for f in (0.33, 0.90, 1, 0.57, 0.03)]
    elevations = np.array([0.26, 0.51, 0.72, 0.91, 1]) * height
    trunk = unit[::2] * 0.27 + center
    for a, b in zip(trunk, np.roll(trunk, -1, axis=0), strict=True):
        quad_strip(a, b, 0, 0.44 * height, "stone")
    for j in range(4):
        for k in range(8):
            following = (k + 1) % 8
            pts = [
                (*rings[j][k], elevations[j]),
                (*rings[j][following], elevations[j]),
                (*rings[j + 1][following], elevations[j + 1]),
                (*rings[j + 1][k], elevations[j + 1]),
            ]
            tex = materials["leaves"]
            x0 = k % 3 / 3 + ((xo % 3) * 0.035)
            y0 = j / 4
            uv = [
                tex[0] + (tex[1] - tex[0]) * s + (tex[3] - tex[0]) * t
                for s, t in [(x0, y0), (x0 + 0.23, y0), (x0 + 0.23, y0 + 0.25), (x0, y0 + 0.25)]
            ]
            geom(pts, uv, [[0, 1, 2], [0, 2, 3]])
    tree_count += 1
atlas.save(OUT / "texture.jpg", quality=97, subsampling=0)
with (OUT / "surface.obj").open("w") as f:
    for v in vs:
        f.write("v {:.5f} {:.5f} {:.5f}\n".format(*tuple(v)))
    for u, v in uvs:
        f.write(f"vt {u / 4096:.8f} {1 - v / 4096:.8f}\n")
    for tri in faces:
        f.write("f " + " ".join(f"{i}/{i}" for i in tri) + "\n")
world = E.parse(HERE / "gazebo/bell-tower/scene.sdf")
w = world.find("world")
w.set("name", "haining_campus")
w.find("model").set("name", "campus")
w.find("scene/background").text = ".66 .78 .88 1"
sensor = w.find(".//sensor")
sensor.find("update_rate").text = "18"
sensor.find("topic").text = "/haining/campus/camera"
sensor.find("camera/image/width").text = "960"
sensor.find("camera/image/height").text = "540"
sensor.find("camera/clip/far").text = "4500"
sensor.find("camera/horizontal_fov").text = "1.18"
model = w.find("model[@name='reference_camera']")
E.SubElement(model, "pose").text = "-105 -1230 1000 0 0.76 1.57"
w.find("light/direction").text = "0.24 0.28 -0.92"
world.write(OUT / "scene.sdf")
export(OUT)
world = E.parse(OUT / "scene.sdf")
w = world.find("world")
w.find("scene/ambient").text = "1 1 1 1"
w.find("light/diffuse").text = "0.95 0.93 0.90 1"
collision = E.SubElement(w.find("model/link"), "collision", name="campus_surface")
E.SubElement(E.SubElement(E.SubElement(collision, "geometry"), "mesh"), "uri").text = "surface.dae"
world.write(OUT / "scene.sdf", encoding="utf-8", xml_declaration=True)
lake = areas["r7852206"][1]
library_poly = areas["549895317"][1]
metrics = dict(
    origin_lon_lat=origin,
    bounds=list(campus.bounds),
    mapped_buildings=len(buildings),
    geometric_triangles=len(faces),
    estimated_canopies=tree_count,
    campus_boundary_osm_way="549787945",
    tower_to_library_centroids_m=tower.centroid.distance(library_poly.centroid),
    tower_center_to_nearest_lake_water_polygon_m=tower.centroid.distance(lake),
    bridge_m=length,
    tower_height_m=57,
    imagery=ortho,
    materials=material_sources,
    material_texels=material_sizes,
    buildings=buildings,
    limits=(
        "Horizontal positions follow OSM. Unsurveyed heights, repeated elevations, static "
        "terrain, and hidden walls are approximations. Imagery and source photographs have "
        "different capture dates."
    ),
)
(OUT / "geometry.json").write_text(
    json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
)
np.savez_compressed(
    OUT / "sampling.npz",
    vertices=np.float32(vs),
    pixels=np.float32(uvs),
    triangles=np.int32(faces) - 1,
    groups=np.array(groups),
)
print(len(buildings), len(faces), flush=True)
