from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from dronedream_agent_core.runtime import world as runtime_world
from dronedream_agent_core.runtime.world import materialize_runtime_world_plugins


@pytest.mark.parametrize("preset", ["fog", "rain", "storm", "snow", "cloud", "overcast"])
def test_weather_isolated_from_source_and_no_duplicate_wind(tmp_path, preset):
    source = _write(tmp_path / "world.sdf", "<sdf version='1.9'><world name='w'/></sdf>")
    vehicle = _write(tmp_path / "model.sdf", "<sdf version='1.9'><model name='x'/></sdf>")
    config = _write(
        tmp_path / "server.config",
        "<server_config><plugins><plugin filename='gz-sim-wind-effects-system' "
        "name='gz::sim::systems::WindEffects'/></plugins></server_config>",
    )
    output = tmp_path / "render"
    path, receipt = materialize_runtime_world_plugins(
        world_sdf=source, server_config=config, output=output, weather=preset)
    sphere = ET.parse(path).find("./world")
    assert sphere.findtext("scene/fog/type") == "quadratic"
    assert float(sphere.findtext("scene/fog/density")) > 0
    assert float(sphere.findtext("wind/linear_velocity").split()[0]) > 0
    assert len(sphere.findall("plugin[@name='gz::sim::systems::WindEffects']")) == 1
    assert receipt["weather"]["preset"] == preset
    assert receipt["qualification_granted"] is False
    runtime = runtime_world.windy_vehicle(vehicle, output)
    assert ET.parse(runtime).findtext("model/enable_wind") == "true"
    assert b"wind" not in vehicle.read_bytes()
    assert b"fog" not in source.read_bytes()
    with pytest.raises(ValueError, match="SIMULATION_WEATHER_INVALID"):
        materialize_runtime_world_plugins(
            world_sdf=source, server_config=config, output=tmp_path / "reject", weather="bad")


def test_host_pacing_rejects_jumps_and_ignores_normal_clock_noise():
    samples = [(i * 0.06, i * 0.06545454) for i in range(5)]
    assert runtime_world._clock_ratio(samples) == pytest.approx(1.090909)
    assert runtime_world._clock_ratio(samples[:3]) == 1
    assert runtime_world._clock_ratio([(i * 0.06, i * 0.06001) for i in range(5)]) == 1
    for end in [0.255, 0.5, float("nan"), -0.1]:
        assert runtime_world._clock_ratio([*samples[:-1], (0.24, end)]) == 1


@pytest.mark.parametrize("rate,factor,adjust", [
    ("250", "", True), ("250", "1", True), ("0", "", False),
    ("200", "", False), ("250", "0.5", False), ("250", "2", False),
])
def test_only_host_paced_runs_adjust_the_private_world(tmp_path, monkeypatch, rate, factor, adjust):
    monkeypatch.setattr(runtime_world, "_host_rate", lambda: 1.09)
    speed = f"<real_time_factor>{factor}</real_time_factor>" if factor else ""
    sdf = ("<sdf version='1.9'><world name='w'><physics name='runtime' type='ode'>"
           "<max_step_size>0.004</max_step_size>"
           f"<real_time_update_rate>{rate}</real_time_update_rate>{speed}</physics></world></sdf>")
    source = _write(tmp_path / "world.sdf", sdf)
    config = _write(
        tmp_path / "server.config",
        "<server_config><plugins><plugin filename='physics' name='Physics'/>"
        "</plugins></server_config>",
    )
    for sync in (False, True):
        path, receipt = materialize_runtime_world_plugins(
            world_sdf=source, server_config=config, output=tmp_path / str(sync), sync_host=sync)
        physics = ET.parse(path).find("./world/physics")
        assert source.read_text() == sdf
        assert physics.findtext("max_step_size") == "0.004"
        assert receipt["host_clock_ratio"] == (1.09 if sync and adjust else 1)
        assert physics.findtext("real_time_factor", "") == ("1.09" if sync and adjust else factor)
        expected = 272.5 if sync and adjust else float(rate)
        assert float(physics.findtext("real_time_update_rate")) == expected


