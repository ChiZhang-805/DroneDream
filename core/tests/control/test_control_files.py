"""Local file ownership and bounded values; no vehicle or network execution."""

import io
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from clock_fixtures import isolate_monotonic

from dronedream_agent_core.contracts import Vector3
from dronedream_agent_core.control import files as control_files
from dronedream_agent_core.plugins.values import plugin_json_value
from dronedream_agent_core.runtime import interrupt as runtime_interrupt


# 功能：验证服务原子发布新状态时，消费者取得完整旧快照或重开的新快照。
# 输入：隔离状态文件和在文件打开后发布新状态的替身。
# 输出：只返回完整状态，下次读取新状态；不把正常发布判为启动失败。
@pytest.mark.skipif(
    os.name == "nt", reason="POSIX open-file replacement; Windows uses bounded publication retries"
)
def test_runtime_read_accepts_atomic_status_publication(tmp_path, monkeypatch):
    path = tmp_path / "status.json"
    replacement = tmp_path / "replacement.json"
    path.write_text('{"status":"initializing"}', encoding="utf-8")
    replacement.write_text('{"status":"ready"}', encoding="utf-8")
    original_open = Path.open

    def open_then_publish(candidate, *args, **kwargs):
        stream = original_open(candidate, *args, **kwargs)
        if candidate == path and replacement.exists():
            replacement.replace(path)
        return stream

    monkeypatch.setattr(Path, "open", open_then_publish)
    assert control_files.read_runtime_object(path) in (
        {"status": "initializing"}, {"status": "ready"},
    )
    assert control_files.read_runtime_object(path) == {"status": "ready"}


@pytest.mark.parametrize("continuous", [False, True])
def test_runtime_read_reopens_replaced_drvfs_handle_with_bounded_attempts(
    tmp_path, monkeypatch, continuous,
):
    path = tmp_path / "status.json"
    path.write_text('{"status":"ready"}', encoding="utf-8")
    current = path.stat()
    original_open, original_fstat = Path.open, os.fstat
    opened = []

    class RetiredHandle(io.BytesIO):
        def fileno(self):
            return -999

    def open_snapshot(candidate, *args, **kwargs):
        if candidate == path:
            opened.append(candidate)
            if continuous or len(opened) == 1:
                return RetiredHandle(b'{"status":"initializing"}')
        return original_open(candidate, *args, **kwargs)

    def fstat(descriptor):
        if descriptor != -999:
            return original_fstat(descriptor)
        # Reproduced on WSL/NTFS: old inode/content with the new path's metadata.
        return SimpleNamespace(
            st_ino=current.st_ino + 1, st_dev=current.st_dev,
            st_mode=current.st_mode, st_size=current.st_size,
            st_mtime_ns=current.st_mtime_ns,
        )

    monkeypatch.setattr(Path, "open", open_snapshot)
    monkeypatch.setattr(control_files, "os", SimpleNamespace(**{**vars(os), "fstat": fstat}))
    if continuous:
        with pytest.raises(ValueError, match="CHANGED_DURING_WRITE"):
            control_files.read_runtime_object(path)
        assert len(opened) == 3
    else:
        assert control_files.read_runtime_object(path) == {"status": "ready"}
        assert len(opened) == 2


# 功能：验证快照读取仍拒绝同一个打开文件被原地改写，不接受混合状态。
# 输入：读取期间发生增长的状态文件。
# 输出：明确报告原地写入变化。
def test_runtime_read_rejects_in_place_write(tmp_path, monkeypatch):
    path = tmp_path / "status.json"
    path.write_text('{"status":"ready"}', encoding="utf-8")
    original_fstat = os.fstat
    calls = 0

    def change_after_read(fd):
        nonlocal calls
        calls += 1
        if calls == 2:
            with path.open("ab") as writer:
                writer.write(b" ")
        return original_fstat(fd)

    monkeypatch.setattr(control_files.os, "fstat", change_after_read)
    with pytest.raises(ValueError, match="CHANGED_DURING_WRITE"):
        control_files.read_runtime_object(path)


# 功能：验证运行快照仍使用调用方字节上限。
# 输入：超出预算的状态文件。
# 输出：在读取正文之前拒绝超限文件。
def test_runtime_read_retains_byte_limit(tmp_path):
    path = tmp_path / "status.json"
    path.write_text('{"status":"ready"}', encoding="utf-8")
    with pytest.raises(ValueError, match="TOO_LARGE"):
        control_files.read_runtime_object(path, maximum_bytes=8)


# 功能：
#   验证运行期改令的旧写入入口也保留同名未归属暂存，不能在独占创建失败后删除它。
# 输入：
#   tmp_path：隔离输出目录。
#   monkeypatch：固定暂存随机标识以触发冲突。
# 输出：
#   None：不返回业务数据。
def test_interruption_atomic_write_preserves_existing_temporary(tmp_path, monkeypatch):
    monkeypatch.setattr(control_files, "uuid4", lambda: SimpleNamespace(hex="d" * 32))
    path = tmp_path / "command.json"
    temporary = tmp_path / f".command.json.{'d' * 32}.tmp"
    temporary.write_text("other writer", encoding="utf-8")
    with pytest.raises(FileExistsError):
        runtime_interrupt._atomic_json(path, {"ready": True})
    assert temporary.read_text(encoding="utf-8") == "other writer"
    assert not path.exists()


