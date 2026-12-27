"""Upload integrity, authored semantics and controlled image supervision tests."""

import hashlib
import importlib.util
import json
import zipfile
from io import BytesIO
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from dronedream_agent_core.training.vision.corruptions import (
    RenderCorruption,
    corrupt_rendered_pair,
)
from dronedream_agent_core.training.vision.world import bind_render_resources


# 功能：
#   独立载入无自动主入口执行的准备工具。
# 输入：
#   name：当前仓库明确的脚本文件名。
# 输出：
#   module：用于直接调用纯逻辑的测试模块。
def script(name):
    path = Path(__file__).parents[2] / "scripts" / name
    spec = importlib.util.spec_from_file_location("tool_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_reference_frames_keep_exact_stereo_time_and_unique_depth():
    tools = run_path(str(Path(__file__).parents[2] / "training/data/records.py"))
    start = 1403715523912143104
    left = start + np.array([0, 50, 100, 150], dtype=np.int64)
    right = start + np.array([0, 100, 151, 200], dtype=np.int64)
    times, a, b = tools["stereo_pairs"](left, right)
    assert times.tolist() == [start, start + 100]
    assert a.tolist() == [0, 2] and b.tolist() == [0, 1]
    assert tools["nearest"]([0, 49, 51, 99], [0, 51, 120], 10) == {0: 0, 2: 1}
    with pytest.raises(ValueError):
        tools["stereo_pairs"](left, [0, 1, 1])
    with pytest.raises(ValueError):
        tools["nearest"]([0, 2, 1], [0, 1, 2], 1)


def test_sounding_joins_complementary_fields_without_filling_absent_imu():
    tools = run_path(str(Path(__file__).parents[2] / "training/data/telemetry.py"))
    fields = b"tsec gnss utme utmn height pres temodtemp shttemp shtrhum\n"
    weather = (fields + b"-9999 0 0 0 0 -9999 -9999 -9999 -9999\n"
               b"1 3 1 2 3 75000 -9999 -9999 -9999\n1 3 1 2 3 -9999 5 -9999 -9999\n"
               b"1.25 3 2 2 3 75002 6 7 80\n")
    recorder = (b"tsec gnss utme utmn height imup imuq imur accx accy accz\n"
                b"1.25 3 2 2 3 0.1 0.2 0.3 1 2 -9.8\n")
    with zipfile.ZipFile(BytesIO(), "w") as z:
        z.writestr("a_pprz.tab", weather)
        data = tools["alpine"](z, "a_pprz.tab")
        assert not data["gyro_accel_valid"].any()
        assert data["time_ns"].tolist() == [10**9, 1250000000]
        assert data["weather"][0].tolist() == [75000, 5, 0, 0]
        assert data["weather_valid"][0].tolist() == [True, True, False, False]
        z.writestr("a_p2_fr.tab", recorder)
        assert tools["alpine"](z, "a_pprz.tab")["gyro_accel_valid"].all(1).tolist() == [False, True]
        z.writestr("b_pprz.tab", weather)
        z.writestr("b_p2_fr.tab", recorder.replace(b"2 2 3", b"5 2 3"))
        with pytest.raises(ValueError, match="tracks disagree"):
            tools["alpine"](z, "b_pprz.tab")


def test_motion_history_excludes_future_signals_and_jumps(tmp_path):
    folder = Path(__file__).parents[2] / "training/data"
    series = run_path(str(folder/"telemetry.py"))["series"]
    outdoor = run_path(str(folder/"dataset.py"))["outdoor"]
    times = np.arange(1, 8)*100000000
    pos = np.column_stack(([0, 1, 2, 80, 81, 82, 83], np.zeros((7, 2))))
    data = series(times, pos, .2, payload=np.arange(7))
    np.savez(tmp_path/"test.npz", member="source", source="binding", **data)
    row = dict(dataset="outdoor", path="test.npz", sha256="binding", member="source")
    pairs = list(outdoor(tmp_path, row, 2))
    assert len(pairs) == 3
    assert [int(x["payload"][-1]) for x, _ in pairs] == [1, 4, 5]
    assert all(y[1].tolist() == [1, 0, 0] for _, y in pairs)
    with pytest.raises(ValueError):
        series(times[::-1], pos, .2)
    with pytest.raises(ValueError):
        next(outdoor(tmp_path, dict(row, member="other"), 2))


def test_forest_scan_waits_for_last_return_and_keeps_nearest_range():
    scan = run_path(str(Path(__file__).parents[2] / "training/data/telemetry.py"))["scan"]
    data = bytearray(64)
    for i, x in enumerate((7., 3.)):
        np.ndarray((3,), "<f4", data, offset=32*i)[:] = [x, 0., 0.]
    np.ndarray((1,), "<f4", data, offset=56)[:] = .1
    fields = [SimpleNamespace(name=k, offset=i, datatype=d) for k, i, d in
              (("x", 0, 7), ("y", 4, 7), ("z", 8, 7), ("ring", 20, 4), ("time", 24, 7))]
    msg = SimpleNamespace(fields=fields, width=2, height=1, point_step=32,
                          is_bigendian=False, data=data)
    grid, ns = scan(msg)
    assert np.count_nonzero(grid) == 1 and grid[0, 0] == 300 and ns >= 100000000
    np.ndarray((1,), "<f4", data, offset=56)[:] = -.1
    assert scan(msg) is None


def test_forest_uses_installed_sensors_and_past_scans_only(tmp_path, monkeypatch):
    folder = Path(__file__).parents[2] / "training/data"
    forest = run_path(str(folder/"telemetry.py"))["forest"]
    outdoor = run_path(str(folder/"dataset.py"))["outdoor"]
    grid = np.ones((16, 1024), "u2")
    monkeypatch.setitem(forest.__globals__, "scan", lambda _: (grid, 100000000))
    vector = SimpleNamespace(x=0., y=0., z=0.)
    pose = SimpleNamespace(position=vector, orientation=SimpleNamespace(**vars(vector), w=1.))

    def sample(i):
        stamp = SimpleNamespace(sec=1, nanosec=int(i*100000000))
        header = SimpleNamespace(stamp=stamp, frame_id="map")
        return SimpleNamespace(header=header, pose=pose, angular_velocity=vector,
                               linear_acceleration=vector, fluid_pressure=101325.,
                               status=SimpleNamespace(status=0), latitude=45., longitude=5.,
                               altitude=300., range=4., min_range=1., max_range=10.)

    packets = [("lidar", sample(i)) for i in range(3)]
    packets += [(key, sample(i)) for key in ("pose", "imu", "pressure", "fix") for i in (1, 2, 3)]
    assert forest(packets)["segment"].tolist() == [0, 1, 2]
    packets += [("imu", sample(i)) for i in (1.5, 2.5)]
    data = forest(packets)
    assert "range" not in data and data["scan_index"].tolist() == [0, 1, 2]
    np.savez(tmp_path/"flight.npz", member="source", source="binding", **data)
    row = dict(dataset="outdoor", path="flight.npz", sha256="binding", member="source")
    history, _ = next(outdoor(tmp_path, row, 2))
    assert "range" not in history
    assert history["imu_ns"].tolist() == [1100000000, 1150000000, 1200000000]
    assert forest(packets + [("range", sample(3))])["range_index"].tolist() == [-1, -1, 0]
    with pytest.raises(ValueError, match="No usable fix"):
        forest((key, msg) for key, msg in packets if key != "fix")


def test_inav_joins_by_clock_and_rejects_a_different_route():
    pytest.importorskip("pyproj")
    circuit = run_path(str(Path(__file__).parents[2] / "training/data/telemetry.py"))["circuit"]
    gps = "time (us),GPS_fixType,GPS_numSat,GPS_coord[0],GPS_coord[1],GPS_altitude,GPS_speed (m/s)"
    axes = [f"{key}[{i}]" for key in ("gyroADC", "accSmooth", "magADC", "attitude")
            for i in range(3)]
    columns = ["time (us)", *axes, "BaroAlt (cm)", "motor[0]", *[f"servo[{i}]" for i in range(6)],
               "navPos[1]", "navPos[0]", "navPos[2]"]
    with zipfile.ZipFile(BytesIO(), "w") as archive:
        for lap, east in (("test", 0), ("other", 100), ("missing", 0)):
            rows = [f"{1000005+200000*i},2,8,39,-0.6,230,10\n" for i in range(10)]
            archive.writestr(f"run/GPS/{lap}_gps.csv",
                             gps + "\n" + ("" if lap == "missing" else "".join(rows)))
            archive.writestr(f"run/telemetry/{lap}.csv", ",".join(columns) + "\n" + "".join(
                f"{1000000+20000*i}," + "2,"*20 + f"{east*i},0,1\n" for i in range(100)))
        batch = circuit(archive, "run/telemetry/test.csv")
        assert batch["inav_index"].tolist() == list(range(0, 100, 10))
        assert batch["inav"].shape == (100, 20)
        assert batch["position_source"] == "gps"
        missing = circuit(archive, "run/telemetry/missing.csv")
        assert missing["position_source"] == "onboard" and "nav_residual_m" not in missing
        with pytest.raises(ValueError, match="tracks disagree"):
            circuit(archive, "run/telemetry/other.csv")


def test_localization_batches_keep_exact_stamps_and_mark_padding(monkeypatch):
    torch = pytest.importorskip("torch")
    batches = run_path(str(Path(__file__).parents[2] / "training/data/dataset.py"))["batches"]
    now = 1700000000000000123

    def sample(times):
        lidar = np.array([50000], dtype="u2")
        return dict(imu_ns=np.array(times), imu=np.ones((len(times), 6)), time_ns=np.int64(now),
                    horizontal_cm=lidar, vertical_cm=lidar), np.zeros(3)

    def stream(*_):
        yield sample([now])
        yield sample([now-1, now])
        yield sample([now])

    monkeypatch.setitem(batches.__globals__, "samples", stream)
    (x, y), (tail, _) = batches(None, "localization", "train", 2)
    assert x["imu_valid"].tolist() == [[True, False], [True, True]]
    assert x["imu_ns"].dtype == torch.int64 and x["imu_ns"][1, 0].item() == now-1
    assert x["horizontal_cm"][0, 0] == 50000
    assert y.shape == (2, 3) and tail["imu"].shape == (1, 1, 6)
    with pytest.raises(ValueError, match="Invalid IMU"):
        batches.__globals__["pack"]("localization", [sample([now+1])])


def test_field_alignment_matches_image_clock_and_discards_ambiguous_samples():
    pytest.importorskip("pyproj")
    field_run = run_path(str(Path(__file__).parents[2] / "training/data/telemetry.py"))[
        "field_run"
    ]
    start = 1500000000000000100
    buf = BytesIO()
    Image.new("L", (8, 8)).save(buf, format="PNG")
    streams = {
        "imu": [1]*6, "gps": [52., -110., 120.], "gimbal_angles": [0]*3,
        "attitude": [0, 0, 0, 1], "gimbal_state": [0]*6+[1], "velocities": [1, 0, 0],
    }
    with zipfile.ZipFile(BytesIO(), "w") as z:
        for stream, values in streams.items():
            table = ["Timestamp"+",x"*len(values)]
            for i in (0, 1, 2, 3):
                row = str(start+i*50_000_000)+","+",".join(map(str, values))
                table.append(row)
                if stream == "imu" and i == 1:
                    table.append(row)
            z.writestr(f"run/{stream}.csv", "\n".join(table))
        frames = ["Timestamp, Image Id"]
        for i in range(4):
            frames.append(f"{start+i*50_000_000+5000000},{i}")
            if i < 3:
                z.writestr(f"run/images/{i:06}.png", buf.getvalue())
        z.writestr("run/image_ids.csv", "\n".join(frames))
        linked = field_run(z, "run")
        assert linked["image_id"].tolist() == [0, 2]
        assert linked["imu_ns"][0] == start
        assert np.all(linked["imu_ns"][linked["imu_index"]] <= linked["time_ns"])
        assert linked["segment"].tolist() == [0, 1]


def test_vertical_profiles_cannot_be_treated_as_three_dimensional_tracks(tmp_path):
    h5py = pytest.importorskip("h5py")
    tools = run_path(str(Path(__file__).parents[2] / "training/data/telemetry.py"))
    path = tmp_path/"lake.nc"
    with h5py.File(path, "w") as h:
        h["row_size"] = np.full(50, 3)
        h["flight_id"] = np.arange(1, 51)
        h["time"] = 20300+(np.repeat(np.arange(50)*2, 3)+np.tile([0, 0, 1], 50))/86400.
        h["time"].attrs["units"] = np.bytes_("days since 1970-01-01")
        for name in ("h", "T", "rh", "p"):
            h[name] = np.ones(150)
        h["h"].attrs["units"] = np.bytes_("m")
    data = tools["valley"](path)
    assert data["position_m"].shape == (100, 1)
    assert len(np.unique(data["segment"])) == 50


def test_world_continuation_keeps_visible_roofs_but_hides_the_target():
    split = run_path(str(Path(__file__).parents[2] / "training/data/dataset.py"))["continuation"]
    city = np.zeros((6, 128, 128), dtype=np.float32)
    city[3:] = np.nan
    city[1, 0, 63] = 20
    city[1, 0, 64] = 41
    visible, label = split(city)
    assert not visible["measured"].any()
    assert visible["west"].max() == 20 and label[1, 0, 0] == 41
    assert not np.shares_memory(visible["west"], label)
    city[3:] = 0
    assert split(city)[0]["measured"].all()


def test_prism_repeats_must_agree_and_reacquisitions_start_new_segments():
    prepare = run_path(str(Path(__file__).parents[2] / "training/data/records.py"))["trajectory"]
    times = np.array([0, 50, 50, 100, 310, 360, 410]) * 1_000_000
    xyz = np.zeros((7, 3))
    xyz[-1, 0] = 4
    t, p, group = prepare(times, xyz)
    assert t.tolist() == np.delete(times, 2).tolist()
    assert group.tolist() == [0, 0, 0, 1, 1, 2] and p[-1, 0] == 4
    xyz[2, 0] = .01
    with pytest.raises(ValueError):
        prepare(times, xyz)


def test_stereo_weights_cannot_cross_time_intervals_or_read_labels():
    score = run_path(str(Path(__file__).parents[2] / "training/control/odometry.py"))["confidence"]
    layers = [np.zeros(shape, dtype=int) for shape in ((32, 14), (16, 33), (1, 17))]
    layers[-1][0, -1] = 4096
    net = {"use": "local research", "interval": "adjacent", "layers": layers}
    x = np.zeros((2, 13))
    assert np.allclose(score(net, x, adjacent=True), 1 / (1 + np.exp(-1)))
    assert np.allclose(score(dict(net, features="contrast"), x, adjacent=True),
                       score(net, x, adjacent=True))
    with pytest.raises(ValueError):
        score(dict(net, features="unknown"), x, adjacent=True)
    with pytest.raises(ValueError):
        score(net, x, adjacent=False)
    with pytest.raises(ValueError):
        score(net, np.zeros((2, 14)), adjacent=True)
    layers[-1] = layers[-1][:, :-1]
    with pytest.raises(ValueError):
        score(net, x, adjacent=True)


def test_ouster_nearest_range_and_unsupported_rays():
    sweep = run_path(str(Path(__file__).parents[2] / "training/data/records.py"))["sweep"]
    grid = np.zeros((16, 1024, 48), dtype="u1")
    grid[0, :4, 26] = 5
    grid[0, :4, :12].view("<f4")[:] = [[2, 0, 0], [1, 0, 0], [0, -1, 0], [np.nan, 0, 0]]
    msg = SimpleNamespace(height=16, width=1024, point_step=48, row_step=1024*48,
                          data=grid, is_bigendian=False,
                          fields=[SimpleNamespace(name=k, offset=i, datatype=t)
                                  for k, i, t in (("x", 0, 7), ("y", 4, 7),
                                                  ("z", 8, 7), ("ring", 26, 2))])
    result = sweep(msg)
    assert np.count_nonzero(result) == 2
    assert result[5, 0] == result[5, 768] == 100
    grid = np.zeros((16, 2048, 48), dtype="u1")
    grid[3, 1711, 26] = 3
    grid[3, 1711, :12].view("<f4")[:] = [0, 3, 0]
    msg.width, msg.row_step, msg.data = 2048, 2048*48, grid
    assert sweep(msg)[3, 256] == 300
    msg.is_bigendian = True
    with pytest.raises(ValueError):
        sweep(msg)


def test_aerial_pairs_use_completed_scans_and_exclude_gaps_in_reference_and_imu():
    sync = run_path(str(Path(__file__).parents[2] / "training/data/records.py"))["synchronized"]
    ms = 1_000_000
    t = np.arange(100, 701, 100) * ms
    imu = np.arange(0, 705, 3) * ms
    data = {
        "camera_ns": np.column_stack((t+18*ms, t+19*ms)),
        "camera_to_imu_ns": np.array([-19, -19]) * ms,
        "imu_ns": imu[(imu < 455*ms) | (imu > 480*ms)],
        "horizontal_ns": np.arange(0, 801, 100) * ms,
        "vertical_ns": np.arange(20, 801, 100) * ms,
    }
    times = np.array([180, 180, 230, 280, 330, 510, 560, 610, 660]) * ms
    out = sync(data, times, np.zeros((len(times), 3)))
    np.testing.assert_array_equal(out["pair"], [1, 2, 3, 5, 6])
    np.testing.assert_array_equal(out["time_ns"], [200*ms, 300*ms, 400*ms, 600*ms, 700*ms])
    expected = [[0, 2], [3, 4], [-1, -1], [6, 7], [-1, -1]]
    np.testing.assert_array_equal(out["prism_bracket"], expected)
    for sensor in ("horizontal", "vertical"):
        assert (data[sensor+"_ns"][out[sensor]+1] <= out["time_ns"]).all()
    assert (data["imu_ns"][out["imu_slice"][:, 1]-1] <= out["time_ns"]).all()


def test_laser_depth_keeps_original_pixel_centres_and_unknown_space():
    sample = run_path(str(Path(__file__).parents[2] / "training/data/records.py"))["laser_image"]
    image = np.arange(64, dtype="<f4").reshape(8, 8)
    image[2, 6] = np.inf
    image[6, 2] = 0
    np.testing.assert_equal(sample(image.tobytes(), 8, 8), [[18, np.nan], [np.nan, 54]])
    with pytest.raises(ValueError):
        sample(image.tobytes(), 9, 8)


def test_neighboring_terrain_stays_together_and_missing_tiles_are_not_filled():
    groups = run_path(str(Path(__file__).parents[3] / "tools/maps/terrain.py"))["neighborhoods"]
    coords = [(x, y) for x in range(4) for y in range(3)]
    coords += [(x+4, y+3) for x, y in coords[:9]]
    coords += [(x+22, y) for x, y in coords[:9]]
    patches = list(groups(coords))
    assert len(patches) == 4
    assert patches[0][0] == patches[1][0] == patches[2][0] != patches[3][0]
    assert [coords[i] for i in patches[0][1]] == [(x, y) for y in range(3) for x in range(3)]
    assert len(list(groups(coords[:-1]))) == 3
    with pytest.raises(ValueError, match="Repeated terrain"):
        list(groups(coords + [coords[0]]))


def test_building_requires_closed_oriented_faces_and_preserves_the_coordinate_origin():
    tools = run_path(str(Path(__file__).parents[2] / "training/data/city.py"))
    rings = [[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]]
    shape = dict(type="Solid", lod="2.2", boundaries=[[[r] for r in rings]],
                 semantics=dict(surfaces=[dict(type=t) for t in tools["SURFACES"][:3]],
                                values=[[0, 1, 2, 1]]))
    part = dict(type="BuildingPart", parents=["home"], geometry=[shape])
    building = dict(type="Building", children=["wing"], attributes=dict(
        b3_val3dity_lod22="[]", b3_kwaliteitsindicator=True, b3_pw_onvoldoende=False,
        b3_rmse_lod22=.15))
    model = dict(type="CityJSON", metadata=dict(referenceSystem="test/EPSG/0/7415"),
                 vertices=[[0, 0, 0], [4, 0, 0], [0, 8, 0], [0, 0, 12]],
                 CityObjects={"home": building, "wing": part},
                 transform=dict(scale=[.5]*3, translate=[90500, 410300, -2]))
    batch, rejected = tools["block"](model)
    assert not rejected and batch["building"] == ["home"]
    np.testing.assert_allclose(batch["origin_m"] + batch["vertices_m"][3], [90500, 410300, 4])
    rings[1].reverse()
    with pytest.raises(ValueError, match="No qualified"):
        tools["block"](model)


def test_angular_holes_do_not_leak_targets_or_overwrite_real_lidar():
    tools = run_path(str(Path(__file__).parents[3] / "tools/maps/lidar.py"))
    grid = np.zeros((16, 1024), dtype=np.uint16)
    grid[0, -1], grid[0, 1] = 900, 1100
    grid[15] = 700
    _, x, _ = tools["neighbourhood"](grid, [0], [0], 1)
    grid[0, 0] = 2000
    grid[15] = 2000
    _, other, _ = tools["neighbourhood"](grid, [0], [0], 1)
    np.testing.assert_array_equal(x, other)
    grid[0, 0] = 0
    layers = [np.zeros(shape, dtype=int) for shape in ((64, 21), (32, 65), (1, 33))]
    filled, mask = tools["fill"](grid, layers)
    assert mask.sum() == 1 and filled[0, 0] == 10 and grid[0, 0] == 0
    assert np.array_equal(filled[~mask], grid[~mask] / 100)


def test_research_zip_needs_digest_and_unambiguous_intact_members(tmp_path):
    verify = run_path(str(Path(__file__).parents[2] / "training/data/sources.py"))["validate"]
    archive = tmp_path / "input.part"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("images/raw", b"first photo")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    record = dict(url="https://example.org/scene.zip", size=archive.stat().st_size, sha256=digest)
    assert verify(archive, record) == digest
    with pytest.raises(ValueError, match="Incomplete"):
        verify(archive, dict(record, size=1))
    with pytest.raises(ValueError, match="SHA256"):
        verify(archive, dict(record, sha256="0" * 64))
    with pytest.warns(UserWarning), zipfile.ZipFile(archive, "a") as z:
        z.writestr("images/raw", b"second photo")
    with pytest.raises(ValueError, match="Ambiguous"):
        verify(archive, dict(url=record["url"], size=archive.stat().st_size))


def test_nested_flight_never_extracts_member_names(tmp_path):
    unwrap = run_path(str(Path(__file__).parents[2]/"training/data/records.py"))["flight_zip"]
    path = tmp_path/"nya_01.zip"
    for name in ("nya_01/nya_01.bag", "other/file.bag"):
        payload = BytesIO()
        with zipfile.ZipFile(payload, "w") as z:
            z.writestr(name, b"example")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(path.name, payload.getvalue())
        if name.startswith("other"):
            with pytest.raises(ValueError, match="inner flight"), unwrap(path):
                pass
        else:
            with unwrap(path) as inner:
                assert inner.read(name) == b"example"
        assert list(tmp_path.iterdir()) == [path]


def test_aerial_intrinsics_match_area_sampling_and_keep_prism_separate(tmp_path):
    camera = run_path(str(Path(__file__).parents[2] / "training/data/records.py"))["calibration"]
    data = BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for sensor, kind in (("camera_left", "Cam"), ("camera_right", "Cam"),
                             ("lidar_horz", "Lidar"), ("lidar_vert", "Lidar"),
                             ("imu_v100", "Imu"), ("leica_prism", "Prism")):
            matrix = np.eye(4)
            if kind == "Prism":
                matrix[2, 3] = .4
            doc = {"T_Body_" + kind: {"data": matrix.flatten().tolist()},
                   "model_type": "PINHOLE", "distortion_model": "radial-tangential",
                   "image_height": 480, "image_width": 752, "t_shift": -.02,
                   "projection_parameters": dict(fx=400, fy=420, cx=375.5, cy=239.5),
                   "distortion_parameters": dict(k1=0, k2=0, p1=0, p2=0)}
            z.writestr("flight/" + sensor + ".yaml", json.dumps(doc))
        params = camera(z, "flight")
    assert params["body_from_leica_prism"][2, 3] == .4
    assert params["camera_to_imu_ns"].tolist() == [-20000000, -20000000]
    assert params["intrinsics"][0].tolist() == [[100, 0, 93.5], [0, 105, 59.5], [0, 0, 1]]
    with (zipfile.ZipFile(data) as z, zipfile.ZipFile(tmp_path/"eee_01.zip", "w") as ref):
        for path in z.namelist():
            ref.writestr(path.replace("flight/", "eee_01/"), z.read(path))
    for conflict in (False, True):
        with (zipfile.ZipFile(data) as z,
              zipfile.ZipFile(tmp_path/"rtp_01.zip", "w") as old):
            for path in z.namelist():
                if "imu_v100" in path:
                    continue
                raw = z.read(path).replace(b"T_Body_", b"T_Body2").replace(b"Prism", b"Imu")
                if conflict and "camera_left" in path:
                    raw = raw.replace(b"400", b"401")
                old.writestr(path.replace("flight/", "rtp_01/"), raw)
            if conflict:
                with pytest.raises(ValueError, match="Conflicting"):
                    camera(old, "rtp_01")
            else:
                legacy = camera(old, "rtp_01")
                assert legacy["imu_reference"] == "eee_01"
                for key, expected in params.items():
                    np.testing.assert_array_equal(legacy[key], expected)


def test_split_blocks_duplicated_sensors_and_shared_geography():
    dataset = run_path(str(Path(__file__).parents[2]/"training/data/dataset.py"))
    check = dataset["validate"]
    first = dict(dataset="flight", group="rtp", split="train", item="north", sha256="same")
    second = dict(dataset="flight", group="tnp", split="test", item="south", sha256="other")
    check([first, second])
    for update in (dict(sha256="same"), dict(group="rtp"), dict(item="north"), dict(split="any")):
        with pytest.raises(ValueError):
            check([first, {**second, **update}])
    for name, fields in (("terrain", {"tiles": [2]}), ("photos", {"originals": ["img"]}),
                         ("buildings", {"origins": [[128, 256]]}), ("indoor", {"views": [0]})):
        with pytest.raises(ValueError, match="crosses splits"):
            check([dict(row, dataset=name, **fields) for row in (first, second)])


@pytest.mark.parametrize("suffix", ["", "_Wegpunkt1"])
def test_camera_file_pairing_preserves_sensor_and_flight(suffix, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.data.imaging import camera_pair

    prefix = "DJI_20240322090805_0001_"
    names = [prefix+sensor+suffix+ext for sensor in ("T", "V") for ext in (".MP4", ".srt")]
    assert camera_pair(names, "V") == tuple(names[2:])
    assert camera_pair(names, "T") == tuple(names[:2])
    with pytest.raises(ValueError, match="subtitle track"):
        camera_pair(names[:-1]+[prefix+"V_elsewhere.srt"], "V")
    with pytest.raises(ValueError, match="video"):
        camera_pair(names+[prefix+"V_extra.MP4"], "V")
    with pytest.raises(ValueError, match="subtitle track"):
        camera_pair(names+[names[1].upper()], "T")


def test_exposure_clock_preserves_real_frame_indices(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.data.imaging import exposure_rows

    clock = np.array([0, 34, 68, 55, 61, 68, 87, 120])
    assert exposure_rows(clock).tolist() == [0, 1, 2, 6, 7]
    with pytest.raises(ValueError, match="clock reset"):
        exposure_rows(np.array([0, 33, 66, 0, 34]))


def test_camera_alignment_keeps_original_pixels_after_a_late_frame(monkeypatch, tmp_path):
    pytest.importorskip("pyproj")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from datetime import datetime

    from training.data import imaging

    source = tmp_path/"forest.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("air_data.csv", b"log")
        for sensor, lens in (("V", "W"), ("T", "T")):
            prefix = "DJI_20240322090805_0001_"+sensor
            archive.writestr(prefix+".MP4", b"")
            archive.writestr(prefix+".srt", sensor)
            archive.writestr(lens+"_calib.json", json.dumps(
                {"mtx": np.eye(3).tolist(), "dist": [0]*5}))
    start = datetime(2024, 3, 22)
    ticks = np.arange(10)*33
    late = ticks.copy()
    late[3] = ticks[2]-13
    log = np.ones((10, 15))
    log[:, :2] = [48, 15]
    monkeypatch.setattr(imaging, "origin", lambda p: "test")
    monkeypatch.setattr(imaging, "flight_log", lambda raw: (start, ticks, log))
    monkeypatch.setattr(imaging, "captions", lambda raw:
                        (start, late if raw == b"V" else ticks, ticks, log))
    monkeypatch.setattr(imaging, "decode", lambda z, name, media, thermal:
                        (np.arange(10)+10*thermal, (1, 1), media))
    monkeypatch.setattr(imaging, "offset", lambda t, xy, clock, pos: (0, clock/1000))
    imaging.forest(source)
    with np.load(source.with_suffix(".npz"), allow_pickle=False) as result:
        ids = np.delete(np.arange(10), 3)
        for key in ("frame", "rgb", "thermal_frame", "log_row"):
            np.testing.assert_array_equal(result[key], ids)
        np.testing.assert_array_equal(result["thermal"], ids+10)
        np.testing.assert_array_equal(result["residual_m"], ticks[ids]/1000)


def test_camera_pairs_never_use_future_or_stale_observations(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.data.imaging import previous

    index, valid = previous(np.array([10, 20, 85, 86, 91]), np.array([20, 90]), 65)
    assert valid.tolist() == [False, True, True, False, True]
    assert index[valid].tolist() == [0, 0, 1]


def test_camera_altitude_masks_nodata_and_outside_cells(monkeypatch, tmp_path):
    pytest.importorskip("affine")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.data.imaging import altitude

    dem, flight = tmp_path/"terrain.npz", tmp_path/"camera.npz"
    np.savez(dem, height_m=[[1, 2], [3, 4]], valid=[[1, 0], [1, 1]],
             epsg_xy=32633, affine=[4, 0, 100, 0, -4, 200])
    np.savez(flight, position_m=[[102, 195, 20], [106, 199, 21], [99.5, 197, 22]], epsg_xy=32633)
    height = altitude(dem, flight)
    assert height[0] == 17 and np.isnan(height[1:]).all()


def test_local_motion_ignores_repeated_scan_and_zero_range(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.data.sequences import range_rate

    ranges = np.full((16, 1024), 1200, dtype="u2")
    before = dict(horizontal_ns=0, vertical_ns=0, horizontal_cm=ranges, vertical_cm=ranges)
    after = dict(horizontal_ns=0, vertical_ns=100000000,
                 horizontal_cm=ranges-30, vertical_cm=ranges-10)
    assert np.allclose(range_rate(before, after), [0]*5+[1]*5)
    after["vertical_cm"] = ranges*0
    assert np.allclose(range_rate(before, after), 0)


def test_training_identity_tracks_separate_spectral_cache(tmp_path, monkeypatch):
    pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.learn import identity, read

    pairs = tmp_path/"spectral"
    pairs.mkdir()
    sources = []
    for split in ("train", "validation"):
        np.savez(tmp_path/(split+".npz"), x=[1], classes=["wall"])
        _, meta = read(tmp_path, split, "cpu", fingerprints=sources)
        assert meta == {"classes": ["wall"]}
    assert sources == identity(tmp_path)
    for value in (3, 5):
        path = pairs/"paired.npz"
        np.savez(path, x=[value], thermal=[7])
        data, _ = read(pairs, "paired", "cpu", fingerprints=sources)
        assert data["x"].item() == value
        assert sources[-1] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert sources[-2] != sources[-1]


def test_thermal_negatives_and_ordered_instruction_mask(monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.learn import Route, Spatial

    net = Spatial(3, 5)
    inputs = dict(x=torch.rand(3, 3, 24, 32), thermal=torch.rand(3, 1, 32, 40),
                  position=torch.zeros(3, 3), seconds=torch.arange(3), flight=torch.zeros(3))
    assert not net.paired_loss(inputs).item()
    route = Route(12)
    route.ordered(torch.ones(3, 8, 9))
    route.eval()
    sentence = torch.tensor([[3, 5, 7]])
    with torch.no_grad():
        phases = route(sentence)
        padded = route(torch.tensor([[3, 5, 7, 0, 0]]))
    assert torch.allclose(phases, padded, atol=1e-5)
    assert phases.shape == (1, 8, 9)


def test_camera_navigation_calibration_needs_observable_motion(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.data.imaging import offset

    clock = np.arange(0, 40000, 200)
    xy = np.c_[clock*.003, np.sin(clock/1000)]
    shift, err = offset(clock, xy, clock[30:-30]-1180, xy[30:-30])
    assert shift == 1180 and not err.any()
    with pytest.raises(ValueError, match="Insufficient motion"):
        offset(clock, xy, clock, xy*0)
    with pytest.raises(ValueError, match="Unreliable"):
        offset(clock, xy, clock, xy+80)


def test_camera_index_rejects_reused_thermal_frame_and_future_log(tmp_path):
    folder = tmp_path/"wildlife"
    folder.mkdir()
    (folder/"sources.json").write_text(json.dumps({"flight.zip": {"sha256": "source"}}))
    camera = run_path(str(Path(__file__).parents[2]/"training/data/dataset.py"))["camera_rows"]
    packed = dict(time_ns=[20, 90], thermal_ns=[20, 82], nav_ns=[10, 10], thermal_frame=[0, 1],
                  thermal=np.zeros((2, 128, 160)), segment=[0, 0], position_m=np.zeros((2, 3)),
                  rgb=np.zeros((2, 8, 8, 3)), source="source", archive="flight.zip",
                  log_sha256="log", residual_m=[.3, .2])
    path = folder/"flight.npz"
    np.savez(path, **packed)
    assert list(camera(tmp_path))[0][-1]["frames"] == 2
    for invalid in (dict(thermal_frame=[1, 1]), dict(nav_ns=[21, 89]),
                    dict(segment=[1, 0]), dict(residual_m=[np.nan, 0])):
        np.savez(path, **{**packed, **invalid})
        with pytest.raises(ValueError):
            list(camera(tmp_path))


def test_aerial_routes_need_terminal_stop_and_one_split_per_scene(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.data import dataset, sequences

    row = dict(start_position=[0, 0, 0], goals=[dict(position=[2, 0, 0])],
               reference_path=[[i, 0, 0, 0, 0, 0] for i in range(3)], actions=[1, 2, 0])
    assert sequences.route(row)[1].tolist() == [1, 2, 0]
    for action in ([1, 0, 0], [1, 2, 2], [1, 0], [1, 10, 0]):
        with pytest.raises(ValueError):
            sequences.route(dict(row, actions=action))
    known = {"train.json": {"sha256": "a"}, "heldout.json": {"sha256": "b"}}
    (tmp_path/"sources.json").write_text(json.dumps(known))
    np.savez(tmp_path/"steps.npz", scene=[7, 7], split=["train", "test"], source=["a", "b"],
             offsets=[0, 3], poses=row["reference_path"], actions=row["actions"], path=[0, 0],
             instruction=["Fly forward and turn left", "Go ahead then left"])
    with pytest.raises(ValueError):
        list(dataset.routes(tmp_path))


def test_land_context_cannot_see_hidden_cells_or_the_future(monkeypatch):
    for dependency in ("torch", "cv2", "rasterio", "pyproj"):
        pytest.importorskip(dependency)
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.scaling import CONFIRM, REGIONS, UNSEEN, frontier, geometry, rings

    assert len(set(REGIONS+UNSEEN+CONFIRM)) == len(REGIONS+UNSEEN+CONFIRM)
    grid = np.random.default_rng(9).integers(0, 7, (21, 21), dtype=np.uint8)
    xy = np.array([10])
    def inputs(a):
        return np.column_stack((rings(a, xy, xy), geometry(a, xy, xy)))
    expected = inputs(grid)
    for transformed in [np.rot90(grid), np.flipud(grid), np.fliplr(grid)]:
        np.testing.assert_array_equal(inputs(transformed), expected)
    grid[10, 10] = (grid[10, 10]+1) % 7
    np.testing.assert_array_equal(inputs(grid), expected)
    masked = frontier(grid, xy, xy, expected[:, :21])
    grid[10, 11:] = 255
    np.testing.assert_allclose(inputs(grid), masked[:, :-1], atol=1e-6)


def test_ecology_probes_hide_future_and_share_pattern_weights(monkeypatch):
    for dependency in ("cv2", "rasterio", "pyproj"):
        pytest.importorskip(dependency)
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.ecology import DEV, HELD, REGIONS, context, features, rings

    assert not set(HELD).intersection(REGIONS+DEV)
    grid = np.random.default_rng(55).integers(0, 7, (21, 21), dtype=np.uint8)
    xy = np.full(4, 10)

    def rows(a, mask=False):
        return context(a, xy, xy, rings(a, xy, xy), mask)

    values = rows(grid)
    assert features(torch.from_numpy(values)).shape == (4, 7, 24)
    for turned in (np.rot90(grid), np.fliplr(grid), np.flipud(grid)):
        np.testing.assert_array_equal(rows(turned), values)
    masked = rows(grid, True)
    grid[10, 10:] = 255
    np.testing.assert_allclose(rows(grid)[0, :-1], masked[0, :-1], atol=1e-6)


def test_ecology_confidence_and_export(monkeypatch, tmp_path):
    for dependency in ("cv2", "rasterio", "pyproj"):
        pytest.importorskip(dependency)
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.ecology import attach, score, temperature

    scores = torch.tensor([[4., 0., -20., -20., -20., -20., -20.]]*10)
    labels = torch.tensor([0]*8+[1]*2)
    raw = score(scores, labels)
    t = temperature(scores, labels)
    tuned = score(scores/t, labels)
    assert tuned["accuracy"] == raw["accuracy"]
    assert tuned["ece"] < raw["ece"] and tuned["brier"] < raw["brier"]
    output = tmp_path / "land.json"
    output.write_text('{"topology":true}')
    model = dict(layers=[[[0]*25], [[0, 0]]], temperatures=[t]*4)
    attach(model, output)
    assert json.loads(output.read_text()) == dict(topology=True, ecotone=model)
    with pytest.raises(ValueError, match="temperature"):
        attach(dict(model, temperatures=[float("nan")]*4), output)


def test_gap_expert_uses_observations_only(monkeypatch):
    for dependency in ("cv2", "rasterio", "pyproj"):
        pytest.importorskip(dependency)
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.gaps import evidence, forecast

    grid = np.random.default_rng(42).integers(0, 7, (8, 21, 32), dtype=np.uint8)
    probe = grid[:, :, :21].copy()
    probe[:, 9:12, 4:14] = 255
    expected = evidence(probe)
    for a in (np.flip(probe, 1), np.rot90(probe, axes=(1, 2))):
        np.testing.assert_allclose(evidence(a), expected, atol=1e-6)
    model = dict(layers=[[[500]*25], [[1500, 0]]], temperature=1)
    original = forecast(model, grid, 2)
    grid[:, 8:13, 10:22] = 6
    assert torch.equal(original, forecast(model, grid, 2))


def test_homogeneous_land_has_no_boundary_score(monkeypatch):
    for dependency in ("cv2", "rasterio", "pyproj"):
        pytest.importorskip(dependency)
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.scaling import metrics

    rows = torch.zeros((2, 22))
    rows[:, :3] = 1
    report = metrics([[[0]*22], [[0, 0]]*7], rows)
    assert report["accuracy"] == 1
    assert report["edge"] is report["edge_loss"] is report["pair"] is None


def test_support_generalisation_uses_paired_geometries(monkeypatch):
    for dependency in ("torch", "cv2", "rasterio", "pyproj"):
        pytest.importorskip(dependency)
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.scaling import physics_data

    def batch(mode, scale):
        return physics_data(250, 47, mode, scale, "cpu").numpy()
    raw, large = batch("raw", "test"), batch("raw", "enlarged")
    np.testing.assert_array_equal(raw[:, -1], large[:, -1])
    assert np.all(large[:, 4] >= 4*raw[:, 4])
    assert set(raw[:, -1]) == {0., 1.}
    np.testing.assert_allclose(batch("ratios", "test"), batch("ratios", "enlarged"), atol=1e-6)


def test_world_continuation_keeps_measured_cells_and_is_repeatable(monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.learn import blocks, extend

    cells = blocks(np.random.default_rng(44))
    assert np.array_equal(cells, blocks(np.random.default_rng(44)))
    assert not np.array_equal(cells, blocks(np.random.default_rng(47)))
    assert not cells[1:, cells[0] == 0].any()
    x = torch.as_tensor(cells[None]).float()/127.5-1
    known = torch.zeros_like(x[:, :1], dtype=torch.bool)
    known[:, :, :, :64] = True
    noise = torch.zeros_like(x)
    def denoiser(values):
        assert torch.equal(values[:, :3, :, :64], x[:, :, :, :64])
        return torch.zeros_like(x)

    generated = extend(denoiser, x, known, noise, steps=3)
    assert torch.equal(generated[..., :64], x[..., :64])
    assert not torch.count_nonzero(generated[..., 64:])


def test_terrain_extension_rejects_unsupported_height_and_preserves_overlap(monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.learn import continue_blocks

    known = torch.full((2, 3, 128, 64), .5)
    noise = torch.zeros(3, 2, 3, 128, 128)

    def mixed_roofs(values):
        out = torch.zeros_like(values[:, :3])
        out[:, 0, :, 64:96] = 1
        out[:, 1, :, 96:] = 1
        return out

    result = continue_blocks(mixed_roofs, known, noise, steps=1, reference=known)
    assert torch.equal(result[..., :64], known)
    assert (result[..., 64:] == -1).all()
    with pytest.raises(ValueError):
        continue_blocks(mixed_roofs, known, noise[:0])
    with pytest.raises(ValueError):
        continue_blocks(mixed_roofs, known, noise.fill_(torch.nan), steps=1)


def test_infill_uses_only_adjacent_plots_within_a_block(monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.control.portable import neighbours

    # The packed diagrams are north-up. Two distinct districts must never
    # contribute adjacent rows to the same example.
    codes = torch.zeros((2, 3, 3, 12), dtype=torch.int32)
    codes[0, 1, 0], codes[0, 1, 2] = 32, 64
    codes[0, 2, 1], codes[0, 0, 1] = 96, -32
    codes[:, 1, 1] = 16
    codes[1, 1, 0] = -64
    x, y = neighbours(codes)
    assert x.shape == (2, 48)
    assert x[:, ::12].tolist() == [[1, 2, 3, -1], [-2, 0, 0, 0]]
    assert y[:, 0].tolist() == [.5, .5]
    codes[0, 1, 1] = 64
    assert (neighbours(codes)[0] == x).all()


def test_generated_context_never_peeks_at_the_parcel_or_next_district(monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.world import surround

    codes = torch.zeros((2, 16, 16, 12), dtype=torch.int32)
    codes[0, :3, :3] = torch.arange(1, 10).reshape(3, 3, 1)*32
    codes[1, 1, 1] = -1
    x, y = surround(codes)
    assert x[0, ::12].tolist() == [4, 6, 8, 2, 7, 9, 1, 3]
    assert y[0, 0].item() == 5 and (y > 0).all()
    codes[0, 1, 1] = -64
    torch.testing.assert_close(surround(codes)[0][0], x[0])


def test_volume_cells_match_and_surface_detail_wraps(monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.detail import cells, guide, iou, weave

    field = np.linspace(-2., 2., 32**3).reshape(32, 32, 32)
    packed = cells(field)
    assert packed.shape == (64, 1000)
    grid = packed.reshape(4, 4, 4, 10, 10, 10)
    np.testing.assert_array_equal(grid[0, :, :, -2:], grid[1, :, :, :2])
    np.testing.assert_array_equal(grid[:, :, 1, :, :, -2:], grid[:, :, 2, :, :, :2])
    assert iou(torch.tensor(packed), torch.tensor(packed)) == 1
    with pytest.raises(ValueError, match="Invalid object field"):
        cells(field[:31])
    tile = np.arange(32 * 32 * 5, dtype="f4").reshape(32, 32, 5) / 5120
    patches = weave(tile)
    blocks = patches.reshape(2, 2, 18, 18, 5)
    np.testing.assert_array_equal(blocks[0, 0, :, :2], blocks[0, 1, :, -2:])
    np.testing.assert_array_equal(blocks[0, 0, :2], blocks[1, 0, -2:])
    small, residual = guide(torch.ones(3, 1620))
    assert small.shape == (3, 9, 9, 5)
    assert (small == 127).all() and (residual == 0).all()


def test_learned_surfaces_have_periodic_borders(monkeypatch):
    pytest.importorskip("torch")
    pytest.importorskip("scipy")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.world import patches, profile

    field = np.arange(16*16*5).reshape(16, 16, 5)
    tiles = patches(field).reshape(2, 2, 10, 10, 5)
    np.testing.assert_array_equal(tiles[0, 0, :, :2], tiles[0, 1, :, -2:])
    np.testing.assert_array_equal(tiles[0, 0, :2], tiles[1, 0, -2:])
    a = np.linspace(0, 2*np.pi, 96, endpoint=False) + .001
    pts = np.vstack([np.stack([np.cos(a), np.sin(a), np.full_like(a, z)], 1)
                     for z in range(16)])
    ring = profile(pts)
    assert ring.shape == (16, 24)
    np.testing.assert_allclose(ring, np.ones_like(ring), atol=1e-4)
    np.testing.assert_allclose(profile(pts*7 + 4), ring, atol=1e-4)


def test_city_blocks_preserve_north_and_unknown_context(tmp_path):
    blocks = run_path(str(Path(__file__).parents[2]/"training/data/city.py"))["blocks"]
    path = tmp_path/"tiles"/"city.npz"
    path.parent.mkdir()
    np.savez(path, origin_xy=[[128, 256]], offsets=[0, 2], xy=[[0, 127], [127, 0]],
             height_m=[25, 7], slope_deg=[45, 0], source="roof")
    origin, channels = next(blocks(path))
    assert origin.tolist() == [128, 256]
    assert channels[:3, 0, 0].tolist() == [1, 25, 45]
    assert channels[1, -1, -1] == 7 and np.isnan(channels[3:]).all()
    layout = tmp_path/"layout"/path.name
    layout.parent.mkdir()
    np.savez(layout, buildings="roof", origin_xy=[[256, 256]], layers=np.zeros((1, 3, 128, 128)))
    with pytest.raises(ValueError, match="grids disagree"):
        next(blocks(path))


def test_joint_reader_separates_position_truth_and_rejects_failed_vision(tmp_path):
    windows = run_path(str(Path(__file__).parents[2]/"training/data/dataset.py"))["windows"]
    folder = tmp_path/"reference"
    folder.mkdir()
    truth = folder/"prism.npz"
    np.savez(truth, flight_ns=[0, 20], flight_xyz=[[1., 5., 8.], [3., 7., 6.]])
    raw = tmp_path/"flight.npz"
    link = tmp_path/"links.npz"
    np.savez(raw, source="id", camera_ns=np.tile(np.arange(4)[:, None]*10, (1, 2)),
             camera_to_imu_ns=[0, 0], mono_pair=np.arange(4), gyro_accel=np.arange(6),
             imu_ns=[4, 7, 12, 19, 22, 29], horizontal_cm=[5, 7, 8], vertical_cm=[5, 5, 5],
             horizontal_ns=[1, 11, 21], vertical_ns=[2, 12, 22])
    np.savez(link, source="id", reference=hashlib.sha256(truth.read_bytes()).hexdigest(),
             prism_bracket=[[0, 1], [-1, -1], [-1, -1]], pair=[1, 2, 3], time_ns=[10, 20, 30],
             visual=[True, True, True, False], imu_slice=[[0, 2], [2, 4], [4, 6]],
             horizontal=[0, 1, 2], vertical=[0, 1, 2])
    row = dict(dataset="flight", path=raw.name, aligned=link.name, sha256="id")
    [(observed, xyz)] = windows(tmp_path, row)
    assert xyz.tolist() == [2, 6, 7] and observed["imu_ns"].tolist() == [4, 7]
    assert not {"prism_bracket", "position", "reference"}.intersection(observed)
    assert [label is None for _, label in windows(tmp_path, row, supervised=False)] == [False, True]
    missing = list(windows(tmp_path, row, supervised=False, visual_only=False))
    assert len(missing) == 3 and not missing[2][0]["visual"]
    truth.write_bytes(raw.read_bytes())
    with pytest.raises(ValueError, match="Changed flight"):
        next(windows(tmp_path, row))


def test_camera_check_rejects_missing_view_and_single_view_tracks(tmp_path):
    coverage = run_path(str(Path(__file__).parents[2]/"training/data/dataset.py"))["coverage"]
    link = tmp_path/"tracks.npz"
    tracks = np.zeros((32, 4))
    tracks[16:, 0] = 1
    np.savez(link, names=["a", "b"], view_xy_error=tracks, point_id=np.arange(32))
    with pytest.raises(ValueError, match="multi-view"):
        coverage("multiview", link, tmp_path)
    np.savez(link, names=["a", "b"], view_xy_error=tracks, point_id=np.arange(32) % 16)
    assert coverage("multiview", link, tmp_path) == {"views": 2}


def test_stereo_baseline_and_motion_support_ignore_dropped_frames_and_bad_matches():
    tools = run_path(str(Path(__file__).parents[2] / "training/control/odometry.py"))
    windows = tools["windows"]
    assert list(windows(np.arange(4)*33_333_333)) == [(0, 3)]
    assert list(windows(np.array([0, 33, 66, 132, 165])*1_000_000, adjacent=True)) == [
        (0, 1), (1, 2), (3, 4)]
    assert list(windows(np.arange(3)*50_000_000, adjacent=True)) == [(0, 1), (1, 2)]
    assert list(windows(np.array([0, 50, 100, 250, 300])*1_000_000)) == [(0, 2)]
    with pytest.raises(ValueError):
        list(windows(np.array([0, 50, 50])*1_000_000))
    points = np.random.default_rng(19).uniform([-2, -1, 3], [2, 1, 10], size=(45, 3))
    moved = points + [0.1, -0.2, .5]
    rays = moved[:, :2]/moved[:, 2:]
    rays[0] += 2
    scores = tools["consensus"](points, rays, 100)
    assert scores[0, 0] > 20
    assert scores[1:, 0].max() < .1
    assert np.all(tools["consensus"](points[:5], rays[:5], 100)[:, 0] == 3)


@pytest.mark.parametrize("epoch", [0, 1_540_821_814])
def test_racing_excludes_unlabelled_flight_and_decodes_imu_id(monkeypatch, epoch):
    import sys

    tools = run_path(str(Path(__file__).parents[2] / "training/data/records.py"))
    cv = SimpleNamespace(IMREAD_UNCHANGED=-1, INTER_AREA=3,
                         imdecode=lambda *_: np.zeros((480, 640), np.uint8),
                         resize=lambda *args, **kw: np.zeros((120, 160), np.uint8))
    monkeypatch.setitem(sys.modules, "cv2", cv)
    source = BytesIO()
    with zipfile.ZipFile(source, "w") as z:
        # Only the middle 110 exposures have truth. One camera missed frame 12.
        z.writestr("groundtruth.txt", "".join(
            f"{epoch+i/10} {i} 0 0 0 0 0 1\n" for i in range(5, 115)))
        z.writestr("imu.txt", "".join(
            f"{1000+i} {epoch+i/10} .1 .2 .3 .4 .5 .6\n" for i in range(120)))
        for cam, side in enumerate(("left", "right")):
            index = []
            for i in range(120):
                if cam and i == 12:
                    continue
                name = f"img/image_{cam}_{i}.png"
                index.append(f"{i} {epoch+i/10} {name} \n")
                z.writestr(name, b"pixels")
            z.writestr(side + "_images.txt", "".join(index))
    with zipfile.ZipFile(source) as archive:
        sample = tools["racing"](archive)
    assert sample["stereo"].shape == (109, 2, 120, 160)
    assert np.array_equal(sample["time_ns"], sample["pose_ns"])
    assert sample["position"][:, 0].tolist() == [x for x in range(5, 115) if x != 12]
    assert sample["imu_ns"][0] == epoch*1_000_000_000
    assert sample["gyro_accel"][0].tolist() == [.1, .2, .3, .4, .5, .6]


# 功能：
#   上传内容或清单改变、绝对路径和越界路径都不能通过完整性验证。
# 输入：
#   tmp_path：上传夹具专属目录。
# 输出：
#   None：不返回业务数据。
def test_bundle_checks_every_byte_and_portable_path(tmp_path):
    module = script("vision/verify_bundle.py")
    file = tmp_path / "file.txt"
    file.write_bytes(b"good")
    entry = {"path": file.name, "size_bytes": 4, "sha256": hashlib.sha256(b"good").hexdigest()}
    payload = {"schema": "dronedream.training-transfer-bundle.v1", "files": [entry]}
    manifest = tmp_path / "bundle-manifest.json"
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert module.verify(tmp_path, digest)["verified"] is True
    file.write_bytes(b"evil")
    with pytest.raises(ValueError, match="FILE_MISMATCH"):
        module.verify(tmp_path, digest)
    file.write_bytes(b"good")
    for path in ("../outside.txt", "/root/file", "C:/file", "a\\b", "./file.txt"):
        entry["path"] = path
        manifest.write_text(json.dumps(payload), encoding="utf-8")
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        with pytest.raises(ValueError, match="PATH_INVALID"):
            module.verify(tmp_path, digest)


# 功能：
#   作者语义必须显式且能对应每个可见面；未知类别不能被默认为可通行。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_authored_semantics_require_known_exact_visuals():
    module = script("corpus/prepare_school.py")
    world = b"""<sdf><world name="test"><model name="m"><static>true</static>
    <link name="l"><visual name="pane-visual"/></link></model></world></sdf>"""
    semantics = {
        "collision_primitives": [{"name": "pane", "semantic": "window-glazing"}],
        "visual_only_primitives": [],
    }
    labels, counts = module.authored_labels(world, semantics)
    assert labels["visuals"] == {"m::l::pane-visual": 6} and counts[6] == 1
    semantics["collision_primitives"][0]["semantic"] = "unreviewed-material"
    with pytest.raises(ValueError, match="NOT_REVIEWED"):
        module.authored_labels(world, semantics)


# 功能：
#   场景移到采集目录后仍使用正确贴图，缺文件及目录逃逸均在启动渲染前失败。
# 输入：
#   tmp_path：源纹理隔离目录。
# 输出：
#   None：不返回业务数据。
def test_render_resources_bound_before_gazebo_launch(tmp_path):
    world = b"<sdf><world><albedo_map>floor.ppm</albedo_map></world></sdf>"
    with pytest.raises(FileNotFoundError):
        bind_render_resources(world, tmp_path)
    (tmp_path / "floor.ppm").write_bytes(b"texture")
    derived, hashes = bind_render_resources(world, tmp_path)
    assert (tmp_path / "floor.ppm").as_posix().encode() in derived
    assert hashes == {"floor.ppm": hashlib.sha256(b"texture").hexdigest()}
    with pytest.raises(ValueError):
        bind_render_resources(world.replace(b"floor.ppm", b"../floor.ppm"), tmp_path)


# 功能：
#   原始渲染不变，合成镜头遮挡不能留下不可见物体的语义标签，质量标签来自实际变换。
# 输入：
#   无。
# 输出：
#   None：不返回业务数据。
def test_corruption_preserves_raw_and_updates_visible_supervision():
    rgb_stream, mask_stream = BytesIO(), BytesIO()
    with Image.new("RGB", (16, 16), (200, 100, 50)) as image:
        image.save(rgb_stream, format="PNG")
    with Image.new("L", (16, 16), 5) as mask:
        mask.save(mask_stream, format="PNG")
    raw, raw_mask = rgb_stream.getvalue(), mask_stream.getvalue()
    config = RenderCorruption(
        exposure_multiplier=0.5, blur_sigma_px=2.0, occlusion_rect=[0.0, 0.0, 0.5, 1.0]
    )
    changed, labels, quality = corrupt_rendered_pair(raw, raw_mask, config)
    assert raw == rgb_stream.getvalue() and raw_mask == mask_stream.getvalue()
    with Image.open(BytesIO(changed)) as image, Image.open(BytesIO(labels)) as mask:
        pixels, classes = np.array(image), np.array(mask)
    assert not pixels[:, :8].any() and not classes[:, :8].any()
    assert (classes[:, 8:] == 5).all() and (pixels[:, 8:, 0] == 100).all()
    assert quality == {"blurred": 1.0, "occluded": 1.0}
    with pytest.raises(ValueError):
        RenderCorruption(occlusion_rect=[0.9, 0.0, 0.1, 1.0])


# 功能：
#   上传目录不能混入未索引的旧脚本或同名模块，即使所有索引文件的摘要都正确。
# 输入：
#   tmp_path、extra：隔离上传根和清单外文件位置。
# 输出：
#   None：混入额外文件时必须拒绝整个上传包。
@pytest.mark.parametrize("extra", ["torch.py", "scripts/json.py", "old/entry.py"])
def test_bundle_rejects_unlisted_code(tmp_path, extra):
    module = script("vision/verify_bundle.py")
    (tmp_path / "good.txt").write_bytes(b"good")
    payload = {
        "schema": "dronedream.training-transfer-bundle.v1",
        "files": [
            {"path": "good.txt", "sha256": hashlib.sha256(b"good").hexdigest(), "size_bytes": 4}
        ],
    }
    manifest = tmp_path / "bundle-manifest.json"
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    additional = tmp_path / extra
    additional.parent.mkdir(parents=True, exist_ok=True)
    additional.write_text("# obsolete code", encoding="utf-8")
    with pytest.raises(ValueError, match="UNLISTED"):
        module.verify(tmp_path, digest)


# 功能：
#   重复配置键必须在读取大数据或建立输出前被拒绝，避免教师与训练器采用歧义配置。
# 输入：
#   tmp_path、monkeypatch、name：隔离目录、入口参数替身和待测训练脚本。
# 输出：
#   None：两种入口均不能接受重复键。
@pytest.mark.parametrize("name", ["train_risk.py", "build_risk.py"])
def test_action_risk_cli_rejects_ambiguous_config(tmp_path, monkeypatch, name):
    module = script("training/" + name)
    config = tmp_path / "config.json"
    config.write_text('{"seed": 1, "seed": 2}', encoding="utf-8")
    output = tmp_path / "output"
    arguments = (
        [
            "--config",
            str(config),
            "--training-dataset",
            "missing-train",
            "--validation-dataset",
            "missing-validation",
        ]
        if name.startswith("train_")
        else ["--teacher-config", str(config), "--episode", "missing-episode"]
    )
    monkeypatch.setattr("sys.argv", [name, *arguments, "--output", str(output)])
    with pytest.raises(ValueError, match="[Dd][Uu][Pp][Ll][Ii][Cc][Aa][Tt][Ee]"):
        module.main()
    assert not output.exists()


# 功能：
#   对照上传 wheel 核验已安装模块，旧版本或额外的旧模块都不能通过环境检查。
# 输入：
#   tmp_path、monkeypatch：隔离目录及安装位置替身。
# 输出：
#   None：原始模块通过，替换内容或增加模块后拒绝。
def test_training_environment_requires_exact_installed_core(tmp_path, monkeypatch):
    module = script("vision/verify_bundle.py")
    bundle, site = tmp_path / "bundle", tmp_path / "site"
    bundle.mkdir()
    package = site / "dronedream_agent_core"
    package.mkdir(parents=True)
    target = package / "__init__.py"
    target.write_bytes(b"# current\n")
    wheel_path = bundle / "dronedream_flight_agent_core-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel_path, "w") as wheel:
        wheel.writestr("dronedream_agent_core/__init__.py", target.read_bytes())
    monkeypatch.setattr(
        "importlib.metadata.distribution",
        lambda name: SimpleNamespace(locate_file=lambda path: site / path),
    )
    assert module.verify_installed_core(bundle) == 1
    target.write_bytes(b"# outdated\n")
    with pytest.raises(ValueError, match="CORE_MISMATCH"):
        module.verify_installed_core(bundle)
    target.write_bytes(b"# current\n")
    (package / "obsolete.py").write_bytes(b"# untracked legacy module\n")
    with pytest.raises(ValueError, match="EXTRA_OR_MISSING"):
        module.verify_installed_core(bundle)


# 功能：
#   辅助专家不能从含重复字段的证据产生标签，也不能覆盖另一作业已发布的数据。
# 输入：
#   tmp_path：隔离输入和输出目录。
# 输出：
#   None：歧义输入及已存在输出均被拒绝。
def test_advisor_builder_strict_evidence_and_exclusive_output(tmp_path):
    module = script("training/build_advisors.py")
    record = tmp_path / "record.jsonl"
    record.write_bytes(b'{"status":"verified","status":"failed"}\n')
    for loader in (module._json, module._jsonl):
        with pytest.raises(ValueError, match="(?i)duplicate"):
            loader(record)
    output = tmp_path / "output.jsonl"
    output.write_bytes(b"keep this evidence\n")
    with pytest.raises(FileExistsError):
        module._write_jsonl(output, {})
    assert output.read_bytes() == b"keep this evidence\n"


# 功能：
#   保留当前因果数据组装和真实部署验证入口，排除不含完整时序历史的旧数据入口。
# 输入：
#   无。
# 输出：
#   None：当前数据入口在包中，旧入口必须排除。
def test_bundle_uses_executed_control_dataset_entrypoint():
    module = script("training/prepare_bundle.py")
    assert "build_demonstrations.py" in module.SCRIPTS
    assert "assemble_controls.py" in module.SCRIPTS
    assert "validate_control.py" in module.SCRIPTS
    assert "verify_controls.py" in module.SCRIPTS
    assert "evaluate_control.py" in module.SCRIPTS
    assert len(module.SCRIPTS) == len(set(module.SCRIPTS))
    assert "build_policy.py" not in module.SCRIPTS


# 功能：
#   检查可搬运包包含实际训练器能够读取的固定控制配方，不依赖开发机私有路径。
# 输入：
#   无：读取仓库内公开的控制配置及上传白名单。
# 输出：
#   None：配置与训练接口不一致或遗漏白名单时失败。
def test_bundle_includes_valid_fixed_control_recipes():
    from dronedream_agent_core.training.causal.policy import CausalPolicyConfig
    from dronedream_agent_core.training.causal.regularization import (
        CausalRegularization,
        validate_regularization,
    )

    module = script("training/prepare_bundle.py")
    root = Path(__file__).parents[2]
    config_path = "training/control/baseline.json"
    regularization_path = "training/control/regularization.json"
    assert {config_path, regularization_path} <= set(module.SUPPORT_FILES)
    assert len(module.SUPPORT_FILES) == len(set(module.SUPPORT_FILES))
    config = CausalPolicyConfig.model_validate_json((root / config_path).read_bytes(), strict=True)
    regularization = CausalRegularization.model_validate_json(
        (root / regularization_path).read_bytes(), strict=True
    )
    validate_regularization(regularization, config.visual_feature_count)
    assert (config.history_length, config.visual_feature_count, config.seed) == (16, 139, 805)
    assert regularization.balance_mission_groups and regularization.visual_block_dropout == 0.35


# 功能：
#   云控制配方保持相同结构和优化参数，仅允许预声明的种子及单轮启动检查差异。
# 输入：
#   无：读取实际上传白名单、配方及云端执行脚本。
# 输出：
#   None：设备、保护路径、预算或配方与实际 CLI 不匹配时失败。
def test_cloud_control_recipes_are_bounded_and_packaged():
    from dronedream_agent_core.training.causal.policy import CausalPolicyConfig

    root = Path(__file__).parents[2]
    module = script("training/prepare_bundle.py")
    baseline = CausalPolicyConfig.model_validate_json(
        (root / "training/control/baseline.json").read_bytes()
    )
    recipes = dict(module.control_recipes(root / "training/control/baseline.json"))
    assert len(recipes) == 3
    for recipe, seed, epochs in (("smoke", 805, 1), ("seed-806", 806, 120), ("seed-807", 807, 120)):
        path = f"training/control/{recipe}.json"
        assert path not in module.SUPPORT_FILES
        config = CausalPolicyConfig.model_validate_json(recipes[path], strict=True)
        assert config.model_dump() == {**baseline.model_dump(), "seed": seed, "epochs": epochs}
    path = "training/cloud/run_control.sh"
    assert path in module.SUPPORT_FILES
    recipe = (root / path).read_text(encoding="utf-8")
    assert recipe.index("unset PYTHONPATH PYTHONHOME") < recipe.index('"$py"')
    assert "--device cuda" in recipe and "--check-installed" in recipe
    assert "verify_controls.py" in recipe
    assert "validate_control.py" in recipe
    assert "timeout --signal=TERM --kill-after=30s 3600" in recipe
    assert "test-replay.jsonl" not in recipe
    assert "--base-policy" not in recipe
    assert '--encoder-training-receipt "$encoder_root/training-receipt.json"' in recipe


# 功能：
#   检查单卡正式训练入口的恢复点间隔及依赖声明，防止默认 30 轮耗尽作业检查点预算。
# 输入：
#   无：读取本仓库的正式云训练脚本及包元数据。
# 输出：
#   None：验证固定配方且环境清理先于任何解释器执行。
def test_cloud_training_storage_and_runtime_dependencies():
    import tomllib

    root = Path(__file__).parents[2]
    recipe = (root / "training/cloud/run_vision.sh").read_text(encoding="utf-8")
    assert "--checkpoint-batches 500" in recipe
    assert recipe.index("unset PYTHONPATH PYTHONHOME") < recipe.index('"$py"')
    bootstrap = (root / "training/cloud/bootstrap.sh").read_text(encoding="utf-8")
    assert bootstrap.index("unset PYTHONPATH PYTHONHOME") < bootstrap.index("python3")
    metadata = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = metadata["project"]["optional-dependencies"]["local-vision-training"]
    assert "onnxruntime>=1.29,<2" in dependencies


def test_crown_alignment_rejects_empty_returns_and_preserves_species_shape(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]))
    from training.nature import crown

    rng = np.random.default_rng(22)
    h = rng.uniform(0, 14, 9000)
    angle = rng.uniform(0, 2*np.pi, len(h))
    width = np.where(h < 4, .07, 2.5*(1-h/16))
    tree = np.column_stack([width*np.cos(angle), width*np.sin(angle)*.58, h])
    shape = crown(tree)
    assert shape is not None and shape.shape == (74,)
    assert .2 < shape[1] < .41
    assert np.mean(shape[2:26]) > np.mean(shape[-24:])
    np.testing.assert_allclose(crown(tree*1.35 + [410, 15, 840]), shape, atol=.0001)
    assert crown(np.zeros((1800, 3))) is None


def test_rig_skin_is_closed_connected_and_weights_sum_to_one():
    import base64

    models = Path(__file__).parents[3]/"apps/web/src/features/flight/models"
    data = json.loads((models/"skin.json").read_text())
    assert set(data) == {"horse", "cow"}
    for mesh in data.values():
        def decode(key, dtype, mesh=mesh):
            return np.frombuffer(base64.b64decode(mesh[key], validate=True), dtype=dtype)

        size = len(decode("position", "<i2")) // 3
        faces = decode("faces", "<u2").reshape(-1, 3)
        assert faces.max() < size and len(np.unique(faces)) == size
        edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
        unique, counts = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
        assert (counts == 2).all() and size-len(unique)+len(faces) == 2
        neighbours = [set() for _ in range(size)]
        for i, j in unique:
            neighbours[i].add(j)
            neighbours[j].add(i)
        work, reached = [0], {0}
        while work:
            for neighbour in neighbours[work.pop()] - reached:
                reached.add(neighbour)
                work.append(neighbour)
        assert len(reached) == size
        assert decode("joints", "u1").max() < len(mesh["rest"]) == 25
        weights = decode("weights", "u1").reshape(size, 4)
        assert (weights.sum(axis=1) == 255).all()
