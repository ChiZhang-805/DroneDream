from __future__ import annotations

from argparse import Namespace

import pytest

from dronedream_agent_core.cli import (
    CliProfileError,
    _execute_prepared_mission,
    _export_px4_track,
    _intent_critic,
    _model_probe,
    _prepare_mission,
    _require_development_profile,
    _require_runtime_manager_profile,
    _reverify_prepared_run,
    _run_px4_track,
    _submit_runtime_message,
)


@pytest.mark.parametrize(
    "handler",
    (
        _model_probe,
        _intent_critic,
        _export_px4_track,
        _run_px4_track,
        _prepare_mission,
        _submit_runtime_message,
        _reverify_prepared_run,
    ),
)
def test_direct_model_orchestrator_and_runtime_handlers_are_locked_by_default(handler) -> None:
    with pytest.raises(CliProfileError, match="DEVELOPMENT_OR_TEST_PROFILE_REQUIRED"):
        handler(Namespace(profile="locked"))


def test_review_points_to_independent_evidence_not_original(tmp_path, monkeypatch, capsys):
    from dronedream_agent_core import cli

    monkeypatch.setattr(cli, "reverify_prepared_run", lambda **kw: Namespace(
        status="verified", contract_id="visit", workflow_evidence_chain_head="receipt"))
    assert _reverify_prepared_run(Namespace(
        profile="test", context_db=tmp_path / "context.sqlite3", run_dir=tmp_path,
        prepared=None, confirm_contract_id="visit", semantic=None, vehicle_sdf=None,
        completion_provider="openai", model_timeout_seconds=1,
    )) == 0
    output = capsys.readouterr().out
    assert f"reviews={tmp_path / 'reviews'} chain_head=receipt" in output
    assert "workflow-result.json" not in output


def test_canonical_execution_handler_requires_runtime_manager_profile() -> None:
    with pytest.raises(CliProfileError, match="RUNTIME_MANAGER_PROFILE_REQUIRED"):
        _execute_prepared_mission(Namespace(profile="locked"))


def test_explicit_profiles_are_narrowly_accepted() -> None:
    _require_development_profile(Namespace(profile="development"))
    _require_development_profile(Namespace(profile="test"))
    _require_runtime_manager_profile(Namespace(profile="runtime-manager"))
    _require_runtime_manager_profile(Namespace(profile="test"))
    with pytest.raises(CliProfileError, match="DEVELOPMENT_OR_TEST_PROFILE_REQUIRED"):
        _require_development_profile(Namespace(profile="runtime-manager"))
