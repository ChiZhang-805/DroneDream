import math

import pytest

import dronedream_agent_core.routes.dynamic_safety as dynamic_safety
from dronedream_agent_core.contracts import (
    DynamicObstacleObservation,
    LocalPlannerRequest,
    PredictiveSafetyDecision,
    Vector3,
)
from dronedream_agent_core.routes.dynamic_safety import (
    _candidate_velocities,
    predictive_safety_decision,
)


# 功能：
#   构造静止机体朝前方目标运动的合成预测请求，供各安全分支复用。
# 输入：
#   obstacles：可选动态障碍列表。
# 输出：
#   request：包含明确机体尺寸、时间步及安全余量的请求。
def _request(*, obstacles=None) -> LocalPlannerRequest:
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0, y=0, z=1),
        current_velocity_mps=Vector3(x=0, y=0, z=0),
        target_position_m=Vector3(x=5, y=0, z=1),
        dynamic_obstacles=obstacles or [],
        vehicle_radius_m=0.2,
        vehicle_height_m=0.3,
        max_speed_mps=2,
        max_acceleration_mps2=10,
        required_clearance_m=0.3,
        prediction_horizon_seconds=2,
        prediction_step_seconds=0.2,
    )
    return request


# 功能：
#   验证无障碍通道保留朝向目标的可行速度。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_clear_corridor_continues_toward_target() -> None:
    decision = predictive_safety_decision(_request(), [])
    assert decision.action == "continue"
    assert decision.selected_velocity_mps.x > 1.5


# 功能：
#   验证无动态目标时，已满足规定净空的确定性路线不会为寻找额外余量枚举替代速度。
# 输入：
#   无。
# 输出：
#   None：原航向通过一次完整预测后直接继续，避免覆盖检查耗尽短控制租期。
def test_narrow_but_valid_static_route_uses_single_nominal_prediction() -> None:
    parallel_wall = {
        "name": "parallel-corridor-wall",
        "center_x": 2.5,
        "center_y": 0.84,
        "center_z": 1.0,
        "size_x": 10.0,
        "size_y": 0.2,
        "size_z": 3.0,
    }

    decision = predictive_safety_decision(_request(), [parallel_wall])

    assert decision.action == "continue"
    assert decision.minimum_predicted_clearance_m == pytest.approx(0.34)
    assert decision.evaluated_candidate_count == 1


# 功能：
#   验证恰好到达恢复限速的浮点舍入误差不会在相邻周期制造刹停抖动。
# 输入：
#   无。
# 输出：
#   None：可达速度按继续执行处理，真实超速测试仍由独立用例覆盖。
def test_exact_recovery_speed_limit_is_not_rejected_for_float_rounding() -> None:
    request = _request().model_copy(
        update={
            "current_velocity_mps": Vector3(x=0.02, y=0.0, z=0.0),
            "current_acceleration_mps2": Vector3(x=0.0, y=0.0, z=0.0),
            "requested_velocity_mps": Vector3(x=0.12, y=0.0, z=0.0),
            "max_speed_mps": 0.12,
            "max_acceleration_mps2": 0.8,
            "max_jerk_mps3": 100.0,
        }
    )

    decision = predictive_safety_decision(request, [])

    assert decision.action == "continue"
    assert decision.selected_velocity_mps.x == pytest.approx(0.12)
    assert "NEXT_STEP_SPEED_OUTSIDE_CONTROL_ENVELOPE" not in decision.issue_codes


# 功能：
#   验证加速度限制造成的暂时方向偏差不被误当作绕障理由。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_acceleration_limited_heading_error_does_not_replace_clear_global_track() -> None:
    request = _request().model_copy(
        update={
            "current_velocity_mps": Vector3(x=0.0, y=1.0, z=0.0),
            "max_acceleration_mps2": 0.2,
        }
    )

    decision = predictive_safety_decision(request, [])

    assert decision.action == "continue"
    assert decision.threat_obstacle_id is None


