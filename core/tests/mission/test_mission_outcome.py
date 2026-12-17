"""Separate goal review from flight facts using offline results and a fake host process."""

import io
import json
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_runtime_manager import _execution_fixture

from dronedream_agent_core.contracts import (
    CompletionAssessment,
    CompletionObservationSummary,
    MissionOutcome,
    ModelCallRecord,
    Px4GazeboArtifactBindings,
    Px4GazeboGates,
    Px4GazeboMeasurements,
    Px4GazeboRunEvidence,
    SimulationWorkflowResult,
)
from dronedream_agent_core.hashing import sha256_json


def _result(review="rejected", *, legacy=False):
    accepted = review == "accepted"
    assessment = CompletionAssessment(
        accepted=accepted, issue_codes=[] if accepted else ["OBSERVATION_GOAL_UNCONFIRMED"])
    runtime = Px4GazeboRunEvidence(
        schema_version="dronedream.generic-px4-gazebo-run.v1", status="verified",
        world="offline-fixture", vehicle="offline-fixture",
        gates=Px4GazeboGates(**{
            name: True for name, field in Px4GazeboGates.model_fields.items() if field.is_required()
        }),
        measurements=Px4GazeboMeasurements(pose_sample_count=1, ros_observation_rows=1),
        artifacts=Px4GazeboArtifactBindings(**{
            name: "a" * 64 for name in ("world_sha256", "semantic_sha256", "vehicle_sha256",
                "route_sha256", "track_sha256", "clearance_sha256", "controller_params_sha256",
                "executor_sha256")
        }, px4_ulogs=[], ros_workspace="offline-unused"),
    )
    return SimulationWorkflowResult(
        status="verified" if accepted else "failed", contract_id="mission-layout",
        prepared_mission_sha256="a" * 64, runtime_evidence=runtime,
        completion_assessment=assessment,
        completion_model_call=ModelCallRecord(
            call_id="model-" + "a" * 24, role="completion_verifier", attempt=1,
            input_sha256="b" * 64, output_sha256=sha256_json(assessment),
            output_schema="CompletionAssessment", provider="offline-fixture",
            model="offline-fixture", latency_ms=0, created_at=datetime.now(UTC)),
        mission_outcome=None if legacy else MissionOutcome(
            execution_requirements_met=True, goal_status="verified" if accepted else "unconfirmed",
            model_review=review),
        workflow_evidence_chain_head="c" * 64,
    )


@pytest.mark.parametrize("change", ["status", "assessment", "physical", "review"])
def test_result_cannot_promote_unconfirmed_goal_to_success(change):
    value = _result().model_dump(mode="json")
    if change == "status":
        value["status"] = "verified"
    elif change == "assessment":
        value["completion_assessment"]["accepted"] = True
    elif change == "physical":
        value["runtime_evidence"]["status"] = "failed"
    else:
        value["mission_outcome"]["goal_status"] = "verified"
    with pytest.raises(ValueError):
        SimulationWorkflowResult.model_validate(value)


@pytest.mark.parametrize("supplied", [0, 1])
def test_result_rejects_success_without_complete_image_review(supplied):
    value = _result("accepted").model_dump(mode="json")
    value["observation_input_summary"] = CompletionObservationSummary(
        capture_action_count=1, supplied_capture_count=supplied, image_count=supplied,
    ).model_dump(mode="json")
    with pytest.raises(ValueError, match="observation review"):
        SimulationWorkflowResult.model_validate(value)


def test_result_cannot_override_unconfirmed_inflight_observation():
    value = _result("accepted").model_dump(mode="json")
    value["observation_input_summary"] = CompletionObservationSummary(
        capture_action_count=0, supplied_capture_count=0, image_count=0,
        issue_codes=["INFLIGHT_OBSERVATION_UNCONFIRMED"],
    ).model_dump(mode="json")
    with pytest.raises(ValueError, match="observation review"):
        SimulationWorkflowResult.model_validate(value)


