"""Broad-phase bounds must preserve exact operating-domain clearance and reasons."""

import math
import pickle
import random

import pytest

from dronedream_agent_core.maps.traversability import (
    TraversableAirspace,
    _Feature,
    _polygon_inside_distance,
)


def _airspace(radius=0.38, height=0.215):
    layer = {
        "schema_version": "dronedream.traversability.v1",
        "required": True,
        "minimum_agl_m": 0.0,
        "maximum_agl_m": 12.0,
        "areas": [
            {
                "id": "square",
                "kind": "lawn",
                "ground_z_m": 0.0,
                "polygon_xy_m": [[-10.0, -10.0], [10.0, -10.0], [10.0, 10.0], [-10.0, 10.0]],
            },
            {
                "id": "concave",
                "kind": "parking",
                "ground_z_m": 0.5,
                "polygon_xy_m": [
                    [8.0, 0.0],
                    [16.0, 0.0],
                    [16.0, 8.0],
                    [14.0, 8.0],
                    [14.0, 2.0],
                    [8.0, 2.0],
                ],
            },
        ],
        "corridors": [
            {
                "id": "bent-road",
                "kind": "road",
                "ground_z_m": 0.0,
                "width_m": 3.0,
                "centerline_xy_m": [[0.0, 0.0], [0.0, 18.0], [8.0, 18.0]],
            }
        ],
        "exclusions": [
            {
                "id": "concave-building",
                "kind": "building",
                "polygon_xy_m": [
                    [2.0, -4.0],
                    [6.0, -4.0],
                    [6.0, 4.0],
                    [4.0, 4.0],
                    [4.0, -2.0],
                    [2.0, -2.0],
                ],
            },
            {
                "id": "tree",
                "kind": "tree-canopy",
                "polygon_xy_m": [[-5.0, -1.0], [-3.0, -1.0], [-3.0, 1.0], [-5.0, 1.0]],
            },
        ],
    }
    return TraversableAirspace({"traversability": layer}, [], radius_m=radius, half_height_m=height)


def _unpruned(airspace, point):
    key = tuple(math.floor(v / airspace._BIN_M) for v in point[:2])
    permitted = -airspace.cap
    for feature in airspace._areas_by_bin.get(key, ()):
        permitted = max(
            permitted,
            min(
                feature.inside_distance(point[:2]) - airspace.radius_m,
                point[2] - feature.lower_z - airspace.half_height_m,
                feature.upper_z - point[2] - airspace.half_height_m,
            ),
        )
    clearance, reason = min(airspace.cap, permitted), "traversability:permitted-ground-volume"
    for feature in airspace._exclusions_by_bin.get(key, ()):
        distance = -feature.inside_distance(point[:2]) - airspace.radius_m
        if distance < clearance:
            clearance, reason = distance, f"traversability:{feature.identifier}"
    return clearance, reason


@pytest.mark.parametrize("radius,height", [(0.0, 0.0), (0.38, 0.215), (1.0, 0.5)])
def test_bounds_preserve_clearance_and_threat_at_interior_exterior_and_boundaries(radius, height):
    airspace = _airspace(radius, height)
    rng = random.Random(117)
    points = [
        (rng.uniform(-22.0, 28.0), rng.uniform(-22.0, 30.0), rng.uniform(-2.0, 15.0))
        for _ in range(2000)
    ]
    points += [
        (x, y, z)
        for x in (-10.0, -5.0, -3.0, 0.0, 2.0, 4.0, 6.0, 10.0, 14.0, 16.0)
        for y in (-10.0, -4.0, -2.0, -1.0, 0.0, 1.0, 2.0, 4.0, 8.0, 10.0, 18.0)
        for z in (0.0, height, 6.0, 12.0 - height, 12.0)
    ]
    for point in points:
        assert airspace.clearance(point) == _unpruned(airspace, point)


def test_continuous_path_penalty_and_threat_match_unpruned_queries(monkeypatch):
    airspace = _airspace()
    rng = random.Random(34)
    paths = [
        [
            (rng.uniform(-10.0, 20.0), rng.uniform(-8.0, 20.0), rng.uniform(-1.0, 13.0))
            for _ in range(4)
        ]
        for _ in range(20)
    ]
    actual = [airspace.path_clearance(path) for path in paths]
    monkeypatch.setattr(airspace, "clearance", lambda point: _unpruned(airspace, point))
    assert [airspace.path_clearance(path) for path in paths] == actual


