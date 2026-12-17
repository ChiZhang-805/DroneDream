"""Isolated stores/threads, never installed user data, credentials or cloud quota."""

from __future__ import annotations

import io
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from dronedream_agent_app.plugins.manager import PluginManager
from dronedream_agent_app.storage import AppStore, _qualification_payload


# 功能：
#   收集每个测试创建的存储，在断言失败后也释放连接，不遗留数据库文件锁。
# 输入：
#   无。
# 输出：
#   open_store：创建并登记待关闭存储的函数。
@pytest.fixture
def open_store():
    stores = []

    # 功能：
    #   打开独立测试存储并交由外层夹具负责最终关闭。
    # 输入：
    #   root：独立测试目录。
    # 输出：
    #   store：已打开的应用存储。
    def open_store(root):
        store = AppStore(root)
        stores.append(store)
        return store

    try:
        yield open_store
    finally:
        for store in reversed(stores):
            store.close()


def test_relative_store_reopens_without_losing_state(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first = AppStore(Path("store"))
    try:
        first._connection.execute("CREATE TABLE retained_value (value TEXT NOT NULL)")
        first._connection.execute("INSERT INTO retained_value VALUES ('keep')")
        first._connection.commit()
        assert first.root == tmp_path / "store"
    finally:
        first.close()
    reopened = AppStore(Path("store"))
    try:
        value = reopened._connection.execute("SELECT value FROM retained_value").fetchone()[0]
        assert value == "keep"
        assert not (tmp_path / "store" / "recovery").exists()
    finally:
        reopened.close()


# 功能：
#   验证旧任务表添加资产摘要及语言列时保留既有数据，不靠空表测试冒充迁移兼容。
# 输入：
#   tmp_path：独立测试根目录。
#   open_store：负责关闭连接的存储工厂。
# 输出：
#   None：不返回业务数据。
def test_existing_thread_database_gains_immutable_asset_version_columns(tmp_path, open_store):
    root = tmp_path / "store"
    root.mkdir()
    connection = sqlite3.connect(root / "autonomy.sqlite3")
    connection.execute(
        "CREATE TABLE threads ("
        "thread_id TEXT PRIMARY KEY,title TEXT NOT NULL,state TEXT NOT NULL,"
        "selected_model TEXT NOT NULL,selected_map_id TEXT,selected_vehicle_id TEXT,"
        "pinned INTEGER NOT NULL DEFAULT 0,archived INTEGER NOT NULL DEFAULT 0,"
        "created_at TEXT NOT NULL,updated_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            "old-thread",
            "keep this title",
            "planning",
            "fixture",
            "old-map",
            "old-vehicle",
            0,
            0,
            "2026-01-01T00:00:00+00:00",
            "2026-01-01T00:00:00+00:00",
        ),
    )
    connection.commit()
    connection.close()

    store = open_store(root)
    columns = {
        str(row[1])
        for row in store._connection.execute("PRAGMA table_info(threads)")  # noqa: SLF001
    }
    assert "selected_map_content_sha256" in columns
    assert "selected_vehicle_content_sha256" in columns
    assert "locale" in columns
    migrated = store._connection.execute(  # noqa: SLF001
        "SELECT locale FROM threads"
    ).fetchall()
    assert all(str(row[0]) == "zh-CN" for row in migrated)
    restored = store.get_thread("old-thread")
    assert restored["title"] == "keep this title"
    assert restored["selected_map_id"] == "old-map"
    assert restored["selected_map_content_sha256"] is None


# 功能：
#   验证本机偏好的默认值和持久化更新，避免混淆本地选择与云端账户权益。
# 输入：
#   tmp_path：独立测试目录。
#   open_store：负责关闭连接的存储工厂。
# 输出：
#   None：不返回业务数据。
def test_startup_preferences_are_durable_and_safe_by_default(tmp_path, open_store):
    store = open_store(tmp_path)

    defaults = store.get_settings()
    assert defaults["default_model_id"] == "gpt-5.4"
    assert defaults["memory_enabled"] is True
    assert defaults["last_map_id"] is None

    updated = store.patch_settings(
        {
            "locale": "en-US",
            "default_model_id": "deepseek-v4-flash",
            "remember_asset_choices": False,
        }
    )
    assert updated["locale"] == "en-US"
    assert updated["default_model_id"] == "deepseek-v4-flash"
    assert updated["remember_asset_choices"] is False


