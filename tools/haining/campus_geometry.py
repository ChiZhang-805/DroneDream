"""Local ENU-like metre grid from OSM WGS84 nodes, with multipolygon holes."""

import os

from haining_paths import STUDY

os.environ.update(OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="")
import xml.etree.ElementTree as ET

import numpy as np
from pyproj import CRS, Transformer
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import polygonize, unary_union

HERE = STUDY
CACHE = HERE.parents[2] / "Caches/maps/campus/haining"
OUT = HERE / "gazebo/campus"


def shared_walls(footprints):
    """Keep exact OSM endpoints where a second building uses the reverse edge."""
    owners = {}
    junctions = set()
    shared = {}
    for name, poly in footprints:
        for part in getattr(poly, "geoms", [poly]):
            part = orient(part, 1)
            for ring in (part.exterior, *part.interiors):
                for a, b in zip(ring.coords[:-1], ring.coords[1:], strict=True):
                    other = owners.get((b, a))
                    if other is not None and other != name:
                        junctions.update((a, b))
                        shared[a, b] = other
                        shared[b, a] = name
                    owners[a, b] = name
    return shared, junctions


def band_corners(points, active, depth):
    """Join adjacent bands at the intersection of their offset wall lines."""
    points = np.asarray(points, dtype=float)
    edge = np.roll(points, -1, axis=0) - points
    length = np.linalg.norm(edge, axis=1)
    outward = np.column_stack((edge[:, 1], -edge[:, 0])) / np.maximum(length[:, None], 1e-9)
    before = np.roll(outward, 1, axis=0)
    scale = 1 + np.sum(before * outward, axis=1)
    offset = depth * (before + outward) / np.maximum(scale[:, None], 1e-9)
    # Stop at openings and very short returns. A sharp corner must not
    # produce a spike or reverse either of its neighbours.
    limit = np.minimum(length, np.roll(length, 1)) * .48
    joined = (np.asarray(active, bool) & np.roll(active, 1) & (scale > .15) &
              (np.linalg.norm(offset, axis=1) < limit))
    shift = depth * outward
    start = points + np.where(joined[:, None], offset, shift)
    end = np.roll(points, -1, axis=0) + np.where(
        np.roll(joined, -1)[:, None], np.roll(offset, -1, axis=0), shift)
    return start, end, joined


def wall_outline(poly, junctions, tolerance=.3):
    reduced = poly.simplify(tolerance, preserve_topology=True)
    if not junctions:
        return orient(reduced, 1)

    def ring_points(ring, simplified):
        corners = set(simplified.coords)
        return [p for p in ring.coords[:-1] if p in corners or p in junctions]

    if len(poly.interiors) != len(reduced.interiors):
        return orient(poly, 1)
    rings = [ring_points(a, b) for a, b in zip(poly.interiors, reduced.interiors, strict=True)]
    shape = Polygon(ring_points(poly.exterior, reduced.exterior), rings)
    return orient(shape if shape.is_valid else poly, 1)


