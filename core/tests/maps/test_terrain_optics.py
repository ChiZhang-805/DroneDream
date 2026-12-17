import hashlib

import numpy as np
import pytest
from PIL import Image

from dronedream_agent_core.localization.map_alignment import MapAlignmentLimits
from dronedream_agent_core.maps.terrain_optics import GazeboTerrainIndex, compile_gazebo_surfaces


def test_collada_budget_is_scoped_to_the_survey_format(monkeypatch):
    from dronedream_agent_core.resources import xml

    scene = b'<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema"/>'
    assert xml.parse_collada(scene).tag.endswith("}COLLADA")
    with pytest.raises(ValueError, match="XML_BUDGET_INVALID"):
        xml.parse_xml(scene, maximum_bytes=xml.COLLADA_BYTES)
    with pytest.raises(ValueError, match="DAE_SCENE_INVALID"):
        xml.parse_collada(b"<ordinary/>")
    monkeypatch.setattr(xml, "COLLADA_BYTES", len(scene) - 1)
    with pytest.raises(ValueError, match="XML_SIZE_LIMIT"):
        xml.parse_collada(scene)


def terrain(tmp_path, faces=((1, 2, 3), (2, 4, 3)), extra_mtl=""):
    # One sloping cell. The collision box intentionally does not match its visual.
    xml = b"""<sdf><world><model><static>true</static><link><visual name="orthophoto">
      <geometry><mesh><uri>surface.obj</uri></mesh></geometry></visual><collision>
      <geometry><box><size>30 30 30</size></box></geometry></collision>
      </link></model></world></sdf>"""
    world = tmp_path / "world.sdf"
    world.write_bytes(xml)
    (tmp_path / "surface.obj").write_text(
        "mtllib survey.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 1\nv 1 1 1\n"
        + "vt 0 0\nvn 0 0 1\n" * 4
        + "usemtl terrain\n"
        + "".join("f " + " ".join(f"{n}/{n}/{n}" for n in face) + "\n" for face in faces)
    )
    (tmp_path / "survey.mtl").write_text("newmtl terrain\nmap_Kd image.jpg\n" + extra_mtl)
    Image.new("RGB", (4, 4), (70, 110, 135)).save(tmp_path / "image.jpg")
    return world, hashlib.sha256(xml).hexdigest()


def test_survey_rays_match_original_visual_and_reject_backfaces(tmp_path):
    world, digest = terrain(tmp_path)
    index, receipt = compile_gazebo_surfaces(world, expected_world_sha256=digest)
    point = [[0.25, 0.5, 0.5]]
    hit = index.match(point, MapAlignmentLimits(), sensor_origins_world_m=[0.25, 0.5, 3.0])
    assert hit.valid.tolist() == [True]
    assert hit.surface_ranges_m[0] == pytest.approx(2.5)
    assert np.allclose(hit.normals[0], np.array([0.0, -1.0, 1.0]) / np.sqrt(2))
    below = index.match(point, MapAlignmentLimits(), sensor_origins_world_m=[0.25, 0.5, -2.0])
    assert not below.valid[0]
    assert not receipt["collision_geometry_used"] and not receipt["flight_qualification_granted"]
    assert set(receipt["resource_dependencies"]) == {"surface.obj", "survey.mtl", "image.jpg"}


@pytest.mark.parametrize("prefix", [False, True])
def test_survey_visibility_is_independent_of_spatial_tiling(prefix):
    front = np.array([[[-2., -2., 0.], [4., -2., 0.], [-2., 4., 0.]]])
    back = front[:, ::-1] - [0., 0., .12]
    limits = MapAlignmentLimits()

    def visible(tiles):
        return GazeboTerrainIndex(tiles).match(
            [[0., 0., 0.]], limits, sensor_origins_world_m=[0., 0., 2.],
            observed_range_prefix=prefix,
        ).valid[0]

    assert visible([np.concatenate((front, back))])
    assert visible([front, back])
    assert visible([back, front])
    assert not visible([front, back + [0., 0., .12]])
    assert not visible([front, back + [0., 0., .15]])


