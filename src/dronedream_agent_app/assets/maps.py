"""Reviewed maps and their build-time package bindings."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from dronedream_agent_app import PACKAGE_ROOT


def _load_resources() -> tuple[dict[str, object], ...]:
    """Load the complete catalog shipped as package data."""

    path = PACKAGE_ROOT / "maps.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "dronedream.generated-map-resources.v1":
        raise ValueError("GENERATED_MAP_RESOURCE_SCHEMA_INVALID")
    resources = payload.get("resources")
    if (
        not isinstance(resources, list)
        or not resources
        or any(
            not isinstance(resource, dict) or not resource.get("resource_id")
            for resource in resources
        )
        or len({resource["resource_id"] for resource in resources}) != len(resources)
    ):
        raise ValueError("GENERATED_MAP_RESOURCE_LIST_INVALID")
    return tuple(deepcopy(resource) for resource in resources)


_RESOURCES = _load_resources()


def map_resource_catalog() -> dict[str, object]:
    """Return detached catalog data so callers cannot mutate the registry."""

    return {
        "schema_version": "dronedream.map-resource-catalog.v1",
        "catalog_revision": "2026-12-03",
        "resources": deepcopy(list(_RESOURCES)),
    }


def get_map_resource(resource_id: str) -> dict[str, object]:
    """Resolve one reviewed built-in map and reject unknown identifiers."""

    for resource in _RESOURCES:
        if resource["resource_id"] == resource_id:
            return deepcopy(resource)
    raise KeyError(resource_id)


def project_map_resource(
    resource: dict, bundle_root: Path, pairs: list[dict], vehicle_id: str
) -> dict:
    """Project package facts for a build; this never grants runtime admission."""
    from dronedream_agent_core.asset_packages import open_verified_ddpkg
    from dronedream_agent_core.pair_qualification import AssetPairQualificationReceipt

    prefix = "dronedream://default-assets/"
    matches = [
        (pair, package)
        for pair in pairs
        if pair.get("resource_id") == resource["resource_id"]
        and pair.get("vehicle_resource_id") == vehicle_id
        for package in pair["packages"]
        if package.get("kind") == "map"
    ]
    if len(matches) != 1:
        raise ValueError("MAP_CATALOG_PACKAGE_BINDING_INVALID")
    pair, package = matches[0]
    filename = package["file"]
    if Path(filename).name != filename:
        raise ValueError("MAP_CATALOG_PACKAGE_PATH_INVALID")
    result = deepcopy(resource)
    with open_verified_ddpkg(bundle_root / filename) as (archive, inspected):
        position = archive.fp.tell()
        archive.fp.seek(0)
        digest = hashlib.file_digest(archive.fp, "sha256").hexdigest()
        archive.fp.seek(position)
        manifest = inspected.manifest
        binding = manifest.qualification
        evidence_path = f"evidence/qualification/{pair['qualification_id']}.json"
        if (
            digest != package["sha256"]
            or manifest.asset_kind != "map"
            or manifest.asset_id != package["asset_id"]
            or manifest.content_sha256 != package["content_sha256"]
            or binding is None
            or binding.maturity != "qualified"
            or binding.evidence_paths != [evidence_path]
        ):
            raise ValueError("MAP_CATALOG_PACKAGE_BINDING_INVALID")
        raw_receipt = archive.read(evidence_path)
        receipt = AssetPairQualificationReceipt.model_validate_json(raw_receipt)
        if (
            hashlib.sha256(raw_receipt).hexdigest() != pair["receipt_sha256"]
            or receipt.qualification_id != pair["qualification_id"]
            or receipt.map_asset_id != manifest.asset_id
            or receipt.map_content_sha256 != package["source_content_sha256"]
            or receipt.environment_versions != binding.environment_versions
        ):
            raise ValueError("MAP_CATALOG_RECEIPT_BINDING_INVALID")
        summary = json.loads(archive.read("normalized/map/gazebo/summary.json"))
        semantic = json.loads(archive.read("normalized/map/gazebo/semantic.json"))
        analysis = result["analysis"]
        for key in (
            "bounds_m",
            "building_count",
            "collision_primitive_count",
            "visual_primitive_count",
            "resolution_m",
            "building_handoff_count",
            "forest_region_count",
            "tree_collision_count",
            "road_edge_count",
            "road_node_count",
        ):
            analysis.pop(key, None)
            if key in summary:
                analysis[key] = summary[key]
        analysis["asset_id"] = manifest.asset_id
        analysis["coordinate_frame"] = semantic["coordinate_frame"]
        result["source"]["expected_sha256"] = digest
        result["source"]["location"] = prefix + filename
        result["readiness"]["qualification_id"] = receipt.qualification_id
    return result


def refresh_map_catalog(bundle_root: Path, catalog_path: Path | None = None) -> None:
    """Refresh reviewed entries after promotion, preserving editorial/license fields."""
    path = catalog_path or PACKAGE_ROOT / "maps.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    index = json.loads((bundle_root / "index.json").read_text(encoding="utf-8"))
    pairs = index["qualified_pairs"]
    promoted = {pair["resource_id"] for pair in pairs}
    catalog["resources"] = [
        project_map_resource(
            resource, bundle_root, pairs, index["qualified_pair"]["vehicle_resource_id"]
        )
        if resource["resource_id"] in promoted
        else resource
        for resource in catalog["resources"]
    ]
    catalog.pop("generated_at", None)
    catalog["source_index_sha256"] = hashlib.sha256(
        (bundle_root / "index.json").read_bytes()
    ).hexdigest()
    path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
