"""Regression checks for real footprint coverage and navigable road junctions."""

import importlib.util
import json
import math
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
from pyproj import Transformer
from shapely import STRtree, affinity
from shapely.geometry import LineString, Point, Polygon, box, mapping
from shapely.ops import transform, unary_union

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maps"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "haining"))
from campus_geometry import (
    band_corners,
    band_spans,
    building_roles,
    entry_bays,
    gable_faces,
    roof_frame,
    roof_slopes,
    shared_walls,
    street_entries,
    surface_parking,
    trim_surfaces,
    wall_outline,
    waterways,
)
from campus_navigation import (
    exterior_view,
    precise_surface,
    retain_links,
    route_graph,
    travel_costs,
)
from map_geometry import extruded_obj, footprint_cells, partition_polygon, surface_connections
from register import triangulate
from service_map import entrance_entities

spec = importlib.util.spec_from_file_location(
    "helsinki_maps", Path(__file__).resolve().parents[1] / "maps/build-helsinki.py"
)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
campus_spec = importlib.util.spec_from_file_location(
    "kumpula_maps", Path(__file__).resolve().parents[1] / "maps/build-kumpula.py"
)
campus = importlib.util.module_from_spec(campus_spec)
sys.modules[campus_spec.name] = campus
campus_spec.loader.exec_module(campus)


