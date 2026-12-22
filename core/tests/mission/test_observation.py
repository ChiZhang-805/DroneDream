"""Offline closed-loop view changes; fixtures are not flight or recognition evidence."""

import asyncio
import hashlib
import io
import json
import math
import time
from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from test_camera import _capture, _output
from test_execution_integrity import _record
from test_payload_transition import _modules

import dronedream_agent_core.vision.review as observation
from dronedream_agent_core.contracts import (
    CompletionAssessment,
    CompletionObservationSummary,
    Px4CoordinateContract,
    RuntimeActionExecutionReceipt,
)
from dronedream_agent_core.execution import (
    PreparedMissionBindingError,
    _load_runtime_action_receipts,
    _validate_completion_observations,
)
from dronedream_agent_core.hashing import sha256_json
from dronedream_agent_core.model_harness.model_port import StructuredCallResult
from dronedream_agent_core.sensors.recording import completion_observation_evidence
from dronedream_agent_core.simulation.native_pose import native_attitude_enu_flu


def _fixture(tmp_path, monkeypatch, verdicts, *, can_turn=True, safety_rejects=False,
             map_context=None, can_rise=False, can_back=False, low_quality_first=False,
             model_control=False):
    executor, step, record = _capture(tmp_path, monkeypatch)
    base, _ = _modules()
    step.parameters["observation"] = observation.ObservationRequirement(
        objective="去大礼堂外面看看，完了回来", target_node=step.target_node,
        map_context=map_context,
        viewpoint_mode=("local-view" if can_back else
                        "vertical-yaw" if can_rise else "stationary-yaw"),
    ).model_dump(mode="json")
    step.timeout_seconds = 16.
    monkeypatch.setenv("DRONEDREAM_OBSERVATION_MAP_SHA256", "a" * 64)
    monkeypatch.setenv("DRONEDREAM_OBSERVATION_FLIGHT_ID", "flight-test")
    template = _output(executor, step)
    calls, commands, sources, closes = [], [], [], []
    client = SimpleNamespace(heading=0., observation_provider="offline",
                             observation_turn_authorized=can_turn)
    executor._configure_observation(client, SimpleNamespace(
        observation_provider="offline", local_safety_required=True,
        local_safety_command=tmp_path / "safety.json",
        independent_route_control=can_turn and not model_control,
        require_model_control_authority=model_control,
    ), Px4CoordinateContract(
        model_root_world_enu_m=([0., 0., -.2] if can_rise or can_back else [1., 2., .8]),
        collision_center_offset_model_m=[0., 0., .2],
    ))

    async def heading(_timeout):
        return client.heading

    async def position(_timeout):
        return SimpleNamespace(north_m=getattr(client, "north", 0.),
                               east_m=getattr(client, "east", 0.),
                               down_m=getattr(client, "down", -2.),
                               north_m_s=getattr(client, "speed", 0.),
                               east_m_s=0., down_m_s=0.)

    async def forbidden_send(_setpoint):
        raise AssertionError("the observation driver cannot send around the safety owner")

    client.sample_heading_deg = heading
    client.sample_position_velocity_ned = position
    client.set_position_ned = forbidden_send

    async def refresh(setpoint):
        commands.append((time.monotonic(), setpoint))
        if can_back:
            assert math.hypot(setpoint.north_m, setpoint.east_m) <= 32.000001
        else:
            assert (setpoint.north_m, setpoint.east_m) == (0., 0.)
        assert -18. <= setpoint.down_m <= -2. if can_rise or can_back else setpoint.down_m == -2.
        if safety_rejects and setpoint.yaw_deg > 0.:
            raise base.ExternalSafetyAbort("offline safety veto", world_paused=False)
        client.heading = setpoint.yaw_deg
        client.down = setpoint.down_m
        client.north, client.east = setpoint.north_m, setpoint.east_m
        return setpoint

    def capture(_parameters, *, minimum_sample_monotonic_seconds):
        # A new frame must follow the settled view even on a coarse Windows clock.
        deadline = time.perf_counter() + 1.
        now = time.monotonic()
        while now <= minimum_sample_monotonic_seconds:
            assert time.perf_counter() < deadline, "capture clock did not advance"
            time.sleep(.001)
            now = time.monotonic()
        unix_ms = int(time.time() * 1000)
        output = deepcopy(template)
        current = record.model_dump(mode="json")
        current.update(recorded_at_unix_ms=unix_ms,
                       recorded_at_monotonic_seconds=now, rgb_sample_monotonic_seconds=now)
        current["sensor_snapshot"]["captured_at_monotonic_seconds"] = now
        if low_quality_first and not sources:
            current["sensor_snapshot"]["statuses"][-1].update(
                health="degraded", quality=.001, issue_codes=["SENSOR_QUALITY_BELOW_CONTRACT"])
        pose = current["state"]["rgb_pose_binding"]
        pose.update(rgb_sample_monotonic_seconds=now, source_unix_ms=unix_ms,
                    orientation_world_from_body=native_attitude_enu_flu(
                        0., 0., client.heading).model_dump(mode="json"))
        if can_rise or can_back:
            pose["position_world_enu_m"] = {
                "x": client.east, "y": client.north, "z": -client.down}
        current.pop("record_sha256")
        current["record_sha256"] = sha256_json(current)
        output.update(capture_record=current, capture_verified_at_unix_ms=unix_ms)
        sources.append((now, client.heading))
        # Use the executor's capture shape, binding all separately copied hashes too.
        for key, value in list(output.items()):
            if value == record.record_sha256:
                output[key] = current["record_sha256"]
        return output

    class Port:
        supports_image_input = True

        def call(self, **kwargs):
            artifact = kwargs["input_artifact"]
            assert kwargs["multimodal"][0]["content_bytes"].startswith(b"\x89PNG")
            calls.append(artifact)
            verdict = verdicts[min(len(calls) - 1, len(verdicts) - 1)]
            action, viewpoint = (verdict if isinstance(verdict, tuple)
                                 else (verdict, "right" if verdict == "reobserve" else None))
            result = kwargs["output_type"](
                request_sha256=artifact["request_sha256"], action=action,
                target_node=artifact["requirement"]["target_node"],
                target_match="supported" if action == "accept" else "uncertain",
                image_quality="usable", objective_status=(
                    "sufficient" if action == "accept" else "uncertain"),
                identity_evidence="离线替身的目标匹配说明，不代表真实识别。",
                viewpoint_id=viewpoint,
                findings="离线测试替身：视图判断。", limitations="不代表真实目标识别。",
            )
            return StructuredCallResult(artifact=result, record=_record(
                result, "execution_monitor", artifact))

        def close(self):
            closes.append(True)

    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: Port())
    monkeypatch.setattr(executor, "_verified_simulation_onboard_rgb_capture", capture)
    args = dict(base=base, client=client, setpoint=base.Setpoint(0., 0., -2., 0.),
                step=step, abort_file=tmp_path / "abort.json", rate_hz=50.,
                runtime_interrupt_probe=None, setpoint_refresh=refresh, run_dir=tmp_path)
    return executor, args, calls, commands, sources, closes


def test_low_quality_view_reaches_model_and_requires_new_view_to_complete(tmp_path, monkeypatch):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, ["reobserve", "accept"], low_quality_first=True)
    output, interruption = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert interruption is None and len(calls) == len(sources) == 2
    before, after = [c["observation_evidence_scope"]["frames"][0] for c in calls]
    assert before["camera_status"]["issue_codes"] == ["SENSOR_QUALITY_BELOW_CONTRACT"]
    assert after["camera_status"]["health"] == "healthy"
    assert (after["pose"]["rgb_sample_monotonic_seconds"]
            > before["pose"]["rgb_sample_monotonic_seconds"])
    assert observation.observation_review_confirmed(output)
    output["observation_review"]["rounds"][0]["request"]["observation_evidence_scope"]["frames"][0][
        "camera_status"]["health"] = "healthy"
    assert not observation.observation_review_confirmed(output)


@pytest.mark.parametrize("view", ["right", "hold"])
def test_continuous_actor_can_receive_a_view_goal_through_safety_owner(tmp_path, monkeypatch, view):
    executor, args, calls, commands, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", view), "accept"], model_control=True)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == 2 and commands
    assert calls[1]["view_change"]["position_world_enu_m"] == {"x": 1., "y": 2., "z": 3.}
    assert observation.observation_review_confirmed(output)


@pytest.mark.parametrize("axis", ["x", "y", "z"])
def test_reobservation_rejects_correct_heading_at_wrong_exposure_position(
    tmp_path, monkeypatch, axis,
):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, ["reobserve", "accept"])
    capture = executor._verified_simulation_onboard_rgb_capture

    def displaced(*a, **kw):
        output = capture(*a, **kw)
        if len(sources) == 2:
            record = output["capture_record"]
            record["state"]["rgb_pose_binding"]["position_world_enu_m"][axis] += 2.
            record.pop("record_sha256")
            record["record_sha256"] = sha256_json(record)
            output["record_sha256"] = record["record_sha256"]
        return output

    monkeypatch.setattr(executor, "_verified_simulation_onboard_rgb_capture", displaced)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == 1
    assert output["observation_review"]["issue_code"] == "OBSERVATION_VIEW_POSE_MISMATCH"
    assert not observation.observation_review_confirmed(output)


def test_final_review_rechecks_settled_world_position(tmp_path, monkeypatch):
    executor, args, _, _, _, _ = _fixture(tmp_path, monkeypatch, ["reobserve", "accept"])
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    request = output["observation_review"]["rounds"][1]["request"]
    change = observation.ObservationViewChange.model_validate(request["view_change"])
    pose = observation.RuntimeRgbPoseBinding.model_validate(
        request["observation_evidence_scope"]["frames"][0]["pose"])
    assert change.matches_pose(pose)
    change.position_world_enu_m.x += 2.
    assert not change.matches_pose(pose)


