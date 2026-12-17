from argparse import Namespace
from types import SimpleNamespace

import pytest
from clock_fixtures import isolate_time
from test_flight_state import _identity
from test_runtime_commands import _load_executor

from dronedream_agent_core.contracts import Px4CoordinateContract, Vector3
from dronedream_agent_core.simulation.native_pose import native_map_pose


def test_spawn_rebase_does_not_discard_source_timestamp():
    import asyncio

    module = _load_executor()

    class Client:
        async def sample_position_velocity_ned(self, timeout_seconds):
            return SimpleNamespace(north_m=10., east_m=20., down_m=-3.,
                                   north_m_s=0., east_m_s=0., down_m_s=0.,
                                   received_at_unix_ms=1000)

    wrapped = module.SpawnRelativeOffboardClient(
        Client(), SimpleNamespace(north_m=5., east_m=10., down_m=-1.),
    )
    observed = asyncio.run(wrapped.sample_position_velocity_ned(.25))
    assert observed.received_at_unix_ms == 1000
    assert (observed.north_m, observed.east_m, observed.down_m) == (5., 10., -2.)


# 功能：
#   检查遥测发布保留原始采样时间及固定地图绑定，不把写入时刻当作新采样。
# 输入：
#   tmp_path：隔离的发布目录。
#   monkeypatch：只替换当前执行器墙钟的测试工具。
# 输出：
#   None：无返回值。
def test_identity_publication_retains_receive_time_and_fixed_map_binding(tmp_path, monkeypatch):
    import json

    module = _load_executor()
    isolate_time(monkeypatch, module, time=lambda: 1.05)
    measured = SimpleNamespace(
        north_m=2.0,
        east_m=3.0,
        down_m=-1.0,
        north_m_s=0.0,
        east_m_s=1.0,
        down_m_s=0.0,
        received_at_unix_ms=1000,
    )
    coordinate = Px4CoordinateContract(
        model_root_world_enu_m=[10, 20, 0], collision_center_offset_model_m=[0, 0, 0.2]
    )
    published = []
    def accept_before_disk(payload):
        assert not (tmp_path / "runtime-state" / "px4-identity-telemetry.json").exists()
        published.append(payload)
    channel = SimpleNamespace(send=accept_before_disk)
    module._publish_px4_identity_telemetry(
        args=Namespace(run_dir=tmp_path, _native_state_channel=channel),
        coordinate_contract=coordinate,
        observed=measured,
        dynamics_telemetry=_identity()["dynamics"],
    )
    payload = json.loads((tmp_path / "runtime-state" / "px4-identity-telemetry.json").read_text())
    assert published == [payload]
    assert payload["position_received_at_unix_ms"] == 1000
    assert payload["updated_at_unix_ms"] == 1050
    assert native_map_pose(payload, now_unix_ms=1050).position_world_enu_m == Vector3(
        x=13, y=22, z=1.2
    )


# 功能：
#   验证快速通道发布与持久证据写入可分别关闭，避免磁盘延迟进入控制关键路径。
# 输入：
#   tmp_path：隔离的证据目录。
# 输出：
#   None：不返回业务数据。
def test_identity_publication_separates_fast_channel_from_durable_snapshot(tmp_path):
    module = _load_executor()
    measured = SimpleNamespace(
        north_m=0.0,
        east_m=0.0,
        down_m=0.0,
        north_m_s=0.0,
        east_m_s=0.0,
        down_m_s=0.0,
        received_at_unix_ms=1000,
    )
    coordinate = Px4CoordinateContract(
        model_root_world_enu_m=[0, 0, 0], collision_center_offset_model_m=[0, 0, 0.2]
    )
    sent = []
    args = Namespace(
        run_dir=tmp_path,
        _native_state_channel=SimpleNamespace(send=lambda payload: sent.append(payload)),
    )
    evidence_path = tmp_path / "runtime-state" / "px4-identity-telemetry.json"

    module._publish_px4_identity_telemetry(
        args=args,
        coordinate_contract=coordinate,
        observed=measured,
        publish_channel=True,
        durable_write=False,
    )
    assert len(sent) == 1
    assert not evidence_path.exists()

    module._publish_px4_identity_telemetry(
        args=args,
        coordinate_contract=coordinate,
        observed=measured,
        publish_channel=False,
        durable_write=True,
    )
    assert len(sent) == 1
    assert evidence_path.is_file()


