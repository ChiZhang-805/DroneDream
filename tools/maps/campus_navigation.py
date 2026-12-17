"""Derive simulator-only outdoor routes from the packaged collision mesh and OSM."""

import heapq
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


def precise_surface(triangles, ground, extent, obstacles, center, radius):
    """Resolve narrow lanes from the mesh, including open edges and vertical faces."""
    import shapely as sh

    x, y = center
    bounds = box(x-radius, y-radius, x+radius, y+radius)
    xy = triangles[:, :, :2]
    nearby = ((xy.min(axis=1) <= [x+radius, y+radius])
              & (xy.max(axis=1) >= [x-radius, y-radius])).all(axis=1)
    points = triangles[nearby]
    z = points[:, :, 2]
    floor = points[(z.min(axis=1) >= ground-1.2) & (z.max(axis=1) <= ground+1.2)]
    raised = points[z.max(axis=1) > ground+1.2, :, :2]
    # A wall seen from above is a line, not an empty polygon. Hulls
    # also preserve roofs, branches and the interiors of sloping faces.
    occupied = sh.convex_hull(sh.multipoints(raised))
    floor_xy = floor[:, :, :2]
    patches = sh.polygons(floor_xy)
    valid = sh.is_valid(patches)
    observed = sh.union_all(patches[valid]).intersection(bounds).intersection(extent)
    observed = observed.difference(obstacles)
    exposed = floor_edges(floor)
    gaps = sh.linestrings(floor_xy.reshape(-1, 2)[exposed])
    # Keep the full clearance inside each buffer, including arc chords.
    trim = 2.5 / math.cos(math.pi/64)
    area = observed.buffer(-trim, quad_segs=16)
    blocked = sh.union_all(sh.buffer(np.concatenate((occupied, gaps)), trim, quad_segs=16))
    return area.difference(blocked)


