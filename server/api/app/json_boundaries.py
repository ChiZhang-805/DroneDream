"""Bound JSON inputs and preserve the byte formats used by evidence and receipts."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path


def canonical_json(value: object) -> str:
    """Compact, sorted JSON for UTF-8 receipts and deterministic comparisons."""
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
    )


def ascii_json(value: object) -> str:
    """Preserve the ASCII escapes used by experience memory identities."""
    return json.dumps(
        value, ensure_ascii=True, allow_nan=False, separators=(",", ":"), sort_keys=True
    )


def canonical_bytes(value: object) -> bytes:
    return canonical_json(value).encode("utf-8")


def json_digest(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def pretty_bytes(value: object) -> bytes:
    """Readable experiment exports use two spaces and exactly one trailing newline."""
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
    return (text + "\n").encode("utf-8")


def json_nesting_within_limit(raw: bytes, maximum_depth: int = 128) -> bool:
    """Return whether braces and brackets stay balanced and within a fixed depth.

    JSON structural bytes are ASCII. Quoted text and escaped quotes are skipped,
    leaving syntax validation and Unicode decoding to the standard parser.
    """
    if maximum_depth < 1:
        raise ValueError("maximum_depth must be positive")
    depth = 0
    in_string = False
    escaped = False
    for byte in raw:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:  # backslash
                escaped = True
            elif byte == 0x22:  # quote
                in_string = False
            continue
        if byte == 0x22:
            in_string = True
        elif byte in {0x5B, 0x7B}:  # [ or {
            depth += 1
            if depth > maximum_depth:
                return False
        elif byte in {0x5D, 0x7D}:  # ] or }
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and not in_string and not escaped


def finite_number(value: object) -> float | None:
    """Read a finite JSON number without treating flags or oversized integers as measurements."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def file_digest(path: Path) -> str:
    """Hash exact bytes of a receipt or its binary inputs without loading the whole file."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