@pytest.mark.parametrize("coarse_clock", [False, True])
def test_model_turns_then_reviews_new_settled_frame_and_accepts(
    tmp_path, monkeypatch, coarse_clock,
):
    if coarse_clock:
        monotonic = time.monotonic
        monkeypatch.setattr(time, "monotonic", lambda: int(monotonic() * 64) / 64)
    executor, args, calls, commands, sources, closes = _fixture(
        tmp_path, monkeypatch, ["reobserve", "accept"])
    output, interruption = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert interruption is None
    assert len(calls) == 2 and len(sources) == 2 and closes == [True]
    assert sources[1][0] > sources[0][0] and abs(sources[1][1] - 20.) <= 3.
    assert calls[1]["previous_reviews"][0]["action"] == "reobserve"
    measured = calls[1]["view_change"]
    assert measured["requested_yaw_offset_deg"] == 20.
    assert measured["stable_duration_seconds"] >= .4
    assert sources[1][0] > measured["settled_at_monotonic_seconds"]
    assert measured["position_ned_m"] == [0., 0., -2.]
    assert observation.observation_review_confirmed(output)
    assert not args["client"]._observation_heading_active
    assert abs(args["client"].heading) <= 3.
    for (_, before), (_, after) in zip(commands, commands[1:], strict=False):
        assert abs(after.yaw_deg - before.yaw_deg) <= 1.001  # 10 deg/s, 0.1 s stall cap.
    assert len(list((tmp_path / "runtime-actions/observations").glob("*.received.json"))) == 2
    assert len(list((tmp_path / "runtime-actions/observations").glob("*.view.json"))) == 1
    assert output["observation_review"]["restoration"]["requested_yaw_offset_deg"] == 0.


def test_blurred_view_can_settle_and_resample_without_turning(tmp_path, monkeypatch):
    executor, args, calls, commands, sources, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "hold"), "accept"])
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    assert len(calls) == len(sources) == 2
    assert all(sp.yaw_deg == 0. for _, sp in commands)
    change = calls[1]["view_change"]
    assert change["requested_yaw_offset_deg"] == 0.
    assert sources[1][0] > change["settled_at_monotonic_seconds"]
    assert output["observation_review"]["restoration"] is None


@pytest.mark.parametrize("view,headings", [("right", [0., 20., 0.]), ("hold", [0., 0.])])
def test_each_view_has_a_distinct_goal_even_at_the_same_position(tmp_path, monkeypatch,
                                                              view, headings):
    executor, args, _, _, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", view), "accept"])
    client = args["client"]
    refresh = args["setpoint_refresh"]
    goals = {}

    async def capture_goal(setpoint):
        if client._observation_heading_active:
            goals.setdefault(client._observation_goal_id, client._observation_goal_heading)
            assert client._observation_goal_deadline is not None
            assert client._observation_goal_setpoint is not None
        return await refresh(setpoint)

    args["setpoint_refresh"] = capture_goal
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    assert list(goals.values()) == headings
    assert all(key.startswith("observation-") for key in goals)
    assert client._observation_goal_id is client._observation_goal_heading is None


def _view_clearance():
    return observation.RouteClearanceReport(
        accepted=True, route_sha256="b" * 64, semantic_sha256="a" * 64,
        sample_interval_m=.05, sample_count=321, primitive_count=1, collision_count=0,
        minimum_clearance_m=1., minimum_clearance_point={"x": 0., "y": 0., "z": 2.},
        minimum_clearance_primitive="offline-fixture", segment_minimum_clearances_m=[1.],
    )


def test_model_rises_through_checked_control_then_restores_position(tmp_path, monkeypatch):
    executor, args, calls, commands, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "rise"), "accept"], can_rise=True)
    targets = []

    async def clearance(target):
        targets.append(target.down_m)
        return _view_clearance()

    args["client"].observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    assert targets == [-18., -18., -2.]  # Offer, actual move, restoration all checked.
    assert any(sp.down_m == -18. for _, sp in commands)
    assert commands[-1][1].down_m == -2.
    frame = calls[1]["observation_evidence_scope"]["frames"][0]
    assert frame["pose"]["position_world_enu_m"]["z"] == 18.
    change = calls[1]["view_change"]
    assert change["requested_rise_m"] == 16.
    assert change["clearance"]["accepted"] is True
    restored = output["observation_review"]["restoration"]
    assert restored["position_ned_m"] == [0., 0., -2.]
    assert restored["clearance"]["accepted"] is True
    assert args["client"]._observation_goal_setpoint is None


@pytest.mark.parametrize("when", ["offer", "move", "restore", "map"])
def test_rejected_view_path_never_grants_unchecked_motion(tmp_path, monkeypatch, when):
    executor, args, calls, commands, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "rise"), "accept"], can_rise=True)
    checks = []
    rejection = {"offer": 1, "move": 2, "restore": 3, "map": 1}[when]

    async def clearance(target):
        checks.append(target.down_m)
        if when == "map":
            return _view_clearance().model_copy(update={"semantic_sha256": "c" * 64})
        return None if when == "offer" or len(checks) == rejection else _view_clearance()

    args["client"].observation_clearance = clearance
    if when in {"offer", "map"}:
        output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
        assert not observation.observation_review_confirmed(output)
        assert all(c["viewpoint_id"] != "rise" for c in calls[0]["view_choices"])
    else:
        with pytest.raises(RuntimeError, match="VIEWPOINT_CONTROL_INVALID"):
            asyncio.run(executor._await_runtime_action_while_holding(**args))
    if when != "restore":
        assert all(sp.down_m == -2. for _, sp in commands)
    assert args["client"]._observation_goal_setpoint is None
    assert args["client"]._observation_heading_active is False


@pytest.mark.parametrize("fault", ["map", "clearance", "height", "position", "restoration"])
def test_vertical_review_requires_the_measured_and_cleared_motion(tmp_path, monkeypatch, fault):
    executor, args, _, _, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "rise"), "accept"], can_rise=True)

    async def clearance(_target):
        return _view_clearance()

    args["client"].observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    change = output["observation_review"]["rounds"][1]["request"]["view_change"]
    if fault == "map":
        change["clearance"]["semantic_sha256"] = "c" * 64
    elif fault == "clearance":
        change.pop("clearance")
    elif fault == "height":
        change["requested_rise_m"] = 8.
    elif fault == "position":
        change["position_ned_m"][2] = -2.
    else:
        output["observation_review"]["restoration"].pop("clearance")
    _rebind_reviews(output)
    assert not observation.observation_review_confirmed(output)


@pytest.mark.parametrize("heading", [0., 90., -135.])
def test_retreat_uses_original_heading_and_restores_in_stages(tmp_path, monkeypatch, heading):
    executor, args, calls, commands, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "rise"), ("reobserve", "retreat"), "accept"],
        can_back=True)
    args["client"].heading = heading
    args["setpoint"] = args["base"].Setpoint(0., 0., -2., heading)
    targets = []

    async def clearance(target):
        targets.append((target.north_m, target.east_m, target.down_m))
        # A low obstacle blocks the lower corridor; this is not permission
        # to cross a building footprint, which the map validator must exclude.
        if math.hypot(target.north_m, target.east_m) > 1. and target.down_m > -18.:
            return None
        return _view_clearance()

    args["client"].observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    assert all(c.get("back_m", 0.) <= 1. for c in calls[0]["view_choices"])
    assert any(c["viewpoint_id"] == "retreat" for c in calls[1]["view_choices"])
    moved = calls[2]["view_change"]
    assert moved["position_ned_m"] == pytest.approx([
        -32. * math.cos(math.radians(heading)), -32. * math.sin(math.radians(heading)), -18.])
    assert moved["requested_back_m"] == 32. and moved["clearance"]["accepted"]
    review = output["observation_review"]
    assert review["restoration_steps"][0]["position_ned_m"] == [0., 0., -18.]
    assert review["restoration"]["position_ned_m"] == [0., 0., -2.]
    assert targets[-2:] == [(0., 0., -18.), (0., 0., -2.)]
    assert all(sp.down_m == -18. for _, sp in commands
               if math.hypot(sp.north_m, sp.east_m) > 1.)
    for fault in ("missing", "extra", "clearance", "map", "position"):
        bad = deepcopy(output)
        steps = bad["observation_review"]["restoration_steps"]
        if fault == "missing":
            steps.clear()
        elif fault == "extra":
            steps.append(deepcopy(steps[0]))
        elif fault == "clearance":
            steps[0].pop("clearance")
        elif fault == "map":
            steps[0]["clearance"]["semantic_sha256"] = "c" * 64
        else:
            steps[0]["position_ned_m"][2] = -2.
        assert not observation.observation_review_confirmed(bad)


def test_retreat_after_turn_moves_away_from_current_view_and_restores(tmp_path, monkeypatch):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "right"), ("reobserve", "retreat"), "accept"],
        can_back=True)

    async def clearance(target):
        return _view_clearance()

    args["client"].observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    choice = next(v for v in calls[1]["view_choices"] if v["viewpoint_id"] == "retreat")
    assert choice["back_heading_ned_deg"] == pytest.approx(sources[1][1])
    assert 17. <= choice["back_heading_ned_deg"] <= 23.
    moved = calls[2]["view_change"]
    angle = math.radians(choice["back_heading_ned_deg"])
    assert moved["position_ned_m"] == pytest.approx([-32. * math.cos(angle),
                                                   -32. * math.sin(angle), -2.])
    assert moved["position_ned_m"][1] < -8.  # Old original-heading retreat had zero east motion.
    assert output["observation_review"]["restoration_steps"][0]["position_ned_m"] == [0., 0., -2.]


