"""Release pin migration fixtures are synthetic and do not certify real flight."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_qualification_boundaries import _prepared_pair

from dronedream_agent_app.assets.importer import AssetImportService
from dronedream_agent_app.server import create_app
from dronedream_agent_app.storage import AppStore, AssetImportError
from dronedream_agent_core.asset_packages import inspect_ddpkg
from dronedream_agent_core.pair_qualification import bind_qualification_receipt


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _release(tmp_path):
    """Write a genuinely parsed tiny package pair plus two explicit predecessor IDs."""
    source, _, _, receipt = _prepared_pair(tmp_path)
    resources = tmp_path / "resources"
    bundle = resources / "default-assets"
    bundle.mkdir(parents=True)
    packages = []
    for kind, archive in (("map", source), ("vehicle", tmp_path / "vehicle.ddpkg")):
        target = bind_qualification_receipt(
            source_archive=archive, destination_archive=bundle / f"{kind}.ddpkg", receipt=receipt
        )
        manifest = inspect_ddpkg(target).manifest
        packages.append(
            {
                "kind": kind,
                "file": target.name,
                "asset_id": manifest.asset_id,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "content_sha256": manifest.content_sha256,
                "source_content_sha256": getattr(receipt, f"{kind}_content_sha256"),
            }
        )
    evidence = next(
        f for f in manifest.files if f.path.endswith(f"/{receipt.qualification_id}.json")
    )
    pair = {
        "schema_version": "dronedream.bundled-qualified-pair.v1",
        "qualification_id": receipt.qualification_id,
        "receipt_sha256": evidence.sha256,
        "packages": packages,
    }
    previous = [
        {
            "qualification_id": "asset-qualification-" + str(n) * 24,
            **{
                f"{kind}{suffix}_content_sha256": _digest(f"{n}:{kind}:{suffix}")
                for kind in ("map", "vehicle")
                for suffix in ("", "_source")
            },
        }
        for n in (1, 2)
    ]
    index = {
        "schema_version": "dronedream.bundled-assets.v2",
        "qualified_pair": pair,
        "superseded_qualified_pairs": previous,
    }
    (bundle / "index.json").write_text(json.dumps(index), encoding="utf-8")
    official = resources / "official-plugins"
    official.mkdir()
    (official / "index.json").write_text(
        json.dumps(
            {
                "schema_version": "dronedream.official-plugin-index.v1",
                "plugins": [],
            }
        ),
        encoding="utf-8",
    )
    return resources, index


def test_migrations_reappear_after_pruning_and_restarting_without_touching_custom_pins(tmp_path):
    resources, index = _release(tmp_path)
    bundle = resources / "default-assets"
    packages = {p["kind"]: p for p in index["qualified_pair"]["packages"]}
    store = AppStore(tmp_path / "store")
    old = index["superseded_qualified_pairs"][0]
    historical = store.create_thread("old browser task", "openai/gpt-4.1", "en-US")
    custom = store.create_thread("custom version", "openai/gpt-4.1", "en-US")
    for thread, digest in ((historical, old["map_content_sha256"]), (custom, _digest("custom"))):
        store.patch_thread(
            thread["thread_id"],
            {
                "selected_map_id": packages["map"]["asset_id"],
                "selected_map_content_sha256": digest,
            },
        )
    service = AssetImportService(store)
    service.seed_bundled_sources(bundle)
    migrations = service.bundled_asset_migrations()
    assert len(migrations) == 10  # two historical source/results per kind, plus current source.
    assert {m["index_sha256"] for m in migrations} == {
        hashlib.sha256((bundle / "index.json").read_bytes()).hexdigest()
    }
    assert {m["receipt_sha256"] for m in migrations} == {index["qualified_pair"]["receipt_sha256"]}
    for kind in ("map", "vehicle"):
        expected = {packages[kind]["source_content_sha256"]}
        for predecessor in index["superseded_qualified_pairs"]:
            expected.update(
                (
                    predecessor[f"{kind}_content_sha256"],
                    predecessor[f"{kind}_source_content_sha256"],
                )
            )
        actual = [m for m in migrations if m["kind"] == kind]
        assert {m["from_content_sha256"] for m in actual} == expected
        assert {m["to_content_sha256"] for m in actual} == {packages[kind]["content_sha256"]}
        assert all(m["asset_id"] == packages[kind]["asset_id"] for m in actual)
    assert (
        store.get_thread(historical["thread_id"])["selected_map_content_sha256"]
        == (packages["map"]["content_sha256"])
    )
    assert store.get_thread(custom["thread_id"])["selected_map_content_sha256"] == _digest("custom")
    assert all(m["from_content_sha256"] != _digest("custom") for m in migrations)
    with pytest.raises(KeyError):
        store.get_asset_version(packages["map"]["asset_id"], old["map_content_sha256"])
    store.close()
    reopened = AppStore(tmp_path / "store")
    restarted = AssetImportService(reopened)
    restarted.seed_bundled_sources(bundle)
    assert restarted.bundled_asset_migrations() == migrations
    # Callers receive copies, not mutable authority for future bootstrap responses.
    migrations[0]["to_content_sha256"] = _digest("unknown")
    assert restarted.bundled_asset_migrations()[0] != migrations[0]
    reopened.close()


@pytest.mark.parametrize("invalidated", ["missing-target", "changed-receipt", "not-qualified"])
def test_migrations_require_current_installed_qualified_pair(tmp_path, invalidated):
    resources, index = _release(tmp_path)
    store = AppStore(tmp_path / "store")
    service = AssetImportService(store)
    service.seed_bundled_sources(resources / "default-assets")
    assert service.bundled_asset_migrations()
    package = index["qualified_pair"]["packages"][0]
    version = store.get_asset_version(package["asset_id"], package["content_sha256"])
    if invalidated == "changed-receipt":
        path = version["manifest"]["qualification"]["evidence_paths"][0]
        (Path(version["bundle_root"]) / path).write_bytes(b"not the qualified receipt")
    else:
        query = (
            "DELETE FROM asset_versions WHERE asset_id=? AND content_sha256=?"
            if invalidated == "missing-target"
            else (
                "UPDATE asset_versions SET maturity='visual_only' "
                "WHERE asset_id=? AND content_sha256=?"
            )
        )
        store._connection.execute(query, (package["asset_id"], package["content_sha256"]))
        store._connection.commit()
    assert service.bundled_asset_migrations() == []
    store.close()


def test_invalid_index_cannot_reuse_previous_migration_authority(tmp_path):
    resources, _ = _release(tmp_path)
    bundle = resources / "default-assets"
    store = AppStore(tmp_path / "store")
    service = AssetImportService(store)
    service.seed_bundled_sources(bundle)
    assert service.bundled_asset_migrations()
    (bundle / "index.json").write_text("[]", encoding="utf-8")
    with pytest.raises(AssetImportError, match="BUNDLED_ASSET_INDEX_INVALID"):
        service.seed_bundled_sources(bundle)
    assert service.bundled_asset_migrations() == []
    store.close()


def test_bootstrap_publishes_migrations_from_verified_release_only(tmp_path):
    resources, index = _release(tmp_path)
    store = AppStore(tmp_path / "store")
    token = "b" * 64
    client = TestClient(create_app(store=store, token=token, resource_root=resources))
    response = client.get("/v1/bootstrap", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    records = response.json()["bundled_asset_migrations"]
    assert len(records) == 10
    assert all(m["schema_version"] == "dronedream.bundled-asset-migration.v1" for m in records)
    assert all(
        m["qualification_id"] == index["qualified_pair"]["qualification_id"] for m in records
    )
    assert all(m["from_content_sha256"] != m["to_content_sha256"] for m in records)
    store.close()


def _catalog(tmp_path):
    """Use published packages to exercise multiple maps and vehicles, without flying."""
    source = Path(__file__).resolve().parents[2] / "app/desktop/src-tauri/resources/default-assets"
    original = json.loads((source / "index.json").read_bytes())
    pairs = [
        original["qualified_pair"],
        *[
            p
            for p in original["qualified_pairs"]
            if p.get("vehicle_resource_id") == "px4-x500-gimbal"
            and p["resource_id"] in {"dronedream-school-map", "dronedream-vuosaari-harbour-map"}
        ],
    ]
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    previous = []
    for n, pair in enumerate(pairs):
        record = {"qualification_id": f"asset-qualification-{n + 1:024x}"}
        for package in pair["packages"]:
            shutil.copyfile(source / package["file"], bundle / package["file"])
            kind = package["kind"]
            record[f"{kind}_asset_id"] = package["asset_id"]
            record[f"{kind}_content_sha256"] = _digest(f"old:{n}:{kind}")
            record[f"{kind}_source_content_sha256"] = _digest(f"source:{n}:{kind}")
        previous.append(record)
    index = {
        "schema_version": "dronedream.bundled-assets.v3",
        "default_qualification_id": pairs[0]["qualification_id"],
        "qualified_pair": pairs[0],
        "qualified_pairs": pairs,
        "superseded_qualified_pairs": previous,
    }
    (bundle / "index.json").write_text(json.dumps(index), encoding="utf-8")
    return bundle, index


def test_each_retired_pair_migrates_to_its_own_map_and_vehicle(tmp_path):
    bundle, index = _catalog(tmp_path)
    store = AppStore(tmp_path / "store")
    threads = []
    for old in index["superseded_qualified_pairs"]:
        thread = store.create_thread("retained selection", "openai/gpt-4.1", "en-US")
        store.patch_thread(
            thread["thread_id"],
            {
                f"selected_{kind}_{field}": old[f"{kind}_{'asset_id' if field == 'id' else field}"]
                for kind in ("map", "vehicle")
                for field in ("id", "content_sha256")
            },
        )
        threads.append(thread["thread_id"])
    service = AssetImportService(store)
    service.seed_bundled_sources(bundle)
    records = service.bundled_asset_migrations()
    for thread_id, pair, old in zip(
        threads, index["qualified_pairs"], index["superseded_qualified_pairs"], strict=True
    ):
        for package in pair["packages"]:
            kind = package["kind"]
            assert (
                store.get_thread(thread_id)[f"selected_{kind}_content_sha256"]
                == package["content_sha256"]
            )
            matching = [
                r for r in records if r["from_content_sha256"] == old[f"{kind}_content_sha256"]
            ]
            assert len(matching) == 1
            assert matching[0]["qualification_id"] == pair["qualification_id"]
            assert matching[0]["asset_id"] == package["asset_id"]
    store.close()
    reopened = AppStore(tmp_path / "store")
    restarted = AssetImportService(reopened)
    restarted.seed_bundled_sources(bundle)
    assert restarted.bundled_asset_migrations() == records
    reopened.close()


def test_unscoped_multi_pair_history_never_guesses_the_default_target(tmp_path):
    bundle, index = _catalog(tmp_path)
    for old in index["superseded_qualified_pairs"]:
        old.pop("map_asset_id")
        old.pop("vehicle_asset_id")
    (bundle / "index.json").write_text(json.dumps(index), encoding="utf-8")
    store = AppStore(tmp_path / "store")
    service = AssetImportService(store)
    service.seed_bundled_sources(bundle)
    historical = {
        old[f"{kind}_content_sha256"]
        for old in index["superseded_qualified_pairs"]
        for kind in ("map", "vehicle")
    }
    assert not historical.intersection(
        r["from_content_sha256"] for r in service.bundled_asset_migrations()
    )
    store.close()


@pytest.mark.parametrize(
    "damage", ["partial-scope", "unknown-scope", "active-pair", "conflicting-history"]
)
def test_invalid_pair_migrations_are_rejected_before_installing(tmp_path, monkeypatch, damage):
    bundle, index = _catalog(tmp_path)
    old = index["superseded_qualified_pairs"][1]
    if damage == "partial-scope":
        old.pop("vehicle_asset_id")
    elif damage == "unknown-scope":
        old["vehicle_asset_id"] = "unrelated-vehicle"
    elif damage == "active-pair":
        old["qualification_id"] = index["qualified_pairs"][1]["qualification_id"]
    else:
        index["superseded_qualified_pairs"].append(
            {**old, "map_content_sha256": _digest("conflict")}
        )
    (bundle / "index.json").write_text(json.dumps(index), encoding="utf-8")
    store = AppStore(tmp_path / "store")
    service = AssetImportService(store)
    installed = []
    monkeypatch.setattr(
        service, "_seed_bundled_qualified_pair", lambda **kwargs: installed.append(True) or []
    )
    with pytest.raises(AssetImportError, match="BUNDLED_SUPERSEDED_PAIR"):
        service.seed_bundled_sources(bundle)
    assert installed == []
    assert service.bundled_asset_migrations() == []
    store.close()


def test_shared_source_hash_does_not_choose_an_arbitrary_qualified_pair(tmp_path):
    bundle, index = _catalog(tmp_path)
    store = AppStore(tmp_path / "store")
    service = AssetImportService(store)
    service.seed_bundled_sources(bundle)
    records = service.bundled_asset_migrations()
    gimbal = [
        p
        for pair in index["qualified_pairs"][1:]
        for p in pair["packages"]
        if p["kind"] == "vehicle"
    ]
    assert len({p["source_content_sha256"] for p in gimbal}) == 1
    assert len({p["content_sha256"] for p in gimbal}) == 2
    shared = gimbal[0]["source_content_sha256"]
    assert not any(r["from_content_sha256"] == shared for r in records)
    store.close()


def test_retirement_never_prunes_a_version_still_shipped_by_another_pair(tmp_path):
    bundle, index = _catalog(tmp_path)
    old = index["superseded_qualified_pairs"][1]
    retained = next(p for p in index["qualified_pairs"][2]["packages"] if p["kind"] == "vehicle")
    old["vehicle_source_content_sha256"] = retained["content_sha256"]
    (bundle / "index.json").write_text(json.dumps(index), encoding="utf-8")
    store = AppStore(tmp_path / "store")
    service = AssetImportService(store)
    service.seed_bundled_sources(bundle)
    assert (
        store.get_asset_version(retained["asset_id"], retained["content_sha256"])["maturity"]
        == "qualified"
    )
    assert not any(
        r["from_content_sha256"] == retained["content_sha256"]
        for r in service.bundled_asset_migrations()
    )
    store.close()


def test_invalidated_nondefault_pair_withdraws_only_its_own_migrations(tmp_path):
    bundle, index = _catalog(tmp_path)
    store = AppStore(tmp_path / "store")
    service = AssetImportService(store)
    service.seed_bundled_sources(bundle)
    invalid = index["qualified_pairs"][1]
    assert any(
        r["qualification_id"] == invalid["qualification_id"]
        for r in service.bundled_asset_migrations()
    )
    package = invalid["packages"][0]
    store._connection.execute(
        "DELETE FROM asset_versions WHERE asset_id=? AND content_sha256=?",
        (package["asset_id"], package["content_sha256"]),
    )
    store._connection.commit()
    records = service.bundled_asset_migrations()
    assert records
    assert not any(r["qualification_id"] == invalid["qualification_id"] for r in records)
    assert {r["qualification_id"] for r in records} == {
        p["qualification_id"] for p in index["qualified_pairs"] if p != invalid
    }
    store.close()
