"""Create a run-owned Gazebo world whose required server plugins really load."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import platform
import shutil
import time
from pathlib import Path
from xml.etree import ElementTree as ET

from dronedream_agent_core.plugins.files import check_plain_plugin_path, read_plugin_file
from dronedream_agent_core.resources.xml import parse_xml
from dronedream_agent_core.reuse import reuse

_CUSTOM_MAGNETOMETER = "dronedream::Magnetometer"
_STOCK_MAGNETOMETER = "gz::sim::systems::Magnetometer"
_WIND = "gz::sim::systems::WindEffects"
# Optical extinction and ENU wind in m/s. Simulation presets, never real weather.
_SKIES = {"fog": (0.044, 0.4), "rain": (0.009, 1.6), "storm": (0.021, 3.0),
          "snow": (0.016, 0.8), "cloud": (0.003, 1.0), "overcast": (0.005, 1.2)}


def _child(parent: ET.Element, tag: str) -> ET.Element:
    found = parent.find(tag)
    return found if found is not None else ET.SubElement(parent, tag)


def _weather(world: ET.Element, preset: str) -> dict[str, object]:
    if preset not in _SKIES:
        raise ValueError("SIMULATION_WEATHER_INVALID")
    density, east = _SKIES[preset]
    fog = _child(_child(world, "scene"), "fog")
    _child(fog, "type").text = "quadratic"
    _child(fog, "density").text = str(density)
    _child(fog, "color").text = "0.76 0.81 0.87 1"
    _child(_child(world, "wind"), "linear_velocity").text = f"{east} 0 0"
    if not any(plugin.get("name") == _WIND for plugin in world.findall("./plugin")):
        plugin = ET.SubElement(world, "plugin", name=_WIND, filename="gz-sim-wind-effects-system")
        ET.SubElement(plugin, "force_approximation_scaling_factor").text = "0.12"
    return {"preset": preset, "fog_density": density, "wind_enu_mps": [east, 0, 0]}


def windy_vehicle(source: Path, output: Path) -> Path:
    """Enable Gazebo wind on the run-owned vehicle only, keeping its resource roots."""
    raw = read_plugin_file(source, limit=16 * 1024**2)
    root = parse_xml(raw, maximum_bytes=16 * 1024**2, maximum_elements=200_000)
    models = root.findall("./model")
    if root.tag != "sdf" or len(models) != 1:
        raise ValueError("SIMULATION_WEATHER_VEHICLE_INVALID")
    _child(models[0], "enable_wind").text = "true"
    for uri in root.iter("uri"):
        value = (uri.text or "").strip()
        if value and "://" not in value and not Path(value).is_absolute():
            uri.text = (source.parent / value).resolve().as_uri()
    target = output / "wind.sdf"
    check_plain_plugin_path(target)
    with target.open("xb") as file:
        ET.ElementTree(root).write(file, encoding="utf-8", xml_declaration=True)
    return target


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _host_rate() -> float:
    """Measure WSL clock discipline, independently of Gazebo workload and UTC jumps."""
    if "microsoft" not in platform.release().lower() or not hasattr(time, "CLOCK_MONOTONIC_RAW"):
        return 1.0
    # Sample before launch, never during a control tick. Bracket RAW so that
    # scheduling stalls cannot look like drift. No correction on uncertain hosts.
    samples = []
    try:
        for i in range(5):
            if i:
                time.sleep(0.06)
            before = time.monotonic()
            raw = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
            after = time.monotonic()
            if after - before > 0.0001:
                return 1.0
            samples.append(((before + after) / 2, raw))
    except OSError:
        return 1.0
    return _clock_ratio(samples)


def _clock_ratio(samples: list[tuple[float, float]]) -> float:
    rates = []
    for (start, raw_start), (end, raw_end) in zip(samples[:-1], samples[1:], strict=True):
        elapsed = end - start
        if not 0.04 <= elapsed <= 0.25:
            return 1.0
        rate = (raw_end - raw_start) / elapsed
        if not 0.9 <= rate <= 1.12:
            return 1.0
        rates.append(rate)
    if len(rates) < 4 or max(rates) - min(rates) > 0.003:
        return 1.0
    rate = (samples[-1][1] - samples[0][1]) / (samples[-1][0] - samples[0][0])
    return round(rate, 6) if abs(rate - 1) > 0.002 else 1.0


def _pace_world(world: ET.Element) -> float:
    # Only adjust an existing 1× profile in the private run copy. Preserve
    # physics steps, sensor sampling rates and deliberate fast/slow worlds.
    profiles = world.findall("physics")
    if len(profiles) != 1:
        return 1.0
    physics = profiles[0]
    try:
        step = float(physics.findtext("max_step_size", "0.001"))
        factor = float(physics.findtext("real_time_factor", "1"))
        rate = physics.find("real_time_update_rate")
        if not math.isfinite(step) or step <= 0 or factor != 1:
            return 1.0
        if rate is not None and not math.isclose(float(rate.text or "") * step, 1, abs_tol=1e-6):
            return 1.0
    except ValueError:
        return 1.0
    ratio = _host_rate()
    if ratio != 1:
        node = physics.find("real_time_factor")
        if node is None:
            node = ET.SubElement(physics, "real_time_factor")
        node.text = str(ratio)
        if rate is not None:
            rate.text = str(ratio / step)
    return ratio


# 功能：把最终服务器配置中的系统插件合并进本次运行的世界副本。
# 背景：Gazebo Harmonic 在世界已声明任一插件时会忽略 GZ_SIM_SERVER_CONFIG_PATH。
# 输入：只读世界、已逐层生成并验证的最终 server.config、尚不存在的输出目录。
# 输出：运行世界路径和可审计回执；不修改用户地图、Runtime 或原始配置。
def materialize_runtime_world_plugins(
    *, world_sdf: Path, server_config: Path, output: Path, sync_host: bool = False,
    weather: str = "",
) -> tuple[Path, dict[str, object]]:
    if output.exists():
        raise FileExistsError(output)
    check_plain_plugin_path(output)
    world_raw = read_plugin_file(world_sdf, limit=64 * 1024**2)
    config_raw = read_plugin_file(server_config, limit=4 * 1024**2)
    world_tree = ET.ElementTree(parse_xml(
        world_raw, maximum_bytes=64 * 1024**2, maximum_elements=1_000_000))
    config_tree = ET.ElementTree(parse_xml(
        config_raw, maximum_bytes=4 * 1024**2, maximum_elements=16_384))
    worlds = world_tree.findall("./world")
    plugins = config_tree.findall("./plugins/plugin")
    if world_tree.getroot().tag != "sdf" or len(worlds) != 1 or not plugins:
        raise ValueError("SIMULATION_RUNTIME_WORLD_INPUT_INVALID")
    world = worlds[0]
    atmosphere = _weather(world, weather) if weather else None
    clock_ratio = _pace_world(world) if sync_host else 1.0
    existing = world.findall("./plugin")
    names = [plugin.get("name") for plugin in existing]
    if any(not isinstance(name, str) or not name for name in names):
        raise ValueError("SIMULATION_RUNTIME_WORLD_PLUGIN_INVALID")
    custom_magnetometer = any(p.get("name") == _CUSTOM_MAGNETOMETER for p in plugins)
    if custom_magnetometer:
        for plugin in list(world.findall("./plugin")):
            if plugin.get("name") in {_CUSTOM_MAGNETOMETER, _STOCK_MAGNETOMETER}:
                world.remove(plugin)
        names = [plugin.get("name") for plugin in world.findall("./plugin")]
    inserted: list[str] = []
    for source in plugins:
        name = source.get("name")
        filename = source.get("filename")
        if not isinstance(name, str) or not name or not isinstance(filename, str) or not filename:
            raise ValueError("SIMULATION_RUNTIME_WORLD_PLUGIN_INVALID")
        if name in names:
            continue
        plugin = copy.deepcopy(source)
        # entity_name/entity_type are server-config routing attributes, not world-plugin fields.
        plugin.attrib.pop("entity_name", None)
        plugin.attrib.pop("entity_type", None)
        world.append(plugin)
        names.append(name)
        inserted.append(name)
    if custom_magnetometer and _STOCK_MAGNETOMETER in names:
        raise ValueError("SIMULATION_RUNTIME_WORLD_MAGNETOMETER_CONFLICT")
    required_custom = sorted(p.get("name") for p in plugins
                             if str(p.get("name", "")).startswith("dronedream::"))
    if any(name not in names for name in required_custom):
        raise ValueError("SIMULATION_RUNTIME_WORLD_PLUGIN_MISSING")
    output.mkdir(parents=True)
    runtime_world = output / "world.sdf"
    world_tree.write(runtime_world, encoding="utf-8", xml_declaration=True)
    # Relative Gazebo resources are resolved from the run-owned world
    # directory.  Freezing only world.sdf drops textures and meshes that were
    # present beside the qualified source world, so freeze the bounded resource
    # trees into the same run-owned directory as well.
    copied_resources: dict[str, dict[str, int]] = {}
    for directory_name in ("materials", "meshes", "media", "textures"):
        source_directory = world_sdf.parent / directory_name
        if not source_directory.exists():
            continue
        check_plain_plugin_path(source_directory)
        entries = list(source_directory.rglob("*"))
        files = sorted(path for path in entries if path.is_file())
        if len(entries) > 2_000:
            raise ValueError("SIMULATION_RUNTIME_WORLD_RESOURCE_LIMIT_EXCEEDED")
        if any(path.is_symlink() for path in entries):
            raise ValueError("SIMULATION_RUNTIME_WORLD_RESOURCE_LINK_FORBIDDEN")
        total_bytes = sum(path.stat().st_size for path in files)
        if total_bytes > 256 * 1024**2:
            raise ValueError("SIMULATION_RUNTIME_WORLD_RESOURCE_LIMIT_EXCEEDED")
        # Start with independent files, without inheriting another snapshot's read-only bit.
        shutil.copytree(
            source_directory, output / directory_name, symlinks=False, copy_function=shutil.copyfile
        )
        reuse(output, ((output / path.relative_to(world_sdf.parent), "") for path in files))
        copied_resources[directory_name] = {
            "file_count": len(files),
            "total_bytes": total_bytes,
        }
    result: dict[str, object] = {
        **({"weather": atmosphere} if atmosphere else {}),
        "schema_version": "dronedream.simulation-runtime-world.v1",
        "source_world_sha256": _sha(world_raw),
        "source_server_config_sha256": _sha(config_raw),
        "runtime_world_sha256": _sha(runtime_world.read_bytes()),
        "host_clock_ratio": clock_ratio,
        "inserted_plugins": inserted,
        "required_custom_plugins": required_custom,
        "stock_magnetometer_removed": custom_magnetometer,
        "copied_resources": copied_resources,
        "qualification_granted": False,
    }
    (output / "runtime-world.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return runtime_world, result