# 功能：转头后由模型选择横移，按当前镜头侧向移动、采新帧并恢复，而非把横移当转头。
# 输入：name、sign：左右候选及相对相机方向；其余为受控真实执行器测试环境。
# 输出：完整观察收据通过，实测位移垂直于镜头方向且不改高度。
@pytest.mark.parametrize('name,sign', [('shift-left', -1), ('shift-right', 1)])
def test_model_can_translate_beside_occlusion_after_turn(tmp_path, monkeypatch, name, sign):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, [('reobserve', 'right'), ('reobserve', name), 'accept'],
        can_back=True)

    async def clearance(target):
        return _view_clearance()

    args['client'].observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    choice = next(v for v in calls[1]['view_choices'] if v['viewpoint_id'] == name)
    heading = math.radians(sources[1][1])
    moved = calls[2]['view_change']
    assert moved['position_ned_m'] == pytest.approx(
        [-sign * 32. * math.sin(heading), sign * 32. * math.cos(heading), -2.], abs=1e-5)
    assert choice['back_m'] == 32.
    assert moved['requested_yaw_offset_deg'] == 20.
    assert sources[2][0] > sources[1][0]
    assert output['observation_review']['restoration_steps'][0]['position_ned_m'] == [0., 0., -2.]


# 功能：碰撞检查只许可右侧小位移时，候选不泄露左侧或更长的平移权限。
# 输入：tmp_path、monkeypatch：观察测试环境。
# 输出：模型只收到已通过净空的右移距离，原地观察仍可完成。
def test_side_candidates_preserve_each_direction_clearance(tmp_path, monkeypatch):
    executor, args, calls, _, _, _ = _fixture(tmp_path, monkeypatch, ['accept'], can_back=True)

    async def clearance(target):
        permitted = (abs(target.north_m) < .001 and 0 < target.east_m <= 2.01
                     and target.down_m == -2.)
        return _view_clearance() if permitted else None

    args['client'].observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    candidates = {v['viewpoint_id']: v for v in calls[0]['view_choices']}
    assert 'shift-left' not in candidates and 'retreat' not in candidates
    assert candidates['shift-right']['back_m'] == 2.


@pytest.mark.parametrize('direction,sign', [('shift-right', 1), ('shift-left', -1)])
def test_model_can_move_again_after_observing_a_translated_view(tmp_path, monkeypatch,
                                                              direction, sign):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch,
        [('reobserve', 'retreat'), ('reobserve', direction), 'accept'], can_back=True)
    client = args['client']
    probes = []

    async def clearance(target):
        probes.append((getattr(client, 'north', 0.), target.north_m, target.east_m))
        # The first corridor admits 8 m back; the next image may justify a
        # sideways move. Both motions must retain the original 32 m radius.
        if len(calls) == 0 and math.hypot(target.north_m, target.east_m) > 8.01:
            return None
        return _view_clearance()

    client.observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    first, second = (calls[i]['view_change'] for i in (1, 2))
    assert first['position_ned_m'] == pytest.approx([-8., 0., -2.])
    assert second['position_ned_m'] == pytest.approx([-8., sign * 16., -2.])
    assert second['requested_back_m'] == pytest.approx(math.hypot(8., 16.))
    assert all(c.get('back_m', 0.) <= 32. for c in calls[1]['view_choices'])
    assert any(a == -8. and b == pytest.approx(-8.) and c == pytest.approx(sign * 16.)
               for a, b, c in probes)
    assert sources[0][0] < sources[1][0] < sources[2][0]
    restored = output['observation_review']['restoration_steps']
    assert [r['position_ned_m'] for r in restored] == [[-8., 0., -2.], [0., 0., -2.]]
    # A direct diagonal must not replace the two admitted legs in the receipt.
    output['observation_review']['restoration_steps'] = restored[1:]
    assert not observation.observation_review_confirmed(output)


def test_second_translation_still_requires_clearance(tmp_path, monkeypatch):
    executor, args, calls, _, _, _ = _fixture(
        tmp_path, monkeypatch,
        [('reobserve', 'retreat'), ('reobserve', 'shift-right')], can_back=True)
    client = args['client']

    async def clearance(target):
        if len(calls) == 0 and math.hypot(target.north_m, target.east_m) > 8.01:
            return None
        # New obstruction after the first image: only the measured reverse
        # corridor remains clear. Never keep the previous translation authority.
        if len(calls) >= 1 and abs(target.east_m) > .001:
            return None
        return _view_clearance()

    client.observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert not observation.observation_review_confirmed(output)
    assert not {'shift-left', 'shift-right'} & {c['viewpoint_id'] for c in calls[1]['view_choices']}
    assert output['observation_review']['issue_code'] == 'OBSERVATION_VIEW_BUDGET_OR_CHOICE_INVALID'
    assert output['observation_review']['restoration_steps'][0]['position_ned_m'] == [0., 0., -2.]


@pytest.mark.parametrize("mount_yaw,expected", [(0., 30.), (90., -60.), (-90., 120.)])
def test_retreat_direction_includes_camera_mount(tmp_path, monkeypatch, mount_yaw, expected):
    _, _, record = _capture(tmp_path, monkeypatch)
    pose = observation.RuntimeRgbPoseBinding.model_validate(record.state["rgb_pose_binding"])
    pose.orientation_world_from_body = native_attitude_enu_flu(0., 0., 30.)
    half = math.radians(mount_yaw) / 2
    pose.optical_mount.orientation_body_from_sensor = type(pose.orientation_world_from_body)(
        w=math.cos(half), x=0., y=0., z=math.sin(half))
    assert observation.camera_heading(pose) == pytest.approx(expected)
    pose.optical_mount.orientation_body_from_sensor = type(pose.orientation_world_from_body)(
        w=math.sqrt(.5), x=0., y=math.sqrt(.5), z=0.)
    assert observation.camera_heading(pose) is None


@pytest.mark.parametrize("phase", ["move", "horizontal-return", "descent"])
def test_retreat_rechecks_every_motion_and_can_be_vetoed(tmp_path, monkeypatch, phase):
    executor, args, calls, commands, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "rise"), ("reobserve", "retreat"), "accept"],
        can_back=True)

    async def clearance(target):
        client = args["client"]
        if target.north_m != 0. and target.down_m == -2.:
            return None
        if (phase == "move" and len(calls) == 2 and target.north_m != 0.
                or phase == "horizontal-return" and getattr(client, "north", 0.) != 0.
                and target.north_m == 0.
                or phase == "descent" and len(calls) == 3 and target.down_m == -2.):
            return None
        return _view_clearance()

    args["client"].observation_clearance = clearance
    with pytest.raises(RuntimeError, match="VIEWPOINT_CONTROL_INVALID"):
        asyncio.run(executor._await_runtime_action_while_holding(**args))
    if phase == "move":
        assert all(sp.north_m == 0. for _, sp in commands)
    assert args["client"]._observation_goal_setpoint is None
    assert not args["client"]._observation_heading_active


@pytest.mark.parametrize("kind", ["rise", "retreat"])
@pytest.mark.parametrize("room", [(4., 8.), (1., 2.), (.5, .5)])
def test_view_limit_can_offer_a_smaller_checked_displacement(tmp_path, monkeypatch, kind, room):
    executor, args, calls, _, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", kind), "accept"], can_back=True)
    checked = []

    async def clearance(target):
        rise = -target.down_m - 2.
        back = math.hypot(target.north_m, target.east_m)
        checked.append((rise, back))
        return _view_clearance() if rise <= room[0] and back <= room[1] else None

    args["client"].observation_clearance = clearance
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    selected = next(c for c in calls[0]["view_choices"] if c["viewpoint_id"] == kind)
    assert selected.get("rise_m", 0.) == (room[0] if kind == "rise" else 0.)
    assert selected.get("back_m", 0.) == (room[1] if kind == "retreat" else 0.)
    assert (16., 0.) in checked and (8., 0.) in checked
    assert (0., 32.) in checked and (0., 16.) in checked


@pytest.mark.parametrize("kind", ["rise", "retreat", "right"])
@pytest.mark.parametrize("recovery_rejected", [False, True])
def test_unreached_view_recovers_without_claiming_observation(
    tmp_path, monkeypatch, kind, recovery_rejected,
):
    executor, args, calls, commands, sources, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", kind)], can_back=True)
    client = args["client"]
    original_sample = client.sample_position_velocity_ned
    failed = False

    async def sample(timeout):
        nonlocal failed
        position = await original_sample(timeout)
        displaced = (client.heading != 0. or position.down_m != -2.
                     or position.north_m != 0. or position.east_m != 0.)
        if displaced and not failed:
            failed = True
            raise TimeoutError("OBSERVATION_VIEWPOINT_NOT_REACHED")
        return position

    async def clearance(_target):
        if failed and recovery_rejected:
            return None
        return _view_clearance()

    async def heading(timeout):
        if failed and recovery_rejected and kind == "right":
            raise args["base"].ExternalSafetyAbort("offline recovery veto", world_paused=False)
        return client.heading

    client.sample_position_velocity_ned = sample
    client.observation_clearance = clearance
    client.sample_heading_deg = heading
    if recovery_rejected:
        with pytest.raises((RuntimeError, args["base"].ExternalSafetyAbort)):
            asyncio.run(executor._await_runtime_action_while_holding(**args))
    else:
        output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
        review = output["observation_review"]
        assert review["status"] == "unconfirmed"
        assert review["issue_code"] == "OBSERVATION_VIEWPOINT_NOT_REACHED"
        assert not observation.observation_review_confirmed(output)
        assert review["view_failure"]["requested_view"]["viewpoint_id"] == kind
        assert review["view_failure"]["recovery"]["position_ned_m"] == [0., 0., -2.]
        assert len(calls) == len(sources) == 1  # No failed move is a new observation.
        assert any(sp.north_m != 0. or sp.down_m != -2. or sp.yaw_deg != 0.
                   for _, sp in commands)
    assert not client._observation_heading_active
    assert client._observation_goal_setpoint is None