def test_threshold_path_checks_segment_interior_not_only_free_endpoints():
    airspace = _airspace()
    # Both endpoints are clear, but the line crosses the tree footprint.
    path = [(-7.0, 0.0, 6.0), (-1.0, 0.0, 6.0)]
    assert all(airspace.clearance(point)[0] > 0.5 for point in path)
    assert not airspace.path_has_clearance(path, 0.5)
    assert airspace.path_has_clearance([(-7.0, -6.0, 6.0), (-1.0, -6.0, 6.0)], 0.5)
    assert not airspace.path_has_clearance([(-7.0, -6.0, 0.1)], 0.5)


def test_threshold_path_acceptance_preserves_dense_geometry_clearance():
    airspace = _airspace()
    rng = random.Random(71)
    for _ in range(250):
        path = [
            (rng.uniform(-9.0, 9.0), rng.uniform(-9.0, 9.0), rng.uniform(0.5, 11.0))
            for _ in range(2)
        ]
        if airspace.path_has_clearance(path, 0.2):
            for i in range(1001):
                point = tuple(a + (b - a) * i / 1000 for a, b in zip(*path, strict=True))
                assert airspace.clearance(point)[0] >= 0.2


def test_open_segment_threshold_avoids_dense_resampling(monkeypatch):
    airspace = _airspace()
    original = airspace.clearance
    calls = []

    def measured(point):
        calls.append(point)
        return original(point)

    monkeypatch.setattr(airspace, "clearance", measured)
    assert airspace.path_has_clearance([(-7.0, -6.0, 5.0), (-7.0, -6.0, 7.0)], 0.5)
    assert len(calls) == 2


def test_distant_complex_polygon_in_same_bin_is_not_evaluated(monkeypatch):
    airspace = _airspace()
    points = tuple(
        (4.0 + math.cos(i * math.tau / 166), 4.0 + math.sin(i * math.tau / 166)) for i in range(166)
    )
    distant = _Feature("complex-building", points)
    airspace._exclusions_by_bin[(0, 0)].append(distant)
    point = (0.0, 0.0, 1.0)
    expected = _unpruned(airspace, point)
    original = _Feature.inside_distance
    called = []

    def exact_distance(feature, query):
        called.append(feature.identifier)
        return original(feature, query)

    monkeypatch.setattr(_Feature, "inside_distance", exact_distance)
    assert airspace.clearance(point) == expected
    assert "complex-building" not in called


def test_bounds_are_lazy_for_preexisting_pickled_feature_instances():
    feature = _Feature("polygon", ((0.0, 0.0), (2.0, 0.0), (1.0, 2.0)))
    assert "bounding_box" not in feature.__dict__
    restored = pickle.loads(pickle.dumps(feature))
    assert restored.bounds() == ((0.0, 0.0), (2.0, 2.0))
    assert restored.inside_distance_upper_bound((1.0, 1.0)) >= restored.inside_distance((1.0, 1.0))


def test_courtyard_holes_preserve_distances_and_operating_domain():
    outer = ((-10.0, -10.0), (10.0, -10.0), (10.0, 10.0), (-10.0, 10.0))
    hole = ((-3.0, -3.0), (-3.0, 3.0), (3.0, 3.0), (3.0, -3.0))
    building = _Feature("courtyard", outer, holes=(hole,))
    assert building.inside_distance((0.0, 0.0)) == -3.0
    assert building.inside_distance((5.0, 0.0)) == 2.0
    assert building.inside_distance((12.0, 0.0)) == -2.0
    layer = {
        "schema_version": "dronedream.traversability.v1",
        "required": True,
        "minimum_agl_m": 0.0,
        "maximum_agl_m": 12.0,
        "areas": [
            {
                "id": "ground",
                "kind": "open-space",
                "ground_z_m": 0.0,
                "polygon_xy_m": [list(p) for p in outer],
            }
        ],
        "exclusions": [
            {
                "id": "building",
                "kind": "building",
                "polygon_xy_m": [list(p) for p in outer],
                "holes_xy_m": [[list(p) for p in hole]],
            }
        ],
    }
    airspace = TraversableAirspace({"traversability": layer}, [], radius_m=0.38, half_height_m=0.2)
    assert airspace.clearance((0.0, 0.0, 6.0))[0] == pytest.approx(2.62)
    assert airspace.clearance((5.0, 0.0, 6.0))[0] < 0.0


def test_exact_clearance_reuse_does_not_quantize_coordinates_or_share_envelopes(monkeypatch):
    airspace = _airspace(0.0, 0.0)
    original = _Feature.inside_distance
    calls = []

    def distance(feature, point):
        calls.append((feature.identifier, point))
        return original(feature, point)

    monkeypatch.setattr(_Feature, "inside_distance", distance)
    outside, inside = (-2.999999, 0.0, 2.0), (-3.000001, 0.0, 2.0)
    result = airspace.clearance(outside)
    count = len(calls)
    for _ in range(30):
        assert airspace.clearance(outside) == result
    assert len(calls) == count
    assert airspace.clearance(inside)[0] < 0.0 < result[0]
    airspace.radius_m = 0.5
    assert airspace.clearance(outside) == _unpruned(airspace, outside)
    other = _airspace(0.0, 0.0)
    assert not other._exact_clearances
    assert other.clearance(outside) == result


