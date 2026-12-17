from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from dronedream_agent_core.contracts import (
    CatalogEntity,
    GraphRoute,
    MapAsset,
    MapCatalog,
    MapEdge,
    MapNode,
    ModelCallRecord,
    Px4CoordinateContract,
    Px4Track,
    Px4TrackPoint,
    RouteQuery,
    RuntimeActionExecutionContract,
    RuntimeActionExecutionStep,
    RuntimeControlSession,
    RuntimeHoldAcknowledgement,
    RuntimeInterruptionDecision,
    RuntimeMessageClassification,
    RuntimeTrackProgress,
    RuntimeTrackRequest,
    RuntimeUserMessage,
    TaskGraph,
    TaskNode,
    Vector3,
    VehicleAsset,
    WorldTrackPoint,
)
from dronedream_agent_core.extensions import ExtensionRegistry
from dronedream_agent_core.hashing import sha256_json
from dronedream_agent_core.runtime import replan as runtime_replan
from dronedream_agent_core.runtime.interrupt import _runtime_adoption_gates
from dronedream_agent_core.runtime.replan import (
    _call_runtime_route,
    _revised_execution_artifacts,
    build_runtime_coverage_replacement,
    build_runtime_replacement,
    build_runtime_speed_replacement,
)
from dronedream_agent_core.tools import ToolPlugin, ToolRegistry


# 功能：
#   验证度量规划失败后保留失败回执并返回拓扑候选，不把候选误称为已通过安全验收。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_runtime_route_falls_back_to_topology_with_failed_metric_receipt() -> None:
    route = GraphRoute(
        start_node="office",
        goal_node="pickup",
        node_ids=["office", "pickup"],
        edge_ids=["office-pickup"],
        positions_m=[Vector3(x=0, y=0, z=1), Vector3(x=5, y=0, z=1)],
        route_length_m=5,
        all_edges_flight_verified=True,
    )
    registry = ToolRegistry(allowed_authorities={"plan"})
    registry.register(
        ToolPlugin(
            tool_id="planning.candidate-metric-geometry.candidate",
            version="1.0.0",
            authority="plan",
            input_type=RouteQuery,
            output_type=GraphRoute,
            handler=lambda _query: (_ for _ in ()).throw(
                ValueError("no metric route satisfies operational clearance")
            ),
            slot_id="planning.route-candidates",
            routing_metadata={"algorithm": "3d-a-star"},
        )
    )
    registry.register(
        ToolPlugin(
            tool_id="planning.topology.route",
            version="1.0.0",
            authority="plan",
            input_type=RouteQuery,
            output_type=GraphRoute,
            handler=lambda _query: route,
            slot_id="planning.route-strategy",
            routing_metadata={"algorithm": "dijkstra"},
        )
    )

    selected, receipts, used_metric = _call_runtime_route(
        registry,
        RouteQuery(start_node="office", goal_node="pickup"),
        planner_tool_ids=[
            "planning.candidate-metric-geometry.candidate",
            "planning.topology.route",
        ],
    )

    assert selected == route
    assert used_metric is False
    assert [receipt.outcome for receipt in receipts] == ["failed", "accepted"]
    assert receipts[0].tool_id == "planning.candidate-metric-geometry.candidate"
    assert receipts[1].tool_id == "planning.topology.route"


