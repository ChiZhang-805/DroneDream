"""Exercise actual immutable inputs without a simulator, credentials or flight data."""

import hashlib
import json
import os
import random
import sqlite3
import stat
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from test_asset_packages import _write_package
from test_camera_profile import source_model

from dronedream_agent_app.assets.importer import AssetImportService
from dronedream_agent_app.assets.qualification import AssetQualificationService
from dronedream_agent_app.storage import AppStore
from dronedream_agent_app.storage_maintenance import StorageMaintenanceService, _remove_plain_tree
from dronedream_agent_core import reuse
from dronedream_agent_core.asset_packages import inspect_ddpkg
from dronedream_agent_core.resources import storage as asset_storage
from dronedream_agent_core.resources.storage import (
    export_stored_asset,
    extract_verified_asset,
    verify_stored_asset,
)
from dronedream_agent_core.runtime.world import materialize_runtime_world_plugins
from dronedream_agent_core.sensors.camera_profile import prepare_camera_profile

DATA = b"payload\n" * 4096
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "DroneDream-Workspace"
    (root / "Caches").mkdir(parents=True)
    (root / "AGENTS.md").touch()
    yield root
    reuse.remove_tree(root)


def _file(root, name, payload=DATA):
    p = root / "TestRuns/scenes" / name / "map/normalized/map/gazebo/surface.obj"
    p.parent.mkdir(parents=True)
    p.write_bytes(payload)
    return p


def _share(p, digest=SHA):
    return reuse.reuse(p.parent, [(p, digest)])


def test_rectified_photos_split_when_rebuilt_without_linking_originals(workspace):
    root = workspace / "Models/training/photos"
    original = workspace / "Assets/maps/photos/a.JPG"
    original.parent.mkdir(parents=True)
    original.write_bytes(DATA)
    first, second = (root / scene / "images/a.JPG" for scene in ("campus", "downtown"))
    for path in (first, second):
        path.parent.mkdir(parents=True)
        reuse.write_map(path, original)
    assert first.samefile(second) and not first.samefile(original)
    reuse.write_map(second, b"!" + DATA[1:])
    assert not first.samefile(second)
    assert first.read_bytes() == original.read_bytes() == DATA
    assert second.read_bytes() == b"!" + DATA[1:]
    for name in ("source.json", "training.pt", "views.json"):
        path = first.parent.parent / name
        reuse.write_map(path, DATA)
        assert not first.samefile(path)


def _draft(root, run, member="gazebo/semantic.json"):
    target = root / "TestRuns/scenes" / run / "candidate" / member
    target.parent.mkdir(exist_ok=True, parents=True)
    return target


@pytest.mark.parametrize(
    "member",
    [
        "navigation-graph.json",
        "gazebo/semantic.json",
        "gazebo/traversability.json",
        "gazebo/collision-primitives.json",
        "gazebo/meshes/ground.obj",
        "gazebo/materials/textures/live.png",
        "gazebo/gaussians/scene.ply",
        "gazebo/meshes/校园-地形.obj",
    ],
)
def test_only_changed_map_member_splits(workspace, member):
    original = workspace / "source"
    original.write_bytes(DATA)
    first = _draft(workspace, "a", member)
    second = _draft(workspace, "b", member)
    reuse.write_map(first, original)
    reuse.write_map(second, DATA)
    assert first.samefile(second) and not original.samefile(first)
    before = first.stat()
    reuse.write_map(second, DATA)
    assert os.path.samestat(before, second.stat())
    assert second.stat().st_mtime_ns == before.st_mtime_ns
    original.write_bytes(b"editable")
    assert first.read_bytes() == DATA
    reuse.write_map(second, b"!" + DATA[1:])
    assert not first.samefile(second)
    assert first.read_bytes() == DATA and not first.stat().st_mode & 0o222
    assert second.read_bytes() == b"!" + DATA[1:]
    reuse.write_map(second, DATA)
    assert first.samefile(second)
    assert original.read_bytes() == b"editable"


