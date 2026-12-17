"""Read-only map and optical context for a recorded Gazebo campus visit."""

import bisect
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import Point, Polygon

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maps"))
from campus_landmarks import read_places

TOOLS = Path(__file__).resolve().parents[1]


def prepare(directory, workspace, package, scene, message, destination):
    with ZipFile(package) as archive:
        semantics = json.loads(archive.read("normalized/map/gazebo/semantic.json"))
    entities = {item["entity_id"]: item for item in semantics["entities"]}
    approach = entities[destination]
    landmark = approach["source_feature"]
    point = approach["position_m"]
    origin = entities["launch"]["position_m"]
    base = workspace / "Build/CityMaps" / scene
    source = base / ("lidar" if scene == "uiuc-engineering" else "scene")
    osm = (
        workspace
        / "Caches/maps/campus"
        / ("uiuc" if scene == "uiuc-engineering" else scene)
        / "campus-streets.osm"
    )
    center = entities[landmark]["position_m"]
    xy = [center, [origin["x"], origin["y"]], [point["x"], point["y"]]]
    xs, ys = zip(*xy, strict=True)
    bounds = (min(xs) - 140, min(ys) - 140, max(xs) + 140, max(ys) + 140)
    # read_places verifies the campus inventory, so read the whole original extent.
    places, _, _, digest = read_places(scene, source, osm, (-1e6, -1e6, 1e6, 1e6))
    if digest != semantics["sources"]["osm_sha256"]:
        raise ValueError("Review basemap differs from the Gazebo package's source")
    outlines = {}
    from shapely.geometry import box

    review_area = box(*bounds)
    for key, (_, geometry) in places.items():
        if geometry.geom_type == "Polygon" and review_area.intersects(geometry):
            outlines[key] = [[round(x, 2), round(y, 2)] for x, y in geometry.exterior.coords]
    data = dict(
        scene=scene,
        task=message,
        name=entities[landmark]["name"],
        landmark=landmark,
        center=center,
        approach=xy[2],
        home=xy[1],
        outlines=outlines,
        map_source_sha256=digest,
        nearby_radius_m=10.0,
    )
    if scene == "tum-downtown":
        photos = workspace / "Caches/maps/photos/tum-campus-reference/audimax"
        item = next(
            p
            for p in json.loads((photos / "source.json").read_bytes())
            if p["file"].endswith("4188.jpg")
        )
        photo = photos / item["file"]
        if hashlib.sha256(photo.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Audimax comparison photograph differs from its source")
        with Image.open(photo) as image:
            image.thumbnail((560, 460))
            image.convert("RGB").save(directory / "reference.jpg", quality=91)
        data["reference"] = {
            k: item[k] for k in ("file", "sha256", "source", "Artist", "LicenseUrl")
        }
    (directory / "scene-context.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    return data


def azimuth(q):
    """Heading of the Gazebo link's forward (+X) axis, degrees clockwise from map north."""
    x, y, z, w = q
    return math.degrees(math.atan2(1 - 2 * (y * y + z * z), 2 * (x * y + w * z))) % 360


def direction(degrees, distance):
    radians = math.radians(degrees)
    return math.sin(radians) * distance, math.cos(radians) * distance


def wedge(frame):
    x, y = frame["position"][:2]
    heading = azimuth(frame["orientation_xyzw"])
    half = math.degrees(frame["horizontal_fov"]) / 2
    points = [(x, y)]
    for i in range(17):
        dx, dy = direction(heading - half + 2 * half * i / 16, frame["far_m"])
        points.append((x + dx, y + dy))
    return points


def measurement(scene, frame):
    xy = frame["body_position"][:2]
    shape = scene["outlines"].get(scene["landmark"])
    footprint = Polygon(shape) if shape else Point(scene["center"])
    return dict(
        body_xy_m=[round(v, 2) for v in xy],
        camera_xy_m=[round(v, 2) for v in frame["position"][:2]],
        body_heading_deg=round(azimuth(frame["body_orientation_xyzw"]), 1),
        camera_heading_deg=round(azimuth(frame["orientation_xyzw"]), 1),
        horizontal_fov_deg=round(math.degrees(frame["horizontal_fov"]), 1),
        distance_to_outdoor_stop_m=round(math.dist(xy, scene["approach"]), 2),
        mapped_shape_in_horizontal_sector=footprint.intersects(Polygon(wedge(frame))),
    )


def draw_map(scene, frame, size=300):
    image = Image.new("RGB", (size, size), "#edf2f5")
    draw = ImageDraw.Draw(image)
    points = [scene["home"], scene["approach"], scene["center"], frame["body_position"][:2]]
    points.extend(scene["outlines"].get(scene["landmark"], []))
    xs, ys = zip(*points, strict=True)
    scale = (size - 30) / max(80, max(xs) - min(xs) + 36, max(ys) - min(ys) + 36)
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2

    def pixel(p):
        return (size / 2 + (p[0] - cx) * scale, size / 2 - (p[1] - cy) * scale)

    for key, ring in scene["outlines"].items():
        if key != scene["landmark"]:
            draw.polygon([pixel(p) for p in ring], fill="#bdc9ce", outline="#a1adb3")
    target = scene["outlines"].get(scene["landmark"])
    if target:
        draw.polygon([pixel(p) for p in target], fill="#f4b58c", outline="#8e420d")
    alpha = Image.new("RGBA", image.size)
    overlay = ImageDraw.Draw(alpha)
    overlay.polygon(
        [pixel(p) for p in wedge(frame)], fill=(0, 153, 197, 58), outline=(0, 130, 170, 170)
    )
    image = Image.alpha_composite(image.convert("RGBA"), alpha).convert("RGB")
    draw = ImageDraw.Draw(image)
    for p, color in [(scene["approach"], "#ad4f08"), (scene["home"], "#35485a")]:
        x, y = pixel(p)
        draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=color, outline="white")
    x, y = pixel(frame["body_position"])
    heading = azimuth(frame["body_orientation_xyzw"])
    arrow = [direction(heading + a, d) for a, d in [(0, 12), (144, 8), (-144, 8)]]
    draw.polygon([(x + dx, y - dy) for dx, dy in arrow], fill="#172b56", outline="white")
    x, y = pixel(scene["center"])
    draw.text(
        (x, y), scene["name"], fill="#803506", anchor="mm", stroke_width=1, stroke_fill="white"
    )
    draw.text((8, 5), "N ^", fill="#243849")
    draw.text((5, size - 15), "OSM contributors", fill="#283742")
    return image


def image_media(image, label):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    raw = buf.getvalue()
    return dict(
        kind="image-file",
        content_type="image/png",
        content_bytes=raw,
        content_sha256=hashlib.sha256(raw).hexdigest(),
        path=label,
    )


def export_visit(directory, ffmpeg, frames, replies, flight_review):
    """Display camera evidence and review on separate panels, on the simulator clock."""
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        output = Path(staging)
        render_visit(directory, output, ffmpeg, frames, replies, flight_review)
        for name in ("map-review.mp4", "visit-review.json"):
            (output / name).replace(directory / name)


def render_visit(directory, output, ffmpeg, frames, replies, flight_review):
    scene = json.loads((directory / "scene-context.json").read_bytes())
    times = [(f["simulation_time_ns"] - frames[0]["simulation_time_ns"]) / 1e9 for f in frames]
    host = [f["host_unix_ms"] for f in frames]
    index = {f["png"]: i for i, f in enumerate(frames)}
    judgments = []
    for reply in replies:
        if reply["status"] != "completed":
            continue
        i = index[reply["png"]]
        if reply["completed_unix_ms"] < host[i]:
            raise ValueError(f"Observation predates its recorded input frame: {reply['png']}")
        received = bisect.bisect_left(host, reply["completed_unix_ms"], lo=i)
        pose = reply["context"]["map_and_pose"]
        judgments.append(
            dict(
                frame=reply["png"],
                frame_s=times[i],
                available_s=times[received] if received < len(times) else None,
                near=reply["observation"]["near_visit_point"],
                distance_to_visit_m=pose["distance_to_outdoor_stop_m"],
                camera_heading_deg=pose["camera_heading_deg"],
                in_sector=pose["mapped_shape_in_horizontal_sector"],
                verdict=reply["observation"]["image_judgment"],
                reason=reply["observation"]["rationale_zh"],
            )
        )
    messages = {
        "out_of_view": "目标在当前视野外",
        "inconclusive": "画面依据不足",
        "likely_match": "画面很可能是目标建筑",
    }
    available = sorted(
        (j for j in judgments if j["available_s"] is not None), key=lambda j: j["available_s"]
    )
    near_visits = [
        j for j in available if j["near"] and j["distance_to_visit_m"] <= scene["nearby_radius_m"]
    ]
    first_near = next(iter(near_visits), None)
    first_match = next(
        (j for j in available if j["in_sector"] and j["verdict"] == "likely_match"), None
    )
    final_distance = math.dist(frames[-1]["body_position"][:2], scene["home"])
    summary = dict(
        first_near=first_near,
        first_likely_visible=first_match,
        first_near_and_visible=next(
            (j for j in near_visits if j["in_sector"] and j["verdict"] == "likely_match"), None
        ),
        px4_terminal_state=flight_review.get("px4_terminal_state"),
        observations=judgments,
        final_distance_to_launch_xy_m=round(final_distance, 3),
        last_frame_s=times[-1],
        video_display_fps=10,
        camera_frame_count=len(frames),
        nearby_radius_m=scene["nearby_radius_m"],
    )
    simulation = directory.parent / (
        "gazebo" if directory.name == "onboard" else directory.name.removesuffix("-onboard")
    )
    acceptance_file = simulation / "runtime-acceptance-summary.json"
    acceptance = json.loads(acceptance_file.read_bytes()) if acceptance_file.is_file() else {}
    summary["completion_accepted"] = (
        acceptance.get("completion_accepted") if acceptance.get("status") == "verified" else None
    )
    (output / "visit-review.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"
    title, body, small = [ImageFont.truetype(str(font_path), n) for n in (23, 19, 16)]
    width, height = 1024, 576
    movie = output / "map-review.mp4"
    command = [
        ffmpeg,
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{width}x{height}",
        "-framerate",
        "10",
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "17",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-y",
        movie,
    ]
    end = len(frames) - 1
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:  # noqa: S603 - explicit tool argv; no shell.
        for i, frame in enumerate(frames):
            page = Image.new("RGB", (width, height), "#142333")
            draw = ImageDraw.Draw(page)

            def line(y, value, font=body, color="#f4f7fa", *, draw=draw):
                draw.text((18, y), value, font=font, fill=color)

            line(8, f"{scene['name']}   ·   Gazebo 机载录像     {times[i]:.1f} 秒", title)
            with Image.open(directory / frame["png"]) as raw:
                page.paste(raw.resize((640, 360), Image.Resampling.BILINEAR), (16, 48))
            page.paste(draw_map(scene, frame, 360), (656, 48))
            m = measurement(scene, frame)
            sector_text = (
                "建筑轮廓与视野相交"
                if m["mapped_shape_in_horizontal_sector"]
                else "建筑轮廓在视野外"
            )
            line(
                412,
                (
                    "机头（箭头） "
                    f"{m['body_heading_deg']:.0f}"
                    "°     镜头（扇形） "
                    f"{m['camera_heading_deg']:.0f}"
                    "°     "
                    f"{sector_text}"
                    "     距到访点 "
                    f"{m['distance_to_outdoor_stop_m']:.1f}"
                    " 米"
                ),
                small,
                "#9fdced",
            )
            current = next((j for j in reversed(available) if j["available_s"] <= times[i]), None)
            if current:
                near_text = "已到附近" if current["near"] else "尚未到附近"
                conflict = current["verdict"] == "likely_match" and not current["in_sector"]
                caution = "  ·  与该帧朝向冲突" if conflict else ""
                line(
                    444,
                    (
                        "模型判断（取样 "
                        f"{current['frame_s']:.1f}"
                        " 秒）  "
                        f"{near_text}"
                        "    ·    "
                        f"{messages[current['verdict']]}"
                        f"{caution}"
                    ),
                )
                wrapped = [""]
                for char in current["reason"]:
                    if draw.textlength(wrapped[-1] + char, font=small) > 980:
                        wrapped.append("")
                    wrapped[-1] += char
                for row, part in enumerate(wrapped[:3]):
                    line(479 + row * 22, part, small)
            else:
                line(445, "正在等待本次飞行的第一条视觉观察")
            if i == end and flight_review.get("px4_landing_confirmed"):
                result = (
                    "有任务完成收据"
                    if summary["completion_accepted"] is True
                    else "无已通过的任务完成收据"
                )
                line(
                    548,
                    (
                        "PX4 已确认落地  ·  ON_GROUND     最后一帧距起点 "
                        f"{final_distance:.2f}"
                        " 米（水平距离）     "
                        f"{result}"
                    ),
                    small,
                    "#99e8bd",
                )
            ticks = (math.ceil(times[i + 1] * 10) - math.ceil(times[i] * 10)) if i < end else 30
            pixels = page.tobytes()
            for _ in range(ticks):
                encoder.stdin.write(pixels)
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Could not encode Gazebo map review")
    subprocess.run([ffmpeg, "-v", "error", "-i", movie, "-f", "null", "-"], check=True)  # noqa: S603 - explicit tool argv; no shell.
