from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

REPOSITORY_CHECK = Path(__file__).resolve().parents[4] / "tools" / "check-repository.py"


def _load_repository_check() -> ModuleType:
    spec = importlib.util.spec_from_file_location("repository_hygiene_check", REPOSITORY_CHECK)
    if spec is None or spec.loader is None:
        raise RuntimeError("repository hygiene checker could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_binary_model_weights_are_not_display_labels() -> None:
    module = _load_repository_check()
    path = Path("apps/web/src/features/flight/models/terrain.json")
    label = "R" + "17"
    payload = "A" * 1027 + "/" + label + "/"
    data = '{"layers":["' + payload + '"]}'
    assert not module.public_label_errors(path, data)
    assert module.public_label_errors(Path("other.json"), data)
    assert module.public_label_errors(path, data.replace(payload, payload + "A"))
    assert module.public_label_errors(path, data.replace("layers", label))


def test_fake_openai_contract_sentinel_is_not_reported_as_a_secret() -> None:
    module = _load_repository_check()

    assert module.probable_secret_names("sk-contract-persistence-test") == []


def test_non_sentinel_openai_shaped_value_is_still_reported() -> None:
    module = _load_repository_check()
    probable_key = "sk-" + ("A" * 20)

    assert module.probable_secret_names(probable_key) == ["OpenAI API key"]
    assert module.probable_secret_names(f"sk-contract-persistence-test {probable_key}") == [
        "OpenAI API key"
    ]


def test_pem_marker_without_key_material_is_not_reported_as_a_secret() -> None:
    module = _load_repository_check()

    assert module.probable_secret_names("-----BEGIN PRIVATE KEY-----") == []


def test_complete_or_truncated_pem_key_material_is_reported() -> None:
    module = _load_repository_check()
    key_body = "A" * 64

    assert module.probable_secret_names(
        f"-----BEGIN PRIVATE KEY-----\n{key_body}\n-----END PRIVATE KEY-----"
    ) == ["PEM private key"]
    assert module.probable_secret_names(f"-----BEGIN ENCRYPTED PRIVATE KEY-----\n{key_body}") == [
        "PEM private key"
    ]


def test_utf8_json_with_or_without_bom_decodes_to_the_same_text(tmp_path: Path) -> None:
    module = _load_repository_check()
    plain = tmp_path / "plain.json"
    bom = tmp_path / "bom.json"
    payload = b'{"verified":true}\n'
    plain.write_bytes(payload)
    bom.write_bytes(b"\xef\xbb\xbf" + payload)

    assert module.read_utf8_text(plain) == payload.decode("utf-8")
    assert module.read_utf8_text(bom) == payload.decode("utf-8")


def test_database_migrations_do_not_seed_account_state_by_email() -> None:
    """Account entitlements must come from tenant tables, not personal identifiers."""

    repository = Path(__file__).resolve().parents[4]
    literal_email_filter = re.compile(
        r"where\s+lower\((?:[a-z_][a-z0-9_]*\.)?email\)\s*=\s*'[^']+@[^']+'",
        flags=re.IGNORECASE,
    )
    for migration in sorted((repository / "server/database/migrations").glob("*.sql")):
        source = migration.read_text(encoding="utf-8")
        assert literal_email_filter.search(source) is None, migration


def test_active_mavsdk_defaults_use_explicit_udp_input_transport() -> None:
    """Do not repackage MAVSDK's deprecated ambiguous ``udp://`` default."""

    repository = Path(__file__).resolve().parents[4]
    active_paths = (
        repository / ".env.example",
        repository / "docker-compose.yml",
        repository / "tools/simulators/launch_px4.py",
        repository / "tools/simulators/offboard.py",
        repository / "runtime/scripts/flight-smoke.py",
    )
    for path in active_paths:
        source = path.read_text(encoding="utf-8")
        assert "udp://:14540" not in source, path
        assert "udpin://0.0.0.0:14540" in source, path


def test_public_labels_distinguish_revision_text_and_external_names() -> None:
    check = _load_repository_check()
    name = "R" + "27"
    ui = Path("apps/web/src/component.tsx")
    assert check.public_label_errors(ui, "heading\n" + name) == [
        "apps/web/src/component.tsx:2: internal experiment or component label"
    ]
    assert check.public_label_errors(ui, ">v{plugin.version}")
    assert check.public_label_errors(Path("tools/input.py"), ">v{plugin.version}") == []
    provider = Path("apps/web/src/features/settings/providers.ts")
    assert check.public_label_errors(provider, name) == []


def test_current_frontend_cannot_restore_retired_routes_or_job_downgrades() -> None:
    repository = Path(__file__).resolve().parents[4]
    router = (repository / "apps/web/src/router.tsx").read_text(encoding="utf-8")
    autonomy = (repository / "apps/web/src/pages/AutonomyPlatform.tsx").read_text(encoding="utf-8")
    new_job = (repository / "apps/web/src/pages/NewJob.tsx").read_text(encoding="utf-8")

    for retired_route in ("autonomy/mission", "autonomy/evidence", "vehicle-studio"):
        assert retired_route not in router
    assert "AutonomyMissionRedirect" not in autonomy
    assert "export function AutonomyMission" not in autonomy
    assert "function legacyRequest(" not in new_job
    assert "createJob(legacyRequest(" not in new_job
