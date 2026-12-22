"""Share sealed inputs, never editable sources. The disposable index owns no payloads.

Publishers own their new outputs. The map builder edits its drafts by replacing
one name at a time. Each run stays readable without the index or any other run.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
from collections.abc import Iterable
from contextlib import closing, suppress
from pathlib import Path
from uuid import uuid4

_MIN = 16 * 1024
_MEDIA = {
    ".obj",
    ".dae",
    ".stl",
    ".glb",
    ".gltf",
    ".ply",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".mtl",
    ".sdf",
    ".tif",
    ".bmp",
}
_MAP_DATA = {
    "semantic.json",
    "navigation-graph.json",
    "traversability.json",
    "collision-primitives.json",
}
_TESTS = {"aircraft", "compatibility", "scenes", "software"}
_SKIP = (OSError, ValueError, sqlite3.Error, OverflowError)


def _plain(path: Path) -> os.stat_result:
    for part in (path, *path.parents):
        s = part.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x400:
            raise ValueError("redirected storage")
    return path.lstat()


def _scope(
    output: Path, profile: Path | None, wheels: bool, *, draft: bool = False
) -> tuple[Path, Path] | None:
    if ".." in output.parts or any(p.casefold() == "release-staging" for p in output.parts):
        return None
    for parent in output.parents:
        if parent.name != "DroneDream-Workspace":
            continue
        parts = output.relative_to(parent).parts
        if not (parent / "AGENTS.md").is_file():
            break
        if draft and parts[:3] == ("Models", "training", "photos"):
            return parent / "Models", parent / "Caches" / "photos.db"
        if len(parts) >= 3 and (
            (not wheels and parts[0] == "TestRuns" and parts[1] in _TESTS)
            or (wheels and parts[0] == "Build" and parts[1] != "Release-Staging")
            or (draft and parts[0] == "Build" and "prepared-maps" in parts)
        ):
            return parent / parts[0], parent / "Caches" / "reuse.db"
        break
    if profile is not None and not wheels and not draft:
        profile = profile.absolute()
        if (
            output.is_relative_to(profile)
            and output != profile
            and output.relative_to(profile).parts[0] in {"asset-versions", "asset-qualifications"}
        ):
            return profile, profile / "reuse.db"
    return None


def _relative(root: Path, path: Path, kind: str) -> str:
    parts = path.relative_to(root).parts
    if not parts or any(
        p in (".", "..", ".git", "node_modules", ".venv", "Trash", "Release-Staging")
        or ":" in p
        or p.endswith((" ", "."))
        for p in parts
    ):
        raise ValueError("outside storage")
    if kind == "wheel":
        eligible = parts[-3:-1] == ("runtime", "wheels") and path.suffix == ".whl"
    elif kind == "archive":
        eligible = (
            parts[-2:] in (("inputs", "map.ddpkg"), ("inputs", "vehicle.ddpkg"))
            and "asset-qualifications" in parts
        )
    elif kind == "draft" and root.name == "Models":
        eligible = (
            len(parts) == 5
            and parts[:2] == ("training", "photos")
            and parts[3] in {"images", "images_4"}
            and path.suffix.lower() in {".jpg", ".jpeg"}
        )
    elif kind == "draft":
        folders = {part.casefold() for part in parts[:-1]}
        eligible = (
            (
                "prepared-maps" in parts
                or (root.name == "TestRuns" and "candidate" in parts)
                or (
                    root.name == "TestRuns" and parts[:2] == ("scenes", "ground") and "map" in parts
                )
            )
            and not {
                "normalized",
                "asset-versions",
                "asset-qualifications",
                "app-store",
                "citymaps",
                "photoscenes",
                "extracted",
            }.intersection(folders)
            and (
                path.name in _MAP_DATA
                or (
                    "gazebo" in parts
                    and path.suffix.lower() in {".obj", ".dae", ".stl", ".jpg", ".png", ".ply"}
                )
            )
        )
    elif kind == "asset":
        media = path.suffix.lower() in _MEDIA
        eligible = (
            ("normalized" in parts and (media or path.name in _MAP_DATA))
            or (media and "camera-profile" in parts and "meshes" in parts)
            or (
                media
                and "runtime-world" in parts
                and path.suffix.lower() != ".sdf"
                and bool({"materials", "meshes", "media", "textures"}.intersection(parts))
            )
        )
    else:
        eligible = False
    if not eligible:
        raise ValueError("not an immutable input")
    return path.relative_to(root).as_posix()


def _access(path: Path, s: os.stat_result) -> bytes:
    """Never merge files with different permissions or additional streams."""
    if os.name != "nt":
        if not hasattr(os, "listxattr") or os.listxattr(path):
            raise ValueError("extended attributes")
        return f"{s.st_uid}:{s.st_gid}:{s.st_mode & ~0o222}".encode()
    if s.st_file_attributes & ~(0x1 | 0x20 | 0x80 | 0x800):
        raise ValueError("special file")
    return _windows_access(path)


def _windows_access(path: Path) -> bytes:
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    name = "\\\\?\\" + str(path)
    desc = ctypes.create_string_buffer(32768)
    size = w.DWORD()
    if not security.GetFileSecurityW(name, 7, desc, len(desc), ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    with path.open("rb") as f:
        import msvcrt

        handle = w.HANDLE(msvcrt.get_osfhandle(f.fileno()))
        streams = ctypes.create_string_buffer(4096)
        if not kernel.GetFileInformationByHandleEx(handle, 7, streams, len(streams)):
            raise ctypes.WinError(ctypes.get_last_error())
        length = int.from_bytes(streams.raw[4:8], "little")
        if streams.raw[:4] != bytes(4) or streams.raw[24 : 24 + length] != "::$DATA".encode(
            "utf-16le"
        ):
            raise ValueError("named streams")
        ios, ea = ctypes.create_string_buffer(24), w.DWORD()
        status = ctypes.WinDLL("ntdll").NtQueryInformationFile(handle, ios, ctypes.byref(ea), 4, 7)
        if status or ea.value:
            raise ValueError("extended attributes")
    return desc.raw[: size.value]


def unlink_input(path: Path) -> None:
    """Unlink one name without changing permissions on surviving links."""
    try:
        path.unlink()
        return
    except PermissionError:
        if os.name != "nt" or not stat.S_ISREG(_plain(path).st_mode):
            raise
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = w.HANDLE
    handle = w.HANDLE(
        kernel.CreateFileW("\\\\?\\" + str(path.absolute()), 0x10000, 7, None, 3, 0x00200000, None)
    )
    if handle.value == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # FileDispositionInfoEx: DELETE | POSIX_SEMANTICS | IGNORE_READONLY_ATTRIBUTE
        flags = w.DWORD(0x13)
        if not kernel.SetFileInformationByHandle(handle, 21, ctypes.byref(flags), 4):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)


def remove_tree(path: Path) -> None:
    """Use only after the caller has retired an owned version or qualification."""

    def retry(function, target, error):
        if function not in (os.unlink, os.remove) or not isinstance(error[1], PermissionError):
            raise error[1]
        unlink_input(Path(target))

    shutil.rmtree(path, onerror=retry)


def _hash(path: Path, expected: os.stat_result) -> str:
    with path.open("rb") as file:
        if not os.path.samestat(expected, os.fstat(file.fileno())):
            raise ValueError("file changed")
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        final = os.fstat(file.fileno())
    if (
        not os.path.samestat(final, path.lstat())
        or final.st_size != expected.st_size
        or final.st_mtime_ns != expected.st_mtime_ns
    ):
        raise ValueError("file changed")
    return digest


def _identity(s: os.stat_result) -> str:
    return f"{s.st_dev}:{s.st_ino}:{s.st_mtime_ns}"


def _matches_hint(s: os.stat_result, identity: object) -> bool:
    if _identity(s) == identity:
        return True
    # On Windows CPython 3.11 records a 32-bit volume serial, 3.12 the full
    # 64-bit value. Accept the short form only for index lookup. _link still
    # checks both live stat results, access rights and the complete digest.
    if os.name != "nt" or not isinstance(identity, str):
        return False
    volume, _, rest = identity.partition(":")
    if rest != f"{s.st_ino}:{s.st_mtime_ns}" or not re.fullmatch(r"[1-9][0-9]{0,19}|0", volume):
        return False
    short, full = sorted((s.st_dev, int(volume)))
    return (1 << 32) <= full < (1 << 64) and short == (full & 0xFFFFFFFF)


def _link(source: Path, target: Path, current: os.stat_result, digest: str, size: int) -> bool:
    previous = _plain(source)
    if (
        not stat.S_ISREG(previous.st_mode)
        or previous.st_mode & 0o222
        or previous.st_size != size
        or previous.st_dev != current.st_dev
        or (getattr(previous, "st_file_attributes", 0) ^ getattr(current, "st_file_attributes", 0))
        & 0x800
        or previous.st_nlink >= 900
        or _access(source, previous) != _access(target, current)
    ):
        return False
    # Never remove the new independent file until its replacement is verified.
    temp = target.with_name(f".reuse-{uuid4().hex}")
    os.link(source, temp, follow_symlinks=False)
    try:
        if (
            not os.path.samestat(_plain(temp), previous)
            or _hash(temp, previous) != digest
            or _identity(_plain(target)) != _identity(current)
        ):
            return False
        os.replace(temp, target)
        return True
    finally:
        if temp.exists() and os.path.samestat(temp.lstat(), previous):
            unlink_input(temp)


def _sources(db: sqlite3.Connection, root: Path, kind: str, digest: str):
    records = db.execute(
        "SELECT path,identity FROM refs WHERE digest=? ORDER BY rowid DESC LIMIT 4",
        (f"{kind}:{digest}",),
    ).fetchall()
    for hint, identity in records:
        if not isinstance(hint, str) or len(hint) > 4096 or "\x00" in hint:
            continue
        source = root / hint
        with suppress(*_SKIP):
            if _relative(root, source, kind) == hint and _matches_hint(_plain(source), identity):
                yield source


def _check_index(index: Path) -> None:
    _plain(index.parent)
    for suffix in ("", "-wal", "-shm", "-journal"):
        side = index.with_name(index.name + suffix)
        if os.path.lexists(side):
            s = _plain(side)
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                raise ValueError("redirected index")


def link_member(
    target: Path, digest: str, size: int, profile: Path | None, *, kind: str = "asset"
) -> bool:
    """Only for verified package members or exact bytes supplied by the map builder."""
    if size < _MIN:
        return False
    target = target.absolute()
    try:
        scope = _scope(target.parent, profile, False, draft=kind == "draft")
        if not scope:
            return False
        root, index = scope
        _relative(root, target, kind)
        if not index.is_file():
            return False
        _plain(target.parent)
        _check_index(index)
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            sources = list(_sources(db, root, kind, digest))
    except _SKIP:
        return False
    if not sources:
        return False
    # Reserve a new name exclusively. Its inherited ACL must match the shared input.
    target.touch(exist_ok=False)
    current = _plain(target)
    for source in sources:
        with suppress(*_SKIP):
            if _link(source, target, current, digest, size):
                return True
    if not os.path.samestat(current, _plain(target)) or target.stat().st_size:
        raise ValueError("ASSET_VERSION_FILE_CHANGED")
    target.unlink()
    return False


def _register(db: sqlite3.Connection, root: Path, target: Path, kind: str, digest: str) -> int:
    relative = _relative(root, target, kind)
    s = _plain(target)
    if not stat.S_ISREG(s.st_mode) or s.st_size < _MIN or s.st_mode & 0o7000:
        return 0
    existing = not s.st_mode & 0o222 and s.st_nlink > 1
    if not existing and (s.st_nlink != 1 or not s.st_mode & stat.S_IWUSR):
        return 0
    actual = digest if existing else _hash(target, s)
    if not actual or (digest and actual != digest):
        return 0
    # One short transaction per digest. Other processes can safely miss the cache.
    key = f"{kind}:{actual}"
    with db:
        db.execute("BEGIN IMMEDIATE")
        shared = False
        for source in _sources(db, root, kind, actual):
            if source == target:
                continue
            with suppress(*_SKIP):
                if existing and source.samefile(target):
                    shared = True
                    break
                if not existing and _link(source, target, s, actual, s.st_size):
                    shared = True
                    break
        if not shared:
            if existing or _identity(_plain(target)) != _identity(s) or target.stat().st_nlink != 1:
                return 0
            _access(target, s)
            target.chmod(stat.S_IMODE(s.st_mode) & ~0o222)
            if target.stat().st_mode & 0o222:
                target.chmod(stat.S_IMODE(s.st_mode))
                return 0
        db.execute(
            "INSERT OR REPLACE INTO refs VALUES (?, ?, ?)",
            (key, relative, _identity(target.stat())),
        )
        db.execute(
            "DELETE FROM refs WHERE digest=? AND rowid NOT IN "
            "(SELECT rowid FROM refs WHERE digest=? ORDER BY rowid DESC LIMIT 4)",
            (key, key),
        )
    return s.st_size if shared else 0


def reuse(
    output: Path,
    files: Iterable[tuple[Path, str]],
    *,
    profile: Path | None = None,
    kind: str = "asset",
) -> int:
    """Only newly created frozen outputs. Failure leaves usable independent files."""
    output = output.absolute()
    saved = 0
    try:
        scope = _scope(output, profile, kind == "wheel", draft=kind == "draft")
        if not scope:
            return 0
        root, index = scope
        _plain(output)
        _check_index(index)
        with closing(sqlite3.connect(index, timeout=0.25)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute(
                "CREATE TABLE IF NOT EXISTS refs(digest TEXT, path TEXT PRIMARY KEY, identity TEXT)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS by_digest ON refs(digest)")
            for file, digest in files:
                path = file.absolute()
                if not path.is_relative_to(output):
                    continue
                with suppress(*_SKIP):
                    saved += _register(db, root, path, kind, digest)
            with db:
                db.execute(
                    "DELETE FROM refs WHERE rowid IN "
                    "(SELECT rowid FROM refs ORDER BY rowid DESC LIMIT -1 OFFSET 32768)"
                )
    except _SKIP:
        pass
    return saved


def _replace_draft(temp: Path, target: Path, old: os.stat_result) -> None:
    """Replace just this directory entry. Never chmod a shared Windows inode."""
    if os.name != "nt" or old.st_mode & 0o222:
        os.replace(temp, target)
        return
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = w.HANDLE
    name = str(target).encode("utf-16-le")

    class Rename(ctypes.Structure):
        _fields_ = [
            ("flags", w.DWORD),
            ("base", w.HANDLE),
            ("length", w.DWORD),
            ("name", ctypes.c_char * (len(name) + 2)),
        ]

    # FileRenameInfoEx: replace existing, POSIX semantics, ignore the target's read-only bit.
    data = Rename(0x43, None, len(name))
    ctypes.memmove(ctypes.addressof(data) + Rename.name.offset, name, len(name))
    handle = w.HANDLE(
        kernel.CreateFileW("\\\\?\\" + str(temp), 0x10000, 7, None, 3, 0x00200000, None)
    )
    if handle.value == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.SetFileInformationByHandle(
            handle, 22, ctypes.byref(data), ctypes.sizeof(data)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)


def write_map(target: Path, data: bytes | Path) -> None:
    """Publish a map draft or rectified training view, replacing only the edited name."""
    target = Path(target).absolute()
    scope = _scope(target.parent, None, False, draft=True)
    draft = False
    if scope:
        with suppress(ValueError):
            _relative(scope[0], target, "draft")
            draft = True
    if not draft:
        # Ordinary build and release outputs stay independent, even with a read-only source.
        if os.path.lexists(target):
            old = target.lstat()
            if old.st_nlink > 1 or not stat.S_ISREG(old.st_mode):
                raise ValueError("MAP_OUTPUT_NOT_PRIVATE")
        if isinstance(data, Path):
            shutil.copyfile(data, target)
        else:
            target.write_bytes(data)
        return

    _plain(target.parent)
    old = _plain(target) if os.path.lexists(target) else None
    if old and not stat.S_ISREG(old.st_mode):
        raise ValueError("MAP_OUTPUT_NOT_REGULAR")
    if isinstance(data, Path):
        source = _plain(data.absolute())
        if not stat.S_ISREG(source.st_mode):
            raise ValueError("MAP_SOURCE_NOT_REGULAR")
        digest, size = _hash(data, source), source.st_size
    else:
        digest, size = hashlib.sha256(data).hexdigest(), len(data)
    if old and old.st_size == size and _hash(target, old) == digest:
        return
    if old is None and link_member(target, digest, size, None, kind="draft"):
        reuse(target.parent, [(target, digest)], kind="draft")
        return

    temp = target.with_name(f".draft-{uuid4().hex}") if old else target
    created = None
    try:
        with temp.open("xb") as out:
            created = os.fstat(out.fileno())
            if isinstance(data, Path):
                with data.open("rb") as src:
                    shutil.copyfileobj(src, out, 1024 * 1024)
            else:
                out.write(data)
        ready = _plain(temp)
        if (
            not os.path.samestat(ready, created)
            or ready.st_nlink != 1
            or _hash(temp, ready) != digest
        ):
            raise ValueError("MAP_DRAFT_CHANGED")
        if old:
            if _identity(old) != _identity(_plain(target)) or _access(target, old) != _access(
                temp, ready
            ):
                raise ValueError("MAP_OUTPUT_CHANGED")
            _replace_draft(temp, target, old)
        created = None
    finally:
        if created and os.path.lexists(temp) and os.path.samestat(created, temp.lstat()):
            temp.unlink()
    if size >= _MIN:
        reuse(target.parent, [(target, digest)], kind="draft")


def reuse_wheels(runtime: Path) -> int:
    """Read the generated development manifest, never a release package."""
    manifest = runtime / "runtime-manifest.json"
    _plain(manifest)
    data = json.loads(manifest.read_bytes())
    if data.get("development_only") is not True:
        return 0
    files = []
    for entry in data["files"]:
        if not re.fullmatch(r"wheels/[a-zA-Z0-9_.+-]+\.whl", entry["path"]):
            continue
        wheel = runtime / entry["path"]
        if _plain(wheel).st_size == entry["bytes"] and re.fullmatch(
            "[a-f0-9]{64}", entry["sha256"]
        ):
            files.append((wheel, entry["sha256"]))
    return reuse(runtime, files, kind="wheel")


if __name__ == "__main__":
    print(f"REUSED_WHEEL_BYTES={reuse_wheels(Path(sys.argv[1]))}")
