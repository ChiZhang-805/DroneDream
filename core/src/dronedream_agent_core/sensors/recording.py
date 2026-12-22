"""Bounded, hash-chained recording of synchronized onboard sensor evidence."""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import stat
from contextlib import suppress
from pathlib import Path
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from dronedream_agent_core.contracts import (
    CalibratedRangeSensorMount,
    OnboardPerceptionFrame,
    QuaternionWxyz,
    RuntimeActionExecutionReceipt,
    StrictModel,
    Vector3,
)
from dronedream_agent_core.hashing import sha256_json
from dronedream_agent_core.localization.quaternion import rotate_vector
from dronedream_agent_core.plugins.files import check_plain_plugin_path, read_plugin_file
from dronedream_agent_core.plugins.values import plugin_json_value
from dronedream_agent_core.sensors.contracts import RuntimeMultimodalSensorSnapshot
from dronedream_plugin_sdk.protocol import MAX_MESSAGE_BYTES, decode_json, encode_json

_FLIGHT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,119}$")
COMPLETION_OBSERVATION_MAX_FRAMES = 8
COMPLETION_OBSERVATION_MAX_BYTES = 8 * 1024 * 1024


class RuntimeRgbPoseBinding(StrictModel):
    """Estimator pose aligned to this RGB source, with its optical mount; no target claim."""

    sensor_id: str = Field(min_length=1)
    rgb_sample_monotonic_seconds: float = Field(ge=0, allow_inf_nan=False)
    source_unix_ms: int = Field(ge=0, strict=True)
    alignment_clock: Literal["source", "receive"]
    receive_skew_ms: int = Field(ge=0)
    position_world_enu_m: Vector3
    orientation_world_from_body: QuaternionWxyz
    covariance_m2: float = Field(ge=0, allow_inf_nan=False)
    native_pose_binding_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    optical_mount: CalibratedRangeSensorMount


def camera_target_geometry(target: Vector3, pose: RuntimeRgbPoseBinding) -> dict:
    """Map reference relative to this exposure's camera, never a visibility claim.

    Gazebo's calibrated camera mount uses forward/left/up, not ROS optical
    right/down/forward. Invert body rotation, subtract the body-frame mount
    offset, then invert mount rotation; body heading alone is insufficient.
    """
    def inverse_rotate(rotation, vector):
        return rotate_vector(QuaternionWxyz(
            w=rotation.w, x=-rotation.x, y=-rotation.y, z=-rotation.z), vector)

    body = inverse_rotate(pose.orientation_world_from_body, (
        target.x - pose.position_world_enu_m.x,
        target.y - pose.position_world_enu_m.y,
        target.z - pose.position_world_enu_m.z,
    ))
    mount = pose.optical_mount
    forward, left, up = inverse_rotate(mount.orientation_body_from_sensor, (
        body[0] - mount.translation_body_m.x,
        body[1] - mount.translation_body_m.y,
        body[2] - mount.translation_body_m.z,
    ))
    horizontal = math.hypot(forward, left)
    distance = math.hypot(horizontal, up)
    return {
        "basis": "map-reference-not-visual-detection",
        "coordinate_frame": "camera-forward-left-up",
        "reference_position_m": {"x": forward, "y": left, "z": up},
        "distance_m": distance,
        "bearing_left_deg": math.degrees(math.atan2(left, forward)) if horizontal > 1e-9 else None,
        "elevation_up_deg": math.degrees(math.atan2(up, horizontal)) if distance > 1e-9 else None,
    }


def bind_rgb_capture_pose(*, buffer, frame_time, mount, now_unix_ms, now_monotonic,
                          maximum_acceleration_mps2, source_clock_domain=None):
    """Use the RGB timestamp, never the nearest depth frame's pose, for capture evidence."""
    if frame_time is None or mount is None:
        return None
    limits = dict(image_received_at_unix_ms=frame_time.source_unix_ns // 1_000_000,
                  now_unix_ms=now_unix_ms, maximum_range_m=mount.maximum_range_m,
                  maximum_acceleration_mps2=maximum_acceleration_mps2)
    try:
        if source_clock_domain is not None:
            if frame_time.simulation_ns is None:
                return None
            aligned = buffer.align_source_image(
                image_timestamp_ns=frame_time.simulation_ns, clock_domain=source_clock_domain,
                now_monotonic=now_monotonic, **limits)
        else:
            aligned = buffer.align_image(**limits)
        return RuntimeRgbPoseBinding(
            sensor_id=mount.sensor_id,
            rgb_sample_monotonic_seconds=frame_time.sample_monotonic_seconds,
            source_unix_ms=frame_time.source_unix_ns // 1_000_000,
            alignment_clock="source" if source_clock_domain is not None else "receive",
            receive_skew_ms=aligned.receive_skew_ms,
            position_world_enu_m=aligned.pose.position_world_enu_m,
            orientation_world_from_body=aligned.pose.orientation_world_from_body,
            covariance_m2=aligned.conservative_variance_m2,
            native_pose_binding_sha256=aligned.pose.binding_sha256,
            optical_mount=mount,
        ).model_dump(mode="json")
    except ValueError:
        # Recording without a synchronized pose is allowed; it cannot satisfy a pose gate.
        return None


