"""Preparation boundaries, independent from cloud services and flight runtimes."""

import stat
import zipfile

import pytest

from scripts.corpus import prepare_tartanair, tartanair, train_classifier
from scripts.decisions import evaluate_stages


@pytest.mark.parametrize(
    "name",
    [
        "../escape.png",
        "/absolute.png",
        "C:/drive.png",
        "x\\escape.png",
        "script.py",
        "file.exe",
        "file.txt:stream",
    ],
)
def test_archive_paths_rejected(tmp_path, name):
    """功能：拒绝路径穿越和执行代码；输入：不安全成员；输出：异常。"""
    with pytest.raises(ValueError):
        prepare_tartanair.member_target(zipfile.ZipInfo(name), tmp_path)


def test_archive_links_and_large_members_rejected(tmp_path):
    """功能：阻止软链接和大成员绕过；输入：伪造成员；输出：异常。"""
    member = zipfile.ZipInfo("frame.png")
    member.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError):
        prepare_tartanair.member_target(member, tmp_path)
    member.external_attr = 0
    member.file_size = 257 * 1024**2
    with pytest.raises(ValueError):
        prepare_tartanair.member_target(member, tmp_path)


def test_native_depth_bytes_decode_without_channel_reorder():
    """功能：检验四通道深度字节次序；输入：已知浮点深度；输出：原值。"""
    import numpy as np

    values = np.array([[1.0, 2.5], [10.0, 0.3]], dtype="<f4")
    result = tartanair.decode_depth(values.view(np.uint8).reshape(2, 2, 4))
    np.testing.assert_array_equal(result, values)


def test_manifest_paths_portable_without_escape():
    """功能：历史 Windows 路径可迁移但不能越界；输入：跨平台路径；输出：统一路径或拒绝。"""
    parser = tartanair.portable_path
    assert parser("P000\\camera\\image.png").as_posix() == "P000/camera/image.png"
    for path in ("../x.png", "C:/x.png", "/x.png", "\\\\server\\file.png"):
        with pytest.raises(ValueError):
            parser(path)


def test_quality_report_cannot_hide_modified_actual_data(tmp_path):
    """功能：旧回执不能掩盖数据篡改；输入：合法数据后修改/重复；输出：拒绝。"""
    path = tmp_path / "frame.txt"
    path.write_bytes(b"original")
    row = {"path": "frame.txt", "bytes": 8, "sha256": tartanair.digest(path)}
    assert tartanair.verify_files(tmp_path, {"files": [row]}) == {"frame.txt"}
    with pytest.raises(ValueError, match="INTEGRITY"):
        tartanair.verify_files(tmp_path, {"files": [row, row]})
    path.write_bytes(b"modified")
    with pytest.raises(ValueError, match="INTEGRITY"):
        tartanair.verify_files(tmp_path, {"files": [row]})


def test_synthetic_smoke_cannot_enter_formal_training():
    """功能：明确合成接口数据不成为飞行示范；输入：烟测语料；输出：正式模式拒绝。"""
    rows = evaluate_stages.contract_cases()
    with pytest.raises(ValueError, match="LABEL_EVIDENCE"):
        train_classifier.validate_corpus(rows)
    assert train_classifier.validate_corpus(rows, smoke=True) == rows


def test_task_group_split_leakage_rejected():
    """功能：同任务不同帧不能跨集合；输入：被篡改划分；输出：拒绝。"""
    rows = evaluate_stages.contract_cases()
    rows[1]["split"] = "test" if rows[0]["split"] != "test" else "train"
    with pytest.raises(ValueError, match="GROUP_LEAKAGE"):
        train_classifier.validate_corpus(rows, smoke=True)


def test_oversize_log_line_does_not_corrupt_next_record(tmp_path):
    """功能：大行有界跳过且保留下一条；输入：超限行加正常行；输出：一个失败一个成功。"""
    path = tmp_path / "rows.jsonl"
    path.write_bytes(b"x" * (5 * 1024**2) + b'\n{"ok": true}\n')
    result = list(evaluate_stages.rows(path))
    assert result == [(1, None, "row-too-large"), (2, {"ok": True}, None)]
