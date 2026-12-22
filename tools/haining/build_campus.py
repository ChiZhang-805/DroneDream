"""Construct the entire Haining outdoor visual study from mapped outlines and photographs."""

import argparse
import json
import math
import xml.etree.ElementTree as E
from pathlib import Path

import cv2
import mapbox_earcut
import numpy as np
from campus_geometry import (
    HERE,
    band_corners,
    band_spans,
    building_roles,
    entry_bays,
    gable_faces,
    load,
    roof_frame,
    roof_slopes,
    shared_walls,
    street_entries,
    streets,
    surface_parking,
    trim_surfaces,
    wall_outline,
    waterways,
)
from haining_paths import ASSETS
from pack_gazebo import export
from PIL import Image
from pyproj import CRS, Transformer
from scipy.ndimage import gaussian_filter, maximum_filter
from shapely import contains_xy, distance
from shapely import points as tree_points
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, default=HERE / "gazebo/grounds")
OUT = parser.parse_args().output
OUT.mkdir(parents=True, exist_ok=True)
campus, areas, lines, origin = load()
corridors = [(key, foot, area) for key, foot, area in streets(lines) if area.intersects(campus)]
passages = unary_union([area for _, _, area in corridors])
water, crossings = waterways(areas, lines, campus, passages)
roles = dict(building_roles(areas, campus))
party, junctions = shared_walls((key, areas[key][1]) for key in roles if roles[key] == "building")
ortho = json.loads((ASSETS / "campus-aerial.json").read_text())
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


atlas = Image.new("RGB", (6144, 4096))
atlas.paste(Image.open(ASSETS / "campus-aerial.jpg"), (0, 0))
tour = "tour-captures/campus/verified/"


def warp(file, quad, w, h):
    im = np.array(Image.open(ASSETS / file).convert("RGB"))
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
free = [(0, 3072, atlas.width, 1024), (3072, 0, atlas.width - 3072, 3072)]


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
        for r in sorted(set(remainder))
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


def library_front(image):
    """Reconstruct only the obscured patches of the rectified south elevation."""
    source = np.asarray(image)
    # Use the clear side of the same arch for the tree. Carry jambs down
    # behind foreground objects, without mirroring the entire entrance.
    y, x = np.indices(source.shape[:2], dtype=np.float32)
    u, v = x.copy(), y.copy()
    tree = (y > 126) & (x > 207) & (x < 420)
    t = np.clip((y-320)/65, 0, 1)
    axis = 446.4 - 2.1*t*t*(3-2*t)
    u[tree] = (2*axis-x)[tree]
    v[tree] += np.minimum(3.8, (axis-x)*.023)[tree]
    sides = ((x < 53) & (y > 323)) | ((x > 840) & (y > 192))
    u[sides] = np.where(y < 314, 839.5+(x-840)*.14, 569.5+x*.007)[sides]
    posts = (x > 670) & (x < 835) & (y > 393)
    v[posts] = (392-(y-393)*.27)[posts]
    stools = (x > 86) & (x < 208) & (y > 443)
    v[stools] = (440-(y-443)*.45)[stools]
    return Image.fromarray(cv2.remap(source, u, v, cv2.INTER_CUBIC,
                                     borderMode=cv2.BORDER_REPLICATE))


