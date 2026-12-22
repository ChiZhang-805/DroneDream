"""Project bounded, allowlisted executor failures into desktop status messages."""

from pathlib import Path
from time import time

from dronedream_agent_core.contracts import MissionOutcome
from dronedream_agent_core.plugins.files import check_plain_plugin_path, read_plugin_file
from dronedream_plugin_sdk.protocol import decode_json


def plugin_failure_detail(issue: str, *, english: bool) -> tuple[str, str] | None:
    """Explain only recognized snapshot failures without exposing a user's paths."""
    if issue in {"PLUGIN_DRIVE_NOT_MOUNTED", "PLUGIN_DRIVE_AMBIGUOUS",
                 "PLUGIN_DRIVE_UNREADABLE", "WINDOWS_PATH_CANNOT_MAP_TO_WSL"}:
        return issue, (
            "Runtime cannot locate the plugin drive. Check that the drive is connected "
            "and readable by this Windows account, then restart Runtime and retry."
            if english else "仿真环境无法定位插件所在的磁盘。"
            "请检查磁盘连接和当前 Windows 账户的读取权限，重启 Runtime 后重试。"
        )
    if issue in {"PLUGIN_SNAPSHOT_BUNDLE_MISSING", "PLUGIN_SNAPSHOT_FILE_HASH_DRIFT",
                 "PLUGIN_SNAPSHOT_DRIFT", "PLUGIN_SNAPSHOT_BUNDLE_UNREADABLE"}:
        return issue, (
            "The planned plugin is missing, unreadable or changed. Check the installed "
            "plugins in this account, then plan the mission again."
            if english else "任务所需的插件缺失、无法读取或已变更。"
            "请检查当前账户的插件安装情况，然后重新规划任务。"
        )
    return None


def mission_outcome_detail(outcome: MissionOutcome | None, *, english: bool) -> str | None:
    """Explain unresolved goal evidence without misreporting a verified flight as a crash."""
    if (outcome is None or not outcome.execution_requirements_met
            or outcome.goal_status == "verified"):
        return None
    if english:
        return ("Flight execution passed verification, but the task goal remains unconfirmed. "
                + ("Completion review is unavailable." if outcome.model_review == "unavailable"
                   else "The completion review found insufficient evidence for the goal."))
    return ("飞行执行已通过核验，但任务目标尚未确认。"
            + ("完成评审未能取得有效结果。" if outcome.model_review == "unavailable"
               else "完成评审认为目标证据仍不充分。"))


def qualification_timeout_reason(run_dir: Path) -> str:
    """Describe the last onboard decision at expiry without changing the deadline."""
    generic = "ASSET_QUALIFICATION_RUNTIME_TIMEOUT"
    try:
        command = decode_json(
            read_plugin_file(run_dir / "depth-local-safety-command.json", limit=65536),
            limit=65536,
        )
    except (OSError, ValueError):
        return generic
    if not isinstance(command, dict) or command.get("source") != "onboard":
        return generic
    timestamp = command.get("generated_at_unix_ms")
    decision = command.get("decision")
    if type(timestamp) is not int or not 0 <= time() * 1000 - timestamp <= 5000:
        return generic
    if isinstance(decision, dict) and decision.get("action") == "hold":
        issues = decision.get("issue_codes")
        if isinstance(issues, list) and "SWEPT_SPACE_UNOBSERVED_OR_BLOCKED" in issues:
            return "ASSET_QUALIFICATION_TIMEOUT_CLEARANCE_HOLD"
    return generic


def qualification_worker_failure(run_dir: Path) -> str | None:
    """Recognize a repeatedly failing legacy Gazebo mesh loader in this run."""
    log = run_dir / "depth-safety-worker.log"
    try:
        recovery = decode_json(
            read_plugin_file(run_dir / "depth-safety-worker-recovery.json", limit=4096),
            limit=4096,
        )
        if not isinstance(recovery, dict) or recovery.get("outcome") != "restarted":
            return None
        count = recovery.get("restart_count")
        if type(count) is not int or count < 2:
            return None
        check_plain_plugin_path(log)
        with log.open("rb") as stream:
            end = stream.seek(0, 2)
            stream.seek(max(0, end - 16384))
            tail = stream.read(16384)
    except (OSError, ValueError):
        return None
    traces = tail.rsplit(b"Traceback (most recent call last):", 2)[1:]
    if len(traces) == 2 and all(
        (b'optical_map.py", line ' in trace or b'maps/optics.py", line ' in trace)
        and b"in _resource" in trace
        and b"limit=8 * 1024 * 1024" in trace
        and trace.rstrip().endswith(b"ValueError: PLUGIN_FILE_TOO_LARGE_OR_INVALID")
        for trace in traces
    ):
        return "ASSET_QUALIFICATION_MAP_RESOURCE_REJECTED"
    return None


