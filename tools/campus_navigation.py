"""Derive simulator-only outdoor routes from the packaged collision mesh and OSM."""

import math
from collections import deque
from xml.etree import ElementTree as ET

import numpy as np
from campus_landmarks import read_places
from PIL import Image, ImageDraw
from shapely.geometry import LineString, Point, box
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep


def collision_triangles(path):
    if path.suffix == ".dae":
        root = ET.parse(path)
        positions = root.find(".//{*}float_array[@id='pos-data']")
        vertices = np.fromstring(positions.text, sep=" ").reshape(-1, 3)
        group = root.find(".//{*}triangles")
        inputs = group.findall("{*}input")
        stride = max(int(i.get("offset")) for i in inputs) + 1
        column = int(next(i for i in inputs if i.get("semantic") == "VERTEX").get("offset"))
        indices = np.fromstring(group.find("{*}p").text, sep=" ", dtype=np.int32)
        return vertices[indices.reshape(-1, 3, stride)[:, :, column]]
    if path.suffix == ".stl":
        dtype = np.dtype([("normal", "<f4", 3), ("xyz", "<f4", (3, 3)), ("unused", "<u2")])
        return np.fromfile(path, dtype=dtype, offset=84)["xyz"]
    vertices, faces = [], []
    with path.open(encoding="ascii") as stream:
        for line in stream:
            if line.startswith("v "):
                vertices.append(line[2:])
            elif line.startswith("f "):
                faces.append([int(token.split("/", 1)[0]) - 1 for token in line.split()[1:]])
    return np.fromstring(" ".join(vertices), sep=" ").reshape(-1, 3)[faces]


def ground_at(triangles, x, y):
    """Vertical ray on the actual top surface, in the Gazebo mesh frame."""
    xy = np.array([x, y])
    candidates = triangles[
        (
            (triangles[:, :, :2].min(axis=1) <= xy).all(axis=1)
            & (triangles[:, :, :2].max(axis=1) >= xy).all(axis=1)
        )
    ]
    a, b, c = candidates.transpose(1, 0, 2)
    u, v, delta = b - a, c - a, xy - a[:, :2]
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    valid = np.abs(det) > 1e-10
    w1 = np.divide(
        delta[:, 0] * v[:, 1] - delta[:, 1] * v[:, 0], det, where=valid, out=np.zeros_like(det)
    )
    w2 = np.divide(
        u[:, 0] * delta[:, 1] - u[:, 1] * delta[:, 0], det, where=valid, out=np.zeros_like(det)
    )
    inside = valid & (w1 >= -1e-7) & (w2 >= -1e-7) & (w1 + w2 <= 1.0000001)
    return float(np.max((a[:, 2] + w1 * u[:, 2] + w2 * v[:, 2])[inside]))


