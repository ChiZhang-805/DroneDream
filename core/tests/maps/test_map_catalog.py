from __future__ import annotations

import hashlib
import json
import re
import zipfile
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dronedream_agent_app.assets.importer import AssetImportService
from dronedream_agent_app.assets.maps import (
    get_map_resource,
    map_resource_catalog,
    project_map_resource,
)
from dronedream_agent_app.server import create_app
from dronedream_agent_app.storage import AppStore
from dronedream_agent_core.resources.sources import detect_asset_source, source_adapter_catalog


def test_reviewed_catalog_exposes_the_six_qualified_first_party_maps() -> None:
    catalog = map_resource_catalog()
    resources = catalog["resources"]
    assert catalog["schema_version"] == "dronedream.map-resource-catalog.v1"
    assert len(resources) == 6
    assert len({item["resource_id"] for item in resources}) == len(resources)
    for resource in resources:
        assert resource["default_resource"] is True
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", resource["resource_id"])
        assert resource["review"]["status"] == "approved"
        assert resource["license"]["spdx_id"] in {
            "LicenseRef-CC-BY-4.0-AND-ODbL-1.0",
            "CC-BY-4.0",
        }
        assert resource["source"]["source_type"] == "bundled_ddpkg"
        assert resource["source"]["location"].startswith(
            "dronedream://default-assets/"
        )
        assert resource["source"]["source_format"] == "dronedream-ddpkg"
        assert len(resource["source"]["expected_sha256"]) == 64
        assert resource["analysis"]["status"] == "qualified"
        assert resource["analysis"]["building_count"] > 0
        assert resource["analysis"]["visual_primitive_count"] > 0
        assert resource["analysis"]["collision_primitive_count"] > 0
        assert resource["readiness"]["simulation"] == "ready"
        assert resource["readiness"]["flight"] == "qualified"


def test_bundled_kumpula_package_matches_catalog_and_carries_bilingual_semantics() -> None:
    resource = get_map_resource("dronedream-school-map")
    package = (
        Path(__file__).parents[2]
        / "app"
        / "desktop"
        / "src-tauri"
        / "resources"
        / "default-assets"
        / "school-map.ddpkg"
    )
    assert hashlib.sha256(package.read_bytes()).hexdigest() == resource["source"]["expected_sha256"]
    with zipfile.ZipFile(package) as bundle:
        semantic = json.loads(bundle.read("normalized/map/gazebo/semantic.json"))
    assert semantic["scene_id"] == "kumpula-campus"
    assert semantic["display_name"]["zh-CN"] == "赫尔辛基大学昆普拉校区"
    by_id = {entry["entity_id"]: entry for entry in semantic["entities"]}
    assert "办公室" in by_id["office-launch-pad"]["aliases"]
    assert "外卖取餐点" in by_id["takeout-pickup-pad"]["aliases"]
    assert by_id["chemicum"]["name_zh"] == "化学楼"
    assert by_id["dynamicum"]["name_zh"] == "气象楼"
    assert by_id["exactum"]["name_zh"] == "信息科学楼"
    assert by_id["physicum"]["name_zh"] == "物理楼"
    assert resource["analysis"]["named_buildings_zh"] == [
        "化学楼",
        "气象楼",
        "信息科学楼",
        "物理楼",
    ]


def test_catalog_returns_detached_values_and_rejects_unknown_id() -> None:
    first = get_map_resource("dronedream-school-map")
    first["analysis"]["building_count"] = -1
    assert get_map_resource("dronedream-school-map")["analysis"]["building_count"] > 0
    try:
        get_map_resource("unknown")
    except KeyError:
        pass
    else:
        raise AssertionError("unknown catalog ids must fail closed")


def test_every_catalog_map_matches_its_indexed_package_and_qualification() -> None:
    root = Path(__file__).parents[2] / "app/desktop/src-tauri/resources/default-assets"
    index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    for resource in map_resource_catalog()["resources"]:
        assert project_map_resource(
            resource, root, index["qualified_pairs"],
            index["qualified_pair"]["vehicle_resource_id"],
        ) == resource