# 功能：
#   验证直行预测撞墙时选择满足余量的侧向候选。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_static_wall_rejects_direct_velocity_before_impact() -> None:
    wall = {
        "name": "corridor-wall",
        "center_x": 2.0,
        "center_y": 0.0,
        "center_z": 1.0,
        "size_x": 0.3,
        "size_y": 2.0,
        "size_z": 3.0,
    }
    decision = predictive_safety_decision(_request(), [wall])
    assert decision.action in {"slow", "replan"}
    assert abs(decision.selected_velocity_mps.y) > 0.1
    assert decision.minimum_predicted_clearance_m >= 0.3


# 功能：
#   验证避障替换模型动作时真实标记确定性覆盖来源，并取消原偏航提议。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_static_wall_marks_model_velocity_as_deterministically_overridden() -> None:
    wall = {
        "name": "corridor-wall",
        "center_x": 2.0,
        "center_y": 0.0,
        "center_z": 1.0,
        "size_x": 0.3,
        "size_y": 2.0,
        "size_z": 3.0,
    }
    request = _request().model_copy(
        update={
            "requested_velocity_mps": Vector3(x=2.0, y=0.0, z=0.0),
            "requested_yaw_rate_dps": 15.0,
        }
    )

    decision = predictive_safety_decision(request, [wall])

    assert decision.action in {"slow", "replan"}
    assert decision.control_source in {
        "deterministic-safety-override",
        "deterministic-brake",
    }
    assert decision.control_source != "local-model-body-control"
    assert decision.selected_yaw_rate_dps == 0.0


# 功能：
#   验证水平候选无安全前进路径时增加竖直绕行候选。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_vertical_bypass_is_considered_when_primary_candidates_cannot_progress() -> None:
    wall = {
        "name": "wide-low-wall",
        "center_x": 1.5,
        "center_y": 0.0,
        "center_z": 1.0,
        "size_x": 0.4,
        "size_y": 100.0,
        "size_z": 0.6,
    }

    decision = predictive_safety_decision(_request(), [wall])

    assert decision.evaluated_candidate_count > 25
    assert decision.selected_velocity_mps.x > 0.0
    assert abs(decision.selected_velocity_mps.z) > 0.1
    assert decision.minimum_predicted_clearance_m >= 0.3


# 功能：
#   验证斜向和竖直候选合成后的整体速度仍满足机体上限。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_three_axis_candidates_never_exceed_the_speed_envelope() -> None:
    request = _request().model_copy(
        update={
            "target_position_m": Vector3(x=5.0, y=0.0, z=6.0),
            "max_acceleration_mps2": 30.0,
        }
    )

    candidates = _candidate_velocities(
        request,
        vertical_biases=(0.35, -0.35),
    )

    assert candidates
    assert all(
        math.sqrt(candidate[0] ** 2 + candidate[1] ** 2 + candidate[2] ** 2)
        <= request.max_speed_mps + 1e-9
        for candidate in candidates
    )


# 功能：
#   验证模型速度提议逐步受加速度和加加速度限制，而非瞬间成为实测速度。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_model_velocity_is_limited_by_acceleration_and_jerk_per_tick() -> None:
    request = _request().model_copy(
        update={
            "max_acceleration_mps2": 4.0,
            "max_jerk_mps3": 1.0,
            "requested_velocity_mps": Vector3(x=2.0, y=0.0, z=0.0),
            "current_acceleration_mps2": Vector3(x=0.0, y=0.0, z=0.0),
        }
    )

    decision = predictive_safety_decision(request, [])

    assert decision.control_source == "local-model-body-control"
    assert decision.selected_velocity_mps.x == pytest.approx(0.04)
    assert decision.maximum_jerk_mps3 == 1.0