def test_exact_clearance_reuse_is_bounded_and_eviction_does_not_change_results():
    airspace = _airspace()
    points = [(index / 1000.0, -8.0, 3.0) for index in range(4100)]
    for point in points:
        assert airspace.clearance(point) == _unpruned(airspace, point)
    assert len(airspace._exact_clearances) == 4096
    assert airspace.clearance(points[0]) == _unpruned(airspace, points[0])
    assert len(airspace._exact_clearances) == 4096


@pytest.mark.parametrize("winding", [1, -1])
def test_detailed_ring_distance_matches_scalar_at_concavities_holes_and_boundaries(winding):
    def ring(count, radius, center=(0.0, 0.0)):
        return tuple(
            (
                center[0]
                + (radius + 2 * math.sin(i * math.tau / count * 7))
                * math.cos(i * math.tau / count),
                center[1]
                + (radius + 2 * math.sin(i * math.tau / count * 7))
                * math.sin(i * math.tau / count),
            )
            for i in range(count)
        )[::winding]

    exterior = ring(513, 30.0)
    hole = ring(127, 7.0)
    # Source rings can include repeated vertices and axis-aligned edges.
    exterior = (*exterior[:10], exterior[9], *exterior[10:])
    feature = _Feature("detailed-survey", exterior, holes=(hole,))
    rng = random.Random(753)
    queries = [(rng.uniform(-40, 40), rng.uniform(-40, 40)) for _ in range(400)]
    queries += list(exterior) + list(hole)
    queries += [
        ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        for a, b in zip(exterior, (*exterior[1:], exterior[0]), strict=True)
    ]
    for point in queries:
        expected = min(
            _polygon_inside_distance(point, exterior), -_polygon_inside_distance(point, hole)
        )
        assert feature.inside_distance(point) == pytest.approx(expected, abs=1e-12)
    restored = pickle.loads(pickle.dumps(feature))
    assert restored.inside_distance((12.0, 3.0)) == feature.inside_distance((12.0, 3.0))


def test_many_holes_keep_exact_signed_distance_without_scanning_distant_rings(monkeypatch):
    from dronedream_agent_core.maps.traversability import _RingDistance

    outer = ((-100.0, -100.0), (100.0, -100.0), (100.0, 100.0), (-100.0, 100.0))
    holes = tuple(
        ((x, y), (x + 2.0, y), (x + 2.0, y + 2.0), (x, y + 2.0))
        for x in range(-80, 81, 16)
        for y in range(-80, 81, 16)
    )
    feature = _Feature("harbour-ground", outer, holes=holes)
    rng = random.Random(613)
    queries = [(rng.uniform(-110, 110), rng.uniform(-110, 110)) for _ in range(300)]
    queries += [point for ring in holes for point in ring]
    queries += [(0.000001, 1.0), (-0.000001, 1.0), (1.0, 1.0), (101.0, 0.0)]
    for point in queries:
        expected = min(
            _polygon_inside_distance(point, outer),
            *(-_polygon_inside_distance(point, ring) for ring in holes),
        )
        assert feature.inside_distance(point) == pytest.approx(expected, abs=1e-12)
    original = _RingDistance.__call__
    evaluated = []

    def tracked(ring, point):
        evaluated.append(ring.points)
        return original(ring, point)

    monkeypatch.setattr(_RingDistance, "__call__", tracked)
    assert feature.inside_distance((99.0, 0.0)) == 1.0
    assert evaluated == [outer]
    evaluated.clear()
    # The outer boundary is far away. Once the nearest hole establishes
    # clearance, other initially eligible rings must not all be scanned.
    assert feature.inside_distance((3.0, 1.0)) == 1.0
    assert evaluated == [outer, holes[60]]


def test_horizontal_reuse_preserves_near_boundary_values_and_evicts():
    feature = _Feature("square", ((0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)))
    for index in range(300):
        point = (index / 1000.0, 2.0)
        assert feature.inside_distance(point) == _polygon_inside_distance(point, feature.points)
    assert len(feature.horizontal_distances) == 256
    assert feature.inside_distance((-0.000001, 2.0)) < 0.0
    assert feature.inside_distance((0.000001, 2.0)) > 0.0
    assert feature.inside_distance((0.0, 2.0)) == 0.0