@pytest.mark.parametrize("field", ["sha256", "source_content_sha256", "receipt_sha256"])
def test_catalog_projection_rejects_mismatched_package_or_receipt(field: str) -> None:
    root = Path(__file__).parents[2] / "app/desktop/src-tauri/resources/default-assets"
    index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    pair = deepcopy(index["qualified_pair"])
    target = pair if field == "receipt_sha256" else pair["packages"][0]
    target[field] = "0" * 64
    with pytest.raises(ValueError, match="MAP_CATALOG_.*BINDING_INVALID"):
        project_map_resource(
            get_map_resource(pair["resource_id"]), root, [pair], pair["vehicle_resource_id"]
        )


def test_rmf_source_is_detected_without_executing_project_code(tmp_path) -> None:
    source = tmp_path / "clinic.building.yaml"
    source.write_text(
        "name: clinic\ncoordinate_system: cartesian_meters\nlevels:\n"
        "  L1:\n    elevation: 0\n    vertices:\n"
        "      - [0, 0, 0, origin]\n      - [10, 0, 0, east]\n"
        "    walls: [[0, 1, {}]]\n    floors: []\n    lanes: [[0, 1, {}]]\n",
        encoding="utf-8",
    )
    detection = detect_asset_source(source, "rmf-building-map")
    assert detection.adapter_id == "open-rmf.building-map"
    assert detection.asset_kind == "map"
    assert detection.can_normalize_locally is True
    assert detection.required_inputs == []

    archive = tmp_path / "clinic.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("clinic/clinic.building.yaml", source.read_bytes())
    packaged = detect_asset_source(archive, "rmf-building-map-package")
    assert packaged.adapter_id == "open-rmf.building-map"
    assert packaged.confidence == "exact"

    adapters = {entry["adapter_id"]: entry for entry in source_adapter_catalog()}
    assert adapters["open-rmf.building-map"]["availability"] == "builtin"


def test_rmf_compound_suffix_survives_quarantine_and_process(tmp_path) -> None:
    downloaded = tmp_path / "downloaded.yaml"
    downloaded.write_text(
        "name: clinic\ncoordinate_system: cartesian_meters\nlevels:\n"
        "  L1:\n    elevation: 0\n    vertices:\n"
        "      - [0, 0, 0, origin]\n      - [10, 0, 0, east]\n"
        "    walls: [[0, 1, {}]]\n    floors: []\n    lanes: [[0, 1, {}]]\n",
        encoding="utf-8",
    )
    service = AssetImportService(AppStore(tmp_path / "store"))
    created = service.create(
        source=downloaded,
        source_name="clinic.building.yaml",
        source_format="rmf-building-map",
        expected_kind="map",
    )
    processed = service.process(created["job_id"])
    assert processed["state"] == "needs_input"
    assert processed["required_inputs"] == ["qualification_evidence"]
    assert processed["source_adapter_id"] == "open-rmf.building-map"
    assert processed["detected_source_format"] == "rmf-building-map"


def test_map_resource_catalog_api_is_loopback_token_protected(tmp_path) -> None:
    token = "c" * 64
    client = TestClient(create_app(store=AppStore(tmp_path), token=token))
    assert client.get("/v1/map-resource-catalog").status_code == 401
    response = client.get(
        "/v1/map-resource-catalog",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    resources = response.json()["resources"]
    assert len(resources) == 6
    assert {resource["resource_id"] for resource in resources} == {
        "dronedream-school-map",
        "dronedream-meilahti-hospital-map",
        "dronedream-kalasatama-waterfront-map",
        "dronedream-vuosaari-harbour-map",
        "dronedream-suomenlinna-map",
        "dronedream-uutela-coastal-forest-map",
    }
