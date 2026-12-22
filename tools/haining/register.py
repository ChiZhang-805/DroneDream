"""Tie local photo splats to the Haining metre grid. No flight authority."""

import hashlib
import json
import struct
import zipfile

import numpy as np
from haining_paths import STUDY

campus = STUDY / "gazebo/grounds"


def controls(name):
    # Correspondences picked on the first and last undissolved video frames.
    # Measurements below are (u,v) in the two indicated review crops.
    if name == "belfry":
        pixels = [
            [331, 38, 261, 47],
            [190, 321, 107, 320],
            [239, 318, 218, 315],
            [495, 319, 430, 319],
            [373, 397, 332, 391],
            [200, 394, 149, 390],
            [365, 810, 329, 781],
            [196, 779, 145, 765],
            [219, 710, 208, 696],
            [506, 697, 451, 669],
            [169, 650, 86, 648],
        ]
        # OSM way 549895309 and dimensions used by build_campus.
        points = [
            [0, 0, 57],
            [4.76, -4.76, 45.23],
            [4.76, 4.76, 45.23],
            [-4.76, 4.76, 45.23],
            [0, 5.06, 44.71],
            [5.06, 0, 44.71],
            [0, 5.24, 30.65],
            [5.24, 0, 30.65],
            [5.3, 5.3, 34.48],
            [-5.3, 5.3, 34.48],
            [5.3, -5.3, 34.48],
        ]
        return (
            np.reshape(pixels, (-1, 2, 2)) * 2 + [1660, 0],
            np.array(points) + [-0.678, -0.541, 0],
            [4, 5, 8],
            2.5,
        )
    if name == "shore":
        # Western clock face across the lake. Local x in each 340x980 crop.
        pixels = [
            [174, 53, 194, 44],
            [84, 191, 104, 181],
            [217, 186, 241, 176],
            [253, 217, 270, 209],
            [146, 441, 169, 433],
            [242, 450, 265, 446],
            [70, 386, 91, 378],
            [225, 384, 249, 375],
            [263, 406, 282, 399],
            [151, 873, 171, 866],
            [150, 936, 172, 934],
            [146, 804, 170, 800],
        ]
        points = [
            [0, 0, 57],
            [-4.76, 4.76, 45.23],
            [-4.76, -4.76, 45.23],
            [4.76, -4.76, 45.23],
            [-5.24, 0, 30.65],
            [0, -5.24, 30.65],
            [-5.30, 5.30, 34.48],
            [-5.30, -5.30, 34.48],
            [5.30, -5.30, 34.48],
            [-5.06, 0, 4.2],
            [-5.06, 0, 0],
            [-5.06, 0, 8.56],
        ]

        return (
            np.reshape(pixels, (-1, 2, 2)) + [1280, 190],
            np.array(points) + [-0.678, -0.541, 0],
            [4, 7, 11],
            2.5,
        )
    if name != "qier":
        raise ValueError("No surveyed landmark correspondence")
    pixels = [
        [190, 256, 170, 254],
        [244, 249, 217, 248],
        [295, 244, 269, 242],
        [349, 237, 322, 235],
        [406, 231, 381, 231],
        [466, 227, 440, 227],
        [527, 222, 502, 224],
        [596, 220, 566, 222],
        [660, 218, 630, 220],
        [717, 218, 687, 221],
        [769, 219, 749, 221],
        [814, 221, 798, 223],
        [855, 223, 843, 225],
        [891, 225, 882, 228],
        [925, 226, 917, 230],
    ]
    # Only the west opening centres are local ties. The far skyline is
    # unsuitable for scale estimation. Do not project vehicles onto it.
    f = (np.arange(15) + 0.5) / 15
    points = np.c_[-213.33 - 0.627 * f, 45.167 - 179.075 * f, 0.95 + 2.1 * np.sin(np.pi * f)]
    return np.reshape(pixels, (-1, 2, 2)) * 4 + [0, 600], points, [1, 4, 7, 10, 13], 9.0


