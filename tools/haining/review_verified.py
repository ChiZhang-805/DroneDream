import json

from haining_paths import CACHE, REVIEW
from PIL import Image, ImageDraw, ImageFont

root = CACHE / "tour-captures/campus/verified"
out = REVIEW
rows = [json.loads(s.read_text(encoding="utf8")) for s in sorted(root.glob("*/source.json"))]
pic = Image.new("RGB", (900, ((len(rows) + 3) // 4) * 145))
draw = ImageDraw.Draw(pic)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 14)
for n, r in enumerate(rows):
    s = r["station"]
    entry = r["records"][len(r["records"]) // 2]
    p = root / str(s["id"]).zfill(3) / entry["file"]
    im = Image.open(p)
    im.thumbnail((223, 119))
    x = n % 4 * 225
    y = n // 4 * 145
    pic.paste(im, (x, y))
    draw.text((x, y + 120), f"{s['id']} {s['label']}", font=font)
pic.save(out / "campus-verified-review.jpg", quality=94)
