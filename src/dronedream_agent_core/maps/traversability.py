"""Hard, map-bound 2.5-D operating volumes, shared by planning and validation.

Allowed ground areas/corridors are lifted into genuine volumes. Building and
canopy footprints are excluded at *every* altitude, including above their roofs.
The distance functions are conservative 1-Lipschitz lower bounds so continuous
segment proofs and sampled clearance validation use exactly the same policy.
"""

from __future__ import annotations

import math
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np

XY = tuple[float, float]
Point = tuple[float, float, float]
_ALLOWED_KINDS = {"road", "path", "lawn", "parking", "open-space"}
_EXCLUDED_KINDS = {"building", "tree", "tree-canopy", "canopy"}


def _number(value: Any, name: str) -> float:
    if type(value) not in (int, float) or not -1e9 <= value <= 1e9:
        raise ValueError(f"traversability {name} must be finite")
    return float(value)


def _points(value: Any, *, polygon: bool) -> tuple[XY, ...]:
    if not isinstance(value, list) or not (3 if polygon else 2) <= len(value) <= 16384:
        raise ValueError("traversability shape has invalid vertex count")
    points = []
    for item in value:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("traversability vertices must be XY coordinate pairs")
        points.append((_number(item[0], "x"), _number(item[1], "y")))
    if polygon and points[-1] == points[0]:
        points.pop()
    if len(set(points)) < (3 if polygon else 2):
        raise ValueError("traversability shape is degenerate")
    if polygon:
        area = sum(
            a[0] * b[1] - b[0] * a[1] for a, b in zip(points, [*points[1:], points[0]], strict=True)
        )
        if abs(area) < 1e-9:
            raise ValueError("traversability polygon has zero area")
    return tuple(points)


def _segment_distance(point: XY, start: XY, end: XY) -> float:
    dx, dy = end[0] - start[0], end[1] - start[1]
    squared = dx * dx + dy * dy
    t = (
        max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / squared))
        if squared
        else 0.0
    )
    return math.hypot(point[0] - start[0] - t * dx, point[1] - start[1] - t * dy)


def _polygon_inside_distance(point: XY, polygon: tuple[XY, ...]) -> float:
    """Signed distance: positive inside, negative outside (either winding)."""
    inside = False
    distance = math.inf
    x, y = point
    for start, end in zip(polygon, (*polygon[1:], polygon[0]), strict=True):
        distance = min(distance, _segment_distance(point, start, end))
        if (start[1] > y) != (end[1] > y):
            crossing = start[0] + (y - start[1]) * (end[0] - start[0]) / (end[1] - start[1])
            if x < crossing:
                inside = not inside
    return distance if inside else -distance


class _RingDistance:
    """Evaluate detailed survey rings without a Python loop over every edge.

    All original vertices remain present. This is the same segment distance and
    ray parity calculation as the scalar implementation, not a raster or a
    simplified boundary. Small building footprints use the cheaper scalar path.
    """

    def __init__(self, points: tuple[XY, ...]) -> None:
        self.points = points
        if len(points) >= 64:
            starts = np.asarray(points, dtype=np.float64)
            ends = np.roll(starts, -1, axis=0)
            self.x, self.y = starts.T
            self.dx, self.dy = (ends - starts).T
            self.end_y = ends[:, 1]
            self.squared = self.dx * self.dx + self.dy * self.dy
            self.nonzero = self.squared != 0.0
            self.nonhorizontal = self.dy != 0.0

    def __call__(self, point: XY) -> float:
        if len(self.points) < 64:
            return _polygon_inside_distance(point, self.points)
        x, y = point
        px, py = x - self.x, y - self.y
        projection = np.divide(
            px * self.dx + py * self.dy,
            self.squared,
            out=np.zeros_like(self.squared),
            where=self.nonzero,
        )
        projection = np.clip(projection, 0.0, 1.0)
        distance = float(np.min(np.hypot(px - projection * self.dx, py - projection * self.dy)))
        crossing = self.x + np.divide(
            (y - self.y) * self.dx, self.dy, out=np.zeros_like(self.dy), where=self.nonhorizontal
        )
        inside = np.count_nonzero(((self.y > y) != (self.end_y > y)) & (x < crossing)) % 2
        return distance if inside else -distance


