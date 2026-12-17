"""Test fixtures for backend tests.

Keep reports and simulator output under the test's temporary directory, including
tests that run jobs directly without an HTTP client.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient


def pytest_configure(config: pytest.Config) -> None:
    # Importing app.main during collection initializes the schema before fixtures
    # run. Never let that step open the developer's database.
    env = pytest.MonkeyPatch()
    config.add_cleanup(env.undo)
    env.setenv("DATABASE_URL", "sqlite:///:memory:")
    env.setenv("PYTHONDONTWRITEBYTECODE", "1")


@pytest.fixture(autouse=True)
def isolated_artifacts(tmp_path, monkeypatch) -> Iterator[None]:
    from app.config import get_settings

    monkeypatch.setenv("REAL_SIMULATOR_ARTIFACT_ROOT", str(tmp_path / "real_artifacts"))
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path / "mock_artifacts"))
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()


@pytest.fixture()
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("APP_ENV", "test")

    # Reset cached settings and rebind the stable session factory.  Reloading
    # app.db/app.models would create duplicate SQLAlchemy class identities,
    # while reloading routers would leave already-collected tests holding stale
    # exception and dependency objects.
    import app.db as db_module
    import app.main as main_module
    import app.routers.autonomy as autonomy_router
    from app import config as config_module
    from app.autonomy.planner_artifact import VerifiedPlannerArtifactReceipt

    async def accept_test_planner_receipt(
        request, _authorization, expected_subject
    ) -> VerifiedPlannerArtifactReceipt:
        """Keep endpoint fixtures offline; receipt verification has dedicated tests."""

        planner = request.asset_context.planner_binding
        return VerifiedPlannerArtifactReceipt(
            owner_subject=expected_subject or "offline-test-owner",
            run_id=planner.run_id,
            provider=planner.provider,
            model=planner.model,
            artifact_sha256=planner.artifact_sha256,
        )

    monkeypatch.setattr(
        autonomy_router,
        "verify_planner_artifact_binding",
        accept_test_planner_receipt,
    )

    config_module.get_settings.cache_clear()
    database_url = f"sqlite:///{db_path}"
    db_module.rebind_database_for_testing(database_url)
    db_module.init_db()

    with TestClient(main_module.create_app()) as c:
        yield c