# 功能：
#   验证三轴正负超速下的保持命令为零，但制动预测保留真实惯性和前方墙体威胁。
# 输入：
#   axis：超速所在轴。
#   sign：速度正负方向。
#   healthy：感知健康标志。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("axis", [0, 1, 2])
@pytest.mark.parametrize("sign", [-1.0, 1.0])
@pytest.mark.parametrize("healthy", [False, True])
def test_overspeed_brake_does_not_erase_inertia_at_the_command_speed_limit(axis, sign, healthy):
    current = [0.0, 0.0, 0.0]
    current[axis] = sign * 4.0
    request = _request().model_copy(
        update={
            "current_velocity_mps": Vector3(**dict(zip("xyz", current, strict=True))),
            "max_acceleration_mps2": 0.2,
            "max_jerk_mps3": 1.0,
            "perception_stream_healthy": healthy,
            "requested_velocity_mps": Vector3(x=2.0, y=0.0, z=0.0),
            "requested_yaw_rate_dps": 30.0,
        }
    )
    wall = dict(
        name="inertial-wall",
        center_x=0.0,
        center_y=0.0,
        center_z=1.0,
        size_x=20.0,
        size_y=20.0,
        size_z=20.0,
    )
    wall["center_" + "xyz"[axis]] += sign * 6.0
    wall["size_" + "xyz"[axis]] = 0.1
    decision = predictive_safety_decision(request, [wall])
    assert decision.action == "hold" and decision.control_source == "deterministic-brake"
    assert decision.selected_velocity_mps == Vector3(x=0.0, y=0.0, z=0.0)
    assert decision.selected_yaw_rate_dps == 0.0
    assert "MEASURED_SPEED_OUTSIDE_CONTROL_ENVELOPE" in decision.issue_codes
    forecast = decision.braking_prediction_velocity_mps
    assert getattr(forecast, "xyz"[axis]) == pytest.approx(sign * 3.96)
    assert decision.minimum_predicted_clearance_m < 0.0
    assert decision.threat_obstacle_id == "static:inertial-wall"
    assert _candidate_velocities(request) == []  # No impossible clipped candidates.


# 功能：
#   验证接近限速时向外加速仍会使下一步超限，不能靠速度裁剪掩盖。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_outward_acceleration_near_speed_limit_is_not_magically_cancelled():
    request = _request().model_copy(
        update={
            "current_velocity_mps": Vector3(x=1.95, y=0.0, z=0.0),
            "current_acceleration_mps2": Vector3(x=2.0, y=0.0, z=0.0),
            "max_acceleration_mps2": 3.0,
            "max_jerk_mps3": 0.1,
            "requested_velocity_mps": Vector3(x=2.0, y=0.0, z=0.0),
        }
    )
    decision = predictive_safety_decision(request, [])
    assert decision.action == "hold"
    assert decision.selected_velocity_mps == Vector3(x=0.0, y=0.0, z=0.0)
    assert "NEXT_STEP_SPEED_OUTSIDE_CONTROL_ENVELOPE" in decision.issue_codes
    # 1.95 + (2 - .1 * .2) * .2: the prediction can exceed the command cap.
    assert decision.braking_prediction_velocity_mps.x == pytest.approx(2.346)
    assert _candidate_velocities(request) == []


# 功能：
#   验证限速内可行的模型减速提议保留模型控制归因。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_feasible_braking_within_speed_limit_remains_model_controlled():
    request = _request().model_copy(
        update={
            "current_velocity_mps": Vector3(x=1.9, y=0.0, z=0.0),
            "current_acceleration_mps2": Vector3(x=-0.5, y=0.0, z=0.0),
            "max_acceleration_mps2": 1.0,
            "max_jerk_mps3": 1.0,
            "requested_velocity_mps": Vector3(x=0.2, y=0.0, z=0.0),
        }
    )
    decision = predictive_safety_decision(request, [])
    assert decision.action == "continue" and decision.control_source == "local-model-body-control"
    assert decision.selected_velocity_mps.x == pytest.approx(1.76)


# 功能：
#   验证添加远处静态几何不会改变当前获选动作及其真实威胁证据。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_far_geometry_culling_preserves_full_geometry_decision_evidence() -> None:
    wall = {
        "name": "corridor-wall",
        "center_x": 2.0,
        "center_y": 0.0,
        "center_z": 1.0,
        "size_x": 0.3,
        "size_y": 2.0,
        "size_z": 3.0,
    }
    far_geometry = [
        {
            "name": f"far-wall-{index}",
            "center_x": 100.0 + index,
            "center_y": 100.0,
            "center_z": 1.0,
            "size_x": 1.0,
            "size_y": 1.0,
            "size_z": 2.0,
        }
        for index in range(100)
    ]

    expected = predictive_safety_decision(_request(), [wall])
    actual = predictive_safety_decision(_request(), [wall, *far_geometry])

    assert actual.action == expected.action
    assert actual.selected_velocity_mps == expected.selected_velocity_mps
    assert actual.minimum_predicted_clearance_m == expected.minimum_predicted_clearance_m
    assert actual.threat_obstacle_id == expected.threat_obstacle_id