def arch_tracks(images, endpoints):
    """Track each fixed west arch from both ends of the calibrated clip."""
    import cv2

    def follow(frames, start):
        points = [start.astype(np.float32).reshape(-1, 1, 2)]
        for left, right in zip(frames[:-1], frames[1:], strict=True):
            xy, valid, _ = cv2.calcOpticalFlowPyrLK(
                left, right, points[-1], None, winSize=(141, 141), maxLevel=3
            )
            if (xy is None or not np.all(valid) or not np.isfinite(xy).all()
                    or np.any(xy < 0) or np.any(xy >= right.shape[::-1])):
                raise ValueError("Lost bridge landmark")
            points.append(xy)
        return np.concatenate(points, axis=1)

    if len(images) < 2 or any(img is None or img.shape != (1825, 4096) for img in images):
        raise ValueError("Missing calibrated bridge frame")
    forward = follow(images, endpoints[:, 0])
    reverse = follow(images[::-1], endpoints[:, 1])
    # Retrace the measured points, independently of the manual annotations.
    for path, frames in ((forward, images[::-1]), (reverse, images)):
        back = follow(frames, path[:, -1])
        if np.max(np.linalg.norm(back - path[:, ::-1], axis=2)) > 1.5:
            raise ValueError("Inconsistent bridge motion")
    reverse = reverse[:, ::-1]
    # The two clicks can differ within an arch. Never average a jump to
    # a neighbouring arch or allow two landmarks to trade places.
    spacing = min(np.diff(path[:, :, 0], axis=0).min() for path in (forward, reverse))
    if spacing <= 0 or np.max(np.linalg.norm(forward - reverse, axis=2)) >= .5 * spacing:
        raise ValueError("Ambiguous bridge correspondence")
    return (forward + reverse) * .5


