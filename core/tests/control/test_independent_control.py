"""Independent control rejects missing evidence, not missing learned actors."""

import io
import json
import subprocess
import time
from types import SimpleNamespace

import pytest
from test_control_training import teacher_evidence
from test_runtime_commands import _load_executor
from test_runtime_manager import _execution_fixture, _manager, _runtime_resources

from dronedream_agent_app.runtime_manager import RuntimeBridgeError
from dronedream_agent_core.contracts import Vector3
from dronedream_agent_core.control.route import (
    DepthPreview,
    RoutePace,
    approach_speed,
    qualified_simulation_route_fallback_eligible,
    route_observation_eligible,
    validate_route_control_mode,
)

PROFILE = {"schema_version": "dronedream.control-profile.v1",
           "mode": "independent-route-v1", "simulation_only": True}
pytestmark = pytest.mark.usefixtures("isolated_wsl_host_paths")


# 功能：验证独立控制无需训练包，但不得与模型、教师、无融合模式混用。
# 输入：非法模式参数；输出：拒绝与正常路线模式的断言。
@pytest.mark.parametrize("option", [dict(provider="local-policy"), dict(model_required=True),
    dict(hybrid=True), dict(teacher=True), dict(training=True), dict(fusion=False),
    dict(heading="measured-hold"), dict(enabled="true")])
def test_route_mode_is_explicit_and_exclusive(option):
    validate_route_control_mode(enabled=True)
    with pytest.raises(ValueError):
        validate_route_control_mode(**{"enabled": True, **option})


# 功能：路线不能冒充传感器定位，缺少健康状态不通过。
# 输入：来源与健康组合；输出：仅当前机载来源被接纳。
@pytest.mark.parametrize("source", ["onboard", "external", "simulation-ground-truth", None])
@pytest.mark.parametrize("healthy", [True, False, None])
def test_onboard_evidence_remains_required(source, healthy):
    assert route_observation_eligible(source, healthy) is (source == "onboard" and healthy is True)


# 功能：只有身份、三维路线、定位和新鲜仿真真值都完整时允许低速静态回退。
# 输入：基准上下文的单项损坏。输出：仅完整基准上下文返回真。
@pytest.mark.parametrize("override", [
    {},
    {"source": "onboard"},
    {"identity_ok": False},
    {"stream_age_seconds": 0.51},
    {"qualified_route_clearance_m": 0.09},
    {"localization_covariance_m2": None},
    {"dynamic_obstacle_count": 1},
])
def test_qualified_simulation_static_route_fallback_is_narrow_and_explicit(override):
    context = {
        "source": "simulation-ground-truth",
        "identity_ok": True,
        "stream_age_seconds": 0.12,
        "qualified_route_clearance_m": 0.24,
        "required_clearance_m": 0.1,
        "localization_covariance_m2": 0.01,
        "dynamic_obstacle_count": 0,
    }
    accepted = qualified_simulation_route_fallback_eligible(**{**context, **override})
    assert accepted is (not override)


# 功能：飞控独立复验控制来源与坐标转换，拒绝运行指令携带任何真值拟合补丁。
# 输入：合成安全命令；输出：仅零校正机载许可通过，错误来源、权限和校正均拒绝。
def test_executor_rejects_truth_alignment_and_wrong_authority():
    executor = _load_executor()
    _, command, _, _ = teacher_evidence()
    args = SimpleNamespace(independent_route_control=True)
    command = command.model_copy(update={"source": "onboard"})

    def check(candidate):
        return executor._local_safety_command_matches_required_authority(
            args=args,
            command=candidate,
        )

    assert check(command)
    assert not check(command.model_copy(update={"source": "simulation-ground-truth"}))
    assert not check(command.model_copy(update={"navigation_control_authority": "model-required"}))
    assert not check(command.model_copy(
        update={"estimator_to_world_position_offset_m": Vector3(x=.1, y=0, z=0)}
    ))
    assert not check(command.model_copy(
        update={"estimator_to_world_position_offset_m": Vector3(x=1.1, y=0, z=0)}
    ))