# 功能：
#   从本次执行器失败回执提取已知原因；不公开原始异常，不把诊断记录当作执行授权。
# 输入：
#   run_dir：本次运行独占目录；english：对话是否使用英语。
# 输出：
#   detail：白名单错误码与用户可读说明；缺失、损坏或未知原因返回 None。
def executor_failure_detail(run_dir: Path, *, english: bool) -> tuple[str, str] | None:
    try:
        value = decode_json(
            read_plugin_file(run_dir / "offboard_timing.json", limit=16 * 1024**2),
            limit=16 * 1024**2,
            node_limit=2_000_000,
        )
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or value.get("status") != "failed":
        return None
    failure = value.get("failure")
    # 功能：把已确认的定位启动失败与运行中失联分开显示；不公开任意异常或改变起飞权限。
    # 输入：本次执行器的白名单失败；输出：用户可理解的中英文根因。
    map_failures = {
        "RuntimeError: LIVE_MAP_STARTUP_GEOMETRY_INCOMPLETE": (
            "LIVE_MAP_STARTUP_GEOMETRY_INCOMPLETE",
            "The initial camera view cannot constrain all required position directions. "
            "Takeoff has not been authorized; improve the initial view or localization source.",
            "初始相机视角缺少必要方向的定位参照，尚未允许起飞。需要改善初始视角或定位来源。"),
        "RuntimeError: LIVE_MAP_STREAM_OBSERVATIONS_LOST": (
            "LIVE_MAP_STREAM_OBSERVATIONS_LOST",
            "Valid visual-map localization did not remain available. "
            "Check camera geometry, observation timing, and flight-controller delivery.",
            "有效的视觉地图定位未能持续提供。需要检查相机视角、观测时效及飞控接收链路。"),
    }
    if isinstance(failure, str) and failure in map_failures:
        code, en, zh = map_failures[failure]
        return code, en if english else zh
    prefix = "RuntimeError: NATIVE_PERCEPTION_NOT_READY_BEFORE_ARM:"
    if not isinstance(failure, str) or not failure.startswith(prefix):
        return None
    reason = failure[len(prefix):]
    if reason in {"NATIVE_ROUTE_UNCERTAINTY_BUDGET_UNFUNDED:ValueError",
                  "NATIVE_ROUTE_UNCERTAINTY_BUDGET_UNFUNDED:TypeError",
                  "NATIVE_ROUTE_UNCERTAINTY_BUDGET_UNFUNDED:OverflowError"}:
        return ("NATIVE_ROUTE_UNCERTAINTY_BUDGET_UNFUNDED",
                "The route clearance cannot cover the current localization uncertainty. "
                "Use a wider validated route or improve localization; restarting alone "
                "will not fix this."
                if english else
                "路线净空无法覆盖当前定位误差。需要重新校验更宽的路线或改善定位；仅重启或删除对话不能解决。")
    if reason in {"NATIVE_PERCEPTION_FEATURES_NOT_READY", "NATIVE_PERCEPTION_STREAM_NOT_HEALTHY",
                  "NATIVE_PERCEPTION_DEPTH_SOURCE_INVALID_OR_EXPIRED",
                  "NATIVE_PERCEPTION_HEALTH_CLOCK_INVALID_OR_EXPIRED",
                  "NATIVE_INDEPENDENT_FRAMES_NOT_READY", "NATIVE_PREFLIGHT_SOURCE_INTERRUPTED",
                  "NATIVE_PERCEPTION_NOT_RECEIVED"}:
        return ("NATIVE_PERCEPTION_NOT_READY_BEFORE_ARM",
                "Native sensor observations did not become continuously ready before takeoff. "
                "Check simulator rendering performance and sensor delivery."
                if english else
                "起飞前原生传感器数据未能持续就绪。需要检查仿真渲染性能和传感器数据链路。")
    return None