def outdoor_surface(triangles, ground, extent, obstacles):
    """One-metre surface mask. Exclude elevated mesh, water, buildings and mesh gaps."""
    west, south, east, north = map(math.floor, extent.bounds)
    shape = (east - west + 2, north - south + 2)
    low, high = Image.new("1", shape), Image.new("1", shape)
    low_draw, high_draw = ImageDraw.Draw(low), ImageDraw.Draw(high)
    xy = np.rint(triangles[:, :, :2] - [west, south]).astype(np.int32)
    z = triangles[:, :, 2]
    low_faces = (z.min(axis=1) >= ground - 1.2) & (z.max(axis=1) <= ground + 1.2)
    for draw, selected in ((low_draw, low_faces), (high_draw, z.max(axis=1) > ground + 1.2)):
        for coords in xy[selected].reshape(-1, 6).tolist():
            draw.polygon(coords, fill=1)
    # Preserve breaks in the survey even when their projection is subpixel:
    # mask the unpaired edges of the ground triangles before building corridors.
    xyz = np.rint(triangles[low_faces] * 1000).astype(np.int32)
    _, index = np.unique(xyz.reshape(-1, 3), axis=0, return_inverse=True)
    index = index.reshape(-1, 3)
    endpoints = np.column_stack((index.ravel(), index[:, [1, 2, 0]].ravel()))
    endpoints.sort(axis=1)
    _, first, counts = np.unique(endpoints, axis=0, return_index=True, return_counts=True)
    boundaries = first[counts == 1]
    coords = xy[low_faces]
    for a, b in zip(
        coords[boundaries // 3, boundaries % 3].tolist(),
        coords[boundaries // 3, (boundaries % 3 + 1) % 3].tolist(),
     strict=True):
        high_draw.line((*a, *b), fill=1, width=1)
    visible = np.asarray(low) & ~np.asarray(high)
    strips = []
    for row, cells in enumerate(visible):
        edges = np.flatnonzero(np.diff(np.r_[False, cells, False]))
        strips.extend(
            box(west + x - 0.5, south + row - 0.5, west + y - 0.5, south + row + 0.5)
            for x, y in edges.reshape(-1, 2)
        )
    # Erode the raster's roundoff and uncertain near-edge coverage.
    observed = unary_union(strips).intersection(extent).difference(obstacles)
    interior = observed.buffer(-2.5, quad_segs=1)
    # Keep the error allowance inside the measured margin and check containment
    # explicitly. This avoids encoding hundreds of vertices per pixel corner.
    return interior.simplify(0.35).intersection(observed)


def route_graph(key, name, region, start, altitude):
    flyable = prep(region.buffer(-1.5))
    sx, sy = start
    step = 12.0

    def point(index):
        return sx + index[0] * step, sy + index[1] * step

    def node_id(index):
        return "launch" if index == (0, 0) else f"outdoor-{index[0]}-{index[1]}"

    queue, visited, edges = deque([(0, 0)]), {(0, 0)}, []
    pairs = set()
    while queue:
        index = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (-1, 1), (1, -1)):
            other = index[0] + dx, index[1] + dy
            pair = tuple(sorted((index, other)))
            if pair in pairs:
                continue
            pairs.add(pair)
            segment = LineString([point(index), point(other)])
            if not flyable.covers(segment):
                continue
            if other not in visited:
                visited.add(other)
                queue.append(other)
            edges.append(
                dict(
                    edge_id=f"edge-{len(edges)}",
                    from_node=node_id(index),
                    to_node=node_id(other),
                    distance_m=round(segment.length, 4),
                    minimum_clearance_m=round(min(4.0, region.boundary.distance(segment)), 3),
                    speed_limit_mps=2.0,
                    bidirectional=True,
                    qualification="geometry-derived",
                )
            )
    nodes = []
    for index in sorted(visited):
        x, y = point(index)
        ident = node_id(index)
        nodes.append(
            dict(
                node_id=ident,
                label="Launch" if ident == "launch" else ident,
                position_m=dict(x=x, y=y, z=altitude),
                semantic="launch" if ident == "launch" else "outdoor",
            )
        )
    if not edges:
        raise ValueError(f"{name}: launch has no connected surveyed outdoor segments")
    return dict(
        schema_version="dronedream.map-graph.v1",
        asset_id="dronedream." + key,
        name=name,
        coordinate_frame="map_enu",
        nodes=nodes,
        edges=edges,
        named_entities={"launch": "launch"},
    )


def contracts(key, name, source, mesh, osm):
    triangles = collision_triangles(mesh)
    bounds = (*triangles[:, :, :2].min(axis=(0, 1)), *triangles[:, :, :2].max(axis=(0, 1)))
    places, obstacles, extent, digest = read_places(key, source, osm, bounds)
    if key == "uiuc-engineering":
        # The survey origin lies south of the quad, across a separate outdoor component.
        courtyard = places["way-138183426"][1].representative_point()
        start = (round(courtyard.x, 3), round(courtyard.y, 3))
    else:
        start = (13.0, 12.0) if key in {"haining", "tum-downtown"} else (0.0, 0.0)
    ground = round(ground_at(triangles, *start), 4)
    for attempt in range(3):
        available = outdoor_surface(triangles, ground, extent, obstacles)
        pieces = list(available.geoms) if available.geom_type == "MultiPolygon" else [available]
        region = next((p for p in pieces if p.buffer(-2).covers(Point(start))), None)
        if region is not None:
            break
        clear = unary_union([p.buffer(-5) for p in pieces if p.area >= 300])
        if clear.is_empty or attempt == 2:
            raise ValueError(f"{name}: no surveyed launch region near previous simulation origin")
        candidate = nearest_points(Point(start), clear)[1]
        start = (round(candidate.x, 3), round(candidate.y, 3))
        ground = round(ground_at(triangles, *start), 4)
    altitude = round(ground + 6.0, 4)
    graph = route_graph(key, name, region, start, altitude)
    launch = dict(x=start[0], y=start[1], z=altitude)
    entities = [
        dict(
            entity_id="launch",
            name="Launch",
            aliases=["起降点", "出发点"],
            semantic="launch",
            position_m=launch,
        )
    ]
    centers = [
        (Point(n["position_m"]["x"], n["position_m"]["y"]), n)
        for n in graph["nodes"]
        if n["node_id"] != "launch"
    ]
    for identity, (entry, shape) in places.items():
        entities.append(entry)
        # Outdoor approach beside the surveyed footprint. A campus boundary
        # covering half the map doesn't describe any one destination.
        if shape.area > 30000:
            continue
        centroid = shape.centroid
        p, n = min(centers, key=lambda pair: (shape.distance(pair[0]), centroid.distance(pair[0])))
        if shape.distance(p) > 20:
            continue
        # An approach may be beside a building; never use its interior as a target.
        ident = identity + "-approach"
        graph["named_entities"][ident] = n["node_id"]
        names = [entry["name"], *entry["aliases"]][:9]
        entities.append(
            dict(
                entity_id=ident,
                name=entry["name"] + " (outdoors)",
                aliases=[*names, *(s + " 外侧" for s in names)],
                semantic="outdoor",
                position_m=n["position_m"],
                source_feature=identity,
            )
        )
    anchors = {identity: entry["position_m"] for identity, (entry, _) in places.items()}
    area = dict(
        id="surveyed-outdoors",
        kind="open-space",
        ground_z_m=ground,
        polygon_xy_m=list(region.exterior.coords)[:-1],
        holes_xy_m=[list(h.coords)[:-1] for h in region.interiors],
    )
    # The domain is bounded above by local ground relief plus 1.2 m. Support
    # elevation at the launch is ray-intersected separately from that envelope.
    traversal = dict(
        schema_version="dronedream.traversability.v1",
        required=True,
        minimum_agl_m=1.2,
        maximum_agl_m=15.0,
        areas=[area],
        exclusions=[],
    )
    semantic = dict(
        schema_version="dronedream.map-semantic.v1",
        coordinate_frame="ENU",
        scene_id=key,
        asset_id=graph["asset_id"],
        name=name,
        entities=entities,
        roads=dict(facility_anchors=anchors),
        traversability=traversal,
        runtime_bindings=dict(
            schema_version="dronedream.map-runtime-bindings.v1",
            simulator="gazebo-harmonic",
            coordinate_frame="ENU",
            vehicle_spawn=dict(x=start[0], y=start[1], z=ground),
            mission_launch_waypoint=launch,
        ),
        collision_primitives=[
            dict(
                name="launch-surface",
                semantic="terrain",
                center_x=start[0],
                center_y=start[1],
                center_z=ground - 0.1,
                size_z=0.2,
                size_x=2.0,
                size_y=2.0,
                yaw_rad=0.0,
            )
        ],
        sources=dict(
            landmarks="© OpenStreetMap contributors, ODbL 1.0",
            osm_sha256=digest,
            collision_mesh=mesh.name,
        ),
        known_limits=[
            "Exterior simulation only. Planar landmarks and outdoor approach points are distinct."
        ],
    )
    return semantic, graph