def test_draft_write_failure_preserves_previous_snapshot(workspace, monkeypatch):
    a, b = [_draft(workspace, run) for run in ("a", "b")]
    for target in (a, b):
        reuse.write_map(target, DATA)

    def fail(*args):
        raise PermissionError("in use")

    monkeypatch.setattr(reuse, "_replace_draft", fail)
    with pytest.raises(PermissionError):
        reuse.write_map(b, b"changed")
    assert a.samefile(b) and a.read_bytes() == DATA
    assert not list(b.parent.glob(".draft-*"))
    assert not a.stat().st_mode & 0o222


def test_ground_map_repeat_and_shrinking_edit(workspace):
    path = workspace / "TestRuns/scenes/ground"
    a, b = [path / run / "map/gazebo/semantic.json" for run in ("a", "b")]
    for p in (a, b):
        p.parent.mkdir(parents=True)
        reuse.write_map(p, DATA)
    assert a.samefile(b)
    reuse.write_map(b, b"{}")
    assert b.read_bytes() == b"{}" and a.read_bytes() == DATA
    assert not a.samefile(b) and b.stat().st_mode & 0o222


def test_legacy_package_builder_never_rewrites_supplied_map(workspace, monkeypatch):
    from test_asset_builder import _load_builder

    builder = _load_builder()
    assets = Path(__file__).resolve().parents[2] / "app/desktop/src-tauri/resources/default-assets"
    with zipfile.ZipFile(assets / "school-map.ddpkg") as bundle:
        raw = bundle.read("normalized/map/gazebo/semantic.json") + b"   "
    source = _draft(workspace, "run")
    witness = _draft(workspace, "other")
    for path in (source, witness):
        reuse.write_map(path, raw)
    assert source.samefile(witness)
    assert builder._current_map_contract(source)["scene_id"] == "kumpula-campus"
    graph = workspace / "graph.json"
    graph.write_bytes(b"{}")
    args = [
        "build-assets.py",
        "--run-dir",
        str(workspace),
        "--map-source",
        str(source.parent),
        "--map-graph",
        str(graph),
        "--vehicle-source",
        str(workspace),
        "--controller-params",
        str(graph),
        "--output",
        str(workspace / "output"),
        "--gazebo-version",
        "test",
        "--ros-distribution",
        "test",
        "--px4-commit",
        "test",
        "--runtime-manifest-sha256",
        "0" * 64,
    ]
    monkeypatch.setattr(sys, "argv", args)

    def stop_at_vehicle(*args):
        raise RuntimeError("vehicle unavailable")

    monkeypatch.setattr(builder, "_stage_current_vehicle", stop_at_vehicle)
    with pytest.raises(RuntimeError, match="vehicle unavailable"):
        builder.main()
    assert source.samefile(witness) and source.read_bytes() == raw


def test_draft_falls_back_without_links_and_can_edit_without_index(workspace, monkeypatch):
    a, b = [_draft(workspace, run) for run in ("a", "b")]
    reuse.write_map(a, DATA)

    def unsupported(*args, **kwargs):
        raise OSError("unsupported filesystem")

    monkeypatch.setattr(reuse.os, "link", unsupported)
    reuse.write_map(b, DATA)
    assert b.read_bytes() == DATA and not b.samefile(a)
    (workspace / "Caches/reuse.db").unlink()
    reuse.write_map(a, b"tiny")
    assert a.read_bytes() == b"tiny" and b.read_bytes() == DATA


def test_drafts_exclude_sources_and_release_files(workspace):
    shared = _draft(workspace, "run")
    reuse.write_map(shared, DATA)
    for parent in (
        "Build/Release-Staging/prepared-maps",
        "Build/CityMaps/example",
        "TestRuns/scenes/candidate/extracted",
        "TestRuns/scenes/candidate/asset-versions",
    ):
        target = workspace / parent / "gazebo/semantic.json"
        target.parent.mkdir(parents=True)
        reuse.write_map(target, DATA)
        assert not shared.samefile(target) and target.stat().st_mode & 0o222
        target.write_bytes(b"standalone")
        assert shared.read_bytes() == DATA