@pytest.mark.parametrize("action", ["continue", "slow"])
@pytest.mark.parametrize("observing", [False, True])
def test_observation_heading_survives_independent_velocity_control(action, observing):
    from test_runtime_commands import _safety_command_fixture

    executor = _load_executor()
    args = SimpleNamespace(independent_route_control=True, setpoint_rate_hz=20.,
                           maximum_yaw_rate_deg_s=20., _model_body_control_yaw_deg=37.5)
    command = _safety_command_fixture(decision=SimpleNamespace(
        action=action, selected_yaw_rate_dps=0., issue_codes=[]))
    planned = SimpleNamespace(north_m=138., east_m=84., down_m=-1.7, yaw_deg=17.5)
    actual = executor._setpoint_with_model_body_yaw(
        base=SimpleNamespace(Setpoint=lambda **kwargs: SimpleNamespace(**kwargs)),
        args=args, setpoint=planned, command=command, observation_heading_active=observing,
    )
    assert (actual.north_m, actual.east_m, actual.down_m) == (138., 84., -1.7)
    assert actual.yaw_deg == (17.5 if observing else 37.5)
    if observing:
        assert args._model_body_control_yaw_deg is None
        assert args._last_model_yaw_application == (None, None)


def test_observation_position_reaches_the_independent_safety_goal(tmp_path, monkeypatch):
    import asyncio

    from test_runtime_commands import _two_segment_track

    executor = _load_executor()
    coordinate = _two_segment_track().coordinate_contract
    target = SimpleNamespace(north_m=10., east_m=20., down_m=-18., yaw_deg=30.)
    captured = []

    def publish(**kwargs):
        captured.append(kwargs)
        raise RuntimeError("OFFLINE_TARGET_CAPTURED")

    monkeypatch.setattr(executor, "_publish_local_safety_target", publish)

    async def run():
        deadline = asyncio.get_running_loop().time() + 180.
        client = SimpleNamespace(_observation_heading_active=True,
                                 _observation_goal_setpoint=target,
                                 _observation_goal_id="observation-current-view",
                                 _observation_goal_heading=30.,
                                 _observation_goal_deadline=deadline)
        with pytest.raises(RuntimeError, match="OFFLINE_TARGET_CAPTURED"):
            await executor._apply_local_safety(
                args=SimpleNamespace(local_safety_target=tmp_path / "target.json"),
                base=None, client=client, planned_setpoint=target,
                coordinate_contract=coordinate, phase_path=tmp_path / "phase.json",
                navigation_goal_position_m=Vector3(x=20., y=10., z=2.),
                navigation_goal_id="original-handoff",
            )
        assert captured[0]["navigation_goal_position_m"] == executor._setpoint_world_enu(
            target, coordinate)
        assert captured[0]["navigation_goal_id"].startswith("observation-")
        assert captured[0]["navigation_goal_heading_ned_deg"] == 30.
        assert captured[0]["control_profile"] == "precision"
        assert captured[0]["action_checkpoint_goal"] is True

    asyncio.run(run())


# 功能：执行器只接纳带明确降级回执且不超过 5 m/s 的仿真静态路线命令。

def test_view_change_during_telemetry_brakes_and_releases_old_wait(tmp_path, monkeypatch):
    import asyncio

    from test_runtime_commands import _two_segment_track

    executor = _load_executor()
    target = SimpleNamespace(north_m=10., east_m=20., down_m=-2., yaw_deg=0.)
    commands = []
    monkeypatch.setattr(executor, "_publish_local_safety_target", lambda **kwargs: None)

    async def tick(_args):
        return None

    async def telemetry(**kwargs):
        kwargs["client"]._observation_goal_id = "observation-second"
        return SimpleNamespace(north_m=1., east_m=2., down_m=-2.)

    async def heading(*args):
        return 5.

    async def brake(**kwargs):
        commands.append(kwargs)

    monkeypatch.setattr(executor, "_begin_local_control_tick", tick)
    monkeypatch.setattr(executor, "_refresh_px4_identity_telemetry", telemetry)
    monkeypatch.setattr(executor, "_hold_heading_or_brake", heading)
    monkeypatch.setattr(executor, "_send_executor_brake", brake)

    async def run():
        client = SimpleNamespace(_observation_heading_active=True,
                                 _observation_goal_setpoint=target,
                                 _observation_goal_id="observation-first",
                                 _observation_goal_heading=0.,
                                 _observation_goal_deadline=asyncio.get_running_loop().time()+20.)
        args = SimpleNamespace(local_safety_target=tmp_path / "target.json",
                               local_safety_command=tmp_path / "command.json",
                               local_safety_repair_timeout_seconds=5.)
        held = await executor._apply_local_safety(
            args=args, base=SimpleNamespace(Setpoint=lambda **kw: SimpleNamespace(**kw)),
            client=client, planned_setpoint=target,
            coordinate_contract=_two_segment_track().coordinate_contract,
            phase_path=tmp_path / "phase.json")
        assert (held.north_m, held.east_m, held.down_m) == (1., 2., -2.)
        assert commands[0]["reason"] == "goal-amended"
        assert not args._last_model_control_authorized

    asyncio.run(run())


