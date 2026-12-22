import concurrent.futures
import json
import urllib.request

import cv2
from haining_paths import ASSETS, WORKSPACE

p = WORKSPACE / "Caches/downloads/haining/new-year.mp4.part"
release = ASSETS / "video/new-year.mp4"
total = 208246554
if release.exists():
    raise SystemExit()
catalog = json.loads((ASSETS / "video-candidates.json").read_text(encoding="utf-8-sig"))
title = "Celebrate the New Year at ZJU's International Campus"
(meta,) = (item for item in catalog if item["title"] == title)
url = "https://www.zju.edu.cn" + meta["video"]


def block(t):
    start, end = t
    for _i in range(3):
        try:
            request = urllib.request.Request(
                url,
                headers={
                    "Range": f"bytes={start}-{end}",
                    "User-Agent": "Mozilla/5.0",
                    "Accept-Encoding": "identity",
                },
            )
            with urllib.request.urlopen(request, timeout=8) as stream:
                if stream.headers.get("Content-Range") != f"bytes {start}-{end}/{total}":
                    raise OSError("wrong source range")
                buf = stream.read()
            if len(buf) == end - start + 1:
                return buf
        except (OSError, TimeoutError) as e:
            print("reconnecting", start, str(e)[:100], flush=True)
    raise OSError(start)


p.parent.mkdir(parents=True, exist_ok=True)
release.parent.mkdir(parents=True, exist_ok=True)
start = p.stat().st_size if p.exists() else 0
if start > total:
    raise ValueError("Cached video exceeds the published size")
size = 256 * 1024
if start:
    # A changed source must not be appended to an older partial download.
    with p.open("rb") as previous:
        for offset in sorted({0, max(0, start - size)}):
            end = min(offset + size, start)
            previous.seek(offset)
            if previous.read(end - offset) != block((offset, end - 1)):
                raise ValueError("Cached video differs from the selected source")
with p.open("ab") as f, concurrent.futures.ThreadPoolExecutor(4) as pool:
    for group in range(start, total, size * 8):
        chunks = [
            (v, min(total, v + size) - 1) for v in range(group, min(total, group + size * 8), size)
        ]
        for buf in pool.map(block, chunks):
            f.write(buf)
        f.flush()
if p.stat().st_size == total:
    cap = cv2.VideoCapture(
        str(p), cv2.CAP_FFMPEG, [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE]
    )
    n = int(cap.get(7))
    cap.set(1, n - 4)
    ok, _ = cap.read()
    cap.release()
    if ok and n > 0 and not release.exists():
        p.rename(release)
        print("complete", n, flush=True)