# 功能：
#   验证横向穿行目标触发局部避让，并保留该目标的威胁身份。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_crossing_obstacle_changes_local_motion() -> None:
    crossing = DynamicObstacleObservation(
        obstacle_id="person-1",
        position_m=Vector3(x=2, y=-1, z=1),
        velocity_mps=Vector3(x=0, y=1, z=0),
        radius_m=0.3,
        height_m=1.7,
        confidence=0.95,
        age_seconds=0.05,
    )
    decision = predictive_safety_decision(_request(obstacles=[crossing]), [])
    assert decision.action in {"slow", "replan"}
    assert decision.threat_obstacle_id == "person-1"
    assert decision.avoidance_obstacle_id == "person-1"
    assert decision.minimum_predicted_clearance_m >= 0.3


# 功能：
#   区分最近物体与避让起因，旧格式在缺少新证据时保持原序列化身份。
# 输入：
#   fault：远处物体、过期感知或过期轨迹场景。
# 输出：
#   None：断言这些场景不能给出动态恢复监督证据。
@pytest.mark.parametrize("fault", ["far", "stale-perception", "stale-track"])
def test_nearest_obstacle_is_not_automatically_an_avoidance_cause(fault):
    obstacle = DynamicObstacleObservation(
        obstacle_id="moving-person",
        position_m=Vector3(x=10, y=0, z=1),
        velocity_mps=Vector3(x=0, y=0.3, z=0),
        radius_m=0.3,
        height_m=1.7,
        confidence=0.9,
        age_seconds=0.0,
    )
    request = _request(obstacles=[obstacle])
    if fault == "stale-perception":
        request.perception_stream_age_seconds = 2.0
    elif fault == "stale-track":
        request.dynamic_obstacles[0].age_seconds = 2.0
    decision = predictive_safety_decision(request, [])
    assert decision.threat_obstacle_id == "moving-person"
    assert decision.avoidance_obstacle_id is None
    payload = decision.model_dump(mode="json")
    assert "avoidance_obstacle_id" not in payload
    assert PredictiveSafetyDecision.model_validate(payload).model_dump(mode="json") == payload


# 功能：
#   验证动态原因身份能够不同于避让后最近物体，且只在实际受限时产生。
# 输入：
#   无：合成横穿场景，不产生物理训练数据。
# 输出：
#   None：断言证据序列化保留正确的原动作约束身份。
def test_dynamic_avoidance_identity_survives_serialization():
    crossing = DynamicObstacleObservation(
        obstacle_id="crossing",
        position_m=Vector3(x=2, y=-1, z=1),
        velocity_mps=Vector3(x=0, y=1, z=0),
        radius_m=0.3,
        height_m=1.7,
        confidence=0.95,
        age_seconds=0.05,
    )
    decision = predictive_safety_decision(_request(obstacles=[crossing]), [])
    assert decision.avoidance_obstacle_id == "crossing"
    decision.threat_obstacle_id = "static:different-nearest-after-avoidance"
    restored = PredictiveSafetyDecision.model_validate_json(decision.model_dump_json())
    assert restored.avoidance_obstacle_id == "crossing"


# 功能：
#   名义动作被附加时效门拒绝时重新选择候选，而不是选中后反复刹停。
# 输入：
#   无：合成常量谓词，不证明真实时效或物理安全。
# 输出：
#   None：断言选出的动作满足附加门且保留原速度/净空限制。
def test_candidate_budget_filters_before_ranking():
    request = _request()
    original = predictive_safety_decision(request, [])
    assert original.selected_velocity_mps.x > 0.5
    selected = predictive_safety_decision(
        request, [], candidate_check=lambda v, clearance, yaw: v[0] <= 0.5
    )
    assert selected.action != "hold"
    assert selected.selected_velocity_mps.x <= 0.5
    assert (
        math.hypot(*selected.selected_velocity_mps.model_dump().values()) <= request.max_speed_mps
    )
    assert selected.minimum_predicted_clearance_m >= request.required_clearance_m