# 功能：
#   验证资产记忆绑定 ID 与摘要，关闭本机资产记忆时同时清除两类身份。
# 输入：
#   tmp_path：独立测试目录。
#   open_store：负责关闭连接的存储工厂。
# 输出：
#   None：不返回业务数据。
def test_asset_memory_tracks_valid_thread_choices_and_clears_when_disabled(tmp_path, open_store):
    store = open_store(tmp_path)
    thread = store.create_thread("巡检", "gpt-5.4")

    store.patch_thread(
        str(thread["thread_id"]),
        {
            "selected_map_id": "school-map",
            "selected_map_content_sha256": "a" * 64,
            "selected_vehicle_id": "dd-x4",
            "selected_vehicle_content_sha256": "b" * 64,
        },
    )
    remembered = store.get_settings()
    assert remembered["last_map_id"] == "school-map"
    assert remembered["last_map_content_sha256"] == "a" * 64
    assert remembered["last_vehicle_id"] == "dd-x4"
    assert remembered["last_vehicle_content_sha256"] == "b" * 64

    cleared = store.patch_settings({"remember_asset_choices": False})
    assert cleared["last_map_id"] is None
    assert cleared["last_map_content_sha256"] is None
    assert cleared["last_vehicle_id"] is None
    assert cleared["last_vehicle_content_sha256"] is None


# 功能：
#   验证消息顺序与归档开关在重读时保持，未明确请求时不返回归档任务。
# 输入：
#   tmp_path：独立测试目录。
#   open_store：负责关闭连接的存储工厂。
# 输出：
#   None：不返回业务数据。
def test_thread_messages_and_archive_are_durable(tmp_path, open_store):
    store = open_store(tmp_path)
    thread = store.create_thread("Pickup", "gpt-5.4", "en-US")
    assert thread["locale"] == "en-US"
    message = store.append_message(
        str(thread["thread_id"]), role="user", kind="text", content="去保安亭取外卖"
    )

    loaded = store.get_thread(str(thread["thread_id"]))
    assert loaded["messages"] == [message]
    assert len(store.list_threads()) == 1

    store.patch_thread(str(thread["thread_id"]), {"archived": True})
    assert store.list_threads() == []
    assert len(store.list_threads(include_archived=True)) == 1


# 功能：
#   检查真实内置目录包含核心能力标识，而非只验证界面模拟列表；测试后释放管理器。
# 输入：
#   tmp_path：独立测试目录。
#   open_store：负责关闭连接的存储工厂。
# 输出：
#   None：不返回业务数据。
def test_builtin_plugins_are_real_core_capabilities(tmp_path, open_store):
    store = open_store(tmp_path)
    manager = PluginManager(store)
    try:
        plugin_ids = {item["plugin_id"] for item in store.list_plugins()}
    finally:
        manager.close()
    assert "navigation.shortest-route" in plugin_ids
    assert "safety.route-clearance" in plugin_ids
    assert "px4.export-track" in plugin_ids
    assert "simulation.gazebo-px4" in plugin_ids
    assert "model.openai" in plugin_ids


# 功能：
#   为每条反例创建独立存储，即使断言失败也关闭连接。
# 输入：
#   tmp_path：pytest 分配的临时目录。
# 输出：
#   value：独立应用存储实例。
@pytest.fixture
def store(tmp_path):
    value = AppStore(tmp_path)
    try:
        yield value
    finally:
        value.close()


# 功能：
#   验证被拒绝的普通嵌套事务不会回滚仍在使用的父事务。
# 输入：
#   store：独立测试存储。
# 输出：
#   None：不返回业务数据。
def test_nested_transaction_failure_cannot_rollback_parent(store):
    with store.transaction() as connection:
        connection.execute("INSERT INTO settings VALUES('theme', '\"dark\"')")
        with pytest.raises(RuntimeError, match="NESTED_TRANSACTION"), store.transaction():
            pytest.fail("Nested transaction unexpectedly entered")
        assert connection.in_transaction
    assert store.get_settings()["theme"] == "dark"


# 功能：
#   用真实线程验证共享连接的读取锁，未提交变更不能靠 WAL 名义泄露给其他线程。
# 输入：
#   store：独立测试存储。
# 输出：
#   None：不返回业务数据。
def test_reader_never_observes_another_threads_uncommitted_state(store):
    entered = Event()

    # 功能：
    #   通知主线程读取任务已开始，然后通过存储入口读取主题。
    # 输入：
    #   无；使用外层 entered 事件和 store。
    # 输出：
    #   theme：取得锁后读取到的已提交主题值。
    def read():
        entered.set()
        theme = store.get_settings()["theme"]
        return theme

    with ThreadPoolExecutor(max_workers=1) as executor:
        with store.transaction() as connection:
            connection.execute("INSERT INTO settings VALUES('theme', '\"dark\"')")
            pending = executor.submit(read)
            assert entered.wait(2)
            # The read cannot complete until the owning transaction releases its lock.
            from concurrent.futures import TimeoutError

            with pytest.raises(TimeoutError):
                pending.result(timeout=0.05)
            connection.rollback()
        assert pending.result(timeout=2) == "system"


