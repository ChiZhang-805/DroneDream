"""Make contact sheets from survey stations, verified captures or campus video."""

import argparse
import json
import math
from pathlib import Path

from haining_paths import ASSETS, REVIEW
from PIL import Image, ImageDraw, ImageFont


def stations(root: Path, verified: bool):
    if verified:
        for source in sorted((root / "verified").glob("*/source.json")):
            row = json.loads(source.read_bytes())
            station, frames = row["station"], row["records"]
            yield (
                source.parent / frames[len(frames) // 2]["file"],
                f"{station['id']} {station['label']}",
            )
    else:
        views = json.loads((root / "views.json").read_bytes())
        # The survey uses the last recorded bearing at each station.
        for scene, entry in {view["scene"]: view for view in views}.items():
            yield root / entry["file"], f"{scene} {entry['label'][:15]}"


def survey(root: Path, output: Path, *, verified: bool):
    rows = list(stations(root, verified))
    if not rows:
        raise FileNotFoundError(f"No station records under {root}")
    width, height, size = (225, 145, 14) if verified else (200, 120, 12)
    sheet = Image.new(
        "RGB", (width * 4, math.ceil(len(rows) / 4) * height), "black" if verified else "#25323d"
    )
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", size)
    except OSError:
        font = ImageFont.load_default(size=size)
    for index, (path, label) in enumerate(rows):
        x, y = index % 4 * width, index // 4 * height
        with Image.open(path) as image:
            preview = image if verified else image.convert("RGB")
            preview.thumbnail((223, 119) if verified else (197, 93))
            sheet.paste(preview, (x, y))
        offset = (x, y + 120) if verified else (x + 3, y + 94)
        draw.text(offset, label, font=font, fill="white")
    name = "verified" if verified else "survey"
    sheet.save(output / f"campus-{name}-review.jpg", quality=94 if verified else 90)


def video(path: Path, output: Path):
    import cv2

    cv2.setNumThreads(2)
    capture = cv2.VideoCapture(
        str(path),
        cv2.CAP_FFMPEG,
        [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE],
    )
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if count <= 0 or not math.isfinite(fps) or fps <= 0:
            raise ValueError(f"Missing video frames or frame rate in {path}")
        indices = range(0, count, max(1, round(fps * 1.25)))
        sheet = Image.new("RGB", (850, math.ceil(len(indices) / 6) * 100))
        draw = ImageDraw.Draw(sheet)
        for number, index in enumerate(indices):
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            if ok:
                image = Image.fromarray(cv2.resize(frame, (138, 76))[:, :, ::-1])
                x, y = number % 6 * 141, number // 6 * 100
                sheet.paste(image, (x, y))
                draw.text((x, y + 76), f"{index / fps:.1f}s  #{index}")
        sheet.save(output / f"{path.stem}-shots.jpg")
    finally:
        capture.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("stations")
    modes.add_parser("verified")
    modes.add_parser("video").add_argument("names", nargs="+", help="Local MP4 file stems")
    args = parser.parse_args()
    REVIEW.mkdir(parents=True, exist_ok=True)
    if args.mode == "video":
        for name in args.names:
            if Path(name).name != name:
                parser.error("Specify a video name without a directory")
            video(ASSETS / "video" / (name + ".mp4"), REVIEW)
    else:
        survey(ASSETS / "tour-captures/campus", REVIEW, verified=args.mode == "verified")


if __name__ == "__main__":
    main()
