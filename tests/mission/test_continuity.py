"""Offline regressions for amended missions; no fixture establishes flight qualification."""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from test_execution_receipts import _prepared_with_one_runtime_action
from test_payload_transition import _modules, _step
from test_runtime_lifecycle import _ready_interruption
from test_runtime_replan import _execution_inputs, _mode_inputs, _replan_inputs
from test_runtime_revision import _publish, _replacement

import dronedream_agent_core.runtime.replan as replan
from dronedream_agent_core.contracts import (
    RuntimeActionExecutionReceipt,
    RuntimeAuthorizedCommand,
    RuntimeCommandAdoption,
    RuntimeMessageClassification,
    RuntimeTrackProgress,
    TaskNode,
    ToolReceipt,
    Vector3,
)
from dronedream_agent_core.execution import (
    PreparedMissionBindingError,
    _adopted_runtime_replacements,
)
from dronedream_agent_core.hashing import sha256_json
from dronedream_agent_core.runtime.interrupt import (
    RuntimeMessageRejected,
    _accepted_runtime_action_progress,
    create_runtime_control_session,
)
from dronedream_agent_core.tools import ToolExecutionError, ToolRegistry


def _refresh_binding(inputs):
    digest = sha256_json(inputs["prior_track"])
    inputs["prior_track_sha256"] = digest
    inputs["acknowledgement"].track_progress.track_sha256 = digest
    inputs["decision"].hold_ack_sha256 = sha256_json(inputs["acknowledgement"])
    inputs["decision"].model_call.output_sha256 = sha256_json(inputs["decision"].classification)
    return inputs


def _speed_inputs(tmp_path):
    values = _replan_inputs(tmp_path)
    track = values["prior_track"]
    track.points[1] = track.points[1].model_copy(
        update={
            "phase": "pickup",
            "speed_limit_mps": 0.2,
            "approach_speed_limit_mps": 0.1,
            "approach_distance_m": 0.8,
        },
        deep=True,
    )
    track.points.append(track.points[0].model_copy(update={"phase": "land"}, deep=True))
    track.source_world_points.append(track.source_world_points[0].model_copy(deep=True))
    values["decision"].classification = RuntimeMessageClassification(
        message_kind="motion_adjustment",
        requested_action="set_speed",
        requires_plan_revision=True,
        summary="Cap remaining speed.",
        parameters={"maximum_speed_mps": 1.0},
    )
    values.pop("catalog")
    values["active_return_node"] = values.pop("return_node")
    values["active_target_node"] = "guard-house"
    return _refresh_binding(values)


def test_return_home_retires_pending_business_actions_instead_of_moving_them_home():
    values = _execution_inputs()
    values.update(amendment_action="return_home", target_node="office")
    _, checkpoints, actions, superseded = replan._revised_execution_artifacts(**values)
    assert actions.steps == []
    assert checkpoints.checkpoints[-1].target_node == "office"
    assert superseded == ["action-001"]


def test_redirect_preserves_the_location_of_an_already_completed_task():
    values = _execution_inputs()
    values["completed_step_ids"] = {"action-001"}
    graph, _, _, _ = replan._revised_execution_artifacts(**values)
    assert graph.nodes[0].target_node == "old-pickup"


