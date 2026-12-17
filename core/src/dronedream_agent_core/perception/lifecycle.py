"""Bind perception health to completion of controlled motion, before shutdown.

The final mutable health file may correctly report expired sources after the
executor closes telemetry. It is not the health evidence for earlier motion.
Capture at the actual control-to-landing transition; never search backwards for
an arbitrarily old good frame or change a failed flight into a success.
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from dronedream_agent_core.hashing import sha256_json
from dronedream_agent_core.plugins.files import read_plugin_file
from dronedream_agent_core.workers.health_channel import PerceptionHealthReceiver
from dronedream_plugin_sdk.protocol import copy_json, decode_json

_HEALTH_BYTES = 262_144
_RECEIPT_BYTES = _HEALTH_BYTES + 4096
_MAXIMUM_UNIX_MS = ((1 << 63) - 1) // 1_000_000
# The health publisher is asynchronous to the 10 Hz controller.  A healthy
# sample can legitimately straddle the controller-to-landing transition by one
# or two scheduler ticks, especially in a low real-time-factor simulation.  It
# remains valid evidence when it is both identity-bound and no more than three
# quarters of a second old.  The extra quarter second covers a measured 573 ms
# source-to-completion boundary in low real-time-factor release simulation.
# This is an audit freshness window, not a flight-stop threshold.
_CONTROL_COMPLETION_HEALTH_MAXIMUM_AGE_SECONDS = 0.75


# 功能：
#   检查完成时刻为可与来源纳秒契约相容的非负整数毫秒，拒绝布尔值和隐式转换。
# 输入：
#   value：候选 UNIX 毫秒。
# 输出：
#   valid：类型及范围均合法时为 True。
def _valid_unix_ms(value) -> bool:
    valid = type(value) is int and 0 <= value <= _MAXIMUM_UNIX_MS
    return valid


# 功能：
#   检查轨迹 SHA-256 的完整小写十六进制表示，不将普通名称或短摘要作为身份。
# 输入：
#   value：候选轨迹摘要。
# 输出：
#   valid：摘要格式合法时为 True。
def _valid_track_digest(value) -> bool:
    valid = type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None
    return valid


# 功能：
#   根据完成时刻复核来源年龄、原生定位绑定与实时特征状态，不以健康文件写入时间代替。
# 输入：
#   health：已经严格解析的健康字典。
#   completion_ms：控制结束时的 UNIX 毫秒。
# 输出：
#   ready：各项健康条件在完成时刻仍同时成立时为 True。
def _health_ready(health: dict, *, completion_ms: int,
                  realtime_features_required: bool = True) -> bool:
    if type(realtime_features_required) is not bool:
        return False
    updated = health.get("updated_at_unix_ms")
    source_age = health.get("stream_age_seconds")
    localized = health.get("localization_observed_at_unix_ms")
    ready = bool(
        _valid_unix_ms(completion_ms) and _valid_unix_ms(updated)
        and 0 <= completion_ms - updated <= int(
            _CONTROL_COMPLETION_HEALTH_MAXIMUM_AGE_SECONDS * 1_000
        )
        # 先比较范围再转浮点，超大 JSON 整数不能在失败收尾时引起 OverflowError。
        and type(source_age) in (int, float)
        and 0 <= source_age <= _CONTROL_COMPLETION_HEALTH_MAXIMUM_AGE_SECONDS
        and math.isfinite(source_age)
        and source_age + (completion_ms - updated) / 1000
        <= _CONTROL_COMPLETION_HEALTH_MAXIMUM_AGE_SECONDS
        and _valid_unix_ms(localized)
        and 0 <= completion_ms - localized
        <= int(_CONTROL_COMPLETION_HEALTH_MAXIMUM_AGE_SECONDS * 1_000)
        and health.get("stream_healthy") is True
        and health.get("identity_accepted") is True
        and health.get("truth_correction_applied") is False
        and (not realtime_features_required
             or health.get("realtime_features_ready") is True)
        and health.get("pose_source") == "native-estimator-fixed-deployment-binding"
    )
    return ready


# 功能：
#   1. 在控制切换至降落时冻结最新已收健康快照并绑定轨迹，后来的健康数据不能修补此事件。
#   2. 非法身份或读取失败生成拒绝回执，不阻止调用方继续降落清理，不复制内部异常详情。
# 输入：
#   path：当前感知健康普通文件的路径。
#   track_sha256：刚结束控制的活动轨迹摘要。
#   completed_at_unix_ms：控制结束的 UNIX 毫秒。
#   receiver：当前回合健康接收端；提供后不再回退读取磁盘。
# 输出：
#   receipt：健康快照、接受结果、失败类别及内容摘要组成的独立回执。
def capture_control_completion(
    path: Path, *, track_sha256: str, completed_at_unix_ms: int,
    receiver: PerceptionHealthReceiver | None = None,
    realtime_features_required: bool = True,
) -> dict:
    track = track_sha256 if _valid_track_digest(track_sha256) else None
    completed = completed_at_unix_ms if _valid_unix_ms(completed_at_unix_ms) else None
    try:
        if (track is None or completed is None
                or type(realtime_features_required) is not bool):
            raise ValueError("PERCEPTION_COMPLETION_IDENTITY_INVALID")
        if not isinstance(path, Path):
            raise ValueError("PERCEPTION_COMPLETION_PATH_INVALID")
        if receiver is not None:
            health = receiver.latest_snapshot()
        else:
            packet = read_plugin_file(path, limit=_HEALTH_BYTES)
            health = decode_json(packet, limit=_HEALTH_BYTES)
        if type(health) is not dict:
            raise ValueError("PERCEPTION_HEALTH_OBJECT_REQUIRED")
        # 读取字节、严格 JSON 与摘要共用同一份内容；重复键不能在生成摘要前被静默覆盖。
        sha256_json(health)
        issue = None
    except (OSError, ValueError, RecursionError, RuntimeError) as error:
        health, issue = {}, "PERCEPTION_COMPLETION_REJECTED:" + type(error).__name__[:80]
    content = {
        "event": "controlled-motion-completed-before-landing",
        "track_sha256": track,
        "completed_at_unix_ms": completed,
        "realtime_features_required": realtime_features_required,
        "health": health,
        "accepted": issue is None and _health_ready(
            health,
            completion_ms=completed,
            realtime_features_required=realtime_features_required,
        ),
        "read_issue": issue,
    }
    receipt = {**content, "receipt_sha256": sha256_json(content)}
    return receipt


# 功能：
#   在控制权仍由 Offboard 保持时等待一个当前健康快照，并在真正结束受控运动的边界封存它。
#   该等待只接受等待期间新到达且仍满足严格年龄契约的状态，不回看历史好帧。
# 输入：
#   maintain_control：每次等待前继续发布当前安全保持设定值的异步回调。
#   timeout_seconds：允许跨越一次短暂原生状态发布间隙的有界时限。
# 输出：
#   receipt：首个当前有效的完成回执；时限耗尽则返回最后一次明确拒绝的回执。
async def capture_control_completion_when_ready(
    path: Path, *, track_sha256: str, receiver: PerceptionHealthReceiver | None,
    realtime_features_required: bool, maintain_control: Callable[[], Awaitable[None]],
    timeout_seconds: float = 0.75, poll_seconds: float = 0.025,
) -> dict:
    if not callable(maintain_control):
        raise ValueError("PERCEPTION_COMPLETION_CONTROL_CALLBACK_REQUIRED")
    if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool):
        raise ValueError("PERCEPTION_COMPLETION_TIMEOUT_INVALID")
    if not isinstance(poll_seconds, (int, float)) or isinstance(poll_seconds, bool):
        raise ValueError("PERCEPTION_COMPLETION_POLL_INVALID")
    if not math.isfinite(timeout_seconds) or timeout_seconds < 0:
        raise ValueError("PERCEPTION_COMPLETION_TIMEOUT_INVALID")
    if not math.isfinite(poll_seconds) or poll_seconds <= 0:
        raise ValueError("PERCEPTION_COMPLETION_POLL_INVALID")

    deadline = time.monotonic() + float(timeout_seconds)
    while True:
        receipt = capture_control_completion(
            path,
            track_sha256=track_sha256,
            completed_at_unix_ms=int(time.time() * 1000),
            receiver=receiver,
            realtime_features_required=realtime_features_required,
        )
        if receipt.get("accepted") is True or receiver is None or time.monotonic() >= deadline:
            return receipt
        await maintain_control()
        await asyncio.sleep(min(float(poll_seconds), max(0.0, deadline - time.monotonic())))


# 功能：
#   独立复核回执预算、摘要、活动轨迹及当时健康条件，后续停流不改写此前控制结果。
# 输入：
#   timing：执行器计时与完成状态，包含控制结束时冻结的感知回执。
# 输出：
#   valid：执行已完成且回执完整、身份一致、当时健康时为 True；非法输入为 False。
def flight_complete(timing: dict) -> bool:
    """Keep completed return/landing distinct from a rejected task action."""
    if type(timing) is not dict:
        return False
    if timing.get("status") == "complete":
        return True
    if (timing.get("status") != "failed"
            or timing.get("flight_execution_status") != "complete"
            or not isinstance(timing.get("runtime_action_return"), dict)):
        return False
    cleanup = timing.get("cleanup")
    finalization = timing.get("resource_finalization")
    if not isinstance(cleanup, dict) or not isinstance(finalization, dict):
        return False
    landing = cleanup.get("landing_observation")
    times = [timing.get(key) for key in (
        "track_end_t", "controlled_land_start_t", "land_start_t", "land_confirmed_t")]
    return bool(
        isinstance(landing, dict) and landing.get("state") == "ON_GROUND"
        and landing.get("confirmed") is True and finalization.get("complete") is True
        and cleanup.get("stop_offboard") == "completed"
        and cleanup.get("land") == "confirmed_on_ground"
        and all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in times)
        and times == sorted(times)
    )


def verify_control_completion(timing: dict) -> bool:
    if type(timing) is not dict:
        valid = False
        return valid
    record = timing.get("perception_control_completion")
    if type(record) is not dict or not flight_complete(timing):
        valid = False
        return valid
    try:
        # 先复核标准 JSON 类型，不能让历史摘要函数的键字符串化行为替非法输入消歧。
        content = copy_json(record, limit=_RECEIPT_BYTES)
    except (TypeError, ValueError, RecursionError):
        valid = False
        return valid
    digest = content.pop("receipt_sha256", None)
    health = content.get("health")
    completed = content.get("completed_at_unix_ms")
    track = content.get("track_sha256")
    required = content.get("realtime_features_required", True)
    timing_required = timing.get("perception_realtime_features_required", True)
    try:
        expected = sha256_json(content)
    except (TypeError, ValueError, RecursionError):
        valid = False
        return valid
    valid = bool(
        digest == expected
        and content.get("event") == "controlled-motion-completed-before-landing"
        and content.get("accepted") is True
        and content.get("read_issue") is None
        and _valid_track_digest(track)
        and track == timing.get("active_track_sha256")
        and type(required) is bool and required is timing_required
        and type(health) is dict and _valid_unix_ms(completed)
        and _health_ready(
            health,
            completion_ms=completed,
            realtime_features_required=required,
        )
    )
    return valid