@pytest.mark.parametrize("first, second, expected", [
    ("left", "right", [0., -20., 20., 0.]),
    ("right", "left", [0., 20., -20., 0.]),
    ("left", "left", [0., -20., -40., 0.]),
])
def test_angle_changes_do_not_spend_a_view_on_an_already_reviewed_direction(
    tmp_path, monkeypatch, first, second, expected,
):
    kwargs, calls, sources, changes = _direct_review(
        tmp_path, monkeypatch, [("reobserve", first), ("reobserve", second), "accept"])
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    assert changes == expected
    assert len(sources) == 3 and observation.observation_review_confirmed(output)
    choices = calls[1]["view_choices"]
    assert all(c["relative_yaw_deg"] != 0. for c in choices if c["viewpoint_id"] != "hold")
    assert all(abs(c["relative_yaw_deg"]) <= 60. for c in choices)


@pytest.mark.parametrize(("field", "value"), [
    ("target_match", "uncertain"), ("target_match", "different"),
    ("target_match", "not-visible"), ("image_quality", "unclear"),
    ("objective_status", "insufficient"), ("objective_status", "uncertain"),
])
def test_accept_needs_target_quality_and_observation_purpose(tmp_path, monkeypatch, field, value):
    executor, args, calls, commands, sources, _ = _fixture(tmp_path, monkeypatch, ["accept"])
    port = observation.StructuredModelPort()
    original = port.call

    def incomplete(**kwargs):
        result = original(**kwargs)
        setattr(result.artifact, field, value)
        result.record.output_sha256 = sha256_json(result.artifact)
        return result

    port.call = incomplete
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == 2 and len(sources) == 1
    assert calls[1]["decision_constraint"] == "reobserve-or-unconfirmed"
    assert calls[0]["observation_evidence_scope"] == calls[1]["observation_evidence_scope"]
    assert all(sp.yaw_deg == 0. for _, sp in commands)
    assert output["observation_review"]["issue_code"] == "OBSERVATION_CRITERIA_UNCONFIRMED"
    assert output["observation_review"]["rounds"][0]["assessment"]["action"] == "accept"
    assert not observation.observation_review_confirmed(output)


def test_conflicting_acceptance_needs_new_bound_observation(tmp_path, monkeypatch):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, ["accept", "reobserve", "accept"])
    port = observation.StructuredModelPort()
    original = port.call

    def conflict(**kwargs):
        result = original(**kwargs)
        if len(calls) == 1:
            result.artifact.target_match = "uncertain"
            result.record.output_sha256 = sha256_json(result.artifact)
        return result

    port.call = conflict
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == 3 and len(sources) == 2
    assert calls[1]["decision_constraint"] == "reobserve-or-unconfirmed"
    assert calls[2]["previous_reviews"][0]["action"] == "reobserve"
    assert calls[1]["request_sha256"] != calls[0]["request_sha256"]
    assert observation.observation_review_confirmed(output)


@pytest.mark.parametrize("action", ["accept", "reobserve"])
def test_review_of_old_target_cannot_authorize_new_turn(tmp_path, monkeypatch, action):
    executor, args, _, commands, sources, _ = _fixture(tmp_path, monkeypatch, [action])
    port = observation.StructuredModelPort()
    original = port.call

    def old_target(**kwargs):
        result = original(**kwargs)
        result.artifact.target_node = "superseded-target"
        result.record.output_sha256 = sha256_json(result.artifact)
        return result

    port.call = old_target
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(sources) == 1 and all(sp.yaw_deg == 0. for _, sp in commands)
    assert output["observation_review"]["issue_code"] == "OBSERVATION_REVIEW_BINDING_INVALID"


@pytest.mark.parametrize("legacy_context", [False, True])
def test_current_target_reaches_final_review_and_receipt_binding(
    tmp_path, monkeypatch, legacy_context,
):
    from test_execution_receipts import _prepared_with_one_runtime_action

    executor, args, _, _, _, _ = _fixture(tmp_path, monkeypatch, ["accept"])
    step = args["step"]
    requirement = observation.ObservationRequirement.model_validate(step.parameters["observation"])
    step.target_node = "new-hall-exterior"
    step.parameters["observation"] = requirement.for_target(step.target_node).model_dump(
        mode="json")
    if legacy_context:
        for field in ("original_target_node", "target_label", "target_aliases"):
            step.parameters["observation"].pop(field)
    started = datetime.now(UTC)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    prepared = _prepared_with_one_runtime_action()
    prepared.runtime_actions.steps = [step]
    receipt = RuntimeActionExecutionReceipt(
        execution_contract_sha256=sha256_json(prepared.runtime_actions),
        step_sha256=sha256_json(step), step_id=step.step_id, task_id=step.task_id,
        action=step.action, adapter_id=step.adapter_id, runtime_executor=step.runtime_executor,
        status="accepted", attempts=1, started_at=started, completed_at=datetime.now(UTC),
        output=output, observed_success_evidence=step.required_success_evidence,
        deterministic_gates={"driver_confirmed": True},
    )
    path = tmp_path / "runtime-actions/receipts/action-001.receipt.json"
    path.parent.mkdir(parents=True)
    path.write_text(receipt.model_dump_json(), encoding="utf-8")
    receipts, _ = _load_runtime_action_receipts(prepared, tmp_path)
    scope, _ = completion_observation_evidence(
        receipts, dataset_root=tmp_path / "dataset", semantic_sha256="a" * 64,
        flight_id="flight-test", supports_image_input=True,
    )
    assert scope["issue_codes"] == []
    target = scope["frames"][0]["inflight_observation"]["requirement"]
    assert target["target_node"] == "new-hall-exterior"
    assert target["original_target_node"] == (None if legacy_context else "hall-exterior")
    if legacy_context:
        assert "target_label" not in step.parameters["observation"]
    receipt.output["observation_review"]["requirement"]["target_node"] = "hall-exterior"
    path.write_text(receipt.model_dump_json(), encoding="utf-8")
    with pytest.raises(PreparedMissionBindingError, match="observation_lifecycle_present"):
        _load_runtime_action_receipts(prepared, tmp_path)


def test_unstable_hover_cannot_supply_a_second_view(tmp_path, monkeypatch):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "hold"), "accept"])
    port = observation.StructuredModelPort()
    original = port.call

    def drift_after_first_image(**kwargs):
        result = original(**kwargs)
        args["client"].speed = 1.
        return result

    port.call = drift_after_first_image
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    args["step"].timeout_seconds = .8
    with pytest.raises(TimeoutError):
        asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == len(sources) == 1


def test_repeated_source_is_not_reviewed_as_a_fresh_view(tmp_path, monkeypatch):
    executor, args, calls, _, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "hold"), "accept"])
    original = executor._verified_simulation_onboard_rgb_capture
    first = []

    def replay(*a, **kwargs):
        if not first:
            first.append(original(*a, **kwargs))
        return deepcopy(first[0])

    monkeypatch.setattr(executor, "_verified_simulation_onboard_rgb_capture", replay)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == 1
    assert output["observation_review"]["issue_code"] == "OBSERVATION_NEW_SOURCE_FRAME_REQUIRED"
    assert not observation.observation_review_confirmed(output)


def test_slow_view_receipt_write_does_not_block_hold_or_user_amendment(tmp_path, monkeypatch):
    import threading

    executor, args, calls, commands, sources, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "hold"), "accept"])
    original = observation.publish_runtime_json
    entered, release, stop = threading.Event(), threading.Event(), threading.Event()
    interruption = executor.RuntimeInterruptDetected(
        SimpleNamespace(message_id="runtime-msg-offline"), tmp_path / "claimed.json",
        datetime.now(UTC),
    )
    args["runtime_interrupt_probe"] = lambda: interruption if stop.is_set() else None

    def blocked(path, payload):
        if path.name.endswith(".view.json"):
            entered.set()
            assert release.wait(2.)
        original(path, payload)

    monkeypatch.setattr(observation, "publish_runtime_json", blocked)

    async def run():
        task = asyncio.create_task(executor._await_runtime_action_while_holding(**args))
        assert await asyncio.to_thread(entered.wait, 1.5)
        previous_count = len(commands)
        await asyncio.sleep(.1)
        assert len(commands) > previous_count
        stop.set()
        with pytest.raises(executor.RuntimeInterruptDetected):
            await asyncio.wait_for(task, .5)
        count = len(commands)
        release.set()
        await asyncio.sleep(.1)
        assert len(commands) == count

    try:
        asyncio.run(run())
    finally:
        release.set()
    assert len(calls) == len(sources) == 1


@pytest.mark.parametrize("field", ["earlier_review", "measured_change", "source_order"])
def test_final_accept_cannot_hide_a_broken_observation_chain(tmp_path, monkeypatch, field):
    executor, args, _, _, _, _ = _fixture(
        tmp_path, monkeypatch, [("reobserve", "hold"), "accept"])
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    rounds = output["observation_review"]["rounds"]
    if field == "earlier_review":
        rounds[0]["record"]["input_sha256"] = "f" * 64
    else:
        request = rounds[1]["request"]
        if field == "measured_change":
            request["view_change"]["measured_heading_ned_deg"] = 90.
        else:
            request["observation_evidence_scope"]["frames"][0]["pose"][
                "rgb_sample_monotonic_seconds"] = request["view_change"][
                    "settled_at_monotonic_seconds"]
        # Keep the call envelope consistent so this exercises measured facts,
        # not just a generic content-hash failure.
        request.pop("request_sha256")
        request["request_sha256"] = sha256_json(request)
        rounds[1]["assessment"]["request_sha256"] = request["request_sha256"]
        rounds[1]["record"]["input_sha256"] = sha256_json(request)
        rounds[1]["record"]["output_sha256"] = sha256_json(rounds[1]["assessment"])
    assert not observation.observation_review_confirmed(output)