@pytest.mark.parametrize("prior_revision", [False, True])
def test_return_home_preserves_loaded_payload_guards_across_revisions(prior_revision):
    values = _execution_inputs()
    tasks, actions = values["task_graph"], values["prior_actions"]
    attach = actions.steps[0]
    attach.parameters = {"operation": "attach"}
    for index, operation in enumerate(("confirm-custody", "postattach-stability"), start=2):
        guard = _step(operation=operation).model_copy(
            update={
                "step_id": f"action-{index:03d}",
                "task_id": f"guard-{index}",
                "target_node": attach.target_node,
            },
            deep=True,
        )
        tasks.nodes.append(
            TaskNode(
                task_id=guard.task_id,
                action=guard.action,
                target_node=guard.target_node,
                depends_on=[tasks.nodes[-1].task_id],
                fallback="hold",
                success_evidence=guard.required_success_evidence,
            )
        )
        actions.steps.append(guard)
    values.update(
        amendment_action="return_home",
        target_node="office",
        completed_step_ids={attach.step_id},
        completed_task_ids={attach.task_id},
    )
    if prior_revision:
        actions.steps.pop(0)
    actions.task_graph_sha256 = sha256_json(tasks)
    graph, checkpoints, revised, retired = replan._revised_execution_artifacts(**values)
    assert [step.parameters["operation"] for step in revised.steps] == [
        "confirm-custody",
        "postattach-stability",
    ]
    assert all(
        step.trigger == "post-replan" and step.checkpoint_id is None for step in revised.steps
    )
    assert all(step.target_node == "old-pickup" for step in revised.steps)
    assert graph.nodes[0].task_id == attach.task_id
    assert checkpoints.checkpoints[-1].target_node == "office"
    assert retired == ["action-002", "action-003"]


def test_return_home_retires_guards_of_a_cancelled_pickup():
    values = _execution_inputs()
    tasks, actions = values["task_graph"], values["prior_actions"]
    guard = _step(operation="confirm-custody").model_copy(
        update={"step_id": "action-002", "target_node": "old-pickup"}, deep=True
    )
    tasks.nodes.append(
        TaskNode(
            task_id=guard.task_id,
            action=guard.action,
            target_node=guard.target_node,
            depends_on=[tasks.nodes[0].task_id],
            success_evidence=guard.required_success_evidence,
            fallback="hold",
        )
    )
    actions.steps.append(guard)
    actions.task_graph_sha256 = sha256_json(tasks)
    values.update(amendment_action="return_home", target_node="office")
    graph, _, revised, retired = replan._revised_execution_artifacts(**values)
    assert revised.steps == []
    assert all(node.action == "return" for node in graph.nodes)
    assert retired == ["action-001", "action-002"]


def test_second_redirect_preserves_completed_task_history():
    values = _execution_inputs()
    values["completed_step_ids"] = {"action-001"}
    first_graph, _, first_actions, _ = replan._revised_execution_artifacts(**values)
    values.update(
        task_graph=first_graph,
        prior_actions=first_actions,
        replacement_sequence=2,
        target_node="office",
        completed_task_ids={"task-pickup"},
    )
    second_graph, _, _, _ = replan._revised_execution_artifacts(**values)
    assert second_graph.nodes[0].target_node == "old-pickup"


def test_explicit_return_destination_is_the_landing_destination(tmp_path):
    values = _replan_inputs(tmp_path)
    values["decision"].classification.requested_action = "return_home"
    # This fixture's selected destination differs from the old return point.
    result = replan.build_runtime_replacement(**_refresh_binding(values))
    assert result.return_node == result.target_node == "guard-house"
    assert result.route.goal_node == "guard-house"


def test_target_resolution_normalizes_graph_only_names_and_rejects_alias_collisions(tmp_path):
    values = _replan_inputs(tmp_path)
    graph, catalog = values["graph"], values["catalog"]
    assert replan._resolve_target(" OFFICE ", catalog, graph) == "office"
    graph.named_entities.update({"Library": "office", "library": "guard-house"})
    for name in ("Library", " LIBRARY "):
        with pytest.raises(replan.RuntimeReplanError, match="AMBIGUOUS"):
            replan._resolve_target(name, catalog, graph)


def test_reroute_without_a_new_destination_keeps_the_active_target(tmp_path):
    values = _replan_inputs(tmp_path)
    values["decision"].classification.target_entity = None
    values["active_target_node"] = "guard-house"
    result = replan.build_runtime_replacement(**_refresh_binding(values))
    assert result.target_node == "guard-house"


def test_speed_amendment_preserves_existing_slower_segments_and_approach_limits(tmp_path):
    result = replan.build_runtime_speed_replacement(**_speed_inputs(tmp_path))
    point = result.track.points[1]
    assert point.speed_limit_mps <= 0.2
    assert point.approach_speed_limit_mps == 0.1 and point.approach_distance_m == 0.8