# 功能：
#   创建带一个未完成取件动作的执行修订输入，用于验证重绑及损坏合同拒绝。
# 输入：
#   无。
# 输出：
#   inputs：任务图、动作合同、世界轨迹及目标映射的构建参数。
def _execution_inputs() -> dict[str, Any]:
    graph = MapAsset(
        asset_id="map-revision",
        name="Revision map",
        nodes=[
            MapNode(
                node_id="old-pickup",
                label="Old pickup",
                position_m=Vector3(x=0, y=0, z=1),
                semantic="pickup",
            ),
            MapNode(
                node_id="new-pickup",
                label="New pickup",
                position_m=Vector3(x=5, y=0, z=1),
                semantic="pickup",
            ),
            MapNode(
                node_id="office",
                label="Office",
                position_m=Vector3(x=10, y=0, z=1),
                semantic="office",
            ),
        ],
        edges=[
            MapEdge(
                edge_id="old-new",
                from_node="old-pickup",
                to_node="new-pickup",
                distance_m=5,
                minimum_clearance_m=2,
                speed_limit_mps=1,
            ),
            MapEdge(
                edge_id="new-office",
                from_node="new-pickup",
                to_node="office",
                distance_m=5,
                minimum_clearance_m=2,
                speed_limit_mps=1,
            ),
        ],
        named_entities={
            "old-pickup": "old-pickup",
            "new-pickup": "new-pickup",
            "office": "office",
        },
    )
    track = Px4Track(
        coordinate_contract=Px4CoordinateContract(
            model_root_world_enu_m=[0, 0, 0],
            collision_center_offset_model_m=[0.0, 0.0, 0.2],
        ),
        points=[
            Px4TrackPoint(x=0, y=0, z=0.8, phase="launch", speed_limit_mps=1),
            Px4TrackPoint(x=0, y=5, z=0.8, phase="pickup", speed_limit_mps=1),
            Px4TrackPoint(x=0, y=10, z=0.8, phase="land", speed_limit_mps=1),
        ],
        source_world_points=[
            WorldTrackPoint(east_m=0, north_m=0, up_m=1),
            WorldTrackPoint(east_m=5, north_m=0, up_m=1),
            WorldTrackPoint(east_m=10, north_m=0, up_m=1),
        ],
        waypoint_hold_seconds=0.2,
    )
    task_graph = TaskGraph(
        nodes=[
            TaskNode(
                task_id="task-pickup",
                action="pickup",
                target_node="old-pickup",
                success_evidence=["payload attached"],
                fallback="land",
            )
        ]
    )
    actions = RuntimeActionExecutionContract(
        contract_id="mission-contract-revision",
        task_graph_sha256=sha256_json(task_graph),
        domain_action_catalog_sha256="1" * 64,
        adapter_catalog_sha256="2" * 64,
        steps=[
            RuntimeActionExecutionStep(
                step_id="action-001",
                task_id="task-pickup",
                action="pickup",
                target_node="old-pickup",
                trigger="checkpoint",
                checkpoint_id="checkpoint-001",
                runtime_executor="native.payload.pickup",
                adapter_id="adapter.payload",
                driver="gazebo-payload",
                required_success_evidence=["payload attached"],
                max_attempts=2,
                fallback="land",
                timeout_seconds=10,
                authority="actuate",
            )
        ],
    )

    inputs = dict(
        task_graph=task_graph,
        prior_actions=actions,
        completed_step_ids=set(),
        replacement_sequence=1,
        graph=graph,
        track=track,
        target_node="new-pickup",
        return_node="office",
        prior_target_node="old-pickup",
        prior_return_node="office",
        amendment_action="redirect",
    )
    return inputs


# 功能：
#   验证连续改地点同步重绑任务、动作与检查点，并为被替代动作分配不重复的标识。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_runtime_execution_revision_rebinds_actions_and_never_reuses_ids() -> None:
    inputs = _execution_inputs()
    graph, track = inputs["graph"], inputs["track"]
    revised_graph, checkpoints, revised_actions, superseded = _revised_execution_artifacts(**inputs)
    assert revised_graph is not None
    assert checkpoints is not None
    assert revised_actions is not None
    assert revised_graph.nodes[0].target_node == "new-pickup"
    assert revised_actions.steps[0].target_node == "new-pickup"
    assert revised_actions.steps[0].step_id == "action-629"
    assert revised_actions.steps[0].checkpoint_id == "checkpoint-629"
    assert superseded == ["action-001"]

    next_graph, _, next_actions, next_superseded = _revised_execution_artifacts(
        task_graph=revised_graph,
        prior_actions=revised_actions,
        completed_step_ids=set(),
        replacement_sequence=2,
        graph=graph,
        track=track,
        target_node="office",
        return_node="office",
        prior_target_node="new-pickup",
        prior_return_node="office",
        amendment_action="redirect",
    )
    assert next_graph is not None
    assert next_actions is not None
    assert next_graph.nodes[0].target_node == "office"
    assert next_actions.steps[0].step_id == "action-757"
    assert next_actions.steps[0].step_id != revised_actions.steps[0].step_id
    assert next_superseded == ["action-629"]