# 功能：
#   验证改令证据写入前拒绝被破坏模型中的非有限值，不能转换成 null 后落盘。
# 输入：
#   tmp_path：应保持未创建的输出目录。
# 输出：
#   None：不返回业务数据。
def test_interruption_atomic_write_rejects_nonfinite_model_before_io(tmp_path):
    path = tmp_path / "new" / "command.json"
    payload = Vector3(x=1, y=0, z=0).model_copy(update={"x": float("nan")})
    with pytest.raises(ValueError):
        runtime_interrupt._atomic_json(path, payload)
    assert not path.parent.exists()


# 功能：
#   验证默认转换仍限制普通消息，但宿主能明确选择较大的有界制品预算。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_explicit_asset_budget_does_not_expand_default_message_budget():
    value = {"trace": "x" * (2 * 1024 * 1024)}
    with pytest.raises(ValueError, match="SIZE_LIMIT"):
        plugin_json_value(value)
    assert plugin_json_value(value, limit=4 * 1024 * 1024) == value


# 功能：
#   验证错误类型、非正数或超过宿主总上限的转换预算在处理内容前被拒绝。
# 输入：
#   limit：错误字节预算。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("limit", [True, 0, -1, 1.5, 65 * 1024 * 1024])
def test_conversion_rejects_invalid_explicit_budget(limit):
    with pytest.raises(ValueError, match="BUDGET_INVALID"):
        plugin_json_value({}, limit=limit)


# 功能：
#   验证一个字节的合法标量仍可使用一个字节预算，预算预检不能额外占用正文长度。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_conversion_supports_minimum_positive_byte_budget():
    assert plugin_json_value(0, limit=1) == 0


# 功能：
#   验证对象读取在访问磁盘前拒绝无效宿主预算，不能先读取文件再发现配置错误。
# 输入：
#   tmp_path：不存在的测试文件目录。
#   limit：错误字节预算。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("limit", [True, 0, -1, 1.5, 65 * 1024 * 1024])
def test_runtime_read_validates_budget_before_open(tmp_path, limit):
    with pytest.raises(ValueError, match="BUDGET_INVALID"):
        control_files.read_runtime_object(tmp_path / "missing", maximum_bytes=limit)


# 功能：
#   验证大型类型化替换制品保持独立读写预算，同时相同大小的普通消息仍被拒绝。
# 输入：
#   tmp_path：隔离的制品输出目录。
# 输出：
#   None：不返回业务数据。
def test_large_typed_replacement_uses_separate_budget(tmp_path):
    from test_runtime_revision import _replacement

    # 大字段只验证文件预算，不声称这是业务上可执行的改令参数。
    replacement = _replacement()
    replacement.amendment_parameters = {"trace": "x" * (2 * 1024 * 1024)}
    path = tmp_path / "replacement.json"
    runtime_interrupt._atomic_json(path, replacement)
    value = control_files.read_runtime_object(
        path,
        maximum_bytes=control_files.MAX_RUNTIME_REPLACEMENT_BYTES,
    )
    assert value == replacement.model_dump(mode="json")
    with pytest.raises(ValueError, match="SIZE_LIMIT"):
        runtime_interrupt._atomic_json(tmp_path / "ordinary.json", value)
    assert not (tmp_path / "ordinary.json").exists()


# 功能：验证长时飞行证据可显式申请更大节点预算，普通消息仍保持原限制。
# 输入：超过默认节点数但未超过长运行证据上限的 JSON。
# 输出：默认读取拒绝，显式大预算读取成功。
def test_runtime_read_supports_explicit_long_evidence_node_budget(tmp_path):
    path = tmp_path / "offboard_timing.json"
    payload = {"events": [{"index": index} for index in range(55_000)]}
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="COMPLEXITY_LIMIT"):
        control_files.read_runtime_object(path, maximum_bytes=4 * 1024 * 1024)
    assert (
        control_files.read_runtime_object(
            path,
            maximum_bytes=4 * 1024 * 1024,
            node_limit=500_000,
        )
        == payload
    )


# 功能：
#   验证覆盖选项必须是真正布尔值，不能把字符串 false 当成允许覆盖已有证据。
# 输入：
#   tmp_path：已有证据目录。
#   mode：非法覆盖模式。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("mode", ["false", 1, 0, None])
def test_runtime_publication_rejects_untyped_replace_option(tmp_path, mode):
    path = tmp_path / "evidence.json"
    path.write_bytes(b'{"original":true}\n')
    with pytest.raises(ValueError, match="REPLACE_MODE_INVALID"):
        control_files.publish_runtime_json(path, {"other": True}, replace_existing=mode)
    assert path.read_bytes() == b'{"original":true}\n'


