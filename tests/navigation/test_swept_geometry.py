import math
import random

import pytest
from test_training_evidence import WALL

from dronedream_agent_core.training.outcome_verifier import swept_clearance_bound
from dronedream_agent_core.training.swept_geometry import SweptMapGeometry


# 功能：
#   对多种形状随机地图比较批量及标量保守距离，并验证调用方改动不能改写编译地图。
# 输入：
#   seed：可复现的随机地图种子。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("seed", range(8))
def test_batched_geometry_keeps_all_shapes_and_scalar_clearance(seed):
    rng = random.Random(seed)
    primitives = []
    for i in range(31):
        p = dict(
            zip(
                ("center_x", "center_y", "center_z"),
                [rng.uniform(-3, 3) for _ in range(3)],
                strict=True,
            )
        )
        if i % 4 == 0:
            p.update(
                size_x=rng.uniform(0.001, 5),
                size_y=rng.uniform(0.001, 5),
                size_z=rng.uniform(0.001, 5),
                yaw_rad=rng.uniform(-math.pi, math.pi),
            )
        else:
            p.update(radius_m=rng.uniform(0.01, 1))
            if i % 4 == 1:
                p.update(height_m=2.0, roll_rad=0.3, pitch_rad=-0.1)
            elif i % 4 == 2:
                p.update(length_m=2.0, yaw_rad=1.0)
        primitives.append(p)
    positions = [tuple(rng.uniform(-2, 2) for _ in range(3)) for _ in range(4)]
    expected = min(
        swept_clearance_bound(a, b, primitives, radius_m=0.38, half_height_m=0.215)
        for a, b in zip(positions, positions[1:], strict=False)
    )
    geometry = SweptMapGeometry(primitives, radius_m=0.38, half_height_m=0.215)
    assert geometry.clearance(positions) == pytest.approx(expected, abs=1e-12)
    primitives.clear()  # Mutating a caller's list cannot rewrite the frozen map.
    assert geometry.clearance(positions) == pytest.approx(expected, abs=1e-12)


# 功能：
#   验证端点之间的薄墙仍被识别为碰撞，过大位移或 NaN 轨迹必须拒绝。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_thin_wall_between_endpoints_remains_collision():
    wall = dict(center_x=0.0, center_y=0.0, center_z=0.0, size_x=0.001, size_y=2.0, size_z=2.0)
    geometry = SweptMapGeometry([wall], radius_m=0.1, half_height_m=0.1)
    assert geometry.clearance([(-1, 0, 0), (1, 0, 0)]) < 0
    with pytest.raises(ValueError, match="JUMP"):
        geometry.clearance([(0, 0, 0), (11, 0, 0)])
    with pytest.raises(ValueError, match="JUMP"):
        geometry.clearance([(0, 0, 0), (float("nan"), 0, 0)])


# 功能：
#   验证超过单个地图块及采样块的数据仍全量参与查询，不漏掉末块薄墙。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_map_and_sample_batches_do_not_drop_far_or_late_geometry():
    boxes = [
        dict(center_x=i + 10.0, center_y=0.0, center_z=0.0, size_x=0.001, size_y=2.0, size_z=2.0)
        for i in range(1024)
    ]
    boxes.append(
        dict(center_x=-1.499, center_y=0.0, center_z=0.0, size_x=0.001, size_y=2.0, size_z=2.0)
    )
    positions = [(2.0, 0.0, 0.0), (-2.0, 0.0, 0.0)]
    expected = swept_clearance_bound(*positions, boxes, radius_m=0.1, half_height_m=0.1)
    assert SweptMapGeometry(boxes, radius_m=0.1, half_height_m=0.1).clearance(positions) == (
        pytest.approx(expected, abs=1e-12)
    )


# 功能：
#   验证批量几何与标量评分一样拒绝布尔尺寸，不把开关值转为一米包络。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_batched_geometry_rejects_boolean_envelope():
    with pytest.raises(ValueError):
        SweptMapGeometry([WALL], radius_m=True, half_height_m=0.1)


# 功能：
#   验证来自原语字段的布尔坐标或数值字符串不能被浮点数组静默转换。
# 输入：
#   value：错误类型的几何中心。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("value", [True, "0"])
def test_primitive_coordinates_are_real_numbers(value):
    with pytest.raises(ValueError):
        SweptMapGeometry([{**WALL, "center_x": value}], radius_m=0.1, half_height_m=0.1)


# 功能：
#   验证批量查询拒绝布尔位置，即使它能参与 Python 距离计算。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_positions_are_not_boolean_metrics():
    geometry = SweptMapGeometry([WALL], radius_m=0.1, half_height_m=0.1)
    with pytest.raises(ValueError):
        geometry.clearance([(False, 0, 1), (1, 0, 1)])


# 功能：
#   验证某类原语溢出形成 NaN 时不能被另一类正常障碍的有限距离掩盖。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_non_finite_capsule_computation_is_not_ignored():
    primitives = [
        WALL,
        {"center_x": 1e200, "center_y": 0.0, "center_z": 0.0, "radius_m": 0.1, "length_m": 1e200},
    ]
    geometry = SweptMapGeometry(primitives, radius_m=0.1, half_height_m=0.1)
    with pytest.raises(ValueError):
        geometry.clearance([(0.0, 0.0, 1.0), (1.0, 0.0, 1.0)])