def rgb_capture_success_evidence(output: dict, *, step_sha256: str,
                                 started_at_unix_ms: int | None = None,
                                 completed_at_unix_ms: int | None = None) -> list[str]:
    """Recompute capture facts at execution and completion; a camera ACK proves none."""
    if (output.get("confirmed") is not True
            or output.get("transport") != "gazebo-onboard-rgb-evidence"
            or output.get("action_step_sha256") != step_sha256):
        return []
    try:
        record = RuntimeMultimodalDatasetRecord.model_validate(output.get("capture_record"))
        if (output.get("frame_sha256") != record.rgb_sha256
                or output.get("record_sha256") != record.record_sha256):
            return []
        return _rgb_record_evidence(
            record, sensor_id=output.get("sensor_id"),
            checked_at=output.get("capture_verified_at_unix_ms"),
            started_at_unix_ms=started_at_unix_ms, completed_at_unix_ms=completed_at_unix_ms,
        )
    except (ValueError, TypeError):
        return []


def rgb_observable(status) -> bool:
    """Poor scene texture can be reviewed to choose a new view, never to grant motion."""
    return status.health == "healthy" or (
        status.health == "degraded"
        and set(status.issue_codes) == {"SENSOR_QUALITY_BELOW_CONTRACT"}
        and status.quality is not None
    )


def rgb_review_status(record) -> dict:
    sensor_id = record.state["rgb_pose_binding"]["sensor_id"]
    return next(s.model_dump(mode="json") for s in record.sensor_snapshot.statuses
                if s.modality == "rgb-camera" and s.sensor_id == sensor_id)


def _rgb_record_evidence(record, *, sensor_id, checked_at,
                         started_at_unix_ms=None, completed_at_unix_ms=None):
    """Validate acquisition facts; only the action wrapper grants action completion evidence."""
    try:
        payload = record.model_dump(mode="json")
        digest = payload.pop("record_sha256")
        if sha256_json(payload) != digest:
            return []
        sensors = [s for s in record.sensor_snapshot.statuses
                   if s.modality == "rgb-camera" and s.sensor_id == sensor_id]
        if (type(checked_at) is not int or checked_at < record.recorded_at_unix_ms
                or (completed_at_unix_ms is not None and checked_at > completed_at_unix_ms)
                or not record.sensor_snapshot.ready_for_motion or len(sensors) != 1
                or not rgb_observable(sensors[0]) or sensors[0].sample_age_seconds is None):
            return []
        age = (checked_at - record.recorded_at_unix_ms) / 1000 + max(
            record.recorded_at_monotonic_seconds - record.rgb_sample_monotonic_seconds,
            record.recorded_at_monotonic_seconds
            - record.sensor_snapshot.captured_at_monotonic_seconds + sensors[0].sample_age_seconds)
        if not 0 <= age <= 2.0:
            return []
        evidence = ["image captured"]
        pose = RuntimeRgbPoseBinding.model_validate(record.state.get("rgb_pose_binding"))
        if (pose.rgb_sample_monotonic_seconds != record.rgb_sample_monotonic_seconds
                or pose.sensor_id != sensor_id
                or pose.optical_mount.sensor_id != pose.sensor_id
                or pose.source_unix_ms > record.recorded_at_unix_ms
                or abs((record.recorded_at_unix_ms - pose.source_unix_ms) / 1000
                       - (record.recorded_at_monotonic_seconds
                          - record.rgb_sample_monotonic_seconds)) > 0.002
                or (started_at_unix_ms is not None
                    and pose.source_unix_ms < started_at_unix_ms)):
            return []
        return [*evidence, "pose bound", "timestamp bound"]
    except (ValueError, TypeError):
        return []


def capture_observation_image(
    output: dict, *, step_sha256: str, dataset_root: Path | None,
    semantic_sha256: str, flight_id: str | None,
    started_at_unix_ms: int | None = None, completed_at_unix_ms: int | None = None,
):
    """Freeze one real camera image for in-flight or post-flight review, without a fake receipt."""
    if not rgb_capture_success_evidence(
        output, step_sha256=step_sha256, started_at_unix_ms=started_at_unix_ms,
        completed_at_unix_ms=completed_at_unix_ms,
    ):
        raise ValueError("capture provenance is invalid")
    record = RuntimeMultimodalDatasetRecord.model_validate(output["capture_record"])
    if (dataset_root is None or not flight_id or record.flight_id != flight_id
            or record.map_sha256 != semantic_sha256):
        raise ValueError("capture is not bound to this flight and semantic map")
    return record, _record_image(record, dataset_root)


def _record_image(record, dataset_root):
    from PIL import Image

    content = read_plugin_file(dataset_root / record.rgb_relative_path,
                               limit=COMPLETION_OBSERVATION_MAX_BYTES)
    if hashlib.sha256(content).hexdigest() != record.rgb_sha256:
        raise ValueError("capture bytes changed")
    try:
        with Image.open(io.BytesIO(content)) as decoded:
            if (decoded.format != "PNG" or decoded.mode not in {"RGB", "RGBA"}
                    or not 0 < decoded.width <= 4096 or not 0 < decoded.height <= 4096):
                raise ValueError("capture is not a bounded color PNG")
            decoded.verify()
    except (Image.DecompressionBombError, SyntaxError) as error:
        raise ValueError("capture PNG is invalid or exceeds image dimensions") from error
    return content


