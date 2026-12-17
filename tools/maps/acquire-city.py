"""Resume a large public city archive using bounded HTTP ranges.

Checks the publisher's checksum before exposing the completed archive. Partial
data and its progress remain in the caller's workspace cache, never Runtime.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import threading
import time
from pathlib import Path

import requests


def acquire(url, target, size, md5, workers=4):
    target = Path(target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    progress = target.with_suffix(target.suffix + ".ranges.json")
    block = 16 * 1024 * 1024
    identity = {"url": url, "bytes": size, "md5": md5, "block_bytes": block}
    complete = set()
    if progress.exists() and partial.exists():
        saved = json.loads(progress.read_text())
        if any(saved[key] != value for key, value in identity.items()):
            raise ValueError("Partial archive belongs to a different source")
        complete.update(saved["complete"])
    elif target.exists():
        if target.stat().st_size == size:
            with target.open("rb") as stream:
                actual = hashlib.file_digest(stream, "md5").hexdigest()
            if actual == md5:
                return
            raise ValueError("Existing archive differs from publisher checksum")
        # Adopt an interrupted sequential download, retaining complete ranges.
        complete.update(range(target.stat().st_size // block))
        target.rename(partial)
    with partial.open("r+b" if partial.exists() else "wb") as stream:
        stream.truncate(size)

    def save_progress():
        staged = progress.with_suffix(".tmp")
        staged.write_text(json.dumps({**identity, "complete": sorted(complete)}) + "\n")
        staged.replace(progress)

    save_progress()
    cooldown_until = 0.
    cooldown_lock = threading.Lock()
    local = threading.local()

    def fetch(index):
        nonlocal cooldown_until
        first, last = index * block, min(size, (index + 1) * block) - 1
        if not hasattr(local, "session"):
            local.session = requests.Session()
        for attempt in range(3):
            try:
                while time.monotonic() < cooldown_until:
                    time.sleep(max(0, min(10, cooldown_until - time.monotonic())))
                with local.session.get(url, headers={"Range": f"bytes={first}-{last}"},
                                  timeout=(15, 60), stream=True) as response:
                    if response.status_code == 429:
                        delay = response.headers.get("Retry-After", "60")
                        delay = float(delay) if delay.isdigit() else 60.
                        with cooldown_lock:
                            cooldown_until = max(cooldown_until, time.monotonic() + max(60, delay))
                        print("Source rate limit: pausing all archive workers", flush=True)
                    response.raise_for_status()
                    if (response.status_code != 206 or response.headers.get("Content-Range")
                            != f"bytes {first}-{last}/{size}"):
                        raise ValueError("Server did not return the requested archive range")
                    count = 0
                    with partial.open("r+b") as stream:
                        stream.seek(first)
                        for payload in response.iter_content(1024 * 1024):
                            count += len(payload)
                            if count > last - first + 1:
                                raise ValueError("Archive range exceeded its declared size")
                            stream.write(payload)
                    if count != last - first + 1:
                        raise requests.ConnectionError("Incomplete archive range")
                return index
            except requests.RequestException:
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)

    total = (size + block - 1) // block
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
    try:
        jobs = [executor.submit(fetch, i) for i in range(total) if i not in complete]
        for job in concurrent.futures.as_completed(jobs):
            complete.add(job.result())
            save_progress()
            print(f"Archive ranges: {len(complete)}/{total}", flush=True)
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
    with partial.open("rb") as stream:
        actual = hashlib.file_digest(stream, "md5").hexdigest()
    if actual != md5:
        raise ValueError("Archive differs from publisher checksum; partial data retained")
    partial.replace(target)
    print(json.dumps({**identity, "verified": True, "file": str(target)}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bytes", type=int, required=True)
    parser.add_argument("--md5", required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    acquire(args.url, args.output, args.bytes, args.md5, args.workers)
