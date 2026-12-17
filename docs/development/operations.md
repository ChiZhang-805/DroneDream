# Runpod Gazebo Visualization

## Development/demo setup

This consolidates the former Runpod setup checklist. It describes a
single-operator development or demo environment, not a public multi-user service.
Use the [local setup](setup.md) and
[PX4/Gazebo runner contract](px4.md) for dependency and runner details.

1. Prepare a persistent volume and only the required ports: `5173`, `8000`,
   `6080`, and optionally `8888`. Restrict access to development services.
2. Clone DroneDream and PX4-Autopilot under `/workspace`; install PX4 and the
   optional GUI/noVNC dependencies described below.
3. Create the API and worker Python environments, then start the API, worker,
   and frontend with the [development commands](development.md).
4. Validate `real_cli + heuristic` before `real_cli + gpt`.

Configuration examples must use placeholders such as
`APP_SECRET_KEY=<APP_SECRET_KEY>` and `DATABASE_URL=<DATABASE_URL>`.
Provider keys entered per experiment are encrypted with `APP_SECRET_KEY` and
must not be placed in a shared `.env` file. Setup remains multi-step; these
instructions do not imply a one-command bootstrap exists.

## 1) Default mode (recommended)

DroneDream remains **headless by default** for real_cli + PX4/Gazebo runs.

- Keep `PX4_GAZEBO_HEADLESS=true` for normal optimization throughput.
- GPT tuning and real_cli execution do **not** require GUI.
- Frontend trajectory replay is artifact-based (post-run), so it does not change simulator runtime behavior.

## 2) Browser trajectory replay

`TrialDetail` now includes a **Trajectory replay** panel that renders JSON artifacts in-browser.

- Replay source priority: `trajectory*.json` first, then `telemetry*.json`.
- Optional reference path is rendered when a reference-track JSON artifact is available.
- Replay controls: Play/Pause, Reset, speed (0.5x/1x/2x/4x), scrubber.
- If artifacts are missing or invalid, the page shows an empty/error state instead of crashing.

## 3) Optional Gazebo live view on Runpod (demo/debug)

This mode is optional and should only be enabled when you explicitly want GUI visualization.

### 3.1 Expose Runpod HTTP port

In Runpod **Edit Pod**, expose HTTP port `6080`.

### 3.2 Install noVNC dependencies inside the container

```bash
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y xvfb x11vnc fluxbox novnc websockify wmctrl x11-utils
```

### 3.3 Start the helper script

```bash
export VNC_PASSWORD='<strong-password>'
bash tools/simulators/vnc.sh
```

Expected output:

```text
noVNC listening on 0.0.0.0:6080
Open Runpod 6080 HTTP proxy URL.
```

### 3.4 Configure frontend + simulator env

```bash
VITE_GAZEBO_VIEWER_URL=https://<pod-id>-6080.proxy.runpod.net/vnc.html?autoconnect=1&resize=scale&view_clip=0
PX4_GAZEBO_HEADLESS=false
DISPLAY=:99
GEOMETRY=1600x900x24
PX4_GAZEBO_VNC_DESKTOP_GEOMETRY=1600x900x24
PX4_GAZEBO_LAUNCH_GUI_CLIENT=true
PX4_GAZEBO_GUI_COMMAND=
PX4_GAZEBO_RAW_GUI_COMMAND="gz sim -g"
PX4_GAZEBO_GUI_WINDOW_TITLE="Gazebo Sim"
PX4_GAZEBO_GUI_WINDOW_MODE=fill
PX4_GAZEBO_GUI_WINDOW_GEOMETRY=fill
PX4_GAZEBO_DRAW_TRACK_MARKER=true
PX4_GAZEBO_TRACK_MARKER_Z_OFFSET=0.03
PX4_GAZEBO_TRACK_MARKER_COLOR="0 0.8 1 1"
PX4_GAZEBO_TRACK_MARKER_LINE_WIDTH=0.08
LIBGL_ALWAYS_SOFTWARE=1
QT_X11_NO_MITSHM=1
```