def approach_record_valid(record, reference) -> bool:
    """Past imagery is context from this flight, never a fresh observation or a camera ACK."""
    try:
        pose = RuntimeRgbPoseBinding.model_validate(record.state.get("rgb_pose_binding"))
        current = RuntimeRgbPoseBinding.model_validate(reference.state.get("rgb_pose_binding"))
        return bool(
            record.flight_id == reference.flight_id
            and record.map_sha256 == reference.map_sha256
            and pose.sensor_id == current.sensor_id
            and pose.native_pose_binding_sha256 == current.native_pose_binding_sha256
            and pose.optical_mount == current.optical_mount
            and 0. < reference.rgb_sample_monotonic_seconds
            - record.rgb_sample_monotonic_seconds <= 30.
            and _rgb_record_evidence(record, sensor_id=pose.sensor_id,
                                     checked_at=record.recorded_at_unix_ms)
        )
    except (ValueError, TypeError):
        return False


def approach_frame(record, *, image_index: int, current_source: float) -> dict:
    """Describe a past source explicitly; the model must not use it as current clearance."""
    return {
        "record_sha256": record.record_sha256, "image_sha256": record.rgb_sha256,
        "image_index": image_index, "semantic_map_sha256": record.map_sha256,
        "flight_id": record.flight_id, "pose": record.state["rgb_pose_binding"],
        "age_seconds": current_source - record.rgb_sample_monotonic_seconds,
        "current_state_evidence": False,
    }


def observation_approach_records(review: dict, *, unreviewed_capture=None) -> list:
    """Validate the frozen context against the action's first fresh capture."""
    values = review.get("approach_records", [])
    if not isinstance(values, list) or len(values) > 2:
        raise ValueError("invalid approach image count")
    if not values:
        return []
    rounds = review.get("rounds")
    if not isinstance(rounds, list):
        raise ValueError("invalid approach review rounds")
    if rounds:
        reference = RuntimeMultimodalDatasetRecord.model_validate(
            rounds[0]["capture"]["capture_record"])
    elif review.get("status") == "unconfirmed" and unreviewed_capture is not None:
        # A model failure before its first answer does not erase the verified
        # capture. It stays explicitly unconfirmed throughout completion.
        reference = unreviewed_capture
    else:
        raise ValueError("missing approach reference capture")
    records = [RuntimeMultimodalDatasetRecord.model_validate(value) for value in values]
    if (len({r.record_sha256 for r in records}) != len(records)
            or any(not approach_record_valid(r, reference) for r in records)):
        raise ValueError("approach images differ from this action's flight context")
    return records


def approach_images(dataset_root: Path, reference, *, available_bytes: int) -> list[tuple]:
    """Select at most two spatially distinct frames from the preceding 30 seconds.

    Read a bounded tail, tolerate an incomplete append, and choose by measured pose,
    never by whether the pixels would make the mission pass. The returned frozen
    records remain context for this one action; they do not consume its fresh-view budget.
    """
    if available_bytes <= 0:
        return []
    try:
        path = dataset_root / "records.jsonl"
        check_plain_plugin_path(path)
        with path.open("rb") as stream:
            length = stream.seek(0, os.SEEK_END)
            offset = max(0, length - 2 * 1024 * 1024)
            stream.seek(offset)
            data = stream.read(length - offset)
        lines = data.split(b"\n")
        if offset:
            lines = lines[1:]
        lines = lines[:-1]  # The writer terminates every complete record with LF.
    except (OSError, ValueError):
        return []
    candidates = {}
    origin = RuntimeRgbPoseBinding.model_validate(reference.state["rgb_pose_binding"])
    origin_xyz = tuple(getattr(origin.position_world_enu_m, axis) for axis in ("x", "y", "z"))
    for line in lines:
        try:
            record = RuntimeMultimodalDatasetRecord.model_validate(
                decode_json(line, limit=MAX_MESSAGE_BYTES))
            if not approach_record_valid(record, reference):
                continue
            pose = RuntimeRgbPoseBinding.model_validate(record.state["rgb_pose_binding"])
            xyz = tuple(getattr(pose.position_world_enu_m, axis) for axis in ("x", "y", "z"))
            distance = math.dist(origin_xyz, xyz)
            if distance >= 2.:
                candidates[record.record_sha256] = (distance, record)
        except (ValueError, TypeError):
            continue
    if not candidates:
        return []
    farthest = max(candidates.values(), key=lambda item: item[0])
    ordered = [farthest, *sorted(candidates.values(), key=lambda item: abs(
        item[0] - farthest[0] / 2.))]
    selected, positions = [], []
    for _, record in ordered:
        xyz = tuple(record.state["rgb_pose_binding"]["position_world_enu_m"][axis]
                    for axis in ("x", "y", "z"))
        if any(math.dist(xyz, prior) < 2. for prior in positions):
            continue
        try:
            pixels = _record_image(record, dataset_root)
        except (OSError, ValueError):
            continue
        if len(pixels) > available_bytes:
            continue
        selected.append((record, pixels))
        positions.append(xyz)
        available_bytes -= len(pixels)
        if len(selected) == 2:
            break
    return sorted(selected, key=lambda item: item[0].rgb_sample_monotonic_seconds)


