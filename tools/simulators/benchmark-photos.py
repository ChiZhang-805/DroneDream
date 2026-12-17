"""Deliver real photo-scene renders to Agent Core image interfaces without flight control.

Use Agent-Core/.venv Python. The optional model call uses only the persisted
OPENAI_API_KEY_DroneDream key. This standalone camera has no Gazebo clock or
metric georeferencing, and cannot authorize physical or simulated flight.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import socket
import statistics
import struct
import subprocess
import sys
import threading
import time
import zlib
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "Agent-Core" / "src"))

from dronedream_agent_core.model_harness.model_port import ProviderSettings, StructuredModelPort
from dronedream_agent_core.vision.image_cache import ModelImageCache
from dronedream_agent_core.vision.rgb_tensor import forward_rgb_tensor

PRODUCT = Path(__file__).resolve().parents[2]
WORKSPACE = PRODUCT.parent


class VisualObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visible_objects: list[str]
    spatial_relationships: list[str]
    uncertain_details: list[str]


class CampusObservation(VisualObservation):
    near_visit_point: bool
    image_judgment: Literal["out_of_view", "inconclusive", "likely_match"]
    rationale_zh: str


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def uncompressed_png(rgb: bytes, width: int, height: int) -> bytes:
    """Lossless local model envelope without per-frame adaptive PNG filtering."""

    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload))
        )

    stride = width * 3
    scanlines = b"".join(b"\0" + rgb[row * stride : (row + 1) * stride] for row in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(scanlines, level=0))
        + chunk(b"IEND", b"")
    )


class CameraReceiver:
    """One latest frame; original image bytes pass through the production cache."""

    def __init__(self, asset_hash: str, output: Path):
        self.asset_hash = asset_hash
        self.output = output
        self.cache = ModelImageCache()
        self.frames = []
        self.latest = None

    def accept(self, payload: dict, raw: bytes) -> dict:
        received = time.monotonic()
        received_unix_ms = time.time_ns() // 1_000_000
        if (
            payload["source_asset_sha256"] != self.asset_hash
            or payload["raw_sha256"] != hashlib.sha256(raw).hexdigest()
            or payload["sequence"] != len(self.frames) + 1
        ):
            raise ValueError("Camera stream identity does not match its source")
        size = (payload["width"], payload["height"])
        if (
            payload["pixel_format"] != "rgba8-bottom-up"
            or len(raw) != size[0] * size[1] * 4
            or not 0 < size[0] <= 4096
            or not 0 < size[1] <= 2160
        ):
            raise ValueError("Unexpected raw camera format")
        with Image.frombytes("RGBA", size, raw) as bottom_up:
            rgb_image = bottom_up.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert("RGB")
        rgb = rgb_image.tobytes()
        rgb_image.close()
        png = uncompressed_png(rgb, *size)
        png_hash = hashlib.sha256(png).hexdigest()

        def decode(message, *, output_size):
            return message, rgb

        frame, _ = self.cache.prepare(
            png,
            received_monotonic_seconds=received,
            received_at_unix_ms=received_unix_ms,
            size=size,
            decoder=decode,
        )
        media = frame.multimodal(self.output)
        tensor = forward_rgb_tensor(
            media, width=size[0], height=size[1], normalization="zero-to-one"
        )
        request = StructuredModelPort._responses_input("Describe the visible scene.", [media])
        wire_bytes = base64.b64decode(request[0]["content"][1]["image_url"].split(",", 1)[1])
        if wire_bytes != png:
            raise ValueError("Model request did not preserve the rendered image")
        self.latest = media
        if not self.frames:
            (self.output / "first-received.png").write_bytes(png)
        receipt = {
            "sequence": payload["sequence"],
            "png_sha256": png_hash,
            "rgb_sha256": frame.rgb_sha256,
            "model_wire_sha256": hashlib.sha256(wire_bytes).hexdigest(),
            "captured_at_unix_ms": payload["captured_at_unix_ms"],
            "received_at_unix_ms": received_unix_ms,
            "capture_to_receive_ms": received_unix_ms - payload["captured_at_unix_ms"],
            "gpu_readback_ms": payload["gpu_readback_ms"],
            "browser_hash_ms": payload["browser_hash_ms"],
            "processing_ms": (time.monotonic() - received) * 1000,
            "width": size[0],
            "height": size[1],
            "tensor_shape": list(tensor.shape),
            "world_from_camera_cv": payload["world_from_camera_cv"],
            "timestamp_basis": media["timestamp_basis"],
            "flight_qualified": False,
        }
        self.frames.append(receipt)
        return receipt


def observe_model(media: dict, model: str, *, context=None, additional_images=()) -> dict:
    """One real image call, never a fallback to another project's credentials."""
    key_name = "OPENAI_API_KEY_DroneDream"
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                api_key = winreg.QueryValueEx(key, key_name)[0]
        except FileNotFoundError:
            return {"status": "key-missing", "variable": key_name}
    else:
        api_key = os.environ.get(key_name)
    if not api_key:
        return {"status": "key-missing", "variable": key_name}
    settings = ProviderSettings(
        "openai", model, key_name, "https://api.openai.com/v1", "responses", True
    )
    port = StructuredModelPort(
        "openai", max_attempts=1, timeout_seconds=45, settings=settings, api_key=api_key
    )
    try:
        result = port.call(
            role="execution_monitor",
            output_type=CampusObservation if context else VisualObservation,
            instructions=(
                (
                    "Review this simulated campus tour. The first image is the current "
                    "camera frame. The map is north up; navy arrow is airframe, cyan "
                    "sector is camera, orange is the place. Use the measured outdoor visit "
                    "distance and the stated convention for near_visit_point. Separately "
                    "judge whether the requested building itself is visible in the current "
                    "image. Compare shape, facade and surroundings with the map, earlier "
                    "views and the comparison photo if supplied. The scene map and body "
                    "pose are synchronized. When the mapped building has zero overlap with "
                    "the current optical sector, its footprint is outside the image: "
                    "report out_of_view, even if another wall looks similar. When there is "
                    "overlap, it may still be hidden. A plausible match needs a specific "
                    "feature in the first image, not something seen only in an old image "
                    "or archival reference. Discard earlier guesses when the camera turns "
                    "away. Likely does not require a sign or proof beyond doubt. Give one "
                    "short concrete reason in Chinese, identify ambiguity when views "
                    "disagree. Do not give navigation instructions."
                )
                if context
                else "Describe only visible objects and relative image positions. "
                "For a building, transcribe any legible name and state the visual evidence. "
                "Do not guess a geographic location, issue controls, or infer flight clearance. "
                "State visual uncertainty and reconstruction artifacts."
            ),
            input_artifact=context or {"task": "Describe the image provided."},
            multimodal=[media, *additional_images],
            maximum_physical_attempts=1,
        )
        return {
            "status": "completed",
            "observation": result.artifact.model_dump(mode="json"),
            "record": result.record.model_dump(mode="json"),
            "image_sha256": media["content_sha256"],
        }
    except Exception as error:
        cause = error.__cause__
        return {
            "status": "failed",
            "error_type": type(error).__name__,
            "reason_code": getattr(error, "reason_code", None),
            "variable": key_name,
            "cause_type": type(cause).__name__ if cause is not None else None,
            "http_status": getattr(cause, "status_code", None),
        }
    finally:
        port.close()


