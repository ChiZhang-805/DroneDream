"""Exercise exported contracts through a standard JSON Schema consumer."""

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

from scripts.release.export_schemas import export


def test_bundle_resolves_shared_models_and_rejects_invalid_input():
    root = Path(__file__).resolve().parents[2] / "schemas"
    index = json.loads((root / "index.json").read_bytes())
    schema = json.loads((root / "schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    entry = next(item for item in index["contracts"] if item["contract"] == "MissionRequest")
    assert entry["sha256"] == hashlib.sha256((root / entry["file"]).read_bytes()).hexdigest()
    validator = Draft202012Validator({**schema, "$ref": entry["pointer"]})
    from dronedream_agent_core.contracts import MissionRequest

    request = MissionRequest(conversation_id="schema-test", message="去大礼堂外面看看，完了回来")
    validator.validate(request.model_dump(mode="json"))
    broken = request.model_dump(mode="json")
    broken["message"] = []
    with pytest.raises(ValidationError):
        validator.validate(broken)
    broken = request.model_dump(mode="json")
    broken["attachments"] = [{"unexpected": True}]
    with pytest.raises(ValidationError):
        validator.validate(broken)
    assert export(root, check=True) == 0


def test_export_preserves_unclassified_files(tmp_path):
    unknown = tmp_path / "notes.json"
    unknown.write_text('{"preserve":true}', encoding="utf-8")
    assert export(tmp_path, check=False) == 1
    assert unknown.read_text(encoding="utf-8") == '{"preserve":true}'
    assert not (tmp_path / "schema.json").exists()
