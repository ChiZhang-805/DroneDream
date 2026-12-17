"""Exercise local campus packages and aircraft in the installed simulation Runtime."""

import argparse
import csv
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core" / "src"))

from dronedream_agent_core.asset_packages import inspect_ddpkg
from dronedream_agent_core.assets import load_map_catalog
from dronedream_agent_core.contracts import MapAsset, MissionRequest, Px4GazeboGates
from dronedream_agent_core.pair_qualification import (
    AssetPairQualificationPlan,
    AssetPairQualificationReceipt,
    bind_qualification_receipt,
    build_pair_qualification_receipt,
    prepare_asset_pair_qualification,
)

MAPS = ("haining", "delft-aula-library", "uiuc-engineering", "tum-downtown")
WORKSPACE = Path(__file__).resolve().parents[3]
CORE = Path(__file__).resolve().parents[2] / "core"
MUNICH_PHOTO_TEXTURE = WORKSPACE / "Build/PhotoScenes/tum-downtown/photo-texture"
if not (MUNICH_PHOTO_TEXTURE / "tum-downtown.ddpkg").is_file():
    MUNICH_PHOTO_TEXTURE = None
VEHICLES = (
    "x500-depth",
    "x500-gimbal",
    "x500-lidar-front",
    "standard-vtol",
    "tiltrotor",
    "quadtailsitter",
)
WSL = ["wsl", "-d", "DroneDreamRuntime", "-u", "dronedream", "--"]
TASKS = {
    "haining": ("去图书馆外面看看，然后回来。", "way-549895317-approach"),
    "delft-aula-library": ("去大会堂外面看看就回来。", "way-44383989-approach"),
    "uiuc-engineering": ("去工程图书馆外面看看，然后回来。", "way-137624140-approach"),
    "tum-downtown": ("去大礼堂外面看看，完了回来。", "way-50299848-approach"),
}


def model_environment():
    name = "OPENAI_API_KEY_DroneDream"
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as user:
                key = winreg.QueryValueEx(user, name)[0]
        except FileNotFoundError:
            key = None
    else:
        key = os.environ.get(name)
    if not key:
        raise ValueError(f"Missing {name}")
    return {**os.environ, "OPENAI_API_KEY": key}


def archives(scene, vehicle):
    map_name = "haining-campus" if scene == "haining" else scene
    package = WORKSPACE / "Build/CityMaps" / scene / (map_name + ".ddpkg")
    if scene == "tum-downtown" and MUNICH_PHOTO_TEXTURE:
        package = MUNICH_PHOTO_TEXTURE / (map_name + ".ddpkg")
    filename = "my-drone.ddpkg" if vehicle == "x500-depth" else vehicle + "-kumpula-campus.ddpkg"
    return package, CORE / "app/desktop/src-tauri/resources/default-assets" / filename


