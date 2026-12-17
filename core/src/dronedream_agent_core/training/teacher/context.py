"""Label-only native pose/timing binding shared by step and stream imitation."""

from dataclasses import replace

from dronedream_agent_core.control.evidence import ControlApplicationRecord
from dronedream_agent_core.control.timing import LOCAL_CONTROL_MAXIMUM_AGE_SECONDS
from dronedream_agent_core.control.uncertainty import localization_uncertainty_margin_m
from dronedream_agent_core.perception.encoders import RealtimeFeatureSnapshot
from dronedream_plugin_sdk.protocol import copy_json

from ...contracts import QuaternionWxyz, RuntimeLocalSafetyObservation, Vector3
from ...hashing import sha256_json
from ..flight_environment import FlightObservation
from .counterfactual import CounterfactualConfig, CounterfactualState


# 功能：
#   复制教师上下文中可变的坐标、姿态和动态障碍，不让调用方污染缓存的独立真值。
# 输入：
#   state：只供离线监督的已验证上下文。
# 输出：
#   owned：独立持有所有嵌套模型的上下文。
def copy_grounded_state(state: CounterfactualState) -> CounterfactualState:
    owned = replace(
        state,
        position=state.position.model_copy(deep=True),
        velocity=state.velocity.model_copy(deep=True),
        orientation=state.orientation.model_copy(deep=True),
        goal=state.goal.model_copy(deep=True),
        dynamic_obstacles=tuple(row.model_copy(deep=True) for row in state.dynamic_obstacles),
    )
    return owned