def test_map_builder_reuses_only_frozen_outputs(workspace):
    from test_asset_builder import _bundled_graph, _load_builder

    builder = _load_builder("build-helsinki.py")
    source = workspace / "Build/CityMaps/sample"
    (source / "gazebo").mkdir(parents=True)
    graph = _bundled_graph()
    (source / "navigation-graph.json").write_bytes(json.dumps(graph).encode())
    member = "gazebo/semantic.json"
    (source / member).write_bytes(DATA)
    a, b = [workspace / "Build" / run / "prepared-maps/sample" for run in ("a", "b")]
    for output in (a, b):
        builder.prepare_map_source(source, output)
    assert (a / member).samefile(b / member)
    assert not (a / member).samefile(source / member)
    reuse.write_map(a / member, b"private")
    assert (b / member).read_bytes() == DATA == (source / member).read_bytes()


def test_new_runs_are_independent_of_index_and_previous_run(workspace):
    first, second, third = [_file(workspace, name) for name in ("a", "b", "c")]
    assert _share(first) == 0
    assert _share(second) == len(DATA)
    assert first.samefile(second)
    _remove_plain_tree(second.parent)
    assert first.read_bytes() == DATA and not first.stat().st_mode & 0o222
    assert _share(third) == len(DATA)
    (workspace / "Caches/reuse.db").unlink()
    assert first.samefile(third) and third.read_bytes() == DATA
    reuse.unlink_input(first)
    assert third.stat().st_nlink == 1 and not third.stat().st_mode & 0o222


def test_same_profile_versions_export_and_reimport(workspace, monkeypatch):
    # A real profile is separate from the cross-experiment cache.
    profile = workspace / "profiles/one"
    world = b'<sdf version="1.10"><world name="test"/></sdf>' + b" " * len(DATA)
    with closing(AppStore(profile)) as db:
        service = AssetImportService(db)
        installed = []
        copies = []
        copy_stream = asset_storage.copy_indexed_asset_stream

        def track_copy(source, target, entry):
            copies.append(entry.path)
            return copy_stream(source, target, entry)

        monkeypatch.setattr(asset_storage, "copy_indexed_asset_stream", track_copy)
        for i in range(2):
            src = workspace / f"{i}.ddpkg"
            _write_package(src, world=world, provenance_source_sha256=str(i + 1) * 64)
            package = inspect_ddpkg(src)
            folder = service._promote(src, package, str(i))
            verify_stored_asset(folder, package.manifest)
            installed.append(folder)
        a, b = installed
        assert copies.count("normalized/world.sdf") == 1
        assert a != b and (a / "normalized/world.sdf").samefile(b / "normalized/world.sdf")
        assert not (a / "manifest.json").samefile(b / "manifest.json")
        _remove_plain_tree(a)
        verify_stored_asset(b, package.manifest)
        archive = export_stored_asset(
            b,
            workspace / "export.ddpkg",
            expected_asset_id=package.manifest.asset_id,
            expected_content_sha256=package.manifest.content_sha256,
        )
        output = workspace / "editable"
        output.mkdir()
        extract_verified_asset(archive, output, inspect_ddpkg(archive))
        (output / "normalized/world.sdf").write_bytes(b"changed")
        verify_stored_asset(b, package.manifest)


def test_camera_and_world_resources(workspace):
    models = workspace / "models"
    bundle = models / "OakD-Lite"
    (bundle / "meshes").mkdir(parents=True)
    original = source_model()
    (bundle / "model.sdf").write_bytes(original)
    mesh = bundle / "meshes/camera.dae"
    mesh.write_bytes(DATA)
    textures = workspace / "materials/textures"
    textures.mkdir(parents=True)
    (textures / "scene.jpg").write_bytes(DATA)
    world = workspace / "world.sdf"
    world.write_text('<sdf><world name="test"/></sdf>')
    config = workspace / "server.config"
    config.write_text(
        '<server_config><plugins><plugin name="p" filename="p"/></plugins></server_config>'
    )
    a, b = [workspace / "TestRuns/software/mission" / x for x in ("a", "b")]
    for run in (a, b):
        prepare_camera_profile(
            source_models=models,
            output=run / "camera-profile",
            expected_source_sha256=hashlib.sha256(original).hexdigest(),
        )
        materialize_runtime_world_plugins(
            world_sdf=world, server_config=config, output=run / "runtime-world"
        )
    for suffix in (
        "camera-profile/models/OakD-Lite/meshes/camera.dae",
        "runtime-world/materials/textures/scene.jpg",
    ):
        assert (a / suffix).samefile(b / suffix) and not (a / suffix).samefile(mesh)
    assert not (a / "runtime-world/world.sdf").samefile(b / "runtime-world/world.sdf")
    assert not (a / "camera-profile/camera-profile.json").samefile(
        b / "camera-profile/camera-profile.json"
    )
    mesh.write_bytes(b"editable")
    assert (b / "camera-profile/models/OakD-Lite/meshes/camera.dae").read_bytes() == DATA