@dataclass(frozen=True)
class _Feature:
    identifier: str
    points: tuple[XY, ...]
    corridor_radius: float | None = None
    lower_z: float = 0.0
    upper_z: float = 0.0
    holes: tuple[tuple[XY, ...], ...] = ()

    @cached_property
    def horizontal_distances(self) -> OrderedDict:
        # Static XY geometry is independent of altitude and aircraft envelope.
        # Keep only exact queries; reuse during vertical and shared path checks.
        return OrderedDict()

    def inside_distance(self, point: XY) -> float:
        key = tuple(point)
        cache = self.horizontal_distances
        if key in cache:
            return cache[key]
        distance = self._inside_distance(key)
        if len(cache) >= 256:
            cache.popitem(last=False)
        cache[key] = distance
        return distance

    def _inside_distance(self, point: XY) -> float:
        if self.corridor_radius is None:
            exterior, holes = self.ring_distances
            distance = exterior(point)
            if holes:
                low, high = self.hole_bounds
                query = np.asarray(point)
                outside = np.maximum(np.maximum(low - query, query - high), 0.0)
                lower = np.hypot(outside[:, 0], outside[:, 1])
                # Outside a hole's containing rectangle, its boundary cannot
                # be closer than the rectangle. Keep touching/inside boxes
                # and a roundoff allowance; evaluate their original rings.
                indices = np.flatnonzero((lower == 0.0) | (lower <= distance + 1e-9))
                # A nearby hole tightens the bound for every remaining ring.
                # Visit bounding boxes in distance order, retaining all boxes
                # containing the query even when signed clearance is negative.
                for index in indices[np.argsort(lower[indices])]:
                    if lower[index] > 0.0 and lower[index] > distance + 1e-9:
                        break
                    distance = min(distance, -holes[index](point))
            return distance
        return self.corridor_radius - min(
            _segment_distance(point, a, b)
            for a, b in zip(self.points, self.points[1:], strict=False)
        )

    @cached_property
    def ring_distances(self) -> tuple[_RingDistance, tuple[_RingDistance, ...]]:
        return _RingDistance(self.points), tuple(_RingDistance(hole) for hole in self.holes)

    @cached_property
    def hole_bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return (
            np.asarray([(min(p[0] for p in ring), min(p[1] for p in ring)) for ring in self.holes]),
            np.asarray([(max(p[0] for p in ring), max(p[1] for p in ring)) for ring in self.holes]),
        )

    @cached_property
    def bounding_box(self) -> tuple[XY, XY]:
        radius = self.corridor_radius or 0.0
        return (
            tuple(min(p[i] for p in self.points) - radius for i in range(2)),
            tuple(max(p[i] for p in self.points) + radius for i in range(2)),
        )

    def bounds(self) -> tuple[XY, XY]:
        return self.bounding_box

    def inside_distance_upper_bound(self, point: XY) -> float:
        """A containing rectangle bounds signed distance without replacing the shape."""
        (low_x, low_y), (high_x, high_y) = self.bounding_box
        x, y = point
        dx, dy = max(low_x - x, 0.0, x - high_x), max(low_y - y, 0.0, y - high_y)
        distance = (
            -math.hypot(dx, dy) if dx or dy else min(x - low_x, high_x - x, y - low_y, high_y - y)
        )
        # Keep the broad phase outward rounded, including at equal/touching
        # boundaries. The exact polygon/corridor remains the final authority.
        return distance + 1e-12 * max(
            1.0, abs(x), abs(y), abs(low_x), abs(low_y), abs(high_x), abs(high_y)
        )