# 功能：
#   验证记忆开关严格要求布尔值，非法更新不能先写入同一请求中的其他字段。
# 输入：
#   store：独立测试存储。
#   key：待验证的记忆开关名。
#   bad：非法开关值。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize(
    "key", ["memory_enabled", "remember_asset_choices", "remember_task_preferences"]
)
@pytest.mark.parametrize("bad", ["false", 0, 1, None, [], {}])
def test_memory_flags_require_actual_booleans_without_partial_write(store, key, bad):
    with pytest.raises(ValueError, match="BOOLEAN"):
        store.patch_settings({"theme": "dark", key: bad})
    assert store.get_settings()["theme"] == "system"
    assert store.get_settings()[key] is True


# 功能：
#   验证模型启用值不能由文本、整数或空值的真值性推断，拒绝时不创建资料。
# 输入：
#   store：独立测试存储。
#   bad：非法启用值。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("bad", ["false", 1, None])
def test_custom_model_enablement_is_not_truthiness(store, bad):
    profile = dict(
        profile_id="profile",
        display_name="test",
        provider="custom",
        icon="custom",
        base_url="https://example.invalid/v1",
        api_style="openai-chat",
        model_id="test",
        enabled=bad,
    )
    with pytest.raises(ValueError, match="BOOLEAN"):
        store.save_custom_model(profile)
    assert store.list_custom_models() == []


# 功能：
#   验证非有限 JSON 数字使整个设置更新失败，前面字段也不能部分提交。
# 输入：
#   store：独立测试存储。
#   bad：非有限浮点数。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_settings_reject_non_json_numbers_atomically(store, bad):
    with pytest.raises(ValueError):
        store.patch_settings({"theme": "dark", "extra": {"number": bad}})
    assert store.get_settings()["theme"] == "system"


# 功能：
#   验证清除地图选择后其记忆摘要也同步清空，不把旧摘要附到新的空选择上。
# 输入：
#   store：独立测试存储。
# 输出：
#   None：不返回业务数据。
def test_clearing_asset_selection_also_clears_remembered_identity(store):
    thread = store.create_thread("test", "test")
    store.patch_thread(
        thread["thread_id"], {"selected_map_id": "map", "selected_map_content_sha256": "a" * 64}
    )
    store.patch_thread(thread["thread_id"], {"selected_map_id": None})
    assert store.get_settings()["last_map_id"] is None
    assert store.get_settings()["last_map_content_sha256"] is None


# 功能：
#   验证任务标记写入拒绝文本 false，原布尔状态不变。
# 输入：
#   store：独立测试存储。
#   key：待更新的置顶或归档标记。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("key", ["pinned", "archived"])
def test_thread_flags_are_not_sqlite_text_truthiness(store, key):
    thread = store.create_thread("test", "test")
    with pytest.raises(ValueError, match="BOOLEAN"):
        store.patch_thread(thread["thread_id"], {key: "false"})
    assert store.get_thread(thread["thread_id"])[key] is False


# 功能：
#   用增长流验证回执读取始终带声明长度上限，超限后拒绝并关闭流。
# 输入：
#   monkeypatch：替换 Path.open 的 pytest 夹具。
# 输出：
#   None：不返回业务数据。
def test_qualification_read_stops_at_declared_bytes_even_after_file_growth(monkeypatch):
    limits = []

    class GrowingStream(io.BytesIO):
        # 功能：
        #   记录实际传入的读取上限后返回模拟流字节，用于区分限长读与整流读。
        # 输入：
        #   self：模拟增长流。
        #   size：调用方申请的最大字节数。
        # 输出：
        #   payload：流实际返回的字节。
        def read(self, size=-1):
            limits.append(size)
            payload = super().read(size)
            return payload

    stream = GrowingStream(b"x" * 1024)
    monkeypatch.setattr(Path, "open", lambda *_args, **_kwargs: stream)
    with pytest.raises(ValueError, match="size changed"):
        _qualification_payload(Path("unused"), 10)
    assert limits == [11]
    assert stream.closed


# 功能：
#   验证非法声明大小在访问文件系统前拒绝，不为坏元数据打开文件。
# 输入：
#   monkeypatch：替换文件打开函数的 pytest 夹具。
#   bad：零、负数、布尔或过大长度。
# 输出：
#   None：不返回业务数据。
@pytest.mark.parametrize("bad", [0, -1, True, 8 * 1024 * 1024 + 1])
def test_invalid_receipt_size_is_rejected_before_open(monkeypatch, bad):
    # 功能：
    #   捕获本不应发生的文件访问并让测试立即失败。
    # 输入：
    #   _args：文件打开的位置参数。
    #   _kwargs：文件打开的关键字参数。
    # 输出：
    #   None：不返回业务数据。
    def unexpected_open(*_args, **_kwargs):
        pytest.fail("Invalid receipt size reached the filesystem")

    monkeypatch.setattr(Path, "open", unexpected_open)
    with pytest.raises(ValueError, match="size invalid"):
        _qualification_payload(Path("unused"), bad)