def trim_surfaces(vertices, pixels, faces, groups):
    """Clip later, co-facing masonry against earlier faces in the same plane.

    Work in metres before OBJ rounding. The dominant projection is invertible,
    so cuts retain the original winding, elevations and texture coordinates.
    Keep opposite sides of party walls and genuinely offset layers separate.
    """
    import shapely as sh

    xyz = np.asarray(vertices, dtype=float)
    uv = np.asarray(pixels, dtype=float)
    ids = np.asarray(faces) - 1
    tri = xyz[ids]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    axes = np.abs(normal).argmax(axis=1)
    keep = np.ones(len(ids), dtype=bool)
    added, mapped, labels = [], [], []
    for axis in range(3):
        subset = np.flatnonzero(axes == axis)
        if not len(subset):
            continue
        flat = np.delete(tri[subset], axis, axis=2)
        planes = sh.polygons(flat)
        tree = sh.STRtree(planes)
        clips = {}
        for start in range(0, len(planes), 1024):
            a, b = tree.query(planes[start:start + 1024])
            a += start
            take = a > b
            a, b = a[take], b[take]
            i, j = subset[a], subset[b]
            aligned = np.sum(normal[i] * normal[j], axis=1) > 1 - 1e-6
            a, b = a[aligned], b[aligned]
            i, j = subset[a], subset[b]
            # End caps can be a few hundredths of a millimetre off the
            # plane of a neighbouring wing. Check all three corners.
            delta = tri[i] - tri[j, :1]
            gap = np.max(np.abs(np.einsum("ijk,ik->ij", delta, normal[j])), axis=1)
            a, b = a[gap < .00015], b[gap < .00015]
            overlap = sh.area(sh.intersection(planes[a], planes[b])) > 1e-6
            for left, right in zip(a[overlap], b[overlap], strict=True):
                clips.setdefault(left, []).append(right)
        for left, blockers in sorted(clips.items()):
            i = subset[left]
            keep[i] = False
            region = planes[left].difference(sh.union_all(planes[sorted(blockers)]))
            region = region.simplify(.0001, preserve_topology=False)
            if region.is_empty:
                continue
            parts = sh.get_parts(sh.constrained_delaunay_triangles(region))
            parts = parts[sh.area(parts) > 1e-6]
            if not len(parts):
                continue
            pieces = sh.get_coordinates(parts).reshape(-1, 4, 2)[:, :3]
            basis = flat[left, 1:] - flat[left, :1]
            coeff = (pieces - flat[left, 0]) @ np.linalg.inv(basis)
            weights = np.concatenate((1 - coeff.sum(axis=2, keepdims=True), coeff), axis=2)
            backwards = np.linalg.det(weights) < 0
            weights[backwards] = weights[backwards, ::-1]
            points = weights @ tri[i]
            # Reject cuts too narrow to survive both OBJ rounding and
            # 32-bit GPU coordinates. Retain the parent UV transform.
            edges = points - np.roll(points, 1, axis=1)
            area = np.linalg.norm(np.cross(edges[:, 0], edges[:, 1]), axis=1)
            valid = area > .0001 * np.linalg.norm(edges, axis=2).max(axis=1)
            added.extend(points[valid])
            mapped.extend(weights[valid] @ uv[ids[i]])
            labels.extend([groups[i]] * int(valid.sum()))
    new_ids = np.arange(len(xyz), len(xyz) + len(added)*3).reshape(-1, 3)
    xyz = np.vstack((xyz, np.asarray(added).reshape(-1, 3)))
    uv = np.vstack((uv, np.asarray(mapped).reshape(-1, 2)))
    ids = np.vstack((ids[keep], new_ids))
    names = np.concatenate((np.asarray(groups)[keep], labels))
    # A cut on one side of a narrow ledge may introduce a new T junction
    # on the other. Stop as soon as the exported seams are stable.
    for _ in range(3):
        joined = split_edges(xyz, uv, ids, names)
        if joined is None:
            break
        xyz, uv, ids, names = joined
    # A tiny clipping remnant can sample just one line of a solid colour
    # swatch after COLLADA rounding. Keep a subpixel footprint on that swatch.
    patch = uv[ids]
    ab = patch[:, 1:] - patch[:, :1]
    span = np.linalg.norm(ab, axis=2).max(axis=1)
    thin = abs(np.linalg.det(ab)) < span * .014
    if thin.any():
        # New vertices isolate the correction from neighbouring large faces.
        fixed = patch[thin].copy()
        sides = np.roll(fixed, -1, axis=1) - fixed
        k = np.linalg.norm(sides, axis=2).argmax(axis=1)
        row = np.arange(len(k))
        line = sides[row, k]
        n = line[:, ::-1] * [-1, 1]
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1.e-9)
        mid = fixed[row, (k + 2) % 3]
        sign = np.sign(np.sum(n * (mid - fixed[row, k]), axis=1))
        fixed[row, (k + 2) % 3] += n * (.024 * sign[:, None])
        extra = ids[thin].ravel()
        ids[thin] = len(xyz) + np.arange(len(extra)).reshape(-1, 3)
        xyz = np.vstack((xyz, xyz[extra]))
        uv = np.vstack((uv, fixed.reshape(-1, 2)))
    used, remap = np.unique(ids, return_inverse=True)
    return list(xyz[used]), list(uv[used]), list(remap.reshape(-1, 3) + 1), list(names)