# 功能：
#   验证读锁重试不会超出剩余等待预算，耗尽预算后拒绝发布并清理自有暂存。
# 输入：
#   tmp_path：证据输出目录。
#   monkeypatch：模拟替换读锁与可控单调钟。
# 输出：
#   None：不返回业务数据。
def test_publication_retry_caps_sleep_to_remaining_budget(tmp_path, monkeypatch):
    clock, sleeps, attempts = [0.0], [], []
    original = Path.replace

    # 功能：
    #   前两次替换模拟 Windows 读锁，第三次恢复真实原子替换。
    # 输入：
    #   self：本次暂存路径。
    #   target：目标证据路径。
    # 输出：
    #   result：实际替换成功后的目标路径。
    def transient_lock(self, target):
        attempts.append(self)
        if len(attempts) < 3:
            clock[0] += 0.004
            raise PermissionError("reader lock")
        result = original(self, target)
        return result

    # 功能：
    #   推进隔离测试时钟，记录发布器实际请求等待的秒数。
    # 输入：
    #   seconds：重试等待预算。
    # 输出：
    #   None：不返回业务数据。
    def advance(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(Path, "replace", transient_lock)
    isolate_monotonic(monkeypatch, control_files, lambda: clock[0])
    monkeypatch.setattr(control_files.time, "sleep", advance)
    path = tmp_path / "evidence.json"
    with pytest.raises(PermissionError):
        control_files.publish_runtime_json(
            path,
            {"ready": True},
            replace_timeout_seconds=0.01,
            replace_retry_seconds=1.0,
        )
    assert sleeps == pytest.approx([0.006])
    assert not path.exists() and list(tmp_path.iterdir()) == []


# 功能：
#   验证非法重试参数在创建任何目录或暂存文件前被拒绝。
# 输入：
#   tmp_path：应保持未创建的输出目录。
#   field：重试配置字段。
#   value：非法秒数。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("field", ["replace_timeout_seconds", "replace_retry_seconds"])
@pytest.mark.parametrize("value", [True, "1", -1, float("nan"), float("inf"), 10**400])
def test_publication_rejects_invalid_retry_before_io(tmp_path, field, value):
    path = tmp_path / "new" / "record.json"
    with pytest.raises(ValueError, match="RETRY"):
        control_files.publish_runtime_json(path, {}, **{field: value})
    assert not path.parent.exists()


# 功能：
#   验证控制文件转移不覆盖已处理证据，失败后源消息和原有目标均可恢复。
# 输入：
#   tmp_path：隔离的控制消息目录。
# 输出：
#   None：不返回业务数据。
def test_runtime_transfer_never_overwrites_existing_receipt(tmp_path):
    source, destination = tmp_path / "inbox.json", tmp_path / "processed.json"
    source.write_bytes(b"new message")
    destination.write_bytes(b"prior message")
    with pytest.raises(FileExistsError):
        control_files.transfer_runtime_file(source, destination)
    assert source.read_bytes() == b"new message"
    assert destination.read_bytes() == b"prior message"


# 功能：
#   验证正常领取只移除原目录项，保留原始字节与文件身份。
# 输入：
#   tmp_path：隔离消息目录。
# 输出：
#   None：不返回业务数据。
def test_runtime_transfer_preserves_original_content(tmp_path):
    source, destination = tmp_path / "inbox.json", tmp_path / "claimed.json"
    source.write_bytes(b'{"exact":true}\n')
    original = source.stat()
    control_files.transfer_runtime_file(source, destination)
    assert not source.exists()
    assert control_files.os.path.samestat(original, destination.stat())
    assert destination.read_bytes() == b'{"exact":true}\n'


# 功能：
#   验证领取中源文件被替换时不误删后来者，同时保留已领取的旧证据。
# 输入：
#   tmp_path：隔离消息目录。
#   monkeypatch：仅在本次硬链接完成后替换源路径。
# 输出：
#   None：不返回业务数据。
def test_runtime_transfer_keeps_both_sides_when_source_changes(tmp_path, monkeypatch):
    source, destination = tmp_path / "inbox.json", tmp_path / "claimed.json"
    replacement = tmp_path / "replacement.json"
    source.write_bytes(b"old message")
    replacement.write_bytes(b"new message")
    original_link = control_files.os.link

    # 功能：
    #   在真实领取完成后模拟另一个发布者原子替换收件箱目录项。
    # 输入：
    #   old：领取来源。
    #   new：独占领取目标。
    # 输出：
    #   None：不返回业务数据。
    def replace_after_link(old, new):
        original_link(old, new)
        replacement.replace(source)

    monkeypatch.setattr(control_files.os, "link", replace_after_link)
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        control_files.transfer_runtime_file(source, destination)
    assert source.read_bytes() == b"new message"
    assert destination.read_bytes() == b"old message"