class TraversableAirspace:
    """Optional legacy compatibility; a present layer is always strictly enforced.

    A point must fit wholly inside an authored polygon or corridor. Overlapping
    regions form the permitted union; producers should overlap junction regions
    by the aircraft envelope rather than rely on touching polygon boundaries.
    No topology edge or learned proposal can relax this operating domain.
    """

    _BIN_M = 8.0

    def __init__(
        self,
        semantic: dict[str, Any],
        primitives: list[dict[str, Any]],
        *,
        radius_m: float,
        half_height_m: float,
        clearance_cap_m: float = 10.0,
    ) -> None:
        for name, value in (
            ("radius", radius_m),
            ("half height", half_height_m),
            ("clearance cap", clearance_cap_m),
        ):
            if _number(value, name) < 0 or (name == "clearance cap" and value == 0):
                raise ValueError(f"traversability {name} must be nonnegative with positive cap")
        self.active = "traversability" in semantic
        self.radius_m = radius_m
        self.half_height_m = half_height_m
        self.cap = clearance_cap_m
        self.areas: tuple[_Feature, ...] = ()
        self.exclusions: tuple[_Feature, ...] = ()
        self.bounds_m: tuple[Point, Point] | None = None
        self._areas_by_bin: dict[tuple[int, int], list[_Feature]] = defaultdict(list)
        self._exclusions_by_bin: dict[tuple[int, int], list[_Feature]] = defaultdict(list)
        if not self.active:
            return
        layer = semantic["traversability"]
        if (
            not isinstance(layer, dict)
            or layer.get("schema_version") != "dronedream.traversability.v1"
            or layer.get("required") is not True
        ):
            raise ValueError("traversability layer must declare its supported required schema")
        lower = _number(layer.get("minimum_agl_m"), "minimum AGL")
        upper = _number(layer.get("maximum_agl_m"), "maximum AGL")
        if not 0 <= lower < upper <= 1000:
            raise ValueError("traversability altitude envelope invalid")
        areas: list[_Feature] = []
        exclusions: list[_Feature] = []
        vertex_count = 0
        identifiers: set[str] = set()
        for field in ("areas", "corridors", "exclusions"):
            entries = layer.get(field, [])
            if not isinstance(entries, list) or len(entries) > 10000:
                raise ValueError("traversability feature budget exceeded")
            for item in entries:
                if not isinstance(item, dict):
                    raise ValueError("traversability feature must be an object")
                identifier = item.get("id")
                if not isinstance(identifier, str) or not identifier or identifier in identifiers:
                    raise ValueError("traversability feature IDs must be unique nonempty strings")
                identifiers.add(identifier)
                excluded = field == "exclusions"
                if item.get("kind") not in (_EXCLUDED_KINDS if excluded else _ALLOWED_KINDS):
                    raise ValueError("traversability feature kind is unsupported")
                corridor = field == "corridors"
                points = _points(
                    item.get("centerline_xy_m" if corridor else "polygon_xy_m"),
                    polygon=not corridor,
                )
                holes = tuple(_points(ring, polygon=True) for ring in item.get("holes_xy_m", []))
                vertex_count += len(points) + sum(len(ring) for ring in holes)
                # The complete Uutela forest source contains about 193k canopy
                # vertices. Keep that geometry instead of dropping forest
                # patches merely to fit the older campus-sized import budget.
                if vertex_count > 400000:
                    raise ValueError("traversability vertex budget exceeded")
                width = _number(item.get("width_m"), "corridor width") if corridor else None
                if width is not None and not 0 < width <= 1000:
                    raise ValueError("traversability corridor width invalid")
                ground = 0.0 if excluded else _number(item.get("ground_z_m"), "ground elevation")
                feature = _Feature(
                    identifier,
                    points,
                    width / 2 if width else None,
                    ground + lower,
                    ground + upper,
                    holes,
                )
                (exclusions if excluded else areas).append(feature)
        if not areas:
            raise ValueError("traversability layer has no permitted operating areas")
        # Actual collision footprints remain authoritative even when the vector
        # exclusion layer accidentally omits a building or canopy.
        from dronedream_agent_core.maps.collision import _axis_endpoints, _box_half_sizes

        for index, primitive in enumerate(primitives):
            kind = str(primitive.get("semantic", "")).lower().replace("_", "-")
            if (
                kind not in _EXCLUDED_KINDS
                and kind != "roof"
                and not kind.startswith(("building-", "tree-"))
            ):
                continue
            cx, cy = primitive["center_x"], primitive["center_y"]
            identifier = f"collision-footprint:{primitive.get('name', index)}"
            if "size_x" in primitive:
                hx, hy, _ = _box_half_sizes(primitive)
                yaw = primitive.get("yaw_rad", 0.0)
                c, s = math.cos(yaw), math.sin(yaw)
                points = tuple(
                    (cx + x * c - y * s, cy + x * s + y * c)
                    for x, y in ((-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy))
                )
                exclusions.append(_Feature(identifier, points))
            else:
                length = primitive.get("length_m", primitive.get("height_m", 0.0))
                first, last = _axis_endpoints(primitive, length)
                exclusions.append(
                    _Feature(identifier, (first[:2], last[:2]), primitive["radius_m"])
                )
        self.areas, self.exclusions = tuple(areas), tuple(exclusions)
        lows, highs = zip(*(feature.bounds() for feature in areas), strict=True)
        self.bounds_m = (
            (min(p[0] for p in lows), min(p[1] for p in lows), min(f.lower_z for f in areas)),
            (max(p[0] for p in highs), max(p[1] for p in highs), max(f.upper_z for f in areas)),
        )
        indexed = 0
        for features, index in ((areas, self._areas_by_bin), (exclusions, self._exclusions_by_bin)):
            for feature in features:
                low, high = feature.bounds()
                expansion = self.cap + radius_m
                first = [math.floor((v - expansion) / self._BIN_M) for v in low]
                last = [math.floor((v + expansion) / self._BIN_M) for v in high]
                indexed += (last[0] - first[0] + 1) * (last[1] - first[1] + 1)
                if indexed > 2000000:
                    raise ValueError("traversability spatial index budget exceeded")
                for x in range(first[0], last[0] + 1):
                    for y in range(first[1], last[1] + 1):
                        index[x, y].append(feature)

    @cached_property
    def _exact_clearances(self) -> OrderedDict:
        # The authored geometry is fixed in this instance. These are exact
        # coordinate/envelope queries only, never observed occupancy or a
        # motion permission. New map bindings create a separate instance.
        return OrderedDict()

    def clearance(self, point: Point) -> tuple[float, str]:
        if not self.active:
            return math.inf, ""
        query = (tuple(point), self.radius_m, self.half_height_m, self.cap)
        cache = self._exact_clearances
        result = cache.get(query)
        if result is not None:
            return result
        key = tuple(math.floor(v / self._BIN_M) for v in point[:2])
        permitted = -self.cap
        for feature in self._areas_by_bin.get(key, ()):
            vertical = min(
                point[2] - feature.lower_z - self.half_height_m,
                feature.upper_z - point[2] - self.half_height_m,
            )
            if (
                min(feature.inside_distance_upper_bound(point[:2]) - self.radius_m, vertical)
                <= permitted
            ):
                continue
            distance = min(feature.inside_distance(point[:2]) - self.radius_m, vertical)
            permitted = max(permitted, distance)
        clearance = min(self.cap, permitted)
        reason = "traversability:permitted-ground-volume"
        for feature in self._exclusions_by_bin.get(key, ()):
            if -feature.inside_distance_upper_bound(point[:2]) - self.radius_m >= clearance:
                continue
            distance = -feature.inside_distance(point[:2]) - self.radius_m
            if distance < clearance:
                clearance, reason = distance, f"traversability:{feature.identifier}"
        result = clearance, reason
        if len(cache) >= 4096:
            cache.popitem(last=False)
        cache[query] = result
        return result

    def path_has_clearance(self, points: list[Point], required_clearance_m: float) -> bool:
        """Prove the complete segments fit, refining only near a boundary.

        Signed distance, and its minimum/maximum over the authored volumes,
        is 1-Lipschitz. The nearest endpoint is at most half a segment away,
        so this bound covers its interior without evaluating every 10 cm.
        """
        if not self.active:
            return True
        required = _number(required_clearance_m, "required clearance")
        if not points or len(points) > 100000:
            raise ValueError("traversability path query invalid")
        if any(
            len(p) != 3 or any(type(v) not in (int, float) or not -1e9 <= v <= 1e9 for v in p)
            for p in points
        ):
            raise ValueError("traversability path coordinates invalid")
        distances = [self.clearance(point)[0] for point in points]
        if min(distances) < required:
            return False
        pending = [
            (a, b, da, db)
            for a, b, da, db in zip(points, points[1:], distances, distances[1:], strict=False)
        ]
        work = 0
        while pending:
            first, last, first_clearance, last_clearance = pending.pop()
            length = math.dist(first, last)
            if min(first_clearance, last_clearance) - length / 2 >= required:
                continue
            if length <= 0.001:
                return False
            work += 1
            if work > 250000:
                raise ValueError("traversability path query budget exceeded")
            middle = tuple((a + b) / 2 for a, b in zip(first, last, strict=True))
            clearance = self.clearance(middle)[0]
            if clearance < required:
                return False
            pending.extend(
                (
                    (first, middle, first_clearance, clearance),
                    (middle, last, clearance, last_clearance),
                )
            )
        return True

    def path_clearance(
        self, points: list[Point], *, sample_interval_m: float = 0.1
    ) -> tuple[float, str]:
        """Conservative continuous swept-volume bound, including segment interiors."""
        if not self.active:
            return math.inf, ""
        if not points or len(points) > 100000 or not 0 < sample_interval_m <= 1.0:
            raise ValueError("traversability path query invalid")
        if any(
            len(p) != 3 or any(type(v) not in (int, float) or not -1e9 <= v <= 1e9 for v in p)
            for p in points
        ):
            raise ValueError("traversability path coordinates invalid")
        minimum, reason = self.clearance(points[0])
        count = 0
        for first, last in zip(points, points[1:], strict=False):
            length = math.dist(first, last)
            steps = max(1, math.ceil(length / sample_interval_m))
            count += steps + 1
            if count > 250000:
                raise ValueError("traversability path query budget exceeded")
            penalty = length / (2 * steps)
            for step in range(steps + 1):
                point = tuple(first[i] + (last[i] - first[i]) * step / steps for i in range(3))
                value, identifier = self.clearance(point)
                if value - penalty < minimum:
                    minimum, reason = value - penalty, identifier
        return minimum, reason
