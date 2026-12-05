import hashlib
import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from app.simulator.campaign_evidence import (
    verify_physical_campaign_evidence,
)

_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_EVIDENCE_ROOT = _REPOSITORY_ROOT / "artifacts" / "test-runs" / "px4-physical-campaign-v1-5f0f62c"


@pytest.fixture(scope="module", params=["local", "history"])
def frozen_bundle(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    if request.param == "local" and _EVIDENCE_ROOT.is_dir():
        return _EVIDENCE_ROOT
    # CI checks out full history. The original bytes remain in this fixed tree;
    # an absent working-tree copy must not silently disable the regression.
    archive = subprocess.run(
        [
            "git",
            "-c",
            "core.autocrlf=false",
            "archive",
            "--format=tar",
            "3b09951bbea2e5f1c64197b0347a0ed529172192:"
            "artifacts/technical-report/px4-physical-campaign-v1-5f0f62c",
        ],
        cwd=_REPOSITORY_ROOT,
        check=True,
        capture_output=True,
    )
    destination = tmp_path_factory.mktemp("campaign")
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as bundle:
        bundle.extractall(destination, filter="data")
    return destination


def test_frozen_physical_campaign_bundle_verifies_offline(frozen_bundle: Path) -> None:
    manifest, receipt = verify_physical_campaign_evidence(frozen_bundle)

    assert manifest["subject_commit"] == ("86273db6d827a790cb0a8b1472256b23e0a629d2")
    assert manifest["exporter_commit"] == ("5f0f62c789680e5e2d34c6513727199fabbd50d0")
    assert manifest["manifest_sha256"] == (
        "9440bb24f25dbf07149144c39ea9fc54d373a6c1145d9630a6f53216a9608941"
    )
    assert receipt["receipt_sha256"] == (
        "4746dd220583d64babc5640b3bea12e607b9ca22c940ca462768be0dc1158b71"
    )
    assert manifest["summary"] == {
        "evaluation_track_coverage_max": 0.981456,
        "evaluation_track_coverage_min": 0.949113,
        "full_source_inventory_sha256": (
            "7c814fa64e669bdaa3444d4481c8e6a350a5391fe13bc1fa8508ca3b8bd7fa04"
        ),
        "pass_count": 6,
        "retained_bytes": 49_237_750,
        "retained_failure_probe_count": 4,
        "retained_file_count": 154,
        "rmse_m_max": 0.444452,
        "rmse_m_min": 0.332254,
        "scenario_verified_applied_count": 4,
        "source_bytes": 248_354_595,
        "source_file_count": 598,
        "success_count": 6,
        "trial_count": 6,
    }


@pytest.mark.parametrize("variant", ["short", "both", "conflict", "missing"])
def test_observation_contract_compatibility(
    frozen_bundle: Path, tmp_path: Path, variant: str
) -> None:
    root = tmp_path / "bundle"
    shutil.copytree(frozen_bundle, root)
    manifest_path = root / "px4-physical-campaign-v1.manifest.json"
    receipt_path = root / "px4-physical-campaign-v1.receipt.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    runtime = manifest["runtime_identity"]
    observation = runtime["runtime_observation"]
    if variant in {"short", "missing"}:
        del runtime["runtime_observation"]
    if variant != "missing":
        runtime["observation"] = dict(observation)
    if variant == "conflict":
        runtime["observation"]["sha256"] = "0" * 64

    # Rebind only this test copy, so alias checks run after real integrity checks.
    def encode(payload: object) -> bytes:
        return json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
        ).encode("utf-8")

    def bind(payload: dict, key: str) -> bytes:
        payload.pop(key)
        payload[key] = hashlib.sha256(encode(payload)).hexdigest()
        return encode(payload)

    manifest_bytes = bind(manifest, "manifest_sha256")
    manifest_path.write_bytes(manifest_bytes)
    receipt["manifest"].update(
        bytes=len(manifest_bytes),
        sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        manifest_sha256=manifest["manifest_sha256"],
    )
    receipt_bytes = bind(receipt, "receipt_sha256")
    receipt_path.write_bytes(receipt_bytes)
    (root / "px4-physical-campaign-v1.sha256").write_bytes(
        (
            f"{hashlib.sha256(manifest_bytes).hexdigest()}  {manifest_path.name}\n"
            f"{hashlib.sha256(receipt_bytes).hexdigest()}  {receipt_path.name}\n"
        ).encode("ascii")
    )
    if variant in {"conflict", "missing"}:
        message = (
            "conflicting Runtime observation" if variant == "conflict" else "must be an object"
        )
        with pytest.raises(ValueError, match=message):
            verify_physical_campaign_evidence(root)
    else:
        verified, _ = verify_physical_campaign_evidence(root)
        assert verified == manifest