def test_redirect_rebinds_camera_observation_target_without_mutating_prior_revision():
    from dronedream_agent_core.vision.review import ObservationRequirement

    inputs = _execution_inputs()
    task = inputs["task_graph"].nodes[0]
    task.action = "inspection.capture-rgb"
    prior = inputs["prior_actions"]
    step = prior.steps[0]
    step.action = task.action
    step.driver = "mavsdk-camera"
    step.runtime_executor = "native.sensor.capture-rgb"
    step.parameters["observation"] = ObservationRequirement(
        objective="去旧地点看看，完了回来",
        target_node="old-pickup",
    ).model_dump(mode="json")
    prior.task_graph_sha256 = sha256_json(inputs["task_graph"])
    revised_graph, _, revised, _ = _revised_execution_artifacts(**inputs)
    requirement = revised.steps[0].parameters["observation"]
    assert requirement["target_node"] == "new-pickup"
    assert requirement["original_target_node"] == "old-pickup"
    assert requirement["target_label"] == inputs["graph"].nodes[1].label
    assert requirement["target_aliases"] == ["new-pickup"]
    assert step.parameters["observation"]["target_node"] == "old-pickup"
    _, _, again, _ = _revised_execution_artifacts(
        **{
            **inputs,
            "task_graph": revised_graph,
            "prior_actions": revised,
            "target_node": "office",
            "prior_target_node": "new-pickup",
            "replacement_sequence": 2,
        }
    )
    latest = again.steps[0].parameters["observation"]
    assert latest["target_node"] == "office"
    assert latest["original_target_node"] == "old-pickup"
    assert latest["target_aliases"] == ["office"]
    assert latest["objective"] == requirement["objective"]
    assert revised.steps[0].parameters["observation"]["target_node"] == "new-pickup"


@pytest.mark.parametrize("target", ["new-pickup", "old-pickup"])
def test_redirect_rebinds_subject_even_when_buildings_share_an_approach(tmp_path, target):
    from test_observation import _mapped_subject

    from dronedream_agent_core.vision.review import ObservationRequirement

    _, _, catalog, semantic = _mapped_subject(tmp_path)
    inputs = _execution_inputs()
    inputs["graph"].named_entities.update(hall="old-pickup", library=target)
    inputs.update(target_node=target, catalog=catalog, semantic_path=semantic,
                  observation_entity="library")
    if target == "old-pickup":
        # The replacement must explicitly visit this shared approach after launch.
        inputs["track"].points[1] = inputs["track"].points[0].model_copy(
            update={"phase": "pickup"}, deep=True)
        inputs["track"].source_world_points[1] = (
            inputs["track"].source_world_points[0].model_copy(deep=True))
    task = inputs["task_graph"].nodes[0]
    task.action = "inspection.capture-rgb"
    prior = inputs["prior_actions"]
    step = prior.steps[0]
    step.action, step.driver = task.action, "mavsdk-camera"
    step.runtime_executor = "native.sensor.capture-rgb"
    step.parameters["observation"] = ObservationRequirement(
        objective="去大礼堂外面看看", target_node="old-pickup",
    ).for_target("old-pickup", inputs["graph"], catalog=catalog, entity="hall",
                 semantic_path=semantic).model_dump(mode="json")
    prior.task_graph_sha256 = sha256_json(inputs["task_graph"])
    _, _, revised, _ = _revised_execution_artifacts(**inputs)
    context = revised.steps[0].parameters["observation"]["map_context"]
    assert context["subject"]["entity_id"] == "library"
    assert step.parameters["observation"]["map_context"]["subject"]["entity_id"] == "hall"