def completion_observation_evidence(
    receipts: list[RuntimeActionExecutionReceipt], *, dataset_root: Path | None,
    semantic_sha256: str, flight_id: str | None, supports_image_input: bool,
) -> tuple[dict[str, Any], list[dict[str, object]]]:
    """Freeze bounded capture pixels and provenance for the existing completion review."""
    captures = [r for r in receipts if r.status == "accepted"
                and r.runtime_executor == "native.sensor.capture-rgb"]
    frames, media, issues = [], [], []
    image_indexes: dict[str, int] = {}
    total_bytes = 0
    for receipt in captures[:COMPLETION_OBSERVATION_MAX_FRAMES]:
        review = receipt.output.get("observation_review")
        rounds = review.get("rounds") if isinstance(review, dict) else None
        summaries = ([item.get("assessment") for item in rounds[:3] if isinstance(item, dict)]
                     if isinstance(rounds, list) else [])
        verified = False
        if "observation_review" in receipt.output:
            from dronedream_agent_core.vision.review import (
                ObservationRequirement,
                observation_review_confirmed,
                observation_target_geometry,
            )

            verified = observation_review_confirmed(receipt.output)
            if not verified:
                issues.append("INFLIGHT_OBSERVATION_UNCONFIRMED")
        if not supports_image_input:
            issues.append("COMPLETION_MODEL_IMAGE_INPUT_UNAVAILABLE")
            continue
        try:
            record, content = capture_observation_image(
                receipt.output, step_sha256=receipt.step_sha256, dataset_root=dataset_root,
                semantic_sha256=semantic_sha256, flight_id=flight_id,
                started_at_unix_ms=int(receipt.started_at.timestamp() * 1000),
                completed_at_unix_ms=int(receipt.completed_at.timestamp() * 1000),
            )
            context = (
                observation_approach_records(review, unreviewed_capture=record)
                if isinstance(review, dict) else []
            )
            geometry = {}
            if isinstance(review, dict):
                requirement = ObservationRequirement.model_validate(review["requirement"])
                if (requirement.map_context is not None
                        and requirement.map_context.semantic_sha256 != record.map_sha256):
                    raise ValueError("OBSERVATION_MAP_HASH_MISMATCH")
                geometry = observation_target_geometry(
                    requirement, RuntimeRgbPoseBinding.model_validate(
                        record.state["rgb_pose_binding"]))
            # Freeze every image before publishing this action's scope; partial context
            # cannot silently replace the images on which its in-flight verdict relied.
            previous = None
            if verified and "previous_view" in rounds[-1]["request"]["observation_evidence_scope"]:
                previous = RuntimeMultimodalDatasetRecord.model_validate(
                    rounds[-2]["capture"]["capture_record"]
                )
                context = context[:1]
            images = [(record, content), *[(r, _record_image(r, dataset_root)) for r in context]]
            if previous is not None:
                images.append((previous, _record_image(previous, dataset_root)))
            pending = {r.rgb_sha256: pixels for r, pixels in images
                       if r.rgb_sha256 not in image_indexes}
            if total_bytes + sum(map(len, pending.values())) > COMPLETION_OBSERVATION_MAX_BYTES:
                issues.append("COMPLETION_OBSERVATION_BUDGET_EXCEEDED")
                continue
            for digest, pixels in pending.items():
                image_indexes[digest] = len(media)
                media.append({"kind": "image-file", "content_type": "image/png",
                              "sha256": digest, "content_bytes": pixels})
                total_bytes += len(pixels)
            frames.append({
                "step_id": receipt.step_id, "task_id": receipt.task_id, "action": receipt.action,
                "receipt_sha256": sha256_json(receipt), "record_sha256": record.record_sha256,
                "image_sha256": record.rgb_sha256,
                "image_index": image_indexes[record.rgb_sha256],
                "semantic_map_sha256": record.map_sha256, "flight_id": record.flight_id,
                "pose": record.state["rgb_pose_binding"],
                "camera_status": rgb_review_status(record),
                **geometry,
                **({"approach_frames": [approach_frame(
                    r, image_index=image_indexes[r.rgb_sha256],
                    current_source=record.rgb_sample_monotonic_seconds,
                ) for r in context]} if context else {}),
                **({"previous_view": approach_frame(
                    previous, image_index=image_indexes[previous.rgb_sha256],
                    current_source=record.rgb_sample_monotonic_seconds,
                )} if previous is not None else {}),
                **({"inflight_observation": {
                    "status": receipt.output["observation_review"].get("status"),
                    "issue_code": receipt.output["observation_review"].get("issue_code"),
                    "requirement": receipt.output["observation_review"].get("requirement"),
                    "reviews": summaries,
                }} if isinstance(receipt.output.get("observation_review"), dict) else {}),
            })
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            issues.append("COMPLETION_CAPTURE_EVIDENCE_UNAVAILABLE")
    if len(captures) > COMPLETION_OBSERVATION_MAX_FRAMES:
        issues.append("COMPLETION_OBSERVATION_BUDGET_EXCEEDED")
    return {
        "image_pixels_supplied_to_this_review": bool(media),
        "capture_receipts_prove_target_identity": False,
        "geometric_arrival_proves_visual_recognition": False,
        "capture_action_count": len(captures),
        "unreviewed_action_count": len(captures) - len(frames),
        "frames": frames, "issue_codes": sorted(set(issues)),
        "image_count": len(media), "image_bytes": total_bytes,
    }, media