def test_view_turn_wraps_heading_without_long_rotation(tmp_path, monkeypatch):
    executor, args, _, commands, sources, _ = _fixture(
        tmp_path, monkeypatch, ["reobserve", "accept"])
    args["setpoint"] = args["base"].Setpoint(0., 0., -2., 179.)
    args["client"].heading = 179.
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output)
    assert abs((sources[1][1] - 199. + 180.) % 360. - 180.) <= 3.
    for (_, before), (_, after) in zip(commands, commands[1:], strict=False):
        assert abs((after.yaw_deg - before.yaw_deg + 180.) % 360. - 180.) <= 1.001


@pytest.mark.parametrize("can_turn", [False, True])
def test_reobservation_budget_cannot_pass_uncertain_goal(tmp_path, monkeypatch, can_turn):
    executor, args, calls, commands, sources, _ = _fixture(
        tmp_path, monkeypatch, ["reobserve"], can_turn=can_turn)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == (3 if can_turn else 1)
    assert output["confirmed"] is True  # Actual camera acquisition remains a fact.
    assert not observation.observation_review_confirmed(output)
    assert output["observation_review"]["status"] == "unconfirmed"
    if not can_turn:
        assert len(sources) == 1 and all(sp.yaw_deg == 0. for _, sp in commands)
    with pytest.raises(PreparedMissionBindingError, match="GOAL_UNCONFIRMED"):
        _validate_completion_observations(CompletionAssessment(accepted=True), {
            "observation_evidence_scope": {"issue_codes": ["INFLIGHT_OBSERVATION_UNCONFIRMED"]},
        })


def test_safety_veto_cancels_turn_without_second_capture(tmp_path, monkeypatch):
    executor, args, calls, _, sources, closes = _fixture(
        tmp_path, monkeypatch, ["reobserve", "accept"], safety_rejects=True)
    with pytest.raises(args["base"].ExternalSafetyAbort):
        asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(calls) == len(sources) == 1 and closes == [True]
    assert not args["client"]._observation_heading_active


@pytest.mark.parametrize("decision", ["accept", "reobserve"])
def test_user_amendment_retires_observation_before_adoption(tmp_path, monkeypatch, decision):
    executor, args, calls, commands, sources, closes = _fixture(
        tmp_path, monkeypatch, [decision])
    interruption = executor.RuntimeInterruptDetected(
        SimpleNamespace(message_id="runtime-msg-offline"), tmp_path / "claimed.json",
        datetime.now(UTC),
    )
    args["runtime_interrupt_probe"] = lambda: interruption if calls else None
    with pytest.raises(executor.RuntimeInterruptDetected):
        asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert len(sources) == 1 and closes == [True]
    assert all(sp.yaw_deg == 0. for _, sp in commands)
    assert not args["client"]._observation_heading_active


@pytest.mark.parametrize("timeout", [False, True])
def test_late_model_after_cancellation_cannot_turn_or_complete(tmp_path, monkeypatch, timeout):
    import threading

    executor, args, calls, commands, sources, closes = _fixture(
        tmp_path, monkeypatch, ["accept"])
    port = observation.StructuredModelPort()
    real_call = port.call
    entered, release = threading.Event(), threading.Event()

    def delayed(**kwargs):
        entered.set()
        assert release.wait(2.)
        return real_call(**kwargs)

    port.call = delayed
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    if timeout:
        args["step"].timeout_seconds = .7

    async def run():
        task = asyncio.create_task(executor._await_runtime_action_while_holding(**args))
        assert await asyncio.to_thread(entered.wait, 1.)
        if not timeout:
            task.cancel()
        with pytest.raises(TimeoutError if timeout else asyncio.CancelledError):
            await task
        count = len(commands)
        release.set()
        await asyncio.sleep(.1)
        assert len(commands) == count

    try:
        asyncio.run(run())
    finally:
        release.set()
    assert closes == [True] and len(sources) == 1
    assert all(sp.yaw_deg == 0. for _, sp in commands)
    assert not args["client"]._observation_heading_active


def test_review_binding_rejects_wrong_input_hash(tmp_path, monkeypatch):
    executor, args, _, commands, _, _ = _fixture(tmp_path, monkeypatch, ["accept"])
    port = observation.StructuredModelPort()
    original = port.call

    def corrupt(**kwargs):
        result = original(**kwargs)
        result.record.input_sha256 = "f" * 64
        return result

    port.call = corrupt
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert not observation.observation_review_confirmed(output)
    assert output["observation_review"]["issue_code"] == "OBSERVATION_REVIEW_BINDING_INVALID"
    assert all(sp.yaw_deg == 0. for _, sp in commands)


def _direct_review(tmp_path, monkeypatch, verdicts, *, map_context=None):
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, verdicts, map_context=map_context)
    changes = []

    async def capture():
        return executor._verified_simulation_onboard_rgb_capture(
            args["step"].parameters, minimum_sample_monotonic_seconds=time.monotonic())

    async def change(offset):
        changes.append(offset)
        args["client"].heading = offset
        return dict(requested_yaw_offset_deg=offset, origin_heading_ned_deg=0.,
                    target_heading_ned_deg=offset, measured_heading_ned_deg=offset,
                    position_ned_m=[0., 0., -2.], position_error_m=0., speed_mps=0.,
                    stable_duration_seconds=.4, settled_at_monotonic_seconds=time.monotonic())

    kwargs = dict(step=args["step"], capture=capture, change_view=change, provider="offline",
                  run_dir=tmp_path, dataset_root=tmp_path / "dataset",
                  semantic_sha256="a" * 64, flight_id="flight-test")
    return kwargs, calls, sources, changes


def _rebind_reviews(output):
    previous = []
    for item in output["observation_review"]["rounds"]:
        request = item["request"]
        request["previous_reviews"] = deepcopy(previous)
        request.pop("request_sha256")
        request["request_sha256"] = sha256_json(request)
        item["assessment"]["request_sha256"] = request["request_sha256"]
        item["record"]["input_sha256"] = sha256_json(request)
        item["record"]["output_sha256"] = sha256_json(item["assessment"])
        previous.append(deepcopy(item["assessment"]))


def _approach_review(tmp_path, monkeypatch, *, compare=False):
    from PIL import Image
    from test_camera import _approach_record

    kwargs, calls, sources, changes = _direct_review(
        tmp_path, monkeypatch, [("reobserve", "left"), ("reobserve", "right"), "accept"]
        if compare else [("reobserve", "left"), "accept"])
    original = kwargs["capture"]
    context = []

    async def capture():
        output = await original()
        if compare and len(sources) == 2:
            image = io.BytesIO()
            Image.new("RGB", (8, 8), (167, 89, 61)).save(image, format="PNG")
            pixels = image.getvalue()
            current = output["capture_record"]
            current["rgb_sha256"] = output["frame_sha256"] = hashlib.sha256(pixels).hexdigest()
            current["rgb_relative_path"] = f"rgb/{current['rgb_sha256']}.png"
            (tmp_path / "dataset" / current["rgb_relative_path"]).write_bytes(pixels)
            current.pop("record_sha256")
            current["record_sha256"] = output["record_sha256"] = sha256_json(current)
        if not context:
            context.extend(_approach_record(output["capture_record"], age=age, height=height)
                           for age, height in ((20., 14.), (10., 8.)))
            for i, r in enumerate(context):
                image = io.BytesIO()
                Image.new("RGB", (8, 8), (40 + i * 40, 80, 120)).save(image, format="PNG")
                pixels = image.getvalue()
                value = r.model_dump(mode="json")
                value["rgb_sha256"] = hashlib.sha256(pixels).hexdigest()
                value["rgb_relative_path"] = f"rgb/{value['rgb_sha256']}.png"
                value.pop("record_sha256")
                value["record_sha256"] = sha256_json(value)
                context[i] = observation.RuntimeMultimodalDatasetRecord.model_validate(value)
                (tmp_path / "dataset" / value["rgb_relative_path"]).write_bytes(pixels)
            with (tmp_path / "dataset/records.jsonl").open("a", encoding="utf-8") as stream:
                for r in context:
                    stream.write(r.model_dump_json() + "\n")
                stream.write('{"incomplete":')
        return output

    kwargs["capture"] = capture
    port = observation.StructuredModelPort()
    call = port.call
    media = []

    def review(**args):
        media.append(deepcopy(args["multimodal"]))
        return call(**args)

    port.call = review
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    started = datetime.now(UTC)
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    step = kwargs["step"]
    receipt = RuntimeActionExecutionReceipt(
        execution_contract_sha256="a" * 64, step_sha256=sha256_json(step),
        step_id=step.step_id, task_id=step.task_id, action=step.action, adapter_id=step.adapter_id,
        runtime_executor=step.runtime_executor, status="accepted", attempts=1,
        started_at=started, completed_at=datetime.now(UTC), output=output,
        observed_success_evidence=step.required_success_evidence,
        deterministic_gates={"driver_confirmed": True},
    )
    return receipt, calls, media, context


def test_third_view_compares_last_exposure_and_preserves_its_binding(tmp_path, monkeypatch):
    receipt, calls, media, _ = _approach_review(tmp_path, monkeypatch, compare=True)
    assert observation.observation_review_confirmed(receipt.output)
    previous = calls[2]["observation_evidence_scope"]["previous_view"]
    assert not previous["current_state_evidence"] and previous["age_seconds"] > 0
    assert len(media[2]) == 3
    assert media[2][previous["image_index"]] == media[1][0]
    scope, images = completion_observation_evidence(
        [receipt], dataset_root=tmp_path / "dataset", semantic_sha256="a" * 64,
        flight_id="flight-test", supports_image_input=True,
    )
    assert not scope["issue_codes"]
    assert images[scope["frames"][0]["previous_view"]["image_index"]] == media[1][0]
    rounds = receipt.output["observation_review"]["rounds"]
    rounds[2]["request"]["observation_evidence_scope"]["previous_view"]["image_index"] = 0
    _rebind_reviews(receipt.output)
    assert not observation.observation_review_confirmed(receipt.output)