# 功能：
#   全部候选过期时保持；错误回调值不能按 Python 真值被接纳。
# 输入：
#   value：拒绝或非法返回值。
# 输出：
#   None：断言无可执行候选不会泄漏运动。
@pytest.mark.parametrize("value", [False, 1, None, "yes"])
def test_candidate_budget_requires_explicit_boolean(value):
    def check(v, clearance, yaw):
        return value

    if value is False:
        decision = predictive_safety_decision(_request(), [], candidate_check=check)
        assert decision.action == "hold"
        assert "CANDIDATE_TIME_BUDGET_EXHAUSTED" in decision.issue_codes
    else:
        with pytest.raises(ValueError, match="CANDIDATE_CHECK_INVALID"):
            predictive_safety_decision(_request(), [], candidate_check=check)


# 功能：
#   最终完整几何复核仍再次经过时效门，早先接纳不能永久授权。
# 输入：
#   无：回调按调用顺序模拟随后失效，不产生真实控制证据。
# 输出：
#   None：断言最终失效转为保持。
def test_selected_candidate_budget_is_rechecked():
    counts = {}

    def check(velocity, clearance, yaw):
        counts[velocity] = counts.get(velocity, 0) + 1
        return velocity[0] <= 0.5 and counts[velocity] == 1

    decision = predictive_safety_decision(_request(), [], candidate_check=check)
    assert decision.action == "hold"
    assert "CANDIDATE_TIME_BUDGET_EXHAUSTED" in decision.issue_codes


# 功能：
#   验证被障碍包围而无安全速度时输出保持和重规划原因。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_no_safe_velocity_fails_closed_to_hold() -> None:
    enclosing_volume = {
        "name": "invalid-start-volume",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 1.0,
        "size_x": 20.0,
        "size_y": 20.0,
        "size_z": 20.0,
    }
    decision = predictive_safety_decision(_request(), [enclosing_volume])
    assert decision.action == "hold"
    assert "NO_SAFE_LOCAL_VELOCITY" in decision.issue_codes


# 功能：
#   验证超过观测期限的感知不能授权继续前进。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_stale_perception_brakes_and_holds() -> None:
    request = _request().model_copy(
        update={
            "current_velocity_mps": Vector3(x=1.0, y=0.0, z=0.0),
            "perception_stream_age_seconds": 0.8,
            "maximum_perception_age_seconds": 0.5,
        }
    )
    decision = predictive_safety_decision(request, [])
    assert decision.action == "hold"
    assert decision.selected_velocity_mps.x < request.current_velocity_mps.x
    assert "PERCEPTION_STREAM_STALE" in decision.issue_codes


# 功能：
#   验证各类保护保持均区分零控制目标与保留惯性的未来位置预测。
# 输入：
#   cause：触发保持的证据问题或无路可走场景。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("cause", ["unhealthy", "stale", "uncertain", "no-safe-velocity"])
def test_hold_target_is_zero_but_braking_forecast_retains_inertia(cause):
    request = _request().model_copy(
        update={
            "current_velocity_mps": Vector3(x=1.0, y=0.1, z=0.05),
            "max_acceleration_mps2": 0.2,
            "perception_stream_healthy": cause != "unhealthy",
            "perception_stream_age_seconds": 1.0 if cause == "stale" else 0.0,
            "localization_covariance_m2": 1.0 if cause == "uncertain" else 0.0,
        }
    )
    geometry = [
        {
            "name": "enclosure",
            "center_x": 0.0,
            "center_y": 0.0,
            "center_z": 1.0,
            "size_x": 20.0,
            "size_y": 20.0,
            "size_z": 20.0,
        }
    ]
    decision = predictive_safety_decision(request, geometry if cause == "no-safe-velocity" else [])
    assert decision.action == "hold"
    assert decision.selected_velocity_mps == Vector3(x=0.0, y=0.0, z=0.0)
    assert decision.selected_yaw_rate_dps == 0
    forecast = decision.braking_prediction_velocity_mps
    assert 0.9 < forecast.x < 1.0
    assert decision.predicted_path_m[0].x == pytest.approx(forecast.x * 0.2)
    assert decision.predicted_path_m[-1].x > 1.0
    if cause == "no-safe-velocity":
        assert decision.minimum_predicted_clearance_m < 0
        assert decision.threat_obstacle_id == "static:enclosure"
    assert PredictiveSafetyDecision.model_validate(decision.model_dump()) == decision


