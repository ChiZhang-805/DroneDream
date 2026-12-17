"""Bounded read-only PX4 POSIX daemon client for simulator visual odometry.

Uses the same socket protocol as the pinned PX4 client (sock_protocol.cpp and
client.cpp), without launching a process for every measurement. This is actual
uORB output, not a MAVLink send acknowledgement or a cached prediction.
"""

import asyncio
import os
import re
import socket
import struct
import time


# 功能：验证原生守护进程的结束标记及退出状态，不接受截断或隐藏的额外响应。
# 输入：有界响应字节；输出：严格 UTF-8 固件回读，失败不替换为上一次成功数据。
def decode_px4_response(data: bytes) -> str:
    if (
        not isinstance(data, bytes)
        or not 2 <= len(data) <= 32768
        or data[-2:] != b"\x00\x00"
        or b"\x00" in data[:-2]
    ):
        raise ValueError("SITL_MAP_VISION_DAEMON_RESPONSE_INVALID")
    return data[:-2].decode("utf-8", errors="strict")


class Px4VisualReadback:
    # 功能：绑定本次仿真的 PX4 实例；只允许固定的视觉里程计只读命令。
    # 输入：非负实例号；输出：无命令执行、无飞行权限的回读器。
    def __init__(self, instance: int = 0):
        if type(instance) is not int or not 0 <= instance <= 255:
            raise ValueError("SITL_MAP_VISION_INSTANCE_INVALID")
        self.path = f"/tmp/px4-sock-{instance}"
        self.peer_pid = None
        self.verified_queries = 0
        self._socket = asyncio.Lock()

    # 功能：直接请求当前固件 uORB 回读，去掉每帧启动 CLI 的开销；不延長原有外层期限。
    # 输入：无；输出：真实固件文本。锁定同 UID/PID，超时或取消均关闭连接。
    async def read(self) -> str:
        return await self._query(b"listener vehicle_visual_odometry -n 1\x00")

    async def aid(self, axis):
        command = {
            "xy": b"listener estimator_aid_src_ev_pos -n 1\x00",
            "z": b"listener estimator_aid_src_ev_hgt -n 1\x00",
            "gps": b"listener estimator_aid_src_gnss_pos -n 1\x00",
            "velocity": b"listener estimator_aid_src_gnss_vel -n 1\x00",
            "barometer": b"listener estimator_aid_src_baro_hgt -n 1\x00",
        }[axis]
        return parse_aid(await self._query(command))

    async def _query(self, command):
        async with self._socket:
            return await self._exchange(command)

    async def _exchange(self, command):
        writer = None
        try:
            async with asyncio.timeout(0.15):
                reader, writer = await asyncio.open_unix_connection(self.path, limit=32768)
                peer = writer.get_extra_info("socket")
                pid, uid, _ = struct.unpack(
                    "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                )
                if (
                    uid != os.geteuid()
                    or pid <= 0
                    or self.peer_pid is not None
                    and pid != self.peer_pid
                ):
                    raise ValueError("SITL_MAP_VISION_DAEMON_IDENTITY_CHANGED")
                writer.write(command)
                await writer.drain()
                chunks = bytearray()
                while True:
                    chunk = await reader.read(min(4096, 32769 - len(chunks)))
                    if not chunk:
                        break
                    chunks.extend(chunk)
                    if len(chunks) > 32768:
                        raise ValueError("SITL_MAP_VISION_DAEMON_RESPONSE_OVERSIZED")
                result = decode_px4_response(bytes(chunks))
                self.peer_pid = pid
                self.verified_queries += 1
                return result
        finally:
            if writer is not None:
                writer.close()
                await writer.wait_closed()

def parse_aid(output):
    """Independent EKF evidence, never a substitute for a missing transport receipt."""
    values = {}
    for name in ("timestamp_sample", "time_last_fuse", "estimator_instance",
                 "innovation_rejected", "fused"):
        tokens = re.findall(rf"^\s*{name}:\s*(\w+)[ \t]*(?:\(.*\))?\s*$", output, re.M)
        if len(tokens) != 1:
            raise ValueError("SITL_AID_FIELD_INVALID")
        raw = tokens[0].lower()
        if name in {"innovation_rejected", "fused"}:
            if raw not in ("true", "false", "1", "0"):
                raise ValueError("SITL_AID_FLAG_INVALID")
            values[name] = raw in ("true", "1")
        elif not raw.isascii() or not raw.isdigit() or len(raw) > 20:
            raise ValueError("SITL_AID_CLOCK_INVALID")
        else:
            values[name] = int(raw)
    if (not values["timestamp_sample"] or values["estimator_instance"] != 0
            or values["fused"] and (not values["time_last_fuse"] or values["innovation_rejected"])):
        raise ValueError("SITL_AID_INCONSISTENT")
    return values


async def sample_aid(reader, summary):
    """Only count distinct observed samples. Polling cannot count every fusion."""
    while True:
        for axis in ("xy", "gps", "z", "velocity", "barometer"):
            # Retain the one-second optical sampling period. Only the
            # simulator daemon is queried. Never inject GNSS back into EKF.
            await asyncio.sleep(.2)
            if reader.peer_pid is None or reader._socket.locked():
                continue
            stats = summary.setdefault(axis, dict(samples=0, fused=0, rejected=0, unavailable=0))
            try:
                data = await reader.aid(axis)
            except (ValueError, OSError, TimeoutError):
                stats["unavailable"] += 1
                if reader.peer_pid is not None and not os.path.exists(f"/proc/{reader.peer_pid}"):
                    return
                await asyncio.sleep(1.)
                continue
            if data["timestamp_sample"] <= stats.get("last", {}).get("timestamp_sample", 0):
                continue
            stats["last"] = data
            stats["observed_ms"] = time.time_ns() // 1_000_000
            stats["samples"] += 1
            stats["fused"] += int(data["fused"])
            stats["rejected"] += int(data["innovation_rejected"])


def aid_status(samples):
    """Time of the older of the two independently sampled firmware reports."""
    pair = [samples.get(axis, {}) for axis in ("xy", "z")]
    if not all(row.get("observed_ms") and row.get("last") for row in pair):
        return None
    stamps = [row["observed_ms"] for row in pair]
    if max(stamps) - min(stamps) > 1500:
        return None
    names = ["rejected" if row["last"]["innovation_rejected"] else
             "fused" if row["last"]["fused"] else "waiting" for row in pair]
    return {"stamp": min(stamps), "xy": names[0], "z": names[1]}


def navigation_stamp(samples):
    """Oldest receipt in a coherent GNSS position, velocity and barometer set."""
    stamps = []
    for axis in ("gps", "velocity", "barometer"):
        row = samples.get(axis, {})
        last = row.get("last", {})
        stamp = row.get("observed_ms")
        if (type(stamp) is not int or stamp <= 0 or last.get("fused") is not True
                or last.get("innovation_rejected") is not False):
            return None
        stamps.append(stamp)
    return min(stamps) if max(stamps) - min(stamps) <= 1500 else None