# 输入：同一真值命令的低速和超速变体。输出：仅低速、零偏移、已标记变体通过。
def test_executor_accepts_only_marked_low_speed_qualified_simulation_fallback():
    executor = _load_executor()
    _, command, _, _ = teacher_evidence()
    args = SimpleNamespace(independent_route_control=True)
    base_decision = command.decision.model_copy(update={
        "selected_velocity_mps": Vector3(x=0.1, y=0.0, z=0.0),
        "issue_codes": ["SIMULATION_QUALIFIED_STATIC_ROUTE_FALLBACK"],
    })
    fallback = command.model_copy(update={
        "source": "simulation-ground-truth",
        "navigation_control_authority": "route-fallback",
        "model_navigation_authorized": False,
        "requested_control_intent": None,
        "estimator_to_world_position_offset_m": Vector3(x=0.0, y=0.0, z=0.0),
        "decision": base_decision,
    })
    assert executor._local_safety_command_matches_required_authority(
        args=args, command=fallback,
    )
    too_fast = fallback.model_copy(update={"decision": base_decision.model_copy(update={
        "selected_velocity_mps": Vector3(x=5.001, y=0.0, z=0.0),
    })})
    assert not executor._local_safety_command_matches_required_authority(
        args=args, command=too_fast,
    )


# 功能：局部控制等待必须立即尊重停止请求，不能困在悬停/重规划内循环。
# 输入：真实执行函数与录制型停止检查；输出：读取任何控制状态前退出。
def test_local_wait_observes_abort_before_polling(tmp_path):
    import asyncio
    executor = _load_executor()
    args = SimpleNamespace(local_safety_target=None, local_safety_command=tmp_path / 'cmd',
        local_safety_repair_timeout_seconds=15., abort_file=tmp_path / 'abort')
    executor._publish_local_safety_target = lambda **kw: None
    def abort(path):
        assert path == args.abort_file
        raise RuntimeError('STOP_REQUESTED')
    with pytest.raises(RuntimeError, match='STOP_REQUESTED'):
        asyncio.run(executor._apply_local_safety(args=args,
            base=SimpleNamespace(_raise_if_external_abort_requested=abort), client=None,
            planned_setpoint=None, coordinate_contract=None, phase_path=tmp_path / 'phase'))


# 功能：保护性纯位置传输成功后必须有回执；传输失败不得记录成成功。
# 输入：录制型飞控和固定时钟；输出：成功时间与原始失败保留。
@pytest.mark.parametrize('fails', [False, True])
def test_position_only_protective_transport_receipt(fails):
    import asyncio
    executor = _load_executor()
    executor.time = SimpleNamespace(time=lambda: 1234.5)
    sent = []
    async def send(setpoint):
        if fails:
            raise RuntimeError('TRANSPORT_FAILED')
        sent.append(setpoint)
    setpoint = SimpleNamespace(north_m=1., east_m=2., down_m=-1., yaw_deg=0.)
    operation = executor._send_position_with_velocity(base=SimpleNamespace(),
        client=SimpleNamespace(set_position_ned=send), setpoint=setpoint,
        velocity_ned_mps=(0., 0., 0.))
    if fails:
        with pytest.raises(RuntimeError, match='TRANSPORT_FAILED'):
            asyncio.run(operation)
        assert sent == []
    else:
        assert asyncio.run(operation) == 1234500
        assert sent == [setpoint]