# 功能：
#   验证保持合同拒绝任何残余速度、偏航以及错误的模型控制归因。
# 输入：
#   update：非法保持字段覆盖。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize(
    "update",
    [
        {"selected_velocity_mps": {"x": 1e-16, "y": 0.0, "z": 0.0}},
        {"selected_yaw_rate_dps": 0.01},
        {"control_source": "local-model-body-control"},
    ],
)
def test_hold_rejects_even_tiny_residual_motion_at_contract_boundary(update):
    request = _request().model_copy(update={"perception_stream_healthy": False})
    payload = predictive_safety_decision(request, []).model_dump()
    with pytest.raises(ValueError, match="hold requires zero"):
        PredictiveSafetyDecision.model_validate({**payload, **update})


# 功能：
#   验证普通运动不冒用保持预测，未提供保持字段时仍保留原有线协议身份。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_motion_cannot_reuse_hold_forecast_and_absent_field_preserves_wire_identity():
    decision = predictive_safety_decision(_request(), [])
    payload = decision.model_dump()
    assert "braking_prediction_velocity_mps" not in payload
    with pytest.raises(ValueError, match="cannot label a motion command"):
        PredictiveSafetyDecision.model_validate(
            {**payload, "braking_prediction_velocity_mps": {"x": 0.0, "y": 0.0, "z": 0.0}}
        )


# 功能：
#   验证已经在安全位置稳定悬停时，零速度不被误标为安全故障而卡住全局任务。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_settled_safe_hold_sample_allows_global_schedule_to_advance() -> None:
    launch_pad = {
        "name": "launch-pad",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.0,
        "radius_m": 0.85,
        "height_m": 0.08,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=0.77),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=0.77),
        vehicle_radius_m=0.38,
        vehicle_height_m=0.43,
        max_speed_mps=1.2,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.34,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )

    decision = predictive_safety_decision(request, [launch_pad])

    assert decision.action == "continue"
    assert decision.selected_velocity_mps == Vector3(x=0.0, y=0.0, z=0.0)
    assert decision.minimum_predicted_clearance_m >= request.required_clearance_m
    assert decision.issue_codes == []


# 功能：
#   验证起点尚未碰撞但余量不足时，只采用保留正净空且最终达到余量的恢复上升。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_positive_static_clearance_deficit_uses_monotonic_escape() -> None:
    launch_pad = {
        "name": "launch-pad",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.0,
        "radius_m": 0.85,
        "height_m": 0.08,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=0.35),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=1.0),
        vehicle_radius_m=0.38,
        vehicle_height_m=0.43,
        max_speed_mps=1.2,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.2,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )
    decision = predictive_safety_decision(request, [launch_pad])
    assert decision.action == "slow"
    assert decision.selected_velocity_mps.z > 0.0
    assert decision.minimum_predicted_clearance_m > 0.0
    assert decision.issue_codes == ["STATIC_CLEARANCE_RECOVERY"]


# 功能：
#   验证轻微进入静态保守包围体时会选择逐点改善的低速脱离，而不是在穿入位置永久悬停。
# 输入：
#   无：使用静止、无动态障碍且目标位于楼板上方的合成观测。
# 输出：
#   None：不返回业务数据。
def test_bounded_static_penetration_uses_monotonic_escape() -> None:
    floor = {
        "name": "conservative-floor-slab",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.0,
        "size_x": 10.0,
        "size_y": 10.0,
        "size_z": 0.2,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=0.15),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=1.0),
        vehicle_radius_m=0.2,
        vehicle_height_m=0.4,
        max_speed_mps=0.3,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.1,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )

    decision = predictive_safety_decision(request, [floor])

    assert decision.action == "slow"
    assert decision.selected_velocity_mps.z > 0.0
    assert decision.minimum_predicted_clearance_m < 0.0
    assert decision.recovery_exit_clearance_m is not None
    assert decision.recovery_exit_clearance_m >= request.required_clearance_m + 0.02
    assert decision.issue_codes == ["STATIC_PENETRATION_RECOVERY"]