def test_large_survey_resource_keeps_its_original_geometry(tmp_path):
    world, digest = terrain(tmp_path)
    mesh = tmp_path / "surface.obj"
    with mesh.open("ab") as stream:
        stream.write((b"#" + b"x" * 1022 + b"\n") * 8192)
    _, receipt = compile_gazebo_surfaces(world, expected_world_sha256=digest)
    assert receipt["resource_dependencies"]["surface.obj"]["bytes"] > 8 * 1024**2
    assert receipt["survey_render_triangle_count"] == 2


def test_missing_triangles_stay_missing(tmp_path):
    world, digest = terrain(tmp_path, faces=((1, 2, 3),))
    index, _ = compile_gazebo_surfaces(world, expected_world_sha256=digest)
    result = index.match(
        [[0.8, 0.8, 0.8]], MapAlignmentLimits(), sensor_origins_world_m=[0.8, 0.8, 3.0]
    )
    assert not result.valid[0] and np.isinf(result.surface_ranges_m[0])


def test_overlapping_cells_and_transparency_are_refused(tmp_path):
    world, digest = terrain(tmp_path, faces=((1, 2, 3), (1, 2, 3)))
    with pytest.raises(ValueError, match="OVERLAPPING"):
        compile_gazebo_surfaces(world, expected_world_sha256=digest)
    world, digest = terrain(tmp_path, extra_mtl="d 0.6\n")
    with pytest.raises(ValueError, match="OPAQUE"):
        compile_gazebo_surfaces(world, expected_world_sha256=digest)


def test_photogrammetry_uses_obj_position_indices_independently_of_uv(tmp_path):
    world, _ = terrain(tmp_path)
    xml = world.read_bytes().replace(b"orthophoto", b"photogrammetry")
    world.write_bytes(xml)
    obj = tmp_path / "surface.obj"
    obj.write_text(obj.read_text().replace("3/3/3", "3/2/1"))
    index, receipt = compile_gazebo_surfaces(
        world, expected_world_sha256=hashlib.sha256(xml).hexdigest()
    )
    assert receipt["survey_render_triangle_count"] == 2
    hit = index.match(
        [[0.25, 0.5, 0.5]], MapAlignmentLimits(), sensor_origins_world_m=[0.25, 0.5, 3.0]
    )
    assert hit.valid.tolist() == [True] and hit.surface_ranges_m[0] == pytest.approx(2.5)


def test_simulated_stock_mount_requires_matching_model_and_declaration(tmp_path):
    from dronedream_agent_core.sensors.frames import has_oakd_simulation_mount

    sdf = tmp_path / "model.sdf"
    sdf.write_text(
        '<sdf><model><include merge="true"><uri>model://OakD-Lite</uri></include></model></sdf>'
    )
    assert has_oakd_simulation_mount(sdf, ["depth_camera"])
    assert not has_oakd_simulation_mount(sdf, ["camera"])
    sdf.write_text(
        '<sdf><model><include merge="true"><uri>model://Other</uri></include></model></sdf>'
    )
    assert not has_oakd_simulation_mount(sdf, ["depth_camera"])


def test_multiple_photographed_materials_preserve_faces_and_texture_dependencies(tmp_path):
    world, digest = terrain(tmp_path)
    obj = tmp_path / "surface.obj"
    obj.write_text(obj.read_text().replace("f 2/2/2", "usemtl facade\nf 2/2/2"))
    mtl = tmp_path / "survey.mtl"
    mtl.write_text(mtl.read_text() + "newmtl facade\nmap_Kd facade.jpg\n")
    Image.new("RGB", (4, 4), (200, 50, 70)).save(tmp_path / "facade.jpg")
    _, receipt = compile_gazebo_surfaces(world, expected_world_sha256=digest)
    assert receipt["survey_render_triangle_count"] == 2
    assert set(receipt["resource_dependencies"]) == {
        "surface.obj",
        "survey.mtl",
        "image.jpg",
        "facade.jpg",
    }
    mtl.write_text(mtl.read_text().replace("newmtl facade", "newmtl other"))
    with pytest.raises(ValueError, match="OPAQUE"):
        compile_gazebo_surfaces(world, expected_world_sha256=digest)
