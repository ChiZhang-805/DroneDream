"""One opt-in Genie 4 view of a generated Free Flight world.

Python 3.11+, google-genai>=3.5, websockets>=15, Pillow>=11.
Run this local helper for one paid preview. No automatic reconnect or key sharing.
"""

import asyncio
import base64
import json
import os
from contextlib import suppress
from io import BytesIO

from neural import ORIGINS

PORT = 17488
SECONDS = 10
KEYS = ("key_w", "key_s", "key_a", "key_d", "arrow_left", "arrow_right")


def project_key():
    name = "GEMINI_API_KEY_DroneDream"
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as env:
                return winreg.QueryValueEx(env, name)[0].strip()
        except OSError:
            return ""
    return os.environ.get(name, "").strip()


def setup(raw):
    from PIL import Image

    if not isinstance(raw, str) or len(raw) > 200000:
        raise ValueError
    item = json.loads(raw)
    if not isinstance(item, dict) or set(item) != {"prompt", "image", "seconds"}:
        raise ValueError
    prompt = item["prompt"]
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 480:
        raise ValueError
    if item["seconds"] != SECONDS or not isinstance(item["image"], str):
        raise ValueError
    # Re-encode only the synthetic scene pixels. No metadata or sidecar content.
    with Image.open(BytesIO(base64.b64decode(item["image"], validate=True))) as image:
        if image.format != "JPEG" or image.size != (640, 360):
            raise ValueError
        output = BytesIO()
        image.convert("RGB").save(output, format="JPEG", quality=90)
    return {
        "event_type": "world_setup",
        "world_prompt": {"text": prompt.strip()},
        "reference_image": {
            "mime_type": "image/jpeg",
            "data": base64.b64encode(output.getvalue()).decode("ascii"),
        },
    }


async def drive(socket, session):
    held = set()
    async for raw in socket:
        if raw == "stop":
            return
        if not isinstance(raw, str) or len(raw) > 100:
            raise ValueError
        keys = json.loads(raw)
        if not isinstance(keys, list) or not all(k in KEYS for k in keys):
            raise ValueError
        active = set(keys)
        for key in sorted(held ^ active):
            await session.send({
                "event_type": "user_action",
                "action": "key_down" if key in active else "key_up",
                "input": key,
            })
        held = active


async def watch(frames, session):
    """Keep one receiver alive through the completion acknowledgement."""
    async for event in session.receive():
        if event.event_type == "step.delta":
            delta = event.delta
            if delta.type == "video" and delta.data:
                frame = base64.b64decode(delta.data, validate=True)
                if len(frame) > 3000000 or not frame.startswith(b"\xff\xd8"):
                    raise ValueError
                if frames.full():
                    frames.get_nowait()
                    frames.task_done()
                frames.put_nowait(frame)
        elif event.event_type == "interaction.completed":
            return True
        elif event.event_type in {"error", "interaction.failed", "interaction.cancelled"}:
            raise RuntimeError("World stream ended early")
    raise RuntimeError("World stream disconnected")


async def display(socket, frames):
    while True:
        frame = await frames.get()
        try:
            await socket.send(frame)
        finally:
            frames.task_done()


async def preview(socket, api, initial):
    """Bound the stream on the server even if the page closes or stops reading."""
    params = {"api_version": "v1beta"}
    async with asyncio.timeout(15):
        interaction = await api.create(model="genie-4", **params)
    finished = False

    async def terminal():
        # A late acknowledgement can race a socket close. A successful write
        # to the socket alone is not a receipt from the generation service.
        try:
            async with asyncio.timeout(3):
                record = await api.get(interaction.id, include_input=False, **params)
                return record.status
        except Exception:
            return None

    try:
        async with asyncio.timeout(SECONDS + 28):
            async with api.connect(interaction.id, **params) as session:
                frames = asyncio.Queue(maxsize=5)
                receiver = asyncio.create_task(watch(frames, session))
                workers = []
                requested = False
                try:
                    deadline = asyncio.get_running_loop().time() + SECONDS
                    await asyncio.wait_for(session.send(initial), timeout=min(3, SECONDS))
                    workers = [asyncio.create_task(drive(socket, session)),
                               asyncio.create_task(display(socket, frames))]
                    done, _ = await asyncio.wait(
                        [receiver, *workers],
                        timeout=max(0, deadline - asyncio.get_running_loop().time()),
                        return_when=asyncio.FIRST_COMPLETED
                    )
                    workers[0].cancel()
                    # No more controls or generation time. Continue delivering
                    # video already in transit while awaiting the terminal event.
                    if not receiver.done():
                        await asyncio.wait_for(session.complete(), timeout=2)
                        requested = True
                    finished = await asyncio.wait_for(asyncio.shield(receiver), timeout=10)
                    for job in workers:
                        if job in done and not job.cancelled():
                            job.result()
                except Exception:
                    if not requested:
                        with suppress(Exception):
                            await asyncio.wait_for(session.cancel(), timeout=2)
                    status = await terminal()
                    finished = status in {"completed", "failed", "cancelled"}
                    if status != "completed":
                        if not finished and requested:
                            with suppress(Exception):
                                await asyncio.wait_for(session.cancel(), timeout=2)
                        raise
                finally:
                    if finished and workers:
                        with suppress(TimeoutError):
                            await asyncio.wait_for(frames.join(), timeout=.12)
                    receiver.cancel()
                    for job in workers:
                        job.cancel()
                    await asyncio.gather(receiver, *workers, return_exceptions=True)
    finally:
        if not finished:
            try:
                async with asyncio.timeout(5):
                    await api.cancel(interaction.id, **params)
            except Exception:
                # A late cancellation can race an already completed stream.
                # Query only this interaction and never start a second one.
                if await terminal() not in {"completed", "failed", "cancelled"}:
                    raise RuntimeError("World completion unconfirmed") from None


async def main():
    from google import genai
    from websockets.asyncio.server import serve

    key = project_key()
    if not key:
        raise SystemExit("Configure GEMINI_API_KEY_DroneDream before starting this preview.")
    claimed = False
    stop = asyncio.Event()

    async def handle(socket):
        nonlocal claimed
        if (socket.request.path != "/world" or
                socket.request.headers.get("Host") != f"127.0.0.1:{PORT}"):
            await socket.close(1008)
            return
        try:
            initial = setup(await asyncio.wait_for(socket.recv(), timeout=5))
        except (TimeoutError, ValueError, OSError, TypeError):
            await socket.close(1008)
            return
        if claimed:
            await socket.close(1013)
            return
        claimed = True
        try:
            options = {"api_version": "v1beta", "retry_options": {"attempts": 1}}
            async with genai.Client(api_key=key, vertexai=False, http_options=options).aio as ai:
                await preview(socket, ai.interactions, initial)
            await socket.close(1000)
        except Exception:
            # Provider exceptions can contain request content and credentials.
            await socket.close(1011, "Check Gemini API access and session status")
        finally:
            stop.set()

    async with serve(handle, "127.0.0.1", PORT, origins=ORIGINS, compression=None,
                     max_size=200000, close_timeout=2):
        await stop.wait()


if __name__ == "__main__":
    asyncio.run(main())
