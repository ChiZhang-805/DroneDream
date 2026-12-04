from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize(
    "script",
    (
        "server/api/scripts/benchmark_stats.py",
        "server/api/scripts/holdout.py",
        "server/api/scripts/generalization.py",
        "server/api/scripts/coverage.py",
        "server/api/scripts/traces.py",
    ),
)
def test_campaign_help_imports_current_backend_from_repository_root(script: str) -> None:
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    environment["OPENAI_API_KEY"] = ""
    environment["HARNESS_ROUTING_API_KEY"] = ""

    completed = subprocess.run(
        [sys.executable, script, "--help"],
        cwd=REPOSITORY_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "usage:" in completed.stdout