# 功能：验证损坏的发布模式不能默认为路线飞行或旧模型飞行。
# 输入：隔离资源；输出：默认关闭、合法开启及损坏拒绝。
def test_packaged_profile_is_strict(tmp_path):
    resources = _runtime_resources(tmp_path / "resources")
    manager = _manager(tmp_path / "store", resources)
    assert not manager._independent_route_control_enabled()
    path = resources / "runtime/control-profile.json"
    path.write_text(json.dumps(PROFILE), encoding="utf8")
    assert manager._independent_route_control_enabled()
    path.write_text(json.dumps({**PROFILE, "simulation_only": False}), encoding="utf8")
    with pytest.raises(RuntimeBridgeError, match="RUNTIME_CONTROL_PROFILE_INVALID"):
        manager._independent_route_control_enabled()


# 功能：把默认控制配置固定为通用发布资源，防止下次构建遗漏、仅本机可用。
# 输入：仓库配置和两条构建入口；输出：配置与融合执行器一起分发。
def test_build_entries_ship_profile_and_fusion_wrapper():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    assert json.loads((root / 'runtime/control-profile.json').read_text()) == PROFILE
    for name in ('build-windows.ps1', 'stage-resources.ps1'):
        script = (root / 'scripts' / name).read_text(encoding='utf8')
        assert 'control-profile.json' in script
        assert 'fusion.py' in script


# 功能：通过桌面实际 execute 入口验证整段 WSL 参数，禁止携带导航模型依赖。
# 输入：隔离资产/任务、录制型进程；输出：保留大模型检查点、融合和权限绑定。
def test_desktop_launches_independent_controller_without_actor(tmp_path, monkeypatch):
    manager, arguments = _execution_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(manager, "_independent_route_control_enabled", lambda: True)
    def actor_forbidden():
        raise AssertionError("Independent control tried to load actor weights")
    monkeypatch.setattr(manager, "_local_policy_runtime_resources", actor_forbidden)
    class RecordingInput(io.BytesIO):
        def close(self):
            pass
    class Process:
        stdin = RecordingInput()
        def wait(self):
            time.sleep(.05)
            return 1
    process = Process()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: process)
    manager.execute(**arguments)
    command = process.stdin.getvalue().decode("utf-8")
    for flag in ("--independent-route-control", "--simulation-map-fusion",
                 "--heading-policy route-tangent-relative", "--execution-authority",
                 "--checkpoint-provider", "--runtime-interrupt-provider"):
        assert flag in command
    for flag in ("--local-navigation-provider", "--local-policy-package",
                 "--local-policy-trial", "--require-local-navigation-control-authority"):
        assert flag not in command


def test_depth_pace_only_defers_and_does_not_learn_from_duplicates_or_old_goals():
    model = RoutePace()
    command = SimpleNamespace(
        source="onboard", tracking_recovery_active=False, navigation_goal_id="approach",
        decision=SimpleNamespace(
            action="continue", selected_velocity_mps=Vector3(x=0., y=1., z=0.)
        ),
        observation_budget=SimpleNamespace(
            disposition="control-eligible", clearance_margin_m=2., control_deadline_unix_ms=5000
        ),
        valid_until_unix_ms=5000,
    )
    releases = []
    for i in range(25):
        stamp = i * 100
        command.observation_budget.source_observed_at_unix_ms = stamp
        command.generated_at_unix_ms = stamp + 60
        releases.append(model.advance(command, now_ms=stamp + 80, lag=.27+i*.007, speed=.4))
    assert model.summary()["updates"] > 0 and 0 < model.delays < 12
    assert all(a or b for a, b in zip(releases, releases[1:], strict=False))
    assert model.forecast > .27 + 24*.007
    model.advance(command, now_ms=2500, lag=.3, speed=.5)
    assert model.samples == 25
    command.navigation_goal_id = "return"
    assert model.advance(command, now_ms=2500, lag=.35, speed=.4)
    assert model.trained == 0 and not any(model.weights)
    assert model.advance(command, now_ms=5000, lag=.35, speed=.4)
    assert model.forecast is None
    command.source = "simulation-ground-truth"
    assert model.advance(command, now_ms=2500, lag=.3, speed=.6)
    assert model.forecast is None