def split_edges(points, tex, indices, labels):
    """Resolve T junctions visible after OBJ and float32 coordinate rounding."""
    import shapely as sh

    tri = points[indices]
    horizontal = np.flatnonzero(np.ptp(tri[:, :, 2], axis=1) < 1.e-8)
    # Detect in the exported coordinates. Rounding one point in the middle
    # of an 80 m eave can move it off the long edge by a fraction of a mm.
    out = np.round(tri[horizontal], 5).astype(np.float32).astype(float)
    flat = sh.polygons(out[:, :, :2])
    a, b = sh.STRtree(flat).query(flat)
    facing = sh.is_ccw(sh.get_exterior_ring(flat))
    same = (a < b) & (out[a, 0, 2] == out[b, 0, 2]) & (facing[a] == facing[b])
    a, b = a[same], b[same]
    joins = sh.area(sh.intersection(flat[a], flat[b])) > .0001
    if not joins.any():
        return None
    cuts = {}
    for left, right in zip(a[joins], b[joins], strict=True):
        # Clip the face containing the T endpoint, so both sides use that
        # exact endpoint rather than synthesising a second rounded corner.
        if sh.contains_xy(flat[right], *out[left, :, :2].T).any():
            left, right = right, left
        cuts.setdefault(left, []).append(right)
    vertices, pixels = list(points), list(tex)
    keep = np.ones(len(indices), dtype=bool)
    faces, groups = [], []
    for left, others in sorted(cuts.items()):
        i = horizontal[left]
        region = flat[left].difference(sh.union_all(flat[sorted(others)]))
        parts = sh.get_parts(sh.constrained_delaunay_triangles(region))
        basis = out[left, 1:, :2] - out[left, 0, :2]
        for part in parts:
            ring = sh.get_coordinates(part)[:3]
            if part.area < .00005 * part.length:
                continue
            xy = (ring - out[left, 0, :2]) @ np.linalg.inv(basis)
            weights = np.column_stack((1 - xy.sum(axis=1), xy))
            if np.linalg.det(weights) < 0:
                weights, ring = weights[::-1], ring[::-1]
            start = len(vertices)
            faces.append([start, start+1, start+2])
            groups.append(labels[i])
            vertices.extend(np.column_stack((ring, np.full(3, tri[i, 0, 2]))))
            pixels.extend(weights @ tex[indices[i]])
        keep[i] = False
    faces = np.vstack((indices[keep], np.asarray(faces, dtype=int).reshape(-1, 3)))
    return np.asarray(vertices), np.asarray(pixels), faces, np.concatenate((labels[keep], groups))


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


def streets(lines):
    """At-grade mapped corridors shared by the aerial texture, paving and tree exclusions."""
    widths = dict(steps=2, footway=2.3, cycleway=2.6, pedestrian=4, service=4,
                  living_street=5, residential=6, tertiary=8, secondary=10, primary=12)
    for key, (tags, line) in lines.items():
        kind = tags.get("highway")
        if (kind not in widths or tags.get("area") == "yes" or tags.get("layer", "0") != "0"
                or tags.get("bridge", "no") != "no" or tags.get("tunnel", "no") != "no"):
            continue
        try:
            width = float(tags.get("width", widths[kind]))
        except (TypeError, ValueError):
            width = widths[kind]
        if not .6 <= width <= 24:
            width = widths[kind]
        foot = kind in {"steps", "footway", "cycleway", "pedestrian"}
        yield key, foot, line.buffer(width / 2, quad_segs=4)


def surface_parking(tags):
    """Only an exposed car park displaces walks and planting at street level."""
    return (tags.get("amenity") == "parking"
            and tags.get("parking") not in {"underground", "multi-storey"}
            and tags.get("location") != "underground" and tags.get("layer", "0") == "0")


def building_roles(areas, campus):
    """Separate uses inside an existing building and narrow links from standalone wings."""
    outlines = {k: p for k, (t, p) in areas.items()
                if "building" in t and campus.covers(p.representative_point())}
    for key, poly in outlines.items():
        tags = areas[key][0]
        role = "building"
        if tags.get("amenity") == "bicycle_parking" and any(
            other != key and p.area > poly.area and p.intersection(poly).area > poly.area * .98
            for other, p in outlines.items()
        ):
            role = "integrated"
        elif poly.area < 55 and "building:levels" not in tags and poly.buffer(-1.6).is_empty:
            contacts = sum(other != key and p.area > poly.area and
                           p.boundary.intersection(poly.boundary).length > .8
                           for other, p in outlines.items())
            if contacts >= 2:
                role = "link"
        yield key, role


