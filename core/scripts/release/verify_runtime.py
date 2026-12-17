from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = ROOT / "shared" / "runtime-base.contract.json"


def _git(*arguments: str, cwd: Path = ROOT) -> str:
    completed = subprocess.run(
        ["git", *arguments],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout.strip()


def main() -> int:
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    product = ROOT.parent
    if (contract["source"] != "workspace"
            or Path(_git("rev-parse", "--show-toplevel")).resolve() != product
            or ROOT.name != "core"):
        raise RuntimeError("Runtime and Core must share the product checkout")
    expected_commit = _git("rev-parse", "HEAD", cwd=product)

    verified_bytes = 0
    for entry in contract["source_files"]:
        path = (product / str(entry["path"])).resolve()
        if not path.is_relative_to(product) or path.is_relative_to(ROOT):
            raise RuntimeError("Invalid Runtime path")
        # These are text inputs; bind Git LF bytes across Windows checkout policies.
        payload = path.read_bytes().replace(b"\r\n", b"\n")
        if len(payload) != int(entry["bytes"]):
            raise RuntimeError(f"Runtime Base source size drifted: {entry['path']}")
        if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"Runtime Base source hash drifted: {entry['path']}")
        verified_bytes += len(payload)

    keyring_path = product / "runtime" / "installer" / "release-keys.json"
    keyring = json.loads(keyring_path.read_text(encoding="utf-8"))
    matching_keys = [
        key
        for key in keyring.get("keys", [])
        if key.get("keyId") == contract["trusted_key_id"]
        and key.get("algorithm") == "Ed25519"
        and key.get("status") == "active"
        and key.get("usage") == "runtime-release"
    ]
    if len(matching_keys) != 1:
        raise RuntimeError("Runtime Base trusted Ed25519 key is missing or ambiguous")

    desktop_library = (
        ROOT / "app" / "desktop" / "src-tauri" / "src" / "lib.rs"
    ).read_text(encoding="utf-8")
    for entry in contract["source_files"]:
        if not str(entry["path"]).endswith(".rs"):
            continue
        if str(entry["path"]) not in desktop_library:
            raise RuntimeError(
                f"Runtime Base source is not wired into the desktop: {entry['path']}"
            )

    build_script = (ROOT / "app" / "desktop" / "src-tauri" / "build.rs").read_text(
        encoding="utf-8"
    )
    if str(contract["release_manifest_url"]) not in build_script:
        raise RuntimeError("Desktop Runtime Base release manifest URL drifted")

    print(
        json.dumps(
            {
                "status": "ok",
                "source_commit": expected_commit,
                "verified_files": len(contract["source_files"]),
                "verified_bytes": verified_bytes,
                "trusted_key_id": contract["trusted_key_id"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