def test_live_context_preserves_action_while_local_control_refreshes(tmp_path):
    from dronedream_agent_app.runtime_manager import live_context
    (tmp_path / "runtime-phase.json").write_text(json.dumps({
        "phase": "HOLDING", "enclosing_executor_state": {"phase": "ACTION"},
    }))
    (tmp_path / "live-review.json").write_text('{"stage":"recheck","stamp":1000}')
    (tmp_path / "live-perception.json").write_text('{"interrupted"')
    assert live_context(tmp_path) == {
        "phase": "ACTION", "review": {"stage": "recheck", "stamp": 1000}
    }
    (tmp_path / "runtime-phase.json").write_text('{"phase":"LANDING"}')
    assert live_context(tmp_path) == {"phase": "LANDING"}
    path = tmp_path / "live-fusion.json"
    path.write_text('{"readback_ms":null,"degraded":false,"navigation_ms":1200}')
    assert live_context(tmp_path)["fusion"]["navigation_ms"] == 1200
    path.write_text('{"readback_ms":null,"degraded":false,"navigation_ms":true}')
    assert "navigation_ms" not in live_context(tmp_path)["fusion"]
    path.write_text('{"readback_ms":true,"degraded":false}')
    assert "fusion" not in live_context(tmp_path)
    path.write_text('{"readback_ms":123,"degraded":false,"extra":1}')
    assert live_context(tmp_path)["fusion"] == {"readback_ms": 123, "degraded": False}
    path.write_text('{"readback_ms":123,"degraded":false,'
                    '"aid":{"stamp":120,"xy":"fused","z":"waiting","other":0},'
                    '"partial":{"stamp":140,"rank":true}}')
    assert live_context(tmp_path)["fusion"] == {
        "readback_ms": 123, "degraded": False,
        "aid": {"stamp": 120, "xy": "fused", "z": "waiting"},
    }


def test_approach_yields_to_depth_ahead_or_goal_without_raising_limits():
    def point(x, y):
        return Vector3(x=float(x), y=float(y), z=6.)

    observation = SimpleNamespace(
        source="onboard", stream_healthy=True, stream_age_seconds=.12,
        current_position_m=point(10, 2), target_position_m=point(15, 2),
    )
    ray = SimpleNamespace(hit=True, confidence=.9, endpoint_m=point(11.1, 2))
    frame = SimpleNamespace(observed_at_unix_ms=1000, range_rays=[ray])

    def speed(distance=8., now=1120):
        return approach_speed(observation, frame, goal_distance=distance, speed=1.5,
                              acceleration=1.5, clearance=.6, now_ms=now)

    early = speed()
    assert 0 < speed(now=1390) < early < 1.5
    assert speed(now=1600) == 1.5
    for x, y in [(9, 2), (11, 4), (18, 2)]:
        ray.endpoint_m = point(x, y)
        assert speed() == 1.5
        assert speed(.5) == pytest.approx(early)
    ray.endpoint_m = point(11.1, 2)
    ray.hit = False
    assert speed() == 1.5
    observation.source = "simulation-ground-truth"
    assert speed(.5) == 1.5


def test_approach_reserves_tracking_room_before_a_constrained_waypoint():
    from dronedream_agent_core.control.route import cruise_limit

    assert cruise_limit(1.5, None) == 1.5
    assert cruise_limit(.5, 1.5) == .5
    speed = cruise_limit(1.5, 1.5)
    assert 1.4 < speed < 1.5
    frame = SimpleNamespace(range_rays=[], observed_at_unix_ms=1000)
    obs = SimpleNamespace(source="onboard", stream_healthy=True, stream_age_seconds=.18,
                          current_position_m=Vector3(x=0., y=0., z=6.),
                          target_position_m=Vector3(x=3., y=0., z=6.))
    limits = [approach_speed(obs, frame, goal_distance=d, speed=speed, acceleration=1.5,
                             clearance=.6, now_ms=1180, transport_ms=65)
              for d in (6., 3., 2., 1., .25)]
    assert limits[0] == speed
    assert all(a > b for a, b in zip(limits, limits[1:], strict=False))
    assert limits[2] < 1.1


