"""Real loopback transport tests; not flight qualification evidence."""

import asyncio
import errno
import hashlib
import hmac
import json
import socket
from types import SimpleNamespace

import pytest
from test_control_training import teacher_evidence
from test_runtime_commands import _load_executor

from dronedream_agent_core.contracts import RuntimeLocalSafetyObservation, Vector3
from dronedream_agent_core.hashing import sha256_json
from dronedream_agent_core.routes import safety_channel as channel
from dronedream_agent_core.routes.safety_channel import (
    _FAMILY,
    LocalSafetyPublisher,
    LocalSafetyReceiver,
    _address,
)


# 功能：
#   将固定教师测试指令绑定到合成机载观测，保留原始到期时刻，不制造真实飞行证据。
# 输入：
#   sequence：本次观测序号。
#   generated：本次指令生成时刻，单位 Unix 毫秒。
# 输出：
#   result：具有相同观测摘要和序号的观测、指令二元组。
def pair(sequence=1, generated=1020):
    _, command, _, _ = teacher_evidence()
    observation = RuntimeLocalSafetyObservation(
        sequence=sequence,
        observed_at_unix_ms=1000,
        source="onboard",
        stream_healthy=True,
        stream_age_seconds=0.0,
        localization_covariance_m2=0.01,
        current_position_m=Vector3(x=0, y=0, z=1),
        current_velocity_mps=Vector3(x=0, y=0, z=0),
        target_position_m=Vector3(x=1, y=2, z=3),
    )
    result = (
        observation,
        command.model_copy(
            update={
                "observation_sha256": sha256_json(observation),
                "observation_sequence": sequence,
                "generated_at_unix_ms": generated,
            }
        ),
    )
    return result