def test_same_flight_approach_pixels_survive_turn_and_completion(tmp_path, monkeypatch):
    receipt, calls, media, records = _approach_review(tmp_path, monkeypatch)
    assert observation.observation_review_confirmed(receipt.output)
    assert len(calls) == len(media) == 2
    for request, images in zip(calls, media, strict=True):
        scope = request["observation_evidence_scope"]
        assert len(scope["frames"]) == 1 and len(scope["approach_frames"]) == 2
        assert len(images) == 3
        assert [f["record_sha256"] for f in scope["approach_frames"]] == [
            r.record_sha256 for r in records]
        for f in scope["approach_frames"]:
            assert f["current_state_evidence"] is False and f["age_seconds"] > 0.
            assert images[f["image_index"]]["sha256"] == f["image_sha256"]
    assert calls[1]["observation_evidence_scope"]["approach_frames"][0]["age_seconds"] > (
        calls[0]["observation_evidence_scope"]["approach_frames"][0]["age_seconds"])
    scope, final_media = completion_observation_evidence(
        [receipt], dataset_root=tmp_path / "dataset", semantic_sha256="a" * 64,
        flight_id="flight-test", supports_image_input=True,
    )
    assert not scope["issue_codes"] and scope["unreviewed_action_count"] == 0
    assert len(scope["frames"][0]["approach_frames"]) == 2
    assert len(final_media) == 3
    summary = CompletionObservationSummary(
        capture_action_count=scope["capture_action_count"],
        supplied_capture_count=len(scope["frames"]),
        image_count=scope["image_count"], issue_codes=scope["issue_codes"],
    )
    assert summary.image_count == 3 and summary.supplied_capture_count == 1
    for f in scope["frames"][0]["approach_frames"]:
        assert final_media[f["image_index"]]["sha256"] == f["image_sha256"]
        assert final_media[f["image_index"]]["content_bytes"] == media[0][f["image_index"]][
            "content_bytes"]


def test_unanswered_first_review_preserves_pixels_without_acceptance(tmp_path, monkeypatch):
    receipt, *_ = _approach_review(tmp_path, monkeypatch)
    receipt.output["observation_review"].update(status="unconfirmed", rounds=[])
    scope, images = completion_observation_evidence(
        [receipt], dataset_root=tmp_path / "dataset", semantic_sha256="a" * 64,
        flight_id="flight-test", supports_image_input=True,
    )
    assert scope["issue_codes"] == ["INFLIGHT_OBSERVATION_UNCONFIRMED"]
    assert len(images) == 3
    assert not observation.observation_review_confirmed(receipt.output)


def test_completion_cannot_drop_a_corrupted_approach_image(tmp_path, monkeypatch):
    receipt, _, _, records = _approach_review(tmp_path, monkeypatch)
    (tmp_path / "dataset" / records[0].rgb_relative_path).write_bytes(b"corrupted context")
    scope, media = completion_observation_evidence(
        [receipt], dataset_root=tmp_path / "dataset", semantic_sha256="a" * 64,
        flight_id="flight-test", supports_image_input=True,
    )
    assert media == [] and scope["unreviewed_action_count"] == 1
    assert "COMPLETION_CAPTURE_EVIDENCE_UNAVAILABLE" in scope["issue_codes"]


@pytest.mark.parametrize("fault", ["flight", "map", "mount", "future", "old", "hash",
                                    "duplicate", "too-many", "scope", "age", "current"])
def test_approach_context_cannot_escape_its_source_binding(tmp_path, monkeypatch, fault):
    receipt, _, _, _ = _approach_review(tmp_path, monkeypatch)
    output = receipt.output
    review = output["observation_review"]
    value = review["approach_records"][0]
    pose = value["state"]["rgb_pose_binding"]
    if fault == "flight":
        value["flight_id"] = "another-flight"
    elif fault == "map":
        value["map_sha256"] = "b" * 64
    elif fault == "mount":
        pose["optical_mount"]["translation_body_m"]["x"] += 1.
    elif fault in {"future", "old"}:
        delta = 40. if fault == "future" else -40.
        value["recorded_at_unix_ms"] += int(delta * 1000)
        value["recorded_at_monotonic_seconds"] += delta
        value["rgb_sample_monotonic_seconds"] += delta
        value["sensor_snapshot"]["captured_at_monotonic_seconds"] += delta
        pose["rgb_sample_monotonic_seconds"] += delta
        pose["source_unix_ms"] += int(delta * 1000)
    elif fault == "hash":
        value["record_sha256"] = "c" * 64
    elif fault == "duplicate":
        review["approach_records"][1] = deepcopy(value)
    elif fault == "too-many":
        review["approach_records"].append(deepcopy(value))
    else:
        frame = review["rounds"][1]["request"]["observation_evidence_scope"]["approach_frames"][0]
        field = {"scope": "image_index", "age": "age_seconds",
                 "current": "current_state_evidence"}[fault]
        frame[field] = 0 if fault == "scope" else 1
    if fault in {"flight", "map", "mount", "future", "old"}:
        value.pop("record_sha256")
        value["record_sha256"] = sha256_json(value)
    _rebind_reviews(output)
    assert not observation.observation_review_confirmed(output)


def test_other_model_role_cannot_authorize_an_observation_turn(tmp_path, monkeypatch):
    kwargs, calls, sources, changes = _direct_review(tmp_path, monkeypatch, ["reobserve", "accept"])
    port = observation.StructuredModelPort()
    original = port.call

    def wrong_role(**args):
        result = original(**args)
        result.record.role = "completion_verifier"
        return result

    port.call = wrong_role
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    assert output["observation_review"]["status"] == "unconfirmed"
    assert len(calls) == len(sources) == 1 and all(offset == 0 for offset in changes)


def test_observation_target_must_match_its_action_before_capture(tmp_path, monkeypatch):
    kwargs, calls, sources, _ = _direct_review(tmp_path, monkeypatch, ["accept"])
    kwargs["step"].parameters["observation"]["target_node"] = "another-building"
    with pytest.raises(ValueError, match="TARGET"):
        asyncio.run(observation.observe_camera_action(**kwargs))
    assert calls == sources == []


def test_view_receipt_must_match_the_selected_offset_before_resampling(tmp_path, monkeypatch):
    kwargs, _, sources, _ = _direct_review(tmp_path, monkeypatch, ["reobserve", "accept"])
    original = kwargs["change_view"]

    async def wrong_view(offset):
        return await original(40. if offset else 0.)

    kwargs["change_view"] = wrong_view
    with pytest.raises(RuntimeError, match="VIEWPOINT"):
        asyncio.run(observation.observe_camera_action(**kwargs))
    assert len(sources) == 1


@pytest.mark.parametrize("recover", [True, False])
def test_settled_angle_requires_a_matching_exposure(tmp_path, monkeypatch, recover):
    kwargs, calls, sources, _ = _direct_review(tmp_path, monkeypatch, ["reobserve", "accept"])
    original = kwargs["capture"]

    async def drifting():
        output = await original()
        if len(sources) == 2 or (len(sources) > 2 and not recover):
            record = output["capture_record"]
            record["state"]["rgb_pose_binding"]["orientation_world_from_body"] = (
                native_attitude_enu_flu(0., 0., sources[-1][1] + 3.12).model_dump(mode="json"))
            record.pop("record_sha256")
            record["record_sha256"] = sha256_json(record)
            output["record_sha256"] = record["record_sha256"]
        return output

    kwargs["capture"] = drifting
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    if recover:
        assert len(sources) == 3 and len(calls) == 2
        assert observation.observation_review_confirmed(output)
    else:
        assert len(sources) == 8 and len(calls) == 1
        assert output["observation_review"]["issue_code"] == "OBSERVATION_VIEW_POSE_MISMATCH"


def test_new_timestamp_cannot_hide_an_image_facing_the_old_direction(tmp_path, monkeypatch):
    kwargs, calls, sources, _ = _direct_review(tmp_path, monkeypatch, ["reobserve", "accept"])
    original = kwargs["capture"]

    async def wrong_pose():
        output = await original()
        record = output["capture_record"]
        record["state"]["rgb_pose_binding"]["orientation_world_from_body"] = (
            native_attitude_enu_flu(0., 0., 0.).model_dump(mode="json"))
        record.pop("record_sha256")
        record["record_sha256"] = sha256_json(record)
        output["record_sha256"] = record["record_sha256"]
        return output

    kwargs["capture"] = wrong_pose
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    assert output["observation_review"]["status"] == "unconfirmed"
    assert len(calls) == 1 and len(sources) == 2


@pytest.mark.parametrize("field", ["pose", "flight_id", "semantic_map_sha256"])
def test_final_image_metadata_must_match_the_capture_record(tmp_path, monkeypatch, field):
    kwargs, _, _, _ = _direct_review(tmp_path, monkeypatch, ["accept"])
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    frame = output["observation_review"]["rounds"][0]["request"][
        "observation_evidence_scope"]["frames"][0]
    if field == "pose":
        frame["pose"]["position_world_enu_m"]["x"] += 500.
    else:
        frame[field] = "other-flight" if field == "flight_id" else "f" * 64
    _rebind_reviews(output)
    assert not observation.observation_review_confirmed(output)


def test_final_review_respects_the_prepared_view_budget(tmp_path, monkeypatch):
    kwargs, _, _, _ = _direct_review(tmp_path, monkeypatch, [("reobserve", "hold"), "accept"])
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    review = output["observation_review"]
    review["requirement"]["maximum_views"] = 1
    for item in review["rounds"]:
        item["request"]["requirement"]["maximum_views"] = 1
    _rebind_reviews(output)
    assert not observation.observation_review_confirmed(output)


@pytest.mark.parametrize("fault", ["missing", "wrong-origin"])
def test_final_review_requires_a_bound_heading_restoration(tmp_path, monkeypatch, fault):
    kwargs, _, _, _ = _direct_review(tmp_path, monkeypatch, ["reobserve", "accept"])
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    if fault == "missing":
        output["observation_review"]["restoration"] = None
    else:
        restoration = output["observation_review"]["restoration"]
        for key in ("origin_heading_ned_deg", "target_heading_ned_deg", "measured_heading_ned_deg"):
            restoration[key] += 30.
    assert not observation.observation_review_confirmed(output)


