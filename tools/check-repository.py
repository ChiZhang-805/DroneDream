#!/usr/bin/env python3
"""Fast, dependency-free repository hygiene checks.

This check deliberately inspects project-owned inputs rather than generated
build output.  It is suitable for both local worktrees and a clean CI checkout.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
IGNORED_PARTS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "coverage",
    "dist",
    "htmlcov",
    "node_modules",
    "site-dist",
    "target",
}
TEXT_NAMES = {
    ".dockerignore",
    ".env.example",
    ".gitattributes",
    ".gitignore",
    "Dockerfile",
    "LICENSE",
}
MARKDOWN_LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
# Match whole labels. Aircraft identifiers, 3D formats and animation frames
# contain meaningful numbers and remain valid.
REVISION_NAME = re.compile(
    r"(?i)(?:^|[._ -])(?:"
    r"(?:19|20)\d{2}[-_.]?(?:0[1-9]|1[012])[-_.]?(?:0[1-9]|[12]\d|3[01])(?:T?\d{6}Z?)?"
    r"|(?:v|rev|r)\d+(?:\.\d+)*|\d+\.\d+\.\d+"
    r"|(?:sha(?:1|256)?[-_.]?)?[a-f0-9]{7,64}|final|latest|backup"
    r")(?=$|[._ -])"
)


def revision_name(path: Path) -> str | None:
    for index, part in enumerate(path.parts):
        # The two database migration tools use ordered revision identifiers.
        if index == len(path.parts) - 1 and (
            (path.parent.as_posix() == "server/database/migrations" and path.suffix == ".sql")
            or (path.parent.as_posix() == "server/api/alembic/versions" and path.suffix == ".py")
        ):
            continue
        if REVISION_NAME.search(part):
            return part
    return None


SECRET_PATTERNS = {
    "PEM private key": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"
        r"\s+[A-Za-z0-9+/=\r\n]{64,}"
    ),
    "Alibaba Cloud AccessKey": re.compile(r"\bLTAI[A-Za-z0-9]{12,}\b"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(?:ghp|github_pat)_[A-Za-z0-9_]{20,}\b"),
    "OpenAI API key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"),
}
SECRET_SENTINELS = ("sk-contract-persistence-test",)


PUBLIC_TEXT_SUFFIXES = {
    ".css",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".jsx",
    ".md",
    ".ps1",
    ".py",
    ".sdf",
    ".sh",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
TEXT_SUFFIXES = PUBLIC_TEXT_SUFFIXES | {
    ".cjs",
    ".conf",
    ".mjs",
    ".nsh",
    ".rs",
    ".service",
}
EXPERIMENT_SEQUENCE_LABEL = re.compile(r"(?i)(?<![a-z0-9$])r[0-9]{1,3}(?![a-z0-9])")
VISIBLE_REVISION_LABEL = re.compile(r"R\{[^}\n]*revision")
VISIBLE_INTERNAL_VERSION_EXPRESSION = re.compile(
    r"(?i)(?:>\s*|·\s*)v\{[^}\n]*(?:plugin|template|aircraft|mapPack|generated_files|catalog)"
    r"[^}\n]*version[^}\n]*\}"
)
VISIBLE_INTERNAL_VERSION_ROW = re.compile(
    r'(?i)(?:"Version"|"版本")[^\n]*`v\$\{'
    r"(?:aircraft|mapPack|plugin|template|catalog)[^}\n]*version\}"
)
VISIBLE_INTERNAL_VERSION_COPY = re.compile(
    r"(?i)(?:template|scenario|plugin|map|aircraft|vehicle|harness|artifact|catalog)"
    r"[^\n]{0,60}\bv\{\{?version"
)

# These files bind literal names owned by third parties or installer-language
# register syntax. Their numeric tokens are not DroneDream experiment labels.
EXTERNAL_LITERAL_FILES = {
    "tools/check-repository.py",
    "server/api/app/benchmarking/method_inventory.py",
    "server/api/app/benchmarking/pycma.py",
    "apps/desktop/scripts/verify-removal.ps1",
    "apps/desktop/scripts/verify-template.ps1",
    "apps/web/src/features/settings/providers.ts",
}


def _mask_weights(match: re.Match[str]) -> str:
    data = match[1]
    try:
        decoded = base64.b64decode(data, validate=True)
    except binascii.Error:
        return match[0]
    return '""' if base64.b64encode(decoded).decode("ascii") == data else match[0]


def public_label_errors(path: Path, text: str) -> list[str]:
    relative = path.as_posix()
    if relative in EXTERNAL_LITERAL_FILES or path.suffix.lower() not in PUBLIC_TEXT_SUFFIXES:
        return []
    frontend = relative.startswith("apps/web/src/") and path.suffix.lower() in {".ts", ".tsx"}
    # A binary coefficient can spell a revision by chance. Only mask canonical
    # encoded values here. Metadata, JSON keys and secret scans stay intact.
    if path.parent == Path("apps/web/src/features/flight/models") and path.suffix == ".json":
        text = re.sub(r'"([A-Za-z0-9+/]{1024,}={0,2})"(?=\s*[,}\]])', _mask_weights, text)
    violations: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        experiment = EXPERIMENT_SEQUENCE_LABEL.search(line)
        visible_version = frontend and (
            VISIBLE_INTERNAL_VERSION_EXPRESSION.search(line)
            or VISIBLE_INTERNAL_VERSION_ROW.search(line)
            or VISIBLE_INTERNAL_VERSION_COPY.search(line)
        )
        if experiment or VISIBLE_REVISION_LABEL.search(line) or visible_version:
            violations.append(f"{relative}:{number}: internal experiment or component label")
    return violations


def project_files() -> list[Path]:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is required to enumerate repository-owned files")
    result = subprocess.run(  # noqa: S603 - absolute trusted git executable, fixed arguments.
        [git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    paths = [Path(raw.decode("utf-8")) for raw in result.stdout.split(b"\0") if raw]
    return [
        path
        for path in paths
        if not any(part in IGNORED_PARTS for part in path.parts) and (ROOT / path).is_file()
    ]


def is_text(path: Path) -> bool:
    return path.suffix.lower() in TEXT_SUFFIXES or path.name in TEXT_NAMES


def read_utf8_text(path: Path) -> str:
    """Read project text while accepting the optional UTF-8 BOM."""

    return path.read_text(encoding="utf-8-sig", errors="strict")


def probable_secret_names(text: str) -> list[str]:
    """Return secret classes after removing exact non-secret contract sentinels."""

    candidate = text
    for sentinel in SECRET_SENTINELS:
        candidate = candidate.replace(sentinel, "")
    return [name for name, pattern in SECRET_PATTERNS.items() if pattern.search(candidate)]


def markdown_target(raw_target: str) -> str | None:
    target = raw_target.strip()
    if target.startswith("<") and ">" in target:
        target = target[1 : target.index(">")]
    elif " " in target:
        # Markdown permits an optional quoted title after the destination.
        possible_target, possible_title = target.split(" ", 1)
        if possible_title.lstrip().startswith(('"', "'", "(")):
            target = possible_target
    target = unquote(target.split("#", 1)[0]).strip()
    if not target or re.match(r"^(?:[a-z][a-z0-9+.-]*:|#)", target, re.I):
        return None
    return target


def main() -> int:
    errors: list[str] = []
    files = project_files()
    text_files = 0
    json_files = 0
    toml_files = 0
    markdown_files = 0
    relative_links = 0

    casefolded_paths: dict[str, Path] = {}
    for relative_path in files:
        if label := revision_name(relative_path):
            errors.append(f"{relative_path}: use a functional name for {label!r}")
        if relative_path.parts and relative_path.parts[0] == "artifacts":
            errors.append(f"{relative_path}: generated artifacts must not be committed")
        folded = relative_path.as_posix().casefold()
        previous = casefolded_paths.get(folded)
        if previous is not None and previous != relative_path:
            errors.append(f"case-insensitive path collision: {previous} and {relative_path}")
        casefolded_paths[folded] = relative_path

    for relative_path in files:
        absolute_path = ROOT / relative_path
        if not is_text(relative_path):
            continue
        text_files += 1
        try:
            text = read_utf8_text(absolute_path)
        except UnicodeDecodeError as exc:
            errors.append(f"{relative_path}: invalid UTF-8 ({exc})")
            continue
        errors.extend(public_label_errors(relative_path, text))
        if relative_path.suffix == ".py":
            try:
                compile(text, str(relative_path), "exec", dont_inherit=True)
            except SyntaxError as exc:
                errors.append(f"{relative_path}:{exc.lineno}: {exc.msg}")
        if "\ufffd" in text:
            errors.append(f"{relative_path}: contains a Unicode replacement character")
        if "\x00" in text:
            errors.append(f"{relative_path}: contains a NUL byte")
        for secret_name in probable_secret_names(text):
            errors.append(f"{relative_path}: contains a probable {secret_name}")

        if relative_path.suffix.lower() == ".json":
            json_files += 1
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                errors.append(f"{relative_path}:{exc.lineno}:{exc.colno}: invalid JSON ({exc.msg})")

        if relative_path.suffix.lower() == ".toml":
            toml_files += 1
            try:
                tomllib.loads(text)
            except tomllib.TOMLDecodeError as exc:
                errors.append(f"{relative_path}: invalid TOML ({exc})")

        if relative_path.suffix.lower() != ".md":
            continue
        markdown_files += 1
        fence_count = sum(1 for line in text.splitlines() if re.match(r"^\s*```", line))
        if fence_count % 2:
            errors.append(f"{relative_path}: unbalanced fenced code blocks")
        for line_number, line in enumerate(text.splitlines(), start=1):
            for match in MARKDOWN_LINK.finditer(line):
                target = markdown_target(match.group(1))
                if target is None:
                    continue
                relative_links += 1
                candidate = (absolute_path.parent / target).resolve()
                try:
                    candidate.relative_to(ROOT)
                except ValueError:
                    errors.append(
                        f"{relative_path}:{line_number}: local link escapes "
                        f"the repository: {target}"
                    )
                    continue
                if not candidate.exists():
                    errors.append(
                        f"{relative_path}:{line_number}: missing local link target: {target}"
                    )

    print(
        "Repository hygiene: "
        f"{len(files)} files, {text_files} text files, {json_files} JSON files, "
        f"{toml_files} TOML files, "
        f"{markdown_files} Markdown files, {relative_links} local links"
    )
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(f"Repository hygiene failed with {len(errors)} error(s).", file=sys.stderr)
        return 1
    print("Repository hygiene passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