@pytest.mark.parametrize("images", [1, 2, 3])
def test_result_preserves_multiple_images_for_one_observation(images):
    value = _result().model_dump(mode="json")
    value["observation_input_summary"] = CompletionObservationSummary(
        capture_action_count=1, supplied_capture_count=1, image_count=images,
        issue_codes=["INFLIGHT_OBSERVATION_UNCONFIRMED"],
    ).model_dump(mode="json")
    restored = SimulationWorkflowResult.model_validate_json(json.dumps(value))
    assert restored.observation_input_summary.image_count == images
    assert restored.status == "failed" and restored.mission_outcome.goal_status == "unconfirmed"


@pytest.mark.parametrize("actions,supplied,images", [(1, 1, 4), (0, 1, 1), (1, 0, 1), (1, 1, 0)])
def test_observation_summary_rejects_impossible_image_counts(actions, supplied, images):
    with pytest.raises(ValueError):
        CompletionObservationSummary(capture_action_count=actions,
                                     supplied_capture_count=supplied, image_count=images)


def test_legacy_result_remains_readable_without_inventing_goal_evidence():
    value = _result(legacy=True).model_dump(mode="json")
    value.pop("mission_outcome")
    value.pop("observation_input_summary")
    value["completion_assessment"].pop("observations")
    original_output_sha256 = sha256_json(value["completion_assessment"])
    value["completion_model_call"]["output_sha256"] = original_output_sha256
    result = SimulationWorkflowResult.model_validate(value)
    assert result.mission_outcome is None and result.observation_input_summary is None
    assert result.completion_assessment.observations == []
    assert result.completion_model_call.output_sha256 == original_output_sha256


@pytest.mark.parametrize("case", ["rejected", "unavailable", "accepted", "legacy", "wrong-mission"])
@pytest.mark.parametrize("english", [True, False])
def test_host_preserves_goal_outcome_even_when_cli_exits_nonzero(
    tmp_path, monkeypatch, case, english,
):
    manager, arguments = _execution_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(manager, "_thread_locale", lambda _: "en-US" if english else "zh-CN")
    ready = threading.Event()

    class Input(io.BytesIO):
        def close(self):
            pass

    class Process:
        stdin = Input()

        def wait(self):
            assert ready.wait(10)
            return 0 if case == "accepted" else 2

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Process())
    launched = manager.execute(**arguments)
    root = Path(launched["run_dir"])
    try:
        result = _result(case if case in {"accepted", "unavailable"} else "rejected",
                         legacy=case == "legacy")
        if case == "wrong-mission":
            result.contract_id = "another-mission"
        root.mkdir()
        (root / "workflow-result.json").write_text(result.model_dump_json(), encoding="utf-8")
    finally:
        ready.set()
    completion_path = Path(launched["execution_root"]) / "host-completion.json"
    deadline = time.monotonic() + 10
    while (not completion_path.exists() or arguments["thread_id"] in manager._active_runs) \
            and time.monotonic() < deadline:
        time.sleep(.01)
    assert arguments["thread_id"] not in manager._active_runs
    receipt = json.loads(completion_path.read_text(encoding="utf-8"))
    assert receipt["state"] == ("completed" if case == "accepted" else "failed")
    metadata = receipt["metadata"]
    if case in {"rejected", "unavailable"}:
        assert metadata["mission_outcome"]["execution_requirements_met"] is True
        assert metadata["mission_outcome"]["goal_status"] == "unconfirmed"
        assert metadata["issue"] == "TASK_GOAL_UNCONFIRMED"
        expected = "goal remains unconfirmed" if english else "任务目标尚未确认"
        assert expected in metadata["failure_explanation"]
    elif case in {"legacy", "wrong-mission"}:
        assert "mission_outcome" not in metadata
        assert metadata["issue"] != "TASK_GOAL_UNCONFIRMED"
    else:
        assert metadata["mission_outcome"]["goal_status"] == "verified"