def observed_stages(frames, replies):
    """Link successful replies to the first visit and following flight, using capture time."""
    visit = next((f["simulation_time_ns"] for f in frames if f["phase"] == "CHECKPOINT"), None)
    checkpoint_frames = set()
    if visit is not None:
        for f in frames:
            if f["simulation_time_ns"] >= visit:
                if f["phase"] in {"TRACK", "TRACKING_RECOVERY", "LANDING", "LANDED", "COMPLETE"}:
                    break
                if f["phase"] == "CHECKPOINT":
                    checkpoint_frames.add(f["png"])
    completed = [r for r in replies if r["status"] == "completed"]
    return {
        "departure": any(r["phase"] in {"PREFLIGHT", "TAKEOFF"} for r in completed),
        "outbound": any(
            r["phase"] in {"TRACK", "TRACKING_RECOVERY"}
            and (visit is None or r["simulation_time_ns"] < visit)
            for r in completed
        ),
        "first_visit": any(r["png"] in checkpoint_frames for r in completed),
        "inbound": any(
            r["phase"] in {"TRACK", "TRACKING_RECOVERY"}
            and visit is not None
            and r["simulation_time_ns"] > visit
            for r in completed
        ),
        "landing": any(r["phase"] in {"LANDING", "LANDED", "COMPLETE"} for r in completed),
    }


