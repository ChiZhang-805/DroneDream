import math
import sys

import cv2
from haining_paths import CACHE, REVIEW
from PIL import Image, ImageDraw

root = CACHE / "video"
out = REVIEW
cv2.setNumThreads(2)
for name in sys.argv[1:]:
    cap = cv2.VideoCapture(
        str(root / (name + ".mp4")),
        cv2.CAP_FFMPEG,
        [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE],
    )
    fps = cap.get(cv2.CAP_PROP_FPS)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    print(name, fps, n, cap.get(3), cap.get(4), flush=True)
    if not n:
        continue
    indices = range(0, n, max(1, round(fps * 1.25)))
    sheet = Image.new("RGB", (850, math.ceil(len(indices) / 6) * 100))
    draw = ImageDraw.Draw(sheet)
    for j, i in enumerate(indices):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, f = cap.read()
        if ok:
            im = Image.fromarray(cv2.resize(f, (138, 76))[:, :, ::-1])
            x = j % 6 * 141
            y = j // 6 * 100
            sheet.paste(im, (x, y))
            draw.text((x, y + 76), f"{i / fps:.1f}s  #{i}")
    cap.release()
    sheet.save(out / (name + "-shots.jpg"))
