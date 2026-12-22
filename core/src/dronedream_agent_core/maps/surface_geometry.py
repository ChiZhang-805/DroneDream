"""Analytic first-visible surfaces for bounded local map registration.

Rays and geometry are in primitive-local coordinates, in metres. All surfaces,
including unusable rims/tangencies, participate in occlusion. No mesh sampling,
learned confidence, pose fitting, or flight authority is implemented here.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from dronedream_agent_core.sensors.native_scan import backend

_trace_mesh = getattr(backend, 'trace_mesh', None)

BOX, CYLINDER, SPHERE, MESH = 0, 1, 2, 3
MAX_MESH_TRIANGLES = 8192
# Forest maps retain their measured canopy boundaries across bounded mesh
# chunks. The BVH and per-query work budgets keep queries local to those chunks.
MAX_INDEX_MESH_TRIANGLES = 1_048_576
_MESH_LEAF_TRIANGLES = 64
_MESH_RAY_BATCH = 128


@dataclass
class MeshQueryBudget:
    """Bound actual work across all meshes in one map query, before allocation."""

    maximum_triangle_pairs: int = 8_388_608
    maximum_bound_pairs: int = 2_097_152
    triangle_pairs: int = 0
    bound_pairs: int = 0

    # 功能：在求交前扣除真实射线/面工作量；输入：配对数及类型；输出：超额明确拒绝。
    def charge(self, count, *, bounds=False):
        if bounds:
            self.bound_pairs += count
            exceeded = self.bound_pairs > self.maximum_bound_pairs
        else:
            self.triangle_pairs += count
            exceeded = self.triangle_pairs > self.maximum_triangle_pairs
        if exceeded:
            raise ValueError("MAP_ALIGNMENT_LOCAL_MESH_QUERY_BUDGET_EXCEEDED")


class MeshRayIndex:
    """Immutable local-space BVH; every authored triangle remains addressable."""

    # 功能：为完整网格建立局部空间层次，不切断闭合壳、不改变绕序或表面身份。
    # 输入：已校验且只读的三角面数组；输出：每叶最多 64 面的包围层次及缓存法向。
    def __init__(self, triangles):
        if not 1 <= len(triangles) <= MAX_MESH_TRIANGLES:
            raise ValueError("MAP_ALIGNMENT_MESH_BUDGET_INVALID")
        self.triangles = triangles
        self.edge1 = triangles[:, 1] - triangles[:, 0]
        self.edge2 = triangles[:, 2] - triangles[:, 0]
        self.normals = np.cross(self.edge1, self.edge2)
        self.normals /= np.linalg.norm(self.normals, axis=1, keepdims=True)
        lower, upper = triangles.min(axis=1), triangles.max(axis=1)
        centroids = (lower + upper) / 2
        padding = max(float(np.max(np.abs(triangles))), 1.0) * 1e-10
        self.nodes = []

        # 功能：按最长轴稳定分割面集合，保留原 face ID；输入：面索引；输出：节点编号。
        def build(ids):
            lo, hi = lower[ids].min(axis=0) - padding, upper[ids].max(axis=0) + padding
            position = len(self.nodes)
            self.nodes.append(None)
            if len(ids) <= _MESH_LEAF_TRIANGLES:
                ids = np.sort(ids)
                ids.setflags(write=False)
                node = (lo, hi, -1, -1, ids)
            else:
                axis = int(np.argmax(np.ptp(centroids[ids], axis=0)))
                ordered = ids[np.argsort(centroids[ids, axis], kind="stable")]
                split = len(ordered) // 2
                node = (lo, hi, build(ordered[:split]), build(ordered[split:]), None)
            lo.setflags(write=False)
            hi.setflags(write=False)
            self.nodes[position] = node
            return position

        build(np.arange(len(triangles)))
        self.nodes = tuple(self.nodes)
        self.node_lower = np.asarray([node[0] for node in self.nodes])
        self.node_upper = np.asarray([node[1] for node in self.nodes])
        self.node_lower.setflags(write=False)
        self.node_upper.setflags(write=False)
        for array in (self.edge1, self.edge2, self.normals):
            array.setflags(write=False)

        self.packed = self.pack() if _trace_mesh and triangles.dtype == np.float64 else None

    # Immutable layout shared with the optional scan extension. Keep mesh
    # indices stable across tiles and both passes (physical and optical).
    def pack(self):
        nodes = np.zeros((len(self.nodes), 10), dtype=np.float64)
        order = []
        for row, (lower, upper, left, right, faces) in zip(nodes, self.nodes, strict=True):
            row[:3], row[3:6], row[6:8] = lower, upper, (left, right)
            if faces is not None:
                row[8:] = len(order), len(faces)
                order.extend(faces)
        mesh = np.column_stack((self.triangles[:, 0], self.edge1, self.edge2, self.normals))
        return nodes.tobytes(), np.asarray(order, dtype=np.float64).tobytes(), mesh.tobytes()

    # 功能：只枚举射线实际能触及的叶节点；不能按观测终点丢弃前后遮挡或背面。
    # 输入：最多 128 条射线、共享预算、可选首交邻域；输出：真实候选射线和原始面 ID。
    def leaves(self, origins, directions, budget, depths=None, margin=0.0, maximum_ranges=None):
        # A camera batch visits many small BVH nodes. Compute their slabs in
        # one bounded array instead of repeatedly dispatching tiny reductions.
        # Charge all computed pairs, including nodes not reached by traversal.
        slabs = None
        pairs = len(origins) * len(self.nodes)
        if (len(origins) >= 32 and len(self.nodes) >= 15
                and pairs <= budget.maximum_bound_pairs - budget.bound_pairs):
            budget.charge(pairs, bounds=True)
            enter = np.full((len(origins), len(self.nodes)), -np.inf)
            leave = np.full_like(enter, np.inf)
            outside_parallel = np.zeros(enter.shape, dtype=bool)
            for axis in range(3):
                origin = origins[:, axis, None]
                direction = directions[:, axis, None]
                parallel = direction == 0.0
                divisor = np.where(parallel, 1.0, direction)
                lo, hi = self.node_lower[None, :, axis], self.node_upper[None, :, axis]
                first, second = (lo - origin) / divisor, (hi - origin) / divisor
                np.maximum(enter, np.where(parallel, -np.inf, np.minimum(first, second)), out=enter)
                np.minimum(leave, np.where(parallel, np.inf, np.maximum(first, second)), out=leave)
                outside_parallel |= parallel & ((origin < lo) | (origin > hi))
            slabs = enter, leave, outside_parallel
        pending = [(0, np.arange(len(origins)))]
        while pending:
            node_id, rays = pending.pop()
            lo, hi, left, right, faces = self.nodes[node_id]
            if slabs is None:
                budget.charge(len(rays), bounds=True)
                origin, direction = origins[rays], directions[rays]
                parallel = direction == 0.0
                divisor = np.where(parallel, 1.0, direction)
                first, second = (lo - origin) / divisor, (hi - origin) / divisor
                enter = np.max(np.where(parallel, -np.inf, np.minimum(first, second)), axis=1)
                leave = np.min(np.where(parallel, np.inf, np.maximum(first, second)), axis=1)
                outside = np.any(parallel & ((origin < lo) | (origin > hi)), axis=1)
            else:
                enter, leave, outside = (values[rays, node_id] for values in slabs)
            hit = (leave >= np.maximum(enter, 0.0)) & (leave > 1e-9)
            hit &= ~outside
            if maximum_ranges is not None:
                # Prefix only: every possible occluder before the observed endpoint
                # remains eligible. This is not an endpoint-neighborhood window.
                hit &= enter <= maximum_ranges[rays]
            if depths is not None:
                hit &= (np.isfinite(depths[rays]) & (enter <= depths[rays] + margin)
                        & (leave >= depths[rays] - margin))
            rays = rays[hit]
            if not len(rays):
                continue
            if faces is not None:
                yield rays, faces
            else:
                pending.append((right, rays))
                pending.append((left, rays))


# 功能：在 128 射线×64 面内精确求交，所有背面仍参加物理首交和内部判断。
# 输入：局部射线、索引和候选面；输出：几何交点、可见性和面法向。
def _mesh_leaf_hits(origins, directions, index, faces, double_sided, budget):
    budget.charge(len(origins) * len(faces))
    edge1, edge2 = index.edge1[faces], index.edge2[faces]
    h = np.cross(directions[:, None], edge2)
    det = np.einsum("tj,ntj->nt", edge1, h)
    divisor = np.where(np.abs(det) > 1e-12, det, 1.0)
    # 同一相机帧共享起点；只算一次起点相关的叉积，逐射线求交与预算不变。
    shared_origins = origins[:1] if np.all(origins == origins[0]) else origins
    s = shared_origins[:, None] - index.triangles[faces, 0]
    u = np.einsum("ntj,ntj->nt", s, h) / divisor
    q = np.cross(s, edge1)
    v = np.einsum("nj,ntj->nt", directions, q) / divisor
    t = np.einsum("tj,ntj->nt", edge2, q) / divisor
    hit = ((np.abs(det) > 1e-12) & (u >= -1e-10) & (v >= -1e-10)
           & (u + v <= 1 + 1e-10) & (t > 1e-9))
    return np.where(hit, t, np.inf), hit if double_sided else hit & (det > 1e-12)


# 功能：以有限批次求三角网格首个射线交点；背面、折边及内部起点不作为定位支持，但仍遮挡。
# 输入：origins、directions：同一网格局部坐标中的射线；triangles：显式三角形；margin：边距。
# 输出：首交距离、面法向、有效面标记、三角形身份与背面/内部标记。
def mesh_surface_hits(
    origins, directions, triangles, margin, *, double_sided=False, winding_sign=1.0,
    acceleration=None, work_budget=None, maximum_ranges=None,
):
    index = acceleration if acceleration is not None else MeshRayIndex(triangles)
    if index.triangles is not triangles:
        raise ValueError("MAP_ALIGNMENT_MESH_INDEX_MISMATCH")
    budget = work_budget if work_budget is not None else MeshQueryBudget()
    normal = index.normals
    count = len(origins)
    if maximum_ranges is not None:
        maximum_ranges = np.asarray(maximum_ranges)
        if (maximum_ranges.shape != (count,) or maximum_ranges.dtype.kind not in "fiu"
                or not np.isfinite(maximum_ranges).all() or np.any(maximum_ranges <= 0)):
            raise ValueError("MAP_ALIGNMENT_RAY_RANGE_INVALID")
    result = (
        np.full(count, np.inf),
        np.zeros((count, 3)),
        np.zeros(count, bool),
        np.zeros(count, int),
        np.zeros(count, bool),
    )
    for start in range(0, count, _MESH_RAY_BATCH):
        o, d = origins[start : start + _MESH_RAY_BATCH], directions[start : start + _MESH_RAY_BATCH]
        ranges = (None if maximum_ranges is None
                  else maximum_ranges[start:start + _MESH_RAY_BATCH])
        if index.packed is not None and _trace_mesh is not None:
            limit = np.full(len(o), np.inf) if ranges is None else ranges
            rays = np.column_stack((o, d, limit)).astype(np.float64, copy=False)
            raw, tests, boxes = _trace_mesh(
                *index.packed, rays.tobytes(), margin, int(double_sided),
                min(8_388_608, budget.maximum_triangle_pairs - budget.triangle_pairs),
                min(2_097_152, budget.maximum_bound_pairs - budget.bound_pairs),
            )
            budget.charge(tests)
            budget.charge(boxes, bounds=True)
            depth, ids, physical, crease = np.frombuffer(raw, np.float64).reshape(len(o), 4).T
            normals = normal[ids.astype(int)]
            physical_normals = normal[np.maximum(physical, 0).astype(int)]
            inside = (physical >= 0) & (
                np.einsum("nj,nj->n", physical_normals * winding_sign, d) > 1e-12
            )
            if double_sided:
                normals *= np.where(np.einsum("nj,nj->n", normals, d) > 0, -1., 1.)[:, None]
            front = -np.einsum("nj,nj->n", normals, d) > 0.02
            usable = front & (crease == 0) & np.isfinite(depth)
            for dest, value in zip(result, (depth, normals, usable, ids, inside), strict=True):
                dest[start:start + len(o)] = value
            continue
        depth, physical_depth = np.full(len(o), np.inf), np.full(len(o), np.inf)
        search_limits = np.full(len(o), np.inf) if ranges is None else ranges.copy()
        best, physical_best = np.zeros(len(o), int), np.zeros(len(o), int)
        for rays, faces in index.leaves(o, d, budget, maximum_ranges=search_limits):
            t, visible = _mesh_leaf_hits(o[rays], d[rays], index, faces, double_sided, budget)
            if ranges is not None:
                t = np.where(t <= ranges[rays, None], t, np.inf)
            row = np.arange(len(rays))
            for times, distances, selected in ((t, physical_depth, physical_best),
                                               (np.where(visible, t, np.inf), depth, best)):
                nearest = np.argmin(times, axis=1)
                distance, face = times[row, nearest], faces[nearest]
                update = ((distance < distances[rays])
                          | ((distance == distances[rays]) & (face < selected[rays])))
                distances[rays[update]], selected[rays[update]] = distance[update], face[update]
            # Only farther-than-both known first hits can be skipped. Physical
            # backfaces and a later visible face retain their distinct bounds.
            np.maximum(depth, physical_depth, out=search_limits)
            if ranges is not None:
                np.minimum(search_limits, ranges, out=search_limits)
        # Physical inside testing is separate from the optical culling rule.
        # A reversed single-sided shell can show its far wall to an outside
        # camera; that does not put the camera physically inside the shell.
        physical_inside = np.einsum("nj,nj->n", normal[physical_best] * winding_sign, d) > 1e-12
        physical_inside &= np.isfinite(physical_depth)
        normals = normal[best]
        if double_sided:
            normals = (
                normals * np.where(np.einsum("nj,nj->n", normals, d) > 0.0, -1.0, 1.0)[:, None]
            )
        front = -np.einsum("nj,nj->n", normals, d) > 0.02
        # All facets of the actual mesh remain occluders. Reject a first hit
        # if a nearby competing facet has a materially different normal.
        crease = np.zeros(len(o), bool)
        for rays, faces in index.leaves(o, d, budget, depth, margin, maximum_ranges=ranges):
            t, visible = _mesh_leaf_hits(o[rays], d[rays], index, faces, double_sided, budget)
            dot = np.einsum("tj,nj->nt", normal[faces], normals[rays])
            crease[rays] |= np.any(visible & (np.abs(t - depth[rays, None]) < margin)
                                  & (np.abs(dot) < np.cos(np.deg2rad(20))), axis=1)
        for destination, value in zip(
            result,
            (depth, normals, front & ~crease & np.isfinite(depth), best, physical_inside),
            strict=True,
        ):
            destination[start : start + len(o)] = value
    return result


# 功能：
#   稳定求解球面或圆柱侧面的正射线交点，避免相近大数相减丢失较近根；无侧交点返回无穷远。
# 输入：
#   origin：图元局部坐标中的射线原点批次。
#   direction：对应的二维或三维方向批次。
#   radius：可广播到射线批次的图元半径。
# 输出：
#   result：较近、较远两个正交点参数数组。
def _quadratic_roots(origin, direction, radius):
    a = np.sum(direction * direction, axis=-1)
    b = np.sum(origin * direction, axis=-1)  # Half of the linear coefficient.
    c = np.sum(origin * origin, axis=-1) - radius * radius
    divisor = np.where(a > 1e-24, a, 1.0)
    closest = origin - (b / divisor)[..., None] * direction
    discriminant = a * (radius * radius - np.sum(closest * closest, axis=-1))
    real = (a > 1e-24) & (discriminant >= 0.0)
    q = -b - np.copysign(np.sqrt(np.maximum(discriminant, 0.0)), b)
    safe_q = np.where(np.abs(q) > 1e-24, q, 1.0)
    first, second = q / divisor, c / safe_q
    repeated = np.abs(q) <= 1e-24
    first = np.where(repeated, -b / divisor, first)
    second = np.where(repeated, first, second)
    result = tuple(
        np.where(real & (t > 0.0), t, np.inf)
        for t in (np.minimum(first, second), np.maximum(first, second))
    )
    return result


def _box_intervals(origin, direction, half):
    """Compute ray entry, inside mask and per-axis entries in box coordinates."""
    # 分轴批量计算避免反复建立 N×M×3 中间张量；仍逐轴求交，不能跳过
    # 遮挡面。严格大于比较保留原 argmax 的 x→y→z 同值优先顺序。
    entries, exits, outside, contained = [], [], [], []
    for axis in range(3):
        o, d, h = origin[..., axis], direction[..., axis], half[..., axis]
        parallel = np.abs(d) < 1e-12
        divisor = np.where(parallel, 1., d)
        first, second = (-h - o) / divisor, (h - o) / divisor
        entries.append(np.where(parallel, -np.inf, np.minimum(first, second)))
        exits.append(np.where(parallel, np.inf, np.maximum(first, second)))
        outside.append(parallel & (np.abs(o) > h))
        contained.append(np.abs(o) <= h)
    enter = np.maximum(np.maximum(entries[0], entries[1]), entries[2])
    leave = np.minimum(np.minimum(exits[0], exits[1]), exits[2])
    hit = ((leave >= np.maximum(enter, 0.)) & (enter > 0.)
           & ~(outside[0] | outside[1] | outside[2]))
    inside = contained[0] & contained[1] & contained[2]
    return np.where(hit, enter, np.inf), inside, entries


def _box_hits(origin, direction, half, margin):
    """Keep edge occlusion but reject correspondences within the face margin."""
    enter, inside, entries = _box_intervals(origin, direction, half)
    axis = np.where(entries[1] > entries[0], 1, 0)
    axis = np.where(entries[2] > np.maximum(entries[0], entries[1]), 2, axis)
    component = np.where(axis == 0, direction[..., 0],
                         np.where(axis == 1, direction[..., 1], direction[..., 2]))
    sign = -np.sign(component)
    normals = np.zeros_like(origin)
    interior = np.ones(enter.shape, dtype=bool)
    distance = np.where(np.isfinite(enter), enter, 0.)
    for dim in range(3):
        normals[..., dim] = np.where(axis == dim, sign, 0.)
        point = origin[..., dim] + direction[..., dim] * distance
        interior &= (axis == dim) | (half[..., dim] - np.abs(point) > margin)
    result = enter, normals, interior, axis * 2 + (sign > 0), inside
    return result


# 功能：
#   计算球面首个正交点与法向；切线接触仍遮挡，但不能作为稳定配准对应。
# 输入：
#   origin：球局部坐标中的射线原点批次。
#   direction：归一化的射线方向批次。
#   half：第一个分量保存球半径的半尺寸数组。
#   margin：统一求交接口参数，球面无多面体边缘，不使用该边距。
# 输出：
#   result：交点参数、法向、稳定对应标记、曲面标识和内部起点标记。
def _sphere_hits(origin, direction, half, margin):
    radius = half[..., 0]
    first, second = _quadratic_roots(origin, direction, radius)
    enter = np.minimum(first, second)
    point = origin + direction * np.where(np.isfinite(enter), enter, 0.0)[..., None]
    normals = point / np.maximum(np.linalg.norm(point, axis=-1, keepdims=True), 1e-15)
    # Tangencies still occlude, but their vanishing normal sensitivity cannot
    # be treated as a well-supported correspondence.
    interior = -np.sum(normals * direction, axis=-1) > 0.02
    inside = np.sum(origin * origin, axis=-1) <= radius * radius
    result = enter, normals, interior, np.zeros(enter.shape, dtype=int), inside
    return result


# 功能：
#   比较圆柱侧面与上下端盖的交点，保留最先发生的遮挡，并区分曲面、端盖和边缘。
# 输入：
#   origin：以圆柱中心为原点、z 为轴线的射线原点。
#   direction：相同坐标系的归一化射线方向。
#   half：第一个分量为半径，第三个分量为半高。
#   margin：用于配准的交点与圆柱边缘之间的最小距离。
# 输出：
#   result：交点参数、法向、稳定对应标记、曲面标识和内部起点标记。
def _cylinder_hits(origin, direction, half, margin):
    radius, height = half[..., 0], half[..., 2]
    first, second = _quadratic_roots(origin[..., :2], direction[..., :2], radius)
    side_times = []
    for t in (first, second):
        z = origin[..., 2] + np.where(np.isfinite(t), t, 0.0) * direction[..., 2]
        side_times.append(np.where(np.abs(z) <= height, t, np.inf))
    dz = direction[..., 2]
    caps = []
    for sign in (-1.0, 1.0):
        t = (sign * height - origin[..., 2]) / np.where(np.abs(dz) > 1e-12, dz, 1.0)
        xy = origin[..., :2] + t[..., None] * direction[..., :2]
        hit = (np.abs(dz) > 1e-12) & (t > 0.0) & (np.sum(xy * xy, axis=-1) <= radius * radius)
        caps.append(np.where(hit, t, np.inf))
    candidates = np.stack((*side_times, *caps), axis=-1)
    selected = np.argmin(candidates, axis=-1)
    enter = np.min(candidates, axis=-1)
    point = origin + direction * np.where(np.isfinite(enter), enter, 0.0)[..., None]
    radial = np.linalg.norm(point[..., :2], axis=-1)
    normals = np.zeros_like(point)
    normals[..., :2] = point[..., :2] / np.maximum(radial[..., None], 1e-15)
    cap = selected >= 2
    normals[cap] = 0.0
    normals[..., 2] = np.where(cap, np.where(selected == 2, -1.0, 1.0), 0.0)
    interior = np.where(cap, radius - radial, height - np.abs(point[..., 2])) > margin
    interior &= -np.sum(normals * direction, axis=-1) > 0.02
    inside = (np.sum(origin[..., :2] ** 2, axis=-1) <= radius * radius) & (
        np.abs(origin[..., 2]) <= height
    )
    # One side ID, separate lower/upper caps; curved normals are checked again
    # by the solver rather than pretending a constant face ID implies a plane.
    surface = np.where(cap, selected - 1, 0)
    result = enter, normals, interior, surface, inside
    return result


# 功能：
#   1. 分派盒、圆柱和球的解析求交，并汇总曲面类型，不做姿态拟合或运动授权。
#   2. 保留不适合配准的遮挡面与内部起点标记，交由调用方筛选，而非把未匹配当作自由空间。
# 输入：
#   origins：调用方已校验并限量的原点张量，形状为射线数×图元数×3。
#   directions：同形状、图元局部坐标中的归一化方向张量。
#   halves：图元数×3 的半尺寸数组。
#   kinds：盒、圆柱或球的图元类别数组。
#   margin：配准对应点的表面边距，单位米。
# 输出：
#   result：交点参数、法向、内部面标记、曲面标识、内部起点和平面标记六个数组。
def first_surface_hits(origins, directions, halves, kinds, margin):
    shape = origins.shape[:2]
    enter, normals = np.full(shape, np.inf), np.zeros_like(origins)
    interior, inside = np.zeros(shape, bool), np.zeros(shape, bool)
    surfaces = np.zeros(shape, int)
    for kind, kernel in ((BOX, _box_hits), (CYLINDER, _cylinder_hits), (SPHERE, _sphere_hits)):
        selected = kinds == kind
        if np.any(selected):
            values = kernel(origins[:, selected], directions[:, selected], halves[selected], margin)
            for destination, value in zip(
                (enter, normals, interior, surfaces, inside), values, strict=True
            ):
                destination[:, selected] = value
    planar = (kinds == BOX)[None, :] | ((kinds == CYLINDER)[None, :] & (surfaces > 0))
    result = enter, normals, interior, surfaces, inside, planar
    return result