def triangulate(uv, extrinsics, K):
    count = len(extrinsics)
    if count < 2 or uv.shape != (len(uv), count, 2) or not np.isfinite(uv).all():
        raise ValueError("Landmarks must match every camera")
    rays = np.c_[uv.reshape(-1, 2), np.ones(uv.size // 2)] @ np.linalg.inv(K).T
    rays = rays.reshape(len(uv), count, 3)
    eq = extrinsics[None, :, :2] - rays[:, :, :2, None] * extrinsics[None, :, 2:3]
    systems = eq.reshape(len(uv), 2 * count, 4)
    if np.any(np.linalg.matrix_rank(systems[:, :, :3]) < 3):
        raise ValueError("Insufficient camera baseline")
    points = np.array([np.linalg.lstsq(m[:, :3], -m[:, 3], rcond=None)[0] for m in systems])
    projected = (np.c_[points, np.ones(len(points))] @ extrinsics.transpose(0, 2, 1))[:, :, :3]
    if not np.all(projected[:, :, 2] > 0):
        raise ValueError("Landmark behind camera")
    pixels = projected @ K.T
    error = np.linalg.norm(pixels[:, :, :2] / pixels[:, :, 2:] - uv.transpose(1, 0, 2), axis=2)
    return points, float(np.max(error))


def similarity(a, b):
    x, y = a - a.mean(0), b - b.mean(0)
    u, s, vt = np.linalg.svd(y.T @ x)
    if s[1] < 1e-6 * s[0] or s[0] <= 0:
        raise ValueError("Degenerate controls")
    r = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
    scale = (x @ r.T * y).sum() / (x * x).sum()
    return scale, r, b.mean(0) - scale * r @ a.mean(0)


def register(name):
    from scipy.spatial.transform import Rotation

    folder = STUDY / "gaussians" / name
    model = json.loads((folder / "scene.json").read_bytes())
    views = model["views"]
    receipt = STUDY / "video-models" / name / "source.json"
    digest = hashlib.sha256((folder / "scene.ply").read_bytes()).hexdigest()
    if not (
        model["complete"]
        and digest == model["sha256"]
        and model["representation"] == "photo_trained_gaussians"
        and hashlib.sha256(receipt.read_bytes()).hexdigest() == model["source_sha256"]
    ):
        raise ValueError("Photo reconstruction binding changed")
    source = json.loads(receipt.read_bytes())
    clip, start, stop, stride = {
        "belfry": ("clocktower", 0, 24, 2),
        "qier": ("arches-lake", 0, 22, 2),
        "shore": ("shore", 11, 53, 3),
    }[name]
    names = [f"{i:07d}.jpg" for i in range(start, stop + 1, stride)]
    if source["source"] != clip or [v["name"] for v in views] != names:
        raise ValueError("Reference frame sequence changed")
    for frame in names:
        image = receipt.parent / "images" / frame
        if hashlib.sha256(image.read_bytes()).hexdigest() != source["inputs"]["images/" + frame]:
            raise ValueError(f"Source image changed: {frame}")
    width, height = views[0]["size"]
    K = np.asarray(views[0]["K"])
    if (width, height) != (4096, 1825) or any(
        v["size"] != [width, height] or not np.allclose(v["K"], K) for v in views
    ):
        raise ValueError("Unexpected camera calibration")
    uv, world, holdout, limit = controls(name)
    extrinsics = np.asarray([v["w2c"] for v in views])
    if name == "qier":
        import cv2

        images = [cv2.imread(str(receipt.parent / "images" / f), cv2.IMREAD_GRAYSCALE)
                  for f in names]
        local, px = triangulate(arch_tracks(images, uv), extrinsics, K)
    else:
        local, px = triangulate(uv, extrinsics[[0, -1]], K)
    fit = np.ones(len(uv), dtype=bool)
    fit[holdout] = False
    scale, r, offset = similarity(local[fit], world[fit])
    if name == "qier":
        # The nearly collinear arch centres leave roll about the bridge
        # unconstrained. The distant tower supplies a plumb line, not depth.
        vertical = np.array([[[353, 19], [376, 20]], [[352, 84], [375, 84]]]) * 4 + [0, 600]
        (top, clock), plumb_error = triangulate(vertical, extrinsics[[0, -1]], K)
        px = max(px, plumb_error)
        up = top - clock
        up /= np.linalg.norm(up)
        # The arch heights rise symmetrically, with the two ends level.
        # Use the surveyed bridge direction for pitch and yaw. Only roll
        # about that axis comes from the distant tower.
        heading = np.polyfit(world[fit, 1], world[fit, 0], 1)[0]
        horizontal = np.array([heading, 1., 0.])
        horizontal /= np.linalg.norm(horizontal)
        along = np.polyfit(world[fit] @ horizontal, local[fit], 1)[0]
        scale = 1 / np.linalg.norm(along)
        north = scale * along
        east = np.cross(north, up)
        if np.linalg.norm(east) < 1.e-6:
            raise ValueError("Bridge axis and vertical are indistinguishable")
        east /= np.linalg.norm(east)
        axes = np.stack([np.cross(horizontal, [0, 0, 1]), horizontal, [0, 0, 1]])
        r = axes.T @ np.stack([east, north, np.cross(east, north)])
        offset = world[fit].mean(0) - scale * r @ local[fit].mean(0)
    errors = np.linalg.norm(scale * local @ r.T + offset - world, axis=1)
    rms = float(np.sqrt(np.mean(errors[holdout] ** 2)))
    poses = np.linalg.inv(extrinsics)
    centers = scale * poses[:, :3, 3] @ r.T + offset
    if (
        not np.isfinite(errors).all()
        or rms > limit
        or px > 20
        or centers[:, 2].min() <= 0
        or not np.all((poses[:, :3, 1] @ r.T)[:, 2] < -0.7)
    ):
        raise ValueError(f"{name} rejected: {rms=}, {px=}, {centers=}")
    print(
        name,
        "check RMS m",
        round(rms, 3),
        "all m",
        errors.round(2),
        "stereo px",
        round(px, 2),
        "camera ENU",
        centers[[0, -1]].round(1),
    )
    return dict(
        scale=scale,
        rotation=Rotation.from_matrix(r).as_quat().tolist(),
        offset=offset.tolist(),
        checkRms=rms,
        checkMax=float(max(errors[holdout])),
        checkIndices=holdout,
        residuals=errors.tolist(),
        stereoMax=px,
        width=width,
        height=height,
        K=K.tolist(),
        sha256=digest,
        count=model["gaussians"],
        cameras=[
            dict(
                enu=c.tolist(),
                rotation=Rotation.from_matrix(r @ p[:3, :3] @ np.diag([1, -1, -1]))
                .as_quat()
                .tolist(),
            )
            for c, p in zip(centers, poses, strict=True)
        ],
    )


def ground_map(origin):
    """Rasterize metre-scale material hints, never new navigation geometry."""
    import cv2
    from campus_geometry import building_roles, load, streets, surface_parking, waterways
    from shapely.geometry import box
    from shapely.ops import unary_union

    boundary, areas, lines, frame = load()
    bounds = [-790, -795, 557, 583]
    if list(frame) != origin or not box(*bounds).covers(boundary):
        raise ValueError("Ground and observer frames differ")
    size = 4096
    scale = size / (np.array(bounds[2:]) - bounds[:2])
    paving, planting, walls, shore = np.zeros((4, size, size), np.uint8)

    def path(ring):
        return np.rint(
            (np.array(ring.coords) - [bounds[0], bounds[3]]) * [scale[0], -scale[1]] - .5
        ).astype(np.int32)

    def fill(layer, geom, value=255):
        for polygon in getattr(geom, "geoms", [geom]):
            if polygon.geom_type == "Polygon" and not polygon.is_empty:
                rings = [path(r) for r in [polygon.exterior, *polygon.interiors]]
                cv2.fillPoly(layer, rings, value)

    paved = []
    asphalt = []
    lawns = []
    pitches = []
    lots = []
    roles = dict(building_roles(areas, boundary))
    for key, (tags, area) in areas.items():
        if "building" in tags:
            if roles.get(key, "building") == "building" and key != "549926236":
                fill(walls, area)
        elif tags.get("leisure") in {"park", "garden"} or tags.get("natural") == "scrub":
            fill(planting, area)
        elif surface_parking(tags):
            paved.append(area)
            lots.append(area)
            asphalt.append(area)
            fill(paving, area)
        elif tags.get("leisure") in {"pitch", "track"}:
            # Keep actual field colours, markings and running lanes from the ortho.
            pitches.append(area)
        elif tags.get("highway") == "pedestrian":
            paved.append(area)
            if tags.get("surface") == "asphalt":
                asphalt.append(area)
            fill(paving, area, 255 if tags.get("surface") == "asphalt" else 128)
        elif (tags.get("landuse") in {"grass", "forest"}
              or tags.get("natural") in {"grassland", "wood"}):
            lawns.append(area)
            fill(planting, area)

    # Intersecting footways cannot paint over the carriageway. Each curb
    # follows the union of its road, not the seams between OSM segments.
    corridors = list(streets(lines))
    water, _ = waterways(areas, lines, boundary,
                          unary_union([p for _, _, p in corridors if boundary.intersects(p)]))
    fill(shore, water)
    roads = np.zeros_like(paving)
    walks = np.zeros_like(paving)
    for _, foot, corridor in corridors:
        fill(walks if foot else roads, corridor)
    # A pitch within a larger park must keep its own surface irrespective
    # of the order of the corresponding elements in the OSM file.
    for lot in lots:
        fill(planting, lot, 35)
    # Keep aerial bays and planted dividers between the mapped drive aisles.
    planting[(planting == 35) & ((roads > 0) | (walks > 0))] = 0
    for pitch in pitches:
        fill(planting, pitch, 100)
    for island in lawns:
        fill(paving, island, 0)
    paving = np.maximum(paving, walks // 2)
    paving = np.maximum(paving, roads)
    excluded = (shore != 0) | (walls != 0)
    paving[excluded] = 0
    # The survey boundary crosses the perimeter roads. Finish both sides
    # of those roads, including medians narrower than a mask pixel.
    site = np.zeros_like(paving)
    fill(site, boundary.buffer(12))
    # Continue a neutral finish beneath wall recesses and covered passages.
    unclassified = (site > 0) & (planting == 0) & (shore == 0)
    # Infer the dominant ground finish in metres, before applying any
    # materials. A dark canopy or roof shadow on a path is not a new lawn.
    from haining_paths import ASSETS
    from pyproj import Transformer

    ortho = json.loads((ASSETS / "campus-aerial.json").read_bytes())
    photo = cv2.imdecode(np.frombuffer((ASSETS / "campus-aerial.jpg").read_bytes(), np.uint8),
                         cv2.IMREAD_COLOR)
    if photo is None or photo.shape[:2] != (3072, 3072):
        raise ValueError("Missing or incompatible campus orthophoto")
    b, g, r = cv2.split(photo.astype(np.float32))
    strength = np.clip((g - np.maximum(b, r) - 1.) / 12., 0., 1.)
    metres = ortho["projected_m_per_pixel"]
    cover = cv2.GaussianBlur(strength, (0, 0), 2.6)
    grass = cv2.morphologyEx((cover > .42).astype(np.uint8), cv2.MORPH_CLOSE,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    grass = cv2.morphologyEx(grass, cv2.MORPH_OPEN,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    frame_crs = f"+proj=aeqd +lat_0={origin[1]} +lon_0={origin[0]} +datum=WGS84 +units=m"
    projection = Transformer.from_crs(frame_crs, 3857, always_xy=True)
    rows, cols = np.nonzero(unclassified)
    x, y = projection.transform(bounds[0]+(cols+.5)/scale[0], bounds[3]-(rows+.5)/scale[1])
    u, v = (x-ortho["west"])/metres-.5, (ortho["north"]-y)/metres-.5
    if min(u.min(), v.min()) < 0 or max(u.max(), v.max()) >= 3071:
        raise ValueError("Ground material sample outside campus orthophoto")
    # Use a continuous coverage field between turf and stone. Bilinear
    # sampling avoids exposing the aerial pixel grid beside a diagonal walk.
    coverage = cv2.GaussianBlur(grass.astype(np.float32), (0, 0), 1.35)
    i, j = u.astype(np.int32), v.astype(np.int32)
    du, dv = u-i, v-j
    top = coverage[j, i]*(1.-du) + coverage[j, i+1]*du
    bottom = coverage[j+1, i]*(1.-du) + coverage[j+1, i+1]*du
    planting[rows, cols] = np.rint(165 + 90*(top*(1.-dv) + bottom*dv)).astype(np.uint8)
    planting[(site > 0) & (walls > 0) & (shore == 0)] = 165

    def proximity(mask, metres):
        distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
        return np.clip(255 - distance * (255 / (metres * scale.mean())), 0, 255).astype(np.uint8)

    # Blue holds contact shading on dry land and shallow water near the bank.
    contact = np.where(shore, proximity(shore, 5), proximity(255 - walls, 2.4))
    with np.load(campus / "sampling.npz", allow_pickle=False) as samples:
        for x, y, radius, _ in samples["trees"]:
            u, v = (x - bounds[0])*scale[0] - .5, (bounds[3] - y)*scale[1] - .5
            reach = min(2., .61 * radius)
            left, top = max(0, int(u-reach*scale[0])), max(0, int(v-reach*scale[1]))
            block = np.s_[top:int(v+reach*scale[1])+1, left:int(u+reach*scale[0])+1]
            rows, cols = np.indices(contact[block].shape)
            r = np.hypot((cols+left-u)/scale[0], (rows+top-v)/scale[1])
            occlusion = np.clip(1.-r/reach, 0., 1.) * 245.
            contact[block] = np.maximum(contact[block], occlusion * (shore[block] == 0))
    # Measure distance to the continuous perimeter. A binary distance
    # transform would put 33 cm steps along a straight diagonal curb.
    # Rasterize only a 2.5 m strip, evaluated at the actual texel centres.
    def edge_distance(areas, paths, interior):
        import shapely

        plazas = shapely.union_all(areas)
        shape = shapely.union_all([plazas.difference(shapely.union_all(lawns)), *paths])
        shapely.prepare(shape)
        squared = np.full_like(paving, 2.5**2, dtype=np.float32)
        x = bounds[0] + (np.arange(size) + .5) / scale[0]
        y = bounds[3] - (np.arange(size) + .5) / scale[1]
        for line in shapely.get_parts(shape.boundary):
            points = shapely.get_coordinates(shapely.segmentize(line, 16.0))
            for a, b in zip(points, points[1:], strict=False):
                dx, dy = b - a
                length_sq = dx * dx + dy * dy
                if length_sq < 1.e-10:
                    continue
                west, south = np.minimum(a, b) - 2.5
                east, north = np.maximum(a, b) + 2.5
                left, right = np.searchsorted(x, [west, east])
                top, bottom = np.searchsorted(-y, [-north, -south])
                if left == right or top == bottom:
                    continue
                px, py = x[None, left:right] - a[0], y[top:bottom, None] - a[1]
                along = np.clip((px * dx + py * dy) / length_sq, 0., 1.)
                d2 = (px - dx * along)**2 + (py - dy * along)**2
                block = squared[top:bottom, left:right]
                np.minimum(block, d2, out=block)
        distance = np.sqrt(squared)
        rows, cols = np.nonzero(distance < 2.5)
        inside = interior.copy()
        inside[rows, cols] = shapely.contains_xy(shape, x[cols], y[rows])
        return np.where(inside, distance, -distance)

    edge = edge_distance(paved, [p for _, _, p in corridors], paving != 0)
    # Keep the material of each side valid over the filtering footprint.
    # The road mask and the infill mask are rasterized separately. If either
    # falls to zero at the pixel boundary, a sawtooth of old aerial texture
    # shows through even with a perfectly straight distance contour.
    edge_band = (np.abs(edge) < .89) & ~excluded
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    missing = edge_band & (paving == 0) & (edge < .6)
    paving[missing] = cv2.dilate(paving, kernel)[missing]
    # A sidewalk can meet asphalt inside the paved union. Encode a second
    # distance in the red channel so that this edge also stays straight.
    lane = edge_distance(asphalt, [p for _, foot, p in corridors if not foot], paving > 191)
    junction = (paving != 0) & (np.abs(lane) < 1.) & (edge > lane + .035)
    paving[junction] = np.rint(191 + lane[junction]*63).astype(np.uint8)
    curb = np.clip(np.rint(128 + edge * 52), 1, 255).astype(np.uint8)
    pixels = cv2.merge((contact, planting, paving, curb))
    ok, encoded = cv2.imencode(".png", pixels, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        raise ValueError("Ground material encoding failed")
    (campus / "ground.png").write_bytes(encoded.tobytes())
    return dict(bounds=bounds, curb="signed-metres", sha256=hashlib.sha256(encoded).hexdigest())


if __name__ == "__main__":
    geometry = json.loads((campus / "geometry.json").read_bytes())
    if (
        geometry["origin_lon_lat"] != [120.72272561666665, 30.5218196]
        or geometry["tower_height_m"] != 57
        or abs(geometry["bridge_m"] - 179.075) > 0.002
    ):
        raise ValueError("Survey frame or landmark dimensions changed")
    with zipfile.ZipFile(campus / "haining.ddpkg") as package:
        manifest = json.loads(package.read("manifest.json"))
    with (campus / "observer.glb").open("rb") as stream:
        header = stream.read(20)
        data = json.loads(stream.read(struct.unpack_from("<I", header, 12)[0]))
    digest = data["scenes"][0]["extras"]["contentSha256"]
    if digest != manifest["content_sha256"]:
        raise ValueError("Observer belongs to another map")
    rectangles = {name: rect for name, rect in geometry["material_bounds"].items()
                  if "-pane-" in name or name.startswith("reading-") or name in {
                      "stair", "academic", "college", "limestone", "lintel", "transom",
                      "hall-glass", "doors", "ashlar", "lobby", "shop", "portal", "arcade",
                      "screen", "tiles", "plinth", "brick-paving", "gable", "steel", "roof", "clay",
                  }}
    if not any(name.startswith("reading-") for name in rectangles):
        # Existing packages use a slice of the photographed library.
        left, top, right, bottom = geometry["material_bounds"]["library"]
        start, end = (left + t * (right - left) for t in (.682, .789))
        rectangles["reading"] = [start, top, end, bottom]
    index = dict(
        map=digest,
        frame="gazebo-enu",
        purpose="local-observer-only",
        ground=ground_map(geometry["origin_lon_lat"]),
        # Metre geometry remains authoritative. Index only single material
        # patches so window edges never depend on JPEG colour thresholds.
        openings=rectangles,
        closed_plaza=geometry.get("closed_plaza", False),
        views={key: register(key) for key in ("belfry", "shore", "qier")},
    )
    (campus / "registration.json").write_text(json.dumps(index, allow_nan=False, indent=2) + "\n")
