"""A green workflow and a landed PX4 cannot substitute for an actual visit."""

import hashlib
import json
import math
import runpy
from pathlib import Path

import pytest

qualifier = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "simulators/qualify-campus.py")
)
round_trip_evidence = qualifier["round_trip_evidence"]


def test_review_uses_the_camera_heading_and_keeps_proximity_separate():
    review = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "simulators/campus_review.py")
    )
    scene = dict(
        landmark="hall",
        center=[0, 9],
        approach=[0, 5],
        outlines={"hall": [[-1, 8], [1, 8], [1, 10], [-1, 10]]},
    )
    frame = dict(
        body_position=[0, 0, 2],
        position=[0, 0, 2],
        body_orientation_xyzw=[0, 0, 0, 1],
        orientation_xyzw=[0, 0, 0, 1],
        horizontal_fov=math.radians(60),
        far_m=30,
    )
    east = review["measurement"](scene, frame)
    frame["orientation_xyzw"] = [0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4)]
    north = review["measurement"](scene, frame)
    assert east["body_heading_deg"] == north["body_heading_deg"] == 90
    assert east["camera_heading_deg"] == 90
    assert north["camera_heading_deg"] % 360 == 0
    assert east["distance_to_outdoor_stop_m"] == north["distance_to_outdoor_stop_m"] == 5
    assert not east["mapped_shape_in_horizontal_sector"]
    assert north["mapped_shape_in_horizontal_sector"]


def test_prelaunch_failure_remains_the_latest_attempt(tmp_path):
    (tmp_path / "gazebo").mkdir()
    (tmp_path / "gazebo.log").write_text("completed")
    (tmp_path / "gazebo-attempt-2.log").write_text("preflight error")
    assert qualifier["numbered_attempts"](tmp_path, "gazebo") == [
        tmp_path / "gazebo",
        tmp_path / "gazebo-attempt-2",
    ]


@pytest.mark.parametrize(
    ("distance", "in_view", "verdict", "reply_time", "expected"),
    [
        (4, True, "likely_match", 110, "likely_match"),
        (4, True, "inconclusive", 110, "unconfirmed"),
        (4, False, "likely_match", 110, "unconfirmed"),
        (40, True, "likely_match", 110, "unconfirmed"),
        (4, True, "likely_match", 95, "unmeasured"),
        (4, True, "likely_match", 140, "unmeasured"),
    ],
)
def test_landmark_review_requires_in_flight_evidence(
    tmp_path, distance, in_view, verdict, reply_time, expected
):
    camera = tmp_path / "gazebo-onboard"
    camera.mkdir()
    (camera / "complete.json").write_text("{}")
    frames = [dict(png="001.png", host_unix_ms=100), dict(png="002.png", host_unix_ms=120)]
    (camera / "frames.jsonl").write_text("\n".join(map(json.dumps, frames)))
    pose = dict(distance_to_outdoor_stop_m=distance, mapped_shape_in_horizontal_sector=in_view)
    reply = dict(
        status="completed",
        png="001.png",
        completed_unix_ms=reply_time,
        context=dict(nearby_radius_m=10, map_and_pose=pose),
        observation=dict(near_visit_point=True, image_judgment=verdict),
    )
    (camera / "model-observations.jsonl").write_text(json.dumps(reply))
    assert qualifier["observed_landmark"](tmp_path / "gazebo") == expected


def test_older_executor_does_not_qualify_the_updated_software(tmp_path):
    scripts = qualifier["CORE"] / "scripts"
    sim = tmp_path / "simulation"
    sim.mkdir()
    worker = hashlib.sha256((scripts / "perception.py").read_bytes()).hexdigest()
    executor = hashlib.sha256((scripts / "checkpoints.py").read_bytes()).hexdigest()
    (sim / "depth-worker-source.json").write_text(json.dumps({"sha256": worker}))
    for fingerprint, expected in ((executor, True), ("0" * 64, False)):
        (sim / "mission_evidence.json").write_text(
            json.dumps({"artifacts": {"executor_sha256": fingerprint}})
        )
        assert qualifier["current_simulation_code"](tmp_path) is expected


@pytest.mark.parametrize(
    ("samples", "passed"),
    [
        ([(0, 0), (10, 5), (0, 5), (0, 0)], True),
        ([(0, 0), (0, 5), (0, 0)], False),
        ([(0, 0), (0, 5), (10, 5), (10, 0)], False),
        ([(0, 0), (10, 5), (0, 5), (3, 0)], False),
    ],
)
def test_actual_outbound_then_return_and_land(tmp_path, samples, passed):
    from dronedream_agent_core.contracts import Px4GazeboGates

    plan = tmp_path / "plan"
    sim = tmp_path / "gazebo/simulation"
    plan.mkdir()
    sim.mkdir(parents=True)
    (plan / "03-mission-contract.json").write_text(
        json.dumps(
            dict(contract_id="test", start_node="home", target_node="library", return_node="home")
        )
    )
    (plan / "08-execution-route.json").write_text(
        json.dumps(
            dict(
                node_ids=["home", "library", "home"],
                positions_m=[dict(x=x, y=0, z=5) for x in (0, 10, 0)],
            )
        )
    )
    (plan / "10-px4-track.json").write_text(
        json.dumps(dict(coordinate_contract=dict(collision_center_offset_model_m=[0, 0, 0.2])))
    )
    (sim / "gazebo_pose_samples.csv").write_text(
        "elapsed_s,east_m,north_m,model_root_up_m\n"
        + "".join(f"{i},{x},0,{z - 0.2}\n" for i, (x, z) in enumerate(samples))
    )
    gates = {
        name: True for name, field in Px4GazeboGates.model_fields.items() if field.is_required()
    }
    gates["controlled_vehicle_identity_confirmed"] = True
    artifacts = {"executor_sha256": "a" * 64}
    evidence = dict(
        status="verified",
        gates=gates,
        artifacts=artifacts,
        measurements=dict(landing_state="ON_GROUND", pose_sample_count=len(samples)),
    )
    (sim / "mission_evidence.json").write_text(json.dumps(evidence))
    workflow_gates = Px4GazeboGates.model_validate(gates).model_dump()
    workflow = json.dumps(
        dict(status="verified", runtime_evidence=dict(gates=workflow_gates, artifacts=artifacts))
    ).encode()
    (sim / "workflow-result.json").write_bytes(workflow)
    (sim.parent / "runtime-acceptance-summary.json").write_text(
        json.dumps(
            dict(
                status="verified",
                contract_id="test",
                workflow_sha256=hashlib.sha256(workflow).hexdigest(),
                executor_return_code=0,
                flight_qualification_granted=True,
                completion_accepted=True,
                checkpoints_authorized=True,
            )
        )
    )
    assert round_trip_evidence(tmp_path, sim.parent)["passed"] is passed
    evidence["measurements"]["pose_sample_count"] += 1
    (sim / "mission_evidence.json").write_text(json.dumps(evidence))
    assert not round_trip_evidence(tmp_path, sim.parent)["passed"]
    evidence["measurements"]["pose_sample_count"] = len(samples)
    gates["px4_ulog_present"] = False
    (sim / "mission_evidence.json").write_text(json.dumps(evidence))
    assert not round_trip_evidence(tmp_path, sim.parent)["passed"]
