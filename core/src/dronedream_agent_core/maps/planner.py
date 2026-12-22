"""Metric 3-D global planning over qualified static collision semantics.

The topology graph remains useful for named places and for bounding the search, but
it is deliberately not treated as the flight path.  This module searches the
qualified collision geometry with the complete vehicle envelope plus an explicit
operational margin.  It therefore produces genuinely different paths when free
space permits instead of applying different scores to the same graph chain.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import sys
import time
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from types import MappingProxyType
from typing import Any

from dronedream_agent_core.assets import MAX_SEMANTIC_BYTES
from dronedream_agent_core.contracts import GraphRoute, MapAsset, RouteQuery, Vector3
from dronedream_agent_core.maps.collision import (
    _clearance,
    planning_collision_primitives,
    primitive_bounds,
)
from dronedream_agent_core.maps.preferred_airspace import PreferredAirspace, checked_point
from dronedream_agent_core.maps.traversability import TraversableAirspace
from dronedream_agent_core.navigation import shortest_route
from dronedream_agent_core.plugins.files import read_plugin_file
from dronedream_plugin_sdk.protocol import decode_json

GridKey = tuple[int, int, int]
Point = tuple[float, float, float]
_Bound = tuple[int, Point, Point]


@dataclass
class _SearchBudget:
    remaining_expansions: int
    deadline: float | None


@dataclass(frozen=True)
class MetricPlannerPolicy:
    search_algorithm: str = "3d-a-star"
    resolution_m: float = 0.45
    required_clearance_m: float = 0.36
    search_padding_m: float = 3.0
    vertical_cost_multiplier: float = 2.4
    clearance_cost_weight: float = 0.18
    corridor_penalty_weight: float = 0.0
    corridor_penalty_radius_cells: int = 2
    maximum_expansions: int = 450_000
    maximum_search_seconds: float | None = None
    preferred_airspace_weight: float = 1.5
    allow_semantic_endpoint_projection: bool = False
    maximum_semantic_endpoint_projection_m: float = 2.5

    # 功能：
    #   校验规划精度、非负代价和计算预算，禁止 NaN、布尔或负惩罚破坏有界 A* 搜索。
    # 输入：
    #   self：不可变的规划策略配置。
    # 输出：
    #   None：不返回业务数据。
    def __post_init__(self) -> None:
        if self.search_algorithm not in {"3d-a-star", "3d-theta-star"}:
            raise ValueError("metric planner search algorithm is unsupported")
        for name in ("resolution_m", "required_clearance_m", "search_padding_m",
                     "vertical_cost_multiplier", "clearance_cost_weight", "corridor_penalty_weight",
                     "maximum_search_seconds", "preferred_airspace_weight"):
            value = getattr(self, name)
            if name == "maximum_search_seconds" and value is None:
                continue
            if type(value) not in (int, float) or not 0 <= value <= sys.float_info.max:
                raise ValueError(f"metric planner {name} must be finite and non-negative")
        if (type(self.corridor_penalty_radius_cells) is not int
                or not 0 <= self.corridor_penalty_radius_cells <= 64):
            raise ValueError("metric planner corridor penalty radius is outside its budget")
        if type(self.maximum_expansions) is not int:
            raise ValueError("maximum expansions must be an integer")
        if not 0.15 <= self.resolution_m <= 2.0:
            raise ValueError("metric planner resolution is outside the supported range")
        if self.required_clearance_m < 0:
            raise ValueError("required clearance must not be negative")
        if self.search_padding_m <= 0:
            raise ValueError("search padding must be positive")
        if self.vertical_cost_multiplier < 1:
            raise ValueError("vertical motion must not be cheaper than horizontal motion")
        if self.maximum_expansions < 1:
            raise ValueError("maximum expansions must be positive")
        if self.maximum_search_seconds is not None and self.maximum_search_seconds <= 0:
            raise ValueError("maximum search duration must be positive")
        if type(self.allow_semantic_endpoint_projection) is not bool:
            raise ValueError("semantic endpoint projection policy must be boolean")
        if (
            type(self.maximum_semantic_endpoint_projection_m) not in (int, float)
            or not 0 < self.maximum_semantic_endpoint_projection_m <= 5.0
        ):
            raise ValueError("semantic endpoint projection distance is outside its budget")


# 功能：
#   复用碰撞模块的完整旋转包围盒并膨胀操作余量，避免路径索引漏掉倾斜楼板。
# 输入：
#   primitive：已加载的米制碰撞图元。
#   expansion_m：需要在各轴保守扩张的距离。
# 输出：
#   bounds：扩张后的三维最小和最大坐标。
def _primitive_bounds(primitive: dict[str, Any], expansion_m: float) -> tuple[Point, Point]:
    bounds = primitive_bounds(primitive, expansion_m)
    return bounds


class _BoundsTree:
    def __init__(self, entries: list[_Bound]) -> None:
        self.low = tuple(min(low[a] for _, low, _ in entries) for a in range(3))
        self.high = tuple(max(high[a] for _, _, high in entries) for a in range(3))
        self.children: tuple[_BoundsTree, ...] = ()
        self.entries = entries
        if len(entries) <= 8:
            return

        def spread(axis: int) -> float:
            centers = [low[axis] / 2 + high[axis] / 2 for _, low, high in entries]
            return max(centers) - min(centers)

        axis = max(range(3), key=spread)
        entries.sort(key=lambda entry: entry[1][axis] / 2 + entry[2][axis] / 2)
        middle = len(entries) // 2
        self.children = (_BoundsTree(entries[:middle]), _BoundsTree(entries[middle:]))
        self.entries = []

    def query(self, point: Point) -> Iterator[int]:
        if any(point[a] < self.low[a] or point[a] > self.high[a] for a in range(3)):
            return
        for child in self.children:
            yield from child.query(point)
        for index, low, high in self.entries:
            if all(low[a] <= point[a] <= high[a] for a in range(3)):
                yield index


class KnownMapMetricPlanner:
    """A* planner whose occupancy source is qualified metric collision geometry."""

    _BIN_SIZES_M = (2., 4., 8., 16., 32., 64.)
    _MAX_PRIMITIVE_CELLS = 1_000_000
    _MAX_INDEX_CELLS = 2_000_000

    # 功能：
    #   1. 从同一有界文件快照解析静态几何并计算摘要，可与独立净空报告绑定。
    #   2. 依据机体包络建立有界粗筛索引和路线缓存，图节点仅用于命名及搜索范围。
    # 输入：
    #   self：新规划器。
    #   graph：可选拓扑图；仅查询净空时允许为空。
    #   semantic_path：静态碰撞语义文件。
    #   vehicle_diameter_m、vehicle_height_m：完整机体尺寸。
    #   policy：分辨率、操作净空及搜索预算。
    #   expected_semantic_sha256：可选的上游已批准地图摘要。
    # 输出：
    #   None：不返回业务数据。
    def __init__(
        self,
        *,
        graph: MapAsset | None,
        semantic_path: Path,
        vehicle_diameter_m: float,
        vehicle_height_m: float,
        policy: MetricPlannerPolicy | None = None,
        expected_semantic_sha256: str | None = None,
    ) -> None:
        if any(type(value) not in (int, float) or not 0 < value <= sys.float_info.max
               for value in (vehicle_diameter_m, vehicle_height_m)):
            raise ValueError("vehicle envelope dimensions must be positive")
        raw = read_plugin_file(semantic_path, limit=MAX_SEMANTIC_BYTES)
        semantic_sha256 = hashlib.sha256(raw).hexdigest()
        if expected_semantic_sha256 is not None and semantic_sha256 != expected_semantic_sha256:
            raise ValueError("qualified static map semantic hash mismatch")
        semantic = decode_json(raw, limit=MAX_SEMANTIC_BYTES, node_limit=1_000_000)
        if not isinstance(semantic, dict):
            raise ValueError("semantic artifact has no collision primitives")
        primitives = planning_collision_primitives(semantic)
        self.graph = graph
        self.semantic_path = semantic_path
        self.semantic_sha256 = semantic_sha256
        self.vehicle_radius_m = vehicle_diameter_m / 2
        self.vehicle_half_height_m = vehicle_height_m / 2
        self.policy = policy or MetricPlannerPolicy()
        # 数值已经由统一入口验证；冻结独立副本，避免每个采样点重复解析数千个图元。
        self.primitives = tuple(MappingProxyType(primitive) for primitive in primitives)
        self.preferred_airspace = PreferredAirspace(
            semantic, {"semantic_file_sha256": semantic_sha256},
            self.vehicle_radius_m, vehicle_height_m)
        self.nodes = {node.node_id: node for node in graph.nodes} if graph is not None else {}
        self._route_cache: dict[tuple[str, str, Point, Point], GraphRoute] = {}
        self._topology_segment_cache: dict[tuple[Point, Point], bool] = {}
        self._spatial: dict[GridKey, list[int]] = defaultdict(list)
        # Independent route validation samples at .1 m and deducts half a
        # sample step. Preserve that proof margin on constrained outdoor maps.
        self._required_clearance_m = self.policy.required_clearance_m + (
            .05 if "traversability" in semantic else 0.)
        self._clearance_cap_m = self._required_clearance_m + self.policy.resolution_m
        self.traversability = TraversableAirspace(
            semantic, primitives, radius_m=self.vehicle_radius_m,
            half_height_m=self.vehicle_half_height_m, clearance_cap_m=self._clearance_cap_m)
        # 圆形障碍检查采用机体外包球，索引必须使用同样的外包半径，不能只取最大半轴。
        expansion = math.hypot(self.vehicle_radius_m, self.vehicle_half_height_m)
        expansion += self._clearance_cap_m
        bounds = []
        for index, primitive in enumerate(primitives):
            low, high = _primitive_bounds(primitive, expansion)
            if any(not math.isfinite(value) for value in (*low, *high)) or any(
                low[axis] > high[axis] for axis in range(3)
            ):
                raise ValueError("metric planner primitive bounds invalid")
            bounds.append((index, low, high))
        self._large: _BoundsTree | None = None
        counts = self._select_grid(bounds)
        if counts:
            bounds.sort(key=lambda entry: counts[entry[0]])
            total = sum(counts)
            large = []
            while bounds and (total > self._MAX_INDEX_CELLS
                              or counts[bounds[-1][0]] > self._MAX_PRIMITIVE_CELLS):
                entry = bounds.pop()
                total -= counts[entry[0]]
                large.append(entry)
            self._large = _BoundsTree(large)
            self._select_grid(bounds)
        for index, low, high in bounds:
            for key in self._bin_range(low, high):
                self._spatial[key].append(index)

    def _select_grid(self, bounds: list[_Bound]) -> list[int]:
        for size in self._BIN_SIZES_M:
            self._spatial_bin_m = size
            counts = [self._bin_count(low, high) for _, low, high in bounds]
            if (sum(counts) <= self._MAX_INDEX_CELLS
                    and max(counts, default=0) <= self._MAX_PRIMITIVE_CELLS):
                return []
        return counts

    def _bin_count(self, low: Point, high: Point) -> int:
        first, last = self._bin_key(low), self._bin_key(high)
        return math.prod(last[i] - first[i] + 1 for i in range(3))

    # 功能：
    #   将世界坐标映射到粗筛网格，负坐标使用向下取整，不能截断到零。
    # 输入：
    #   self：当前规划器。
    #   point：世界米制三维坐标。
    # 输出：
    #   key：空间索引的整数键。
    def _bin_key(self, point: Point) -> GridKey:
        return tuple(math.floor(value / self._spatial_bin_m) for value in point)  # type: ignore[return-value]

    # 功能：
    #   枚举包围盒覆盖的空间桶，在分配列表前检查单图元索引预算。
    # 输入：
    #   self：当前规划器。
    #   low、high：保守包围盒下界与上界。
    # 输出：
    #   keys：需登记图元的空间桶键列表。
    def _bin_range(self, low: Point, high: Point) -> list[GridKey]:
        first = self._bin_key(low)
        last = self._bin_key(high)
        if math.prod(max(0, last[i] - first[i] + 1) for i in range(3)) > self._MAX_PRIMITIVE_CELLS:
            raise ValueError("metric planner primitive index budget exceeded")
        return [
            (x, y, z)
            for x in range(first[0], last[0] + 1)
            for y in range(first[1], last[1] + 1)
            for z in range(first[2], last[2] + 1)
        ]

    # 功能：
    #   对冻结几何计算饱和净空下界；索引外图元距机体必大于饱和值，不能把漏选当作无限净空。
    # 输入：
    #   self：当前规划器。
    #   point：机体碰撞包络中心坐标。
    # 输出：
    #   clearance_m：不超过真实保守净空及饱和值的有限距离，不代表实时障碍感知。
    def clearance(self, point: Point) -> float:
        point = checked_point(point)
        candidates: Iterable[int] = self._spatial.get(self._bin_key(point), ())
        if self._large is not None:
            candidates = chain(candidates, self._large.query(point))
        clearance_m = min(self._clearance_cap_m, self.traversability.clearance(point)[0])
        for index in candidates:
            value = _clearance(
                point,
                self.primitives[index],
                radius_m=self.vehicle_radius_m,
                half_height_m=self.vehicle_half_height_m,
            )
            if not math.isfinite(value):
                raise ValueError("metric planner clearance overflow")
            clearance_m = min(clearance_m, value)
        return clearance_m

    # 功能：
    #   以净空的 1-Lipschitz 下界证明整段安全；近障段自适应细分，无法证明时保守拒绝。
    # 输入：
    #   self：当前规划器。
    #   start、end：线段端点。
    # 输出：
    #   free：包括采样点之间的整条线段均满足操作净空时为真。
    def _segment_is_free(self, start: Point, end: Point) -> bool:
        start, end = checked_point(start), checked_point(end)
        pending = [(start, end, self.clearance(start), self.clearance(end))]
        checks = 0
        while pending:
            first, last, first_clearance, last_clearance = pending.pop()
            distance = math.dist(first, last)
            minimum = min(first_clearance, last_clearance)
            if minimum < self._required_clearance_m:
                return False
            # 到最近端点至多半段长；这是真正的连续净空证明，不是跳过中间障碍。
            if minimum - distance / 2 >= self._required_clearance_m:
                continue
            # 端点余量可能只有几毫米，不能在厘米级停止并误判整条窄通道不可达。
            if distance <= 0.0001:
                return False
            checks += 1
            if checks > 250_000:
                raise ValueError("metric segment proof budget exceeded")
            middle = tuple((first[axis] + last[axis]) / 2 for axis in range(3))
            middle_clearance = self.clearance(middle)
            pending.append((middle, last, middle_clearance, last_clearance))
            pending.append((first, middle, first_clearance, middle_clearance))
        return True

    # 功能：
    #   用命名拓扑路线限定搜索范围，同时包含当前实测起终点，不把无人机吸回旧图节点。
    # 输入：
    #   self：带拓扑图的规划器。
    #   query：命名起终点查询。
    #   exact_start、exact_goal：当前真实任务起终点。
    # 输出：
    #   bounds：本次有界搜索空间的下界和上界。
    def _search_bounds(
        self,
        query: RouteQuery,
        *,
        exact_start: Point,
        exact_goal: Point,
    ) -> tuple[Point, Point]:
        if self.graph is None:
            raise ValueError("topology graph is required for bounded global planning")
        topology_bounded = True
        try:
            baseline = shortest_route(
                self.graph,
                query.model_copy(update={"require_flight_verified_edges": False}),
            )
        except ValueError:
            topology_bounded = False
            # A semantic operation point can intentionally be disconnected
            # from the historical, flight-evidence graph.  In that case the
            # named endpoints still bound a finite metric search; the current
            # collision geometry, vehicle envelope and clearance validator own
            # the route itself.  This is the path used by imported maps whose
            # delivery zones were derived from geometry rather than authored
            # as fixed waypoint chains.
            points = [exact_start, exact_goal]
        else:
            points = [(point.x, point.y, point.z) for point in baseline.positions_m]
        # The graph supplies a broad search corridor, never an instruction to
        # snap a live vehicle or a revised semantic action pose back onto an
        # old route node.
        points.extend((exact_start, exact_goal))
        padding = self.policy.search_padding_m
        preferred_upper = max(
            (band.preferred_upper_z_m for point in points
             if (band := self.preferred_airspace.band_at(point)) is not None),
            default=max(point[2] for point in points))
        known_transit_upper = max(
            (node.position_m.z for node in self.graph.nodes),
            default=max(point[2] for point in points),
        )
        minimum_z = min(point[2] for point in points) - padding
        if not topology_bounded:
            # With no authored corridor there is no map fact that permits a
            # shortcut below both named outdoor operation poses.  Keep the
            # free-space search at or above the lower endpoint; obstacles can
            # still make it climb or move laterally.
            minimum_z = min(exact_start[2], exact_goal[2])
        bounds = (
            (
                min(point[0] for point in points) - padding,
                min(point[1] for point in points) - padding,
                minimum_z,
            ),
            (
                max(point[0] for point in points) + padding,
                max(point[1] for point in points) + padding,
                max(
                    max(point[2] for point in points) + padding,
                    preferred_upper,
                    known_transit_upper,
                ),
            ),
        )
        if self.traversability.bounds_m is not None:
            # Historical flight nodes may be above roofs. They cannot enlarge
            # the hard ground-relative operating volume of this map revision.
            allowed_low, allowed_high = self.traversability.bounds_m
            bounds = ((bounds[0][0], bounds[0][1], allowed_low[2]),
                      (bounds[1][0], bounds[1][1], allowed_high[2]))
        return bounds

    def connect(self, start: Vector3, goal: Vector3) -> GraphRoute:
        """Join two measured metric poses, without snapping either to a graph node."""
        a = checked_point((start.x, start.y, start.z))
        b = checked_point((goal.x, goal.y, goal.z))
        domain = self.traversability.bounds_m
        if not self.traversability.active or domain is None:
            raise ValueError("airspace required for inflight planning")
        query = RouteQuery(start_node="current", goal_node="rejoin")
        if self._segment_is_free(a, b):
            return self._route_from_points(query, [a, b])
        padding = self.policy.search_padding_m
        low = (min(a[0], b[0]) - padding, min(a[1], b[1]) - padding, domain[0][2])
        high = (max(a[0], b[0]) + padding, max(a[1], b[1]) + padding, domain[1][2])
        duration = self.policy.maximum_search_seconds
        budget = _SearchBudget(self.policy.maximum_expansions,
                               time.monotonic() + duration if duration is not None else None)
        for left, right in self._search_windows((low, high)):
            try:
                return self._plan_in_bounds(query, a, b, left, right, budget, None)
            except ValueError as error:
                if str(error) != "no metric route satisfies operational clearance":
                    raise
        raise ValueError("no safe rejoin path")

    def _search_windows(self, initial: tuple[Point, Point]):
        """Expand to the mapped domain when an endpoint box misses a real detour."""
        low, high = initial
        domain = self.traversability.bounds_m
        if domain is None:
            # Legacy maps have collision bounds, but no authored traversable
            # layer. Retain their 3-D semantics while widening the XY search.
            extents = [primitive_bounds(dict(item)) for item in self.primitives]
            domain = (tuple(min([low[i], *(item[0][i] for item in extents)])
                            for i in range(3)),
                      tuple(max([high[i], *(item[1][i] for item in extents)])
                            for i in range(3)))
        full_low = (min(low[0], domain[0][0]), min(low[1], domain[0][1]), low[2])
        full_high = (max(high[0], domain[1][0]), max(high[1], domain[1][1]), high[2])
        yield low, high
        expansion = self.policy.search_padding_m
        while low[:2] != full_low[:2] or high[:2] != full_high[:2]:
            low = (max(full_low[0], low[0] - expansion),
                   max(full_low[1], low[1] - expansion), low[2])
            high = (min(full_high[0], high[0] + expansion),
                    min(full_high[1], high[1] + expansion), high[2])
            yield low, high
            expansion *= 2

    # 功能：
    #   将命名节点解析为实际端点后求解碰撞几何路线，不伪装为经过真机飞行验证的边。
    # 输入：
    #   self：当前规划器。
    #   query：起终点及路线要求。
    #   prior_corridors：应施加额外代价以探索其他路线的历史走廊。
    # 输出：
    #   route：新的米制几何路线。
    def plan(
        self,
        query: RouteQuery,
        *,
        prior_corridors: list[list[Point]] | None = None,
    ) -> GraphRoute:
        if query.start_node not in self.nodes or query.goal_node not in self.nodes:
            raise ValueError("route endpoint is not present in graph")
        if query.require_flight_verified_edges:
            raise ValueError("metric geometry routes are not flight-verified edges")
        start_node = self.nodes[query.start_node]
        goal_node = self.nodes[query.goal_node]
        # A qualified launch node is an exact vehicle pose, not a semantic area
        # label.  Projecting it can produce a collision-clear route that no longer
        # begins or returns at the PX4 launch binding.  Non-launch semantic targets
        # still use the same deterministic projection in both directions so adjacent
        # route segments remain continuous.
        start_point = (
            start_node.position_m
            if start_node.semantic == "launch"
            else self._semantic_action_pose(start_node.position_m)
        )
        goal_point = (
            goal_node.position_m
            if goal_node.semantic == "launch"
            else self._semantic_action_pose(goal_node.position_m)
        )
        return self.plan_positions(
            query,
            start_position_m=start_point,
            goal_position_m=goal_point,
            prior_corridors=prior_corridors,
        )

    def _semantic_action_pose(self, anchor: Vector3) -> Vector3:
        """Resolve a map label anchor to the nearest clearance-valid operation pose.

        Imported maps commonly place pantry, doorway and launch labels on a wall or
        room boundary.  Those labels identify an area; they are not authoritative live
        vehicle poses.  Initial planning may therefore use a nearby collision-valid pose,
        while ``plan_positions`` deliberately remains fail-closed for measured positions.
        """

        origin = (anchor.x, anchor.y, anchor.z)
        if self.clearance(origin) >= self._required_clearance_m:
            return anchor
        if not self.policy.allow_semantic_endpoint_projection:
            return anchor
        spacing = max(0.15, min(self.policy.resolution_m / 2, 0.3))
        radius = self.policy.maximum_semantic_endpoint_projection_m
        extent = math.ceil(radius / spacing)
        candidates: list[tuple[float, float, float, Point]] = []
        for x_index in range(-extent, extent + 1):
            for y_index in range(-extent, extent + 1):
                for z_index in range(-extent, extent + 1):
                    offset = (x_index * spacing, y_index * spacing, z_index * spacing)
                    distance = math.sqrt(sum(value * value for value in offset))
                    if distance == 0 or distance > radius:
                        continue
                    point = tuple(origin[axis] + offset[axis] for axis in range(3))
                    vertical = abs(offset[2])
                    preference = self.preferred_airspace.cost(point)
                    candidates.append((distance + vertical * 1.4 + preference * 0.1,
                                       distance, vertical, point))
        candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        for _, _, _, point in candidates:
            if self.clearance(point) >= self._required_clearance_m:
                return Vector3(x=point[0], y=point[1], z=point[2])
        raise ValueError("semantic route endpoint has no nearby operational pose")

    # 功能：
    #   1. 在有界三维网格执行 A*，代价包括水平、垂直运动、净空和可选历史走廊惩罚。
    #   2. 保留精确端点，验证连接并简化路线；仅无历史惩罚查询复用对称往返缓存。
    # 输入：
    #   self：当前规划器。
    #   query：命名起终点及验收要求。
    #   start_position_m、goal_position_m：本次权威起终点，不使用旧节点坐标替代。
    #   prior_corridors：可选历史路线点集。
    # 输出：
    #   route：独立持有的三维路线，飞行验证标记为假。
    def plan_positions(
        self,
        query: RouteQuery,
        *,
        start_position_m: Vector3,
        goal_position_m: Vector3,
        prior_corridors: list[list[Point]] | None = None,
    ) -> GraphRoute:
        if query.start_node not in self.nodes or query.goal_node not in self.nodes:
            raise ValueError("route endpoint is not present in graph")
        if query.require_flight_verified_edges:
            raise ValueError("metric geometry routes are not flight-verified edges")
        exact_start = (
            start_position_m.x,
            start_position_m.y,
            start_position_m.z,
        )
        exact_goal = (
            goal_position_m.x,
            goal_position_m.y,
            goal_position_m.z,
        )
        cache_key = (query.start_node, query.goal_node, exact_start, exact_goal)
        # 带历史走廊惩罚的求解不是同一查询，不能误用或覆盖无惩罚的往返路线缓存。
        cached = self._route_cache.get(cache_key) if not prior_corridors else None
        if cached is not None:
            return cached.model_copy(deep=True)
        initial = self._search_bounds(
            query,
            exact_start=exact_start,
            exact_goal=exact_goal,
        )
        if self.clearance(exact_start) < self._required_clearance_m:
            raise ValueError("metric route start violates operational clearance")
        if self.clearance(exact_goal) < self._required_clearance_m:
            raise ValueError("metric route goal violates operational clearance")
        duration = self.policy.maximum_search_seconds
        budget = _SearchBudget(self.policy.maximum_expansions,
                               time.monotonic() + duration if duration is not None else None)
        if self.traversability.active and not prior_corridors:
            route = self._traversable_topology_route(query, exact_start, exact_goal, budget)
            if route is not None:
                self._route_cache[cache_key] = route
                return route.model_copy(deep=True)
        if self.traversability.active:
            if not prior_corridors:
                route = self._ground_roadmap_route(query, exact_start, exact_goal, budget)
                if route is not None:
                    self._route_cache[cache_key] = route
                    return route.model_copy(deep=True)
            route = self._layered_ground_route(query, exact_start, exact_goal,
                                               initial, budget, prior_corridors)
            if route is not None:
                if not prior_corridors:
                    self._route_cache[cache_key] = route
                return route.model_copy(deep=True)
        for low, high in self._search_windows(initial):
            try:
                return self._plan_in_bounds(query, exact_start, exact_goal, low, high,
                                            budget, prior_corridors)
            except ValueError as error:
                if str(error) != "no metric route satisfies operational clearance":
                    raise
        raise ValueError("no metric route satisfies operational clearance across mapped domain")

    def _layered_ground_route(self, query, exact_start, exact_goal, initial, budget, prior):
        """Search broad XY detours before paying for every altitude in a 3-D grid.

        These are genuine collision-constrained A* searches. Vertical endpoint
        connections and every simplified segment still use the same whole-body
        airspace proof. Uneven terrain/obstacles requiring altitude changes can
        fall through to the full 3-D search with a reserved work/time budget.
        """
        domain = self.traversability.bounds_m
        if domain is None:
            return None
        margin = self.vehicle_half_height_m + self._required_clearance_m + .05
        floor, ceiling = domain[0][2] + margin, domain[1][2] - margin
        levels = list(dict.fromkeys((max(floor, exact_start[2], exact_goal[2]),
                                    min(ceiling, floor + 5.), ceiling)))
        for altitude in levels:
            if altitude > ceiling:
                continue
            start, goal = (*exact_start[:2], altitude), (*exact_goal[:2], altitude)
            if (not self._segment_is_free(exact_start, start)
                    or not self._segment_is_free(goal, exact_goal)):
                continue
            allotted = max(1, min(100000, budget.remaining_expansions // 3))
            deadline = (time.monotonic() + max(0., budget.deadline - time.monotonic()) / 3
                        if budget.deadline is not None else None)
            layer_budget = _SearchBudget(allotted, deadline)
            found = None
            try:
                for low, high in self._search_windows(initial):
                    try:
                        found = self._plan_in_bounds(query, start, goal,
                            (*low[:2], altitude), (*high[:2], altitude), layer_budget, prior)
                        break
                    except ValueError as error:
                        if str(error) != "no metric route satisfies operational clearance":
                            raise
            except ValueError as error:
                if str(error) not in {"metric route search deadline exceeded",
                                      "metric route search expansion budget exhausted"}:
                    raise
            finally:
                budget.remaining_expansions -= allotted - layer_budget.remaining_expansions
            if found is not None:
                points = [exact_start,
                          *((p.x, p.y, p.z) for p in found.positions_m), exact_goal]
                points = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
                return self._route_from_points(query, self._simplify(points))
        return None

    def _traversable_topology_route(self, query: RouteQuery, exact_start: Point,
                                   exact_goal: Point, budget: _SearchBudget) -> GraphRoute | None:
        """Search authored road connectivity, proving every edge in the current map.

        This is a fast 2.5-D skeleton for large outdoor maps, not a canned flight
        chain. Edges through roofs, canopy, unparsed land, or insufficient body
        clearance are pruned during A*. A disconnected skeleton still triggers
        the expanding metric search over the actual allowed ground volumes.
        """
        if self.graph is None:
            return None
        positions = {identifier: (n.position_m.x, n.position_m.y, n.position_m.z)
                     for identifier, n in self.nodes.items()}
        positions[query.start_node], positions[query.goal_node] = exact_start, exact_goal
        neighbors: dict[str, list[str]] = defaultdict(list)
        for edge in self.graph.edges:
            neighbors[edge.from_node].append(edge.to_node)
            if edge.bidirectional:
                neighbors[edge.to_node].append(edge.from_node)
        pending = [(math.dist(exact_start, exact_goal), 0., query.start_node)]
        costs = {query.start_node: 0.}
        previous: dict[str, str] = {}
        while pending:
            _, cost, current = heapq.heappop(pending)
            if cost != costs.get(current):
                continue
            if current == query.goal_node:
                chain = [current]
                while chain[-1] != query.start_node:
                    chain.append(previous[chain[-1]])
                points = self._simplify([positions[item] for item in reversed(chain)])
                return self._route_from_points(query, points)
            budget.remaining_expansions -= 1
            if budget.remaining_expansions < 0:
                raise ValueError("metric route search expansion budget exhausted")
            if budget.deadline is not None and time.monotonic() > budget.deadline:
                raise ValueError("metric route search deadline exceeded")
            start = positions[current]
            for neighbor in neighbors[current]:
                end = positions[neighbor]
                candidate = cost + math.dist(start, end)
                if candidate >= costs.get(neighbor, math.inf):
                    continue
                key = (start, end)
                clear = self._topology_segment_cache.get(key)
                if clear is None:
                    clear = self._segment_is_free(start, end)
                    self._topology_segment_cache[key] = clear
                    self._topology_segment_cache[end, start] = clear
                if not clear:
                    continue
                costs[neighbor] = candidate
                previous[neighbor] = current
                heapq.heappush(pending,
                               (candidate + math.dist(end, exact_goal), candidate, neighbor))
        return None

    def _ground_roadmap_route(self, query, exact_start, exact_goal, budget):
        """Preserve narrow lanes using their measured centreline, not grid luck.

        Subdivide authored corridors, sample permitted open areas, and connect
        nearby samples only after a complete swept-volume proof. This geometric
        roadmap repairs missing graph junctions without inventing traversable
        land or connecting pickup points through roofs.
        """
        altitude = max(exact_start[2], exact_goal[2])
        start, goal = (*exact_start[:2], altitude), (*exact_goal[:2], altitude)
        if (not self._segment_is_free(exact_start, start)
                or not self._segment_is_free(goal, exact_goal)):
            return None
        points: list[Point] = []
        ids: dict[Point, int] = {}
        links: dict[int, set[int]] = defaultdict(set)
        bins: dict[tuple[int, int], list[int]] = defaultdict(list)

        def add(point):
            point = (round(point[0], 6), round(point[1], 6), altitude)
            if point not in ids:
                if len(points) >= 30000:
                    raise ValueError("traversable roadmap sample budget exceeded")
                ids[point] = len(points)
                points.append(point)
                bins[math.floor(point[0] / 6), math.floor(point[1] / 6)].append(ids[point])
            return ids[point]

        start_id, goal_id = add(start), add(goal)
        if start_id == goal_id and start != goal:
            goal_id = len(points)
            points.append(goal)
            bins[math.floor(goal[0] / 6), math.floor(goal[1] / 6)].append(goal_id)
        for feature in self.traversability.areas:
            if feature.corridor_radius is not None:
                spacing = max(.5, min(4., feature.corridor_radius))
                previous = None
                for first, last in zip(feature.points, feature.points[1:], strict=False):
                    steps = max(1, math.ceil(math.dist(first, last) / spacing))
                    for step in range(steps + 1):
                        index = add(tuple(first[i] + (last[i] - first[i]) * step / steps
                                          for i in range(2)))
                        if previous is not None and previous != index:
                            links[previous].add(index)
                            links[index].add(previous)
                        previous = index
            else:
                low, high = feature.bounds()
                nx, ny = (math.ceil((high[i] - low[i]) / 3.) for i in range(2))
                if nx * ny > 50000:
                    continue  # Full metric search remains available for huge open regions.
                for x in range(nx + 1):
                    for y in range(ny + 1):
                        point = (low[0] + x * 3., low[1] + y * 3., altitude)
                        if self.clearance(point) >= self._required_clearance_m:
                            add(point)
        # Keep the authoritative endpoint precision even when a sample shares
        # a rounded key. Tiny routes must not collapse onto one lattice node.
        points[start_id], points[goal_id] = start, goal
        queue = [(math.dist(start, goal), 0., start_id)]
        costs = {start_id: 0.}
        previous = {}
        point_clearances = {}
        while queue:
            _, cost, current = heapq.heappop(queue)
            if cost != costs.get(current):
                continue
            if current == goal_id:
                chain = [current]
                while chain[-1] != start_id:
                    chain.append(previous[chain[-1]])
                route_points = [exact_start, *(points[i] for i in reversed(chain)), exact_goal]
                route_points = [p for i, p in enumerate(route_points)
                                if i == 0 or p != route_points[i - 1]]
                return self._route_from_points(query, self._simplify(route_points))
            budget.remaining_expansions -= 1
            if budget.remaining_expansions < 0:
                raise ValueError("metric route search expansion budget exhausted")
            if budget.deadline is not None and time.monotonic() > budget.deadline:
                raise ValueError("metric route search deadline exceeded")
            first = points[current]
            bx, by = math.floor(first[0] / 6), math.floor(first[1] / 6)
            neighbors = set(links[current])
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    neighbors.update(index for index in bins.get((bx + dx, by + dy), ())
                                     if math.dist(first, points[index]) <= 6.)
            for neighbor in sorted(neighbors):
                end = points[neighbor]
                candidate = cost + math.dist(first, end)
                if candidate >= costs.get(neighbor, math.inf):
                    continue
                if neighbor not in point_clearances:
                    point_clearances[neighbor] = self.clearance(end)
                if point_clearances[neighbor] < self._required_clearance_m:
                    continue
                clear = self._topology_segment_cache.get((first, end))
                if clear is None:
                    clear = self._segment_is_free(first, end)
                    self._topology_segment_cache[first, end] = clear
                    self._topology_segment_cache[end, first] = clear
                if clear:
                    costs[neighbor], previous[neighbor] = candidate, current
                    heapq.heappush(queue, (candidate + math.dist(end, goal), candidate, neighbor))
        return None

    def _route_from_points(self, query: RouteQuery, points: list[Point]) -> GraphRoute:
        if len(points) == 1:
            points = [points[0], points[0]]
        digest = hashlib.sha256(json.dumps(points, separators=(",", ":")).encode()).hexdigest()[:12]
        return GraphRoute(
            start_node=query.start_node, goal_node=query.goal_node,
            node_ids=[query.start_node,
                      *(f"metric-{digest}-{i:04d}" for i in range(1, len(points) - 1)),
                      query.goal_node],
            edge_ids=[f"metric-edge-{digest}-{i:04d}" for i in range(len(points) - 1)],
            positions_m=[Vector3(x=p[0], y=p[1], z=p[2]) for p in points],
            route_length_m=sum(math.dist(a, b) for a, b in zip(points, points[1:], strict=False)),
            all_edges_flight_verified=False)

    def _plan_in_bounds(
        self, query: RouteQuery, exact_start: Point, exact_goal: Point,
        low: Point, high: Point, budget: _SearchBudget,
        prior_corridors: list[list[Point]] | None,
    ) -> GraphRoute:
        cache_key = (query.start_node, query.goal_node, exact_start, exact_goal)
        resolution = self.policy.resolution_m
        axis_counts = [math.floor((high[axis] - low[axis]) / resolution) + 1
                       for axis in range(3)]
        if any(count < 1 or count > 100_000 for count in axis_counts):
            raise ValueError("metric planner axis budget exceeded")
        # 保留起终点每个真实坐标分量，使窄门/楼梯内仍可先竖直调整，而不是强迫斜着接上网格。
        axes = [sorted({*(low[axis] + index * resolution for index in range(axis_counts[axis])),
                        exact_start[axis], exact_goal[axis]}) for axis in range(3)]
        if math.prod(len(axis) for axis in axes) > 20_000_000:
            raise ValueError("metric planner grid budget exceeded")

        # 功能：
        #   将包含精确端点坐标的非均匀网格键还原为世界米制坐标。
        # 输入：
        #   key：以本次搜索下界为原点的网格键。
        # 输出：
        #   position：世界三维位置。
        def key_to_point(key: GridKey) -> Point:
            position = tuple(axes[axis][key[axis]] for axis in range(3))
            return position

        # 功能：
        #   将世界位置量化到本次搜索网格；原始精确端点另行保留。
        # 输入：
        #   point：世界三维位置。
        # 输出：
        #   key：最近网格键。
        def point_to_key(point: Point) -> GridKey:
            indices = []
            for axis in range(3):
                right = min(bisect_left(axes[axis], point[axis]), len(axes[axis]) - 1)
                left = max(0, right - 1)
                indices.append(min((left, right),
                                   key=lambda item: abs(axes[axis][item] - point[axis])))
            key = tuple(indices)
            return key

        maximum_key = tuple(len(axis) - 1 for axis in axes)
        start_key = point_to_key(exact_start)
        goal_key = point_to_key(exact_goal)
        point_cache: dict[GridKey, Point] = {}
        clearance_cache: dict[GridKey, float] = {}

        # 功能：
        #   缓存网格坐标换算，并允许精确端点覆盖无法满足净空的量化点。
        # 输入：
        #   key：待查询网格键。
        # 输出：
        #   value：该节点实际使用的世界坐标。
        def point(key: GridKey) -> Point:
            value = point_cache.get(key)
            if value is None:
                value = key_to_point(key)
                point_cache[key] = value
            return value

        # 功能：
        #   检查节点是否仍位于本次有限搜索空间。
        # 输入：
        #   key：待扩展邻居键。
        # 输出：
        #   valid：三个坐标均在边界内时为真。
        def valid_key(key: GridKey) -> bool:
            return all(0 <= key[axis] <= maximum_key[axis] for axis in range(3))

        # 功能：
        #   缓存同一网格节点的几何净空，减少重复碰撞计算。
        # 输入：
        #   key：待查询节点。
        # 输出：
        #   value：完整机体相对静态障碍的净空。
        def key_clearance(key: GridKey) -> float:
            value = clearance_cache.get(key)
            if value is None:
                value = self.clearance(point(key))
                clearance_cache[key] = value
            return value

        if self.clearance(exact_start) < self._required_clearance_m:
            raise ValueError("metric route start violates operational clearance")
        if self.clearance(exact_goal) < self._required_clearance_m:
            raise ValueError("metric route goal violates operational clearance")
        if key_clearance(start_key) < self._required_clearance_m:
            # The exact endpoint is authoritative; retain it as a special grid node.
            point_cache[start_key] = exact_start
            clearance_cache[start_key] = self.clearance(exact_start)
        if key_clearance(goal_key) < self._required_clearance_m:
            point_cache[goal_key] = exact_goal
            clearance_cache[goal_key] = self.clearance(exact_goal)

        penalized: set[GridKey] = set()
        for corridor in prior_corridors or []:
            for corridor_point in corridor:
                center = point_to_key(corridor_point)
                radius = self.policy.corridor_penalty_radius_cells
                penalized.update(
                    (center[0] + dx, center[1] + dy, center[2] + dz)
                    for dx in range(-radius, radius + 1)
                    for dy in range(-radius, radius + 1)
                    for dz in range(-1, 2)
                    if dx * dx + dy * dy <= radius * radius
                )

        moves = [
            (dx, dy, dz)
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for dz in (-1, 0, 1)
            if (dx, dy, dz) != (0, 0, 0)
        ]

        # 功能：
        #   估计剩余水平距离与加权垂直距离，不把非负障碍惩罚加入乐观下界。
        # 输入：
        #   key：当前搜索节点。
        # 输出：
        #   estimate：到目标的基础运动代价下界。
        def heuristic(key: GridKey) -> float:
            position = point(key)
            dx, dy, dz = (position[i] - exact_goal[i] for i in range(3))
            estimate = math.hypot(dx, dy) + abs(dz) * self.policy.vertical_cost_multiplier
            return estimate

        # 功能：
        #   计算两个已知可通行节点之间的运动与偏好代价；连续线段可行性由调用方独立证明。
        # 输入：
        #   first、last：世界三维端点；clearance：目标节点净空；last_key：目标网格键。
        # 输出：
        #   value：非负有限转移代价。
        def transition_cost(
            first: Point,
            last: Point,
            clearance: float,
            last_key: GridKey,
        ) -> float:
            horizontal = math.hypot(last[0] - first[0], last[1] - first[1])
            vertical = abs(last[2] - first[2]) * self.policy.vertical_cost_multiplier
            value = horizontal + vertical
            if self.preferred_airspace.domain is not None:
                value += (
                    math.hypot(horizontal, vertical)
                    * self.policy.preferred_airspace_weight
                    * self.preferred_airspace.cost(last)
                )
            if math.isfinite(clearance):
                value += self.policy.clearance_cost_weight / max(
                    clearance - self._required_clearance_m + 0.05,
                    0.05,
                )
            if last_key in penalized:
                value += self.policy.corridor_penalty_weight
            return value

        queue: list[tuple[float, float, GridKey]] = [(heuristic(start_key), 0.0, start_key)]
        costs = {start_key: 0.0}
        previous: dict[GridKey, GridKey] = {}
        expansions = 0
        while queue:
            _, cost, current = heapq.heappop(queue)
            if cost != costs.get(current):
                continue
            if current == goal_key:
                break
            expansions += 1
            budget.remaining_expansions -= 1
            if budget.remaining_expansions < 0:
                raise ValueError("metric route search expansion budget exhausted")
            if (
                budget.deadline is not None
                and expansions % 64 == 0
                and time.monotonic() > budget.deadline
            ):
                raise ValueError("metric route search deadline exceeded")
            current_point = point(current)
            for dx, dy, dz in moves:
                neighbor = (current[0] + dx, current[1] + dy, current[2] + dz)
                if not valid_key(neighbor):
                    continue
                clearance = key_clearance(neighbor)
                if clearance < self._required_clearance_m:
                    continue
                neighbor_point = point(neighbor)
                predecessor = current
                candidate = cost + transition_cost(
                    current_point,
                    neighbor_point,
                    clearance,
                    neighbor,
                )
                segment_proven = False
                if self.policy.search_algorithm == "3d-theta-star" and current in previous:
                    anchor = previous[current]
                    anchor_point = point(anchor)
                    anchor_candidate = costs[anchor] + transition_cost(
                        anchor_point,
                        neighbor_point,
                        clearance,
                        neighbor,
                    )
                    if (
                        anchor_candidate <= candidate + 1e-12
                        and self._segment_is_free(anchor_point, neighbor_point)
                    ):
                        predecessor = anchor
                        candidate = anchor_candidate
                        segment_proven = True
                if candidate < costs.get(neighbor, math.inf):
                    # 没有更低代价的边不会进入路线，先剪枝再做昂贵的连续碰撞证明。
                    if not segment_proven and not self._segment_is_free(
                        current_point,
                        neighbor_point,
                    ):
                        continue
                    costs[neighbor] = candidate
                    previous[neighbor] = predecessor
                    heapq.heappush(queue, (candidate + heuristic(neighbor), candidate, neighbor))
        if goal_key not in costs:
            raise ValueError("no metric route satisfies operational clearance")

        keys = [goal_key]
        while keys[-1] != start_key:
            keys.append(previous[keys[-1]])
        keys.reverse()
        raw_points = [exact_start, *(point(key) for key in keys[1:-1]), exact_goal]
        simplified = self._simplify(raw_points)
        digest = hashlib.sha256(
            json.dumps(simplified, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:12]
        node_ids = [
            query.start_node,
            *(f"metric-{digest}-{index:04d}" for index in range(1, len(simplified) - 1)),
            query.goal_node,
        ]
        edge_ids = [f"metric-edge-{digest}-{index:04d}" for index in range(len(simplified) - 1)]
        route = GraphRoute(
            start_node=query.start_node,
            goal_node=query.goal_node,
            node_ids=node_ids,
            edge_ids=edge_ids,
            positions_m=[Vector3(x=item[0], y=item[1], z=item[2]) for item in simplified],
            route_length_m=sum(
                math.dist(first, second)
                for first, second in zip(simplified, simplified[1:], strict=False)
            ),
            all_edges_flight_verified=False,
        )
        if prior_corridors:
            return route.model_copy(deep=True)
        self._route_cache[cache_key] = route
        reverse_key = (query.goal_node, query.start_node, exact_goal, exact_start)
        # Collision geometry is symmetric, but the named topology need not be.
        # Cache a reversed metric path only when the map independently permits
        # travel in that direction; otherwise a one-way lane would silently
        # become a fabricated return route on the next query.
        reverse_query = query.model_copy(
            update={"start_node": query.goal_node, "goal_node": query.start_node}
        )
        try:
            if self.graph is None:
                raise ValueError("topology graph is required for reverse route caching")
            shortest_route(self.graph, reverse_query)
        except ValueError:
            self._route_cache.pop(reverse_key, None)
        else:
            self._route_cache[reverse_key] = GraphRoute(
                start_node=query.goal_node,
                goal_node=query.start_node,
                node_ids=list(reversed(route.node_ids)),
                edge_ids=list(reversed(route.edge_ids)),
                positions_m=list(reversed(route.positions_m)),
                route_length_m=route.route_length_m,
                all_edges_flight_verified=route.all_edges_flight_verified,
            )
        return route.model_copy(deep=True)

    # 功能：
    #   贪心选择满足净空的最远可直达点，连相邻点和两点路线也必须复验，不能漏检端点接驳。
    # 输入：
    #   self：当前规划器。
    #   points：网格搜索得到且保留精确端点的原始路线。
    # 输出：
    #   output：通过线段净空检查的简化路线。
    def _simplify(self, points: list[Point]) -> list[Point]:
        if len(points) <= 2:
            if len(points) == 2 and not self._segment_is_free(points[0], points[1]):
                raise ValueError("metric route endpoint connection violates operational clearance")
            return points
        output = [points[0]]
        preference_prefix = [0.0]
        for first, second in zip(points, points[1:], strict=False):
            preference_prefix.append(
                preference_prefix[-1] + self._preference_integral(first, second))
        anchor = 0
        while anchor < len(points) - 1:
            candidate = len(points) - 1
            while candidate > anchor + 1:
                if (self._segment_is_free(points[anchor], points[candidate])
                        and self._preference_integral(points[anchor], points[candidate])
                        <= preference_prefix[candidate] - preference_prefix[anchor] + 0.05):
                    break
                candidate -= 1
            if not self._segment_is_free(points[anchor], points[candidate]):
                raise ValueError("metric route endpoint connection violates operational clearance")
            output.append(points[candidate])
            anchor = candidate
        return output

    # 功能：
    #   对捷径积分软偏离代价，防止几何简化把已规划的爬升抹平成低空直线。
    # 输入：
    #   start、end：待检查线段。
    # 输出：
    #   cost：按米累积的软偏离代价。
    def _preference_integral(self, start: Point, end: Point) -> float:
        if self.preferred_airspace.domain is None or self.policy.preferred_airspace_weight == 0:
            return 0.0
        distance = math.dist(start, end)
        count = max(1, math.ceil(distance / 0.25))
        cost = distance / count * sum(self.preferred_airspace.cost(tuple(
            start[axis] + (end[axis] - start[axis]) * (index + 0.5) / count
            for axis in range(3))) for index in range(count))
        return cost


# 功能：
#   使用指定机体和操作净空创建一次性规划器，求解命名端点之间的静态几何路线。
# 输入：
#   graph、semantic_path：拓扑命名图和碰撞语义文件。
#   query：路线查询。
#   vehicle_diameter_m、vehicle_height_m、required_clearance_m：机体尺寸及净空要求。
# 输出：
#   route：经局部几何采样检查的路线，不授予真实飞行资格。
def metric_clearance_route(
    graph: MapAsset,
    semantic_path: Path,
    query: RouteQuery,
    *,
    vehicle_diameter_m: float,
    vehicle_height_m: float,
    required_clearance_m: float = 0.36,
) -> GraphRoute:
    planner = KnownMapMetricPlanner(
        graph=graph,
        semantic_path=semantic_path,
        vehicle_diameter_m=vehicle_diameter_m,
        vehicle_height_m=vehicle_height_m,
        policy=MetricPlannerPolicy(required_clearance_m=required_clearance_m),
    )
    return planner.plan(query)