# 功能：
#   验证普通路线租期不足时仍保留已由完整静态几何证明的唯一低速脱离轨迹。
# 输入：
#   无：候选时效回调统一拒绝，场景保持浅穿入、静止且无动态物体。
# 输出：
#   None：脱离动作继续交给运行时短恢复租期，而不是原地保持扩大接触。
def test_static_penetration_escape_survives_route_candidate_budget_exhaustion() -> None:
    floor = {
        "name": "conservative-floor-slab",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.0,
        "size_x": 10.0,
        "size_y": 10.0,
        "size_z": 0.2,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=0.15),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=1.0),
        vehicle_radius_m=0.2,
        vehicle_height_m=0.4,
        max_speed_mps=0.3,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.1,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )

    decision = predictive_safety_decision(
        request,
        [floor],
        candidate_check=lambda _velocity, _clearance, _yaw: False,
    )

    assert decision.action == "slow"
    assert decision.selected_velocity_mps.z > 0.0
    assert decision.issue_codes == ["STATIC_PENETRATION_RECOVERY"]


# 功能：
#   验证动态物体存在时不能用静态穿入恢复例外绕过完整的动态碰撞裁决。
# 输入：
#   无：在相同楼板场景加入当前动态障碍。
# 输出：
#   None：不返回业务数据。
def test_static_penetration_recovery_rejects_dynamic_scene() -> None:
    floor = {
        "name": "conservative-floor-slab",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.0,
        "size_x": 10.0,
        "size_y": 10.0,
        "size_z": 0.2,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=0.15),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=1.0),
        dynamic_obstacles=[
            DynamicObstacleObservation(
                obstacle_id="moving-object",
                position_m=Vector3(x=3.0, y=0.0, z=1.0),
                velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
                radius_m=0.2,
                height_m=0.4,
                confidence=1.0,
                age_seconds=0.0,
            )
        ],
        vehicle_radius_m=0.2,
        vehicle_height_m=0.4,
        max_speed_mps=0.3,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.1,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )

    decision = predictive_safety_decision(request, [floor])

    assert decision.action == "hold"
    assert "STATIC_PENETRATION_RECOVERY" not in decision.issue_codes


# 功能：
#   验证很小的余量不足可以按实际缺口恢复，而非必须额外移动固定五厘米。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_small_static_clearance_deficit_does_not_require_fixed_five_cm_gain() -> None:
    launch_pad = {
        "name": "near-margin-pad",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.0,
        "radius_m": 0.85,
        "height_m": 0.08,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=0.45),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=0.46),
        vehicle_radius_m=0.38,
        vehicle_height_m=0.43,
        max_speed_mps=1.2,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.2,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )

    decision = predictive_safety_decision(request, [launch_pad])

    assert decision.action == "slow"
    assert decision.selected_velocity_mps.z > 0.0
    assert 0.0 < decision.minimum_predicted_clearance_m < request.required_clearance_m
    assert decision.predicted_path_m[-1].z > request.current_position_m.z
    assert decision.issue_codes == ["STATIC_CLEARANCE_RECOVERY"]


# 功能：
#   故意令宽阶段漏掉头顶障碍，验证最终完整几何重验仍能否决恢复动作。
# 输入：
#   monkeypatch：替换宽阶段筛选函数。
# 输出：
#   None：不返回业务数据。
def test_static_clearance_recovery_is_reproved_against_complete_geometry(
    monkeypatch,
) -> None:
    launch_pad = {
        "name": "launch-pad",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.0,
        "radius_m": 0.85,
        "height_m": 0.08,
    }
    unexpected_overhead_obstacle = {
        "name": "overhead-obstacle",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 0.85,
        "size_x": 3.0,
        "size_y": 3.0,
        "size_z": 0.1,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=0.35),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=1.0),
        vehicle_radius_m=0.38,
        vehicle_height_m=0.43,
        max_speed_mps=1.2,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.2,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )
    monkeypatch.setattr(
        dynamic_safety,
        "_candidate_search_primitives",
        lambda _request, _primitives: [launch_pad],
    )

    decision = predictive_safety_decision(
        request,
        [launch_pad, unexpected_overhead_obstacle],
    )

    assert decision.action == "hold"
    assert decision.issue_codes == [
        "FULL_GEOMETRY_RECHECK_FAILED",
        "HOLD_AND_REQUEST_REPLAN",
    ]