The frontend iframe normalizes the noVNC URL to enforce `autoconnect=1`, `resize=scale`, and `view_clip=0` for better embedded scaling behavior.
`gazebo_gui.sh` defaults to `fill` mode and tries to maximize/fill Gazebo in the noVNC desktop. Switch to centered 1280x720 mode with:

```bash
PX4_GAZEBO_GUI_WINDOW_MODE=center
PX4_GAZEBO_GUI_WINDOW_GEOMETRY=center
PX4_GAZEBO_GUI_WINDOW_WIDTH=1280
PX4_GAZEBO_GUI_WINDOW_HEIGHT=720
```

Avoid `PX4_GAZEBO_GUI_COMMAND="gz sim -g"` because it bypasses the bundled wrapper (`tools/simulators/gazebo_gui.sh`) and its wmctrl-based fill/center/geometry handling. Keep `PX4_GAZEBO_GUI_COMMAND` blank (default) or point it to the wrapper script, and customize the real GUI launch with `PX4_GAZEBO_RAW_GUI_COMMAND`.
If `wmctrl` is unavailable, the wrapper logs a warning and continues without blocking the simulation.

Then restart frontend (and backend/worker when needed) so env changes take effect.

Open JobDetail/TrialDetail to view the iframe panel.

> noVNC/Xvfb only gives you a virtual desktop. To see Gazebo in that desktop,
> the Gazebo GUI client must also run. The wrapper supports auto-launching
> `gz sim -g` when GUI mode is explicitly enabled.

If Gazebo still appears stuck in the top-left or clipped, check:

- `command -v wmctrl`
- `command -v xdpyinfo`
- `$LOG_DIR/window-manager.log` (default:
  `<repo>/artifacts/vnc-logs/window-manager.log`)
- per-trial `gui_stdout.log` / `gui_stderr.log`
- `launch_config.json` (`gui_command`, `PX4_GAZEBO_GUI_WINDOW_MODE`)

## 4) Draw reference track in Gazebo

When `PX4_GAZEBO_DRAW_TRACK_MARKER=true`, DroneDream draws the current
trial's `reference_track.json` into Gazebo after world/PX4 readiness and before
offboard execution starts.

- The marker is projected onto the ground plane (`z = PX4_GAZEBO_TRACK_MARKER_Z_OFFSET`,
  default `0.03`) so the path is visible as a ground guide line.
- `circle` tracks appear as closed loops; `u_turn` / `lemniscate` render their
  own shapes from the generated reference points.
- This mode is intended for GUI demo/debug workflows, not large-scale headless
  GPT optimization batches.
- Marker failure is non-fatal by default. Set `PX4_GAZEBO_REQUIRE_TRACK_MARKER=true`
  only when you want missing markers to fail the trial.

If Gazebo shows `x500_0` but no track marker, inspect:

- `track_marker_stdout.log`
- `track_marker_stderr.log`
- `launch_config.json` (`track_marker_enabled` should be `true`)

### 4.1 Manual fallback verification

If you need to verify GUI attach manually in a terminal:

```bash
export DISPLAY=:99
export LIBGL_ALWAYS_SOFTWARE=1
export QT_X11_NO_MITSHM=1
gz sim -g
```

## 5) Warnings / limitations

- Runpod noVNC proxy is public if exposed; control access yourself.
- Use this mode for demo/debug only.
- GUI mode may reduce PX4/Gazebo performance.
- `LIBGL_ALWAYS_SOFTWARE=1` forces software rendering and can increase CPU usage significantly.
- Avoid enabling GUI during expensive batch tuning unless visualization is intentionally required.
- Recommended batch optimization path: keep headless mode on and use trajectory replay artifacts.
- Multi-worker concurrent visualization is not supported by the bundled setup.
