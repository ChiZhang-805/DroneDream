"""Native telemetry domain over the shared run-scoped bounded transport."""

import time
from pathlib import Path

from dronedream_agent_core.workers.packet_channel import (
    MAX_PACKET_BYTES as MAX_PACKET_BYTES,
)
from dronedream_agent_core.workers.packet_channel import (
    LatestPacketPublisher,
    LatestPacketReceiver,
    PacketContract,
)
from dronedream_agent_core.workers.packet_channel import (
    _address as _address,
)

_NATIVE = PacketContract("dronedream-native-state", "dronedream-state-",
                         "dronedream.px4-identity-telemetry.v1")


class NativeStateReceiver(LatestPacketReceiver):
    """Native PX4 telemetry domain; payload freshness is checked by the sampler."""
    # 功能：
    #   为原生 PX4 状态建立固定业务域的接收端，不接入模拟器真值替代遥测。
    # 输入：
    #   self：当前原生状态接收器。
    #   descriptor：本次运行独占端点文件。
    # 输出：
    #   None：不返回业务数据。
    def __init__(self, descriptor: Path):
        super().__init__(descriptor, contract=_NATIVE)


class NativeStatePublisher(LatestPacketPublisher):
    """Publish existing native state, never simulator truth or a renewed sensor age."""
    # 功能：
    #   复用有界本机传输发布原生状态，不重写采集时间或跨运行重绑端点。
    # 输入：
    #   self：当前原生状态发布器。
    #   descriptor：当前接收端的运行专属端点文件。
    # 输出：
    #   None：不返回业务数据。
    def __init__(self, descriptor: Path):
        super().__init__(descriptor, contract=_NATIVE)


class IdentityMonitor:
    """Read the live estimator stream, retaining its source time between packets."""

    # 功能：绑定独立身份检查端点，不读取低频落盘快照或刷新旧样本时间。
    # 输入：descriptor：本次运行独占端点。
    # 输出：None；打开前不占用套接字。
    def __init__(self, descriptor: Path):
        self.path = descriptor
        self._receiver = None
        self._latest = None
        self.read_at_unix_ms = None

    # 功能：创建唯一接收器；重复打开拒绝，失败由运行清理处理。
    # 输入：无。
    # 输出：None。
    def open(self):
        if self._receiver is not None:
            raise RuntimeError("IDENTITY_MONITOR_ALREADY_OPEN")
        self._receiver = NativeStateReceiver(self.path)

    # 功能：接纳最新认证报文，缺包保留原始时间，重复发布不能算新的位置样本。
    # 输入：无。
    # 输出：telemetry：原始遥测，尚无报文时为 None。
    def read(self):
        if self._receiver is None:
            raise RuntimeError("IDENTITY_MONITOR_NOT_OPEN")
        incoming = self._receiver.read_latest()
        # Stamp consumption after draining the live stream. A sample delivered
        # during unrelated disk work must not be compared with the earlier time.
        self.read_at_unix_ms = time.time_ns() // 1_000_000
        if incoming is not None:
            stamp = incoming.get("position_received_at_unix_ms")
            if (type(stamp) is not int or not 0 <= stamp <= incoming["updated_at_unix_ms"]):
                raise ValueError("IDENTITY_POSITION_SOURCE_TIME_INVALID")
            if (self._latest is not None
                    and stamp < self._latest["position_received_at_unix_ms"]):
                raise ValueError("IDENTITY_POSITION_SOURCE_TIME_REGRESSED")
            self._latest = incoming
        return self._latest

    # 功能：关闭本次接收器并丢弃缓存；不改动其他运行的端点或证据。
    # 输入：无。
    # 输出：None。
    def close(self):
        if self._receiver is not None:
            self._receiver.close()
            self._receiver = None
        self._latest = None
        self.read_at_unix_ms = None