class FootprintGeometryTest(unittest.TestCase):
    def test_trim_wraps_recesses_but_stops_at_exposed_ends(self):
        pts = np.array([(0, 0), (6, 0), (6, 3), (3, 3), (3, 6), (0, 6)])
        a, b, join = band_corners(pts, np.ones(6, bool), .25)
        self.assertTrue(join.all())
        np.testing.assert_allclose(a, np.roll(b, 1, axis=0))
        np.testing.assert_allclose(a[[0, 3]], [[-.25, -.25], [3.25, 3.25]])
        a, b, join = band_corners(pts, [True, True, False, True, True, True], .25)
        self.assertFalse(join[2] or join[3])
        np.testing.assert_allclose([b[1], a[3]], [[6.25, 3], [3.25, 3]])
        _, _, short = band_corners(pts * .01, np.ones(6, bool), .25)
        self.assertFalse(short.any())

    def test_party_wall_locks_both_ends_and_leaves_adjoining_frontage_open(self):
        wing = Polygon([(0, 0), (10, 0), (10, 2), (10, 7), (10, 10), (0, 10)])
        walls, corners = shared_walls([("west", wing), ("east", box(10, 2, 18, 7))])
        a, b = (10., 2.), (10., 7.)
        self.assertEqual(walls, {(a, b): "east", (b, a): "west"})
        shell = wall_outline(wing, corners)
        vertices = list(shell.exterior.coords)
        self.assertIn((a, b), list(zip(vertices[:-1], vertices[1:], strict=True)))
        self.assertTrue(shell.equals(wing))

    def test_landmarks_use_every_view_and_require_parallax(self):
        cameras = np.repeat(np.eye(4)[None], 4, axis=0)
        cameras[:, 0, 3] = [0., 1., 2., 0.]
        xyz = np.array([[2., 0., 10.], [-1., 3., 17.]])
        camera_xyz = xyz[:, None] + cameras[None, :, :3, 3]
        uv = camera_xyz[:, :, :2] / camera_xyz[:, :, 2:]
        points, error = triangulate(uv, cameras, np.eye(3))
        np.testing.assert_allclose(points, xyz, atol=1.e-8)
        self.assertLess(error, 1.e-8)
        with self.assertRaisesRegex(ValueError, "baseline"):
            triangulate(uv[:, [0, -1]], cameras[[0, -1]], np.eye(3))
        with self.assertRaisesRegex(ValueError, "every camera"):
            triangulate(uv[:, :2], cameras, np.eye(3))

    def test_roof_joint_inserts_shared_corner_without_a_gap(self):
        points = np.array([[0, 0, 7], [99, 1, 7], [0, 4, 7],
                           [33, 1/3, 7], [0, 0, 7], [3, -2, 7]])
        points[:, 1] -= 300  # float32 pushes this junction into the roof
        vs, uv, faces, groups = trim_surfaces(
            points, points[:, :2], [[1, 2, 3], [4, 5, 6]], ["roof", "lip"])
        roof = np.asarray(vs)[np.asarray(faces)[np.asarray(groups) == "roof"] - 1]
        corner = np.asarray(vs, np.float32)[np.asarray(faces)[groups.index("lip")][0] - 1]
        self.assertTrue(np.any((np.float32(roof) == corner).all(axis=2)))
        projected = np.float32(points[:, :2]).reshape(-1, 3, 2)
        expected = unary_union([Polygon(t) for t in projected])
        pieces = np.float32(vs)[np.asarray(faces) - 1, :2]
        union = unary_union([Polygon(t) for t in pieces])
        self.assertAlmostEqual(sum(Polygon(t).area for t in pieces), union.area)
        self.assertEqual(union.geom_type, "Polygon")
        self.assertFalse(union.interiors)
        self.assertLess(union.hausdorff_distance(expected), np.spacing(np.float32(300)))
        np.testing.assert_allclose(uv, np.asarray(vs)[:, :2], atol=2e-5)

    def test_masonry_union_keeps_vertical_uv_winding_and_unrelated_layers(self):
        # Clip a triangular recess out of a larger upright facade, retaining
        # an offset lip and an opposite-facing interior wall.
        a = [[4, 1, 1], [4, 2, 1], [4, 1, 2]]
        b = [[4, 0, 0], [4, 5, 0], [4, 0, 5]]
        points = np.array(a + b + a[::-1] + [[4.001, y, z] for _, y, z in a])
        uv = points[:, 1:] * [2, 3] + 1
        vs, tex, faces, groups = trim_surfaces(
            points, uv, np.arange(1, 13).reshape(-1, 3), ["trim", "wall", "back", "lip"])
        other = Counter(g for g in groups if g != "wall")
        self.assertEqual(other, {"trim": 1, "back": 1, "lip": 1})
        np.testing.assert_allclose(np.asarray(vs)[:, 1:] * [2, 3] + 1, tex)
        wall = np.asarray(vs)[np.asarray(faces)[np.asarray(groups) == "wall"] - 1]
        pieces = [Polygon(triangle[:, 1:]) for triangle in wall]
        self.assertTrue(all(p.exterior.is_ccw for p in pieces))
        self.assertAlmostEqual(sum(p.area for p in pieces), 12.)
        self.assertEqual(unary_union(pieces).intersection(Polygon(points[:3, 1:])).area, 0.)

    def test_concave_roof_preserves_courtyard_and_narrow_wings(self):
        shape = box(0, 0, 44, 31).difference(box(10, 2, 35, 32))
        sides, caps, rise = roof_slopes(shape, 3.25, 2.35)
        self.assertEqual(len(caps), 2)
        self.assertEqual(rise, 2.35)
        for face in sides:
            self.assertTrue(Polygon(face[:, :2]).exterior.is_ccw)
            self.assertTrue(set(face[:, 2]) <= {0, rise})
        pieces = [*caps, *(Polygon(face[:, :2]) for face in sides)]
        self.assertAlmostEqual(sum(p.area for p in pieces), shape.area)
        self.assertTrue(unary_union(pieces).equals(shape))

    def test_roof_coordinates_keep_one_metric_scale_around_a_courtyard(self):
        vertices = np.array([[0, 0], [72, 54], [60, 70], [52, 64], [58, 56],
                             [8, 18.5], [2, 26.5], [-12, 16]])
        basis, center = roof_frame(Polygon(vertices))
        uv = vertices @ basis - center + .5
        self.assertTrue(np.all((uv > 0) & (uv < 1)))
        self.assertGreater(np.linalg.det(basis), 0)
        np.testing.assert_allclose(basis.T @ basis, np.eye(2) / 90.1**2, atol=1e-13)
        np.testing.assert_allclose(uv[0, 1], uv[1, 1])
        reverse, origin = roof_frame(Polygon(vertices[::-1]))
        np.testing.assert_allclose(vertices @ reverse - origin + .5, uv)

    def test_belt_stops_at_tall_door_without_disturbing_the_mitres(self):
        a, b, c, d = np.array([[0., 0], [0, 12], [.19, -.22], [.19, 12.31]])
        left, right = np.array([[0., 4], [0., 7]])
        spans = band_spans(a, b, c, d, (left, right), False, False)
        self.assertEqual(len(spans), 2)
        np.testing.assert_allclose(spans[0][:4], [a, left, c, [.19, 4]])
        np.testing.assert_allclose(spans[1][:4], [right, b, [.19, 7], d])
        self.assertEqual(spans[0][4:], (False, True))
        self.assertEqual(spans[1][4:], (True, False))
        uncut, = band_spans(a, b, c, d, None, True, False)
        np.testing.assert_allclose(uncut[:4], [a, b, c, d])
        self.assertEqual(uncut[4:], (True, False))

    def test_oblique_dormer_reaches_the_slope_with_outward_faces(self):
        points = np.array([[0., 0], [10, 0], [2, 4], [9, 4]])
        front, left, right = np.array(gable_faces(*points, 10, 4, .5, .1, 3))
        np.testing.assert_allclose(front, [[4, 0, 10], [6, 0, 10], [5, 0, 13]])
        np.testing.assert_allclose(left[2], [5.375, 3, 13])
        np.testing.assert_allclose(left[[1, 2]], right[[2, 1]])
        for a, b, c in (left, right):
            self.assertGreater(np.cross(b - a, c - a)[2], 0)

    def test_only_surface_parking_blocks_planting(self):
        lot = {"amenity": "parking"}
        self.assertTrue(surface_parking(lot))
        self.assertTrue(surface_parking({**lot, "parking": "surface"}))
        for extra in ({"parking": "underground"}, {"location": "underground"},
                      {"layer": "-1"}, {"parking": "multi-storey"}):
            self.assertFalse(surface_parking({**lot, **extra}))

    def test_mesh_refinement_keeps_vertical_walls_and_open_ground_edges(self):
        points = np.array([[0, 0, 0], [40, 0, 0], [40, 40, 0], [0, 40, 0],
                           [19, 6, 0], [19, 34, 0], [19, 6, 10]], dtype=float)
        mesh = points[[[0, 1, 2], [0, 2, 3], [4, 5, 6]]]
        region = precise_surface(mesh, 0, box(0, 0, 40, 40), box(24, 24, 26, 26), (20, 20), 24)
        self.assertFalse(region.covers(Point(20, 20)))
        self.assertFalse(region.covers(Point(25, 25)))
        self.assertFalse(region.covers(Point(1, 8)))
        self.assertTrue(region.covers(Point(10, 10)))
        self.assertTrue(region.covers(Point(34, 30)))

    def test_local_detour_preserves_grid_destinations_and_rejects_blocked_routes(self):
        strip = box(-6, -5, 6, 41).difference(box(-6, 9, 1, 15))
        graph = route_graph("test", "Walk", strip, (0, 0), 6, detail_radius=36)
        previous = {}
        before = travel_costs(graph, previous)
        self.assertGreater(before["outdoor-0-3"], 36)
        retain_links(graph, previous)
        after = travel_costs(graph)
        self.assertEqual(before["outdoor-0-3"], after["outdoor-0-3"])
        self.assertLess(len(after), len(before))
        self.assertTrue(all(e["minimum_clearance_m"] >= 1.5 for e in graph["edges"]))
        wall = STRtree([LineString([(-7, 19), (7, 19)])])
        blocked = route_graph("test", "Walk", strip, (0, 0), 6, detail_radius=36, raised=wall)
        self.assertNotIn("outdoor-0-3", travel_costs(blocked))

    def test_small_connectors_and_integrated_parking_are_distinct(self):
        wing = {"building": "dormitory"}
        parking = {"building": "yes", "amenity": "bicycle_parking"}
        areas = {
            "a": (wing, box(0, 0, 12, 8)), "b": (wing, box(22, 0, 32, 8)),
            "link": (wing, box(12, 2, 22, 4)), "small": (wing, box(0, 9, 10, 11)),
            "inside": (parking, box(1, 1, 11, 6)), "outside": (parking, box(33, 0, 40, 7)),
        }
        roles = dict(building_roles(areas, box(-1, -1, 42, 20)))
        self.assertEqual(roles["link"], "link")
        self.assertEqual(roles["inside"], "integrated")
        self.assertTrue(all(roles[k] == "building" for k in ("small", "outside", "a", "b")))

    def test_street_entry_faces_the_path_without_opening_a_flight_gap(self):
        campus = box(0, 0, 25, 28).difference(box(6, 6, 19, 22))
        contacts = street_entries(campus, [
            LineString([(-8, 10), (11, 10)]),  # Through to the court
            LineString([(0, 0), (0, 28)]),    # Along the wall
            LineString([(-3, 1), (26, 1)]),   # Registration fringe
        ])
        self.assertEqual(sorted(p.x for p in contacts), [0., 6.])
        cuts, entry = entry_bays(28, 4.3, contacts[0].y)
        self.assertEqual((cuts[0], cuts[-1]), (0., 28.))
        self.assertTrue(np.all(np.diff(cuts) > 1.5))
        self.assertAlmostEqual(np.mean(cuts[entry:entry + 2]), 10.)
        cuts, entry = entry_bays(8.6, 4.3, 1.85)
        self.assertAlmostEqual(np.mean(cuts[entry:entry + 2]), 1.85)

    def test_bridge_lawn_and_dry_path_cut_water_only_once(self):
        river = box(0, 0, 100, 40).difference(box(8, 7, 14, 15))
        platform = box(20, -2, 45, 43)
        path = box(60, -2, 63, 43)
        areas = {"lake": ({"natural": "water"}, river),
                 "plaza": ({"man_made": "bridge"}, platform)}
        lines = {str(x): ({"bridge": "yes", "highway": "footway"},
                          LineString([(x, -1), (x, 42)])) for x in (23, 82)}
        water, spans = waterways(areas, lines, box(-5, -5, 105, 45), path)
        self.assertEqual(list(spans), ["82"])
        self.assertTrue(water.equals(river.difference(platform).difference(path)))

    def test_campus_exterior_keeps_setback_and_connected_access(self):
        names = ("launch", "street", "bend", "corner", "isolated")
        nodes = {name: {"node_id": name} for name in names}
        graph = {"nodes": list(nodes.values()), "edges": [
            dict(from_node="street", to_node="launch", distance_m=12, bidirectional=True),
            dict(from_node="street", to_node="bend", distance_m=15, bidirectional=True),
            dict(from_node="bend", to_node="corner", distance_m=12, bidirectional=False),
            dict(from_node="isolated", to_node="launch", distance_m=4, bidirectional=False),
        ]}
        travel = travel_costs(graph)
        self.assertNotIn("isolated", travel)
        self.assertEqual(travel["corner"], 39)
        shape = box(-10, -10, 0, 10)
        options = [(Point(x, 0), nodes[key]) for x, key in (
            (3, "corner"), (15, "street"), (14, "isolated"), (21, "bend"), (-3, "street"))]
        self.assertEqual(exterior_view(shape, options, travel, 6)[1]["node_id"], "street")
        self.assertIsNone(exterior_view(shape, options[2:], travel, 6))

    def test_campus_mesh_keeps_courtyard_normals_and_distinct_materials(self):
        courtyard = box(0, 0, 10, 10).difference(box(2, 2, 8, 8))
        items = [
            campus.Building("named", ("Chemicum",), courtyard, 12, 3),
            campus.Building("context", (), box(20, 0, 23, 4), 8, 2),
        ]
        mesh, _ = campus._building_obj(items)
        self.assertEqual(
            [line[2:] for line in mesh.splitlines() if line.startswith("g ")],
            [item.building_id for item in items],
        )
        vertices, normals, roof = [], [], []
        material = None
        observed_materials = set()
        for line in mesh.splitlines():
            fields = line.split()
            if fields[0] == "v":
                vertices.append(tuple(map(float, fields[1:])))
            elif fields[0] == "vn":
                normal = tuple(map(float, fields[1:]))
                self.assertAlmostEqual(math.hypot(*normal), 1)
                normals.append(normal)
            elif fields[0] == "usemtl":
                material = fields[1]
            elif fields[0] == "f":
                self.assertEqual(len(fields), 4)
                points = [vertices[int(f.split("/")[0]) - 1] for f in fields[1:]]
                normal = normals[int(fields[1].split("/")[2]) - 1]
                observed_materials.add(material)
                if material == "campus" and all(p[2] == 12 for p in points):
                    self.assertEqual(normal, (0, 0, 1))
                    roof.append(Polygon([p[:2] for p in points]))
        self.assertEqual(observed_materials, {"campus", "context"})
        self.assertTrue(unary_union(roof).equals(courtyard))

    def test_generated_worlds_light_the_camera_and_keep_ground_nonmetallic(self):
        worlds = [
            campus._world_sdf([], visual=True),
            builder.sdf_text(
                {"key": "test", "width_m": 100, "height_m": 100, "latitude": 60, "longitude": 25},
                [], [],
            ),
        ]
        for content in worlds:
            world = ElementTree.fromstring(content).find("world")
            self.assertEqual(len(world.findall("light")), 1)
            self.assertEqual(world.find("light").get("type"), "directional")
            material = world.find(".//visual[@name='orthophoto-ground']/material")
            self.assertEqual(material.findtext("ambient"), "1 1 1 1")
            self.assertEqual(material.findtext("diffuse"), "1 1 1 1")
            self.assertEqual(float(material.findtext("pbr/metal/metalness")), 0)
            self.assertTrue(material.findtext("pbr/metal/albedo_map").endswith("orthophoto.jpg"))

    def test_building_approach_tries_clear_road_instead_of_nearer_road_behind_neighbor(self):
        building, neighbor = box(0, 0, 10, 10), box(11, -5, 13, 15)
        roads = [LineString([(14, -4), (14, 14)]), LineString([(-8, -4), (-8, 14)])]
        result = builder.building_ground_approach(
            building,
            roads,
            STRtree(roads),
            box(-20, -20, 20, 20),
            unary_union([building, neighbor]),
        )
        self.assertIsNotNone(result)
        number, point, distance, access = result
        self.assertEqual(number, 1)
        self.assertEqual(distance, 8.0)
        self.assertEqual(LineString(access).intersection(neighbor).length, 0.0)
        self.assertEqual(point.x, -8.0)

    def test_building_approach_does_not_invent_access_over_unmapped_land_or_canopy(self):
        building = box(0, 0, 10, 10)
        roads = [LineString([(-8, -4), (-8, 14)])]
        narrow_road = box(-10, -10, -6, 20)
        self.assertIsNone(
            builder.building_ground_approach(building, roads, STRtree(roads), narrow_road, building)
        )
        self.assertIsNone(
            builder.building_ground_approach(
                building,
                roads,
                STRtree(roads),
                box(-20, -20, 20, 20),
                unary_union([building, box(-6, -10, -2, 20)]),
            )
        )

    def test_package_preserves_world_uri_case_for_linux_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            meshes = root / "gazebo/meshes"
            meshes.mkdir(parents=True)
            (meshes / "buildingK.obj").write_text("v 0 0 0\n")
            (meshes / "obsolete.obj").write_text("v 1 1 1\n")
            (root / "gazebo/world.sdf").write_text(
                "<sdf><mesh><uri>meshes/buildingk.obj</uri></mesh></sdf>"
            )
            if not (meshes / "buildingk.obj").is_file():
                with self.assertRaises(FileNotFoundError):
                    builder.map_payloads(root)
                return
            payloads = builder.map_payloads(root)
            self.assertIn("normalized/map/gazebo/meshes/buildingk.obj", payloads)
            self.assertNotIn("normalized/map/gazebo/meshes/buildingK.obj", payloads)
            self.assertNotIn("normalized/map/gazebo/meshes/obsolete.obj", payloads)

    def test_service_entrances_remain_planar_and_keep_distinct_source_ids(self):
        records = [
            {
                "id": i,
                "unit_id": 7,
                "easting_etrs_gk25": "101",
                "northing_etrs_gk25": "202",
                "is_main_entrance": "Y",
            }
            for i in (1, 2)
        ]
        records.append(
            {"id": 3, "unit_id": 7, "easting_etrs_gk25": "999", "northing_etrs_gk25": "999"}
        )
        entities, anchors = entrance_entities(
            records, {7: {"id": 7, "name_en": "Library"}}, (100, 200), (-10, -10, 10, 10)
        )
        self.assertEqual(len(entities), 2)
        self.assertNotEqual(entities[0]["entity_id"], entities[1]["entity_id"])
        for entity in entities:
            self.assertEqual(entity["position_m"], [1.0, 2.0])
            self.assertEqual(anchors[entity["entity_id"]], entity["position_m"])
            self.assertEqual(entity["semantic"], "facility-anchor")

    def test_tree_sensor_visual_matches_its_physical_collision(self):
        xml = builder.sdf_text(
            {"key": "trees", "width_m": 100, "height_m": 100, "latitude": 60.0, "longitude": 25.0},
            [],
            [{"x": 1.234567, "y": -2.345678, "height": 12.0, "radius": 2.5}],
        )
        link = ElementTree.fromstring(xml).find(".//link[@name='tree-0000']")
        visual, collision = link.find("visual"), link.find("collision")
        self.assertEqual(visual.findtext("pose"), collision.findtext("pose"))
        self.assertEqual(
            visual.findtext("geometry/box/size"), collision.findtext("geometry/box/size")
        )
        self.assertEqual(float(visual.findtext("pose").split()[0]), 1.234567)

    def test_routes_keep_continuous_clearance_around_tree_corners(self):
        origin = (25495000.0, 6675000.0)
        to_wgs = Transformer.from_crs(3879, 4326, always_xy=True).transform
        roads = [LineString([(-80, 3.2), (80, 3.2)]), LineString([(-80, -30), (80, -30)])]
        features = [
            {
                "type": "Feature",
                "properties": {},
                "geometry": mapping(transform(to_wgs, affinity.translate(road, *origin))),
            }
            for road in roads
        ]
        ground, tree = box(-90, -90, 90, 90), box(-2, -2, 2, 2)
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "roads.geojson"
            source.write_text(json.dumps({"features": features}))
            graph = builder.load_road_graph(
                source,
                {"key": "clearance", "name": "Clearance", "width_m": 200, "height_m": 200},
                origin,
                [],
                [{"x": 0.0, "y": 0.0, "radius": 2.0}],
                ground,
            )
        nodes = {n["node_id"]: (n["position_m"]["x"], n["position_m"]["y"]) for n in graph["nodes"]}
        for edge in graph["edges"]:
            segment = LineString([nodes[edge["from_node"]], nodes[edge["to_node"]]])
            # Subtract vehicle radius and the checker's continuous bound.
            self.assertGreaterEqual(segment.distance(tree) - 0.38 - 0.05, 0.8)
            self.assertGreaterEqual(segment.distance(ground.boundary) - 0.38 - 0.05, 0.8)

    def test_surface_connections_do_not_cross_a_courtyard_or_water_gap(self):
        courtyard = box(12, 8, 28, 32)
        surface = box(0, 0, 40, 40).difference(courtyard)
        roads = [LineString([(3, 5), (3, 35)]), LineString([(37, 5), (37, 35)])]
        connections = surface_connections(surface, roads, [Point(20, 3), Point(20, 37)])
        self.assertTrue(connections)
        self.assertTrue(all(surface.covers(path) for path in connections))
        merged = unary_union([*connections, *roads])
        for target in [Point(20, 3), Point(20, 37)]:
            self.assertLess(merged.distance(target), 1e-7)
        islands = unary_union([box(0, 0, 10, 10), box(20, 0, 30, 10)])
        paths = surface_connections(
            islands, [], [Point(2, 2), Point(8, 8), Point(22, 2), Point(28, 8)]
        )
        self.assertTrue(all(islands.covers(path) for path in paths))

    def test_mesh_partition_preserves_full_outline_and_holes(self):
        polygon = Point(0, 0).buffer(50, quad_segs=400).difference(box(-10, -10, 10, 10))
        parts = partition_polygon(polygon, maximum_vertices=100)
        self.assertGreater(len(parts), 1)
        self.assertLess(
            polygon.symmetric_difference(unary_union(parts)).area, polygon.length * 1e-6
        )
        self.assertTrue(
            all(
                len(p.exterior.coords) - 1 + sum(len(r.coords) - 1 for r in p.interiors) <= 100
                for p in parts
            )
        )

    def test_small_buildings_and_heights_above_flight_ceiling_are_retained(self):
        origin = (25495000.0, 6675000.0)
        to_wgs = Transformer.from_crs(3879, 4326, always_xy=True).transform
        features = [
            {
                "type": "Feature",
                "properties": {"vtj_prt": "101589033K", "i_kerrlkm": 40},
                "geometry": mapping(
                    transform(to_wgs, affinity.translate(box(0, 0, 2, 2), *origin))
                ),
            }
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "buildings.geojson"
            source.write_text(json.dumps({"features": features}))
            config = {"key": "height", "width_m": 200, "height_m": 200, "ceiling_m": 35}
            estimated = builder.load_buildings(source, config, origin)
            measured = builder.load_buildings(
                source, config, origin, {"101589033K": {"height_m": 145.2}}
            )
        self.assertEqual(len(estimated), 1)
        self.assertEqual(estimated[0]["id"], "101589033k-0")
        self.assertEqual(estimated[0]["registry_id"], "101589033K")
        self.assertEqual(estimated[0]["height_m"], 136.0)
        self.assertEqual(measured[0]["height_m"], 145.2)
        self.assertEqual(measured[0]["height_source"], "Helsinki-LoD2-measured")

    def test_rotated_concavity_and_courtyard_are_not_filled(self):
        for polygon in [
            Polygon([(0, 0), (30, 0), (30, 5), (5, 5), (5, 30), (0, 30)]),
            Polygon([(0, 0), (30, 0), (30, 30), (0, 30)], [[(5, 5), (5, 25), (25, 25), (25, 5)]]),
        ]:
            polygon = affinity.rotate(polygon, 37, origin=(0, 0))
            _, _, cover = footprint_cells(polygon)
            self.assertLess(polygon.difference(cover).area, 1e-9)
            self.assertLess(cover.difference(polygon.buffer(math.sqrt(2) * 0.25)).area, 1e-9)
            self.assertGreater(polygon.minimum_rotated_rectangle.difference(cover).area, 300)

    def test_extruded_mesh_is_closed_and_has_exact_volume(self):
        polygon = Polygon(
            [(0, 0), (30, 0), (30, 30), (0, 30)], [[(5, 5), (5, 25), (25, 25), (25, 5)]]
        )
        for shape in [polygon, footprint_cells(affinity.rotate(polygon, 23))[2]]:
            raw = extruded_obj([("courtyard", shape, 12)])
            vertices, faces = [], []
            for line in raw.splitlines():
                if line.startswith("v "):
                    vertices.append(tuple(map(float, line.split()[1:])))
                elif line.startswith("f "):
                    faces.append(tuple(int(v.split("/")[0]) - 1 for v in line.split()[1:]))
            edges = Counter((f[i], f[(i + 1) % 3]) for f in faces for i in range(3))
            self.assertTrue(all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items()))
            volume = 0.0
            for f in faces:
                a, b, c = [vertices[i] for i in f]
                volume += (
                    a[0] * (b[1] * c[2] - b[2] * c[1])
                    + a[1] * (b[2] * c[0] - b[0] * c[2])
                    + a[2] * (b[0] * c[1] - b[1] * c[0])
                ) / 6
            self.assertLess(abs(volume - shape.area * 12), shape.length * 1e-6 * 12)

    def test_decimal_collinear_canopy_points_do_not_create_sliver_caps(self):
        polygon = Polygon(
            [
                (61.567693, 33.359912),
                (62.367693, 32.559912),
                (68.767693, 26.159912),
                (70.0, 36.0),
                (60.0, 36.0),
            ]
        )
        vertices = []
        for line in extruded_obj([("canopy", polygon, 5.4)]).splitlines():
            fields = line.split()
            if fields[0] == "v":
                vertices.append(tuple(map(float, fields[1:])))
            elif fields[0] == "f":
                a, b, c = [vertices[int(f.split("/")[0]) - 1] for f in fields[1:]]
                u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
                area = (
                    math.hypot(
                        u[1] * v[2] - u[2] * v[1],
                        u[2] * v[0] - u[0] * v[2],
                        u[0] * v[1] - u[1] * v[0],
                    )
                    / 2
                )
                self.assertGreater(area, 1e-12)

    def test_short_connectors_and_interior_crossings_remain_connected(self):
        origin = (25495000.0, 6675000.0)
        to_wgs = Transformer.from_crs(3879, 4326, always_xy=True).transform
        roads = [
            LineString([(-80, 0), (0, 0)]),
            LineString([(0, 0), (0.0002, 0)]),
            LineString([(0.0002, 0), (80, 0)]),
            LineString([(30, -80), (30, 80)]),
        ]
        features = [
            {
                "type": "Feature",
                "id": str(i),
                "properties": {"silta_alikulku": "Maanpinnan tasossa"},
                "geometry": mapping(transform(to_wgs, affinity.translate(road, *origin))),
            }
            for i, road in enumerate(roads)
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "roads.geojson"
            source.write_text(json.dumps({"features": features}))
            graph = builder.load_road_graph(
                source,
                {"key": "junction", "name": "Junction", "width_m": 200, "height_m": 200},
                origin,
                [],
                [],
            )
        self.assertEqual(graph["component_sizes"], [len(graph["nodes"])])
        self.assertTrue(any(e["distance_m"] < 0.0005 for e in graph["edges"]))
        self.assertTrue(all(e["distance_m"] > 0 for e in graph["edges"]))
        self.assertTrue(
            any(
                abs(n["position_m"]["x"] - 30) < 1e-5 and abs(n["position_m"]["y"]) < 1e-5
                for n in graph["nodes"]
            )
        )


if __name__ == "__main__":
    unittest.main()
