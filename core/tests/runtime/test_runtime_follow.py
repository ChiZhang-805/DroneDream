from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from dronedream_agent_core.contracts import (
    Px4CoordinateContract,
    RuntimeOperatorControlCommand,
    RuntimeOperatorTakeoverGrant,
    Vector3,
    VehicleAsset,
)
from dronedream_agent_core.hashing import sha256_json


# 功能：
#   按明确源码路径加载测试模块并登记模块名，使其中的数据类能解析所属模块。
# 输入：
#   name：本测试使用的模块名。
#   path：源码文件路径。
# 输出：
#   module：已加载的模块对象。
def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# 功能：
#   从当前仓库加载基础飞控与检查点执行器，避免测试意外调用已安装的旧副本。
# 输入：
#   无。
# 输出：
#   modules：基础模块与检查点模块组成的二元组。
def _modules() -> tuple[ModuleType, ModuleType]:
    root = Path(__file__).parents[2]
    base = _load_module(
        "test_runtime_follow_base",
        root / "runtime" / "offboard.py",
    )
    executor = _load_module(
        "test_runtime_follow_executor",
        root / "scripts" / "checkpoints.py",
    )
    modules = base, executor
    return modules


# 功能：
#   写入独立的测试墙体及车辆资产，通过墙体位置区分安全跟随与碰撞拒绝场景。
# 输入：
#   tmp_path：测试专用目录。
#   collision_x：世界东向墙体位置，默认远离跟随航段。
# 输出：
#   paths：语义文件和车辆文件路径组成的二元组。
def _write_assets(tmp_path: Path, *, collision_x: float = 100.0) -> tuple[Path, Path]:
    semantic = tmp_path / "semantic.json"
    semantic.write_text(
        json.dumps(
            {
                "collision_primitives": [
                    {
                        "name": "wall",
                        "center_x": collision_x,
                        "center_y": 0.0,
                        "center_z": 1.0,
                        "size_x": 0.05,
                        "size_y": 0.05,
                        "size_z": 2.0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    vehicle = tmp_path / "vehicle.json"
    vehicle.write_text(
        VehicleAsset(
            asset_id="follow-test-drone",
            name="Follow Test Drone",
            dry_mass_kg=1.0,
            max_takeoff_mass_kg=2.0,
            body_radius_m=0.2,
            body_height_m=0.2,
            max_speed_mps=6.0,
            max_acceleration_mps2=2.0,
            qualified_range_m=500.0,
            reserve_battery_percent=20.0,
            max_pickup_payload_kg=0.5,
            sensors=["camera"],
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )
    paths = semantic, vehicle
    return paths


# 功能：
#   为离线兼容模式准备有界跟随配置和隔离的控制目录，不声明模型或真实飞行已验收。
# 输入：
#   tmp_path：测试专用输出根目录。
#   semantic：语义地图路径。
#   vehicle：车辆资产路径。
# 输出：
#   args：测试调用所需的执行器参数。
def _args(tmp_path: Path, semantic: Path, vehicle: Path) -> argparse.Namespace:
    control_dir = tmp_path / "runtime-control"
    control_dir.mkdir(parents=True)
    args = argparse.Namespace(
        semantic=semantic,
        vehicle_metadata=vehicle,
        runtime_control_dir=control_dir,
        abort_file=tmp_path / "abort.json",
        setpoint_rate_hz=20.0,
        runtime_hold_timeout_seconds=1.0,
        runtime_decision_timeout_seconds=1.0,
        runtime_replan_hold_seconds=1.0,
    )
    return args


# 功能：
#   创建短时动态跟随测试描述，仅作为协程输入，不伪造完整任务修订验收制品。
# 输入：
#   executor：提供替换事件类型的检查点模块。
#   base：测试加载的基础模块，保留调用接口一致性。
# 输出：
#   replacement：包含目标主题、跟随边界和坐标合同的替换事件。
def _replacement(executor: ModuleType, base: ModuleType) -> Any:
    replacement = executor.RuntimeTrackReplacement(
        message_id="runtime-msg-" + "a" * 32,
        schedule=[],
        waypoint_arrival_indices=(),
        track_sha256="1" * 64,
        replacement_sequence=1,
        amendment_action="follow_target",
        amendment_parameters={
            "target_pose_topic": "/model/person/pose",
            "target_model_name": "person",
            "follow_duration_seconds": 1.0,
            "target_update_rate_hz": 10.0,
            "standoff_m": 0.5,
            "altitude_offset_m": 1.0,
            "maximum_speed_mps": 5.0,
        },
        coordinate_contract=Px4CoordinateContract(
            model_root_world_enu_m=[0.0, 0.0, 0.0],
            collision_center_offset_model_m=[0.0, 0.0, 0.2],
        ),
    )
    return replacement


# 功能：
#   在非模型兼容模式中验证目标连续采样、每次命令净空检查及跟随完成证据。
# 输入：
#   tmp_path：测试资产和证据目录。
# 输出：
#   None：不返回业务数据。
def test_dynamic_follow_samples_target_rechecks_clearance_and_writes_evidence(
    tmp_path: Path,
) -> None:
    base, executor = _modules()
    semantic, vehicle = _write_assets(tmp_path)
    args = _args(tmp_path, semantic, vehicle)
    client = base.FakeOffboardClient()
    client.gazebo_pose_samples = [
        {"x": 2.0, "y": 0.0, "z": 0.0, "topic": "/model/person/pose"},
        {"x": 2.2, "y": 0.1, "z": 0.0, "topic": "/model/person/pose"},
        {"x": 2.4, "y": 0.2, "z": 0.0, "topic": "/model/person/pose"},
    ]
    initial = base.Setpoint(north_m=0.0, east_m=0.0, down_m=-0.8, yaw_deg=0.0)
    timing: dict[str, Any] = {"runtime_interruptions": []}

    final = asyncio.run(
        executor._follow_runtime_target(
            args=args,
            base=base,
            client=client,
            params=argparse.Namespace(),
            runtime_session=None,
            replacement=_replacement(executor, base),
            initial_setpoint=initial,
            phase_path=tmp_path / "phase.json",
            timing=timing,
        )
    )

    evidence_path = (
        args.runtime_control_dir
        / "follow"
        / ("runtime-msg-" + "a" * 32 + ".evidence.json")
    )
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["status"] == "complete"
    assert len(evidence["observations"]) >= 3
    assert all(item["clearance_sha256"] for item in evidence["observations"])
    assert len(client.setpoints) >= 15
    assert final.east_m > initial.east_m
    assert timing["runtime_interruptions"][-1]["outcome"] == "follow_target_complete"


# 功能：
#   目标航段接近墙体时保持当前位置并等待下一次观测，不因一次不可行指令终止整个跟随任务。
# 输入：
#   tmp_path：测试资产和证据目录。
# 输出：
#   None：不返回业务数据。
def test_dynamic_follow_collision_holds_and_keeps_recovering_with_evidence(
    tmp_path: Path,
) -> None:
    base, executor = _modules()
    semantic, vehicle = _write_assets(tmp_path, collision_x=0.1)
    args = _args(tmp_path, semantic, vehicle)
    client = base.FakeOffboardClient()
    client.gazebo_pose_samples = [
        {"x": 2.0, "y": 0.0, "z": 0.0, "topic": "/model/person/pose"}
    ]
    initial = base.Setpoint(north_m=0.0, east_m=0.0, down_m=-0.8, yaw_deg=0.0)

    final = asyncio.run(
        executor._follow_runtime_target(
            args=args,
            base=base,
            client=client,
            params=argparse.Namespace(),
            runtime_session=None,
            replacement=_replacement(executor, base),
            initial_setpoint=initial,
            phase_path=tmp_path / "phase.json",
            timing={"runtime_interruptions": []},
        )
    )

    evidence_path = (
        args.runtime_control_dir
        / "follow"
        / ("runtime-msg-" + "a" * 32 + ".evidence.json")
    )
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["status"] == "complete"
    assert any(
        item.get("outcome") == "hold-and-await-next-follow-observation"
        for item in evidence["observations"]
    )
    assert final == initial


# 功能：
#   验证人工接管指令绑定授权摘要并按序处理，释放后进入降落流程且保存采纳记录。
# 输入：
#   tmp_path：本测试的接管指令与证据目录。
# 输出：
#   None：不返回业务数据。
def test_pilot_rejoin_stops_at_the_first_unfinished_task_or_waypoint():
    _, executor = _modules()
    path = list(range(101))
    assert executor._pilot_anchor(path, 26, (10, 42, 90), {35: "inspect"}) == (35, 35)
    assert executor._pilot_anchor(path, 35, (10, 42, 90), {35: "inspect"}) == (35, 35)
    assert executor._pilot_anchor(path, 36, (10, 42, 90), {35: "inspect"}) == (42, 42)
    assert executor._pilot_anchor(path, 91, (10, 42, 90), {}) == (91, 91)


def test_cockpit_maps_axes_and_caps_position_lead():
    base, executor = _modules()
    origin = base.Setpoint(north_m=0., east_m=0., down_m=-5., yaw_deg=0.)
    cmd = SimpleNamespace(action="manual", velocity_ned_mps=Vector3(x=1.5, y=0., z=-1.),
                          duration_seconds=.2, yaw_rate_dps=45.)
    manual = executor._pilot_target(base, origin, cmd, origin)
    assert manual.north_m == pytest.approx(.3)
    assert manual.down_m == pytest.approx(-5.16)
    assert manual.yaw_deg == pytest.approx(4.)
    cmd.action = "assist"
    assisted = executor._pilot_target(base, origin, cmd, origin)
    assert assisted.north_m == pytest.approx(.16)
    assert assisted.down_m == pytest.approx(-5.07)
    assert assisted.yaw_deg == pytest.approx(2.4)
    assert executor._pilot_target(base, manual, cmd, origin) is None
    far = base.Setpoint(north_m=45., east_m=3., down_m=-8., yaw_deg=0.)
    assert executor._pilot_target(base, far, cmd, far).north_m == pytest.approx(45.16)


@pytest.mark.parametrize(("condition", "outcome"), [
    ("obstacle", "blocked"), ("expired", "sensing"), ("unhealthy", "sensing"),
    ("mismatch", "sensing"), ("brake", "sensing"), ("dynamic", "blocked"),
    ("approaching", "blocked"), ("far", "applied"),
    ("delayed", "stale"), ("clear", "applied"), ("resume", "resumed"),
])
def test_cockpit_checks_before_moving(tmp_path, monkeypatch, condition, outcome):
    base, executor = _modules()
    origin = base.Setpoint(north_m=0., east_m=0., down_m=-4., yaw_deg=0.)
    pose = SimpleNamespace(north_m=0., east_m=0., down_m=-4.,
                           north_m_s=0., east_m_s=0., down_m_s=0.)
    client = SimpleNamespace(sample_position_velocity_ned=AsyncMock(return_value=pose),
                             set_position_ned=AsyncMock())
    contract = Px4CoordinateContract(model_root_world_enu_m=[0., 0., 0.],
                                     collision_center_offset_model_m=[0., 0., .2])
    now = datetime.now(UTC)
    stamp = int(now.timestamp() * 1000)
    grant = SimpleNamespace(expires_at=now + timedelta(seconds=30))
    command = SimpleNamespace(action="resume" if condition == "resume" else "manual",
                              issued_at=now - timedelta(seconds=1 if condition == "delayed" else 0),
                              velocity_ned_mps=Vector3(x=1., y=0., z=0.),
                              yaw_rate_dps=0., duration_seconds=.18)
    track = SimpleNamespace(
        position_m=Vector3(x=0., y=1. if condition == "dynamic" else 7., z=4.2),
        velocity_mps=Vector3(x=0., y=-4. if condition == "approaching" else .1, z=0.),
        radius_m=.2, height_m=1., age_seconds=.1, confidence=.95,
    )
    observation = SimpleNamespace(
        source="onboard", stream_healthy=condition != "unhealthy", sequence=13,
        dynamic_obstacles=[track] if condition in {"dynamic", "approaching", "far"} else [],
        stream_age_seconds=.1, observed_at_unix_ms=stamp, localization_covariance_m2=.02,
    )
    guard = SimpleNamespace(
        source="onboard", generated_at_unix_ms=stamp,
        valid_until_unix_ms=stamp + (0 if condition == "expired" else 250),
        observation_sequence=12 if condition == "mismatch" else 13,
        decision=SimpleNamespace(action="brake" if condition == "brake" else "continue"),
    )
    args = SimpleNamespace(
        independent_route_control=True, gazebo_vehicle_model_name="sitl",
        _runtime_vehicle_asset=SimpleNamespace(body_radius_m=.35, body_height_m=.5),
        _local_safety_receiver=SimpleNamespace(read_latest=lambda: (observation, guard)),
    )
    monkeypatch.setattr(executor, "_static_corridor_bridge_clearance",
                        lambda **kw: SimpleNamespace(accepted=condition != "obstacle"))
    target, result = asyncio.run(executor._pilot_step(
        base, client, args, contract, origin, command, grant, tmp_path / "abort"))
    assert result == outcome
    if condition in {"clear", "far"}:
        assert target.north_m == pytest.approx(.18)
        client.set_position_ned.assert_awaited_once_with(target)
    else:
        client.set_position_ned.assert_not_awaited()


def test_operator_takeover_accepts_bounded_velocity_then_release_lands(tmp_path: Path) -> None:
    base, executor = _modules()
    semantic, vehicle_path = _write_assets(tmp_path)
    control_dir = tmp_path / "runtime-control"
    command_dir = control_dir / "operator-commands"
    command_dir.mkdir(parents=True)
    now = datetime.now(UTC)
    message_id = "runtime-msg-" + "b" * 32
    execution_id = "execution-" + "c" * 32
    grant = RuntimeOperatorTakeoverGrant(
        message_id=message_id,
        execution_id=execution_id,
        operator_id="operator-a",
        message_sha256="1" * 64,
        hold_ack_sha256="2" * 64,
        decision_sha256="3" * 64,
        grant_token_sha256="4" * 64,
        maximum_horizontal_speed_mps=6.0,
        maximum_vertical_speed_mps=2.0,
        maximum_yaw_rate_dps=90.0,
        deterministic_gates={"stable_hold": True, "local_session": True},
        issued_at=now,
        expires_at=now + timedelta(seconds=10),
    )
    grant_hash = sha256_json(grant)
    velocity = RuntimeOperatorControlCommand(
        message_id=message_id,
        execution_id=execution_id,
        grant_sha256=grant_hash,
        sequence=1,
        action="velocity",
        velocity_ned_mps=Vector3(x=0.5, y=0.5, z=0.0),
        yaw_rate_dps=10.0,
        duration_seconds=0.1,
        issued_at=datetime.now(UTC),
    )
    release = RuntimeOperatorControlCommand(
        message_id=message_id,
        execution_id=execution_id,
        grant_sha256=grant_hash,
        sequence=2,
        action="release",
        yaw_rate_dps=0.0,
        duration_seconds=0.1,
        issued_at=datetime.now(UTC),
    )
    (command_dir / "00000001.json").write_text(
        velocity.model_dump_json(indent=2), encoding="utf-8"
    )
    (command_dir / "00000002.json").write_text(
        release.model_dump_json(indent=2), encoding="utf-8"
    )
    client = base.FakeOffboardClient()
    initial = base.Setpoint(north_m=0.0, east_m=0.0, down_m=-0.8, yaw_deg=0.0)
    coordinate_contract = Px4CoordinateContract(
        model_root_world_enu_m=[0.0, 0.0, 0.0],
        collision_center_offset_model_m=[0.0, 0.0, 0.2],
    )
    interruption = SimpleNamespace(message=SimpleNamespace(message_id=message_id))

    with pytest.raises(executor.UserDirectedLanding, match="released takeover"):
        asyncio.run(
            executor._run_operator_takeover(
                base=base,
                client=client,
                hold_setpoint=initial,
                interruption=interruption,
                grant=grant,
                control_dir=control_dir,
                abort_file=tmp_path / "abort.json",
                rate_hz=20.0,
                runtime_session=None,
                active_track_sha256="5" * 64,
                params=argparse.Namespace(),
                hold_timeout_seconds=1.0,
                decision_timeout_seconds=1.0,
                replan_hold_seconds=1.0,
                semantic_path=semantic,
                vehicle_metadata_path=vehicle_path,
                coordinate_contract=coordinate_contract,
            )
        )

    assert (control_dir / "processed-operator-commands" / "00000001.json").is_file()
    assert (control_dir / "processed-operator-commands" / "00000002.json").is_file()
    assert (control_dir / "takeover-adoptions" / f"{message_id}.json").is_file()
    evidence = json.loads(
        (control_dir / "takeover-evidence" / f"{message_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert evidence["status"] == "released"
    assert len(evidence["commands"]) == 2
    assert len(client.setpoints) >= 2

# 功能：
#   强制模型控制的动态跟随必须进入共用控制入口，不能通过直接位置发送绕过模型。
# 输入：
#   tmp_path：独立跟随证据目录。
#   monkeypatch：捕获控制入口，不启动模型或实际飞控。
# 输出：
#   None：不返回业务数据。
def test_follow_uses_model_control_and_clears_track_progress(tmp_path, monkeypatch) -> None:
    base, executor = _modules()
    semantic, vehicle = _write_assets(tmp_path)
    args = _args(tmp_path, semantic, vehicle)
    args.require_model_control_authority = True
    args.local_safety_required = True
    args.local_safety_command = tmp_path / "command.json"
    args.local_safety_target = tmp_path / "target.json"
    args._runtime_track_progress = object()
    client = base.FakeOffboardClient()
    client.gazebo_pose_samples = [{"x": 2, "y": 0, "z": 0, "topic": "/model/person/pose"}]
    calls = []

    # 功能：
    #   捕获跟随目标和有效期，模拟共用控制入口完成一次受控采样而不发送实际指令。
    # 输入：
    #   kwargs：跟随分支提交的目标与控制上下文。
    # 输出：
    #   applied：入口返回的设定值对象。
    async def controlled_tick(**kwargs):
        assert args._runtime_track_progress is None
        assert kwargs["navigation_goal_id"].startswith("follow-")
        assert kwargs["navigation_goal_deadline_monotonic"] > asyncio.get_running_loop().time()
        calls.append(kwargs)
        await asyncio.sleep(0.01)
        applied = kwargs["planned_setpoint"]
        return applied

    monkeypatch.setattr(executor, "_apply_local_safety", controlled_tick)
    asyncio.run(executor._follow_runtime_target(
        args=args, base=base, client=client, params=SimpleNamespace(), runtime_session=None,
        replacement=_replacement(executor, base),
        initial_setpoint=base.Setpoint(0, 0, -0.8, 0),
        phase_path=tmp_path / "phase.json", timing={"runtime_interruptions": []},
    ))
    assert calls
    assert all(sample.east_m == 0 for sample in client.setpoints)


# 功能：
#   已要求模型控制却缺少本地指令通道时提前拒绝，不能悄悄降级为位置跟随。
# 输入：
#   tmp_path：独立测试资产目录。
# 输出：
#   None：不返回业务数据。
def test_follow_cannot_downgrade_required_model_control(tmp_path: Path) -> None:
    base, executor = _modules()
    semantic, vehicle = _write_assets(tmp_path)
    args = _args(tmp_path, semantic, vehicle)
    args.require_model_control_authority = True
    client = base.FakeOffboardClient()
    with pytest.raises(executor.UserDirectedLanding, match="model control"):
        asyncio.run(executor._follow_runtime_target(
            args=args, base=base, client=client, params=SimpleNamespace(), runtime_session=None,
            replacement=_replacement(executor, base),
            initial_setpoint=base.Setpoint(0, 0, -0.8, 0),
            phase_path=tmp_path / "phase.json", timing={"runtime_interruptions": []},
        ))
    assert not client.setpoints


# 功能：
#   目标采样长期不返回时结束跟随并取消自有请求，不能把持续保持误报为成功跟随。
# 输入：
#   tmp_path：独立证据目录。
#   monkeypatch：使目标采样永久等待，仍运行真实跟随协程及期限处理。
# 输出：
#   None：不返回业务数据。
def test_follow_rejects_stalled_target_and_cancels_owned_request(tmp_path, monkeypatch) -> None:
    base, executor = _modules()
    semantic, vehicle = _write_assets(tmp_path)
    args = _args(tmp_path, semantic, vehicle)
    client = base.FakeOffboardClient()
    cancelled = []

    # 功能：
    #   模拟永远不返回的目标请求，记录跟随退出时是否回收该自有协程。
    # 输入：
    #   parameters：目标身份参数。
    # 输出：
    #   None：不返回业务数据。
    async def stalled(parameters):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(parameters)

    monkeypatch.setattr(client, "sample_gazebo_pose", stalled)
    with pytest.raises(executor.UserDirectedLanding, match="GOAL_EXPIRED"):
        asyncio.run(executor._follow_runtime_target(
            args=args, base=base, client=client, params=SimpleNamespace(), runtime_session=None,
            replacement=_replacement(executor, base), initial_setpoint=base.Setpoint(0, 0, -0.8, 0),
            phase_path=tmp_path / "phase.json", timing={"runtime_interruptions": []},
        ))
    assert len(cancelled) == 1
    assert all(sample.east_m == 0 for sample in client.setpoints)


# 功能：
#   动态目标即使在等待控制器的过程中到期，也必须在运动发送入口之前被拒绝。
# 输入：
#   tmp_path：未实际使用的控制输出路径。
# 输出：
#   None：不返回业务数据。
def test_expired_goal_is_rejected_before_motion_dispatch(tmp_path: Path) -> None:
    base, executor = _modules()
    client = base.FakeOffboardClient()
    with pytest.raises(executor.UserDirectedLanding, match="GOAL_EXPIRED"):
        asyncio.run(executor._dispatch_motion_or_brake(
            args=SimpleNamespace(), base=base, client=client,
            setpoint=base.Setpoint(0, 0, -0.8, 0), velocity_ned_mps=(1, 0, 0),
            command=SimpleNamespace(),
            coordinate_contract=_replacement(executor, base).coordinate_contract,
            phase_path=tmp_path / "phase.json", navigation_goal_deadline_monotonic=0,
        ))
    assert not client.setpoints


# 功能：
#   静态目标不要求过期时间；动态目标截止值不可为布尔、非有限或已到期时间。
# 输入：
#   deadline：待检查的截止时刻。
#   rejected：是否应该拒绝继续导航。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("deadline,rejected", [
    (None, False), (2, False), (1, True), (0, True), (True, True), (float("nan"), True),
])
def test_dynamic_goal_deadline_validation(deadline, rejected) -> None:
    _, executor = _modules()
    if rejected:
        with pytest.raises(executor.UserDirectedLanding, match="GOAL_EXPIRED"):
            executor._require_live_navigation_goal(deadline, 1)
    else:
        executor._require_live_navigation_goal(deadline, 1)


# 功能：
#   过期动态目标在共用控制入口即被拒绝，不能先发布目标或经无通道兼容分支发送运动。
# 输入：
#   tmp_path：不会实际写入的阶段路径。
# 输出：
#   None：不返回业务数据。
def test_expired_goal_is_rejected_before_local_control_publication(tmp_path: Path) -> None:
    base, executor = _modules()
    client = base.FakeOffboardClient()
    with pytest.raises(executor.UserDirectedLanding, match="GOAL_EXPIRED"):
        asyncio.run(executor._apply_local_safety(
            args=SimpleNamespace(), base=base, client=client,
            planned_setpoint=base.Setpoint(0, 0, -0.8, 0),
            coordinate_contract=_replacement(executor, base).coordinate_contract,
            phase_path=tmp_path / "phase.json", navigation_goal_deadline_monotonic=0,
        ))
    assert not client.setpoints
