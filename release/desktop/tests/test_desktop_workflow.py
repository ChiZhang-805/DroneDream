from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/release-software.yml"
RESOLVER = ROOT / "apps/desktop/scripts/resolve-release.ps1"
SOURCE_POLICY = ROOT / "apps/desktop/scripts/verify-source.mjs"
FAMILY_CONTRACT = ROOT / "release/desktop/config/updates/families.json"
DESKTOP_PACKAGE = ROOT / "apps/desktop/package.json"


def _powershell() -> Path:
    system_root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    return system_root / "System32/WindowsPowerShell/v1.0/powershell.exe"


def _run_resolver(
    tag: str,
    output: Path,
    validation_edition: str = "universal",
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(_powershell()),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(RESOLVER),
            "-ReleaseTag",
            tag,
            "-ValidationEditionId",
            validation_edition,
            "-GitHubOutputPath",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _outputs(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line
    )


def test_workflow_publishes_five_editions_as_one_release() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    for fragment in (
        "name: Release Software",
        "workflow_dispatch:",
        "release_tag:",
        "Publish five synchronized editions",
        "DroneDream-Universal",
        "DroneDream-Sim",
        "DroneDream-Lab",
        "DroneDream-Field",
        "DroneDream-Agent",
        "publish-release.ps1",
        "-PublishOnly",
        "uses: ./.github/workflows/pages.yml",
        "-PruneObsoleteReleases",
        "cancel-in-progress: false",
    ):
        assert fragment in workflow
    assert "\n  push:" not in workflow
    assert '"desktop-universal-v*-build-*"' not in workflow
    assert "--password=$($env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD)" not in workflow


def test_tauri_commands_convert_repo_root_config_for_npm_prefix() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert workflow.count("-replace '^apps/desktop/', ''") == 2


def test_prepare_nsis_changes_only_one_unbundled_marker(tmp_path: Path) -> None:
    cli = ROOT / "apps/desktop/scripts/signatures.mjs"
    application = tmp_path / "desktop.exe"
    marker = b"__TAURI_BUNDLE_TYPE_VAR_"
    initial = b"MZ\0" + marker + b"UNK\0tail"
    packaged = initial.replace(marker + b"UNK", marker + b"NSS")
    command = ["node", str(cli), "prepare", str(application)]
    application.write_bytes(initial)
    subprocess.run(command, check=True)
    assert application.read_bytes() == packaged
    for invalid in (b"MZ", packaged, initial + initial, b"invalid" + initial):
        application.write_bytes(invalid)
        assert subprocess.run(command, capture_output=True).returncode != 0
        assert application.read_bytes() == invalid


def test_release_signs_the_packaged_bytes_before_updater_and_publication() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert workflow.index("signatures.mjs prepare") < workflow.index("Submit application signing")
    handoff = workflow.split("  publish-software:", 1)[1]
    assert handoff.index("-BeforeUpdaterSigning") < handoff.index("sign-updater.ps1")
    publisher = (ROOT / "apps/desktop/scripts/publish-release.ps1").read_text(encoding="utf-8-sig")
    assert publisher.index("verify-signing.ps1") < publisher.index('"release", "create"')
    assert publisher.index("$asset[0].digest") < publisher.index('"--draft=false"')


def test_pinned_single_msvc_release_uses_the_universal_identity() -> None:
    package = json.loads(DESKTOP_PACKAGE.read_text(encoding="utf-8"))
    command = package["scripts"]["build:msvc"]
    assert "build-msvc.ps1" in command
    assert "editions/universal.json" in command
    assert "-ExpectedProductName DroneDream-Universal" in command
    assert "-EditionId universal" in command


def test_release_source_inventory_uses_edition_product_identity() -> None:
    policy = SOURCE_POLICY.read_text(encoding="utf-8")
    assert 'process.argv.indexOf("--edition-config")' in policy
    assert "editionConfig?.productName ?? tauriConfig.productName" in policy
    assert "edition Tauri config version must match" in policy


@pytest.mark.parametrize("edition", ["universal", "sim", "lab", "field", "autonomy"])
def test_resolver_accepts_only_the_current_version_and_commit_count(
    edition: str, tmp_path: Path
) -> None:
    contract = json.loads(FAMILY_CONTRACT.read_text(encoding="utf-8"))
    family = next(item for item in contract["editions"] if item["editionId"] == edition)
    build_number = subprocess.check_output(
        ["git", "rev-list", "--count", "HEAD"], cwd=ROOT, text=True
    ).strip()
    version = contract["productDisplayVersion"]
    tag = f"desktop-{edition}-v{version}-build-{build_number}"
    output = tmp_path / f"{edition}.txt"
    result = _run_resolver(tag, output)
    assert result.returncode == 0, result.stderr
    values = _outputs(output)
    assert values["is_release"] == "true"
    assert values["edition_id"] == edition
    assert values["product_name"] == family["installerProductName"]
    assert values["public_installer"] == family["publicArtifactFileName"]
    assert values["metadata_file"] == family["updaterMetadataFileName"]
    assert values["channel_tag"] == family["updaterChannelTag"]
    assert values["release_tag"] == tag


@pytest.mark.parametrize(
    "tag",
    [
        "desktop-v1.0.0",
        "desktop-sim-v9.9.9-build-1",
        "desktop-field-v1.0.0-build-0",
        "desktop-unknown-v1.0.0-build-1",
    ],
)
def test_resolver_rejects_ambiguous_or_stale_release_tags(
    tag: str, tmp_path: Path
) -> None:
    result = _run_resolver(tag, tmp_path / "invalid.txt")
    assert result.returncode != 0


@pytest.mark.parametrize("edition", ["universal", "sim", "lab", "field", "autonomy"])
def test_manual_validation_resolves_a_real_unsigned_edition(
    edition: str, tmp_path: Path,
) -> None:
    output = tmp_path / "validation.txt"
    result = _run_resolver("", output, edition)
    assert result.returncode == 0, result.stderr
    values = _outputs(output)
    assert values["is_release"] == "false"
    assert values["edition_id"] == edition
    config_name = "agent" if edition == "autonomy" else edition
    assert values["config_path"] == f"apps/desktop/editions/{config_name}.json"