# 功能：
#   验证真实回环通信成对交付、返回深副本、拒绝重放且不续租，关闭后释放自身端点。
# 输入：
#   tmp_path：测试通信目录。
# 输出：
#   None：不返回业务数据。
def test_atomic_pair_detached_bounded_and_original_lease_preserved(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver, publisher = LocalSafetyReceiver(path), LocalSafetyPublisher(path)
    try:
        assert receiver.read_latest() is None
        obs, command = pair()
        assert publisher.send(obs, command)
        actual = receiver.read_latest()
        assert actual == (obs, command)
        actual[0].current_position_m.x = 42
        assert receiver.read_latest()[0].current_position_m.x == 0
        assert publisher.send(obs, command)
        assert receiver.read_latest()[1].valid_until_unix_ms == 1200
        assert receiver.rejected == 1  # Repetition is not a new source or lease.
        assert publisher.send(*pair(2, 1030))
        assert receiver.read_latest()[0].sequence == 2
        publisher.send(obs, command)
        assert receiver.read_latest()[0].sequence == 2
        assert receiver.accepted == 2 and receiver.rejected == 2
    finally:
        publisher.close()
        receiver.close()
    assert not path.exists()
    assert receiver.read_latest() is None
    with pytest.raises(RuntimeError, match="CLOSED"):
        publisher.send(*pair())


# 功能：
#   认证失败、观测摘要错配和超长数据报均不能替换已经接受的指令。
# 输入：
#   tmp_path：测试端点目录。
# 输出：
#   None：不返回业务数据。
def test_untrusted_malformed_and_mismatched_datagrams_cannot_replace_pair(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver, publisher = LocalSafetyReceiver(path), LocalSafetyPublisher(path)
    try:
        publisher.send(*pair())
        receiver.read_latest()
        descriptor = json.loads(path.read_text())
        with socket.socket(_FAMILY, socket.SOCK_DGRAM) as sender:
            endpoint = _address(descriptor)
            sender.sendto(b"x" * 100, endpoint)
            obs, command = pair(2, 1030)
            body = json.dumps(
                {
                    "observation": obs.model_dump(mode="json"),
                    "command": command.model_copy(
                        update={
                            "observation_sha256": "0" * 64,
                        }
                    ).model_dump(mode="json"),
                }
            ).encode()
            signature = (
                hmac.new(bytes.fromhex(descriptor["secret"]), body, hashlib.sha256)
                .hexdigest()
                .encode()
            )
            sender.sendto(signature + body, endpoint)
            sender.sendto(b"x" * 60_001, endpoint)
        assert receiver.read_latest()[0].sequence == 1
        assert receiver.rejected == 3
        with pytest.raises(ValueError, match="PAIR_MISMATCH"):
            publisher.send(obs, command.model_copy(update={"observation_sha256": "f" * 64}))
    finally:
        publisher.close()
        receiver.close()


# 功能：
#   接收端未就绪时不发送，已有端点不得被新运行覆盖，关闭旧接收端不删未知替换内容。
# 输入：
#   tmp_path：测试端点目录。
# 输出：
#   None：不返回业务数据。
def test_new_session_never_reuses_or_deletes_unknown_endpoint(tmp_path):
    path = tmp_path / "endpoint.json"
    publisher = LocalSafetyPublisher(path)
    assert publisher.send(*pair()) is False
    receiver = LocalSafetyReceiver(path)
    try:
        with pytest.raises(FileExistsError):
            LocalSafetyReceiver(path)
        assert publisher.send(*pair())
        assert receiver.read_latest()
        path.write_text("replacement")
    finally:
        publisher.close()
        receiver.close()
    assert path.read_text() == "replacement"


# 功能：
#   实际执行器读取通道时仍执行原租期及派发余量，过期不会回退读取文件取得旧指令。
# 输入：
#   tmp_path：仅供测试回环通信的目录。
# 输出：
#   None：不返回业务数据。
def test_executor_channel_has_same_deadline_and_never_falls_back_to_files(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver, publisher = LocalSafetyReceiver(path), LocalSafetyPublisher(path)
    executor = _load_executor()
    try:
        args = SimpleNamespace(
            _local_safety_receiver=receiver,
            simulation_teacher_control=True,
            local_safety_command=tmp_path / "does-not-exist.json",
        )
        publisher.send(*pair())
        executor.time = SimpleNamespace(time=lambda: 1.019)
        assert executor._read_local_safety_command(args) is None
        executor.time = SimpleNamespace(time=lambda: 1.130)
        assert executor._read_local_safety_command(args) is not None
        executor.time = SimpleNamespace(time=lambda: 1.180)
        assert executor._read_local_safety_command(args) is not None
        # Reading no longer spends the transport reserve a second time. The
        # dispatch path still checks this unchanged deadline immediately
        # before I/O, so a command remains usable until its actual expiry.
        executor.time = SimpleNamespace(time=lambda: 1.199)
        assert executor._read_local_safety_command(args) is not None
        executor.time = SimpleNamespace(time=lambda: 1.2)
        assert executor._read_local_safety_command(args) is None
        executor.time = SimpleNamespace(time=lambda: 1.3)
        assert executor._read_local_safety_command(args) is None
        executor.time = SimpleNamespace(time=lambda: 1.150)
        assert executor._read_local_safety_command(args) is None
    finally:
        publisher.close()
        receiver.close()


def test_readable_wake_preserves_authenticated_pair(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver, publisher = LocalSafetyReceiver(path), LocalSafetyPublisher(path)

    async def check():
        assert not await receiver.wait_readable(0.)
        await receiver.wait_readable(.003)
        assert receiver.read_latest() is None
        publisher.send(*pair())
        assert await receiver.wait_readable(.2)
        assert receiver.accepted == 0
        assert receiver.read_latest() == pair()

    try:
        asyncio.run(check())
    finally:
        publisher.close()
        receiver.close()


def test_monotonic_expiry_cannot_be_renewed_by_repeated_utc():
    executor = _load_executor()
    instant = [10.]
    executor.time = SimpleNamespace(time=lambda: 1.1)
    executor.monotonic = lambda: instant[0]
    args = SimpleNamespace(_local_safety_receiver=SimpleNamespace(read_latest=pair))
    assert executor._read_local_safety_command(args)
    instant[0] += .080
    assert executor._read_local_safety_command(args)
    instant[0] += .021
    assert executor._read_local_safety_command(args) is None


def test_executor_diagnostic_uses_received_pair_even_when_durable_files_disagree(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver, publisher = LocalSafetyReceiver(path), LocalSafetyPublisher(path)
    executor = _load_executor()
    executor.time = SimpleNamespace(time=lambda: 1.3)
    observation_path, command_path = tmp_path / "observation.json", tmp_path / "command.json"
    _, old_command = pair(1)
    observation_path.write_text(pair(3, 1040)[0].model_dump_json())
    command_path.write_text(old_command.model_dump_json())
    args = SimpleNamespace(
        _local_safety_receiver=receiver,
        local_safety_observation=observation_path,
        local_safety_command=command_path,
    )
    try:
        missing = executor._local_safety_pair_diagnostic(args)
        assert missing["pair_source"] == "live-channel"
        assert missing["command_parse"] == "not-received"
        assert publisher.send(*pair(2, 1030))
        observed = executor._local_safety_pair_diagnostic(args)
        assert observed["pair_source"] == "live-channel"
        assert observed["sequence_matches"] and observed["hash_matches"]
        assert observed["command_sequence"] == observed["observation_sequence"] == 2
        assert observed["command_valid_until_unix_ms"] == 1200
        assert observed["command_age_after_expiry_seconds"] == pytest.approx(0.1)
        # The normal command reader still rejects that original expired lease.
        assert executor._read_local_safety_command(args) is None
        del args._local_safety_receiver
        fallback = executor._local_safety_pair_diagnostic(args)
        assert fallback["pair_source"] == "durable-files"
        assert not fallback["sequence_matches"] and not fallback["hash_matches"]
    finally:
        publisher.close()
        receiver.close()


# 功能：
#   发送端拒绝模拟器真值来源，即使其他内容与机载测试指令相似也不混用来源。
# 输入：
#   tmp_path：尚不存在端点的测试目录。
# 输出：
#   None：不返回业务数据。
def test_simulator_truth_is_not_an_onboard_control_pair(tmp_path):
    publisher = LocalSafetyPublisher(tmp_path / "absent-endpoint.json")
    try:
        observation, command = pair()
        with pytest.raises(ValueError, match="ONBOARD_EVIDENCE"):
            publisher.send(
                observation.model_copy(update={"source": "simulation-ground-truth"}), command
            )
    finally:
        publisher.close()


# 功能：
#   首次绑定的执行器关闭后，旧发布器不能自动把指令改发给同路径的新运行。
# 输入：
#   tmp_path：旧、新接收器依次使用的测试目录。
# 输出：
#   None：不返回业务数据。
def test_closed_executor_never_redirects_command_to_a_replacement_session(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver, publisher = LocalSafetyReceiver(path), LocalSafetyPublisher(path)
    try:
        assert publisher.send(*pair())
        assert receiver.read_latest() is not None
        receiver.close()
        result = publisher.send(*pair(2, 1030))
        if _FAMILY != socket.AF_INET:
            assert result is False
        # UDP may accept a datagram without a listener; in either transport
        # the publisher's old run binding must not target a new executor.
        replacement = LocalSafetyReceiver(path)
        try:
            publisher.send(*pair(3, 1040))
            assert replacement.read_latest() is None
        finally:
            replacement.close()
    finally:
        publisher.close()
        receiver.close()


# 功能：
#   将测试指定的原始正文按本次真实端点密钥签名，直接发送以覆盖非法协议内容。
# 输入：
#   path：测试接收器创建的端点。
#   body：测试自行构造的原始正文。
# 输出：
#   None：不返回业务数据。
def send_raw(path, body):
    descriptor = json.loads(path.read_text())
    signature = hmac.new(bytes.fromhex(descriptor["secret"]), body, hashlib.sha256).hexdigest()
    with socket.socket(channel._FAMILY, socket.SOCK_DGRAM) as sender:
        sender.sendto(signature.encode() + body, channel._address(descriptor))


# 功能：
#   重复 JSON 键即使具有合法认证，也不能被接收为确定含义的安全指令。
# 输入：
#   tmp_path：测试端点目录。
# 输出：
#   None：不返回业务数据。
def test_authenticated_duplicate_json_is_rejected(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver = channel.LocalSafetyReceiver(path)
    try:
        observation, command = pair()
        obs = observation.model_dump_json()
        body = (
            '{"observation":'
            + obs
            + ',"observation":'
            + obs
            + ',"command":'
            + command.model_dump_json()
            + "}"
        ).encode()
        send_raw(path, body)
        assert receiver.read_latest() is None
        assert receiver.rejected == 1
    finally:
        receiver.close()


# 功能：
#   端点被替换成内容完全相同但身份不同的文件，旧接收器关闭时仍须保留替换文件。
# 输入：
#   tmp_path：测试端点目录。
# 输出：
#   None：不返回业务数据。
def test_close_keeps_identical_replacement_file(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver = channel.LocalSafetyReceiver(path)
    replacement = tmp_path / "replacement.json"
    original = path.read_bytes()
    replacement.write_bytes(original)
    replacement.replace(path)
    receiver.close()
    assert path.read_bytes() == original


# 功能：
#   端点读取拒绝重复字段，不允许依靠 JSON 后值覆盖前值选择运行身份。
# 输入：
#   tmp_path：测试端点目录。
# 输出：
#   None：不返回业务数据。
def test_descriptor_rejects_duplicate_identity_fields(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver = channel.LocalSafetyReceiver(path)
    try:
        body = path.read_text()
        path.write_text('{"protocol":"wrong-domain",' + body[1:])
        with pytest.raises(ValueError):
            channel._descriptor(path)
    finally:
        receiver.close()


# 功能：
#   新观测序号不能掩盖生成时钟倒退，缓存仍保留较新的一对观测和指令。
# 输入：
#   tmp_path：测试端点目录。
# 输出：
#   None：不返回业务数据。
def test_increasing_sequence_does_not_allow_regressed_generation_clock(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver, publisher = channel.LocalSafetyReceiver(path), channel.LocalSafetyPublisher(path)
    try:
        publisher.send(*pair(1, 1020))
        assert receiver.read_latest()[0].sequence == 1
        publisher.send(*pair(2, 1010))
        assert receiver.read_latest()[0].sequence == 1
        assert receiver.rejected == 1
    finally:
        publisher.close()
        receiver.close()


# 功能：
#   认证帧内的非法布尔序号、空租期或过长租期必须拒绝，不进入安全指令缓存。
# 输入：
#   tmp_path：测试端点目录。
#   change：只针对序号或租期构造的非法字段。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize(
    "change",
    [
        {"observation_sequence": True},
        {"valid_until_unix_ms": 1020},
        {"valid_until_unix_ms": 4000},
    ],
)
def test_authenticated_command_fields_are_strict_and_bounded(tmp_path, change):
    path = tmp_path / "endpoint.json"
    receiver = channel.LocalSafetyReceiver(path)
    try:
        observation, command = pair()
        payload = command.model_dump(mode="json")
        payload.update(change)
        body = json.dumps(
            {"observation": observation.model_dump(mode="json"), "command": payload}
        ).encode()
        send_raw(path, body)
        assert receiver.read_latest() is None
        assert receiver.rejected == 1
    finally:
        receiver.close()


# 功能：
#   超大 UDP 帧在 Windows 返回截断错误时仅计为坏帧，继续读取后续有效状态。
# 输入：
#   tmp_path：实际端点目录。
# 输出：
#   None：不返回业务数据。
def test_truncated_datagram_does_not_terminate_reader(tmp_path):
    path = tmp_path / "endpoint.json"
    receiver = channel.LocalSafetyReceiver(path)
    original = receiver._socket

    class TruncatedSocket:
        # 功能：
        #   首次模拟操作系统截断错误，此后转交真实套接字。
        # 输入：
        #   self：测试套接字代理。
        #   size：接收器的字节预算。
        # 输出：
        #   packet：真实套接字返回的数据与来源地址。
        def recvfrom(self, size):
            if not getattr(self, "failed", False):
                self.failed = True
                raise OSError(errno.EMSGSIZE, "truncated datagram")
            packet = original.recvfrom(size)
            return packet

    try:
        receiver._socket = TruncatedSocket()
        assert receiver.read_latest() is None
        assert receiver.rejected == 1
    finally:
        receiver._socket = original
        receiver.close()


# 功能：
#   接收器绑定失败必须关闭刚创建的套接字，不能留下未发布但占用资源的端点。
# 输入：
#   tmp_path：测试描述符目录。
#   monkeypatch：只替换本模块套接字构造的测试工具。
# 输出：
#   None：不返回业务数据。
def test_bind_failure_releases_receiver_socket(tmp_path, monkeypatch):
    class FailedSocket:
        closed = False

        # 功能：
        #   模拟端点绑定被操作系统拒绝。
        # 输入：
        #   self：测试套接字。
        #   address：准备绑定的本机地址。
        # 输出：
        #   None：不返回业务数据。
        def bind(self, address):
            raise OSError("bind rejected")

        # 功能：
        #   记录释放请求，不操作实际网络资源。
        # 输入：
        #   self：测试套接字。
        # 输出：
        #   None：不返回业务数据。
        def close(self):
            self.closed = True

    sock = FailedSocket()
    monkeypatch.setattr(channel.socket, "socket", lambda *_: sock)
    with pytest.raises(OSError, match="bind rejected"):
        channel.LocalSafetyReceiver(tmp_path / "endpoint.json")
    assert sock.closed