def test_speed_amendment_preserves_remaining_task_phases(tmp_path):
    values = _speed_inputs(tmp_path)
    result = replan.build_runtime_speed_replacement(**values)
    assert [p.phase for p in result.track.points[1:]] == ["pickup", "land"]


def test_return_point_change_keeps_arrived_but_unfinished_observation(tmp_path):
    values = _speed_inputs(tmp_path)
    # Use the same bound physical path, now changing only the return point.
    context = _replan_inputs(tmp_path)
    values["catalog"] = context["catalog"]
    values["return_node"] = values.pop("active_return_node")
    values["decision"].classification = RuntimeMessageClassification(
        message_kind="mission_amendment",
        requested_action="set_return_point",
        target_entity="office",
        requires_plan_revision=True,
        route_planner_tool_ids=["planning.candidate-metric-geometry.candidate"],
        summary="Change the return point, finish the current observation first.",
    )
    action_inputs = _execution_inputs()
    tasks, actions = action_inputs["task_graph"], action_inputs["prior_actions"]
    tasks.nodes[0].target_node = "guard-house"
    actions.steps[0].target_node = "guard-house"
    actions.task_graph_sha256 = sha256_json(tasks)
    values.update(
        active_task_graph=tasks,
        active_runtime_actions=actions,
        completed_runtime_action_step_ids=set(),
    )
    values["acknowledgement"].track_progress = RuntimeTrackProgress(
        track_sha256=sha256_json(values["prior_track"]), next_track_point_index=2
    )
    values["acknowledgement"].observed_position_ned_m = Vector3(x=0, y=5, z=-0.8)
    result = replan.build_runtime_replacement(**_refresh_binding(values))
    assert result.target_node == "guard-house"
    assert result.runtime_actions.steps[0].target_node == "guard-house"


def _accepted_receipt(prepared):
    step = prepared.runtime_actions.steps[0]
    return RuntimeActionExecutionReceipt(
        execution_contract_sha256=sha256_json(prepared.runtime_actions),
        step_sha256=sha256_json(step),
        step_id=step.step_id,
        task_id=step.task_id,
        action=step.action,
        adapter_id=step.adapter_id,
        runtime_executor=step.runtime_executor,
        status="accepted",
        attempts=1,
        started_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
        output={"confirmed": True},
        observed_success_evidence=step.required_success_evidence,
        deterministic_gates={"driver_confirmed": True},
    )


def test_unrelated_success_receipt_cannot_remove_a_pending_task(tmp_path):
    prepared = _prepared_with_one_runtime_action()
    receipt = _accepted_receipt(prepared)
    receipt.execution_contract_sha256 = "f" * 64
    path = tmp_path / "runtime-actions/receipts/action-001.receipt.json"
    path.parent.mkdir(parents=True)
    path.write_text(receipt.model_dump_json(), encoding="utf-8")
    with pytest.raises(RuntimeMessageRejected):
        _accepted_runtime_action_progress(tmp_path, prepared)


def test_bound_success_receipt_keeps_step_and_task_progress(tmp_path):
    prepared = _prepared_with_one_runtime_action()
    receipt = _accepted_receipt(prepared)
    path = tmp_path / "runtime-actions/receipts/action-001.receipt.json"
    path.parent.mkdir(parents=True)
    path.write_text(receipt.model_dump_json(), encoding="utf-8")
    assert _accepted_runtime_action_progress(tmp_path, prepared) == (
        {receipt.step_id},
        {receipt.task_id},
    )