def observe_flight(directory, model):
    "Sample live Gaussian readbacks. Each response is linked to its exact PNG and simulator time."
    deadline = time.monotonic() + 300
    last, last_phase, last_name = None, None, None
    milestones = {"PREFLIGHT", "TAKEOFF", "CHECKPOINT", "LANDING", "LANDED", "COMPLETE"}
    path = directory / "frames.jsonl"
    context_file = directory / "scene-context.json"
    scene = json.loads(context_file.read_bytes()) if context_file.exists() else None
    history = []
    if scene:
        from campus_review import draw_map, image_media, measurement

        reference = directory / "reference.jpg"
    offset = 0
    frame = None
    with (directory / "model-observations.jsonl").open("x", encoding="utf-8", buffering=1) as out:
        while time.monotonic() < deadline:
            complete = (directory / "complete.json").exists() or (
                directory / "flight-ended"
            ).exists()
            if path.is_file():
                with path.open("rb") as stream:
                    stream.seek(offset)
                    batch, newline, _ = stream.read().rpartition(b"\n")
                if newline:
                    for row in batch.split(b"\n"):
                        frame = json.loads(row)
                        offset += len(row) + 1
                        phase = frame["phase"]
                        if (
                            last is None
                            or frame["simulation_time_ns"] - last >= 10_000_000_000
                            or (phase in milestones and phase != last_phase)
                        ):
                            break
            if frame is not None:
                t = frame["simulation_time_ns"]
                # Transient control states can alternate many times during one hover.
                # Sample ordinary flight on the clock and major visual events on entry.
                phase = frame["phase"]
                drained = not path.exists() or offset == path.stat().st_size
                due = (
                    last is None
                    or t - last >= 10_000_000_000
                    or (complete and drained)
                    or (phase in milestones and phase != last_phase)
                )
                if due and frame["png"] != last_name:
                    image_path = directory / frame["png"]
                    png = image_path.read_bytes()
                    digest = hashlib.sha256(png).hexdigest()
                    with Image.open(image_path) as img:
                        if (
                            hashlib.sha256(img.convert("RGB").tobytes()).hexdigest()
                            != frame["rgb_sha256"]
                        ):
                            raise RuntimeError(
                                "Saved pixels differ from the Gazebo camera readback"
                            )
                    media = {
                        "kind": "image-file",
                        "content_type": "image/png",
                        "content_bytes": png,
                        "content_sha256": digest,
                        "path": str(image_path),
                    }
                    request = StructuredModelPort._responses_input(
                        "Describe the image provided.", [media]
                    )
                    encoded = request[0]["content"][1]["image_url"].split(",", 1)[1]
                    if base64.b64decode(encoded) != png:
                        raise RuntimeError("Model image encoding differs from camera PNG")
                    started = time.time_ns() // 10**6
                    context = None
                    extras = []
                    if scene:
                        extras.append(image_media(draw_map(scene, frame), "Gazebo-map.png"))
                        order = ["current Gaussian camera frame", "synchronized simulator map"]
                        if reference.is_file():
                            with Image.open(reference) as photo:
                                extras.append(image_media(photo, "reference.png"))
                            order.append("archival comparison photograph of the requested building")
                        for item in history[-2:]:
                            with Image.open(directory / item["png"]) as old:
                                extras.append(image_media(old, item["png"]))
                            order.append(f"earlier onboard view at {item['simulation_time_ns']} ns")
                        pose = measurement(scene, frame)
                        sector = (
                            (
                                "Some of the mapped footprint lies in the horizontal "
                                "sector. It can still be occluded."
                            )
                            if pose["mapped_shape_in_horizontal_sector"]
                            else (
                                "The mapped building is outside the camera's horizontal "
                                "view on this frame."
                            )
                        )
                        context = dict(
                            task=scene["task"],
                            place=scene["name"],
                            image_order=order,
                            current_view_geometry=sector,
                            nearby_radius_m=scene["nearby_radius_m"],
                            map_and_pose=pose,
                            earlier_observations=history[-3:],
                        )
                    answer = observe_model(media, model, context=context, additional_images=extras)
                    if scene and answer["status"] == "completed":
                        history.append(
                            dict(
                                png=frame["png"],
                                simulation_time_ns=t,
                                judgment=answer["observation"]["image_judgment"],
                                reason=answer["observation"]["rationale_zh"],
                            )
                        )
                    out.write(
                        json.dumps(
                            dict(
                                png=frame["png"],
                                simulation_time_ns=t,
                                phase=frame["phase"],
                                requested_unix_ms=started,
                                completed_unix_ms=time.time_ns() // 10**6,
                                png_sha256=digest,
                                context=context,
                                additional_sha256=[m["content_sha256"] for m in extras],
                                **answer,
                            ),
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    last_name, last, last_phase = frame["png"], t, frame["phase"]
                    deadline = time.monotonic() + 120
            if complete and (not path.exists() or offset == path.stat().st_size):
                return
            time.sleep(0.25)
    raise TimeoutError("The live Gaussian frame stream stopped")


def export_flight(directory: Path, ffmpeg: Path):
    """Export the native camera timeline and six unaltered model input frames."""

    def records(name):
        return [json.loads(row) for row in (directory / name).read_bytes().splitlines()]

    frames = records("frames.jsonl")
    requests = records("model-observations.jsonl")
    observations = [r for r in requests if r["status"] == "completed"]
    times = [r["simulation_time_ns"] for r in frames]
    gaps = [(b - a) / 1e9 for a, b in zip(times, times[1:], strict=False)]
    if not gaps or min(gaps) <= 0 or not observations:
        raise ValueError("A monotonic Gazebo recording and completed model responses are required")
    indexed = {r["png"]: r for r in frames}
    playlist = ["ffconcat version 1.0"]
    for i, frame in enumerate(frames):
        name = frame["png"]
        if name != f"{i:05d}.png":
            raise ValueError(f"Unexpected recorded frame {name}")
        with Image.open(directory / name) as img:
            if hashlib.sha256(img.convert("RGB").tobytes()).hexdigest() != frame["rgb_sha256"]:
                raise ValueError(f"Pixel mismatch at {name}")
        playlist.append(f"file '{name}'")
        playlist.append("option framerate 1000")
        if i < len(gaps):
            playlist.append(f"duration {gaps[i]:.9f}")
    # The filenames above are generated by index. Resolve media relative to the receipt.
    timeline = directory / "frames.ffconcat"
    timeline.write_text("\n".join(playlist) + "\n", encoding="ascii")
    for r in observations:
        frame = indexed[r["png"]]
        if (
            r["image_sha256"] != file_hash(directory / r["png"])
            or r["simulation_time_ns"] != frame["simulation_time_ns"]
        ):
            raise ValueError(f"Model input mismatch at {r['png']}")

    def timestamp(ms):
        seconds, millis = divmod(ms, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"

    # Index observations at input exposure time. Never burn text into the camera pixels.
    starts_ms = [(r["simulation_time_ns"] - times[0]) // 1_000_000 for r in observations]
    end_ms = (times[-1] - times[0]) // 1_000_000 + 1
    cues = []
    for i, (start, following, r) in enumerate(
        zip(starts_ms, [*starts_ms[1:], end_ms], observations, strict=True), 1
    ):
        end = min(following, start + 3000)
        objects = ", ".join(r["observation"]["visible_objects"])
        cues.append(f"{i}\n{timestamp(start)} --> {timestamp(end)}\n{escape(objects)}\n")
    captions = directory / "model-observations.srt"
    captions.write_text("\n".join(cues), encoding="utf-8")
    movie = directory / "flight.mp4"
    subprocess.run(  # noqa: S603 - explicit tool argv; no shell.
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            timeline,
            "-i",
            captions,
            "-map",
            "0:v:0",
            "-map",
            "1:s:0",
            "-fps_mode:v",
            "vfr",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "16",
            "-c:s",
            "mov_text",
            "-disposition:s:0",
            "0",
            "-metadata:s:s:0",
            "handler_name=Model observations at capture time",
            "-video_track_timescale",
            "1000",
            "-movflags",
            "+faststart",
            "-y",
            movie,
        ],
        check=True,
    )
    subprocess.run(  # noqa: S603 - explicit tool argv; no shell.
        [ffmpeg, "-v", "error", "-i", movie, "-map", "0:v:0", "-f", "null", "-"], check=True
    )
    visit_time = next((f["simulation_time_ns"] for f in frames if f["phase"] == "CHECKPOINT"), None)
    tracking = [r for r in observations if r["phase"] in {"TRACK", "TRACKING_RECOVERY"}]
    outbound = next(
        (r for r in tracking if visit_time is None or r["simulation_time_ns"] < visit_time), None
    )
    inbound = next(
        (r for r in tracking if visit_time is not None and r["simulation_time_ns"] > visit_time),
        None,
    )
    checkpoint = next((r for r in observations if r["phase"] == "CHECKPOINT"), None)
    landing = next((r for r in observations if r["phase"] == "LANDING"), None)
    highlights = [observations[0], outbound, checkpoint, inbound, landing, observations[-1]]
    selected_names = {r["png"] for r in highlights if r is not None}
    chosen = [r for r in observations if r["png"] in selected_names]
    width, height = frames[0]["resolution"]
    sheet = Image.new("RGB", (3 * width, 2 * (height + 30)), "#18202b")
    draw = ImageDraw.Draw(sheet)
    for i, r in enumerate(chosen):
        x, y = i % 3 * width, i // 3 * (height + 30)
        with Image.open(directory / r["png"]) as img:
            sheet.paste(img.convert("RGB"), (x, y))
        seconds = (r["simulation_time_ns"] - times[0]) / 1e9
        draw.text(
            (x + 8, y + height + 7), f"{seconds:.1f} s   {r['phase']}   {r['png']}", fill="white"
        )
    sheet.save(directory / "model-frames.png")
    review = {
        "frames": len(frames),
        "observations_completed": len(observations),
        "observations_requested": len(requests),
        "rgb_resolution": [width, height],
        "observer_stages": observed_stages(frames, requests),
        "observer_phases": list(dict.fromkeys(r["phase"] for r in observations)),
        "simulator_seconds": (times[-1] - times[0]) / 1e9,
        "median_frame_gap_s": statistics.median(gaps),
        "max_frame_gap_s": max(gaps),
        "first_phase": frames[0]["phase"],
        "last_phase": frames[-1]["phase"],
        "shown_model_inputs": [r["png"] for r in chosen],
    }
    runtime = "gazebo" if directory.name == "onboard" else directory.name.removesuffix("-onboard")
    sim = directory.parent / runtime / "simulation"
    terminal = sim / "native-terminal-lifecycle.json"
    if terminal.is_file():
        landed = json.loads(terminal.read_bytes())
        review["px4_landing_confirmed"] = landed["landing_confirmed"]
        review["px4_terminal_state"] = landed["terminal_state"]
        review["camera_recording_closed"] = (directory / "complete.json").is_file()
        telemetry = json.loads((sim / "live-telemetry.json").read_bytes())
        review["last_pose_minus_last_frame_seconds"] = (
            telemetry["simulation_time_ns"] - times[-1]
        ) / 1e9
    (directory / "review.json").write_text(json.dumps(review, indent=2) + "\n")
    if (directory / "scene-context.json").exists():
        from campus_review import export_visit

        export_visit(directory, ffmpeg, frames, requests, review)
    print(json.dumps(review))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--view", required=True)
    parser.add_argument("--width", type=int, default=1297)
    parser.add_argument("--height", type=int, default=840)
    parser.add_argument("--seconds", type=int, default=10)
    parser.add_argument("--call-model", action="store_true")
    parser.add_argument("--model", default="gpt-4.1")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    receiver = CameraReceiver(file_hash(args.scene), args.output)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        def log_message(self, *unused):
            pass

        def end_headers(self):
            origin = self.headers.get("Origin", "")
            parsed = urlsplit(origin)
            if parsed.scheme == "http" and parsed.hostname == "127.0.0.1":
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            super().end_headers()

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Methods", "POST")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Camera-Frame")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            try:
                length = int(self.headers["Content-Length"])
                if self.path != "/frame" or not 0 < length <= 20 * 1024 * 1024:
                    raise ValueError("Unexpected local camera request")
                result = receiver.accept(
                    json.loads(self.headers["X-Camera-Frame"]), self.rfile.read(length)
                )
                body = json.dumps(result).encode()
                self.send_response(200)
            except (ValueError, KeyError, TypeError) as error:
                body = json.dumps({"error": str(error)}).encode()
                self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(WORKSPACE / "Caches" / "playwright"))
        command = [
            "node",
            str(Path(__file__).with_name("render-gaussians.mjs")),
            "--scene",
            str(args.scene),
            "--engine",
            str(args.engine),
            "--output",
            str(args.output),
            "--view",
            args.view,
            "--width",
            str(args.width),
            "--height",
            str(args.height),
            "--seconds",
            str(args.seconds),
            "--far",
            "100",
            "--frame-sink",
            f"http://127.0.0.1:{server.server_port}/frame",
        ]
        try:
            with (args.output / "renderer.log").open("w", encoding="utf-8") as log:
                subprocess.run(command, check=True, env=env, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603 - explicit tool argv; no shell.
        finally:
            server.shutdown()
            worker.join()
    if receiver.latest is None:
        raise RuntimeError("The actual camera did not deliver any frame")
    (args.output / "last-received.png").write_bytes(receiver.latest["content_bytes"])
    with (
        Image.open(args.output / "first-received.png") as received_image,
        Image.open(args.output / "raw-parity-reference.png") as rendered_image,
    ):
        pixel_parity = (
            received_image.convert("RGB").tobytes() == rendered_image.convert("RGB").tobytes()
        )
    if not pixel_parity:
        raise RuntimeError("Raw camera pixels differ from the same-frame canvas PNG")
    elapsed_ms = (
        receiver.frames[-1]["received_at_unix_ms"] - receiver.frames[0]["received_at_unix_ms"]
    )
    model_result = {"status": "not-requested"}
    if args.call_model:
        model_result = observe_model(receiver.latest, args.model)
        (args.output / "model-input.png").write_bytes(receiver.latest["content_bytes"])
        (args.output / "model-observation.json").write_text(
            json.dumps(model_result, indent=2) + "\n"
        )
    report = {
        "source_asset_sha256": receiver.asset_hash,
        "frames": receiver.frames,
        "delivered_fps": (len(receiver.frames) - 1) * 1000 / elapsed_ms if elapsed_ms else None,
        "raw_pixels_equal_canvas_png": pixel_parity,
        "scope": "Standalone moving Gaussian camera into existing Agent Core image interfaces",
        "local_inference_executed": False,
        "installed_sensor_connected": False,
        "flight_qualified": False,
        "model_call": model_result,
    }
    (args.output / "camera-delivery.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({**report, "frames": len(receiver.frames)}))


if __name__ == "__main__":
    if sys.argv[1:2] == ["export-flight"]:
        parser = argparse.ArgumentParser(description=export_flight.__doc__)
        parser.add_argument("directory", type=Path)
        parser.add_argument("ffmpeg", type=Path)
        args = parser.parse_args(sys.argv[2:])
        export_flight(args.directory.resolve(), args.ffmpeg.resolve())
    elif sys.argv[1:2] == ["observe-flight"]:
        parser = argparse.ArgumentParser(description=observe_flight.__doc__)
        parser.add_argument("directory", type=Path)
        parser.add_argument("--model", default="gpt-4.1")
        args = parser.parse_args(sys.argv[2:])
        observe_flight(args.directory, args.model)
        frames = args.directory / "frames.jsonl"
        if not frames.exists():
            raise SystemExit("No Gaussian camera recording")
        stages = observed_stages(
            [json.loads(row) for row in frames.read_bytes().splitlines()],
            [
                json.loads(row)
                for row in (args.directory / "model-observations.jsonl").read_bytes().splitlines()
            ],
        )
        print(json.dumps(stages), flush=True)
        if not all(stages.values()):
            raise SystemExit(
                "The observer did not return a description for each part of the round trip"
            )
    else:
        main()