# 功能：
#   构造共享的改令测试输入；临时语义图只有远处墙体，不代表产品学校地图或飞行验收。
# 输入：
#   tmp_path：pytest 分配的独立测试目录。
# 输出：
#   inputs：重规划构建器需要的消息、悬停、地图、车辆及绑定摘要。
def _replan_inputs(tmp_path: Path) -> dict[str, Any]:
    now = datetime.now(UTC)
    graph = MapAsset(
        asset_id="map-a",
        name="map",
        nodes=[
            MapNode(
                node_id="office",
                label="Office",
                position_m=Vector3(x=0, y=0, z=1),
                semantic="office",
            ),
            MapNode(
                node_id="guard-house",
                label="Guard house",
                position_m=Vector3(x=5, y=0, z=1),
                semantic="pickup",
            ),
        ],
        edges=[
            MapEdge(
                edge_id="office-guard",
                from_node="office",
                to_node="guard-house",
                distance_m=5,
                minimum_clearance_m=2,
                speed_limit_mps=1,
                qualification="flight-verified",
                evidence_sha256="1" * 64,
            )
        ],
        named_entities={"office": "office", "guard-house": "guard-house"},
    )
    semantic = tmp_path / "semantic.json"
    semantic.write_text(
        json.dumps(
            {
                "collision_primitives": [
                    {
                        "name": "far-wall",
                        "center_x": 100,
                        "center_y": 100,
                        "center_z": 1,
                        "size_x": 1,
                        "size_y": 1,
                        "size_z": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    catalog = MapCatalog(
        scene_id="scene-a",
        semantic_sha256="2" * 64,
        entities=[
            CatalogEntity(
                entity_id="guard-house",
                aliases=["guard-house", "保安亭"],
                position_m=Vector3(x=5, y=0, z=1),
                semantic="pickup",
                source_pointer="/guard-house",
            )
        ],
        topology_available=True,
    )
    vehicle = VehicleAsset(
        asset_id="vehicle-a",
        name="vehicle",
        dry_mass_kg=1,
        max_takeoff_mass_kg=2,
        body_radius_m=0.2,
        body_height_m=0.2,
        max_speed_mps=2,
        max_acceleration_mps2=2,
        qualified_range_m=1000,
        reserve_battery_percent=20,
        max_pickup_payload_kg=0.5,
        sensors=["camera"],
    )
    prior_track = Px4Track(
        coordinate_contract=Px4CoordinateContract(
            model_root_world_enu_m=[0, 0, 0],
            collision_center_offset_model_m=[0.0, 0.0, 0.2],
        ),
        points=[
            Px4TrackPoint(x=0, y=0, z=0.8, phase="launch", speed_limit_mps=1),
            Px4TrackPoint(x=0, y=5, z=0.8, phase="land", speed_limit_mps=1),
        ],
        source_world_points=[
            WorldTrackPoint(east_m=0, north_m=0, up_m=1),
            WorldTrackPoint(east_m=5, north_m=0, up_m=1),
        ],
        waypoint_hold_seconds=0.2,
    )
    message = RuntimeUserMessage(
        message_id="runtime-msg-" + "a" * 32,
        conversation_id="conversation-a",
        mission_id="mission-" + "b" * 32,
        plan_revision_id="plan-" + "c" * 32,
        contract_id="mission-contract-a",
        execution_id="execution-" + "d" * 32,
        text="改去保安亭取外卖，再返回办公室",
        submitted_at=now,
    )
    acknowledgement = RuntimeHoldAcknowledgement(
        message_sha256=sha256_json(message),
        message_id=message.message_id,
        execution_id=message.execution_id,
        interrupted_phase="TRACK",
        schedule_index=10,
        track_progress=RuntimeTrackProgress(
            track_sha256=sha256_json(prior_track), next_track_point_index=1
        ),
        detected_at=now,
        detection_latency_ms=20,
        stable_at=now,
        stabilization_latency_ms=900,
        frozen_command_ned_m=Vector3(x=0, y=0, z=-0.8),
        hold_command_ned_m=Vector3(x=0, y=0, z=-0.8),
        observed_position_ned_m=Vector3(x=0, y=0, z=-0.8),
        observed_velocity_ned_mps=Vector3(x=0, y=0, z=0),
        position_error_m=0,
        speed_mps=0,
        localization_variance_m2=0.0001,
        localization_observed_at_unix_ms=round(now.timestamp() * 1000),
        deterministic_gates={"stable": True},
    )
    classification = RuntimeMessageClassification(
        message_kind="mission_amendment",
        requested_action="replan",
        target_entity="校园门口的保安亭",
        requires_plan_revision=True,
        route_planner_tool_ids=["planning.candidate-metric-geometry.candidate"],
        summary="Change pickup destination to the guard house.",
    )
    decision = RuntimeInterruptionDecision(
        message_sha256=sha256_json(message),
        hold_ack_sha256=sha256_json(acknowledgement),
        classification=classification,
        model_call=ModelCallRecord(
            call_id="model-" + "e" * 24,
            role="runtime_message_classifier",
            attempt=1,
            input_sha256="3" * 64,
            output_sha256=sha256_json(classification),
            output_schema="RuntimeMessageClassification",
            provider="openai",
            model="gpt-test",
            latency_ms=10,
            created_at=now,
        ),
        authorized_action="hold_for_replan",
        authorization_gates={"stable": True},
        decision_reason="Destination changed.",
    )
    semantic_sha256 = hashlib.sha256(semantic.read_bytes()).hexdigest()

    inputs = dict(
        message=message,
        acknowledgement=acknowledgement,
        decision=decision,
        replacement_sequence=1,
        prior_track_sha256=sha256_json(prior_track),
        prior_track=prior_track,
        graph=graph,
        catalog=catalog,
        semantic_path=semantic,
        vehicle=vehicle,
        expected_map_sha256=sha256_json(graph),
        expected_semantic_sha256=semantic_sha256,
        expected_vehicle_asset_id=vehicle.asset_id,
        return_node="office",
    )
    return inputs


# 功能：
#   用真实本地规划插件验证改地点、改返航点、限速和覆盖轨迹，以及采纳记录的摘要绑定。
# 输入：
#   tmp_path：本测试独立的语义资产目录。
# 输出：
#   None：不返回业务数据。
def test_runtime_destination_change_builds_bound_clear_replacement(tmp_path: Path) -> None:
    inputs = _replan_inputs(tmp_path)
    message, acknowledgement, decision = (
        inputs["message"],
        inputs["acknowledgement"],
        inputs["decision"],
    )
    graph, catalog, vehicle = inputs["graph"], inputs["catalog"], inputs["vehicle"]
    semantic, semantic_sha256 = inputs["semantic_path"], inputs["expected_semantic_sha256"]
    prior_track, classification = inputs["prior_track"], decision.classification
    now = message.submitted_at
    replacement = build_runtime_replacement(**inputs)

    assert replacement.target_node == "guard-house"
    assert replacement.route.node_ids == [
        "runtime-current",
        "office",
        "guard-house",
        "office",
    ]
    assert replacement.clearance.accepted

    return_message = message.model_copy(
        update={
            "message_id": "runtime-msg-" + "f" * 32,
            "text": "返航点改成办公室，但先继续当前取件任务",
        }
    )
    return_acknowledgement = acknowledgement.model_copy(
        update={
            "message_id": return_message.message_id,
            "message_sha256": sha256_json(return_message),
        }
    )
    return_classification = classification.model_copy(
        update={
            "requested_action": "set_return_point",
            "target_entity": "office",
            "summary": "Keep the objective and change only the return point.",
        }
    )
    return_decision = decision.model_copy(
        update={
            "message_sha256": sha256_json(return_message),
            "hold_ack_sha256": sha256_json(return_acknowledgement),
            "classification": return_classification,
        }
    )
    changed_return = build_runtime_replacement(
        message=return_message,
        acknowledgement=return_acknowledgement,
        decision=return_decision,
        replacement_sequence=2,
        prior_track_sha256=sha256_json(prior_track),
        prior_track=prior_track,
        graph=graph,
        catalog=catalog,
        semantic_path=semantic,
        vehicle=vehicle,
        expected_map_sha256=sha256_json(graph),
        expected_semantic_sha256=semantic_sha256,
        expected_vehicle_asset_id=vehicle.asset_id,
        return_node="office",
        active_target_node="guard-house",
    )

    assert changed_return.target_node == "guard-house"
    assert changed_return.return_node == "office"
    assert changed_return.amendment_parameters["new_return_node"] == "office"
    assert "guard-house" in changed_return.route.node_ids
    assert replacement.track.points[0].x == 0
    assert replacement.track.points[0].y == 0
    assert replacement.track.points[-1].phase == "land"
    assert all(replacement.deterministic_gates.values())

    session = RuntimeControlSession(
        conversation_id=message.conversation_id,
        mission_id=message.mission_id,
        plan_revision_id=message.plan_revision_id,
        contract_id=message.contract_id,
        execution_id=message.execution_id,
        prepared_mission_sha256="f" * 64,
        created_at=now,
    )
    adoption = {
        "message_id": message.message_id,
        "execution_id": message.execution_id,
        "replacement_sequence": replacement.replacement_sequence,
        "replacement_sha256": sha256_json(replacement),
        "track_sha256": sha256_json(replacement.track),
    }
    assert all(
        _runtime_adoption_gates(
            adoption=adoption,
            replacement=replacement,
            session=session,
        ).values()
    )
    adoption["track_sha256"] = "0" * 64
    assert not _runtime_adoption_gates(
        adoption=adoption,
        replacement=replacement,
        session=session,
    )["track_hash"]

    speed_message = message.model_copy(
        update={
            "message_id": "runtime-msg-" + "9" * 32,
            "text": "后续速度调整为每秒 0.3 米",
        }
    )
    speed_ack = acknowledgement.model_copy(
        update={
            "message_id": speed_message.message_id,
            "message_sha256": sha256_json(speed_message),
            "track_progress": RuntimeTrackProgress(
                track_sha256=sha256_json(replacement.track), next_track_point_index=1
            ),
        }
    )
    speed_classification = RuntimeMessageClassification(
        message_kind="motion_adjustment",
        requested_action="set_speed",
        requires_plan_revision=True,
        summary="Cap the remaining trajectory speed.",
        parameters={"maximum_speed_mps": 0.3},
    )
    speed_decision = decision.model_copy(
        update={
            "message_sha256": sha256_json(speed_message),
            "hold_ack_sha256": sha256_json(speed_ack),
            "classification": speed_classification,
        }
    )

    speed_replacement = build_runtime_speed_replacement(
        message=speed_message,
        acknowledgement=speed_ack,
        decision=speed_decision,
        replacement_sequence=2,
        prior_track_sha256=sha256_json(replacement.track),
        prior_track=replacement.track,
        graph=graph,
        semantic_path=semantic,
        vehicle=vehicle,
        expected_map_sha256=sha256_json(graph),
        expected_semantic_sha256=semantic_sha256,
        expected_vehicle_asset_id=vehicle.asset_id,
        active_route_planner_tool_ids=replacement.route_planner_tool_ids,
    )

    assert speed_replacement.amendment_action == "set_speed"
    assert speed_replacement.route_planner_tool_ids == replacement.route_planner_tool_ids
    assert speed_replacement.amendment_parameters == {"maximum_speed_mps": 0.3}
    assert all(point.speed_limit_mps <= 0.3 for point in speed_replacement.track.points)
    assert speed_replacement.track.points[0].x == speed_ack.observed_position_ned_m.x
    assert speed_replacement.track.points[0].y == speed_ack.observed_position_ned_m.y
    assert all(speed_replacement.deterministic_gates.values())

    coverage_message = message.model_copy(
        update={
            "message_id": "runtime-msg-" + "8" * 32,
            "text": "把保安亭周围两米见方的区域往复覆盖一遍",
        }
    )
    coverage_ack = acknowledgement.model_copy(
        update={
            "message_id": coverage_message.message_id,
            "message_sha256": sha256_json(coverage_message),
        }
    )
    coverage_classification = RuntimeMessageClassification(
        message_kind="mission_amendment",
        requested_action="set_coverage",
        target_entity="guard-house",
        requires_plan_revision=True,
        route_planner_tool_ids=["planning.candidate-metric-geometry.candidate"],
        summary="Cover the guard-house area.",
        parameters={
            "width_m": 2.0,
            "height_m": 2.0,
            "lane_spacing_m": 0.5,
            "boundary_margin_m": 0.2,
            "altitude_m": 1.0,
        },
    )
    coverage_decision = decision.model_copy(
        update={
            "message_sha256": sha256_json(coverage_message),
            "hold_ack_sha256": sha256_json(coverage_ack),
            "classification": coverage_classification,
        }
    )
    coverage = build_runtime_coverage_replacement(
        message=coverage_message,
        acknowledgement=coverage_ack,
        decision=coverage_decision,
        replacement_sequence=3,
        prior_track_sha256=sha256_json(speed_replacement.track),
        prior_track=speed_replacement.track,
        graph=graph,
        catalog=catalog,
        semantic_path=semantic,
        vehicle=vehicle,
        expected_map_sha256=sha256_json(graph),
        expected_semantic_sha256=semantic_sha256,
        expected_vehicle_asset_id=vehicle.asset_id,
        return_node="office",
    )
    assert coverage.route_planner_tool_ids == coverage_classification.route_planner_tool_ids

    assert coverage.amendment_action == "set_coverage"
    assert coverage.amendment_parameters["pattern"] == "lawnmower"
    assert coverage.amendment_parameters["lane_count"] >= 2
    assert (
        len([node for node in coverage.route.node_ids if node.startswith("runtime-coverage-")]) >= 4
    )
    assert coverage.route.goal_node == "office"
    assert all(coverage.deterministic_gates.values())


# 功能：
#   为地点、限速和覆盖三个入口提供同源合法输入，分别检验共享门控确实接入各分支。
# 输入：
#   tmp_path：独立语义资产目录。
#   mode：待测重规划入口类别。
# 输出：
#   case：构建函数与对应关键字参数的二元组。
def _mode_inputs(tmp_path: Path, mode: str):
    inputs = _replan_inputs(tmp_path)
    builder = runtime_replan.build_runtime_replacement
    if mode != "destination":
        decision = inputs["decision"]
        classification = decision.classification.model_copy(
            update={
                "requested_action": "set_speed" if mode == "speed" else "set_coverage",
                "parameters": {"maximum_speed_mps": 0.3}
                if mode == "speed"
                else {
                    "width_m": 2.0,
                    "height_m": 2.0,
                    "lane_spacing_m": 0.5,
                    "boundary_margin_m": 0.2,
                    "altitude_m": 1.0,
                },
            }
        )
        inputs["decision"] = decision.model_copy(update={"classification": classification})
        if mode == "speed":
            builder = runtime_replan.build_runtime_speed_replacement
            inputs.pop("catalog")
            inputs["active_return_node"] = inputs.pop("return_node")
        else:
            builder = runtime_replan.build_runtime_coverage_replacement
    case = builder, inputs
    return case


# 功能：
#   在真实插件返回后注入错配证据，单独检验重规划消费端，而非声称注册器会生成坏数据。
# 输入：
#   tmp_path：独立测试资产目录。
#   monkeypatch：临时替换插件结果的夹具。
#   fault：错配净空或轨迹的具体位置。
#   mode：地点、限速或覆盖构建分支。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("fault", ["route_hash", "semantic_hash", "collision", "world", "local"])
@pytest.mark.parametrize("mode", ["destination", "speed", "coverage"])
def test_replan_rejects_mismatched_tool_evidence(tmp_path, monkeypatch, fault, mode) -> None:
    builder, inputs = _mode_inputs(tmp_path, mode)
    original = ToolRegistry.call_slot

    # 功能：
    #   先执行正常工具再改写返回值，保留原回执，模拟消费边界收到不一致制品。
    # 输入：
    #   registry：当前工具注册器。
    #   slot_id：工具槽标识。
    #   request：原始类型化工具请求。
    # 输出：
    #   result：注入故障后的制品与原回执。
    def corrupt(registry, slot_id, request):
        value, receipt = original(registry, slot_id, request)
        if slot_id == "safety.route-clearance":
            field = {"route_hash": "route_sha256", "semantic_hash": "semantic_sha256"}.get(fault)
            if field:
                value = value.model_copy(update={field: "0" * 64})
            elif fault == "collision":
                value = value.model_copy(update={"collision_count": 1})
        elif slot_id == "runtime.track-export" and fault in {"world", "local"}:
            assert isinstance(request, RuntimeTrackRequest)
            value = value.model_copy(deep=True)
            # 不改第一点，以防只验证起点的实现意外通过这些对照。
            if fault == "world":
                value.source_world_points[1].east_m += 1.0
            else:
                value.points[1].y += 1.0
        result = value, receipt
        return result

    monkeypatch.setattr(ToolRegistry, "call_slot", corrupt)
    with pytest.raises(runtime_replan.RuntimeReplanError, match="GATE_FAILED"):
        builder(**inputs)


# 功能：
#   验证错误的原轨迹摘要或悬停身份不能通过重新计算决定摘要变成合法改令。
# 输入：
#   tmp_path：独立测试目录。
#   fault：本次破坏的输入绑定。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("fault", ["prior_hash", "ack_message", "ack_execution", "empty_gates"])
def test_replan_rejects_input_binding_mismatch(tmp_path: Path, fault: str) -> None:
    inputs = _replan_inputs(tmp_path)
    ack = inputs["acknowledgement"]
    if fault == "prior_hash":
        inputs["prior_track_sha256"] = "0" * 64
    else:
        updates = {
            "ack_message": {"message_sha256": "0" * 64},
            "ack_execution": {"execution_id": "execution-" + "0" * 32},
            "empty_gates": {"deterministic_gates": {}},
        }
        ack = ack.model_copy(update=updates[fault])
        inputs["acknowledgement"] = ack
        inputs["decision"] = inputs["decision"].model_copy(
            update={"hold_ack_sha256": sha256_json(ack)}
        )
    with pytest.raises(runtime_replan.RuntimeReplanError, match="INPUT_BINDING"):
        runtime_replan.build_runtime_replacement(**inputs)


# 功能：
#   重名别名应拒绝猜测，字面图节点仍可精确指定；空白输入不能匹配空别名。
# 输入：
#   tmp_path：共享合法地图夹具的目录。
# 输出：
#   None：不返回业务数据。
def test_replan_alias_resolution_is_unambiguous(tmp_path: Path) -> None:
    inputs = _replan_inputs(tmp_path)
    graph, catalog = inputs["graph"], inputs["catalog"]
    first = catalog.entities[0].model_copy(update={"aliases": ["front desk", ""]})
    second = CatalogEntity(
        entity_id="office",
        aliases=["Front Desk"],
        position_m=graph.nodes[0].position_m,
        semantic="office",
        source_pointer="/office",
    )
    catalog = catalog.model_copy(update={"entities": [first, second]})
    with pytest.raises(runtime_replan.RuntimeReplanError, match="AMBIGUOUS"):
        runtime_replan._resolve_target("front desk", catalog, graph)
    with pytest.raises(runtime_replan.RuntimeReplanError, match="UNRESOLVED"):
        runtime_replan._resolve_target("   ", catalog, graph)
    assert runtime_replan._resolve_target("office", catalog, graph) == "office"


# 功能：
#   图别名引用已不存在的节点时明确拒绝，不能把失效地图引用继续交给路径工具。
# 输入：
#   tmp_path：测试图目录。
# 输出：
#   None：不返回业务数据。
def test_replan_rejects_dangling_named_entity(tmp_path: Path) -> None:
    inputs = _replan_inputs(tmp_path)
    graph = inputs["graph"].model_copy(update={"named_entities": {"lost": "removed-node"}})
    with pytest.raises(runtime_replan.RuntimeReplanError, match="UNRESOLVED"):
        runtime_replan._resolve_target("lost", inputs["catalog"], graph)


# 功能：
#   检验不能把部分缺失或摘要错配的活动执行合同重新绑定成看似完整的新合同。
# 输入：
#   fault：缺失或破坏的活动制品字段。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("fault", ["graph_missing", "actions_missing", "graph_hash", "task_target"])
def test_execution_revision_rejects_inconsistent_source(fault: str) -> None:
    inputs = _execution_inputs()
    if fault == "graph_missing":
        inputs["task_graph"] = None
    elif fault == "actions_missing":
        inputs["prior_actions"] = None
    elif fault == "graph_hash":
        inputs["prior_actions"].task_graph_sha256 = "0" * 64
    else:
        inputs["prior_actions"].steps[0].target_node = "office"
    with pytest.raises(runtime_replan.RuntimeReplanError, match="SOURCE"):
        runtime_replan._revised_execution_artifacts(**inputs)


# 功能：
#   连续两次改令时，尚未执行的 post-replan 外设动作继续在采纳后触发，不移到目的地。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_execution_revision_preserves_post_replan_trigger() -> None:
    inputs = _execution_inputs()
    step = (
        inputs["prior_actions"]
        .steps[0]
        .model_copy(update={"trigger": "post-replan", "checkpoint_id": None})
    )
    inputs["prior_actions"] = inputs["prior_actions"].model_copy(update={"steps": [step]})
    _, _, actions, superseded = runtime_replan._revised_execution_artifacts(**inputs)
    assert actions.steps[0].trigger == "post-replan"
    assert actions.steps[0].checkpoint_id is None
    assert superseded == [step.step_id]


# 功能：
#   替换轨迹不经过未完成动作的目的地时拒绝挂靠远处最近点，避免异地执行取件。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_execution_revision_rejects_action_target_outside_track() -> None:
    inputs = _execution_inputs()
    # 只把整条轨迹沿北向平移，不改地图目标，制造真实的“最近但未到达”情况。
    for world, local in zip(
        inputs["track"].source_world_points, inputs["track"].points, strict=True
    ):
        world.north_m += 20.0
        local.x += 20.0
    with pytest.raises(runtime_replan.RuntimeReplanError, match="TARGET_NOT_ON_TRACK"):
        runtime_replan._revised_execution_artifacts(**inputs)


# 功能：
#   地点和覆盖入口均须严格执行锚点策略，不能让布尔距离或未满足的已验证边要求通过。
# 输入：
#   tmp_path：独立地图目录。
#   monkeypatch：在合法策略输出后注入故障。
#   mode：地点或覆盖入口。
#   fault：非法距离或被忽略的锚点约束。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("mode", ["destination", "coverage"])
@pytest.mark.parametrize("fault", ["boolean_distance", "unverified_anchor"])
def test_replan_anchor_policy_is_consistent(tmp_path, monkeypatch, mode, fault) -> None:
    builder, inputs = _mode_inputs(tmp_path, mode)
    if fault == "unverified_anchor":
        # 修改图后同步摘要，避免在别的绑定门控处失败而掩盖锚点检查。
        edge = inputs["graph"].edges[0].model_copy(update={"qualification": "geometry-derived"})
        inputs["graph"] = inputs["graph"].model_copy(update={"edges": [edge]})
        inputs["expected_map_sha256"] = sha256_json(inputs["graph"])
    original = ExtensionRegistry.invoke_single

    # 功能：
    #   保留其他扩展实际调用，只在锚点输出处替换策略字段。
    # 输入：
    #   registry：扩展注册器。
    #   slot_id：扩展槽。
    #   hook：钩子名称。
    #   kwargs：原始钩子上下文。
    # 输出：
    #   result：策略输出及原回执。
    def policy(registry, slot_id, hook, **kwargs):
        value, receipts = original(registry, slot_id, hook, **kwargs)
        if slot_id == "runtime.replan-policy":
            value = {**value, "requires_flight_verified_anchor": fault == "unverified_anchor"}
            if fault == "boolean_distance":
                value["maximum_join_distance_m"] = True
        result = value, receipts
        return result

    monkeypatch.setattr(ExtensionRegistry, "invoke_single", policy)
    with pytest.raises(
        runtime_replan.RuntimeReplanError, match="POLICY_INVALID|NOT_FLIGHT_VERIFIED"
    ):
        builder(**inputs)