# 功能：真实发布入口在磁盘写入阻塞时仍交付身份报文，观察器不依赖落盘完成。
# 输入：tmp_path：隔离端点及证据目录。
# 输出：新位置及原始时间到达，资源正常关闭。
def test_identity_monitor_receives_live_state_while_disk_is_blocked(tmp_path):
    import threading
    import time

    from dronedream_agent_core.runtime.state_channel import IdentityMonitor, NativeStatePublisher
    from dronedream_agent_core.workers.snapshots import ACTIVE_SNAPSHOTS, ExecutorSnapshots

    entered, release = threading.Event(), threading.Event()

    # 功能：阻塞后台证据写入，模拟跨文件系统延迟。
    # 输入：args、kwargs：实际写入调用参数。
    # 输出：None；测试释放后返回。
    def blocked(*args, **kwargs):
        entered.set()
        assert release.wait(3)

    module = _load_executor()
    snapshots = ExecutorSnapshots(tmp_path, writer=blocked)
    monitor = IdentityMonitor(tmp_path / 'identity.json')
    monitor.open()
    publisher = NativeStatePublisher(monitor.path)
    token = ACTIVE_SNAPSHOTS.set(snapshots)
    try:
        snapshots.submit(snapshots.phase_path, {'phase': 'TRACK'})
        assert entered.wait(1)
        args = Namespace(run_dir=tmp_path, _identity_channel=publisher)
        stamp = time.time_ns() // 1_000_000
        for east in (1., 2.):
            observed = SimpleNamespace(north_m=0., east_m=east, down_m=-2.,
                north_m_s=0., east_m_s=1., down_m_s=0., received_at_unix_ms=stamp)
            module._publish_px4_identity_telemetry(args=args, observed=observed,
                coordinate_contract=Px4CoordinateContract(
                    model_root_world_enu_m=[0, 0, 0],
                    collision_center_offset_model_m=[0, 0, .2]))
            for _ in range(50):
                result = monitor.read()
                if result and result['observed_position_ned_m']['east_m'] == east:
                    break
                time.sleep(.002)
            else:
                pytest.fail('live identity packet not received')
            assert result['position_received_at_unix_ms'] == stamp
        assert not (tmp_path / 'runtime-state/px4-identity-telemetry.json').exists()
        assert monitor.read()['position_received_at_unix_ms'] == stamp
    finally:
        ACTIVE_SNAPSHOTS.reset(token)
        release.set()
        publisher.close()
        monitor.close()
        assert snapshots.close()['complete']
    assert not monitor.path.exists()


# 功能：真实接收器拒绝缺失、未来、布尔和倒退的位置来源时钟。
# 输入：stamp：不能接纳的位置来源时间。
# 输出：新信封不使无效位置样本获得身份权限。
@pytest.mark.parametrize('stamp', [None, True, -1, 1001, 998])
def test_identity_monitor_rejects_invalid_source_time(tmp_path, stamp):
    from dronedream_agent_core.runtime.state_channel import IdentityMonitor, NativeStatePublisher

    monitor = IdentityMonitor(tmp_path / 'identity.json')
    monitor.open()
    publisher = NativeStatePublisher(monitor.path)
    try:
        payload = {'schema_version': 'dronedream.px4-identity-telemetry.v1',
                   'updated_at_unix_ms': 1000, 'position_received_at_unix_ms': 999}
        assert publisher.send(payload)
        assert monitor.read()['position_received_at_unix_ms'] == 999
        assert publisher.send({**payload, 'position_received_at_unix_ms': stamp})
        with pytest.raises(ValueError, match='IDENTITY_POSITION_SOURCE_TIME_'):
            monitor.read()
    finally:
        publisher.close()
        monitor.close()


# 功能：复现慢存储期间收到的新样本，消费时钟必须晚于取包，不能误判为未来位置。
# 输入：tmp_path、monkeypatch：真实本机端点和可控消费时钟。
# 输出：到达样本保留原始时间；无新包重读不刷新来源时间。
def test_identity_age_uses_time_after_receive_not_before_disk_work(tmp_path, monkeypatch):
    from dronedream_agent_core.runtime import state_channel

    wall_ms = [1000]
    monkeypatch.setattr(state_channel, 'time', SimpleNamespace(
        time_ns=lambda: wall_ms[0] * 1_000_000))
    monitor = state_channel.IdentityMonitor(tmp_path / 'identity.json')
    monitor.open()
    publisher = state_channel.NativeStatePublisher(monitor.path)
    receive = monitor._receiver.read_latest

    # 功能：模拟报文在此前检查时刻之后抵达；不改写它的原始接收时间。
    # 输入：无。
    # 输出：真正接收器收到的报文。
    def delivered_later():
        wall_ms[0] = 1020
        return receive()

    monkeypatch.setattr(monitor._receiver, 'read_latest', delivered_later)
    try:
        assert publisher.send({'schema_version': 'dronedream.px4-identity-telemetry.v1',
            'updated_at_unix_ms': 1015, 'position_received_at_unix_ms': 1010})
        packet = monitor.read()
        assert monitor.read_at_unix_ms - packet['position_received_at_unix_ms'] == 10
        monkeypatch.setattr(monitor._receiver, 'read_latest', receive)
        wall_ms[0] = 1800
        repeated = monitor.read()
        assert repeated['position_received_at_unix_ms'] == 1010
        assert monitor.read_at_unix_ms - repeated['position_received_at_unix_ms'] == 790
        # A truly future source remains negative, rather than being clamped to zero.
        assert publisher.send({'schema_version': 'dronedream.px4-identity-telemetry.v1',
            'updated_at_unix_ms': 1810, 'position_received_at_unix_ms': 1810})
        future = monitor.read()
        assert monitor.read_at_unix_ms - future['position_received_at_unix_ms'] == -10
    finally:
        publisher.close()
        monitor.close()