def floor_edges(floor):
    """Vertex indices for unmatched edges of the measured ground."""
    xyz = np.rint(floor * 1000).astype(np.int32)
    _, index = np.unique(xyz.reshape(-1, 3), axis=0, return_inverse=True)
    index = index.reshape(-1, 3)
    endpoints = np.column_stack((index.ravel(), index[:, [1, 2, 0]].ravel()))
    endpoints.sort(axis=1)
    _, first, counts = np.unique(endpoints, axis=0, return_index=True, return_counts=True)
    a = first[counts == 1]
    return np.column_stack((a, (a // 3) * 3 + (a + 1) % 3))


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
    boundaries = floor_edges(triangles[low_faces])
    for a, b in xy[low_faces].reshape(-1, 2)[boundaries].tolist():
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


def route_graph(key, name, region, start, altitude, *, detail_radius=0, raised=None):
    flyable = prep(region.buffer(-1.5))
    perimeter = region.boundary
    sx, sy = start
    step = 12.0

    def point(index):
        return sx + index[0] * step, sy + index[1] * step

    def node_id(index):
        if index == (0, 0):
            return "launch"
        if index[0] % 1 or index[1] % 1:
            return f"link-{int(4*index[0])}-{int(4*index[1])}"
        return f"outdoor-{int(index[0])}-{int(index[1])}"

    def neighbors(index):
        # A short link may bend around a crown between the regular nodes.
        # Keep through routes and landmark IDs on the original grid.
        grid = index[0] % 1 == index[1] % 1 == 0
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (-1, 1), (1, -1)):
            if grid:
                yield index[0]+dx, index[1]+dy
            if detail_radius:
                other = index[0]+dx*.25, index[1]+dy*.25
                # The library and bell tower separate the north and south
                # halves of the long central walk. Both need fine links.
                if abs(other[0])*step <= detail_radius and abs(other[1])*step <= 3*detail_radius:
                    yield other

    queue, visited, edges = deque([(0, 0)]), {(0, 0)}, []
    pairs = set()
    while queue:
        index = queue.popleft()
        for other in neighbors(index):
            pair = tuple(sorted((index, other)))
            if pair in pairs:
                continue
            pairs.add(pair)
            segment = LineString([point(index), point(other)])
            if not flyable.covers(segment):
                continue
            if raised is not None and raised.query(segment, predicate="dwithin", distance=4.).size:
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
                    minimum_clearance_m=round(min(4.0, perimeter.distance(segment)), 3),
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


def travel_costs(graph, previous=None):
    """Actual network distance avoids preferring a nearby point across a barrier."""
    adjacent = {n["node_id"]: [] for n in graph["nodes"]}
    for edge in graph["edges"]:
        a, b = edge["from_node"], edge["to_node"]
        cost = edge["distance_m"]
        adjacent[a].append((b, cost))
        if edge["bidirectional"]:
            adjacent[b].append((a, cost))
    distance = {"launch": 0.0}
    queue = [(0.0, "launch")]
    while queue:
        total, here = heapq.heappop(queue)
        if total != distance[here]:
            continue
        for there, length in adjacent[here]:
            cost = total + length
            if cost < distance.get(there, math.inf):
                distance[there] = cost
                if previous is not None:
                    previous[there] = here
                heapq.heappush(queue, (cost, there))
    return distance


def retain_links(graph, previous):
    """Keep grid routes and every fine link used to reach them or a named place."""
    keep = set(graph["named_entities"].values())
    keep.update(n["node_id"] for n in graph["nodes"] if n["node_id"].startswith("outdoor-"))
    pending = list(keep)
    while pending:
        parent = previous.get(pending.pop())
        if parent is not None and parent not in keep:
            keep.add(parent)
            pending.append(parent)
    graph["nodes"] = [n for n in graph["nodes"] if n["node_id"] in keep]
    graph["edges"] = [e for e in graph["edges"]
                      if e["from_node"] in keep and e["to_node"] in keep]


def exterior_view(shape, centers, travel, height):
    """Prefer space to frame the facade and a short connected flight.

    At a level camera a setback of two to three cruise heights leaves
    roughly 18–27 degrees to the foot of the building. This is a framing
    preference, never evidence of visibility or a substitute for clearance.
    """
    center = shape.centroid
    choices = []
    for point, node in centers:
        distance = shape.distance(point)
        cost = travel.get(node["node_id"])
        if distance <= 0 or distance > 20 or cost is None:
            continue
        penalty = max(0., 2 * height - distance, distance - 3 * height)
        choices.append(((cost + 3 * penalty, penalty, center.distance(point), node["node_id"]),
                        point, node))
    if not choices:
        return None
    _, point, node = min(choices, key=lambda row: row[0])
    return point, node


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
        # Haining's launch plaza exits between a row of trees and a wall.
        # Refine just the departure area, without decreasing either margin.
        radius = 6 * 12 if key == "haining" else 0
        if radius:
            detail = precise_surface(triangles, ground, extent, obstacles, start, radius)
            available = available.union(detail)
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
    raised = None
    if radius:
        import shapely as sh

        high = triangles[triangles[:, :, 2].max(axis=1) > ground+1.2, :, :2]
        raised = sh.STRtree(sh.convex_hull(sh.multipoints(high)))
    graph = route_graph(key, name, region, start, altitude, detail_radius=radius, raised=raised)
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
        if n["node_id"].startswith("outdoor-")
    ]
    links = [
        (Point(n["position_m"]["x"], n["position_m"]["y"]), n)
        for n in graph["nodes"] if n["node_id"].startswith("link-")
    ]
    previous = {}
    travel = travel_costs(graph, previous)
    for identity, (entry, shape) in places.items():
        entities.append(entry)
        # Outdoor approach beside the surveyed footprint. A campus boundary
        # covering half the map doesn't describe any one destination.
        if shape.area > 30000:
            continue
        selected = exterior_view(shape, centers, travel, altitude - ground)
        if selected is None and links:
            selected = exterior_view(shape, links, travel, altitude - ground)
        if selected is None:
            continue
        _, n = selected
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
    if radius:
        # The launch loop can still fly even if the plaza has become an island.
        # Fail locally before publishing an incomplete outdoor graph.
        required = {"way-549895317", "way-549895309", "node-10741571576", "way-549926236"}
        missing = {k for k in required if k+"-approach" not in graph["named_entities"]}
        if missing:
            raise ValueError(f"{name}: disconnected landmark approaches {sorted(missing)}")
        retain_links(graph, previous)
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