def test_wheels_development_only(workspace):
    def build(name, dev=True):
        runtime = workspace / "Build" / name / "runtime"
        (runtime / "wheels").mkdir(parents=True)
        wheel = runtime / "wheels/demo.whl"
        wheel.write_bytes(DATA)
        (runtime / "runtime-manifest.json").write_text(
            json.dumps(
                dict(
                    development_only=dev,
                    files=[dict(path="wheels/demo.whl", sha256=SHA, bytes=len(DATA))],
                )
            )
        )
        reuse.reuse_wheels(runtime)
        return wheel

    a, b = build("a"), build("b")
    assert a.samefile(b)
    assert not a.samefile(build("Release-Staging/candidate"))
    assert not a.samefile(build("release", False))


def test_unavailable_cache_or_links_leave_complete_files(workspace, monkeypatch):
    a, b, c = [_file(workspace, name) for name in ("a", "b", "c")]
    _share(a)

    def refused(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(os, "link", refused)
    assert not _share(b) and b.read_bytes() == DATA and not a.samefile(b)
    (workspace / "Caches/reuse.db").write_bytes(b"corrupt")
    assert not _share(c) and c.read_bytes() == DATA


def test_volume_serial_width_only_affects_windows_index_hints(workspace):
    a, b = [_file(workspace, name) for name in ("a", "b")]
    _share(a)
    s = a.stat()
    other = s.st_dev & 0xFFFFFFFF if s.st_dev >= 1 << 32 else s.st_dev + (1 << 32)
    identity = f"{other}:{s.st_ino}:{s.st_mtime_ns}"
    assert not reuse._matches_hint(s, f"{other ^ 1}:{s.st_ino}:{s.st_mtime_ns}")
    assert not reuse._matches_hint(s, f"{other}:{s.st_ino + 1}:{s.st_mtime_ns}")
    assert not reuse._matches_hint(s, f"{other}:{s.st_ino}:{s.st_mtime_ns + 1}")
    assert not reuse._matches_hint(s, f"{other + (1 << 64)}:{s.st_ino}:{s.st_mtime_ns}")
    with closing(sqlite3.connect(workspace / "Caches/reuse.db")) as db, db:
        db.execute("update refs set identity = ?", (identity,))
    _share(b)
    assert a.samefile(b) == (os.name == "nt")


def test_stale_index_and_wrong_bytes_never_alias(workspace):
    a, b, c = [_file(workspace, name) for name in ("a", "b", "c")]
    _share(a)
    s = a.stat()
    a.chmod(stat.S_IREAD | stat.S_IWRITE)
    a.write_bytes(b"x" * len(DATA))
    os.utime(a, ns=(s.st_atime_ns, s.st_mtime_ns))
    a.chmod(stat.S_IREAD)
    assert not _share(b) and not a.samefile(b)
    assert not _share(c, "a" * 64) and not c.samefile(b)
    assert b.read_bytes() == c.read_bytes() == DATA


def test_outside_paths_and_database_links_are_ignored(workspace):
    a = _file(workspace, "a")
    b = _file(workspace, "b")
    _share(a)
    with closing(sqlite3.connect(workspace / "Caches/reuse.db")) as db, db:
        db.execute(
            "update refs set path = '../TestRuns/scenes/a/map/normalized/map/gazebo/surface.obj'"
        )
    assert not _share(b)
    outsider = workspace / "unrelated"
    outsider.write_bytes(DATA)
    (workspace / "Caches/reuse.db").unlink()
    os.link(outsider, workspace / "Caches/reuse.db")
    assert not _share(_file(workspace, "c"))
    assert outsider.read_bytes() == DATA


def test_concurrent_runs(workspace):
    files = [_file(workspace, str(i)) for i in range(8)]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(_share, files))
    assert all(f.read_bytes() == DATA for f in files)
    assert len({f.stat().st_ino for f in files}) < len(files)