def photo(name, src, quad, w, h):
    q = np.asarray(quad, float)
    edges = np.linalg.norm(q - np.roll(q, -1, axis=0), axis=1)
    w = max(w, round(max(edges[0], edges[2])))
    h = max(h, round(max(edges[1], edges[3])))
    image = warp(src, quad, w, h)
    add(name, library_front(image) if name == "library" else image, src)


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
# Library exterior 05/06, the commercial street (160) and the west walk
# (147) show inset slit windows and a framed door. Rectifying a 4-pixel
# slit cannot recover its depth. Use the measured rhythm and model reveals.
def belfry_materials():
    rng = np.random.default_rng(160)
    source = "Inferred from library exterior 05/06 and tour 147, 160"
    for key, size, tint in (
        ("embrasure", (170, 365), (44, 44, 40)),
        ("brass", (84, 244), (181, 147, 90)),
        ("oak", (316, 616), (87, 62, 41)),
        ("reveal", (123, 280), (162, 150, 127)),
        ("ashlar", (148, 394), (212, 201, 175)),
    ):
        w, h = size
        row, col = np.mgrid[0:h, 0:w]
        tone = 1. + rng.normal(0, .018, (h, w))
        if key == "oak":
            tone += .08 * np.sin(col * .35 + np.sin(row * .017))
            tone += rng.normal(0, .046, w)
            # Four panels and bevelled rails on each leaf.
            u, v = (col + .5) / w, ((row + .5) * 4 / h) % 1
            d = np.minimum(np.minimum(u, 1 - u), np.minimum(v, 1 - v))
            tone[(d > .115) & (d < .17)] *= .56
            tone[(d > .17) & (d < .19)] *= 1.54
            tone[d >= .19] *= .77
        elif key == "ashlar":
            course = row * 8 // h
            block = (col + (course % 2) * w // 4) * 2
            tone += rng.uniform(-.03, .03, (8, 3))[course, block // w]
            tone[(block % w < 2) | (row * 8 % h < 8)] *= .81
        elif key == "embrasure":
            tone *= .67 + .32 * np.cos((col - .5 * w) * 2. / w)
            tone[np.abs(row - h * .54) < 5] *= 1.65
        add(key, Image.fromarray(np.clip(tone[..., None] * tint, 0, 255).astype("uint8")),
            source)


belfry_materials()
# Photograph looking towards the north. Restrict the shared dial to its
# planar masonry panel; a see-through belfry is built above it.
photo(
    "dial",
    "brochure/page-02-4.png",
    np.array([(416, 342), (476, 349), (476, 290), (416, 284)]) * (2746 / 600),
    404,
    318,
)
photo(
    "spire",
    "brochure/page-02-4.png",
    np.array([(444, 162), (475, 162), (468, 91), (461, 91)]) * (2746 / 600),
    108,
    313,
)
photo(
    "leaves",
    tour + "library-and-lake.jpg",
    [(270, 578), (349, 578), (349, 516), (270, 542)],
    85,
    68,
)
photo(
    "gable",
    library,
    np.array([(258, 170), (332, 170), (332, 126), (258, 126)]) * (1800 / 585),
    145,
    78,
)
# One source is used for the water and the parapet, keeping their
# distinct sampling scales. Exclude the bridge reflection and foreground.
lake_photo = next(ASSETS.glob("official/DSC07756_*.jpg"))
lake_source = lake_photo.relative_to(ASSETS).as_posix()
photo(
    "water",
    lake_source,
    np.array([(164, 294), (375, 294), (375, 269), (164, 269)]) * (7460 / 600),
    640,
    84,
)
photo(
    "parapet",
    lake_source,
    np.array([(254, 235), (275, 235), (275, 230), (254, 230)]) * (7460 / 600),
    200,
    45,
)
photo(
    "tiles",
    library,
    np.array([(134, 142), (163, 142), (163, 124), (134, 124)]) * (1800 / 500),
    110,
    72,
)
photo(
    "pavers",
    tour + "library-and-lake.jpg",
    [(653, 679), (720, 679), (723, 656), (653, 656)],
    76,
    30,
)
photo(
    "grass", tour + "library-and-lake.jpg", [(549, 675), (607, 675), (603, 629), (552, 629)], 60, 50
)
# The narrow trunk in the photograph has sky on its edges. Keep the
# observed range of bark tones without projecting that blue rim onto wood.
fibres = np.random.default_rng(527).normal(1., .13, (25, 6, 1))
add("bark", Image.fromarray((fibres * [95, 74, 53]).astype("uint8")), "tree bark estimate")
add("sandstone", Image.new("RGB", (8, 8), (207, 195, 170)), "trim estimate from day photographs")
add("shadow", Image.new("RGB", (8, 8), (104, 96, 86)), "recessed trim")
add("slate", Image.new("RGB", (8, 8), (52, 120, 143)), "skylight from aerial reference")
add("brick-paving", Image.new("RGB", (8, 8), (149, 92, 72)), "brick courses on plaza")
add("cream", Image.new("RGB", (8, 8), (191, 177, 144)), "approximate architectural trim")


# Dedicated exteriors for buildings away from the lake. These are samples of
# each named building, not separate observations of all four of its elevations.
def elevation(name, file, corners):
    w, h = Image.open(ASSETS / file).size
    photo(name, file, np.array(corners) * [w / 320, h / 240], 225, 176)


elevation("ZJE", tour + "024/03.jpg", [(86, 194), (245, 192), (246, 63), (86, 70)])
elevation("ZJUI", tour + "042/01.jpg", [(99, 180), (227, 180), (220, 3), (106, 3)])
elevation("business", tour + "053/01.jpg", [(55, 178), (265, 179), (256, 66), (67, 71)])
elevation("administration", tour + "109/01.jpg", [(72, 184), (242, 184), (236, 72), (68, 73)])
photo(
    "north_teaching",
    tour + "095/01.jpg",
    [(668, 434), (793, 433), (793, 161), (673, 165)],
    141,
    278,
)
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

# Original parametric materials. No photographed corners, labels or trees
# become part of a repeated bay. Material variations stay fixed between runs.
def facade_materials():
    palette = {
        "seating": (224, 87, 33), "aisle": (172, 167, 158), "steel": (58, 56, 51),
        "awning": (231, 211, 172), "plinth": (157, 98, 74), "lintel": (209, 195, 172),
        "hall-glass": (68, 109, 123), "hall-metal": (88, 87, 86),
    }
    for key, rgb in palette.items():
        add(key, Image.new("RGB", (16, 16), rgb), "Inferred from tour 211; dimensions estimated")
    y, x = np.mgrid[0:384, 0:384]
    random = np.random.default_rng(137)
    for kind, base in [("college", (172, 118, 91)), ("academic", (150, 83, 58)),
                       ("limestone", (203, 186, 160))]:
        grain = random.normal(0., 3., x.shape)
        course = y // 9
        joint = (x + 16 * (course % 2)) % 32 == 0
        grain += random.normal(0., 6., (43, 13))[course, (x + 16 * (course % 2)) // 32]
        grain[(y % 9 == 0) | joint] += 21
        wall = np.array(base) + grain[..., None]
        add(kind, Image.fromarray(np.clip(wall, 0, 255).astype("uint8")),
            "Parametric masonry; colour and bond estimated")
        for i in range(4):
            # Tall, paired casements in the residences. An upper transom
            # and deeper sill on the teaching blocks. Never clone entrances.
            face = wall.copy()
            trim = (193, 174, 144) if kind == "academic" else (210, 198, 181)
            face[16:361, 10:374] = trim
            face[18:25, 17:367] = (137, 111, 92)
            face[27:344, 21:363] = (58, 55, 48)
            reflection = 1 - y / 570 + .11 * np.sin(x * .042 + 2 * i)
            for col, start in enumerate([29, 201]):
                pane = (x >= start) & (x < start + 154) & (y > 34) & (y < 335)
                tint = (np.array([65., 96., 113.]) if kind == "academic"
                        else np.array([58., 79., 89.]))
                light = reflection * (.85 + .13 * ((col + i) % 4))
                if (i + col) % 4 == 2:
                    light += (y < 204) * .24
                face[pane] = light[pane, None] * tint
                face[102:110, start:start + 154] = (45, 50, 50)
                face[276:280, start:start + 154] = (43, 48, 48)
            face[29:343, 183:201] = trim
            face[345:353, 6:378] = (218, 209, 193)
            face[361:375] *= np.linspace(.6, 1., 14)[:, None, None]
            add(f"{kind}-pane-{i}", Image.fromarray(np.clip(face, 0, 255).astype("uint8")),
                "Window proportions inferred from tour 117, 137 and 095")


facade_materials()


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
    if low == 0:
        low = -.055  # The orthophoto plane is 5 cm below the plaza datum.
    for k in range(repeat):
        left = a + (b - a) * k / repeat
        right = a + (b - a) * (k + 1) / repeat
        plane([(*left, low), (*right, low), (*right, high), (*left, high)], mat)


def roof_uv(xy, frame, name):
    basis, center = frame
    s = np.asarray(xy) @ basis - center + .5
    q = materials[name]
    return q[0] + s[:, :1]*(q[1]-q[0]) + s[:, 1:]*(q[3]-q[0])


def surface(poly, h, frame=None, covering="roof"):
    poly = orient(poly, 1)
    rings = [np.array(r.coords[:-1]) for r in [poly.exterior, *poly.interiors]]
    xy = np.vstack(rings)
    tri = mapbox_earcut.triangulate_float64(
        xy, np.cumsum([len(r) for r in rings], dtype=np.uint32)
    ).reshape(-1, 3)
    tex = image_xy(xy) if h < 0 else roof_uv(xy, frame or roof_frame(poly), covering)
    geom(np.c_[xy, np.full(len(xy), h)], tex, tri)


def walls(poly, h, mat, pitch):
    for ring in [poly.exterior, *poly.interiors]:
        coords = np.asarray(ring.coords)
        for a, b in zip(coords[:-1], coords[1:], strict=True):
            quad_strip(a, b, 0, h, mat, max(1, round(np.linalg.norm(b - a) / pitch)))


def soffit(poly, z):
    """A downward-facing stone ceiling without aerial roof imagery."""
    rings = [np.array(r.coords[:-1]) for r in (poly.exterior, *poly.interiors)]
    xy = np.vstack(rings)
    triangles = mapbox_earcut.triangulate_float64(
        xy, np.cumsum([len(r) for r in rings], dtype=np.uint32)
    ).reshape(-1, 3)
    for vertices in triangles:
        geom([(*p, z) for p in xy[vertices[::-1]]], materials["cream"][:3], [[0, 1, 2]])


def grandstand(poly):
    """Station 211 faces west. Set the open seating against its surveyed east edge."""
    corners = np.asarray(poly.exterior.coords[:-1])
    front = corners[corners[:, 0] > -3]
    south, north = front[front[:, 1].argmin()], front[front[:, 1].argmax()]
    axis = north - south
    length = np.linalg.norm(axis)
    axis /= length
    back = np.array([-axis[1], axis[0]])

    def point(s, depth, height):
        return (*(south + axis * s + back * depth), height)

    def strip(start, end, a, b, material):
        plane([point(start, *a), point(end, *a), point(end, *b), point(start, *b)], material)

    # Vertical risers, horizontal treads, orange seats and concrete stair aisles.
    strip(0, length, (0, 0), (0, 1.28), "plinth")
    for row in range(10):
        d, z = row * .87, 1.28 + row * .4
        strip(0, length, (d, z), (d + .87, z), "aisle")
        strip(0, length, (d + .87, z), (d + .87, z + .4), "aisle")
        for block in range(8):
            start, end = length * block / 8 + 1.15, length * (block + 1) / 8 - 1.15
            if 3 <= block <= 4 and row < 4:
                continue
            # Seats are solid from the back and both aisle ends. Use one
            # indexed profile per chair, sharing vertices across the folds.
            count = round((end-start)/.51)
            pitch = (end-start)/count
            outline = np.array([[.28, 0], [.28, .17], [.72, .17],
                                [.77, .52], [.82, .52], [.77, 0]])
            sides = [[0, 1, 2], [0, 2, 5], [2, 3, 4], [2, 4, 5]]
            panels = sides + [[k+6 for k in face[::-1]] for face in sides]
            for k in range(5):
                panels.extend([[k, k+6, k+7], [k, k+7, k+1]])
            # Oblique material projection keeps the narrow return faces
            # inside the swatch without collapsing either UV dimension.
            q = materials["seating"]
            uv = np.array([q[3] + [1 + 6*side + (depth-.28)*9,
                                   1 + h*18 + side*2 - (depth-.28)]
                           for side in (0, 1) for depth, h in outline])
            for seat in range(count):
                center = start + (seat+.5)*pitch
                half = pitch*.5 - .021
                geom([point(center+side*half, d+depth, z+h)
                      for side in (-1, 1) for depth, h in outline], uv, panels)
    strip(0, length, (8.7, 5.28), (17.8, 5.28), "aisle")
    strip(0, length, (17.8, 5.28), (17.8, 0), "shadow")
    for s in (0, length):
        order = 1 if s else -1
        for i in range(10):
            a, b = i * .87, (i + 1) * .87
            h = 1.28 + i * .4
            face = [point(s, a, 0), point(s, b, 0), point(s, b, h), point(s, a, h)]
            plane(face[::order], "aisle")
        plane([point(s, 8.7, 0), point(s, 17.8, 0),
               point(s, 17.8, 5.28), point(s, 8.7, 5.28)][::order], "aisle")

    # Only the middle seating blocks are covered. Cross frames and the
    # scalloped canopy are estimated from the ground panorama.
    for i, s in enumerate(np.linspace(length * .26, length * .74, 7)):
        foot = Point(*point(s, 9.5, 0)[:2]).buffer(.23, quad_segs=3)
        foot = orient(foot, 1)
        walls(foot, 10.1, "steel", 12)
        center = point(s, 9.5, 10.1)
        for a, b in zip(foot.exterior.coords[:-1], foot.exterior.coords[1:], strict=True):
            geom([center, (*a, 10.1), (*b, 10.1)], materials["steel"][:3], [[0, 1, 2]])
        for tip in (.3, 16.8):
            top = 12.05 - .05 * tip - .08
            sign = 1 if tip > 9.5 else -1
            for side in (-1, 1):
                u = s + side * .14
                plane([point(u, 9.5, 9.3), point(u, tip, top - .25),
                       point(u, tip, top), point(u, 9.5, 10.1)][::sign*side], "steel")
            start, end = s + sign*.14, s - sign*.14
            strip(start, end, (9.5, 9.3), (tip, top - .25), "steel")
            strip(end, start, (9.5, 10.1), (tip, top), "steel")
            strip(start, end, (tip, top - .25), (tip, top), "steel")
        if i == 6:
            break
        for j in range(8):
            def roof(step, d, s=s):
                return point(s + length * .08 * step / 8, d,
                             12.05 + 1.35 * math.sin(math.pi * step / 8) - .05 * d)
            top = np.array([roof(j, .3), roof(j+1, .3), roof(j+1, 16.8), roof(j, 16.8)])
            lower = top - [0, 0, .08]
            plane(top, "awning")
            plane(lower[::-1], "cream")
            for k in range(4):
                if (k == 1 and (i, j) != (5, 7)) or (k == 3 and (i, j) != (0, 0)):
                    continue
                n = (k+1) % 4
                plane([lower[k], lower[n], top[n], top[k]], "steel")


def facades(poly, height, style):
    """Prefer mapped arrivals to guessed street doors, including on courtyard rings."""
    arrivals = street_entries(poly, (lines[key][1] for key, _, _ in corridors))
    housing = style in {"residence", "residential_college", "faculty_apartments"}
    glazed = style in {"exchange", "business", "administration", "canteen"}
    institute = style in {"ZJE", "ZJUI"}
    pitch = 3.35 if housing else 3.72 if institute else 4.3
    floors = max(1, round(height / (3.25 if housing else 3.8)))
    base = min(3.95, height / floors * 1.15)
    levels = np.r_[0, np.linspace(base, height, floors)] if floors > 1 else [0, height]
    finish = "academic"
    if housing:
        finish = "limestone" if height < 14 else "college"
    elif style in {"exchange", "administration", "arts_science"}:
        finish = "limestone"

    # Choose an exterior face by how closely it addresses an at-grade path.
    # Without a mapped approach keep the estimated portal off short returns and courts.
    corners = np.asarray(poly.exterior.coords)
    candidates = []
    for k, (a, b) in enumerate(zip(corners[:-1], corners[1:], strict=True)):
        span = np.linalg.norm(b - a)
        if (tuple(a), tuple(b)) in party:
            continue
        if span >= (15.5 if housing else 7):
            middle = (a + b) / 2
            forward = np.array([b[1] - a[1], a[0] - b[0]]) / span
            setback = passages.distance(Point(*(middle + forward * 2.5)))
            score = min(setback, 30) - min(span, 42) * .15
            if institute:
                # Both main institute courtyards open towards the campus core.
                score -= forward[1] * 18
            candidates.append((score, k))
    street = min(candidates)[1] if candidates else -1
    for ring_index, ring in enumerate([poly.exterior, *poly.interiors]):
        pts = np.array(ring.coords)
        eaves, sill, footing, gables = np.zeros((4, len(pts) - 1), dtype=bool)
        tall_entries = {}
        for k, (a, b) in enumerate(zip(pts[:-1], pts[1:], strict=True)):
            span = np.linalg.norm(b - a)
            if span < .001:
                continue
            neighbour = party.get((tuple(a), tuple(b)))
            if neighbour is not None:
                # One solid partition, no invented doors or windows into
                # another wing. Keep the higher portion if eaves differ.
                adjacent = heights[neighbour]
                if height > adjacent or (height == adjacent and current < neighbour):
                    quad_strip(a, b, 0, height, finish, max(1, round(span / pitch)))
                continue
            direction = (b - a) / span
            normal = np.array([-direction[1], direction[0]])
            eaves[k] = span >= 1.
            if (housing and span < 15.5) or span < 3.2:
                # A gable is not another row of cloned windows. Reinforce
                # the solid end with a bonded base, corner returns and eave.
                quad_strip(a, b, 0, height, finish, max(1, round(span / 3.5)))
                if span >= 4.2:
                    gables[k] = True
                    delta = direction * min(.49, span * .07)
                    for u, v in ((a, a + delta), (b - delta, b)):
                        ledge(u, v, .56, height - .23, .085,
                              "college" if finish == "limestone" else finish)
                for h in levels[1:-1:2]:
                    ledge(a, b, h - .08, h + .08, .1, "lintel")
                continue
            segment = LineString([a, b])
            hits = [segment.project(p) for p in arrivals if segment.distance(p) < .01]
            hits = [x for x in hits if 1.2 < x < span - 1.2]
            access = bool(hits) or (not arrivals and not ring_index and k == street)
            if hits:
                cuts, main = entry_bays(span, pitch, min(hits, key=lambda x: abs(x - span / 2)))
                count = len(cuts) - 1
            else:
                count = max(1, round(span / pitch))
                if access and count % 2 == 0:
                    count += 1
                main = count // 2
                cuts = np.arange(count + 1) * (span / count)
            seed = round(a[0] * 31 + a[1] * 41)
            for i in range(count):
                left = a + cuts[i] * direction
                right = a + cuts[i + 1] * direction
                step = cuts[i + 1] - cuts[i]
                entry = access and i == main
                core = housing and count >= 9 and (i - count // 2) % 7 == 0
                margin = .21 if housing else .245 if institute else .165
                if entry or glazed:
                    margin = .113
                elif core:
                    margin = .265
                inward = normal * (.36 if entry else .22 if core or institute else .17)
                start = left + margin * step * direction
                end = right - margin * step * direction
                pier = "limestone" if core else finish
                for u, v in ((left, start), (end, right)):
                    quad_strip(u, v, 0, height, pier)
                quad_strip(start, start + inward, 0, height, "shadow")
                quad_strip(end + inward, end, 0, height, "shadow")
                # The roof covers the reveal at the eave. A second cap here
                # would put two different materials on the same plane.
                arch = entry and institute and floors >= 2
                if arch:
                    tall_entries[k] = (start, end)
                for j, (low, high) in enumerate(zip(levels[:-1], levels[1:], strict=True)):
                    if arch and j == 1:
                        continue
                    glass = (seed + i * 17 + j * 7 + i * j * 13 + i // 3) % 4
                    mat = f"{finish}-pane-{glass}"
                    if entry and not j:
                        mat = "portal" if arch else "lobby" if glazed else "doors"
                        if arch:
                            high = levels[2]
                    elif core:
                        mat = "stair"
                    elif not j and style in {"administration", "arts_science"}:
                        mat = "arcade"
                    elif institute and (i + j) % 3:
                        mat = "transom"
                    quad_strip(start + inward, end + inward, low, high, mat)
                if entry:
                    lintel = levels[2] if arch else base
                    ledge(start, end, lintel - .206, lintel + .016, .42, "lintel")
                    if hits:
                        # The road stops outside the recessed, closed door.
                        inset = .008 * direction
                        ledge(start + inward + inset, end + inward - inset,
                              -.045, .055, .58, "sandstone")
                elif housing and not (i % 5) and count > 7:
                    ledge(left, start, .14, height - .26, .10, finish)
            sill[k] = True
            footing[k] = not access and span > 9
        band(pts[:-1], height - .23, height, .27, "lintel", eaves)
        band(pts[:-1], base - .19, base, .19, "lintel", sill, tall_entries)
        band(pts[:-1], -.055, .28, .09, "plinth", footing)
        band(pts[:-1], -.055, .56, .12, "plinth", gables)


def market(poly, height, arcade):
    """The tower end of the shopping street, based on tour station 160.

    Follow the jogs in the footprint. Recess the shopfronts into the
    building, so the street width is not reduced by an invented colonnade.
    """
    corners = np.asarray(poly.exterior.coords[:-1])
    base = 4.34
    for a, b in zip(corners, np.roll(corners, -1, axis=0), strict=True):
        edge = b - a
        length = np.linalg.norm(edge)
        facing = (-1 if arcade else 1) * edge[0] > .72 * length
        corner = edge[1] < -.75 * length and a[0] < 24
        stone = "limestone" if arcade or facing else "college"
        if length < 4.25:
            quad_strip(a, b, 0, height, stone)
            continue
        n = max(1, round(length / (5.22 if facing or corner else 4.16)))
        step = edge / n
        inward = np.array([-edge[1], edge[0]]) / length
        for i in range(n):
            left, right = a + step*i, a + step*(i+1)
            arch = arcade and (facing or corner) and length / n > 3.65
            display = facing or corner
            entrance = display and i == n // 2 and n > 1
            depth = inward * (1.46 if arch else .32 if display else .16)
            margin = .105 if display else .245
            u, v = left + step * margin, right - step * margin
            quad_strip(left, u, 0, base, stone)
            quad_strip(v, right, 0, base, stone)
            if arch:
                spring = base - .32 - np.linalg.norm(v-u)*.5
                arch_bay(u, v, -.055, spring, base, depth)
            else:
                quad_strip(u, u + depth, 0, base, stone)
                quad_strip(v + depth, v, 0, base, stone)
                plane([(*v, base), (*u, base), (*(u+depth), base), (*(v+depth), base)], "shadow")
            if display:
                mat = "lobby" if entrance else "shop"
                plane([(*u, .024), (*v, .024), (*(v + depth), .024),
                       (*(u + depth), .024)], "brick-paving")
            else:
                mat = f"college-pane-{i % 4}"
            quad_strip(u + depth, v + depth, 0, base, mat)
            # Horizontal clerestory over a solid spandrel. Each end has
            # enough return to avoid crossing the next wall at an inset.
            sill, head = base + .66, height - .54
            u, v = left + step * .145, left + step * .855
            jamb = inward * .115
            quad_strip(left, right, base, sill, stone)
            quad_strip(left, right, head, height, stone)
            for x, y in ((left, u), (u, u+jamb), (v+jamb, v), (v, right)):
                quad_strip(x, y, sill, head, stone)
            quad_strip(u+jamb, v+jamb, sill, head, "transom")
            for h, s, t in ((sill, u, v), (head, v, u)):
                plane([(*s, h), (*t, h), (*(t+jamb), h), (*(s+jamb), h)], "sandstone")
    band(corners, base-.17, base+.055, .165, "lintel")
    band(corners, height-.24, height, .245, "lintel")
    pitched_roof(poly, height, 2.45, "tiles")


def gym(poly, height):
    # Station 184: brick piers, recessed doorways and paired narrow
    # lights facing the plaza. Retain the glazed long strips at the sides.
    pts = np.asarray(poly.exterior.coords)
    for a, b in zip(pts[:-1], pts[1:], strict=True):
        run = np.linalg.norm(b - a)
        if abs(b[0] - a[0]) > abs(b[1] - a[1]):
            count = max(1, round(run / 4.45))
            step = (b - a) / count
            recess = np.array([-step[1], step[0]]) / np.linalg.norm(step)
            entrance = (b[0] > a[0] and poly.centroid.y < 300) or (
                b[0] < a[0] and poly.centroid.y > 300)
            for i in range(count):
                left, right = a + i * step, a + (i + 1) * step
                portal = entrance and count >= 5 and abs(i - (count - 1) / 2) <= 2
                margin = .11 if portal else .23
                depth = recess * (1.32 if portal else .24)
                u, v = left + step * margin, right - step * margin
                for x, y in ((left, u), (v, right), (u, u + depth), (v + depth, v)):
                    quad_strip(x, y, 0, 3.78, "academic")
                quad_strip(u + depth, v + depth, 0, 3.78, "doors" if portal else "screen")
                plane([(*v, 3.78), (*u, 3.78), (*(u + depth), 3.78),
                       (*(v + depth), 3.78)], "shadow")
                for floor in range(3):
                    z = 3.78 + floor * (height - 3.78) / 3
                    upper = 3.78 + (floor + 1) * (height - 3.78) / 3
                    for pos in (0., .5):
                        origin = left + step * pos
                        u, v = origin + step * .156, origin + step * .344
                        quad_strip(origin, u, z, upper, "academic")
                        quad_strip(v, origin + step * .5, z, upper, "academic")
                        quad_strip(u, v, z, z + .33, "academic")
                        quad_strip(u, v, upper - .37, upper, "academic")
                        quad_strip(u, v, z + .33, upper - .37, "hall-glass")
                        ledge(u, v, z + .27, z + .34, .09, "steel")
                        ledge(u, v, upper - .79, upper - .74, .045, "steel")
            ledge(a, b, 3.72, 3.85, .13, "plinth")
            ledge(a, b, height - .25, height, .26, "plinth")
            continue
        count = max(1, round(run / 3.6))
        for i in range(count):
            start = a + (b - a) * i / count
            end = a + (b - a) * (i + 1) / count
            if i < 2:
                quad_strip(start, end, 0, height, "academic")
                continue
            middle = start + (end - start) * .51
            quad_strip(start, middle, 0, height, "academic")
            inset = np.array([a[1]-b[1], b[0]-a[0]]) * .16 / run
            quad_strip(middle, middle+inset, 0, height, "shadow")
            quad_strip(end+inset, end, 0, height, "shadow")
            for j in range(8):
                z = j * height / 8
                quad_strip(middle+inset, end+inset, z, z + height / 8 - .065, "hall-glass")
                quad_strip(middle+inset, end+inset, z + height / 8 - .065, z + height / 8, "steel")


def court_shelter(poly):
    # The aerial shows two pale vaulted strips between halls A and B.
    # Infer a light roof above the mapped tennis surface, not a bright
    # white apron. Keep the walk around the outside clear.
    perimeter = np.array(poly.exterior.coords[:-1])
    origin = perimeter[perimeter.sum(axis=1).argmin()]
    x = np.array([1., -.009])
    y = np.array([.009, 1.])
    for lane in range(2):
        centre = origin + (9.5 + 17.45 * lane) * x + .85 * y
        def rib(s, j, centre=centre):
            t = j * np.pi / 16
            return (*(centre + 8.72 * math.cos(t) * x + y * s), 7.1 + 3.6 * math.sin(t))
        for j in range(16):
            plane([rib(0, j), rib(35.9, j), rib(35.9, j + 1), rib(0, j + 1)], "lintel")
            # Give the vault a real inward face. Gazebo culls the back of
            # the exterior sheet even when a two-sided viewer displays it.
            ceiling = np.array([rib(.08, j), rib(.08, j+1),
                                rib(35.82, j+1), rib(35.82, j)]) - [0, 0, .08]
            plane(ceiling, "cream")
            # The arch bears on each pair of intermediate posts. Match
            # its top to the soffit and leave the playing surface clear.
            for s in np.linspace(0, 35.9, 7)[1:-1]:
                for side in (-1, 1):
                    at = s + .092 * side
                    a, b = np.array([rib(at, j), rib(at, j+1)]) - [0, 0, .08]
                    face = [a, b, b - [0, 0, .19], a - [0, 0, .19]]
                    plane(face[::-side], "steel")
                beam = np.array([rib(s-.092, j), rib(s-.092, j+1),
                                 rib(s+.092, j+1), rib(s+.092, j)]) - [0, 0, .27]
                plane(beam, "steel")
                if j in (0, 15):
                    end = j if j == 0 else 16
                    a, b = np.array([rib(s-.092, end), rib(s+.092, end)]) - [0, 0, .08]
                    face = [a - [0, 0, .19], b - [0, 0, .19], b, a]
                    plane(face if j == 0 else face[::-1], "steel")
            for along, inset, order in ((0, .08, 1), (35.9, 35.82, -1)):
                a, b = rib(along, j), rib(along, j+1)
                u, v = np.array([rib(inset, j), rib(inset, j+1)]) - [0, 0, .08]
                outer = [(*a[:2], 6.97), (*b[:2], 6.97)]
                inner = [(*u[:2], 6.97), (*v[:2], 6.97)]
                plane([a, b, outer[1], outer[0]][::order], "awning")
                plane([u, v, inner[1], inner[0]][::-order], "cream")
                plane([*outer, *inner[::-1]][::order], "steel")
        for j, sign in ((0, 1), (16, -1)):
            for start, end, z in ((0, .08, 6.97), (.08, 35.82, 7.02), (35.82, 35.9, 6.97)):
                a, b = rib(start, j), rib(end, j)
                plane([(*a[:2], z), (*b[:2], z), b, a][::sign], "steel")
        for side in ((-1, 1) if lane == 0 else (1,)):
            for along in np.linspace(0, 35.9, 7):
                pier = centre + side * 8.72 * x + y * along
                walls(orient(Point(*pier).buffer(.14, quad_segs=3), 1), 7.1, "steel", 10)


def teaching_walls(poly, height):
    """Photo 095: rusticated podium, single ground lights, paired upper lights."""
    for ring in (poly.exterior, *poly.interiors):
        edge = np.asarray(ring.coords)
        for a, b in zip(edge[:-1], edge[1:], strict=True):
            length = np.linalg.norm(b - a)
            if length < 2.5:
                quad_strip(a, b, 0, height, "academic")
                continue
            bays = max(1, round(length / 3.75))
            step = (b - a) / bays
            normal = np.array([-step[1], step[0]]) / np.linalg.norm(step)
            for i in range(bays):
                origin = a + step * i
                for j, (bottom, top) in enumerate(((0., .284), (.284, .50),
                                                  (.50, .735), (.735, 1.))):
                    finish = "academic" if j else "limestone"
                    low, high = bottom * height, top * height
                    margin = .145 if j else .24
                    u = origin + step * margin
                    v = origin + step * (1 - margin)
                    depth = (.29 if j else .34) * normal
                    quad_strip(origin, u, low, high, finish)
                    quad_strip(v, origin + step, low, high, finish)
                    quad_strip(u, u + depth, low, high, finish)
                    quad_strip(v + depth, v, low, high, finish)
                    light = f"academic-pane-{(i * 7 + j * 13) % 4}" if j else "stair"
                    quad_strip(u + depth, v + depth, low, high, light)
                    if j:
                        # The centre brick mullion separates the two upper windows.
                        ledge(origin + .455 * step + depth, origin + .545 * step + depth,
                              low, high, .29, "academic")
                    # Close the change in recess only at the podium. The
                    # upper storeys share a single plane and the roof caps it.
                    if j == 0:
                        upper_depth = normal * .29
                        plane([(*(u+depth), high), (*(v+depth), high),
                               (*(v+upper_depth), high), (*(u+upper_depth), high)], "shadow")
                    if j == 1:
                        plane([(*u, low), (*v, low), (*(v+depth), low),
                               (*(u+depth), low)], "lintel")
                if i % 3 == 0:
                    ledge(origin, origin + step * .14, 0, height, .19, "academic")
        active = np.linalg.norm(np.diff(edge, axis=0), axis=1) >= 2.5
        for f, depth in ((.284, .23), (.735, .12), (1., .34)):
            band(edge[:-1], height * f - .21, height * f, depth, "lintel", active)


def pitched_roof(poly, height, rise, covering=None):
    # A narrow link between wings can split the ridge. Triangulate only
    # the remaining roof band and preserve every courtyard and setback.
    slopes, caps, lift = roof_slopes(poly, 3.25, rise)
    frame = roof_frame(poly)
    name = "clay" if covering else "roof"
    for triangle in slopes:
        triangle[:, 2] += height
        uv = roof_uv(triangle[:, :2], frame, name)
        geom(triangle, uv, [[0, 1, 2]])
    for part in caps:
        surface(part, height + lift, frame, name)


def link_roof(poly, height):
    """Narrow connections between two buildings are inferred covered passages."""
    # The two ends already bear on the adjacent buildings. Keep freestanding
    # supports in the passage, away from their windows and return walls.
    adjacent = unary_union([areas[key][1] for key, role in roles.items()
                            if role == "building" and poly.distance(areas[key][1]) < 2])
    for a, b in zip(poly.exterior.coords[:-1], poly.exterior.coords[1:], strict=True):
        quad_strip(a, b, height - .39, height, "lintel")
        span = np.linalg.norm(np.subtract(b, a))
        if span < 5:
            continue
        step = (np.array(b) - a) / span
        inward = np.array([-step[1], step[0]])
        for dist in np.linspace(0, span, math.ceil(span / 4.5) + 1)[1:-1]:
            base = np.array(a) + dist * step + .16 * inward
            foot = Point(*base)
            if adjacent.distance(foot) < 1.37 or not poly.buffer(-.119).covers(foot):
                continue
            pillar = orient(foot.buffer(.118, quad_segs=3), 1)
            walls(pillar, height - .39, "cream", 10)
    soffit(poly, height - .39)
    surface(poly, height)


def roof_ring(xy, inside, base, top, mat=None):
    for a, b, c, d in zip(
        xy, np.roll(xy, -1, axis=0), np.roll(inside, -1, axis=0), inside, strict=True
    ):
        pts = np.array([(*a, base), (*b, base), (*c, top), (*d, top)])
        if np.linalg.norm(c - d) < 1.e-6:
            # The final lantern ring closes at a single apex.
            geom(pts[:3], materials[mat][:3], [[0, 1, 2]])
        elif mat == "tiles":
            for s, t in zip(np.arange(8) / 8, np.arange(1, 9) / 8, strict=True):
                plane(
                    [
                        pts[0] * (1 - s) + pts[1] * s,
                        pts[0] * (1 - t) + pts[1] * t,
                        pts[3] * (1 - t) + pts[2] * t,
                        pts[3] * (1 - s) + pts[2] * s,
                    ],
                    mat,
                )
        else:
            geom(pts, materials[mat] if mat else image_xy(pts[:, :2]), [[0, 1, 2], [0, 2, 3]])


def ledge(a, b, z, top, depth, material="sandstone"):
    """Prism projecting towards the outside of a CCW footprint."""
    a, b = np.array(a), np.array(b)
    along = b - a
    shift = np.array([along[1], -along[0]]) * depth / np.linalg.norm(along)
    trim_segment(a, b, a + shift, b + shift, z, top, material)


def band(points, z, top, depth, material, active=None, gaps=None):
    """A continuous cornice with closed ends where the façade breaks."""
    if active is None:
        active = np.ones(len(points), dtype=bool)
    if not active.any():
        return
    left, right, joined = band_corners(points, active, depth)
    for i in np.flatnonzero(active):
        j = (i + 1) % len(points)
        gap = gaps.get(i) if gaps else None
        for a, b, c, d, start, end in band_spans(
                points[i], points[j], left[i], right[i], gap, not joined[i], not joined[j]):
            trim_segment(a, b, c, d, z, top, material, start, end)


def trim_segment(a, b, c, d, z, top, material, start=True, end=True):
    quad_strip(c, d, z, top, material)
    if start:
        quad_strip(a, c, z, top, material)
    if end:
        quad_strip(d, b, z, top, material)
    plane([(*c, top), (*d, top), (*b, top), (*a, top)], material)
    plane([(*a, z), (*b, z), (*d, z), (*c, z)], "shadow")


def stone_courses(corners, height):
    """Wrap a continuous, bevelled profile around every side of the library."""
    edge = np.roll(corners, -1, axis=0) - corners
    outward = np.column_stack((edge[:, 1], -edge[:, 0])) / np.linalg.norm(edge, axis=1)[:, None]
    before = np.roll(outward, 1, axis=0)
    mitre = (before + outward) / (1 + (before * outward).sum(axis=1))[:, None]
    # Each pair of successive contours makes a single surface. There are
    # no overlapping horizontal faces where the moulding steps out.
    for profile in (
        ((0., -.055), (.18, -.055), (.18, .19), (.14, .22), (0., .22)),
        ((0., 4.37), (.17, 4.37), (.17, 4.50), (.25, 4.55),
         (.25, 4.69), (.21, 4.73), (0., 4.73)),
        ((0., 8.88), (.15, 8.88), (.21, 8.93), (.21, 9.045), (.17, 9.08), (0., 9.08)),
        ((0., 13.08), (.22, 13.08), (.22, 13.19), (.42, 13.28),
         (.42, height - .042), (.37, height), (0., height)),
    ):
        for (da, za), (db, zb) in zip(profile, profile[1:], strict=False):
            low, high = corners + da * mitre, corners + db * mitre
            for i in range(len(corners)):
                plane([(*low[i - 1], za), (*low[i], za), (*high[i], zb), (*high[i - 1], zb)],
                      "cream" if da < db else "sandstone")


def library_walls(poly, height):
    # Keep one rectified entrance. The other seven sides have the same
    # structural rhythm without baking a different building's reflection
    # or the same tree into every opening seen by the simulator.
    corners = np.array(poly.exterior.coords[:-1])
    stone_courses(corners, height)
    rng = np.random.default_rng(549895317)
    for i, (a, b) in enumerate(zip(corners, np.roll(corners, -1, axis=0), strict=True)):
        span = b - a
        if i == 1:
            quad_strip(a, b, 0, height, "library")
        else:
            for j, variation in enumerate(rng.permutation(9)):
                quad_strip(a + span * j / 9, a + span * (j + 1) / 9,
                           0, height, f"reading-{variation}")
        for j in (0, 1, 8):
            # Stop the piers inside the projecting courses so their faces
            # never interrupt the return around the next corner.
            for low, high in ((.20, 4.39), (4.71, 8.90), (9.06, 13.10)):
                ledge(a + span * (j / 9), a + span * (j / 9 + .018), low, high, .135)


def arch_bay(a, b, bottom, spring, top, inset=None):
    """Masonry lintel with an actual opening, reveal and rear face."""
    along = b - a
    behind = (np.array([-along[1], along[0]]) * 0.38 / np.linalg.norm(along)
              if inset is None else inset)
    upper = [
        (a + along * (0.5 - 0.5 * math.cos(t)), spring + np.linalg.norm(along) * 0.5 * math.sin(t))
        for t in np.linspace(0, math.pi, 13)
    ]
    for (p, h), (q, k) in zip(upper, upper[1:], strict=False):
        plane([(*p, h), (*q, k), (*q, top), (*p, top)], "sandstone")
        if inset is None:
            plane([(*(q + behind), k), (*(p + behind), h), (*(p + behind), top),
                   (*(q + behind), top)], "cream")
        plane([(*q, k), (*p, h), (*(p + behind), h), (*(q + behind), k)], "shadow")
    quad_strip(a, a + behind, bottom, spring, "shadow")
    quad_strip(b + behind, b, bottom, spring, "shadow")


current = "ground"
# Register the aerial-station paving to visible bases on the library and tower.
# A perspective cut of a single photograph does not add a second camera position.

ground_control = np.float32(
    [[-5.72, -5.61], [4.4, -5.61], [-5.72, 4.51], [-47.83, 5.73], [-21.91, 5.33]]
)
photo_control = np.float32([[764, 581], [842, 583], [722, 551], [466, 550], [625, 551]])
H, _ = cv2.findHomography(ground_control, photo_control)
ground_picture = Image.open(ASSETS / (tour + "library-and-lake.jpg")).convert("RGB")
patch = ground_picture.crop((290, 547, 1092, 705))
add("plaza", patch, tour + "library-and-lake.jpg")
def street_materials():
    """Single apertures only. No panoramas, signs or planted foreground on a wall."""
    rng = np.random.default_rng(95)
    h, w = 576, 384
    row, col = np.mgrid[0:h, 0:w]
    x = (col + .5) / w
    z = 1. - (row + .5) / h
    for kind in ("portal", "doors", "shop", "lobby", "stair", "transom", "arcade"):
        arched = kind in ("portal", "arcade")
        entrance = kind in ("portal", "doors", "lobby")
        sill = .015 if entrance else .085 if kind == "shop" else .125
        span = .32 if kind == "portal" else .41 if kind == "arcade" else .46
        # Actual rise relative to width, independent of the atlas pixel aspect.
        neck = .51 if kind == "portal" else .66
        radius = np.hypot((x - .5) / span, np.maximum(z - neck, 0) / (.93 - neck))
        d = span * (1. - radius) if arched else np.minimum(span - abs(x - .5), .935 - z)
        distance = np.minimum(d, z - sill)
        finish = "academic" if kind in ("portal", "transom") else "limestone"
        edge = materials[finish]
        base = np.asarray(atlas.crop((*np.floor(edge[3]).astype(int),
                                      *np.ceil(edge[1]).astype(int))).resize((w, h)), float)
        if kind == "arcade":
            base = base * [.91, .94, .98]
        frame = (distance > -.049) & (distance < .016)
        base[frame] = (201, 192, 173)
        if arched:
            seams = (np.arctan2(z - neck, x - .5) * 19 / np.pi) % 1.
            base[frame & (z > neck) & (seams < .04)] *= .7
        glass = distance > .015
        sky = np.clip(.37 + z * .81 + .08 * np.sin(x * 16 + z * 4), .23, 1.3)
        sky *= np.clip(distance * 11 + .34, .38, 1.)
        tint = [52, 91, 119] if kind != "shop" else [88, 92, 83]
        base[glass] = sky[glass, None] * tint
        bars = abs(x - .5) < .012
        if kind != "portal":
            bars |= abs(z - .715) < .009
        if entrance:
            bars |= (abs(z - neck) < .011) | (z < .085)
            handle = (abs(abs(x - .5) - .044) < .008) & (z > .22) & (z < .35)
            base[handle & glass] = [193, 163, 110]
        if kind in ("shop", "lobby", "stair", "arcade"):
            bars |= abs(abs(x - .5) - .226) < .008
        if kind == "stair":
            bars |= ((z * 5 + .17) % 1.) < .065
        if arched:
            bars |= ((abs(abs(x - .5) - (z - neck) * .72) < .009) & (z > neck))
        base[glass & bars] = (38, 43, 45)
        base += rng.normal(0., 2., (h, w, 1))
        add(kind, Image.fromarray(np.clip(base, 0, 255).astype("uint8")),
            "Inferred single opening, guided by tour 042, 095, 137 and 160")

    # A through-brick grille at station 184 casts small recess shadows.
    # Keep it in the visual material, not as holes in the building collider.
    y, x = np.mgrid[0:192, 0:144]
    grille = np.zeros((192, 144, 3), dtype=np.uint8)
    grille[:] = (135, 68, 44)
    gap = (x + 6 * (y//8 % 2)) % 12
    grille[(gap < 6) & (y%8 < 5)] = (45, 34, 33)
    grille[(gap < 6) & (y%8 == 5)] = (182, 107, 76)
    add("screen", Image.fromarray(grille), "Inferred brick screen, tour 184")
    # Keep the aerial mosaic on the ground. A roof seen from above must
    # not contain a displaced path, parked vehicle or tree from the mosaic.
    y, x = np.mgrid[:256, :256]
    for name, tint in (("roof", [144, 139, 132]), ("clay", [156, 88, 61])):
        value = rng.normal(0., 3., x.shape)
        value += rng.normal(0., 4., (16, 16))[y//16, x//16]
        if name == "clay":
            value += 12.*np.sin(x*1.57) - 16.*(y%6 == 0)
        else:
            value += 5.*(x%16 == 1) - 11.*(x%16 == 0) - 6.*(y%32 == 0)
        rgb = np.clip(tint + value[..., None], 0, 255).astype("uint8")
        add(name, Image.fromarray(rgb), "Estimated roof finish, tour 130 and 160")


def reading_materials():
    """Estimate single library bays at the course heights used by the observer."""
    row, column = np.mgrid[0:810, 0:180]
    z = 13.5 - (row + .5) / 60
    x = (column + .5) / 60 - 1.5
    level = np.floor(z / 4.5)
    local = z - level * 4.5
    middle = level == 1
    sill = np.where(level == 0, .28, .78)
    head = np.where(middle, 3., 3.72)
    half = np.where(middle, .831, .939)
    jamb = half - abs(x)
    arch = half - np.hypot(x, np.maximum(local - 3.15, 0.))
    cut = np.minimum(local - sill, np.where(middle, arch, np.minimum(jamb, 3.84 - local)))
    border = np.minimum(np.minimum(local - sill, head - local), jamb)
    groove = ((z % .368 < .016) | ((x + .42 * (np.floor(z / .368) % 2)) % .84 < .014))
    rail = abs(((local - sill) * 4 / (head - sill) + .5) % 1 - .5) * (head - sill) / 4
    bar = (abs(x) < .038) | (rail < .034) | (border < .062)
    rng = np.random.default_rng(317)
    for i in range(9):
        stone = np.where(cut > -.15, 1.035, np.where(groove, .85, 1.))
        stone[abs(cut + .125) < .015] *= 1.08
        stone *= 1. - .32 * np.clip((.13 - cut) / .13, 0, 1) * (cut >= 0)
        facing = stone[..., None] * [202, 185, 157]
        pane = np.clip((local - sill) / (head - sill), 0, 1)
        light = rng.uniform(.77, 1.12, 3)[level.astype(int)] * (.68 + .46 * pane)
        glass = light[..., None] * [88, 120, 137]
        for floor in range(3):
            if rng.random() < .42:
                blind = (level == floor) & (pane > rng.uniform(.56, .92))
                glass[blind] = glass[blind] * .54 + np.array([155, 136, 106]) * .46
        glass[bar] = (61, 46, 39)
        facing[border > 0] = glass[border > 0]
        facing += rng.normal(0., 1.7, (*row.shape, 1))
        add(f"reading-{i}", Image.fromarray(np.clip(facing, 0, 255).astype("uint8")),
            "Estimated arched side window. Front entrance remains separately photographed.")


street_materials()
reading_materials()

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


def paving_point(u, v):
    return cv2.perspectiveTransform(np.array([[[u, v]]], float), invert)[0, 0]


# Register the lawn separately so the entrance and the on-screen arrows
# from the tour are not baked into the ground. Positions refer to the
# perspective of the library-and-lake photograph.
lawn = Polygon(
    [
        paving_point(*pt)
        for pt in [
            (495, 657),
            (515, 600),
            (595, 600),
            (618, 613),
            (635, 662),
            (617, 684),
            (519, 684),
        ]
    ]
)
shrubs = [lawn]
ground_patch = polygon
for shrub in shrubs:
    ground_patch = ground_patch.difference(shrub)
base_ground = box(-790, -795, 557, 583).difference(ground_patch).difference(water)
for part in getattr(base_ground, "geoms", [base_ground]):
    surface(part, -0.05)
# Close the five-centimetre step in the exported mesh too. A separate
# observer-only skirt cannot hide a gap in a Gazebo sensor view.
for outline in getattr(ground_patch, "geoms", [ground_patch]):
    outline = orient(outline, 1)
    for ring in (outline.exterior, *outline.interiors):
        for a, b in zip(ring.coords[:-1], ring.coords[1:], strict=True):
            quad_strip(a, b, -.05, 0., "sandstone")
for y in range(math.floor(polygon.bounds[1]), math.ceil(polygon.bounds[3]), 2):
    for x in range(math.floor(polygon.bounds[0]), math.ceil(polygon.bounds[2]), 2):
        tile = ground_patch.intersection(box(x, y, x + 2, y + 2))
        for piece in getattr(tile, "geoms", [tile]):
            if piece.geom_type != "Polygon" or piece.area < 1e-4:
                continue
            xy = np.array(orient(piece, 1).exterior.coords[:-1])
            sample = cv2.perspectiveTransform(xy[:, None], H)[:, 0]
            uv = sample + offset
            # The virtual-tour navigation arrows cover unbroken paving.
            if 510 < sample[:, 0].mean() < 610 and 548 < sample[:, 1].mean() < 600:
                q = materials["pavers"]
                uv = (
                    q[0]
                    + (xy[:, 0:1] - x) * 0.5 * (q[1] - q[0])
                    + (xy[:, 1:2] - y) * 0.5 * (q[3] - q[0])
                )
            tri = mapbox_earcut.triangulate_float64(
                xy, np.array([len(xy)], dtype=np.uint32)
            ).reshape(-1, 3)
            current = "plaza"
            geom(np.c_[xy, np.zeros(len(xy))], uv, tri)
# Cover seams between the approach and the aerial underlay with the
# same measured paving on both sides of the entrance. Follow the actual
# southern frontage, keeping the access to the grass island open.
current = "forecourt"
pavers = materials["pavers"]
along = np.array([1.0, -0.0154])
across = np.array([0.0154, 1.0])
for j in range(10):
    for k in range(6):
        a = np.array([-47.8, 5.72]) + j * 2.58 * along - (k + 1) * 1.28 * across
        b = a + 2.58 * along
        c, d = b + 1.28 * across, a + 1.28 * across
        geom([(*v, 0.012) for v in (a, b, c, d)], pavers, [[0, 1, 2], [0, 2, 3]])
        if k in (1, 5):
            plane(
                [(*v, 0.018) for v in (a, b, b + 0.18 * across, a + 0.18 * across)], "brick-paving"
            )
# Paint the red-brick courses on the measured ground. Extra floating
# quads create unpaired edges in the collision mesh and split the launch area.
court = np.array([[5.1, 10.7], [20.22, 10.48], [20.68, 40.72], [5.56, 40.94]])
q = materials["pavers"]
paving = np.asarray(atlas.crop((*np.floor(q[3]).astype(int), *np.ceil(q[1]).astype(int))))
tile = np.tile(paving, (6, 2, 1))
tile[:4, :] = tile[:, :4] = [149, 92, 72]
court_texture = np.tile(tile, (4, 3, 1))
h, w = court_texture.shape[:2]
dest = image_xy(court).astype(np.float32)
corner = np.floor(dest.min(axis=0)).astype(int)
size = tuple(np.ceil(dest.max(axis=0) - corner).astype(int))
transform = cv2.getPerspectiveTransform(
    np.float32([[0, h - 1], [w - 1, h - 1], [w - 1, 0], [0, 0]]), np.float32(dest - corner)
)
decor = cv2.warpPerspective(court_texture, transform, size, flags=cv2.INTER_LINEAR)
mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), transform, size)
atlas.paste(Image.fromarray(decor), tuple(corner), Image.fromarray(mask))
current = "lawn"
rim = np.array(orient(lawn, 1).exterior.coords[:-1])
q = materials["grass"]
s = (rim - rim.min(axis=0)) / np.ptp(rim, axis=0)
tri = mapbox_earcut.triangulate_float64(rim, np.array([len(rim)], dtype=np.uint32)).reshape(-1, 3)
geom(
    np.c_[rim, np.full(len(rim), 0.04)],
    q[0] + s[:, 0:1] * (q[1] - q[0]) + s[:, 1:2] * (q[3] - q[0]),
    tri,
)
for a, b in zip(rim, np.roll(rim, -1, axis=0), strict=True):
    quad_strip(a, b, -.05, .04, "grass")
band(rim, -.05, .08, .18, "brick-paving")

buildings = []
heights = {}
for k, (t, p) in areas.items():
    if "building" not in t or not campus.covers(p.representative_point()):
        continue
    current = k
    name = t.get("name", "")
    kind = t["building"]
    buildings.append({"osm": k, "name": name, "height_source": "estimate"})
    if roles[k] == "integrated":
        buildings[-1].update(facade="use inside existing wing", separate_shell=False)
        continue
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
    heights[k] = height

for building in buildings:
    current = k = building["osm"]
    if k not in heights:
        continue
    t, p = areas[k]
    height, mat = heights[k], building["wall_texture"]
    for pp in list(p.geoms) if p.geom_type == "MultiPolygon" else [p]:
        poly = wall_outline(pp, junctions)
        # Shallow angular changes along a single straight library wall must
        # not repeat the whole photographed front over each OSM vertex.
        if k == "549895317":
            poly = orient(pp.simplify(1.15, preserve_topology=True), 1)
        if roles[k] == "link":
            building.update(eaves_m=3.85, wall_texture="lintel",
                            facade="inferred covered link")
            link_roof(poly, 3.85)
            continue
        if k == "549926236":
            # The portico is open on both long sides. Its OSM footprint includes
            # the overhang, which must not become an opaque exterior wall.
            base = np.asarray(poly.minimum_rotated_rectangle.exterior.coords[:-1])
            axis = np.array([1.0, -0.008])
            span_axis = np.array([0.008, 1.0])
            center = np.array(poly.centroid.coords[0])
            stretch = base @ axis
            begin, end = stretch.min() - center @ axis, stretch.max() - center @ axis
            # Snap each pair inside the portico on both sides of the lane.
            for s in np.linspace(begin + 10, end - 10, 10):
                for depth in (-3.35, 3.35):
                    pt = center + s * axis + depth * span_axis
                    from shapely.geometry import Point

                    # A rectangular envelope includes empty corners and the
                    # road openings. Keep each footing beneath its own canopy.
                    if (not poly.buffer(-1.06).covers(Point(*pt))
                            or passages.distance(Point(*pt)) < 1.15):
                        continue
                    pillar = Point(*pt).buffer(1.05, quad_segs=4)
                    walls(orient(pillar, 1), height - 0.9, "cream", 12)
            for ring in [poly.exterior]:
                xy = np.array(ring.coords)
                for a, b in zip(xy[:-1], xy[1:], strict=True):
                    quad_strip(a, b, height - 0.9, height, "cream")
            soffit(poly, height - .9)
            surface(poly, height)
            continue
        if k == "550040540":
            building.update(wall_texture="grandstand", eaves_m=12.05)
            grandstand(poly)
            continue
        if mat == "shops":
            market(poly, height, k == "549895315")
            building["facade"] = "inferred arcade" if k == "549895315" else "inferred shops"
            continue
        if mat == "sports":
            gym(poly, height)
            building["wall_texture"] = "brick piers with glazed sides"
        elif mat == "library":
            library_walls(poly, height)
        elif mat == "north_teaching":
            teaching_walls(poly, height)
        else:
            facades(poly, height, mat)
            building["facade"] = "inferred street entrance and recessed bays"
        if mat in {"residence", "residential_college"} and poly.area > 100:
            pitched_roof(poly, height, 2.35, "tiles" if t["building"] == "dormitory" else None)
            continue
        if k not in ("549895317", "549926223"):
            surface(poly, height)
            continue
        ctr = np.array(poly.centroid.coords)[0]
        xy = np.array(poly.exterior.coords[:-1])
        if k == "549895317":
            inner = ctr + (xy - ctr) * 0.77
            roof_ring(xy, inner, height, height + 3.7, "tiles")
            for i, a in enumerate(xy):
                j = (i + 1) % len(xy)
                for at, width, rise in ((.20, .042, 2.35), (.50, .125, 3.5), (.80, .042, 2.35)):
                    gable = gable_faces(a, xy[j], inner[i], inner[j], height, 3.7, at, width, rise)
                    q = materials["gable"]
                    geom(gable[0], [q[0], q[1], (q[2] + q[3]) * .5], [[0, 1, 2]])
                    for flank in gable[1:]:
                        geom(flank, materials["tiles"][:3], [[0, 1, 2]])
            from shapely.geometry import Polygon

            surface(Polygon(inner), height + 3.7)
            theta = np.linspace(0, 2 * np.pi, 49)[:-1]
            unit = np.c_[np.cos(theta), np.sin(theta)]
            for j in range(9):
                a = j * np.pi / 18
                b = (j + 1) * np.pi / 18
                # The small glazed lantern has a radial metal grid.
                for beam in unit[::2]:
                    side = np.array([-beam[1], beam[0]]) * 0.052
                    p = ctr + beam * 11.82 * np.cos(a)
                    end = ctr + beam * 11.82 * np.cos(b)
                    h0 = height + 3.7 + 4.2 * np.sin(a)
                    h1 = height + 3.74 + 4.2 * np.sin(b)
                    plane(
                        [
                            (*(p - side), h0),
                            (*(p + side), h0),
                            (*(end + side), h1),
                            (*(end - side), h1),
                        ],
                        "cream",
                    )
                roof_ring(
                    ctr + unit * 11.8 * np.cos(a),
                    ctr + unit * 11.8 * np.cos(b),
                    height + 3.7 + 4.2 * np.sin(a),
                    height + 3.7 + 4.2 * np.sin(b),
                    "slate",
                )
        else:
            pitched_roof(poly, height, 2.3)

current = "sports"
court_shelter(areas["549895325"][1])

current = "tower"
tower = areas["549895309"][1]
cx, cy = tower.centroid.coords[0]
zscale = 57 / 5.633459699843461
corners = np.array([[-5.06, -5.06], [5.06, -5.06], [5.06, 5.06], [-5.06, 5.06]]) + [cx, cy]


def clock_wall(a, b, doorway):
    """One continuous elevation, with the sill and head cut into the wall."""
    direction = (b - a) / np.linalg.norm(b - a)
    back = np.array([-direction[1], direction[0]])
    middle = (a + b) * .5

    def point(x, depth=0.):
        return middle + direction * x + depth * back

    def panel(x0, x1, z0, z1):
        if z1 <= z0:
            return
        # Clip a continuous 8-course bond to the openings. Stretching one
        # texture into every residual strip would shear the courses at jambs.
        tex = materials["ashlar"]
        width, rise = 10.12 / 6, 3.24
        for i in range(math.floor((x0+5.06)/width), math.ceil((x1+5.06)/width)):
            start = i*width - 5.06
            x, end = max(start,x0), min(start+width,x1)
            for j in range(math.floor(z0/rise), math.ceil(z1/rise)):
                foot = j*rise
                z, head = max(foot,z0), min(foot+rise,z1)
                if end-x < .0001 or head-z < .0001:
                    continue
                span = [(x,z), (end,z), (end,head), (x,head)]
                uv = [tex[0]+(a-start)/width*(tex[1]-tex[0])+(h-foot)/rise*(tex[3]-tex[0])
                      for a, h in span]
                geom([(*point(a), h) for a, h in span], uv, [[0, 1, 2], [0, 2, 3]])

    def reveal(half, low, high, recess, mat):
        panel(-5.06, -half, low, high)
        panel(half, 5.06, low, high)
        front_left, front_right = point(-half), point(half)
        left, right = point(-half, recess), point(half, recess)
        quad_strip(front_left, left, low, high, "reveal")
        quad_strip(right, front_right, low, high, "reveal")
        plane([(*front_left, low), (*front_right, low), (*right, low), (*left, low)],
              "sandstone")
        plane([(*left, high), (*right, high), (*front_right, high), (*front_left, high)],
              "reveal")
        if mat == "oak":
            centre = point(0., recess)
            for p, q in ((left, centre), (centre, right)):
                quad_strip(p, q, low, high, mat)
            ledge(centre - .018*direction, centre + .018*direction,
                  .065, high - .01, .024, "embrasure")
            for side in (-1., 1.):
                grip = point(.143 * side, recess)
                ledge(grip - direction*.026, grip + direction*.026, 1., 1.74, .094, "brass")
        else:
            quad_strip(left, right, low, high, mat)
            ledge(front_left, front_right, low - .069, low, .081, "sandstone")

    bottom = -.055
    if doorway:
        reveal(1.14, bottom, 3.48, .315, "oak")
        bottom = 3.48
        # Three concentric stone rebates stop at the jambs. No belt crosses a door.
        for j in range(3):
            inner = 1.14 + j*.166
            outer = inner + .166
            height = 3.48 + j*.166
            depth = .085 + j*.074
            for start, end in ((-outer, -inner), (inner, outer)):
                ledge(point(start), point(end), -.055, height, depth, "sandstone")
            ledge(point(-outer), point(outer), height, height+.166, depth, "sandstone")
    for i in range(5):
        centre = 6.55 + 4.45*i
        panel(-5.06, 5.06, bottom, centre - .625)
        reveal(.323, centre - .625, centre + .625, .205, "embrasure")
        bottom = centre + .625
    panel(-5.06, 5.06, bottom, belt)
    for x in (-2.01, 2.01):
        for delta in (-.485, .335):
            ledge(point(x + delta), point(x + delta + .15), 4.34, belt-8.1, .105, "sandstone")
        for h in (4.19, belt-8.1):
            ledge(point(x-.485), point(x+.485), h, h+.15, .105, "sandstone")


belt = 3.408 * zscale
eave = 4.046 * zscale
band(corners, belt - 7.6, belt, .086, "sandstone")
for h, depth in ((belt - 7.64, .16), (belt - .27, .35), (eave - .32, .22)):
    band(corners, h, h + .28, depth, "sandstone")
for i in range(4):
    a, b = corners[i], corners[(i + 1) % 4]
    span_axis = b - a
    clock_wall(a, b, i != 2)
    # Raised surround aligns with the real dial. Use the least oblique
    # photographed face to cover the three hidden clock panels.
    ledge(a + span_axis * 0.204, a + span_axis * 0.796, belt - 6.82, belt - 0.84, 0.104, "dial")
    for fraction in (0, 0.91):
        ledge(a + span_axis * fraction, a + span_axis * (fraction + 0.09), 0, belt - 0.27, 0.21)
    for j in range(4):
        t = 0.13 + 0.74 * j / 3
        lo, hi = (0, 0.187) if j == 0 else ((0.813, 1) if j == 3 else (t - 0.057, t + 0.057))
        left, right = a + span_axis * lo, a + span_axis * hi
        ledge(left, right, belt, eave, 0.08)
        quad_strip(right, left, belt, eave, "cream")
        if j < 3:
            arch_bay(
                right,
                a + span_axis * (0.813 if j == 2 else t + 0.74 / 3 - 0.057),
                belt,
                eave - 2.0,
                eave,
            )
        ledge(left, right, eave - 2.24, eave - 1.94, 0.19)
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
    unobserved="north wall below 11.2 m and hidden belfry interior",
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
        plane([(*lft, low0), (*rgt, low1), (*rgt, high1 + 0.2), (*lft, high0 + 0.2)], "cream")
        inner = cross * side * 0.28
        # Rail on each edge, with a coping and separate upright piers.
        plane(
            [(*lft, high0 + 0.2), (*rgt, high1 + 0.2), (*rgt, high1 + 1), (*lft, high0 + 1)],
            "parapet",
        )
        plane(
            [
                (*(rgt - inner), high1),
                (*(lft - inner), high0),
                (*(lft - inner), high0 + 1),
                (*(rgt - inner), high1 + 1),
            ],
            "parapet",
        )
        plane(
            [
                (*lft, high0 + 1),
                (*rgt, high1 + 1),
                (*(rgt - inner), high1 + 1),
                (*(lft - inner), high0 + 1),
            ],
            "sandstone",
        )
        if j % 2 == 0:
            ledge(lft, lft + (rgt - lft) * 0.23, high0, high0 + 1.18, 0.09)
    points = [
        (*(xy0 - cross * w), arch(s0)),
        (*(xy0 + cross * w), arch(s0)),
        (*(xy1 + cross * w), arch(s1)),
        (*(xy1 - cross * w), arch(s1)),
    ]
    plane(points, "shadow")


# The main arch bridge is higher than the approach paths. Join its ends
# to grade with masonry steps, without changing span or arch centres.
for endpoint, outward in ((a, -axis), (b, axis)):
    side = np.array([-outward[1], outward[0]])
    for step in range(11):
        start = endpoint + outward * (.4 * step)
        stop = start + outward * .4
        z = 1.65 - (1.70 / 11) * step
        width = 3.72 - step * .13
        quad_strip(stop - side * width, stop + side * width, z - 1.70 / 11, z, "cream")
        plane([(*(point + side * w), z) for point, w in
               [(start, -width), (stop, -width), (stop, width), (start, width)]], "sandstone")
        for sign in (-1, 1):
            u, v = start + side * sign * width, stop + side * sign * width
            quad_strip(*((v, u) if sign > 0 else (u, v)), -.055, z, "cream")

# Follow each tagged bridge centreline and offset its bends on both sides.
# Water and dry ground meet at one boundary rather than two coplanar sheets.
current = "crossings"
for key in crossings:
    line = lines[key][1]
    width = 1.4 if lines[key][0]["highway"] == "footway" else 3.25
    pts = np.asarray(line.coords)
    direction = np.diff(pts, axis=0)
    direction /= np.linalg.norm(direction, axis=1)[:, None]
    normals = np.c_[-direction[:, 1], direction[:, 0]]
    left = np.vstack([normals[0], normals])
    right = np.vstack([normals, normals[-1]])
    offset = (left + right) * width / (1 + (left * right).sum(axis=1))[:, None]
    for i, (start, end) in enumerate(zip(pts[:-1], pts[1:], strict=True)):
        a, b = start - offset[i], end - offset[i + 1]
        d, e = start + offset[i], end + offset[i + 1]
        plane([(*p, .23) for p in (a, b, e, d)], "steel" if width > 2 else "sandstone")
        for u, v in ((a, b), (e, d)):
            quad_strip(u, v, -.055, .23, "shadow")
            ledge(u, v, .23, .46, .13, "cream")
            ledge(u, v, 1.12, 1.21, .09, "steel")
            for j in range(n := math.ceil(np.linalg.norm(v - u) / 1.85)):
                point = u + (v - u) * (j + .5) / n
                delta = (v - u) * .044 / np.linalg.norm(v - u)
                ledge(point - delta, point + delta, .46, 1.12, .08, "steel")
    for start, end, outward in [(pts[0], offset[0], -direction[0]),
                                (pts[-1], -offset[-1], direction[-1])]:
        outer = start + outward * 2.35
        plane([(*(start + end), .23), (*(outer + end), -.05),
               (*(outer - end), -.05), (*(start - end), .23)], "steel")

current = "lake"
lake = areas["r7852206"][1]
q = materials["water"]
for piece in getattr(water, "geoms", [water]):
    piece = orient(piece, 1)
    rings = [np.array(r.coords[:-1]) for r in [piece.exterior, *piece.interiors]]
    xy = np.vstack(rings)
    tri = mapbox_earcut.triangulate_float64(
        xy, np.cumsum([len(r) for r in rings], dtype=np.uint32)
    ).reshape(-1, 3)
    st = (xy - xy.min(axis=0)) / np.ptp(xy, axis=0)
    geom(np.c_[xy, np.full(len(xy), -.026)],
         q[0] + st[:, :1] * (q[1] - q[0]) + st[:, 1:] * (q[3] - q[0]), tri)
    # Continuous, mitred coping on the main lake. Low channels get a
    # shallow bank. Leave the approach to each crossing unobstructed.
    main = piece.intersects(lake)
    for ring in rings:
        for a, b in zip(ring, np.roll(ring, -1, axis=0), strict=True):
            quad_strip(b, a, -.055, -.026, "cream")
    if not main:
        continue
    rim = piece.difference(piece.buffer(-.33, join_style="mitre"))
    rim = rim.difference(unary_union([*crossings.values(), passages,
                                     lines["550040537"][1].buffer(4.1)]))
    for bank in getattr(rim, "geoms", [rim]):
        if bank.geom_type != "Polygon" or bank.area < .002:
            continue
        bank = orient(bank, 1)
        for edge in (bank.exterior, *bank.interiors):
            for a, b in zip(edge.coords[:-1], edge.coords[1:], strict=True):
                quad_strip(a, b, -.026, .16, "cream")
        edges = [np.asarray(r.coords[:-1]) for r in (bank.exterior, *bank.interiors)]
        corners = np.vstack(edges)
        indices = mapbox_earcut.triangulate_float64(
            corners, np.cumsum(list(map(len, edges)), dtype=np.uint32)
        ).reshape(-1, 3)
        for ids in indices:
            geom([(*p, .16) for p in corners[ids]], materials["cream"][:3], [[0, 1, 2]])

# Locate crowns only where a green radiometric peak is surrounded by darker
# vegetation. Reject sports fields, roofs and open water before adding geometry.
study_vegetation = campus.difference(
    unary_union(
        [
            p.buffer(1.5)
            for t, p in areas.values()
            if "building" in t
            or t.get("natural") == "water"
            or surface_parking(t)
            or t.get("highway") == "pedestrian"
            or t.get("leisure") in ("pitch", "track")
        ] + [passages.buffer(.9), lines["550040537"][1].buffer(5.2),
             *[p.buffer(1.) for p in crossings.values()]]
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


# Close the crown at both poles. A ring left open shows sky at
# street level and the trunk from directly above.
def crown_cap(crown, top, radius, unit):
    center = crown.mean(axis=0)
    center[2] += (.04 if top else -.04) * radius
    indices = [[k, (k + 1) % 8, 8] for k in range(8)]
    q = materials["leaves"]
    tex = (q[0] + q[2]) * .5 + .47 * (q[2] - q[0]) * unit
    geom(np.vstack((crown, center)), np.vstack((tex, (q[0] + q[2]) * .5)),
         indices if top else np.array(indices)[:, ::-1])


def bough(bottom, top, base_radius, tip_radius, sides):
    # Radius tapers from the foot to the fork. Both ends meet wood or foliage.
    angles = np.arange(sides) * (2 * np.pi / sides)
    normal = np.c_[np.cos(angles), np.sin(angles), np.zeros(sides)]
    lo = np.asarray(bottom) + base_radius * normal
    hi = np.asarray(top) + tip_radius * normal
    for i in range(sides):
        plane([lo[i-1], lo[i], hi[i], hi[i-1]], "bark")


# Resolve contacts before the independent vegetation pass. Both the visual
# mesh and the collider use these same triangles, with no displaced overlays.
vs, uvs, faces, groups = trim_surfaces(vs, uvs, faces, groups)
current = "canopy"
tree_count = 0
trees = []
theta = np.arange(8) * np.pi / 4
occupied = set()
# Measure the maximum crown envelope before generating leaves or contact shadows.
sites = tree_points(x, y)
solid = unary_union([p for t, p in areas.values()
                     if "building" in t or surface_parking(t)
                     or t.get("leisure") in {"pitch", "track"}] +
                     [water, ground_patch, Polygon(court), *crossings.values(),
                      lines["550040537"][1].buffer(4.28)])
clearance = np.minimum(distance(sites, solid) - .55, distance(sites, passages) - .16)
for idx in np.argsort(-score[v, u]):
    xo, yo, uu, vv = x[idx], y[idx], u[idx], v[idx]
    cell = (int(xo // 15), int(yo // 15))
    # A canopy peak in the plaza can come from a shadow or the aerial
    # building parallax. Keep an open path at the photographed south doors.
    if (-49 < xo < -15 and -24 < yo < 6
            or ground_patch.distance(Point(xo, yo)) < 1.6
            or Polygon(court).distance(Point(xo, yo)) < 1.6):
        continue
    if cell in occupied or clearance[idx] < 1.22:
        continue
    occupied.add(cell)
    radius = min(float(clearance[idx]), float(np.clip(2 + 0.14 * score[vv, uu], 2.1, 4.0)))
    detailed = -250 < xo < 44 and -141 < yo < 97
    rng = np.random.default_rng([int(uu), int(vv)])
    height = max(2., radius) * rng.uniform(1.91, 2.39)
    center = np.array([xo, yo])
    unit = np.c_[np.cos(theta + 0.4 * math.sin(xo)), np.sin(theta + 0.4 * math.sin(xo))]
    trees.append([xo, yo, radius, height])
    widths = rng.uniform(.81, 1., size=(8, 1))
    aspect = np.array([1., rng.uniform(.72, 1.)])
    form = rng.random()
    lean = unit[int(rng.integers(8))] * rng.uniform(.03, .16)
    rings = []
    for level, f in enumerate((.24, .69+.22*form, 1., .52+.31*form, .054)):
        offset = unit * widths * aspect * f + lean * (level - 1) / 3.
        limit = np.maximum(1., np.linalg.norm(offset, axis=1)[:, None])
        rings.append(center + radius * offset / limit)
    elevations = np.array([.30, .49, .695, .883, 1])[:, None] * height
    elevations += rng.uniform(-.043, .043, size=(5, 1)) * height
    elevations = elevations + rng.uniform(-.031, .031, size=(5, 8)) * height
    bough((*center, -.064), (*center, height*.48), .09+.014*height, .093, 6)
    for branch in (unit[0], unit[4]):
        tip = center + branch * radius * .26
        bough((*center, .28*height), (*tip, .576*height), .078, .042, 3)
    if detailed:
        # Small irregular clusters break up the silhouette without growing
        # the footprint into a road or water. Seed by source pixel.
        for j in range(12):
            angle = j * 2.4 + xo
            c = center + radius * (0.565 if j < 8 else 0.29) * np.array(
                [math.sin(angle), math.cos(angle)]
            )
            r = radius * (0.36 if j < 8 else 0.42)
            z = height * (0.54 + 0.34 * j / 12 + rng.uniform(-0.07, 0.07))
            if j == 8:
                # Join the stem to the outer clusters from every viewing angle.
                c, r, z = center, radius * .535, height * .58
            unit_leaf = unit * rng.uniform(0.72, 1.13, size=(8, 1))
            bands = [
                np.c_[c + unit_leaf * r * scale, z + r * (dz + rng.uniform(-0.09, 0.09, 8))]
                for scale, dz in [(0.06, -1), (0.95, -0.32), (0.82, 0.55), (0.04, 0.97)]
            ]
            crown_cap(bands[0], False, radius, unit)
            crown_cap(bands[-1], True, radius, unit)
            for lower, upper in zip(bands, bands[1:], strict=False):
                for k in range(8):
                    n = (k + 1) % 8
                    plane([lower[k], lower[n], upper[n], upper[k]], "leaves")
        tree_count += 1
        continue
    for band in (0, -1):
        crown_cap(np.c_[rings[band], elevations[band]], band == -1, radius, unit)
    for j in range(4):
        for k in range(8):
            following = (k + 1) % 8
            pts = [
                (*rings[j][k], elevations[j, k]),
                (*rings[j][following], elevations[j, following]),
                (*rings[j + 1][following], elevations[j + 1, following]),
                (*rings[j + 1][k], elevations[j + 1, k]),
            ]
            tex = materials["leaves"]
            x0 = k % 3 / 3 + ((xo % 3) * 0.030)
            y0 = j / 4
            uv = [
                tex[0] + (tex[1] - tex[0]) * s + (tex[3] - tex[0]) * t
                for s, t in [(x0, y0), (x0 + 0.23, y0), (x0 + 0.23, y0 + 0.25), (x0, y0 + 0.25)]
            ]
            geom(pts, uv, [[0, 1, 2], [0, 2, 3]])
    tree_count += 1
def street_texture():
    """Baked low-frequency paving for the sensor, on the existing measured ground plane."""
    extent = 3072
    scale = 8
    layers = []

    def draw(shape, value):
        for part in getattr(shape, "geoms", [shape]):
            if part.geom_type == "Polygon" and not part.is_empty:
                rings = [np.rint(image_xy(r.coords)*scale - .5).astype("int32")
                         for r in (part.exterior, *part.interiors)]
                ys = rings[0][:, 1]
                layers.append((ys.min(), ys.max(), rings, value))

    for tags, shape in areas.values():
        if tags.get("highway") == "pedestrian":
            draw(shape, 2 if tags.get("surface") == "asphalt" else 1)
    for tags, shape in areas.values():
        if (tags.get("landuse") in {"grass", "forest"}
                or tags.get("natural") in {"grassland", "wood"}):
            draw(shape, 4)
    for _, foot, shape in sorted(corridors, key=lambda c: not c[1]):
        draw(shape, 1 if foot else 2)
    for key, (tags, shape) in areas.items():
        if ((roles.get(key) == "building" and key != "549926236")
                or tags.get("leisure") in {"track", "pitch"}):
            draw(shape, 0)
    draw(water, 0)
    draw(areas["549895325"][1], 3)
    draw(Polygon(court), 0)
    draw(ground_patch, 0)
    # Integrate coverage independently by surface. Averaging categorical
    # IDs would turn a path/lawn boundary into a strip of asphalt or water.
    aerial = np.array(atlas.crop((0, 0, extent, extent)))
    colours = [[189, 177, 157], [119, 118, 115], [64, 117, 146], [114, 138, 81]]
    rng = np.random.default_rng(42)
    for y in range(0, extent, 128):
        tile = aerial[y:y+128]
        h = len(tile)
        mask = np.zeros((h*scale, extent*scale), np.uint8)
        for top, bottom, rings, value in layers:
            if bottom >= y*scale and top < (y+h)*scale:
                cv2.fillPoly(mask, rings, value, offset=(0, -y*scale))
        raw = tile.astype(np.float32)
        result = raw.copy()
        for idx, colour in enumerate(colours, 1):
            alpha = cv2.resize(cv2.compare(mask, idx, cv2.CMP_EQ), (extent, h),
                               interpolation=cv2.INTER_AREA).astype(np.float32) / 255
            rows, cols = np.nonzero(alpha)
            tone = rng.normal(0, 3.5, size=(len(rows), 1))
            if idx != 4:
                tone += 9 * (1 - alpha[rows, cols, None])
            result[rows, cols] += alpha[rows, cols, None] * .87 * (
                colour + tone - raw[rows, cols])
        tile[:] = np.clip(result, 0, 255)
    # Paint the at-grade stone surround where the aerial contains the
    # displaced shadow of the clock, and the oval at its mapped centre.
    # Change only the ground atlas. Keep the original survey untouched.
    def patch(x, y, w, h):
        left, top = np.floor(image_xy([[x-w, y+h]])[0]).astype(int)
        end, bottom = np.ceil(image_xy([[x+w, y-h]])[0]).astype(int)
        j, i = np.mgrid[top:bottom, left:end] + .5
        xx, yy = inverse.transform(ortho["west"]+i*ortho["projected_m_per_pixel"],
                                   ortho["north"]-j*ortho["projected_m_per_pixel"])
        return aerial[top:bottom, left:end], xx-x, yy-y

    base, east, north = patch(cx, cy, 12, 12)
    radius = np.maximum(np.abs(east), np.abs(north))
    tone = np.random.default_rng(147).normal(1., .026, radius.shape)
    tone *= .79 + .21*np.clip((radius-5.)/1.5, 0, 1)
    blend = np.clip((10.-radius)*.6, 0., 1.)[..., None]
    base[:] = base*(1.-blend) + blend*tone[..., None]*[206, 194, 171]
    # Grey setts flanked by warm brick in station 160. Leave the
    # adjoining planted squares and the service crossing untouched.
    walk, east, north = patch(43., -25.5, 35., 9.)
    mask = np.minimum(33.-np.abs(east), 7.35-np.abs(north))
    kerb = np.clip((np.abs(north+.012*east)-2.58)/.35+.5, 0, 1)[..., None]
    laid = (1.-kerb)*[115, 119, 117] + kerb*[170, 99, 70]
    fade = np.clip(mask+.46, 0, 1)[..., None]
    grain = np.random.default_rng(160).normal(1., .034, fade.shape)
    walk[:] = np.clip((1.-fade)*walk+fade*laid*grain, 0, 255)
    field, x, y = patch(49.26, 298.3, 52, 88)
    x, y = x-.0049*y, y+.0049*x
    arc = np.hypot(x, np.maximum(0., np.abs(y)-41.5))
    distance = 43.2 - arc
    apron = (x < 0.) & (x > -49.) & (np.abs(y)<67.)
    rubber = (distance >= 0) | apron
    grass = (np.abs(x)<33.44) & (np.abs(y)<54.5) & (distance>9.76)
    tone = np.random.default_rng(325).normal(1., .028, arc.shape)
    lane = (distance >= 0) & (distance <= 9.76)
    tone += lane * np.maximum(0., .22 - np.abs(distance/1.22-np.round(distance/1.22)))
    field[rubber] = tone[rubber, None]*[161, 78, 63]
    tone = .96 + .045*np.cos(y*.53) + .45*(tone-1.)
    field[grass] = tone[grass, None]*[113, 146, 79]
    atlas.paste(Image.fromarray(aerial), (0, 0))


street_texture()
atlas.save(OUT / "texture.jpg", quality=97, subsampling=0)
with (OUT / "surface.obj").open("w") as f:
    for v in vs:
        f.write("v {:.5f} {:.5f} {:.5f}\n".format(*tuple(v)))
    for u, v in uvs:
        f.write(f"vt {u / atlas.width:.8f} {1 - v / atlas.height:.8f}\n")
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
w.find("light/direction").text = "-.383 .322 -.865"
world.write(OUT / "scene.sdf")
export(OUT)
world = E.parse(OUT / "scene.sdf")
w = world.find("world")
w.find("scene/ambient").text = ".69 .74 .80 1"
w.find("light/diffuse").text = "0.95 0.93 0.90 1"
collision = E.SubElement(w.find("model/link"), "collision", name="campus_surface")
E.SubElement(E.SubElement(E.SubElement(collision, "geometry"), "mesh"), "uri").text = "surface.dae"
world.write(OUT / "scene.sdf", encoding="utf-8", xml_declaration=True)
lake = areas["r7852206"][1]
library_poly = areas["549895317"][1]
metrics = dict(
    origin_lon_lat=origin,
    atlas_size=list(atlas.size),
    reconstruction="Local photo projections on OSM outlines; no trained radiance field",
    assumptions=[
        "Opaque water at nominal datum, seasonal channels shown wet",
        "Tour 160 informs storefronts and paving. Shop bays, arches and roof pitches are inferred.",
        "Roof tones and panel seams are inferred, not projected from ground imagery.",
        "Secondary deck widths and railings inferred from tagged bridge paths",
        "Narrow links inferred as covered passages with estimated posts",
        "Deep street crossings suggest closed entrances, not traversable interiors",
        "Bicycle parking within the first college is a use, not a second shell",
        "Pitched roof ridges follow inset wing outlines",
        "Stations 184 and 211 inform the gym frontage, side glazing, and grandstand",
        "Twin court vaults and ribs inferred from the aerial. Court colours from station 214",
        "Stand seats, portico and court ceilings and structural thicknesses are inferred",
        "Stations 117/137 guide residential bays. Floor count and unseen walls are estimated",
        "Inferred library side bays and mouldings",
        "Obscured south entrance details estimated from adjacent stone and opposite jambs",
        "Estimated arch profile, parapet and belfry depths",
        "Clock texture shared on four elevations",
        "Teaching blocks use stone podiums and paired windows inferred from station 095",
        "Recesses and entrances estimated by building use and nearest mapped street",
        "Ground-level paths use OSM widths or functional class estimates",
        "Court paving alignment and course spacing inferred from the tour",
    ],
    bounds=list(campus.bounds),
    closed_plaza=True,
    mapped_buildings=len(buildings),
    standalone_buildings=sum(r == "building" for r in roles.values()),
    covered_links=sum(r == "link" for r in roles.values()),
    secondary_crossings=len(crossings),
    geometric_triangles=len(faces),
    mapped_corridors=len(corridors),
    wall_segments=sum(
        len(r.coords) - 1 for item in buildings for original in [areas[item["osm"]][1]]
        for poly in getattr(original, "geoms", [original]) for r in (poly.exterior, *poly.interiors)
    ),
    estimated_canopies=tree_count,
    campus_boundary_osm_way="549787945",
    tower_to_library_centroids_m=tower.centroid.distance(library_poly.centroid),
    tower_center_to_nearest_lake_water_polygon_m=tower.centroid.distance(lake),
    bridge_m=length,
    tower_height_m=57,
    imagery=ortho,
    materials=material_sources,
    material_texels=material_sizes,
    material_bounds={k: [*q[3], *q[1]] for k, q in materials.items()},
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
    trees=np.asarray(trees, dtype=np.float32),
)
print(len(buildings), len(faces), flush=True)