def test_receipt_disk_failure_does_not_repeat_confirmed_device_action(tmp_path, monkeypatch):
    base, executor = _modules()
    prepared = _prepared_with_one_runtime_action()
    step = prepared.runtime_actions.steps[0]
    step.max_attempts = 3
    calls = []

    async def action(**kwargs):
        calls.append(True)
        return {
            "confirmed": True,
            "transport": "ros2-service",
            "evidence": step.required_success_evidence,
        }, None

    def disk_error(*a, **k):
        raise OSError("offline disk failure")

    monkeypatch.setattr(executor, "_await_runtime_action_while_holding", action)
    monkeypatch.setattr(executor, "_atomic_json", disk_error)
    with pytest.raises(OSError, match="disk failure"):
        asyncio.run(
            executor._execute_runtime_action_step(
                base=base,
                client=base.FakeOffboardClient(),
                setpoint=base.Setpoint(0, 0, -1, 0),
                step=step,
                contract=prepared.runtime_actions,
                run_dir=tmp_path,
                abort_file=tmp_path / "abort.json",
                rate_hz=50.0,
                runtime_interrupt_probe=None,
            )
        )
    assert calls == [True]


def test_speed_planner_failure_uses_the_recoverable_replan_error_boundary(tmp_path, monkeypatch):
    values = _speed_inputs(tmp_path)
    receipt = ToolReceipt(
        call_id="tool-" + "a" * 24,
        tool_id="safety.route-clearance",
        tool_version="1",
        outcome="failed",
        input_sha256="a" * 64,
        output_sha256="b" * 64,
        output={},
        issue_codes=["OFFLINE_PLANNER_FAILURE"],
    )

    class BrokenRegistry:
        def call_slot(self, *a, **k):
            raise ToolExecutionError(receipt)

    monkeypatch.setattr(
        replan, "build_discovered_tool_registry", lambda _: (BrokenRegistry(), None)
    )
    with pytest.raises(replan.RuntimeReplanError, match="OFFLINE_PLANNER_FAILURE") as error:
        replan.build_runtime_speed_replacement(**values)
    assert error.value.tool_receipt == receipt


@pytest.mark.parametrize("mode", ["speed", "coverage"])
@pytest.mark.parametrize("failure", ["tool", "invalid-data"])
def test_planner_failures_are_recoverable_for_all_amendment_builders(
    tmp_path,
    monkeypatch,
    mode,
    failure,
):
    builder, values = _mode_inputs(tmp_path, mode)
    receipt = ToolReceipt(
        call_id="tool-" + "a" * 24,
        tool_id="safety.route-clearance",
        tool_version="1",
        outcome="failed",
        input_sha256="a" * 64,
        output_sha256="b" * 64,
        output={},
        issue_codes=["OFFLINE_PLANNER_FAILURE"],
    )

    def failed_call(*args, **kwargs):
        if failure == "tool":
            raise ToolExecutionError(receipt)
        raise ValueError("offline invalid planner data")

    monkeypatch.setattr(ToolRegistry, "call_slot", failed_call)
    with pytest.raises(replan.RuntimeReplanError):
        builder(**_refresh_binding(values))


def test_route_amendment_preserves_continuous_tracking_mode(tmp_path):
    values = _replan_inputs(tmp_path)
    values["prior_track"].stop_at_waypoints = False
    result = replan.build_runtime_replacement(**_refresh_binding(values))
    assert result.track.stop_at_waypoints is False


def test_planner_failure_is_recorded_without_aborting_the_mission(tmp_path, monkeypatch):
    from dronedream_agent_core.runtime import interrupt as runtime_interrupt

    coordinator, message, states = _ready_interruption(tmp_path, monkeypatch, replan=True)
    receipt = ToolReceipt(
        call_id="tool-" + "a" * 24,
        tool_id="safety.route-clearance",
        tool_version="1",
        outcome="failed",
        input_sha256="a" * 64,
        output_sha256="b" * 64,
        output={},
        issue_codes=["OFFLINE_PLANNER_FAILURE"],
    )

    @replan._replan_error_boundary
    def failed_builder(**kwargs):
        raise ToolExecutionError(receipt)

    original_write = runtime_interrupt._atomic_json

    def stop_after_failure(path, value, **kwargs):
        original_write(path, value, **kwargs)
        if path.parent.name == "replan-failures":
            coordinator._stop.set()

    monkeypatch.setattr(runtime_interrupt, "build_runtime_speed_replacement", failed_builder)
    monkeypatch.setattr(runtime_interrupt, "_atomic_json", stop_after_failure)
    coordinator._run()
    assert coordinator.error is None
    assert not coordinator.abort_file.exists()
    assert "executing" not in states and states[-1] == "store-closed"
    failure = coordinator.control_dir / "replan-failures" / f"{message.message_id}.json"
    assert json.loads(failure.read_text(encoding="utf-8"))["tool_receipt"] == (
        receipt.model_dump(mode="json")
    )


