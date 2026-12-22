"""Explicit Windows drive-path mapping for the managed WSL runtime."""

import re
from pathlib import Path, PurePosixPath, PureWindowsPath


# 功能：
#   1. 将已经解析的普通盘符路径及 Windows 扩展长度盘符路径映射到 WSL /mnt。
#   2. 拒绝 UNC、设备命名空间、相对路径、残留父目录和数据流，不猜测其挂载位置。
# 输入：
#   path：已经解析的 Windows 绝对路径，允许 \\?\ 盘符前缀。
# 输出：
#   mapped：保留文件名、空格及 Unicode 的 WSL 绝对路径，命令调用方仍负责 shell 引用。
def windows_drive_path_to_wsl(path: str | PureWindowsPath) -> str:
    windows = PureWindowsPath(path)
    drive = windows.drive
    # Rust canonicalize 会保留扩展长度前缀；只识别盘符前缀，不将 UNC 或设备路径伪装为盘符。
    if drive.startswith("\\\\?\\"):
        drive = drive[4:]
    if not re.fullmatch(r"[A-Za-z]:", drive) or windows.root != "\\":
        raise ValueError("WINDOWS_PATH_CANNOT_MAP_TO_WSL")
    components = windows.parts[1:]
    if any(
        part == ".." or ":" in part or any(ord(char) < 32 for char in part) for part in components
    ):
        raise ValueError("WINDOWS_PATH_CANNOT_MAP_TO_WSL")
    mapped = f"/mnt/{drive[0].lower()}/" + "/".join(components)
    return mapped


def _mount_field(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), value)


def mounted_drive_path(value: str) -> Path:
    """Resolve a frozen Windows path inside the executing Linux mount namespace."""
    standard = PurePosixPath(windows_drive_path_to_wsl(value))
    _, _, drive, *parts = standard.parts
    relative = PurePosixPath("/", *parts)
    # A container may bind a subtree of a drive under a different name. Never
    # search by plugin ID, user name or directory suffix, or trust stale copies.
    candidates = set()
    mounts = []
    with Path("/proc/self/mountinfo").open(encoding="utf-8", errors="surrogateescape") as stream:
        for line in stream:
            left, _, right = line.partition(" - ")
            fields = left.split()
            fs = right.split()
            if len(fields) < 5 or len(fs) < 3:
                continue
            mount = PurePosixPath(_mount_field(fields[4]))
            mounts.append(mount)
            if fs[0] not in {"9p", "drvfs"}:
                continue
            if fs[0] == "9p" and "aname=drvfs;" not in fs[2]:
                continue
            if _mount_field(fs[1]).lower() != drive + ":\\":
                continue
            root = PurePosixPath(_mount_field(fields[3]))
            if relative.is_relative_to(root):
                candidates.add((mount, mount / relative.relative_to(root)))
    paths = {
        path for base, path in candidates
        if mounts.count(base) == 1 and not any(
            m != base and m.is_relative_to(base) and path.is_relative_to(m) for m in mounts
        )
    }
    if standard in paths:
        return Path(standard)
    if len(paths) != 1:
        raise ValueError("PLUGIN_DRIVE_AMBIGUOUS" if paths else "PLUGIN_DRIVE_NOT_MOUNTED")
    return Path(paths.pop())