class RuntimeMultimodalDatasetRecord(StrictModel):
    sample_id: str = Field(pattern=r"^sensor-sample-[0-9a-f]{24}$")
    flight_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$", max_length=120)
    map_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    recorded_at_unix_ms: int = Field(ge=0, le=2**63 - 1, strict=True)
    recorded_at_monotonic_seconds: float = Field(ge=0.0, allow_inf_nan=False, strict=True)
    rgb_sample_monotonic_seconds: float = Field(ge=0.0, allow_inf_nan=False, strict=True)
    rgb_relative_path: str = Field(pattern=r"^rgb/[0-9a-f]{64}\.png$")
    rgb_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    semantic_mask_relative_path: str | None = Field(
        default=None,
        pattern=r"^semantic/[0-9a-f]{64}\.png$",
    )
    semantic_mask_sha256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    semantic_label_map_sha256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    semantic_sample_monotonic_seconds: float | None = Field(
        default=None, ge=0.0, allow_inf_nan=False, strict=True
    )
    rgb_semantic_time_offset_seconds: float | None = Field(
        default=None, ge=0.0, le=0.1, allow_inf_nan=False, strict=True
    )
    depth_frame_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    sensor_snapshot: RuntimeMultimodalSensorSnapshot
    state: dict[str, Any]
    previous_record_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    record_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    # 功能：
    #   验证采样先于记录、图像路径绑定摘要及成套语义监督的时间差，不授予训练资格。
    # 输入：
    #   self：字段类型与范围已经通过校验的记录。
    # 输出：
    #   self：通过跨字段一致性检查的记录。
    @model_validator(mode="after")
    def validate_semantic_binding(self) -> RuntimeMultimodalDatasetRecord:
        values = (
            self.semantic_mask_relative_path,
            self.semantic_mask_sha256,
            self.semantic_label_map_sha256,
            self.semantic_sample_monotonic_seconds,
            self.rgb_semantic_time_offset_seconds,
        )
        if any(value is not None for value in values) and not all(
            value is not None for value in values
        ):
            raise ValueError("semantic supervision fields must be supplied together")
        if self.rgb_relative_path != f"rgb/{self.rgb_sha256}.png":
            raise ValueError("multimodal RGB path does not bind its digest")
        if (self.rgb_sample_monotonic_seconds > self.recorded_at_monotonic_seconds
                or self.sensor_snapshot.captured_at_monotonic_seconds
                > self.recorded_at_monotonic_seconds):
            raise ValueError("multimodal sample clock is newer than its recording")
        if self.semantic_sample_monotonic_seconds is not None:
            if self.semantic_mask_relative_path != f"semantic/{self.semantic_mask_sha256}.png":
                raise ValueError("semantic mask path does not bind its digest")
            offset = abs(self.semantic_sample_monotonic_seconds - self.rgb_sample_monotonic_seconds)
            if (self.semantic_sample_monotonic_seconds > self.recorded_at_monotonic_seconds
                    or not math.isclose(offset, self.rgb_semantic_time_offset_seconds,
                                        rel_tol=0.0, abs_tol=1e-12)):
                raise ValueError("semantic supervision clock binding is inconsistent")
        return self