def test_malformed_review_is_unconfirmed_without_crashing_completion(tmp_path, monkeypatch):
    from test_camera import _observation_input, _observation_receipt

    receipt = _observation_receipt(tmp_path, monkeypatch)
    receipt.output["observation_review"] = {"status": "verified", "rounds": None}
    scope, _ = _observation_input(tmp_path, [receipt])
    assert "INFLIGHT_OBSERVATION_UNCONFIRMED" in scope["issue_codes"]


def test_initial_view_waits_for_a_stable_aircraft(tmp_path, monkeypatch):
    executor, args, calls, _, sources, _ = _fixture(tmp_path, monkeypatch, ["accept"])
    args["client"].speed = 1.
    args["step"].timeout_seconds = .15
    with pytest.raises(TimeoutError):
        asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert calls == sources == []


def test_amendment_after_refresh_cancels_observation_immediately(tmp_path, monkeypatch):
    executor, args, _, _, _, _ = _fixture(tmp_path, monkeypatch, ["accept"])
    interruption = executor.RuntimeInterruptDetected(
        SimpleNamespace(message_id="runtime-msg-offline"), tmp_path / "claimed.json",
        datetime.now(UTC))
    probes, effects = [], []

    def probe():
        probes.append(True)
        return interruption if len(probes) == 3 else None

    async def delayed(**kwargs):
        await asyncio.sleep(.15)
        effects.append("old-observation-continued")
        return {"confirmed": True}

    args["runtime_interrupt_probe"] = probe
    monkeypatch.setattr(executor, "_invoke_runtime_action_driver", delayed)
    with pytest.raises(executor.RuntimeInterruptDetected):
        asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert effects == []


def _mapped_subject(tmp_path, *, shared_name=False):
    from test_domain_actions import _map

    from dronedream_agent_core.assets import load_map_catalog

    graph = _map()
    graph.named_entities.update(hall="pickup", library="pickup")
    semantic = tmp_path / "semantic.json"
    semantic.write_text(json.dumps({
        "schema_version": "dronedream.map-semantic.v1", "coordinate_frame": "ENU",
        "scene_id": "campus", "fidelity": {"building_visuals": "city-footprint-extrusions",
            "interior_geometry": False, "tree_obstacles": "observed-footprint-static-prisms",
            "route_policy": "ground-traversability-no-roof-or-canopy-overflight"},
        "entities": [
            {"entity_id": identifier, "aliases": ["shared" if shared_name else identifier],
             "position_m": {"x": x, "y": 4., "z": 6.}, "semantic": "building"}
            for identifier, x in (("hall", 8.), ("library", 12.))
        ],
    }), encoding="utf-8")
    catalog = load_map_catalog(semantic, qualified_graph=graph)
    requirement = observation.ObservationRequirement(
        objective="去大礼堂外面看看", target_node="pickup")
    return requirement, graph, catalog, semantic


@pytest.mark.parametrize("target", [(8., -4.), (.1, -20.)])
def test_model_can_face_a_target_behind_the_arrival_heading(tmp_path, monkeypatch, target):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    context = requirement.for_target('pickup', graph, catalog=catalog, entity='hall',
                                     semantic_path=semantic).map_context
    context.semantic_sha256 = 'a' * 64
    context.subject.position_m.x, context.subject.position_m.y = target
    executor, args, calls, commands, sources, _ = _fixture(
        tmp_path, monkeypatch, [('reobserve', 'target'), 'accept'],
        map_context=context, can_back=True)
    args['step'].parameters['observation']['maximum_yaw_offset_deg'] = 180.
    args['step'].timeout_seconds = 60.
    output, interruption = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert interruption is None
    choice = next(c for c in calls[0]['view_choices'] if c['viewpoint_id'] == 'target')
    assert 90. < choice['relative_yaw_deg'] < 180.
    assert sources[1][0] > sources[0][0]
    second = calls[1]['observation_evidence_scope']['frames'][0]['map_target_geometry']
    assert abs(second['bearing_left_deg']) < 3.
    assert observation.observation_review_confirmed(output)
    assert output['observation_review']['restoration']['requested_yaw_offset_deg'] == 0.
    assert all(abs((b.yaw_deg-a.yaw_deg+180.) % 360.-180.) <= 1.001
               for (_, a), (_, b) in zip(commands, commands[1:], strict=False))


def test_reobservation_does_not_offer_yaw_jitter_as_a_new_angle():
    seen = {observation.view_key(0., 0., None, -93.43),
            observation.view_key(0., 0., None, 179.)}
    assert observation._seen_view(seen, 0., 0., None, -92.15)
    assert observation._seen_view(seen, 0., 0., None, -178.)
    assert not observation._seen_view(seen, 0., 0., None, -73.43)
    assert not observation._seen_view(seen, 2., 0., None, -93.43)
    assert not observation._seen_view(seen, 0., 4., -93., -93.43)


def test_map_context_keeps_subject_distinct_from_the_approach_and_freezes_inputs(tmp_path):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    bound = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                   semantic_path=semantic)
    assert bound.map_context.subject.position_m.x == 8.
    assert bound.map_context.navigation_position_m.x == 2.
    assert bound.map_context.fidelity["building_visuals"] == "city-footprint-extrusions"
    assert bound.map_context.fidelity["interior_geometry"] is False
    assert bound.map_context.fidelity["tree_obstacles"] == "observed-footprint-static-prisms"
    assert bound.map_context.fidelity["route_policy"] == (
        "ground-traversability-no-roof-or-canopy-overflight")
    catalog.entities[0].position_m.x = 999.
    graph.nodes[-1].position_m.x = 999.
    assert bound.map_context.subject.position_m.x == 8.
    assert bound.map_context.navigation_position_m.x == 2.
    assert "map_context" not in requirement.model_dump(mode="json")


def test_map_context_uses_pinned_semantic_bytes_not_mutated_catalog_values(tmp_path):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    catalog.entities[0].position_m.x = 999.
    bound = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                   semantic_path=semantic)
    assert bound.map_context.subject.position_m.x == 8.


@pytest.mark.parametrize("fault", ["map-hash", "approach"])
def test_map_context_rejects_mismatched_source_or_approach(tmp_path, fault):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    if fault == "map-hash":
        catalog.semantic_sha256 = "f" * 64
    with pytest.raises(ValueError, match="OBSERVATION_MAP_"):
        requirement.for_target("office" if fault == "approach" else "pickup", graph,
                               catalog=catalog, entity="hall", semantic_path=semantic)


def test_shared_approach_does_not_disambiguate_visual_subjects(tmp_path):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path, shared_name=True)
    bound = requirement.for_target("pickup", graph, catalog=catalog, entity="shared",
                                   semantic_path=semantic)
    assert bound.map_context is None


def test_explicit_subject_id_takes_precedence_over_another_objects_alias(tmp_path):
    from dronedream_agent_core.assets import load_map_catalog

    requirement, graph, _, semantic = _mapped_subject(tmp_path)
    content = json.loads(semantic.read_text(encoding="utf-8"))
    content["entities"][1]["aliases"] = ["hall"]
    semantic.write_text(json.dumps(content), encoding="utf-8")
    catalog = load_map_catalog(semantic, qualified_graph=graph)
    bound = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                   semantic_path=semantic)
    assert bound.map_context.subject.entity_id == "hall"


def test_target_refresh_drops_stale_map_context_and_can_bind_a_new_subject(tmp_path):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    first = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                   semantic_path=semantic)
    assert first.for_target("office", graph).map_context is None
    changed = first.for_target("pickup", graph, catalog=catalog, entity="library",
                               semantic_path=semantic)
    assert changed.map_context.subject.entity_id == "library"
    assert first.map_context.subject.entity_id == "hall"


def test_observation_rejects_map_context_from_another_map_before_model_call(tmp_path, monkeypatch):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    context = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                     semantic_path=semantic).map_context
    kwargs, calls, sources, _ = _direct_review(
        tmp_path, monkeypatch, ["accept"], map_context=context)
    with pytest.raises(ValueError, match="OBSERVATION_MAP_HASH_MISMATCH"):
        asyncio.run(observation.observe_camera_action(**kwargs))
    assert calls == sources == []


def test_map_context_reaches_the_model_and_remains_bound_to_the_final_image(tmp_path, monkeypatch):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    context = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                     semantic_path=semantic).map_context
    context.semantic_sha256 = "a" * 64  # Synthetic capture map, never a real-flight qualification.
    kwargs, calls, _, _ = _direct_review(tmp_path, monkeypatch, ["accept"], map_context=context)
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    assert calls[0]["requirement"]["map_context"]["subject"]["entity_id"] == "hall"
    assert observation.observation_review_confirmed(output)
    review = output["observation_review"]
    review["requirement"]["map_context"]["semantic_sha256"] = "f" * 64
    for item in review["rounds"]:
        item["request"]["requirement"] = deepcopy(review["requirement"])
    _rebind_reviews(output)
    assert not observation.observation_review_confirmed(output)


