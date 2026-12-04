import concurrent.futures
import json
import urllib.request

import cv2
from haining_paths import CACHE

p = CACHE / "video/new-year.mp4.part"
release = p.with_suffix("")
total = 208246554
if release.exists():
    raise SystemExit()
meta = json.loads((CACHE / "video-candidates.json").read_text(encoding="utf-8-sig"))[-1]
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


start = p.stat().st_size
size = 256 * 1024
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