def street_entries(poly, paths):
    """Use deep crossings as evidence for closed doors, never for a flight opening."""
    from shapely import get_parts

    core = poly.buffer(-1.1)
    if core.is_empty:
        return []
    return [point for line in paths if line.intersects(core)
            for part in get_parts(line.intersection(poly))
            if part.geom_type == "LineString" and part.intersection(core).length > 1
            for point in get_parts(part.boundary) if point.distance(poly.boundary) < .01]


def entry_bays(span, pitch, centre):
    """Keep jambs on the same columns on all floors, even near a return."""
    half = min(.5 * pitch, centre, span - centre)
    left, right = centre - half, centre + half
    before = round(left / pitch)
    after = round((span - right) / pitch)
    cuts = np.r_[np.linspace(0., left, before + 1)[:-1], left if before else 0.,
                 right if after else span, np.linspace(right, span, after + 1)[1:]]
    return cuts, before


def band_spans(a, b, c, d, gap, start, end):
    """Interrupt a belt course at the jambs, preserving mitred ends."""
    if gap is None:
        return [(a, b, c, d, start, end)]
    left, right = gap
    axis = b - a
    normal = np.array([axis[1], -axis[0]]) / np.linalg.norm(axis)
    offset = normal * np.dot(c - a, normal)
    return [(a, left, c, left + offset, start, True),
            (right, b, right + offset, d, True, end)]


def roof_frame(poly):
    """Use one oriented metric frame for all roof planes of a building."""
    edge = np.diff(np.asarray(poly.exterior.coords), axis=0)
    axis = edge[np.argmax(np.linalg.norm(edge, axis=1))]
    axis = axis / np.linalg.norm(axis)
    if axis[np.argmax(np.abs(axis))] < 0:
        axis = -axis
    basis = np.column_stack((axis, [-axis[1], axis[0]]))
    projected = np.asarray(poly.exterior.coords) @ basis
    # Retain true aspect even on a very long or concave roof.
    span = max(32., float(np.ptp(projected, axis=0).max()) + .1)
    return basis / span, (projected.min(0) + projected.max(0)) / (2*span)


def gable_faces(a, b, inside_a, inside_b, base, rise, center, width, height):
    """Join a triangular dormer to its own sloping roof, even on an oblique hip."""
    span = b - a
    mid = a + span * center
    inset = inside_a + (inside_b - inside_a) * center
    top = base + height
    apex = (*mid, top)
    back = (*(mid + (inset - mid) * (height / rise)), top)
    left, right = ((*p, base) for p in (mid - span * width, mid + span * width))
    return [(left, right, apex), (left, apex, back), (right, back, apex)]


def roof_slopes(footprint, run, rise):
    """Inset each wing independently. Never stretch a concave plan towards its centroid."""
    from shapely import constrained_delaunay_triangles, get_parts

    inner = footprint.buffer(-run, join_style="mitre")
    if inner.is_empty:
        return [], [footprint], 0.
    crest = inner.boundary
    slopes = []
    for face in get_parts(constrained_delaunay_triangles(footprint.difference(inner))):
        xy = np.array(face.exterior.coords[:3])
        if not face.exterior.is_ccw:
            xy = xy[::-1]
        heights = np.array([rise if crest.distance(point) < 1.e-6 else 0.
                            for point in map(Point, xy)])
        slopes.append(np.column_stack((xy, heights)))
    return slopes, list(get_parts(inner)), rise


def waterways(areas, lines, boundary, passages):
    """Retain surveyed islands and dry causeways. Tagged spans have a separate deck."""
    from shapely import set_precision

    wet = unary_union([p for tags, p in areas.values()
                       if tags.get("natural") == "water" and boundary.intersects(p)])
    wet = wet.intersection(boundary)
    # At the south gate both carriageways share a mapped, landscaped
    # bridge deck. Its polygon includes the lawn between the approaches.
    platforms = unary_union([p for tags, p in areas.values()
                             if tags.get("man_made") == "bridge" and p.intersects(boundary)])
    wet = wet.difference(platforms)
    decks = {}
    for key, (tags, line) in lines.items():
        if (key == "550040537" or tags.get("bridge") != "yes"
                or line.intersection(wet).length < 1 or platforms.covers(line)):
            continue
        width = 2.8 if tags.get("highway") == "footway" else 6.5
        decks[key] = line.buffer(width / 2, cap_style="flat", join_style="mitre")
    # At-grade ways take precedence over approximate wet outlines where a
    # mapped path crosses a seasonal channel or meets the end of a bridge.
    return set_precision(wet.difference(passages), .01), decks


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