def _write(path: Path, value: str) -> Path:
    path.write_text(value, encoding="utf-8")
    return path


def test_materializes_missing_and_replaces_stock_magnetometer(tmp_path):
    world = _write(
        tmp_path / "world.sdf",
        """<sdf version='1.9'><world name='w'>
      <plugin filename='physics' name='gz::sim::systems::Physics'/>
      <plugin filename='stock-mag' name='gz::sim::systems::Magnetometer'/>
    </world></sdf>""",
    )
    config = _write(
        tmp_path / "server.config",
        (
            "<server_config><plugins>\n      <plugin entity_name='*' entity_type='world' "
            "filename='physics' name='gz::sim::systems::Physics'/>\n      <plugin "
            "entity_name='*' entity_type='world' filename='/runtime/mag.so' "
            "name='dronedream::Magnetometer'><wire_contract>x</wire_contract></plugin>\n    "
            "  <plugin entity_name='*' entity_type='world' filename='/runtime/camera.so' "
            "name='dronedream::NativeCameraClock'/>\n    </plugins></server_config>"
        ),
    )
    runtime, receipt = materialize_runtime_world_plugins(
        world_sdf=world, server_config=config, output=tmp_path / "runtime"
    )
    plugins = ET.parse(runtime).findall("./world/plugin")
    names = [p.get("name") for p in plugins]
    assert names == [
        "gz::sim::systems::Physics",
        "dronedream::Magnetometer",
        "dronedream::NativeCameraClock",
    ]
    assert all("entity_name" not in p.attrib and "entity_type" not in p.attrib for p in plugins)
    assert receipt["stock_magnetometer_removed"] is True


def test_materializes_full_config_when_world_has_no_plugins(tmp_path):
    world = _write(tmp_path / "world.sdf", "<sdf version='1.9'><world name='w'/></sdf>")
    config = _write(
        tmp_path / "server.config",
        """<server_config><plugins>
      <plugin filename='physics' name='gz::sim::systems::Physics'/>
      <plugin filename='scene' name='gz::sim::systems::SceneBroadcaster'/>
    </plugins></server_config>""",
    )
    runtime, _ = materialize_runtime_world_plugins(
        world_sdf=world, server_config=config, output=tmp_path / "runtime"
    )
    assert [p.get("name") for p in ET.parse(runtime).findall("./world/plugin")] == [
        "gz::sim::systems::Physics",
        "gz::sim::systems::SceneBroadcaster",
    ]


def test_rejects_reusing_output(tmp_path):
    world = _write(tmp_path / "world.sdf", "<sdf version='1.9'><world name='w'/></sdf>")
    config = _write(
        tmp_path / "server.config",
        "<server_config><plugins><plugin filename='p' name='n'/></plugins></server_config>",
    )
    output = tmp_path / "runtime"
    output.mkdir()
    with pytest.raises(FileExistsError):
        materialize_runtime_world_plugins(world_sdf=world, server_config=config, output=output)


def test_materializes_relative_world_resources(tmp_path):
    materials = tmp_path / "materials" / "textures"
    materials.mkdir(parents=True)
    texture = materials / "campus-surface.ppm"
    texture.write_bytes(b"P6\n1 1\n255\n\x00\x80\x00")
    world = _write(
        tmp_path / "world.sdf",
        """<sdf version='1.9'><world name='w'>
      <plugin filename='physics' name='gz::sim::systems::Physics'/>
    </world></sdf>""",
    )
    config = _write(
        tmp_path / "server.config",
        """<server_config><plugins>
      <plugin filename='physics' name='gz::sim::systems::Physics'/>
    </plugins></server_config>""",
    )

    _, receipt = materialize_runtime_world_plugins(
        world_sdf=world, server_config=config, output=tmp_path / "runtime"
    )

    copied = tmp_path / "runtime" / "materials" / "textures" / texture.name
    assert copied.read_bytes() == texture.read_bytes()
    assert receipt["copied_resources"]["materials"]["file_count"] == 1