def test_depth_preview_learns_measured_travel_and_only_slows_approach():
    preview = DepthPreview()
    observation = SimpleNamespace(
        source="onboard", stream_healthy=True, stream_age_seconds=.1,
        current_velocity_mps=Vector3(x=1., y=0., z=0.), target_position_m=Vector3(x=9., y=0., z=6.),
    )
    frame = SimpleNamespace(range_rays=[])

    def speed(stamp, x, model):
        observation.current_position_m = Vector3(x=x, y=0., z=6.)
        frame.observed_at_unix_ms = observation.state_observed_at_unix_ms = stamp
        return approach_speed(observation, frame, goal_distance=1., speed=1.5, preview=model,
                              acceleration=1.5, clearance=.4, now_ms=stamp + 80)

    for i in range(10):
        limit = speed(1000+i*100, .1*i, preview)
    assert 0 < limit < speed(1900, .9, None)
    assert .06 < preview.travel < .13
    assert speed(1900, .9, preview) == limit
    assert preview.count == 9
    assert speed(2600, .9, preview) == speed(2600, .9, None)
    assert preview.count == 0

def test_terminal_aim_uses_mount_only_at_slow_approach():
    from types import SimpleNamespace

    from dronedream_agent_core.contracts import QuaternionWxyz, Vector3
    from dronedream_agent_core.control.route import inspection_rate

    zero = Vector3(x=0., y=0., z=0.)
    identity = QuaternionWxyz(w=1., x=0., y=0., z=0.)
    mount = SimpleNamespace(orientation_body_from_sensor=identity, translation_body_m=zero)

    def rate(point, distance=1., speed=.2):
        return inspection_rate(point, mount, identity, zero,
                               distance=distance, speed=speed, limit=9.)

    assert rate([20., 0.]) == 0.
    assert rate([0., 20.]) == -9.
    assert rate([0., -20.]) == 9.
    assert rate([0., 20.], distance=3.) is None
    assert rate([0., 20.], speed=1.) is None
    assert rate([0., float("nan")]) is None
    assert rate(None) is None

def test_stop_preference_reserves_ramp_and_transport_without_relaxing_limits():
    from dronedream_agent_core.control.route import braking_distance, stopping_speed

    assert braking_distance(.25, 1., 1.) == pytest.approx(.125)
    assert braking_distance(2., 1., 1.) == pytest.approx(3.)
    assert stopping_speed(4., 2., 1., .5, 1.) == 2.
    assert 0 < stopping_speed(4., 2., 1., .7, 1.) < 2.
    for free in (0., .005, .1, .8, 2., 5., 20.):
        speed = stopping_speed(free, 6., 1., .3, 2.)
        assert speed * .3 + braking_distance(speed, 1., 2.) <= free


def test_inspection_point_survives_strict_snapshot_encoding():
    from types import SimpleNamespace

    from dronedream_agent_core.control.route import inspection_points
    from dronedream_plugin_sdk.protocol import encode_json

    stop = SimpleNamespace(checkpoint_id="stop", track_point_index=3, target_node="hall")
    aim = {"east_m": 12., "north_m": 79.}
    request = {"target_node": "hall", "viewpoint_mode": "local-view",
               "map_context": {"coordinate_frame": "ENU", "landmark": aim}}
    step = SimpleNamespace(**vars(stop), trigger="checkpoint", action="inspection.capture-rgb",
                           parameters={"observation": request})
    points = inspection_points(SimpleNamespace(steps=[step]), SimpleNamespace(checkpoints=[stop]))
    assert points == {"source-waypoint-0003": [12., 79.]}
    encode_json({"inspection_xy": points["source-waypoint-0003"]}, limit=512)


def test_search_is_fresh_leg_bound_and_invariant_to_null_space_sign():
    from dronedream_agent_core.control.route import ViewSearch
    from dronedream_agent_core.simulation.fusion import MapFusionExperimentMixin

    client = MapFusionExperimentMixin()
    client._fusion_degraded_to_native_localization = False
    client.last_map_readback_at = 10.
    axes = [[-.6, .8, 0.]]
    client._weak_view = (10.7, axes)
    assert client.weak_view(10.71) is None
    hint = client.weak_view(10.8)
    assert hint == {"axes": axes, "sampled_monotonic": 10.7}
    assert client.weak_view(10.91) is None
    client._fusion_degraded_to_native_localization = True
    assert client.weak_view(10.8) is None
    search = ViewSearch()
    start, goal = Vector3(x=0., y=0., z=1.), Vector3(x=0., y=10., z=1.)
    assert search.from_hint(hint, "hall", start, goal, 10.8) == 0.
    assert search.from_hint(hint, "hall", start, goal, 10.85) == pytest.approx(.3 * -1)
    assert search.from_hint(hint, "hall", start, goal, 10.91) is None
    for stale in [True, None, 11., float("nan"), -1.]:
        assert search.from_hint(dict(hint, sampled_monotonic=stale), "hall",
                                start, goal, 10.8) is None
    for i in range(18):
        vectors = axes if i % 2 else [[.6, -.8, 0.]]
        assert search.angle(vectors, "hall", start, goal, i*.2) == pytest.approx(-min(17., 1.2*i))
    assert search.angle(axes, "other", start, goal, 3.6) == 0.
    for invalid in (None, [[0., 0., 1.]], [[1., 1., 0.]], [[True, 0., 0.]]):
        assert search.angle(invalid, "other", start, goal, 3.7) is None
    assert search.angle(axes, "other", start, start, 3.8) is None


