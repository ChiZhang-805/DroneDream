"""Read a bounded, georeferenced imagery mosaic for this local Gazebo study."""

import concurrent.futures
import io
import json
import math
import urllib.request

from campus_geometry import load
from haining_paths import ASSETS
from PIL import Image
from pyproj import Transformer


def fetch():
    campus, _, _, origin = load()
    R = 6378137.0
    z = 18
    n = 2**z
    size = 2 * math.pi * R / n
    transform = Transformer.from_crs(4326, 3857, always_xy=True)
    ox, oy = transform.transform(*origin)
    padding = 85
    lo, bot, hi, top = campus.bounds
    meter = 1 / math.cos(math.radians(origin[1]))
    def tile_x(x):
        return int((math.pi * R + ox + x * meter) / size)
    def tile_y(y):
        return int((math.pi * R - oy - y * meter) / size)
    x0, x1 = tile_x(lo - padding), tile_x(hi + padding)
    y0, y1 = tile_y(top + padding), tile_y(bot - padding)
    out = Image.new("RGB", ((x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256))
    base = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer"

    def tile(xy):
        x, y = xy
        with urllib.request.urlopen(f"{base}/tile/{z}/{y}/{x}", timeout=18) as response:
            img = Image.open(io.BytesIO(response.read())).convert("RGB")
        if img.size != (256, 256):
            raise ValueError(img.size)
        return x, y, img

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for x, y, img in pool.map(
            tile, [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
        ):
            out.paste(img, ((x - x0) * 256, (y - y0) * 256))
    out.save(ASSETS / "campus-aerial.jpg", quality=96)
    meta = dict(
        source=base,
        zoom=z,
        west=x0 * size - math.pi * R,
        north=math.pi * R - y0 * size,
        projected_m_per_pixel=size / 256,
        width=out.width,
        height=out.height,
        attribution=(
            'Esri World Imagery and its imagery providers; local study only. Acquisition '
            'date not verified.'
        ),
    )
    (ASSETS / "campus-aerial.json").write_text(json.dumps(meta, indent=2))
    out.thumbnail((900, 800))
    out.save(ASSETS / "campus-aerial-overview.jpg")
    print(out.size, meta)


if __name__ == "__main__":
    fetch()