@pytest.mark.parametrize("retained", [False, True])
def test_cleanup_counts_only_the_last_link(workspace, retained):
    profile = workspace / "profile"
    stage = profile / "remote-asset-staging"
    a, b = stage / "a", stage / "b"
    a.mkdir(parents=True)
    b.mkdir()
    (a / "first").write_bytes(DATA)
    os.link(a / "first", b / "second")
    if retained:
        os.link(a / "first", profile / "keep")
    (a / "first").chmod(stat.S_IREAD)
    os.utime(a, (1000000000, 1000000000))
    os.utime(b, (1000000000, 1000000000))
    service = StorageMaintenanceService(profile)
    expected = 0 if retained else len(DATA)
    assert service.inspect()["reclaimable_bytes"] == expected
    result = service.clean()
    assert result["removed_count"] == 2 and result["removed_bytes"] == expected
    if retained:
        assert not (profile / "keep").stat().st_mode & 0o222


def test_repeat_qualification_inputs_share_without_merging_results(workspace):
    payload = random.Random(30).randbytes(48000).hex().encode()
    source = workspace / "source.ddpkg"
    _write_package(source, world=b"<sdf><!--" + payload + b"--></sdf>")
    inspected = inspect_ddpkg(source)
    version = workspace / "version"
    version.mkdir()
    extract_verified_asset(source, version, inspected)
    profile = workspace / "profile"
    inputs = []
    for run in ("one", "two"):
        folder = profile / "asset-qualifications/job" / run / "inputs"
        p = AssetQualificationService._archive_version(
            version,
            folder / "map.ddpkg",
            expected_asset_id=inspected.manifest.asset_id,
            expected_content_sha256=inspected.manifest.content_sha256,
        )
        assert inspect_ddpkg(p) == inspected
        reuse.reuse(folder, [(p, "")], profile=profile, kind="archive")
        inputs.append(p)
    assert inputs[0].samefile(inputs[1]) and not inputs[0].samefile(source)
    _remove_plain_tree(inputs[0].parent)
    assert inspect_ddpkg(inputs[1]) == inspected


def test_no_cross_profile_or_release_links(workspace):
    files = []
    for name in ("north", "south"):
        profile = workspace / name
        directory = profile / "asset-versions/map/campus/hash/normalized"
        directory.mkdir(parents=True)
        mesh = directory / "surface.obj"
        mesh.write_bytes(DATA)
        reuse.reuse(directory, [(mesh, SHA)], profile=profile)
        files.append(mesh)
    assert not files[0].samefile(files[1])
    assert files[0].read_bytes() == files[1].read_bytes() == DATA


def test_link_replacement_failure_leaves_no_temporary_name(workspace, monkeypatch):
    a, b = _file(workspace, "first"), _file(workspace, "second")
    _share(a)

    def deny(*args, **kwargs):
        raise PermissionError("destination busy")

    monkeypatch.setattr(os, "replace", deny)
    assert not _share(b)
    assert a.read_bytes() == b.read_bytes() == DATA and not a.samefile(b)
    assert list(b.parent.iterdir()) == [b]


def test_no_alias_after_candidate_or_target_redirect(workspace):
    a, b = _file(workspace, "first"), _file(workspace, "second")
    _share(a)
    rogue = workspace / "external"
    rogue.write_bytes(DATA)
    old = b.parent / "redirect.obj"
    try:
        old.symlink_to(rogue)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    assert not _share(old)
    assert rogue.stat().st_mode & stat.S_IWUSR and rogue.stat().st_nlink == 1
    assert b.stat().st_nlink == 1
