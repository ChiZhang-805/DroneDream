from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest


def _load_builder(script: str = "build-assets.py") -> ModuleType:
    source = Path(__file__).resolve().parents[2] / "scripts/maps" / script
    spec = importlib.util.spec_from_file_location("default_asset_builder", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("default asset builder could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _navigation_fixture(tmp_path, graph, script):
    raw = json.dumps(graph).encode()
    (tmp_path / "navigation-graph.json").write_bytes(raw)
    package = tmp_path / "map.ddpkg"
    with zipfile.ZipFile(package, "w") as bundle:
        bundle.writestr("normalized/map/navigation-graph.json", raw)
    builder = _load_builder(script)
    return (
        (lambda: builder._navigation_evidence_sha256(tmp_path))
        if script == "build-assets.py"
        else (lambda: builder.navigation_evidence_sha256(package))
    )


def _bundled_graph():
    package = (Path(__file__).resolve().parents[2]
               / "app/desktop/src-tauri/resources/default-assets/school-map.ddpkg")
    with zipfile.ZipFile(package) as bundle:
        return json.loads(bundle.read("normalized/map/navigation-graph.json"))


@pytest.mark.parametrize("script", ["build-assets.py", "build-helsinki.py"])
def test_builders_retain_navigation_source_identity(tmp_path, script):
    graph = _bundled_graph()
    expected = {edge["evidence_sha256"] for edge in graph["edges"]}
    assert len(expected) == 1
    assert _navigation_fixture(tmp_path, graph, script)() == expected.pop()


@pytest.mark.parametrize("script", ["build-assets.py", "build-helsinki.py"])
@pytest.mark.parametrize("fault", ["empty", "non-list", "bad-edge", "missing", "invalid", "mixed"])
def test_builders_reject_incomplete_navigation_evidence(tmp_path, script, fault):
    graph = _bundled_graph()
    if fault == "empty":
        graph["edges"] = []
    elif fault == "non-list":
        graph["edges"] = None
    elif fault == "bad-edge":
        graph["edges"].append(None)
    elif fault == "missing":
        graph["edges"][0].pop("evidence_sha256")
    elif fault == "invalid":
        for edge in graph["edges"]:
            edge["evidence_sha256"] = "not-a-digest"
    else:
        graph["edges"][0]["evidence_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        _navigation_fixture(tmp_path, graph, script)()


@pytest.mark.parametrize("claimed_flight", [False, True])
def test_map_preparation_does_not_invent_missing_flight_evidence(tmp_path, claimed_flight):
    builder = _load_builder("build-helsinki.py")
    source = tmp_path / "source"
    source.mkdir()
    graph = _bundled_graph()
    for edge in graph["edges"]:
        edge["qualification"] = "flight-verified" if claimed_flight else "geometry-derived"
        edge["evidence_sha256"] = None
    raw = json.dumps(graph).encode()
    (source / "navigation-graph.json").write_bytes(raw)
    output = tmp_path / "output"
    if claimed_flight:
        with pytest.raises(ValueError):
            builder.prepare_map_source(source, output)
    else:
        builder.prepare_map_source(source, output)
        result = json.loads((output / "navigation-graph.json").read_bytes())
        assert {edge["qualification"] for edge in result["edges"]} == {"geometry-derived"}
        assert {edge["evidence_sha256"] for edge in result["edges"]} == {
            hashlib.sha256(raw).hexdigest()}
    assert (source / "navigation-graph.json").read_bytes() == raw


def test_map_bundle_preserves_edge_evidence_across_an_unrelated_flight(tmp_path, monkeypatch):
    builder = _load_builder()
    source, run, output = (tmp_path / name for name in ("source", "run", "output"))
    source.mkdir()
    run.mkdir()
    (source / "summary.json").write_text('{}')
    (run / "asset-qualification-inputs.json").write_text('{}')
    (run / "mission_evidence.json").write_text('{"distinct":"qualification flight"}')
    graph = _bundled_graph()
    graph_path = tmp_path / "navigation-graph.json"
    graph_path.write_text(json.dumps(graph))
    monkeypatch.setattr(builder, "_validate_ground_route_graph", lambda **_: None)
    monkeypatch.setattr(builder, "_qualification_receipt", lambda *_: {})
    monkeypatch.setattr(builder, "_copy_qualification_evidence", lambda *_: None)
    monkeypatch.setattr(builder, "_artifact_identity", lambda value: value)
    builder._build_map_bundle(run, graph_path, output, source)
    result = json.loads((output / "navigation-graph.json").read_bytes())
    assert result["edges"] == graph["edges"]


def test_qualified_range_comes_from_the_exact_verified_track(tmp_path: Path) -> None:
    builder = _load_builder()
    (tmp_path / "reference_track.json").write_text(
        json.dumps(
            {
                "points": [
                    {"x": 0.0, "y": 0.0, "z": 1.0},
                    {"x": 3.0, "y": 4.0, "z": 1.0},
                    {"x": 3.0, "y": 4.0, "z": 13.0},
                ]
            }
        ),
        encoding="utf-8",
    )

    assert builder._verified_track_distance_m(tmp_path) == pytest.approx(17.0)


@pytest.mark.parametrize(
    "model,profile,rotors,actuators,vehicle_class", [
        ("x500_depth", "x500", 4, 4, "multirotor"),
        ("x500_lidar_front", "x500_lidar_front", 4, 4, "multirotor"),
        ("x500_gimbal", "x500_gimbal", 4, 7, "multirotor"),
        ("standard_vtol", "standard_vtol", 5, 8, "vtol"),
        ("tiltrotor", "standard_vtol", 4, 9, "vtol"),
        ("quadtailsitter", "quadtailsitter", 4, 4, "vtol"),
    ],
)
def test_bundle_preserves_vehicle_geometry_and_control_profile(
    tmp_path, monkeypatch, model, profile, rotors, actuators, vehicle_class,
):
    builder = _load_builder()
    source, output, run = (tmp_path / name for name in ("source", "output", "run"))
    source.mkdir()
    run.mkdir()
    (source / "model.sdf").write_text(
        f'<sdf><model><include><uri>model://{model}</uri></include>'
        '<include><uri>model://OakD-Lite</uri></include></model></sdf>', encoding="utf-8")
    (source / "summary.json").write_text(json.dumps({
        "source_model": f"model://{model}", "px4_sitl_model": profile,
        "perception": {"sensor_id": "oakd-lite-depth"}, "dry_mass_kg": 5.086,
        "mission_payload": {"mass_kg": 0.04, "loaded_thrust_to_weight": 3.58},
    }), encoding="utf-8")
    metadata = {
        "schema_version": "dronedream.vehicle.v1", "asset_id": "standard-vtol",
        "name": "Standard VTOL", "coordinate_frame": "base_link_frd",
        "dry_mass_kg": 5.086, "max_takeoff_mass_kg": 5.126,
        "body_radius_m": 1.2, "body_height_m": 0.249,
        "collision_center_offset_model_m": {"x": 0., "y": 0., "z": 0.2755},
        "max_speed_mps": 6., "max_acceleration_mps2": 0.8,
        "qualified_range_m": 486., "reserve_battery_percent": 30.,
        "max_pickup_payload_kg": 0.04, "sensors": ["imu", "oakd-lite-depth"],
    }
    (source / "vehicle.json").write_text(json.dumps(metadata), encoding="utf-8")
    controller = source / "controller_params.json"
    controller.write_text('{"vel_limit":6}', encoding="utf-8")
    monkeypatch.setattr(builder, "_verified_track_distance_m", lambda *_: 486.89)
    monkeypatch.setattr(builder, "_verified_track_speed_limit_mps", lambda *_: 4.8)
    monkeypatch.setattr(builder, "_qualification_receipt", lambda *_: {})
    monkeypatch.setattr(builder, "_copy_qualification_evidence", lambda *_: None)
    builder._build_vehicle_bundle(run, output, source, controller)
    result = json.loads((output / "vehicle.json").read_text())
    assert not (output / "gazebo" / "vehicle.json").exists()
    assert not (output / "gazebo" / "controller_params.json").exists()
    assert result == {**metadata, "qualified_range_m": 486.89, "qualified_cruise_max_mps": 4.8,
                      "sensors": [*metadata["sensors"], "odometry"]}
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["asset_id"] == "standard-vtol"
    assert manifest["name"] == "Standard VTOL"
    assert manifest["physical_material_contract"]["perception_sensor"]["source_model"] == f"model://{model}"
    package = builder._write_current_source_package(
        source_root=output, destination=tmp_path / "vehicle.ddpkg", kind="vehicle",
        asset_id="standard-vtol", name="Standard VTOL", created_at=datetime.now(UTC),
    )
    inspected = builder.inspect_ddpkg(package)
    assert inspected.asset_ir.vehicle.rotor_count == rotors
    assert inspected.asset_ir.vehicle.actuator_count == actuators
    assert inspected.asset_ir.vehicle.vehicle_class == vehicle_class
    assert inspected.asset_ir.vehicle.autopilot_profile == profile
    assert inspected.asset_ir.interfaces.px4_profiles == [profile]
    assert "perception.forward-depth" in inspected.asset_ir.capabilities


def test_qualified_range_rejects_non_finite_track_points(tmp_path: Path) -> None:
    builder = _load_builder()
    (tmp_path / "reference_track.json").write_text(
        '{"points":[{"x":0,"y":0,"z":0},{"x":NaN,"y":1,"z":1}]}',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="REFERENCE_POINT_INVALID"):
        builder._verified_track_distance_m(tmp_path)


def test_independent_range_evidence_is_bound_to_airframe_and_controller(
    tmp_path: Path,
) -> None:
    builder = _load_builder()
    vehicle = tmp_path / "vehicle"
    vehicle.mkdir()
    (vehicle / "model.sdf").write_text("exact-airframe", encoding="utf-8")
    controller = tmp_path / "controller.json"
    controller.write_text('{"vel_limit":6}', encoding="utf-8")
    receipt = tmp_path / "capability.json"
    receipt.write_text(
        json.dumps(
            {
                "schema_version": "dronedream.vehicle-capability-evidence.v1",
                "status": "verified",
                "vehicle_sdf_sha256": builder._sha256(vehicle / "model.sdf"),
                "controller_params_sha256": builder._sha256(controller),
                "qualified_range_m": 594.8,
            }
        ),
        encoding="utf-8",
    )

    assert builder._independently_qualified_range_m(
        receipt, vehicle_source=vehicle, controller_params=controller
    ) == pytest.approx(594.8)
    controller.write_text('{"vel_limit":1.2}', encoding="utf-8")
    with pytest.raises(ValueError, match="CONTROLLER_PARAMS_SHA256_MISMATCH"):
        builder._independently_qualified_range_m(
            receipt, vehicle_source=vehicle, controller_params=controller
        )


def test_pickup_index_comes_from_matching_checkpoint_and_payload_evidence(
    tmp_path: Path,
) -> None:
    builder = _load_builder()
    (tmp_path / "reference_track.json").write_text(
        json.dumps(
            {
                "points": [
                    {"x": 0.0, "y": 0.0, "z": 1.0, "phase": "launch"},
                    {"x": 1.0, "y": 0.0, "z": 5.0, "phase": "transit"},
                    {"x": 2.0, "y": 0.0, "z": 2.0, "phase": "pickup"},
                    {"x": 1.0, "y": 0.0, "z": 5.0, "phase": "return"},
                    {"x": 0.0, "y": 0.0, "z": 1.0, "phase": "land"},
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "payload_spawn.json").write_text(
        json.dumps(
            {
                "accepted": True,
                "track_point_index": 2,
            }
        ),
        encoding="utf-8",
    )

    assert (
        builder._verified_pickup_track_point_index(
            run_dir=tmp_path,
            point_count=5,
        )
        == 2
    )


def test_pickup_index_rejects_ambiguous_runtime_evidence(tmp_path: Path) -> None:
    builder = _load_builder()
    (tmp_path / "reference_track.json").write_text(
        json.dumps(
            {
                "points": [
                    {"x": 0.0, "y": 0.0, "z": 1.0, "phase": "launch"},
                    {"x": 1.0, "y": 0.0, "z": 5.0, "phase": "transit"},
                    {"x": 2.0, "y": 0.0, "z": 2.0, "phase": "pickup"},
                    {"x": 0.0, "y": 0.0, "z": 1.0, "phase": "pickup"},
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "payload_spawn.json").write_text(
        json.dumps(
            {
                "accepted": True,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="PAYLOAD_CHECKPOINT_BINDING_INVALID"):
        builder._verified_pickup_track_point_index(
            run_dir=tmp_path,
            point_count=5,
        )


def test_qualified_runtime_evidence_uses_current_gate_contract(tmp_path: Path) -> None:
    builder = _load_builder()
    gates = {gate: True for gate in builder.CURRENT_RUNTIME_GATES}
    mission_evidence = tmp_path / "mission_evidence.json"
    mission_evidence.write_text(
        json.dumps(
            {
                "schema_version": "dronedream.school-map-px4-mission-evidence.v1",
                "status": "verified",
                "gates": gates,
                "pose_sample_count": 10,
                "measurements": {"pose_sample_count": 10, "landing_state": "ON_GROUND"},
                "process_failure": None,
                "artifacts": {"px4_ulogs": ["flight.ulg"]},
            }
        ),
        encoding="utf-8",
    )
    qualification_root = tmp_path / "qualification"
    inputs = SimpleNamespace(
        world_sdf=Path("map/world.sdf"),
        semantic=Path("map/semantic.json"),
        vehicle_sdf=Path("vehicle/model.sdf"),
        controller_params=Path("vehicle/controller.json"),
        world_name="world",
        vehicle_name="vehicle",
    )
    for relative in (
        inputs.world_sdf,
        inputs.semantic,
        inputs.vehicle_sdf,
        inputs.controller_params,
    ):
        target = qualification_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(relative), encoding="utf-8")
    generic_gates = [
        "executor_completed",
        "offboard_timing_complete",
        "runtime_pose_samples_present",
        "ros_observations_present",
        "goal_observed",
        "landing_confirmed",
        "native_terminal_lifecycle_published",
        "no_live_abort",
        "px4_ulog_present",
        "static_route_clearance_bound",
    ]
    plan = SimpleNamespace(
        required_runtime_gates=generic_gates,
        inputs=inputs,
        route_sha256="route",
        track_sha256="track",
        clearance_sha256="clearance",
    )

    result = builder._qualified_runtime_evidence(
        plan=plan,
        qualification_root=qualification_root,
        mission_evidence_path=mission_evidence,
    )

    assert all(result["gates"].values())
    assert result["measurements"]["pose_sample_count"] == 10


def test_superseded_pair_records_preserve_the_complete_retirement_chain(
    tmp_path: Path,
) -> None:
    builder = _load_builder()
    historical = {
        "qualification_id": "asset-qualification-historical",
        "map_content_sha256": "historical-map",
        "map_source_content_sha256": "historical-map-source",
        "vehicle_content_sha256": "historical-vehicle",
        "vehicle_source_content_sha256": "historical-vehicle-source",
    }
    current = {
        "qualification_id": "asset-qualification-current",
        "map_content_sha256": "current-map",
        "map_source_content_sha256": "current-map-source",
        "vehicle_content_sha256": "current-vehicle",
        "vehicle_source_content_sha256": "current-vehicle-source",
    }
    index_path = tmp_path / "index.json"
    index_path.write_text(
        json.dumps(
            {
                "qualified_pair": {
                    "qualification_id": current["qualification_id"],
                    "packages": [
                        {
                            "kind": "map",
                            "content_sha256": current["map_content_sha256"],
                            "source_content_sha256": current["map_source_content_sha256"],
                        },
                        {
                            "kind": "vehicle",
                            "content_sha256": current["vehicle_content_sha256"],
                            "source_content_sha256": current["vehicle_source_content_sha256"],
                        },
                    ],
                },
                "superseded_qualified_pairs": [historical, historical],
            }
        ),
        encoding="utf-8",
    )

    records = builder._superseded_pair_records(index_path)

    assert records == [historical, current]


def test_superseded_pair_records_reject_malformed_history(tmp_path: Path) -> None:
    builder = _load_builder()
    index_path = tmp_path / "index.json"
    index_path.write_text(
        json.dumps(
            {
                "qualified_pair": {
                    "qualification_id": "asset-qualification-current",
                    "packages": [
                        {
                            "kind": "map",
                            "content_sha256": "current-map",
                            "source_content_sha256": "current-map-source",
                        },
                        {
                            "kind": "vehicle",
                            "content_sha256": "current-vehicle",
                            "source_content_sha256": "current-vehicle-source",
                        },
                    ],
                },
                "superseded_qualified_pairs": [{"qualification_id": "incomplete"}],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="SUPERSEDED_DEFAULT_ASSET_INDEX_INVALID"):
        builder._superseded_pair_records(index_path)


def test_builders_retain_map_and_vehicle_identity_in_retirement_history(tmp_path):
    root = Path(__file__).resolve().parents[2]
    catalog = json.loads(
        (root / "app/desktop/src-tauri/resources/default-assets/index.json").read_bytes()
    )
    pair = next(
        p for p in catalog["qualified_pairs"] if p["vehicle_resource_id"] == "px4-x500-gimbal"
    )
    retired = _load_builder("build-helsinki.py").retired_pair_record(pair)
    assert retired["vehicle_asset_id"] == "x500-gimbal"
    assert retired["map_asset_id"] == pair["packages"][0]["asset_id"]
    path = tmp_path / "index.json"
    path.write_text(
        json.dumps({"qualified_pair": pair, "superseded_qualified_pairs": [retired]}),
        encoding="utf-8",
    )
    assert _load_builder()._superseded_pair_records(path) == [retired]