class RuntimeMultimodalDatasetRecorder:
    """Write deduplicated PNGs and an append-only bounded evidence chain."""

    # 功能：
    #   独占建立一次飞行的数据集目录与摘要链；拒绝链接、已有目录和非法容量／频率。
    # 输入：
    #   self：新记录器。
    #   root：必须尚不存在的输出目录。
    #   flight_id、map_sha256：规范飞行标识与实际地图摘要。
    #   maximum_bytes：图像和记录的总写入预算。
    #   minimum_period_seconds：两次接受记录的最短间隔。
    # 输出：
    #   None：不返回业务数据。
    def __init__(self, root: Path, *, flight_id: str, map_sha256: str,
                 maximum_bytes: int = 5 * 1024**3, minimum_period_seconds: float = 0.1) -> None:
        if type(maximum_bytes) is not int or not 1024 * 1024 <= maximum_bytes <= 20 * 1024**3:
            raise ValueError("multimodal dataset quota is outside the safe range")
        if (type(minimum_period_seconds) not in (int, float)
                or not 0.05 <= minimum_period_seconds <= 10.0):
            raise ValueError("multimodal recording period is outside the safe range")
        if type(flight_id) is not str or _FLIGHT_ID_PATTERN.fullmatch(flight_id) is None:
            raise ValueError("multimodal flight identity must be normalized lowercase")
        if type(map_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", map_sha256) is None:
            raise ValueError("multimodal map identity must be a SHA-256 digest")
        # 不先 resolve 消除链接痕迹；独占 mkdir 负责已有目标和创建竞争的拒绝。
        self.root = Path(root).absolute()
        check_plain_plugin_path(self.root)
        self.rgb_root = self.root / "rgb"
        self.semantic_root = self.root / "semantic"
        self.records_path = self.root / "records.jsonl"
        self.root.mkdir(parents=True)
        self.rgb_root.mkdir()
        self.semantic_root.mkdir()
        self._directories = {path: path.stat() for path in (
            self.root, self.rgb_root, self.semantic_root
        )}
        self.flight_id = flight_id
        self.map_sha256 = map_sha256
        self.maximum_bytes = maximum_bytes
        self.minimum_period_seconds = minimum_period_seconds
        self._record_count = 0
        self._bytes_written = 0
        self._last_recorded_monotonic_seconds: float | None = None
        self._last_rgb_sample_monotonic_seconds: float | None = None
        self._previous_record_sha256 = "0" * 64
        self._records_digest = hashlib.sha256()
        self._records_metadata: os.stat_result | None = None
        self._records_bytes = 0
        self._asset_sizes: dict[Path, int] = {}
        self._issue: str | None = None
        self._lock = Lock()

    # 功能：
    #   发布完整图像而不覆盖目标；仅删除仍属于本次的暂存文件，异常保留未归属内容。
    # 输入：
    #   self：持有数据集的记录器。
    #   path：必须尚不存在的图像路径。
    #   payload：已经有界校验的不可变编码字节。
    # 输出：
    #   None：不返回业务数据。
    def _atomic_bytes(self, path: Path, payload: bytes) -> None:
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        owned = None
        try:
            check_plain_plugin_path(temporary)
            with temporary.open("xb") as stream:
                owned = os.fstat(stream.fileno())
                if stream.write(payload) != len(payload):
                    raise OSError("MULTIMODAL_DATASET_SHORT_WRITE")
                stream.flush()
                os.fsync(stream.fileno())
            check_plain_plugin_path(temporary)
            check_plain_plugin_path(path)
            if not os.path.samestat(owned, temporary.stat()):
                raise ValueError("MULTIMODAL_DATASET_TEMPORARY_CHANGED")
            os.link(temporary, path)
        finally:
            if owned is not None:
                with suppress(OSError, ValueError):
                    check_plain_plugin_path(temporary)
                    if os.path.samestat(owned, temporary.stat()):
                        temporary.unlink()

    # 功能：
    #   复核自有目录及上次完整记录的身份、长度与修改时间，避免续写被替换的摘要链。
    # 输入：
    #   self：当前记录器。
    # 输出：
    #   None：不返回业务数据。
    def _check_storage(self) -> None:
        for path, owned in self._directories.items():
            check_plain_plugin_path(path)
            if not os.path.samestat(owned, path.stat()):
                raise ValueError("MULTIMODAL_DATASET_DIRECTORY_CHANGED")
        check_plain_plugin_path(self.records_path)
        if self._records_metadata is None:
            if self.records_path.exists():
                raise ValueError("MULTIMODAL_DATASET_RECORDS_CHANGED")
            return
        current = self.records_path.stat()
        if (not os.path.samestat(self._records_metadata, current)
                or current.st_size != self._records_bytes
                or current.st_mtime_ns != self._records_metadata.st_mtime_ns):
            raise ValueError("MULTIMODAL_DATASET_RECORDS_CHANGED")

    # 功能：
    #   1. 冻结有限传感器与状态输入，验证来源时钟和监督配对，再按最小周期采样。
    #   2. 去重图像并追加哈希链；磁盘异常锁定失败，保留现场且不继续扩展不完整记录。
    #   3. 编码字节由上游提供，本层不以文件后缀代替图像解码、训练准入或飞行验收。
    # 输入：
    #   self：仅供本数据集写入的记录器。
    #   rgb_png、frame、sensor_snapshot：RGB 编码、深度帧与传感器状态。
    #   recorded_at_unix_ms、recorded_at_monotonic_seconds：记录开始时刻。
    #   state：需要绑定的有限运行状态字典。
    #   rgb_sample_monotonic_seconds：RGB 原始采样时刻；兼容省略时使用记录时刻。
    #   semantic_mask_png、semantic_label_map_sha256：可选语义掩码及标签定义摘要。
    #   semantic_sample_monotonic_seconds：必须与掩码一并提供的监督采样时刻。
    # 输出：
    #   record：已同步写入的记录；同周期或重复源帧返回 None，不将轮询次数计作新图像。
    def record(self, *, rgb_png: bytes, frame: OnboardPerceptionFrame,
               sensor_snapshot: RuntimeMultimodalSensorSnapshot, recorded_at_unix_ms: int,
               recorded_at_monotonic_seconds: float, state: dict[str, Any],
               rgb_sample_monotonic_seconds: float | None = None,
               semantic_mask_png: bytes | None = None, semantic_label_map_sha256: str | None = None,
               semantic_sample_monotonic_seconds: float | None = None,
               ) -> RuntimeMultimodalDatasetRecord | None:
        if type(rgb_png) is not bytes or not 0 < len(rgb_png) <= 16 * 1024 * 1024:
            raise ValueError("multimodal RGB payload is outside the bounded range")
        semantic_values = (
            semantic_mask_png,
            semantic_label_map_sha256,
            semantic_sample_monotonic_seconds,
        )
        if any(value is not None for value in semantic_values) and not all(
            value is not None for value in semantic_values
        ):
            raise ValueError("semantic supervision payload is incomplete")
        if semantic_mask_png is not None and (
            type(semantic_mask_png) is not bytes or not 0 < len(semantic_mask_png) <= 4 * 1024**2
        ):
            raise ValueError("semantic mask payload is outside the bounded range")
        if semantic_label_map_sha256 is not None and (
            type(semantic_label_map_sha256) is not str
            or re.fullmatch(r"[0-9a-f]{64}", semantic_label_map_sha256) is None
        ):
            raise ValueError("semantic label map identity is invalid")
        rgb_sample_time = (
            recorded_at_monotonic_seconds
            if rgb_sample_monotonic_seconds is None
            else rgb_sample_monotonic_seconds
        )
        clock_values = (recorded_at_monotonic_seconds, rgb_sample_time)
        if semantic_sample_monotonic_seconds is not None:
            clock_values += (semantic_sample_monotonic_seconds,)
        for value in clock_values:
            if (
                type(value) not in (int, float) or not 0 <= value <= 1.7976931348623157e308
            ):
                raise ValueError("MULTIMODAL_DATASET_CLOCK_INVALID")
        if (type(recorded_at_unix_ms) is not int or not 0 <= recorded_at_unix_ms <= 2**63 - 1
                or type(state) is not dict):
            raise ValueError("MULTIMODAL_DATASET_METADATA_INVALID")
        # 在模型 JSON 序列化将 NaN 转为 null 之前，先验证原始数值并冻结可变输入。
        frame = OnboardPerceptionFrame.model_validate(plugin_json_value(frame, limit=16 * 1024**2))
        sensor_snapshot = RuntimeMultimodalSensorSnapshot.model_validate(
            plugin_json_value(sensor_snapshot)
        )
        state = plugin_json_value(state)
        semantic_time_offset = (
            abs(semantic_sample_monotonic_seconds - rgb_sample_time)
            if semantic_sample_monotonic_seconds is not None
            else None
        )
        if semantic_time_offset is not None and semantic_time_offset > 0.1:
            raise ValueError("RGB and semantic samples exceed the synchronization contract")
        with self._lock:
            if self._issue is not None:
                raise RuntimeError("MULTIMODAL_DATASET_FAILED")
            previous_time = self._last_recorded_monotonic_seconds
            if previous_time is not None and recorded_at_monotonic_seconds < previous_time:
                raise ValueError("MULTIMODAL_DATASET_CLOCK_REVERSED")
            if (rgb_sample_time > recorded_at_monotonic_seconds
                    or sensor_snapshot.captured_at_monotonic_seconds > recorded_at_monotonic_seconds
                    or (semantic_sample_monotonic_seconds is not None
                        and semantic_sample_monotonic_seconds > recorded_at_monotonic_seconds)):
                raise ValueError("MULTIMODAL_DATASET_SAMPLE_CLOCK_INVALID")
            previous_rgb = self._last_rgb_sample_monotonic_seconds
            if previous_rgb is not None:
                if rgb_sample_time < previous_rgb:
                    raise ValueError("MULTIMODAL_DATASET_RGB_CLOCK_REVERSED")
                if rgb_sample_time == previous_rgb:
                    return None
            if (
                previous_time is not None
                and recorded_at_monotonic_seconds - previous_time
                < self.minimum_period_seconds
            ):
                return None
            rgb_sha256 = hashlib.sha256(rgb_png).hexdigest()
            rgb_relative_path = f"rgb/{rgb_sha256}.png"
            rgb_path = self.root / rgb_relative_path
            image_growth = 0 if rgb_path in self._asset_sizes else len(rgb_png)
            semantic_sha256 = (
                hashlib.sha256(semantic_mask_png).hexdigest()
                if semantic_mask_png is not None
                else None
            )
            semantic_relative_path = (
                f"semantic/{semantic_sha256}.png"
                if semantic_sha256 is not None
                else None
            )
            semantic_path = (
                self.root / semantic_relative_path
                if semantic_relative_path is not None
                else None
            )
            semantic_growth = (
                0
                if semantic_path is None or semantic_path in self._asset_sizes
                else len(semantic_mask_png or b"")
            )
            base_record = {
                "sample_id": f"sensor-sample-{uuid4().hex[:24]}",
                "flight_id": self.flight_id,
                "map_sha256": self.map_sha256,
                "recorded_at_unix_ms": recorded_at_unix_ms,
                "recorded_at_monotonic_seconds": recorded_at_monotonic_seconds,
                "rgb_sample_monotonic_seconds": rgb_sample_time,
                "rgb_relative_path": rgb_relative_path,
                "rgb_sha256": rgb_sha256,
                "semantic_mask_relative_path": semantic_relative_path,
                "semantic_mask_sha256": semantic_sha256,
                "semantic_label_map_sha256": semantic_label_map_sha256,
                "semantic_sample_monotonic_seconds": semantic_sample_monotonic_seconds,
                "rgb_semantic_time_offset_seconds": semantic_time_offset,
                "depth_frame_sha256": sha256_json(frame),
                "sensor_snapshot": sensor_snapshot.model_dump(mode="json"),
                "state": state,
                "previous_record_sha256": self._previous_record_sha256,
            }
            record = RuntimeMultimodalDatasetRecord.model_validate(
                {**base_record, "record_sha256": "0" * 64}
            )
            # 先规范整数／浮点等类型及默认字段，再散列下游实际回读的表示。
            record_payload = record.model_dump(mode="json")
            record_payload.pop("record_sha256")
            record_sha256 = sha256_json(record_payload)
            record.record_sha256 = record_sha256
            serialized = (record.model_dump_json() + "\n").encode("utf-8")
            # 最新记录消费者只读取有界尾行；不能产生下游无法完整接收的单条记录。
            encode_json(record.model_dump(mode="json"), limit=MAX_MESSAGE_BYTES)
            if len(serialized) > MAX_MESSAGE_BYTES:
                raise ValueError("MULTIMODAL_DATASET_RECORD_TOO_LARGE")
            growth = image_growth + semantic_growth + len(serialized)
            if self._bytes_written + growth > self.maximum_bytes:
                raise RuntimeError("MULTIMODAL_DATASET_QUOTA_EXCEEDED")
            try:
                self._check_storage()
                for path, payload, digest in ((rgb_path, rgb_png, rgb_sha256),
                                             (semantic_path, semantic_mask_png, semantic_sha256)):
                    if path is None:
                        continue
                    if path in self._asset_sizes:
                        observed = read_plugin_file(path, limit=self._asset_sizes[path])
                        if hashlib.sha256(observed).hexdigest() != digest:
                            raise RuntimeError("MULTIMODAL_DATASET_IMAGE_CONTENT_DRIFT")
                    else:
                        self._atomic_bytes(path, payload)
                        # 图像已实际占用磁盘，即使稍后的记录追加失败也不回退此项计数。
                        self._asset_sizes[path] = len(payload)
                        self._bytes_written += len(payload)
                self._check_storage()
                mode = "xb" if self._records_metadata is None else "r+b"
                with self.records_path.open(mode) as handle:
                    opened = os.fstat(handle.fileno())
                    if (not stat.S_ISREG(opened.st_mode)
                            or opened.st_size != self._records_bytes
                            or (self._records_metadata is not None
                                and (not os.path.samestat(self._records_metadata, opened)
                                     or opened.st_mtime_ns != self._records_metadata.st_mtime_ns))):
                        raise ValueError("MULTIMODAL_DATASET_RECORDS_CHANGED")
                    handle.seek(0, os.SEEK_END)
                    if handle.write(serialized) != len(serialized):
                        raise OSError("MULTIMODAL_DATASET_SHORT_WRITE")
                    handle.flush()
                    os.fsync(handle.fileno())
                    after = os.fstat(handle.fileno())
                check_plain_plugin_path(self.records_path)
                current = self.records_path.stat()
                if (not os.path.samestat(after, current)
                        or current.st_mtime_ns != after.st_mtime_ns
                        or current.st_size != after.st_size
                        or after.st_size != self._records_bytes + len(serialized)):
                    raise ValueError("MULTIMODAL_DATASET_RECORDS_CHANGED")
                self._records_metadata = after
            except BaseException as error:
                # 不截断、删除或重试不确定的尾部；由失败回执阻止它被当成完整数据集。
                self._issue = f"MULTIMODAL_DATASET_WRITE_FAILED:{type(error).__name__}"
                raise
            self._records_digest.update(serialized)
            self._records_bytes += len(serialized)
            self._bytes_written += len(serialized)
            self._record_count += 1
            self._last_recorded_monotonic_seconds = recorded_at_monotonic_seconds
            self._last_rgb_sample_monotonic_seconds = rgb_sample_time
            self._previous_record_sha256 = record_sha256
            return record

    # 功能：
    #   用内存计数和增量摘要返回记录状态，不重读增长的文件，不授予训练或飞行资格。
    # 输入：
    #   self：待查询的记录器。
    # 输出：
    #   summary：成功记录计数、已计量字节、摘要及持久化失败标识。
    def summary(self) -> dict[str, object]:
        with self._lock:
            summary = {
                "flight_id": self.flight_id,
                "map_sha256": self.map_sha256,
                "record_count": self._record_count,
                "bytes_written": self._bytes_written,
                "maximum_bytes": self.maximum_bytes,
                "minimum_period_seconds": self.minimum_period_seconds,
                "latest_record_sha256": self._previous_record_sha256,
                "records_sha256": self._records_digest.copy().hexdigest(),
                "qualification_granted": False,
                "issue_code": self._issue,
                "bytes_accounting_complete": self._issue is None,
            }
            return summary
