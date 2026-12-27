"""Select a stable process-local WSL renderer without changing global settings."""

import json
import os
import subprocess
import sys
from pathlib import Path

from dronedream_agent_core.graphics.lifetime import prepare_render_process_environment


def pace_camera(selected: dict[str, str], original: dict[str, str], profile: str) -> None:
    """Bound software sensor work in the private Gazebo child environment."""
    if selected.get("GALLIUM_DRIVER") not in (None, "llvmpipe"):
        return
    active = profile == "responsive-control"
    if "LP_NUM_THREADS" not in original:
        cores = os.cpu_count() or 4
        selected["LP_NUM_THREADS"] = str(min(6, max(1, cores - 2))) if active else "4"
    if active and "LP_NATIVE_VECTOR_WIDTH" not in original:
        # Keep first-use SIMD compilation bounded when the camera starts
        # moving. Other renderers and explicit process settings win above.
        selected["LP_NATIVE_VECTOR_WIDTH"] = "128"
    if active and "GALLIVM_PERF" not in original:
        # Avoid long first-use LLVM optimisation stalls during takeoff and
        # translation. This flag affects llvmpipe, never the PX4 clock.
        selected["GALLIVM_PERF"] = "nopt"
    if (
        active
        and selected.get("GALLIUM_DRIVER") == "llvmpipe"
        and selected.get("XDG_CACHE_HOME")
        and selected["XDG_CACHE_HOME"] != original.get("XDG_CACHE_HOME")
        and "MESA_SHADER_CACHE_DISABLE" not in original
        and "MESA_SHADER_CACHE_DIR" not in selected
    ):
        # A per-flight cache is discarded on exit. Avoid cold shader writes
        # while the software renderer is also servicing the two cameras.
        selected.setdefault("MESA_SHADER_CACHE_DISABLE", "true")


# 功能：
#   在独立、有限时长的进程中建立 EGL 上下文，读取真实渲染器名称，不加载到控制进程。
# 输入：
#   environment：仅供图形探测子进程使用的环境副本。
# 输出：
#   renderer：有限渲染器名称；失败返回 None，不公开底层输出或环境中的凭证。
def _probe_renderer(environment: dict[str, str]) -> str | None:
    try:
        result = subprocess.run([sys.executable, "-m", "dronedream_agent_core.graphics.probe"],
            env={**environment, "EGL_PLATFORM": "surfaceless", "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, timeout=8, check=False)
        if result.returncode or len(result.stdout) > 4096:
            return None
        renderer = json.loads(result.stdout).get("renderer")
        if not isinstance(renderer, str) or not 1 <= len(renderer) <= 256:
            return None
        return renderer
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


# 功能：
#   将实际探测的硬件渲染器与软件回退区分；名称不作为图像等价或飞行合格证明。
# 输入：
#   renderer：探测返回的有限名称。
# 输出：
#   hardware：非软件栅格器且具有有效名称时为真。
def _hardware(renderer: str | None) -> bool:
    return bool(renderer and not any(name in renderer.lower()
        for name in ("llvmpipe", "softpipe", "software", "basic render", "warp")))


# 功能：
#   1. WSL 默认采用限线程软件渲染，避免 D3D12 相机流在长程 Gazebo 运行中累积共享缓冲。
#   2. 只有显式实验开关才探测硬件；用户显式配置的图形环境始终保持原值。
#   3. 软件选择只影响仿真像素生成，不改变控制周期、碰撞门槛或飞行合格判定。
# 输入：
#   environment：运行环境；保持父环境及 PX4、模型进程不变。
# 输出：
#   selected、receipt：独立的渲染进程环境与不含凭据的探测回执。
def select_render_process_environment(environment: dict[str, str]) -> tuple[dict, dict]:
    selected = dict(environment)
    receipt = {"selection": "unchanged", "probes": [], "flight_qualification_granted": False}
    if (sys.platform != "linux" or not Path("/dev/dxg").exists()
            or any(selected.get(key) for key in ("GALLIUM_DRIVER", "LIBGL_ALWAYS_SOFTWARE",
                "MESA_D3D12_DEFAULT_ADAPTER_NAME", "EGL_PLATFORM"))):
        return selected, receipt
    if selected.get("DRONEDREAM_ALLOW_EXPERIMENTAL_WSL_GPU_RENDERING") != "1":
        # A short probe can prove that D3D12 starts, but cannot prove bounded
        # memory over a multi-hour camera session. Long-run acceptance reproduced
        # linear anonymous render-buffer growth on a correctly selected NVIDIA
        # D3D12 adapter. Do not spend a probe or select it in the stable default.
        # Bound llvmpipe workers without replacing an explicit CPU budget.
        selected.update(
            GALLIUM_DRIVER="llvmpipe",
            LIBGL_ALWAYS_SOFTWARE="1",
        )
        selected.setdefault("LP_NUM_THREADS", "8")
        receipt.update(
            selection="stable-wsl-software",
            renderer="llvmpipe",
            reason="bounded-long-run-render-memory",
        )
        return selected, receipt
    original = _probe_renderer(selected)
    receipt["probes"].append({"candidate": "default", "renderer": original})
    if _hardware(original):
        return selected, receipt
    fallback = None
    for adapter in (None, "NVIDIA", "AMD", "Intel(R) Arc"):
        candidate = {**selected, "GALLIUM_DRIVER": "d3d12"}
        if adapter is not None:
            candidate["MESA_D3D12_DEFAULT_ADAPTER_NAME"] = adapter
        try:
            probe_environment, _ = prepare_render_process_environment(candidate)
        except (OSError, ValueError):
            continue
        renderer = _probe_renderer(probe_environment)
        receipt["probes"].append({"candidate": adapter or "d3d12-default", "renderer": renderer})
        if not _hardware(renderer) or not renderer.startswith("D3D12 ("):
            continue
        if fallback is None:
            fallback = candidate, renderer
        if adapter is not None and adapter.lower() in renderer.lower():
            fallback = candidate, renderer
            break
    if fallback is not None:
        selected, renderer = fallback
        receipt.update(selection="probed-wsl-hardware", renderer=renderer)
    return selected, receipt
