"""Independent simulator-truth fixtures must never authorize model control."""

import json
import math
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest
from test_localization_observations import _publish, _scan
from test_navigation_readiness import _graph_and_catalog, _vehicle

from dronedream_agent_core.contracts import NavigationReadinessReport
from dronedream_agent_core.hashing import sha256_json
from dronedream_agent_core.localization.capture import LocalizationTruthCapture, _serialize
from dronedream_agent_core.localization.observations import GeometryObservationCapture
from dronedream_agent_core.routes.readiness import (
    _semantic,
    assess_navigation_readiness,
    enforce_environment_readiness,
)
from dronedream_agent_core.sensors.frames import collision_center_from_canonical
from dronedream_agent_core.simulation.native_preflight import (
    NativePerceptionReadiness,
    _read_native_health,
    assert_native_preflight_current,
)


# 功能：
#   构造用于坐标计算对照的独立合成位姿字典。
# 输入：
#   position：三维位置，单位米。
#   quaternion：按 w、x、y、z 排列的四元数。
# 输出：
#   value：使用列表保存位置和方向的位姿对象。
def pose(position, quaternion=(1.0, 0.0, 0.0, 0.0)):
    value = {"position_m": list(position), "orientation_wxyz": list(quaternion)}
    return value


# 功能：
#   构造自洽的安装契约夹具，只用于验证代码边界，不冒充实机标定。
# 输入：
#   无。
# 输出：
#   frames：带自身摘要及明确真值隔离标志的合成契约。
def contract():
    value = {
        "vehicle_model_name": "drone",
        "canonical_at_rest": pose([0, 0, 0.24]),
        "canonical_link_name": "base_link",
        "collision_center_model_m": [0, 0, 0.228],
        "depth_mount_verified": True,
        "truth_used_as_control_input": False,
    }
    frames = {**value, "record_sha256": sha256_json(value)}
    return frames


# 功能：
#   模拟观测器消费的两个 Gazebo 实体及来源时钟，可注入重复机体实体。
# 输入：
#   t：仿真来源秒数。
#   duplicate：是否加入第二个同名机体。
# 输出：
#   value：包含实体序列和来源时间戳的消息替身。
def message(t=1, duplicate=False):
    # 功能：
    #   生成观测器接口所需的命名实体及单位方向。
    # 输入：
    #   name：模型或链接名称。
    #   position：三维位置米数。
    # 输出：
    #   value：具有位置和四元数属性的实体替身。
    def entity(name, position):
        value = NS(
            name=name,
            position=NS(**dict(zip("xyz", position, strict=True))),
            orientation=NS(w=1.0, x=0.0, y=0.0, z=0.0),
        )
        return value

    poses = [entity("drone", [-42.25, 15.3, 7.487]), entity("base_link", [0, 0, 0.24])]
    if duplicate:
        poses.append(entity("base_link", [9, 9, 9]))
    value = NS(pose=poses, header=NS(stamp=NS(sec=t, nsec=0)))
    return value