def probe_intent(pair):
    "Exercise the real intent role, retaining its answer separately from physical flight evidence."
    scene, vehicle = pair
    package, aircraft = archives(scene, vehicle)
    map_hash, vehicle_hash = content_hash(package), content_hash(aircraft)
    directory = (
        WORKSPACE
        / "TestRuns/compatibility/campus"
        / scene
        / "language"
        / map_hash[:16]
        / vehicle
        / vehicle_hash[:16]
    )
    directory.mkdir(parents=True, exist_ok=True)
    with ZipFile(package) as asset:
        semantic = directory / "semantic.json"
        semantic.write_bytes(asset.read("normalized/map/gazebo/semantic.json"))
        graph = MapAsset.model_validate_json(
            asset.read("normalized/map/gazebo/navigation-graph.json")
        )
    catalog = load_map_catalog(semantic, qualified_graph=graph)
    catalog_file = directory / "catalog.json"
    catalog_file.write_text(catalog.model_dump_json(), encoding="utf-8")
    message, expected = TASKS[scene]
    request = MissionRequest(
        conversation_id=f"{scene}-{vehicle}",
        locale="zh-CN",
        start_entity="launch",
        message=message,
        input_metadata={
            "vehicle_resource_id": vehicle,
            "vehicle_content_sha256": vehicle_hash,
            "map_content_sha256": map_hash,
        },
    )
    request_file, answer = directory / "request.json", directory / "intent.json"
    if (
        request_file.exists()
        and MissionRequest.model_validate_json(request_file.read_bytes()) != request
    ):
        raise ValueError("Saved request differs from the current task")
    request_file.write_text(request.model_dump_json(indent=2), encoding="utf-8")
    if not answer.exists():
        completed = subprocess.run(  # noqa: S603 - explicit tool argv; no shell.
            [
                sys.executable,
                "-m",
                "dronedream_agent_core.cli",
                "--profile",
                "development",
                "model-probe",
                "--provider",
                "openai",
                "--request",
                str(request_file),
                "--map-catalog",
                str(catalog_file),
                "--output",
                str(answer),
            ],
            cwd=CORE,
            env=model_environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if completed.returncode:
            (directory / "model.log").write_bytes(completed.stdout)
            print(scene, vehicle, "model probe failed", directory / "model.log", flush=True)
            return False
    intent = json.loads(answer.read_bytes())["artifact"]
    matched = (
        intent.get("target_entity") == expected
        and intent.get("return_entity") == "launch"
        and intent.get("payload_action") == "none"
        and not intent.get("clarification_questions")
    )
    print(scene, vehicle, "intent", intent.get("target_entity"), "match", matched, flush=True)
    return matched


def content_hash(archive):
    with ZipFile(archive) as package:
        return json.loads(package.read("manifest.json"))["content_sha256"]


def current_simulation_code(runtime):
    """Use the executor and perception worker fingerprints recorded by the running simulator."""
    sim = runtime / "simulation"
    try:
        executor = json.loads((sim / "mission_evidence.json").read_bytes())["artifacts"][
            "executor_sha256"
        ]
        worker = json.loads((sim / "depth-worker-source.json").read_bytes())["sha256"]
    except (FileNotFoundError, KeyError):
        return False
    return all(
        hashlib.sha256((CORE / "scripts" / name).read_bytes()).hexdigest() == recorded
        for name, recorded in (("checkpoints.py", executor), ("perception.py", worker))
    )


def round_trip_evidence(plan, runtime):
    """Verify the outbound visit and subsequent return against the time-ordered simulator poses."""
    from dronedream_agent_core.gazebo_adapter import _update_goal_progress

    summary_file = runtime / "runtime-acceptance-summary.json"
    sim = runtime / "simulation"
    path = sim / "gazebo_pose_samples.csv"
    mission = sim / "mission_evidence.json"
    if not mission.is_file() or not path.is_file():
        return {}
    raw_evidence = json.loads(mission.read_bytes())
    gates = raw_evidence["gates"]
    summary = json.loads(summary_file.read_bytes()) if summary_file.is_file() else {}
    contract = json.loads((plan / "plan/03-mission-contract.json").read_bytes())
    route = json.loads((plan / "plan/08-execution-route.json").read_bytes())
    nodes = route["node_ids"]
    positions = [tuple(p[k] for k in ("x", "y", "z")) for p in route["positions_m"]]
    if (
        (summary and summary.get("contract_id") != contract["contract_id"])
        or len(positions) != len(nodes)
        or nodes[0] != contract["start_node"]
        or nodes[-1] != contract["return_node"]
        or contract["target_node"] not in nodes[1:-1]
    ):
        return {}
    target = positions[nodes.index(contract["target_node"], 1)]
    start, end = positions[0], positions[-1]
    if start != end or target == start:
        return {}
    track = json.loads((plan / "plan/10-px4-track.json").read_bytes())
    offset = track["coordinate_contract"]["collision_center_offset_model_m"]
    departed = False
    arrival = returned = None
    previous = -1.0
    last_point = None
    sample_count = 0
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            t = float(row["elapsed_s"])
            if not math.isfinite(t) or t < previous:
                return {}
            previous = t
            point = tuple(
                float(row[k]) + d
                for k, d in zip(("east_m", "north_m", "model_root_up_m"), offset, strict=True)
            )
            if not all(map(math.isfinite, point)):
                return {}
            sample_count += 1
            last_point = point
            if arrival is None:
                departed, hit = _update_goal_progress(
                    center=point, start=start, goal=target, departure_observed=departed
                )
                if hit:
                    arrival = t
            elif t > arrival and returned is None:
                _, hit = _update_goal_progress(
                    center=point, start=target, goal=end, departure_observed=True
                )
                if hit:
                    returned = t
    workflow_path = sim / "workflow-result.json"
    verified_workflow = False
    if summary and workflow_path.is_file():
        workflow_data = workflow_path.read_bytes()
        workflow = json.loads(workflow_data)
        # The workflow serializes the schema defaults for unused modes; the Gazebo
        # writer omits them. Compare both records with the same product schema.
        verified_workflow = (
            summary.get("workflow_sha256") == hashlib.sha256(workflow_data).hexdigest()
            and workflow["status"] == "verified"
            and raw_evidence["status"] == "verified"
            and workflow["runtime_evidence"]["artifacts"] == raw_evidence["artifacts"]
            and Px4GazeboGates.model_validate(workflow["runtime_evidence"]["gates"])
            == Px4GazeboGates.model_validate(gates)
        )
    identity = gates.get("controlled_vehicle_identity_confirmed") is True
    landed = (
        gates.get("landing_confirmed") is True
        and raw_evidence["measurements"].get("landing_state") == "ON_GROUND"
    )
    # The return node is at cruising height. Check the final measured XY against
    # the same goal tolerance after touchdown, without imposing a cruise Z on landing.
    landed_home = False
    if landed and returned is not None and last_point is not None:
        _, landed_home = _update_goal_progress(
            center=(*last_point[:2], end[2]), start=target, goal=end, departure_observed=True
        )
    passed = (
        sample_count == raw_evidence["measurements"]["pose_sample_count"]
        and arrival is not None
        and returned is not None
        and landed_home
        and identity
        and verified_workflow
        and summary.get("status") == "verified"
        and gates.get("goal_observed") is True
        and summary.get("executor_return_code") == 0
        and summary.get("flight_qualification_granted") is True
        and summary.get("completion_accepted") is True
        and summary.get("checkpoints_authorized") is True
    )
    return {
        "arrived_s": arrival if identity else None,
        "returned_s": returned if identity else None,
        "landed": landed,
        "landed_at_home": landed_home and identity,
        "identity_confirmed": identity,
        "passed": passed,
    }


def runtime_versions():
    manifest = subprocess.check_output([*WSL, "cat", "/opt/dronedream/runtime-manifest.json"])  # noqa: S603 - explicit tool argv; no shell.
    data = json.loads(manifest)
    return {
        "runtime_version": data["version"],
        "runtime_manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "px4_commit": data["componentDetails"]["px4"]["commit"],
        "gazebo_sim": subprocess.check_output([*WSL, "gz", "sim", "--versions"], text=True).strip(),  # noqa: S603 - explicit tool argv; no shell.
    }


def run_pair(scene, vehicle, versions, *, retry_failed=False):
    package, aircraft = archives(scene, vehicle)
    map_hash, vehicle_hash = content_hash(package), content_hash(aircraft)
    directory = WORKSPACE / "TestRuns/compatibility/campus" / scene / "routes" / vehicle
    prepared = directory / "prepared"
    plan_file = prepared / "qualification-plan.json"
    if plan_file.exists():
        inputs = json.loads(plan_file.read_bytes())["inputs"]
        if (inputs["map_content_sha256"], inputs["vehicle_content_sha256"]) != (
            map_hash,
            vehicle_hash,
        ):
            # Preserve measured results for a physically or semantically different input revision.
            revision = hashlib.sha256((map_hash + vehicle_hash).encode()).hexdigest()
            directory = directory / revision[:16]
            prepared = directory / "prepared"
            plan_file = prepared / "qualification-plan.json"
    directory.mkdir(parents=True, exist_ok=True)
    if plan_file.exists():
        plan = AssetPairQualificationPlan.model_validate_json(plan_file.read_bytes())
    else:
        plan = prepare_asset_pair_qualification(
            map_archive=package, vehicle_archive=aircraft, work_root=prepared
        )
    if (plan.inputs.map_content_sha256, plan.inputs.vehicle_content_sha256) != (
        map_hash,
        vehicle_hash,
    ):
        raise ValueError("Prepared assets differ from the two staged packages")

    flight = directory / "flight"
    evidence_path = flight / "mission_evidence.json"
    versions_path = directory / "flight.environment.json"
    if evidence_path.exists() and not versions_path.is_file():
        prior = json.loads(evidence_path.read_bytes())
        if prior["status"] == "verified":
            # Capture the environment before a fresh run. Leave the original
            # evidence in place without attaching today's Runtime to that run.
            flight = directory / "environment-bound-flight"
            evidence_path = flight / "mission_evidence.json"
            versions_path = directory / "environment-bound-flight.environment.json"
    attempt = 1
    while (
        evidence_path.is_file() and json.loads(evidence_path.read_bytes())["status"] != "verified"
    ):
        next_flight = directory / f"flight-attempt-{attempt + 1}"
        if not retry_failed and not (next_flight / "mission_evidence.json").is_file():
            break
        attempt += 1
        flight = next_flight
        evidence_path = flight / "mission_evidence.json"
        versions_path = directory / f"{flight.name}.environment.json"
    if not evidence_path.exists():
        versions_path.write_text(json.dumps(versions, indent=2) + "\n", encoding="utf-8")
        script = CORE / "scripts/qualify_assets.sh"
        with (directory / "qualification.log").open("ab") as log:
            result = subprocess.run(  # noqa: S603 - explicit tool argv; no shell.
                [
                    *WSL,
                    "bash",
                    *(p.relative_to(WORKSPACE).as_posix() for p in (script, prepared, flight)),
                ],
                cwd=WORKSPACE,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        if result.returncode and not evidence_path.exists():
            raise RuntimeError(
                f"Runtime exited with {result.returncode}. See {directory / 'qualification.log'}"
            )
    evidence = json.loads(evidence_path.read_bytes())
    if evidence["status"] != "verified":
        failed = [name for name, passed in evidence.get("gates", {}).items() if passed is False]
        print(scene, vehicle, evidence["status"], ", ".join(failed), flush=True)
        return None
    receipt_path = directory / "pair-receipt.json"
    if not receipt_path.exists():
        receipt = build_pair_qualification_receipt(
            plan=plan,
            work_root=prepared,
            runtime_evidence=evidence,
            environment_versions=json.loads(versions_path.read_bytes()),
        )
        pending = receipt_path.with_suffix(".tmp")
        pending.write_text(receipt.model_dump_json(indent=2) + "\n", encoding="utf-8")
        pending.replace(receipt_path)
    print(scene, vehicle, "verified simulation", evidence_path, flush=True)
    return receipt_path


def numbered_attempts(parent, name):
    paths = {p for p in parent.glob(name + "*") if p.is_dir()}
    if name == "gazebo":
        # Dependency checks can fail before Gazebo creates its output directory.
        paths.update(p.with_suffix("") for p in parent.glob("gazebo*.log"))
    return sorted(
        (
            p
            for p in paths
            if p.name == name
            or (
                p.name.startswith(name + "-attempt-")
                and p.name.removeprefix(name + "-attempt-").isdigit()
            )
        ),
        key=lambda p: 1 if p.name == name else int(p.name.rsplit("-", 1)[1]),
    )


def observed_landmark(runtime):
    """Count a landmark sighting only when the visit geometry and a live model reply agree."""
    camera = runtime.with_name(runtime.name + "-onboard")
    if (
        not (camera / "complete.json").is_file()
        or not (camera / "model-observations.jsonl").is_file()
    ):
        return "unmeasured"
    frames = {
        f["png"]: f for f in map(json.loads, (camera / "frames.jsonl").read_bytes().splitlines())
    }
    if not frames:
        return "unmeasured"
    last_capture = max(f["host_unix_ms"] for f in frames.values())
    evaluated = False
    with (camera / "model-observations.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            reply = json.loads(line)
            observation = reply.get("observation") or {}
            context = reply.get("context") or {}
            pose = context.get("map_and_pose") or {}
            frame = frames.get(reply.get("png"))
            if (
                reply.get("status") != "completed"
                or frame is None
                or not pose
                or "image_judgment" not in observation
                or not frame["host_unix_ms"] <= reply["completed_unix_ms"] <= last_capture
            ):
                continue
            evaluated = True
            if (
                pose["distance_to_outdoor_stop_m"] <= context["nearby_radius_m"]
                and pose["mapped_shape_in_horizontal_sector"]
                and observation["near_visit_point"]
                and observation["image_judgment"] == "likely_match"
            ):
                return "likely_match"
    return "unconfirmed" if evaluated else "unmeasured"


def write_matrix():
    root = WORKSPACE / "TestRuns/compatibility/campus"
    rows = []
    for scene in MAPS:
        for vehicle in VEHICLES:
            map_hash, vehicle_hash = map(content_hash, archives(scene, vehicle))
            intent_path = (
                root
                / scene
                / "language"
                / map_hash[:16]
                / vehicle
                / vehicle_hash[:16]
                / "intent.json"
            )
            message, expected = TASKS[scene]
            row = dict(
                scene=scene,
                vehicle=vehicle,
                map_content_sha256=map_hash,
                vehicle_content_sha256=vehicle_hash,
                message=message,
                language="unmeasured",
                basic_sim="unmeasured",
                plan_accepted=False,
                user_task="unmeasured",
                passed=False,
                round_trip_verified=False,
                visual_observation="unmeasured",
            )
            rows.append(row)
            if intent_path.is_file():
                intent = json.loads(intent_path.read_bytes())["artifact"]
                matched = (
                    intent["target_entity"] == expected
                    and intent["return_entity"] == "launch"
                    and intent.get("payload_action") == "none"
                    and not intent.get("clarification_questions")
                )
                row.update(
                    language="matched" if matched else "mismatched",
                    intent_evidence=intent_path.relative_to(root).as_posix(),
                )
            base = root / scene / "routes" / vehicle
            paths = [
                base / "prepared/qualification-plan.json",
                *base.glob("*/prepared/qualification-plan.json"),
            ]
            for p in paths:
                if not p.is_file():
                    continue
                inputs = json.loads(p.read_bytes())["inputs"]
                if (inputs["map_content_sha256"], inputs["vehicle_content_sha256"]) == (
                    map_hash,
                    vehicle_hash,
                ):
                    break
            else:
                continue
            pair = p.parent.parent
            flights = numbered_attempts(pair, "flight")
            bound_flight = pair / "environment-bound-flight"
            if bound_flight.is_dir() and flights and flights[0].name == "flight":
                # The original flight was repeated to bind its environment before numbered retries.
                flights[0] = bound_flight
            for flight in reversed(flights):
                evidence = flight / "mission_evidence.json"
                if evidence.is_file():
                    data = json.loads(evidence.read_bytes())
                    row.update(
                        basic_sim=data["status"],
                        physics_evidence=evidence.relative_to(root).as_posix(),
                        failed_gates=[k for k, v in data["gates"].items() if v is False],
                    )
                    break
            receipt = pair / "pair-receipt.json"
            if row["basic_sim"] != "verified" or not receipt.is_file():
                row["user_task"] = "blocked_at_qualification"
                continue
            binding = AssetPairQualificationReceipt.model_validate_json(receipt.read_bytes())
            if (binding.map_content_sha256, binding.vehicle_content_sha256) != (
                map_hash,
                vehicle_hash,
            ):
                continue
            if binding.runtime_evidence != data:
                row["user_task"] = "qualification_evidence_mismatch"
                continue
            row["qualification_evidence"] = receipt.relative_to(root).as_posix()
            plans = numbered_attempts(pair / "user-task", "planning")
            if not plans:
                continue
            plan = plans[-1]
            summary = plan / "acceptance-summary.json"
            if not summary.is_file():
                row["user_task"] = "planning_incomplete"
                continue
            planned = json.loads(summary.read_bytes())
            planned_pair = planned.get("development_input_binding", {}).get(
                "asset_pair_qualification", {}
            )
            if (
                planned.get("expected_target_entity") != expected
                or planned_pair.get("map_source_content_sha256") != map_hash
                or planned_pair.get("vehicle_source_content_sha256") != vehicle_hash
                or planned_pair.get("qualification_id") != binding.qualification_id
            ):
                row["user_task"] = "planning_inputs_mismatch"
                continue
            row.update(
                plan_accepted=True,
                planning_evidence=summary.relative_to(root).as_posix(),
                user_task="awaiting_runtime",
            )
            attempts = numbered_attempts(plan, "gazebo")
            if not attempts:
                continue
            runtime = attempts[-1]
            log = plan / (runtime.name + ".log")
            row.update(
                user_task="runtime_incomplete",
                runtime_evidence=runtime.relative_to(root).as_posix(),
            )
            row["visual_observation"] = observed_landmark(runtime)
            if log.is_file():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                errors = [
                    s[:240] for s in lines if s.startswith(("ValueError: ", "RuntimeError: "))
                ]
                if errors:
                    causes = [
                        s
                        for s in errors
                        if not s.startswith(
                            "RuntimeError: pluginized runtime failed with exit code"
                        )
                    ]
                    row.update(user_task="runtime_failed", runtime_error=(causes or errors)[-1])
            measured = round_trip_evidence(plan, runtime)
            if measured:
                row.update(measured)
                row["round_trip_verified"] = measured["passed"] and current_simulation_code(runtime)
                row["passed"] = (
                    row["round_trip_verified"]
                    and row["language"] == "matched"
                    and row["visual_observation"] == "likely_match"
                )
                if row["passed"]:
                    row["user_task"] = "passed"
                elif row["round_trip_verified"]:
                    row["user_task"] = "visit_unconfirmed"
                elif measured["passed"]:
                    row["user_task"] = "requires_current_runtime_retest"
                else:
                    row["user_task"] = "round_trip_unverified"
                row.pop("runtime_error", None)
            physics = runtime / "simulation/mission_evidence.json"
            if physics.is_file():
                raw = json.loads(physics.read_bytes())
                row["runtime_failed_gates"] = [k for k, v in raw["gates"].items() if v is False]
                row["runtime_pose_samples"] = raw["measurements"]["pose_sample_count"]
                error_log = physics.parent / "executor.stderr.log"
                if raw["status"] == "failed" and error_log.is_file():
                    with error_log.open(encoding="utf-8", errors="replace") as stream:
                        failures = (s.strip() for s in stream if "executor failed during" in s)
                        failure = next(failures, None)
                    if failure:
                        row["runtime_error"] = failure
            health = runtime / "simulation/depth-perception-health.json"
            if health.is_file():
                row["last_sensor_issues"] = json.loads(health.read_bytes()).get("issue_codes", [])
            abort = runtime / "simulation/live_abort.request.json"
            if abort.is_file():
                row["stop_reason"] = json.loads(abort.read_bytes()).get("reason")
    document = dict(
        checked_utc=datetime.now(timezone.utc).isoformat(),
        scope="Gazebo simulation; current staged package hashes only",
        results=rows,
    )
    output = root / "user-tasks.json"
    pending = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=root, suffix=".tmp", delete=False
        ) as staged:
            pending = Path(staged.name)
            json.dump(document, staged, ensure_ascii=False, indent=2)
            staged.write("\n")
        pending.replace(output)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    for scene in MAPS:
        cases = [row for row in rows if row["scene"] == scene]
        print(
            scene,
            "basic",
            sum(r["basic_sim"] == "verified" for r in cases),
            "planned",
            sum(r["plan_accepted"] for r in cases),
            "round trips",
            sum(r["round_trip_verified"] for r in cases),
            "visually verified visits",
            sum(r["passed"] for r in cases),
        )
    return rows


def write_pair_bundle(bundle, scene, vehicle, receipt):
    files = []
    for kind, source in zip(("map", "vehicle"), archives(scene, vehicle), strict=True):
        dest = bundle / (kind + ".ddpkg")
        bind_qualification_receipt(source_archive=source, destination_archive=dest, receipt=receipt)
        inspected = inspect_ddpkg(dest)
        with dest.open("rb") as stream:
            file_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append(
            {
                "kind": kind,
                "asset_id": inspected.manifest.asset_id,
                "file": dest.name,
                "sha256": file_digest,
                "source_content_sha256": content_hash(source),
                "content_sha256": inspected.manifest.content_sha256,
            }
        )
    with ZipFile(bundle / "map.ddpkg") as asset:
        receipt_bytes = asset.read(f"evidence/qualification/{receipt.qualification_id}.json")
    pair = {
        "schema_version": "dronedream.bundled-qualified-pair.v1",
        "resource_id": scene,
        "vehicle_resource_id": "px4-" + vehicle,
        "qualification_id": receipt.qualification_id,
        "receipt_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
        "packages": files,
    }
    index = {
        "schema_version": "dronedream.bundled-assets.v3",
        "qualified_pair": pair,
        "qualified_pairs": [pair],
        "default_qualification_id": receipt.qualification_id,
    }
    (bundle / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")


def stage_verified(rows):
    """Keep the installable pair and measured round trip outside public release staging."""
    root = WORKSPACE / "TestRuns/compatibility/campus"
    for row in rows:
        if not row["passed"] or row["visual_observation"] != "likely_match":
            continue
        receipt = AssetPairQualificationReceipt.model_validate_json(
            (root / row["qualification_evidence"]).read_bytes()
        )
        runtime = root / row["runtime_evidence"]
        bundle = runtime / "default-assets"
        if not bundle.exists():
            with tempfile.TemporaryDirectory(dir=runtime) as scratch:
                pending = Path(scratch) / "default-assets"
                pending.mkdir()
                write_pair_bundle(pending, row["scene"], row["vehicle"], receipt)
                pending.rename(bundle)
        index = json.loads((bundle / "index.json").read_bytes())
        pair = index["qualified_pair"]
        expected = {"map": row["map_content_sha256"], "vehicle": row["vehicle_content_sha256"]}
        if (
            pair["qualification_id"] != receipt.qualification_id
            or pair["resource_id"] != row["scene"]
            or pair["vehicle_resource_id"] != "px4-" + row["vehicle"]
            or {p["kind"]: p["source_content_sha256"] for p in pair["packages"]} != expected
        ):
            raise ValueError(f"Staged pair differs from the verified inputs: {bundle}")
        for entry in pair["packages"]:
            with (bundle / (entry["kind"] + ".ddpkg")).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                    raise ValueError(f"Staged package has changed: {stream.name}")
        print("Local simulation package:", bundle, flush=True)


def run_with_camera(scene, runtime, command, env, log):
    """Observe a fresh simulator process without changing any control or safety input."""
    if os.name != "nt" or runtime.exists():
        raise ValueError("Live WSL camera observation needs a new local simulation run")
    product = WORKSPACE / "DroneDream"
    tools = product / "tools/simulators"
    output = runtime.parent / (runtime.name + "-onboard")
    output.mkdir()
    from campus_review import prepare

    prepare(output, WORKSPACE, archives(scene, "x500-depth")[0], scene, *TASKS[scene])

    def wsl(path):
        return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]

    training = WORKSPACE / "Caches/maps/training/Scripts/python.exe"
    if scene in {"tum-downtown", "uiuc-engineering", "delft-aula-library"}:
        surface = WORKSPACE / "Build/CityMaps" / scene / "gaussians/scene.json"
        manifest = json.loads(surface.read_bytes())
        with ZipFile(WORKSPACE / "Build/CityMaps" / scene / (scene + ".ddpkg")) as package:
            package_hash = json.loads(package.read("manifest.json"))["content_sha256"]
        if (
            manifest["coordinate_frame"] != "ENU"
            or manifest["map_key"] != scene
            or manifest["source_hashes"]["package_content_sha256"] != package_hash
        ):
            raise ValueError(f"The {scene} Gaussian surface differs from the current map package")
    if scene == "tum-downtown":
        model = WORKSPACE / "Build/PhotoScenes/tum-downtown/surface-appearance/scene.ply"
        fitted = json.loads(model.with_name("scene.json").read_bytes())
        if fitted["surface_sha256"] != manifest["sha256"]:
            raise ValueError("The Munich model was fitted to a different surface")
        alignment = [
            "--opf-scene",
            model.with_name("scene.json"),
            "--mesh-offset",
            WORKSPACE
            / (
                "Caches/maps/photos/tum-campus-reference/TUM_Downtown_Photogrammetry_202412"
                "17_Mesh_offset.xyz"
            ),
        ]
        if MUNICH_PHOTO_TEXTURE:
            layer = MUNICH_PHOTO_TEXTURE / "gaussians/scene.ply"
            source_world = MUNICH_PHOTO_TEXTURE / "scene/world.sdf"
            detail = json.loads(layer.with_suffix(".json").read_bytes())
            with ZipFile(archives(scene, "x500-depth")[0]) as package:
                indexed = {
                    Path(f["path"]).name: f["sha256"]
                    for f in json.loads(package.read("manifest.json"))["files"]
                }
            expected = {
                "world.sdf": detail["world_sha256"],
                "collision.stl": detail["collision_sha256"],
                "campus.obj": detail["mesh_sha256"],
                **{
                    "texture-" + k.removeprefix("photo") + ".jpg": v
                    for k, v in detail["textures"].items()
                },
            }
            if any(indexed.get(name) != digest for name, digest in expected.items()):
                raise ValueError(
                    "The Gaussian camera and simulated Munich photo-texture package differ"
                )
            alignment += ["--detail-world", source_world, "--detail-layer", layer]
    elif scene in {"delft-aula-library", "uiuc-engineering"}:
        model = surface.with_name("scene.ply")
        alignment = ["--world-sha256", manifest["sha256"]]
    elif scene == "haining":
        model = WORKSPACE / "Build/PhotoScenes/haining/gazebo/campus/campus.ply"
        package = archives(scene, "x500-depth")[0]
        with ZipFile(package) as source:
            for name in ("surface.dae", "texture.jpg", "geometry.json"):
                with (
                    source.open("normalized/map/gazebo/" + name) as packed,
                    (model.parent / name).open("rb") as local,
                ):
                    if (
                        hashlib.file_digest(packed, "sha256").digest()
                        != hashlib.file_digest(local, "sha256").digest()
                    ):
                        raise ValueError(
                            f"Haining's local Gaussian source differs from its map package: {name}"
                        )
        with model.open("rb") as stream:
            alignment = ["--world-sha256", hashlib.file_digest(stream, "sha256").hexdigest()]
    else:
        raise ValueError(f"No Gaussian camera source for {scene}")
    windows_args = [tools / "benchmark-ply.py", model, "--gazebo-stdio", *alignment]
    capture = [
        *WSL,
        "/usr/bin/python3",
        wsl(tools / "record-gaussians.py"),
        wsl(runtime / "simulation"),
        wsl(output),
        wsl(training),
        "-u",
        *(arg.as_posix() if isinstance(arg, Path) else arg for arg in windows_args),
    ]
    preview_var = "DRONEDREAM_GAZEBO_GAUSSIAN_PREVIEW"
    forwarded = [
        entry
        for entry in env.get("WSLENV", "").split(":")
        if entry and entry.split("/")[0] != preview_var
    ]
    env = {**env, preview_var: "1", "WSLENV": ":".join([*forwarded, preview_var + "/u"])}
    with (
        (output / "capture.log").open("x") as capture_log,
        (output / "observer.log").open("x") as observer_log,
        subprocess.Popen(capture, stdout=capture_log, stderr=subprocess.STDOUT) as camera,  # noqa: S603 - explicit tool argv; no shell.
    ):
        while not (output / "renderer.json").exists():
            if camera.poll() is not None:
                raise RuntimeError(
                    f"Gaussian camera startup failed before flight: {output / 'renderer.log'}"
                )
            time.sleep(0.2)
        with subprocess.Popen(  # noqa: S603 - explicit tool argv; no shell.
            [sys.executable, tools / "benchmark-photos.py", "observe-flight", output],
            stdout=observer_log,
            stderr=subprocess.STDOUT,
        ) as observer:
            flight = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603 - explicit tool argv; no shell.
            if (
                flight.returncode
                and not (runtime / "simulation/native-terminal-lifecycle.json").exists()
            ):
                (output / "flight-ended").touch()
            camera_code = camera.wait()
            if camera_code:
                (output / "flight-ended").touch()
            model_code = observer.wait()
            if flight.returncode or camera_code or model_code:
                raise RuntimeError(
                    "Flight "
                    f"{flight.returncode}"
                    ", camera "
                    f"{camera_code}"
                    ", observer "
                    f"{model_code}"
                    ": "
                    f"{output}"
                )
    responses = [
        json.loads(line) for line in (output / "model-observations.jsonl").read_bytes().splitlines()
    ]
    if not any(r.get("status") == "completed" for r in responses):
        raise RuntimeError(f"No successful Gaussian image observation in {output}")
    verify_workspace_preview(runtime, output)


def verify_workspace_preview(runtime, output):
    # Read the exact image exposed by the normal Gazebo onboard camera endpoint.
    from PIL import Image

    sim = runtime / "simulation"
    if json.loads((sim / "gazebo-session.json").read_bytes()).get("onboard_preview") != "gaussian":
        raise RuntimeError("Runtime did not select the Gaussian onboard preview")
    with Image.open(sim / "live-onboard.png") as preview:
        digest = hashlib.sha256(preview.convert("RGB").tobytes()).hexdigest()
    frames = [json.loads(row) for row in (output / "frames.jsonl").read_bytes().splitlines()]
    match = next((frame for frame in reversed(frames) if frame["rgb_sha256"] == digest), None)
    if match is None:
        raise RuntimeError("Runtime onboard preview does not match any Gazebo Gaussian readback")
    (output / "workspace-preview.json").write_text(
        json.dumps(
            {
                "png": match["png"],
                "rgb_sha256": digest,
                "simulation_time_ns": match["simulation_time_ns"],
            }
        )
        + "\n"
    )


def run_user_task(
    scene,
    vehicle,
    receipt_path,
    *,
    preparation_only=False,
    runtime_resources=None,
    ros_workspace=None,
    fresh=False,
    observe=False,
):
    """Bind only receipts from real runs and use the normal pluginized simulation entry points."""
    resources = CORE / "app/desktop/src-tauri/resources"
    receipt = AssetPairQualificationReceipt.model_validate_json(receipt_path.read_bytes())
    work = receipt_path.parent / "user-task"
    work.mkdir(exist_ok=True)
    plan = work / "planning"
    attempt = 1
    if observe and not fresh:
        prepared = [
            p
            for p in numbered_attempts(work, "planning")
            if (p / "acceptance-summary.json").is_file()
        ]
        if prepared:
            plan = prepared[-1]
    while (fresh and plan.exists()) or (
        (plan / "acceptance-failure.json").is_file()
        and not (plan / "acceptance-summary.json").is_file()
    ):
        attempt += 1
        plan = work / f"planning-attempt-{attempt}"
    message, target = TASKS[scene]
    if not (plan / "acceptance-summary.json").is_file():
        with tempfile.TemporaryDirectory(dir=work) as scratch:
            base = Path(scratch)
            bundle = base / "default-assets"
            bundle.mkdir()
            write_pair_bundle(bundle, scene, vehicle, receipt)
            isolator = (
                resources.parent / "binaries/dronedream-plugin-isolator-x86_64-pc-windows-msvc.exe"
            )
            with (work / "planning.log").open("ab") as log:
                subprocess.run(  # noqa: S603 - explicit tool argv; no shell.
                    [
                        sys.executable,
                        CORE / "scripts/mission/accept_planning.py",
                        plan,
                        base,
                        resources / "official-plugins",
                        "--provider",
                        "openai",
                        "--model",
                        "gpt-4.1",
                        "--message",
                        message,
                        "--start-entity",
                        "launch",
                        "--expected-target-entity",
                        target,
                        "--plugin-isolator",
                        isolator,
                        "--map-resource-id",
                        scene,
                        "--vehicle-resource-id",
                        "px4-" + vehicle,
                        "--user-round-trip",
                    ],
                    env=model_environment(),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=True,
                )
    if preparation_only:
        return (plan / "acceptance-summary.json").is_file()
    attempts = numbered_attempts(plan, "gazebo")
    runtime = plan / "gazebo"
    if attempts:
        last = attempts[-1]
        if (
            not observe
            and current_simulation_code(last)
            and round_trip_evidence(plan, last).get("passed")
        ):
            return True
        previous = 1 if last.name == "gazebo" else int(last.name.rsplit("-", 1)[1])
        runtime = plan / f"gazebo-attempt-{previous + 1}"
    with (plan / f"{runtime.name}.log").open("xb") as log:
        command = [
            sys.executable,
            CORE / "scripts/accept_runtime.py",
            plan,
            runtime,
            (runtime_resources or resources).resolve(),
            "--provider",
            "openai",
            "--model",
            "gpt-4.1",
            *(["--ros-workspace-override", ros_workspace.resolve()] if ros_workspace else []),
        ]
        actions = json.loads((plan / "plan/12-runtime-actions.json").read_bytes())
        if any(
            step["runtime_executor"] == "native.sensor.capture-rgb" for step in actions["steps"]
        ):
            command += ["--record-multimodal-dataset", "--multimodal-dataset-maximum-mib", "512"]
        if observe:
            run_with_camera(scene, runtime, command, model_environment(), log)
        else:
            subprocess.run(  # noqa: S603 - explicit tool argv; no shell.
                command, env=model_environment(), stdout=log, stderr=subprocess.STDOUT, check=True
            )
    return bool(
        round_trip_evidence(plan, runtime).get("passed")
        and (not observe or observed_landmark(runtime) == "likely_match")
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", choices=MAPS, action="append")
    parser.add_argument("--vehicle", choices=VEHICLES, action="append")
    parser.add_argument("--intent-only", action="store_true")
    parser.add_argument(
        "--report", action="store_true", help="Summarize measured evidence for all current pairs"
    )
    parser.add_argument(
        "--stage-verified", action="store_true", help="Prepare locally verified simulation pairs"
    )
    parser.add_argument(
        "--user-task",
        action="store_true",
        help="Run the full user task after exact-pair qualification",
    )
    parser.add_argument(
        "--prepare-user-task",
        action="store_true",
        help="Prepare the same task without starting Gazebo",
    )
    parser.add_argument(
        "--fresh-user-task", action="store_true", help="Start a new planning and execution attempt"
    )
    parser.add_argument(
        "--observe-gaussians",
        action="store_true",
        help="Capture and describe live virtual X500 Depth camera frames",
    )
    parser.add_argument("--runtime-resources", type=Path)
    parser.add_argument("--ros-workspace", type=Path)
    parser.add_argument(
        "--munich-photo-texture",
        type=Path,
        help="Directory with the repaired Munich package, native scene and Gaussian detail layer",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Repeat an unsuccessful basic flight in a fresh evidence directory",
    )
    args = parser.parse_args()
    if args.munich_photo_texture:
        MUNICH_PHOTO_TEXTURE = args.munich_photo_texture.resolve()
    if args.observe_gaussians and (not args.user_task or args.vehicle != ["x500-depth"]):
        parser.error("--observe-gaussians requires --user-task --vehicle x500-depth")
    if args.report or args.stage_verified:
        rows = write_matrix()
        if args.stage_verified:
            stage_verified(rows)
        sys.exit(0)
    if args.intent_only:
        pairs = [
            (scene, vehicle) for vehicle in args.vehicle or VEHICLES for scene in args.map or MAPS
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            understood = sum(pool.map(probe_intent, pairs))
        print(
            f"Matched natural-language destinations and returns: {understood}/{len(pairs)}.",
            flush=True,
        )
        sys.exit(0 if understood == len(pairs) else 1)
    installed = runtime_versions()
    passed, total = 0, 0
    for vehicle in args.vehicle or VEHICLES:
        for scene in args.map or MAPS:
            total += 1
            try:
                receipt = run_pair(scene, vehicle, installed, retry_failed=args.retry_failed)
                if receipt:
                    if args.user_task or args.prepare_user_task:
                        passed += run_user_task(
                            scene,
                            vehicle,
                            receipt,
                            preparation_only=args.prepare_user_task,
                            runtime_resources=args.runtime_resources,
                            ros_workspace=args.ros_workspace,
                            fresh=args.fresh_user_task,
                            observe=args.observe_gaussians,
                        )
                    else:
                        passed += 1
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                print(scene, vehicle, str(error), file=sys.stderr, flush=True)
    stage = (
        "prepared plans"
        if args.prepare_user_task
        else "visually verified user tasks"
        if args.observe_gaussians
        else "physical round trips"
        if args.user_task
        else "pair qualifications"
    )
    print(f"Verified {stage} on local inputs: {passed}/{total}.", flush=True)
    sys.exit(0 if passed == total else 1)