# 功能：
#   1. 绑定原始观测与快照，将及时的独立仿真见证外推到源观测时刻并保留不确定度。
#   2. 构造只供离线监督的上下文及摘要回执，不将特权真值合并进学生输入。
#   3. 保留机载定位方差对应的三倍标准差余量，不让精确仿真真值掩盖学生的误差。
# 输入：
#   observation：学生当时获得的原始观测。
#   snapshot：与观测摘要一致的原输入快照。
#   witness：独立仿真真值，不是模型预测。
#   application：实际接受控制的回执。
#   teacher：提供名义加速度边界的离线教师。
#   binding：上层完成停止和来源验证后传入的严格 JSON 绑定信息。
# 输出：
#   state：与来源时刻对齐的独立教师上下文。
#   context：包含原始见证、时间偏移和绑定信息的独立回执。
def teacher_context(observation, snapshot, witness, application, teacher, *, binding):
    if (
        not isinstance(observation, FlightObservation)
        or not isinstance(witness, RuntimeLocalSafetyObservation)
        or not isinstance(application, ControlApplicationRecord)
        or type(snapshot) is not dict
        or type(binding) is not dict
    ):
        raise ValueError("DAGGER_NATIVE_CONTEXT_INPUT_INVALID")
    observation = FlightObservation.model_validate(observation.model_dump())
    witness = RuntimeLocalSafetyObservation.model_validate(witness.model_dump())
    application = ControlApplicationRecord.model_validate(application.model_dump())
    snapshot, binding = copy_json(snapshot), copy_json(binding)
    config = CounterfactualConfig.model_validate(teacher.config.model_dump())
    content = dict(snapshot)
    digest = content.pop("snapshot_sha256", None)
    if digest != sha256_json(content) or digest != observation.sample.source_snapshot_sha256:
        raise ValueError("DAGGER_NATIVE_CONTEXT_SNAPSHOT_MISMATCH")
    source_ms = observation.sample.temporal_evidence.observed_at_unix_ms
    reference = snapshot.get("control_reference_observed_at_unix_ms")
    maximum_age_ms = round(LOCAL_CONTROL_MAXIMUM_AGE_SECONDS * 1000)
    # 控制参考钟是组装快照时刻，不等于传感器采样钟；允许有界处理延迟，但不续期。
    if (
        type(reference) is not int
        or not 0 <= reference - source_ms <= maximum_age_ms
        or reference > application.accepted_at_unix_ms
    ):
        raise ValueError("DAGGER_NATIVE_CONTEXT_SOURCE_TIME_MISMATCH")
    if (
        not 0 <= source_ms - witness.observed_at_unix_ms <= 100
        or witness.source != "simulation-ground-truth"
        or not witness.stream_healthy
        or witness.stream_age_seconds > 0.1
    ):
        raise ValueError("DAGGER_NATIVE_INITIAL_WITNESS_INVALID")
    latency_ms = application.accepted_at_unix_ms - source_ms
    if not 0 <= latency_ms <= 250:
        # An expired safety hold is legitimate containment, but it is not a
        # timely continuous-action latency example for counterfactual training.
        raise ValueError("DAGGER_NATIVE_ACTION_LATENCY_OUTSIDE_MODEL")
    features = RealtimeFeatureSnapshot.model_validate(snapshot["realtime_feature_snapshot"])
    flight = next(
        (row for row in features.encodings if row.encoder_role == "flight-state-encoder"), None
    )
    if flight is None or flight.valid_mask[:4] != [1.0] * 4:
        raise ValueError("DAGGER_NATIVE_ORIENTATION_MISSING")
    temporal = observation.sample.temporal_evidence
    if (
        flight.observed_at_unix_ms != source_ms
        or flight.source_sha256 != temporal.sample_sha256
        or flight.history_slot_revision != temporal.history_slot_revision
        or flight.encoded_at_unix_ms > reference
    ):
        raise ValueError("DAGGER_NATIVE_CONTEXT_SOURCE_ENCODING_MISMATCH")
    # 风险监督必须计入学生当时的定位不确定度；独立仿真真值不能让学生的协方差消失。
    # 第7维使用方差/0.25，饱和值4不能还原真实方差，不能当成可靠上界继续标注。
    if flight.valid_mask[7] != 1.0 or not 0 <= flight.features[7] < 4.0:
        raise ValueError("DAGGER_NATIVE_LOCALIZATION_UNCERTAINTY_UNAVAILABLE")
    variance = flight.features[7] * 0.25
    localization_margin = localization_uncertainty_margin_m(variance)
    additional_localization_margin = max(0.0, localization_margin - config.position_uncertainty_m)
    # Advance a recent witness to the observation time under constant velocity;
    # retain an acceleration-derived uncertainty rather than claiming exactness.
    dt = (source_ms - witness.observed_at_unix_ms) / 1000
    additional_uncertainty = (
        additional_localization_margin + 0.5 * config.acceleration_mps2 * dt * dt
    )
    if additional_uncertainty > 2.0:
        raise ValueError("DAGGER_NATIVE_LOCALIZATION_UNCERTAINTY_OUTSIDE_MODEL")
    p, v = witness.current_position_m, witness.current_velocity_mps
    context = {
        "witness": witness.model_dump(mode="json"),
        "source_observation_sha256": sha256_json(observation),
        "source_ms": source_ms,
        "control_reference_ms": reference,
        "source_snapshot_sha256": snapshot["snapshot_sha256"],
        "pose_prediction_seconds": dt,
        "application_sha256": sha256_json(application),
        "observed_action_latency_seconds": latency_ms / 1000,
        "localization_covariance_m2": variance,
        "localization_uncertainty_margin_m": localization_margin,
        "uncertainty_policy": "max(configured-position-margin,onboard-three-sigma)+witness-time",
        "binding": binding,
        "scope": "privileged-offline-supervision-only; never actor input",
    }
    state = CounterfactualState(
        position=Vector3(x=p.x + v.x * dt, y=p.y + v.y * dt, z=p.z + v.z * dt),
        velocity=v,
        orientation=QuaternionWxyz(**dict(zip("wxyz", flight.features[:4], strict=True))),
        goal=Vector3.model_validate(snapshot["goal_position_m"]),
        dynamic_obstacles=tuple(
            # 教师预测按 age+t 推进障碍；这里只累加原始年龄，不能再次预推进位置。
            row.model_copy(update={"age_seconds": row.age_seconds + dt})
            for row in witness.dynamic_obstacles
        ),
        context_sha256=sha256_json(context),
        additional_position_uncertainty_m=additional_uncertainty,
        observed_action_latency_seconds=latency_ms / 1000,
    )
    return state, context