def test_camera_target_direction_updates_after_turn_and_matches_completion(tmp_path, monkeypatch):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    context = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                     semantic_path=semantic).map_context
    context.semantic_sha256 = "a" * 64
    kwargs, calls, _, _ = _direct_review(
        tmp_path, monkeypatch, [("reobserve", "left"), "accept"], map_context=context)
    started = datetime.now(UTC)
    output = asyncio.run(observation.observe_camera_action(**kwargs))
    geometry = [c["observation_evidence_scope"]["frames"][0]["map_target_geometry"] for c in calls]
    assert geometry[0] != geometry[1]
    # Left body yaw changes the camera bearing. Its nonzero mounting offset also
    # moves the optical origin along a small arc, adding real parallax.
    difference = (
        geometry[1]["bearing_left_deg"] - geometry[0]["bearing_left_deg"] + 180) % 360 - 180
    assert difference == pytest.approx(-20., abs=1.)
    assert observation.observation_review_confirmed(output)

    step = kwargs["step"]
    receipt = RuntimeActionExecutionReceipt(
        execution_contract_sha256="f" * 64, step_sha256=sha256_json(step),
        step_id=step.step_id, task_id=step.task_id, action=step.action, adapter_id=step.adapter_id,
        runtime_executor=step.runtime_executor, status="accepted", attempts=1,
        started_at=started, completed_at=datetime.now(UTC), output=output,
        observed_success_evidence=step.required_success_evidence,
        deterministic_gates={"driver_confirmed": True},
    )
    scope, _ = completion_observation_evidence(
        [receipt], dataset_root=tmp_path / "dataset", semantic_sha256="a" * 64,
        flight_id="flight-test", supports_image_input=True)
    assert scope["issue_codes"] == []
    assert scope["frames"][0]["map_target_geometry"] == geometry[-1]

    changed = deepcopy(output)
    request = changed["observation_review"]["rounds"][0]["request"]
    frame = request["observation_evidence_scope"]["frames"][0]
    frame["map_target_geometry"]["reference_position_m"]["x"] += 1.
    _rebind_reviews(changed)
    assert not observation.observation_review_confirmed(changed)

    # Historical reviews still bind the original pose; do not rewrite their receipts.
    for item in output["observation_review"]["rounds"]:
        item["request"]["observation_evidence_scope"]["frames"][0].pop("map_target_geometry")
    _rebind_reviews(output)
    assert observation.observation_review_confirmed(output)


@pytest.mark.parametrize("false_accept", [False, True])
def test_planar_landmark_guides_camera_without_moving_outdoor_waypoint(
    tmp_path, monkeypatch, false_accept
):
    from dronedream_agent_core.assets import load_map_catalog

    requirement, graph, _, path = _mapped_subject(tmp_path)
    data = json.loads(path.read_bytes())
    data["entities"][0].update(semantic="outdoor", source_feature="facade")
    data["roads"] = {"facility_anchors": {"facade": [8., -4.]}}
    data["entities"].append(dict(entity_id="facade", semantic="landmark", name="Building",
                                 position_m=[8., -4.],
                                 source_pointer="/roads/facility_anchors/facade"))
    path.write_text(json.dumps(data), encoding="utf-8")
    catalog = load_map_catalog(path, qualified_graph=graph)
    context = requirement.for_target("pickup", graph, catalog=catalog, entity="hall",
                                     semantic_path=path).map_context
    assert context.navigation_position_m.x == 2.
    assert context.subject.position_m.y == 4.
    assert context.landmark.north_m == -4.
    assert requirement.for_target("pickup", graph, catalog=catalog, entity="library",
                                  semantic_path=path).map_context.landmark is None
    context.semantic_sha256 = "a" * 64
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, ["accept"] if false_accept else [("reobserve", "target"), "accept"],
        map_context=context, can_back=True)
    args["step"].parameters["observation"]["maximum_yaw_offset_deg"] = 180.
    args["step"].timeout_seconds = 60.
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert calls[0]["observation_evidence_scope"]["mapped_subject_behind_camera"] is True
    if false_accept:
        review = output["observation_review"]
        assert review["issue_code"] == "OBSERVATION_LANDMARK_BEHIND_CAMERA"
        review.update(status="verified", issue_code="")
        assert not observation.observation_review_confirmed(output)
        return
    assert "mapped_subject_behind_camera" not in calls[1]["observation_evidence_scope"]
    first, second = [call["observation_evidence_scope"]["frames"][0]["map_target_geometry"]
                     for call in calls]
    assert first["height_known"] is False and first["bearing_left_deg"] < -90.
    assert abs(second["bearing_left_deg"]) < 3. and sources[1][0] > sources[0][0]
    assert observation.observation_review_confirmed(output)


@pytest.mark.parametrize(("reason", "issue"), [
    ("MODEL_BUDGET_REJECTED", "OBSERVATION_BUDGET_REJECTED"),
    ("MODEL_INVOCATION_FAILED", "OBSERVATION_REVIEW_TIMEOUT"),
])
def test_unavailable_review_never_confirms_or_leaks_provider_details(
    tmp_path, monkeypatch, reason, issue
):
    kwargs, *_ = _direct_review(tmp_path, monkeypatch, ["accept"])
    port = observation.StructuredModelPort()

    def fail(**_):
        raise observation.ModelInvocationError(
            "private-error-content", attempts_used=1, reason_code=reason
        ) from TimeoutError("private-error-content")

    monkeypatch.setattr(port, "call", fail)
    monkeypatch.setattr(observation, "StructuredModelPort", lambda *a, **k: port)
    result = asyncio.run(observation.observe_camera_action(**kwargs))
    assert result["observation_review"]["issue_code"] == issue
    assert not observation.observation_review_confirmed(result)
    assert "private-error-content" not in str(result)


@pytest.mark.parametrize("retry", [("reobserve", "target"), "accept", "unconfirmed"])
def test_untried_direction_requires_model_choice_and_new_exposure(tmp_path, monkeypatch, retry):
    requirement, graph, catalog, semantic = _mapped_subject(tmp_path)
    context = requirement.for_target(
        'pickup', graph, catalog=catalog, entity='hall', semantic_path=semantic
    ).map_context
    context.semantic_sha256 = "a" * 64
    context.subject.position_m.x, context.subject.position_m.y = (8., 8.)
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, ["unconfirmed", retry, "accept"], map_context=context, can_back=True,
    )
    args["step"].parameters["observation"]["maximum_yaw_offset_deg"] = 180.
    args["step"].timeout_seconds = 60.
    result, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert calls[1]["decision_constraint"] == "reobserve-or-unconfirmed"
    assert calls[1]["direction_review"]["target_match"] == "uncertain"
    assert calls[1]["observation_evidence_scope"] == calls[0]["observation_evidence_scope"]
    if isinstance(retry, tuple):
        assert len(calls) == 3 and sources[1][0] > sources[0][0]
        assert observation.observation_review_confirmed(result)
    else:
        assert len(calls) == 2 and len(sources) == 1
        assert not observation.observation_review_confirmed(result)


@pytest.mark.parametrize("fresh", [False, True])
def test_parallax_requires_fresh_pair_at_distinct_measured_positions(tmp_path, monkeypatch, fresh):
    from PIL import Image

    monkeypatch.setenv("DRONEDREAM_OBSERVATION_PARALLAX", "1")
    executor, args, calls, _, sources, _ = _fixture(
        tmp_path, monkeypatch, [('reobserve', 'shift-right'), 'accept'], can_back=True)
    original = executor._verified_simulation_onboard_rgb_capture

    def capture(*a, **kw):
        output = original(*a, **kw)
        if fresh and len(sources) == 2:
            image = io.BytesIO()
            Image.new("RGB", (8, 8), (90, 60, 20)).save(image, format="PNG")
            pixels = image.getvalue()
            current = output["capture_record"]
            current["rgb_sha256"] = output["frame_sha256"] = hashlib.sha256(pixels).hexdigest()
            current["rgb_relative_path"] = f"rgb/{current['rgb_sha256']}.png"
            (tmp_path / "dataset" / current["rgb_relative_path"]).write_bytes(pixels)
            current.pop("record_sha256")
            current["record_sha256"] = output["record_sha256"] = sha256_json(current)
        return output

    async def clearance(target):
        return _view_clearance() if 0. < target.east_m <= 2.01 or len(calls) else None

    args['client'].observation_clearance = clearance
    monkeypatch.setattr(executor, "_verified_simulation_onboard_rgb_capture", capture)
    output, _ = asyncio.run(executor._await_runtime_action_while_holding(**args))
    assert observation.observation_review_confirmed(output) is fresh
    assert calls[0]["baseline_pending"] is True
    assert calls[0]["decision_constraint"] == "reobserve-or-unconfirmed"
    verdict, move = observation.ViewSelection.response_schema(calls[0])["anyOf"]
    assert verdict["properties"]["action"]["enum"] == ["unconfirmed"]
    assert verdict["properties"]["viewpoint_id"] == {"type": "null"}
    assert move["properties"]["action"]["enum"] == ["reobserve"]
    assert move["properties"]["viewpoint_id"]["enum"] == [
        item["viewpoint_id"] for item in calls[0]["view_choices"]
    ]
    if fresh:
        assert "baseline_pending" not in calls[1]
        assert "findings" not in calls[1]["previous_reviews"][0]
        assert calls[1]["previous_reviews"][0]["viewpoint_id"] == "shift-right"
        stop = observation.ObservationAssessment.response_schema(calls[1])["anyOf"][0]
        assert "accept" in stop["properties"]["action"]["enum"]
        assert calls[1]["observation_evidence_scope"]["previous_view"]["image_index"] == 1
        assert output["observation_review"]["restoration_steps"][0]["position_ned_m"] == [
            0., 0., -2.]
        output["observation_review"].pop("required_evidence")
        assert not observation.observation_review_confirmed(output)
    else:
        assert output["observation_review"]["issue_code"] == "OBSERVATION_BASELINE_UNVERIFIED"


def test_replayed_camera_bearing_tolerates_only_libm_roundoff():
    derived = dict(bearing_left_deg=4.992947643878455, height_known=False,
                   basis="planar-landmark-not-visual-detection")
    stored = dict(derived, bearing_left_deg=4.992947643878461)
    assert observation._geometry_matches(stored, derived)
    for bad in (dict(stored, height_known=0), dict(stored, extra=1),
                dict(stored, bearing_left_deg=4.992947644),
                dict(stored, bearing_left_deg=float("nan")), {}):
        assert not observation._geometry_matches(bad, derived)