# 功能：
#   只在测试临时目录写入独立见证回执。
# 输入：
#   path：回执输出路径。
#   value：待写入对象。
# 输出：
#   None：不返回业务数据。
def publish(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


# 功能：
#   验证对照位置使用碰撞中心，不错误使用高出十二毫米的链接原点。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_truth_uses_geometric_center_not_the_12mm_higher_link_origin():
    result = collision_center_from_canonical(
        model_world=pose([-42.25, 15.3, 7.487]),
        canonical_in_model=pose([0, 0, 0.24]),
        canonical_at_rest=pose([0, 0, 0.24]),
        collision_center_model_m=[0, 0, 0.228],
    )
    np.testing.assert_allclose(result, [-42.25, 15.3, 7.715], atol=1e-12)


# 功能：
#   验证模型外层平移与机体中心偏移均按各自旋转合成，不仅叠加世界坐标偏移。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_truth_rotates_both_wrapper_translation_and_moving_body_center_offset():
    h = math.sqrt(0.5)
    result = collision_center_from_canonical(
        model_world=pose([1, 2, 3], [h, 0, 0, h]),
        canonical_in_model=pose([2, 0, 0.7], [h, 0, h, 0]),
        canonical_at_rest=pose([0, 0, 0.24]),
        collision_center_model_m=[0, 0, 0.228],
    )
    np.testing.assert_allclose(result, [1, 3.988, 3.7], atol=1e-12)


# 功能：
#   拒绝零、未归一和非有限方向，避免错误方向被包装成位置精度证据。
# 输入：
#   q：非法四元数。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("q", [[0, 0, 0, 0], [1, 1, 0, 0], [float("nan"), 0, 0, 0]])
def test_truth_refuses_invalid_orientation(q):
    with pytest.raises(ValueError, match="SIMULATION_FRAME"):
        collision_center_from_canonical(
            model_world=pose([1, 2, 3], q),
            canonical_in_model=pose([0, 0, 0.24]),
            canonical_at_rest=pose([0, 0, 0.24]),
            collision_center_model_m=[0, 0, 0.228],
        )


# 功能：
#   验证契约和消息隔离、来源时钟、摘要、采样限制及不授予控制权的真实写盘结果。
# 输入：
#   tmp_path：测试私有目录。
# 输出：
#   None：不返回业务数据。
def test_independent_truth_owns_frames_preserves_clocks_and_never_grants_control(tmp_path):
    frames = contract()
    capture = LocalizationTruthCapture(tmp_path, frames=frames, summary_publisher=publish)
    frames["collision_center_model_m"][2] = 10
    sample = message()
    assert capture.record(sample, received_monotonic=10.0, received_unix_ms=10000)
    sample.pose[0].position.z = 100
    assert not capture.record(message(), received_monotonic=10.1, received_unix_ms=10100)
    assert capture.record(message(2), received_monotonic=10.2, received_unix_ms=10200)
    summary = capture.close()
    assert summary["complete"] and summary["accepted_count"] == 2
    rows = [json.loads(line) for line in capture.path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["collision_center_world_enu_m"][2] == pytest.approx(7.715)
    assert rows[0]["received_monotonic_seconds"] == 10.0
    assert rows[0]["received_at_unix_ms"] == 10000
    assert rows[0]["publisher_simulation_time_ns"] == 10**9
    assert all(
        not r["truth_used_as_control_input"] and not r["qualification_granted"] for r in rows
    )
    for row in rows:
        digest = row.pop("record_sha256")
        assert digest == sha256_json(row)
    assert not capture.record(message(3), received_monotonic=11.0, received_unix_ms=11000)
    with pytest.raises(FileExistsError):
        LocalizationTruthCapture(tmp_path, frames=contract(), summary_publisher=publish)


# 功能：
#   重复实体或回退的来源时钟必须使见证不完整，不能作为精度通过依据。
# 输入：
#   tmp_path：测试私有目录。
# 输出：
#   None：不返回业务数据。
def test_duplicate_entity_and_backwards_clock_are_not_precision_evidence(tmp_path):
    for name, bad in (("entity", message(2, duplicate=True)), ("clock", message(0))):
        directory = tmp_path / name
        directory.mkdir()
        capture = LocalizationTruthCapture(directory, frames=contract(), summary_publisher=publish)
        assert capture.record(message(), received_monotonic=10.0, received_unix_ms=10000)
        assert not capture.record(bad, received_monotonic=10.2, received_unix_ms=10200)
        summary = capture.close()
        assert not summary["complete"] and summary["capture_issue"]


# 功能：
#   检查安装契约变化而未重绑摘要时，初始化不创建任何采集文件。
# 输入：
#   tmp_path：测试私有目录。
# 输出：
#   None：不返回业务数据。
def test_modified_frame_contract_does_not_start_a_capture(tmp_path):
    frames = contract()
    frames["canonical_at_rest"]["position_m"][2] = 0.228
    with pytest.raises(ValueError, match="FRAME_CONTRACT_INVALID"):
        LocalizationTruthCapture(tmp_path, frames=frames, summary_publisher=publish)
    assert not list(tmp_path.iterdir())


# 功能：
#   在存在性预检过期时仍独占领取真值流，保留第一所有者的文件和关闭结果。
# 输入：
#   tmp_path：测试私有目录。
#   monkeypatch：临时替换存在性检查。
# 输出：
#   None：不返回业务数据。
def test_truth_capture_claim_is_exclusive_even_with_stale_precheck(tmp_path, monkeypatch):
    first = LocalizationTruthCapture(tmp_path, frames=contract(), summary_publisher=publish)
    second = None
    try:
        monkeypatch.setattr(Path, "exists", lambda self: False)
        with pytest.raises(FileExistsError):
            second = LocalizationTruthCapture(
                tmp_path, frames=contract(), summary_publisher=publish
            )
    finally:
        if second is not None:
            second.close()
        first.close()


# 功能：
#   非法发布器应在独占领取文件前拒绝，不留下无法发布回执的半初始化采集器。
# 输入：
#   tmp_path：测试私有目录。
#   kind：几何记录或独立真值记录。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("kind", ["geometry", "truth"])
def test_publisher_is_validated_before_capture_claim(tmp_path, kind):
    with pytest.raises(ValueError):
        if kind == "geometry":
            GeometryObservationCapture(tmp_path, map_sha256="b" * 64, summary_publisher=None)
        else:
            LocalizationTruthCapture(tmp_path, frames=contract(), summary_publisher=None)
    assert not list(tmp_path.iterdir())


# 功能：
#   时钟补充字段必须是有限有界对象，不能将错误键、巨大内容或列表作为成功观测排队。
# 输入：
#   tmp_path：测试私有目录。
#   clock：非法来源时钟描述。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize(
    "clock",
    [[1], {1: "coerced"}, {"age": float("nan")}, {"text": "x" * 8193}],
    ids=["list", "key", "nan", "size"],
)
def test_bad_clock_never_enters_geometry_fifo(tmp_path, clock):
    capture = GeometryObservationCapture(tmp_path, map_sha256="b" * 64, summary_publisher=_publish)
    scan, kwargs = _scan()
    try:
        assert not capture.record(scan, **{**kwargs, "source_clock": clock})
    finally:
        result = capture.close()
    assert not result["complete"] and result["accepted_count"] == 0


# 功能：
#   即使记录错误发生在关闭前，每一份已发布的完成回执也必须保留采集失败状态。
# 输入：
#   tmp_path：测试私有目录。
#   kind：被破坏的采集器类型。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("kind", ["geometry", "truth"])
def test_writer_never_publishes_transient_false_success(tmp_path, kind):
    published = []

    # 功能：
    #   捕获每次真实发布，而不只检查关闭最后返回的对象。
    # 输入：
    #   path：采集器回执路径。
    #   value：本次即将发布的回执。
    # 输出：
    #   None：不返回业务数据。
    def publisher(path, value):
        published.append(json.loads(json.dumps(value)))
        publish(path, value)

    if kind == "geometry":
        capture = GeometryObservationCapture(
            tmp_path, map_sha256="b" * 64, summary_publisher=publisher
        )
        scan, kwargs = _scan()
        assert not capture.record(scan, **{**kwargs, "calibration_sha256": "bad"})
    else:
        capture = LocalizationTruthCapture(tmp_path, frames=contract(), summary_publisher=publisher)
        assert not capture.record(
            message(duplicate=True), received_monotonic=1.0, received_unix_ms=1000
        )
    assert not capture.close()["complete"]
    assert published and all(row["complete"] is False for row in published)


# 功能：
#   自洽摘要不能替代安装几何和字段类型检查，错误契约不得先占用输出文件。
# 输入：
#   tmp_path：测试私有目录。
#   fault：合法摘要下的错误内容类型。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("fault", ["missing", "rotation", "name", "keys"])
def test_truth_contract_checks_content_before_claim(tmp_path, fault):
    frames = contract()
    frames.pop("record_sha256")
    if fault == "missing":
        frames.pop("canonical_at_rest")
    elif fault == "rotation":
        frames["canonical_at_rest"]["orientation_wxyz"] = [0, 0, 0, 0]
    elif fault == "name":
        frames["canonical_link_name"] = "nested::link"
    else:
        frames["extra"] = {1: "stringified-key"}
    frames["record_sha256"] = sha256_json(frames)
    with pytest.raises(ValueError):
        LocalizationTruthCapture(tmp_path, frames=frames, summary_publisher=publish)
    assert not list(tmp_path.iterdir())


# 功能：
#   序列化器不能把数字键悄悄转为字符串，也不能重复包裹已有摘要形成不一致记录。
# 输入：
#   record：错误键或已有摘要的候选记录。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("record", [{1: "value"}, {"record_sha256": "a" * 64}])
def test_truth_serializer_rejects_ambiguous_records(record):
    with pytest.raises(ValueError):
        _serialize(record)


# 功能：
#   仿真见证的本地墙钟必须是有界整数，过大时刻不能进入成功记录。
# 输入：
#   tmp_path：测试私有目录。
# 输出：
#   None：不返回业务数据。
def test_truth_rejects_out_of_range_wall_clock(tmp_path):
    capture = LocalizationTruthCapture(tmp_path, frames=contract(), summary_publisher=publish)
    try:
        assert not capture.record(message(), received_monotonic=1.0, received_unix_ms=2**64)
    finally:
        result = capture.close()
    assert not result["complete"] and result["accepted_count"] == 0


# 功能：
#   就绪检查的 JSON 输入拒绝重复键，避免健康或地图声明被末项覆盖。
# 输入：
#   tmp_path：测试私有目录。
#   kind：健康证据或地图语义。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("kind", ["health", "semantic"])
def test_readiness_readers_reject_duplicate_keys(tmp_path, kind):
    path = tmp_path / "input.json"
    path.write_text('{"ready":false,"ready":true}', encoding="utf-8")
    if kind == "health":
        with pytest.raises(ValueError):
            _read_native_health(path)
    else:
        assert _semantic(path) == {}


# 功能：
#   前置健康读取只接收普通文件，不沿静态链接借用另一份数据充当当前运行证据。
# 输入：
#   tmp_path：测试私有目录。
# 输出：
#   None：不返回业务数据。
def test_preflight_reader_refuses_symlink(tmp_path):
    target, link = tmp_path / "target.json", tmp_path / "health.json"
    target.write_text("{}", encoding="utf-8")
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("host does not permit unprivileged symbolic links")
    with pytest.raises(ValueError):
        _read_native_health(link)


# 功能：
#   修改报告总开关不能跳过其定位、碰撞和感知依赖项。
# 输入：
#   mode：要求的动态环境模式。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("mode", ["known-map-with-dynamic-obstacles", "unknown-indoor-environment"])
def test_summary_flag_cannot_override_missing_dependencies(mode):
    report = NavigationReadinessReport(
        static_map_planning_ready=False,
        static_collision_geometry_ready=False,
        occupancy_esdf_ready=False,
        indoor_localization_ready=False,
        onboard_obstacle_perception_ready=False,
        dynamic_obstacle_tracking_ready=False,
        qualified_static_simulation_ready=False,
        known_dynamic_map_autonomy_ready=True,
        arbitrary_indoor_autonomy_ready=True,
    )
    with pytest.raises(ValueError, match="NOT_READY"):
        enforce_environment_readiness(mode, report)


# 功能：
#   被绕过模型校验的传感器列表或拓扑标志不能隐式转成有效配置。
# 输入：
#   tmp_path：测试私有目录。
#   fault：被篡改的配置字段。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("fault", ["sensors", "topology"])
def test_readiness_revalidates_mutable_config_fields(tmp_path, fault):
    graph, catalog = _graph_and_catalog()
    vehicle = _vehicle(["imu"])
    if fault == "sensors":
        vehicle = vehicle.model_copy(update={"sensors": [1]})
    else:
        catalog = catalog.model_copy(update={"topology_available": "false"})
    with pytest.raises(ValueError, match="ASSET_INPUT_INVALID"):
        assess_navigation_readiness(graph, catalog, tmp_path / "missing", vehicle)


# 功能：
#   见证发布器失败时，关闭返回不能仍声称完成，即使记录流为空也一样。
# 输入：
#   tmp_path：测试私有目录。
#   kind：见证采集器类型。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("kind", ["geometry", "truth"])
def test_summary_publication_failure_is_retained(tmp_path, kind):
    # 功能：
    #   模拟回执目标写入失败，错误详情不得成为成功依据。
    # 输入：
    #   path：待发布的测试路径。
    #   value：本次回执对象。
    # 输出：
    #   None：不返回业务数据。
    def fail(path, value):
        raise OSError("test-only publication failure")

    if kind == "geometry":
        capture = GeometryObservationCapture(tmp_path, map_sha256="b" * 64, summary_publisher=fail)
    else:
        capture = LocalizationTruthCapture(tmp_path, frames=contract(), summary_publisher=fail)
    result = capture.close()
    assert not result["complete"]
    assert result["issue_code"] == "RUNTIME_EVIDENCE_SUMMARY_FAILED:OSError"


# 功能：
#   极大整数不能作为有效 UNIX 毫秒时刻，通过减法一致性伪装成新鲜回执。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_preflight_bounds_integer_clock_domain():
    now = 2**64
    gate = NativePerceptionReadiness()
    assert not gate.observe({}, now_unix_ms=now)
    with pytest.raises(ValueError):
        assert_native_preflight_current(
            {"ready": True, "source_observed_at_unix_ms": now, "valid_until_unix_ms": now + 250},
            now_unix_ms=now,
        )