# 功能：
#   复现机体已轻微进入已知楼板时深度覆盖与脱离路径形成循环否决的现场。
# 输入：
#   无：完整静态几何证明向上脱离，覆盖门仅因起点位于楼板包围体内而拒绝。
# 输出：
#   None：只允许完整几何证明的低速静态脱离，不能永久保持在重叠位置。
def test_static_penetration_escape_breaks_circular_unobserved_swept_space_hold() -> None:
    floor = {
        "name": "teaching-floor-3-slab-west",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 7.31,
        "size_x": 10.0,
        "size_y": 10.0,
        "size_z": 0.22,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=7.60),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=-0.08),
        target_position_m=Vector3(x=0.0, y=0.0, z=8.12),
        vehicle_radius_m=0.38,
        vehicle_height_m=0.43,
        max_speed_mps=0.35,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.097,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )

    decision = predictive_safety_decision(
        request,
        [floor],
        motion_check=lambda _request, _velocity, _path: ["SWEPT_SPACE_UNOBSERVED_OR_BLOCKED"],
        candidate_check=lambda _velocity, _clearance, _yaw: False,
        preferred_speed_mps=0.32,
    )

    assert decision.action == "slow"
    assert decision.selected_velocity_mps.z > 0.0
    assert decision.issue_codes == ["STATIC_PENETRATION_RECOVERY"]
    assert decision.recovery_exit_clearance_m is not None
    assert decision.recovery_exit_clearance_m >= request.required_clearance_m + 0.02


# 功能：
#   复现机体仍有毫米级正净空但低于要求时，覆盖门不能把唯一向上脱离路径循环否决。
# 输入：
#   无：完整静态几何证明路线目标会持续增加楼板净空，普通候选租期统一不可用。
# 输出：
#   None：选择带短恢复租期的静态余量脱离，而不是在楼板上方永久保持。
def test_positive_clearance_escape_breaks_circular_unobserved_swept_space_hold() -> None:
    floor = {
        "name": "teaching-floor-3-slab-west",
        "center_x": 0.0,
        "center_y": 0.0,
        "center_z": 7.31,
        "size_x": 10.0,
        "size_y": 10.0,
        "size_z": 0.22,
    }
    request = LocalPlannerRequest(
        current_position_m=Vector3(x=0.0, y=0.0, z=7.6365),
        current_velocity_mps=Vector3(x=0.0, y=0.0, z=0.0),
        target_position_m=Vector3(x=0.0, y=0.0, z=8.085),
        vehicle_radius_m=0.38,
        vehicle_height_m=0.43,
        max_speed_mps=0.35,
        max_acceleration_mps2=0.8,
        required_clearance_m=0.097,
        prediction_horizon_seconds=3.0,
        prediction_step_seconds=0.2,
    )

    decision = predictive_safety_decision(
        request,
        [floor],
        motion_check=lambda _request, _velocity, _path: ["SWEPT_SPACE_UNOBSERVED_OR_BLOCKED"],
        candidate_check=lambda _velocity, _clearance, _yaw: False,
        preferred_speed_mps=0.2,
    )

    assert decision.action == "slow"
    assert decision.selected_velocity_mps.z > 0.0
    assert decision.issue_codes == ["STATIC_CLEARANCE_RECOVERY"]
    assert decision.recovery_exit_clearance_m is not None
    assert decision.recovery_exit_clearance_m >= request.required_clearance_m + 0.02


def test_expired_search_never_releases_a_partial_candidate():
    calls = 0

    def expired():
        nonlocal calls
        calls += 1
        return calls >= 4

    result = predictive_safety_decision(
        _request(), [], candidate_check=lambda v, clearance, yaw: v[0] <= .5,
        search_expired=expired,
    )
    assert result.action == "hold"
    assert "CANDIDATE_TIME_BUDGET_EXHAUSTED" in result.issue_codes
    assert calls == 4