def test_cruise_learns_only_from_fresh_accepted_feedback():
    from dronedream_agent_core.control.route import CruisePolicy

    policy = CruisePolicy()
    state = SimpleNamespace(velocity_world_enu_mps=Vector3(x=1., y=0., z=0.),
                            angular_velocity_body_rad_s=Vector3(x=0., y=0., z=-.2))
    for i in range(10):
        stamp = 5000 + 120*i
        state.observed_at_unix_ms = stamp
        state.imu_timestamp_us = stamp*1000
        receipt = dict(accepted_ms=stamp-10, sequence=i, brakes=0, speed_mps=1., yaw_dps=12.)
        flow = dict(sample_ms=stamp-40, velocity_enu_mps=[1.1, 0., 0.])
        out = policy.step(state, receipt, flow, now_ms=stamp, goal="a", rate=12., limit=1.)
        if i < 6:
            assert out is None
    assert 9.84 <= out['requested_yaw_dps'] < 12.
    assert .85 <= out['requested_mps'] < out['without_flow_mps'] <= 1.
    assert out['visual_mps'] == 1.1
    for _ in range(3):
        assert policy.step(state, receipt, flow, now_ms=stamp, goal="a", rate=12., limit=1.) is None
    assert policy.step(state, receipt, flow, now_ms=stamp+300, goal="a", rate=12., limit=1.) is None
    assert policy.updates == 9 and policy.previous is None
    state.observed_at_unix_ms = stamp + 400
    state.imu_timestamp_us += 400_000
    after_brake = dict(receipt, sequence=12, accepted_ms=stamp+390, brakes=1, goal="a")
    result = policy.step(state, after_brake, flow, now_ms=stamp+400, goal="a",
                         rate=12., limit=5., distance=1.)
    assert not result["learned"] and result["updates"] == 9
    assert result["visual_mps"] is None and .85 <= result["requested_mps"] < 1.
    assert policy.step(state, after_brake, flow, now_ms=stamp+400,
                       goal="other", rate=12., limit=5.) is None


def test_cruise_anticipates_rising_speed_only_with_contiguous_feedback():
    from dronedream_agent_core.control.route import CruisePolicy

    policy = CruisePolicy()
    for i in range(14):
        stamp = 5000 + i*120
        speed = .25 + i*.1
        state = SimpleNamespace(observed_at_unix_ms=stamp, imu_timestamp_us=stamp*1000,
                                velocity_world_enu_mps=Vector3(x=speed, y=0., z=0.),
                                angular_velocity_body_rad_s=Vector3(x=0., y=0., z=0.))
        receipt = dict(accepted_ms=stamp-5, sequence=i, brakes=int(i == 13),
                       speed_mps=speed+.2, yaw_dps=0.)
        flow = dict(sample_ms=stamp+1, velocity_enu_mps=[speed+.1, 0., 0.])
        out = policy.step(state, receipt, flow, now_ms=stamp+2, goal="a", rate=0., limit=1.5)
        if i == 12:
            assert out["visual_mps"] is None and out["surge_updates"] == 11
            assert .05 < out["predicted_rise_mps"] <= .3
            assert .85*1.5 <= out["requested_mps"] < out["without_surge_mps"] <= 1.5
    assert out["surge_updates"] == 11 and out["surge_inputs"] is None
    assert out["requested_mps"] == out["without_surge_mps"]