def _command_adoption_files(tmp_path, action="camera_control"):
    message = _replan_inputs(tmp_path)["message"]
    control = tmp_path / "runtime-control"
    create_runtime_control_session(
        control_dir=control,
        conversation_id=message.conversation_id,
        mission_id=message.mission_id,
        plan_revision_id=message.plan_revision_id,
        contract_id=message.contract_id,
        execution_id=message.execution_id,
        prepared_mission_sha256="e" * 64,
    )
    command = RuntimeAuthorizedCommand(
        message_id=message.message_id,
        execution_id=message.execution_id,
        action=action,
        parameters={},
        message_sha256=sha256_json(message),
        hold_ack_sha256="a" * 64,
        decision_sha256="b" * 64,
        deterministic_gates={"authorized": True},
        generated_at=datetime.now(UTC),
    )
    result = dict(
        message_id=message.message_id,
        execution_id=message.execution_id,
        action=action,
        command_sha256=sha256_json(command),
        observed_result={"confirmed": True},
        completed_at=datetime.now(UTC).isoformat(),
    )
    adoption = RuntimeCommandAdoption(
        message_id=message.message_id,
        execution_id=message.execution_id,
        action=action,
        command_sha256=sha256_json(command),
        result_sha256=sha256_json(result),
        observed_result=result["observed_result"],
        adopted_at=datetime.now(UTC),
    )
    for directory, value in (
        ("commands", command.model_dump(mode="json")),
        ("command-results", result),
        ("adoptions", adoption.model_dump(mode="json")),
    ):
        path = control / directory / f"{message.message_id}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
    return control / "adoptions" / f"{message.message_id}.json"


@pytest.mark.parametrize("action", ["camera_control", "payload_control", "set_avoidance"])
def test_device_command_receipt_does_not_masquerade_as_a_route_replacement(tmp_path, action):
    _command_adoption_files(tmp_path, action)
    assert _adopted_runtime_replacements(tmp_path) == []


def test_device_command_and_route_adoptions_can_share_one_run(tmp_path):
    command_path = _command_adoption_files(tmp_path)
    command_adoption = json.loads(command_path.read_text(encoding="utf-8"))
    replacement = _replacement().model_copy(
        update={
            "execution_id": command_adoption["execution_id"],
            "message_id": "runtime-msg-" + "c" * 32,
        }
    )
    control = command_path.parent.parent
    adoption = _publish(control, replacement)
    (control / "adoptions" / f"{replacement.message_id}.json").write_text(
        json.dumps(adoption), encoding="utf-8"
    )
    assert _adopted_runtime_replacements(tmp_path) == [replacement]


def test_modified_device_result_cannot_be_skipped_as_unrelated_evidence(tmp_path):
    adoption = _command_adoption_files(tmp_path)
    result_path = adoption.parent.parent / "command-results" / adoption.name
    value = json.loads(result_path.read_text(encoding="utf-8"))
    value["observed_result"]["confirmed"] = False
    result_path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(PreparedMissionBindingError, match="result_hash"):
        _adopted_runtime_replacements(tmp_path)


@pytest.mark.parametrize("field", ["command_sha256", "result_sha256", "execution_id"])
def test_device_command_receipt_still_requires_its_own_valid_binding(tmp_path, field):
    path = _command_adoption_files(tmp_path)
    value = json.loads(path.read_text(encoding="utf-8"))
    value[field] = "execution-" + "f" * 32 if field == "execution_id" else "f" * 64
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(PreparedMissionBindingError):
        _adopted_runtime_replacements(tmp_path)
