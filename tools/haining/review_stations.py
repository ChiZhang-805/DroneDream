import json

from haining_paths import CACHE, REVIEW
from PIL import Image, ImageDraw, ImageFont

root = CACHE / "tour-captures/campus"
data = json.loads((root / "views.json").read_text("utf8"))
groups = {}
for r in data:
    groups.setdefault(r["scene"], []).append(r)
num = len(groups)
pic = Image.new("RGB", (800, ((num + 3) // 4) * 120), "#25323d")
d = ImageDraw.Draw(pic)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 12)
for n, (i, rows) in enumerate(groups.items()):
    r = rows[-1]
    im = Image.open(root / r["file"]).convert("RGB")
    im.thumbnail((197, 93))
    x = n % 4 * 200
    y = n // 4 * 120
    pic.paste(im, (x, y))
    d.text((x + 3, y + 94), f"{i} {r['label'][:15]}", font=font, fill="white")
pic.save(REVIEW / "campus-survey-review.jpg", quality=90)
