"""Read the textured render meshes used by the static Gazebo survey worlds.

Keep the original render triangles, including gaps in a survey.
The returned index predicts visibility in a simulator; it grants no flight authority.
"""

import hashlib
import io
import re
from pathlib import Path

import numpy as np
from PIL import Image

from dronedream_agent_core.localization.map_alignment import MapSurfaceIndex
from dronedream_agent_core.maps.surface_geometry import MESH, MeshRayIndex
from dronedream_agent_core.plugins.files import portable_plugin_path, read_plugin_file
from dronedream_agent_core.resources.xml import COLLADA_BYTES, parse_collada, parse_xml

MAX_FACES = 1_500_000
MAX_BYTES = 192 * 1024**2
FACE = re.compile(rb"(\d+)/(\d+)/(\d+)\s+(\d+)/(\d+)/(\d+)\s+(\d+)/(\d+)/(\d+)")


class GazeboTerrainIndex(MapSurfaceIndex):
    """Spatially tiled render facets using the ordinary bounded first-hit matcher."""

    @staticmethod
    def _blocked(inside, enter, margin):
        # All tiles belong to ONE two-sided render mesh. A back face hidden
        # behind the first visible layer must not veto that layer just because
        # it was indexed in another tile. Reject ties regardless of tile order.
        nearest = enter.min(axis=1, keepdims=True)
        return np.any(inside & (enter <= nearest + margin), axis=1)

    def __init__(self, tiles):
        centers, halves = [], []
        self.meshes, self.mesh_acceleration, self.mesh_optics = {}, {}, {}
        for i, triangles in enumerate(tiles):
            lo, hi = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
            center = (lo + hi) * 0.5
            local = triangles - center
            local.setflags(write=False)
            centers.append(center)
            halves.append(np.maximum((hi - lo) * 0.5, 1e-8))
            self.meshes[i] = local
            self.mesh_acceleration[i] = MeshRayIndex(local)
            # A back-facing first hit cannot establish registration. Keeping it
            # as an occluder also prevents looking through a survey from below.
            self.mesh_optics[i] = (True, 1.0)
        n = len(centers)
        self.centers, self.halves = np.asarray(centers), np.asarray(halves)
        self.extents = self.halves
        self.rotations = np.broadcast_to(np.eye(3), (n, 3, 3))
        self.kinds = np.full(n, MESH)
        self.registration_eligible = np.ones(n, dtype=bool)
        self.primitive_counts = dict(box=0, cylinder=0, sphere=0, mesh=n)
        for value in (self.centers, self.halves, self.kinds, self.registration_eligible):
            value.setflags(write=False)


def _terrain_tiles(vertices, faces):
    if not 1 <= len(faces) <= MAX_FACES or faces.min() < 0 or faces.max() >= len(vertices):
        raise ValueError("GAZEBO_SURVEY_FACE_RANGE_INVALID")
    if not np.isfinite(vertices).all() or np.max(np.abs(vertices)) > 1e6:
        raise ValueError("GAZEBO_SURVEY_VERTEX_INVALID")
    corners = vertices[faces]
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    area = np.linalg.norm(normal, axis=1)
    if (area < 1e-12).any():
        raise ValueError("GAZEBO_SURVEY_DEGENERATE_FACE")
    facade = np.abs(normal[:, 2]) < 1e-10 * area
    if facade.sum() > 2 or np.any(normal[~facade, 2] <= 0) or np.all(facade):
        raise ValueError("GAZEBO_SURVEY_ORIENTED_GRID_REQUIRED")
    terrain = corners[~facade]
    xy = vertices[np.unique(faces[~facade]), :2]
    if len(np.unique(xy, axis=0)) != len(xy):
        raise ValueError("GAZEBO_SURVEY_MULTIPLE_HEIGHTS")
    span = np.ptp(terrain[:, :, :2], axis=1)
    step = span[0]
    if np.any(step < 1e-4) or not np.allclose(span, step, rtol=0, atol=1e-6):
        raise ValueError("GAZEBO_SURVEY_GRID_SPACING_INVALID")
    origin = xy.min(axis=0)
    grid_xy = (xy - origin) / step
    if not np.allclose(grid_xy, np.rint(grid_xy), rtol=0, atol=1e-6):
        raise ValueError("GAZEBO_SURVEY_OFF_GRID_VERTEX")
    # Each triangle omits one of the four cell corners. A pair must omit
    # opposite corners, or the facets overlap and leave an ambiguous surface.
    grid = np.rint((terrain[:, :, :2] - origin) / step).astype(np.int32)
    cell = grid.min(axis=1)
    width = int(cell[:, 0].max()) + 1
    cell_id = cell[:, 1].astype(np.int64) * width + cell[:, 0]
    offset = grid - cell[:, None, :]
    omitted = 6 - (offset[:, :, 0] + 2 * offset[:, :, 1]).sum(axis=1)
    order = np.argsort(cell_id, kind="stable")
    same = np.diff(cell_id[order]) == 0
    if np.any(same[1:] & same[:-1]) or np.any(
        (omitted[order][:-1] + omitted[order][1:])[same] != 3
    ):
        raise ValueError("GAZEBO_SURVEY_OVERLAPPING_FACETS")
    tile = (cell[:, 1].astype(np.int64) // 32) * (width // 32 + 1) + cell[:, 0] // 32
    order = np.argsort(tile, kind="stable")
    for indices in np.split(order, np.flatnonzero(np.diff(tile[order])) + 1):
        yield terrain[indices]
    if facade.any():
        wall = corners[facade]
        distances = (wall.reshape(-1, 3) - wall[0, 0]) @ (normal[facade][0] / area[facade][0])
        if np.max(np.abs(distances)) > 1e-6:
            raise ValueError("GAZEBO_SURVEY_FACADE_NONPLANAR")
        yield wall


def _read_obj(raw):
    positions, face_text = bytearray(), bytearray()
    materials, selected = [], set()
    current_material = None
    counts = {"v": 0, "vt": 0, "vn": 0, "f": 0}
    for line in io.BytesIO(raw):
        line = line.partition(b"#")[0].strip()
        if not line:
            continue
        key, _, data = line.partition(b" ")
        if key == b"v":
            if len(data.split()) != 3:
                raise ValueError("GAZEBO_SURVEY_VERTEX_INVALID")
            positions.extend(data + b"\n")
            counts["v"] += 1
        elif key in (b"vt", b"vn"):
            counts[key.decode()] += 1
        elif key == b"f":
            if not current_material:
                raise ValueError("GAZEBO_SURVEY_FACE_MATERIAL_REQUIRED")
            face = FACE.fullmatch(data)
            if face is None:
                raise ValueError("GAZEBO_SURVEY_INDEXED_TRIANGLES_REQUIRED")
            face_text.extend(b" ".join(face.groups()) + b"\n")
            counts["f"] += 1
            if counts["f"] > MAX_FACES:
                raise ValueError("GAZEBO_SURVEY_FACE_BUDGET_EXCEEDED")
        elif key == b"mtllib":
            materials.append(portable_plugin_path(data.decode("utf-8")))
        elif key == b"usemtl":
            current_material = data.decode("utf-8")
            selected.add(current_material)
        elif key not in (b"g", b"s", b"o"):
            raise ValueError("GAZEBO_SURVEY_OBJ_DIRECTIVE_UNSUPPORTED")
    xyz = np.fromstring(bytes(positions), sep=" ", dtype=float)
    indices = np.fromstring(bytes(face_text), sep=" ", dtype=np.int64)
    if (
        len(materials) != 1
        or not selected
        or xyz.size != counts["v"] * 3
        or not counts["f"]
        or indices.size != counts["f"] * 9
    ):
        raise ValueError("GAZEBO_SURVEY_OBJ_INVALID")
    corners = indices.reshape(-1, 3)
    if np.any(corners.min(axis=0) < 1) or np.any(
        corners.max(axis=0) > [counts["v"], counts["vt"], counts["vn"]]
    ):
        raise ValueError("GAZEBO_SURVEY_FACE_RANGE_INVALID")
    return xyz.reshape(-1, 3), corners[:, 0].reshape(-1, 3) - 1, materials[0], selected


def _opaque_textures(mtl, selected):
    textures = {}
    material = None
    for line in mtl.decode("utf-8").splitlines():
        row = line.partition("#")[0].split()
        if not row:
            continue
        if row[0] == "newmtl" and len(row) == 2 and row[1] not in textures:
            material = row[1]
            textures[material] = None
        elif material and row[0] == "map_Kd" and len(row) == 2 and textures[material] is None:
            textures[material] = portable_plugin_path(row[1])
        elif not material or (row[0] not in {"Ka", "Kd"} and row != ["illum", "0"]):
            raise ValueError("GAZEBO_SURVEY_OPAQUE_TEXTURE_REQUIRED")
    if not selected.issubset(textures) or any(textures[name] is None for name in selected):
        raise ValueError("GAZEBO_SURVEY_OPAQUE_TEXTURE_REQUIRED")
    return sorted({textures[name] for name in selected})


def _photo_tiles(triangles):
    """Partition existing render facets spatially, without filling boundaries or joining shells."""
    centers = triangles.mean(axis=1)
    pending = [np.arange(len(triangles))]
    while pending:
        ids = pending.pop()
        if len(ids) <= 1536:
            yield triangles[ids]
            continue
        axis = np.ptp(centers[ids], axis=0).argmax()
        mid = len(ids) // 2
        ordered = ids[np.argpartition(centers[ids, axis], mid)]
        pending.extend((ordered[:mid], ordered[mid:]))


def _collada_surface(raw):
    # The campus exporter writes a single identity-transformed metric mesh. Other
    # COLLADA scenes need an importer that can resolve their entire scene graph.
    root = parse_collada(raw)
    namespace = "{http://www.collada.org/2005/11/COLLADASchema}"
    for node in root.iter():
        node.tag = node.tag.removeprefix(namespace)
    mesh = root.find("library_geometries/geometry/mesh")
    instance = root.find("library_visual_scenes/visual_scene/node/instance_geometry")
    parts = root.findall(".//triangles")
    if (
        mesh is None
        or instance is None
        or len(parts) != 1
        or root.findtext("asset/up_axis") != "Z_UP"
        or root.find("asset/unit[@meter='1']") is None
        or len(root.findall(".//node")) != 1
        or len(root.findall(".//geometry")) != 1
        or len(root.findall(".//instance_geometry")) != 1
        or instance.get("url") != "#" + root.find("library_geometries/geometry").get("id", "")
        or [n.tag for n in root.find(".//node")] != ["instance_geometry"]
        or any(n.tag not in {"source", "vertices", "triangles"} for n in mesh)
        or any(
            root.find(".//" + tag) is not None
            for tag in (
                "extra",
                "transparent",
                "transparency",
                "instance_node",
                "controller",
                "animation",
            )
        )
        or len(root.findall(".//image")) != 1
        or len(root.findall(".//effect")) != 1
        or len(root.findall(".//material")) != 1
        or len(root.findall(".//texture")) != 1
        or root.find(".//lambert/diffuse/texture") is None
    ):
        raise ValueError("GAZEBO_SURVEY_DAE_SCENE_UNSUPPORTED")
    primitive = parts[0]
    layout = {n.get("semantic"): n for n in primitive.findall("input")}
    if set(layout) != {"VERTEX", "NORMAL", "TEXCOORD"} or sorted(
        int(n.get("offset")) for n in layout.values()
    ) != [0, 1, 2]:
        raise ValueError("GAZEBO_SURVEY_DAE_LAYOUT_UNSUPPORTED")
    vertices = mesh.find("vertices")
    pos = vertices.find("input[@semantic='POSITION']") if vertices is not None else None
    if pos is None or layout["VERTEX"].get("source") != "#" + vertices.get("id", ""):
        raise ValueError("GAZEBO_SURVEY_DAE_VERTEX_SOURCE_INVALID")
    count = int(primitive.get("count", "0"))
    if not 1 <= count <= MAX_FACES:
        raise ValueError("GAZEBO_SURVEY_FACE_BUDGET_EXCEEDED")
    indices = np.fromstring(primitive.findtext("p", ""), sep=" ", dtype=np.int64)
    if indices.size != count * 9 or indices.min() < 0:
        raise ValueError("GAZEBO_SURVEY_FACE_RANGE_INVALID")
    refs = indices.reshape(-1, 3)
    xyz = faces = None
    for name, entry in layout.items():
        source_id = (pos if name == "VERTEX" else entry).get("source", "").removeprefix("#")
        source = next((n for n in mesh.findall("source") if n.get("id") == source_id), None)
        accessor = source.find("technique_common/accessor") if source is not None else None
        values = source.find("float_array") if source is not None else None
        width = 2 if name == "TEXCOORD" else 3
        if (
            accessor is None
            or values is None
            or accessor.get("source") != "#" + values.get("id", "")
            or int(accessor.get("stride", "1")) != width
            or int(accessor.get("offset", "0")) != 0
        ):
            raise ValueError("GAZEBO_SURVEY_DAE_ACCESSOR_INVALID")
        size = int(accessor.get("count", "0"))
        data = np.fromstring(values.text or "", sep=" ")
        ids = refs[:, int(entry.get("offset"))]
        if (
            data.size != size * width
            or data.size != int(values.get("count", "0"))
            or not np.isfinite(data).all()
            or ids.max() >= size
        ):
            raise ValueError("GAZEBO_SURVEY_DAE_ACCESSOR_INVALID")
        if name == "VERTEX":
            xyz, faces = data.reshape(-1, 3), ids.reshape(-1, 3)
    return xyz, faces, root.findtext("library_images/image/init_from", "")


def compile_gazebo_surfaces(world_path: Path, *, expected_world_sha256: str):
    """Compile a Gazebo render surface; legacy worlds use the existing compiler."""
    from dronedream_agent_core.maps.optics import compile_optical_map

    data = read_plugin_file(world_path, limit=32 * 1024**2)
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_world_sha256:
        raise ValueError("OPTICAL_MAP_WORLD_DIGEST_MISMATCH")
    xml = parse_xml(data, maximum_bytes=32 * 1024**2)
    visuals = xml.findall(".//visual")
    kind = visuals[0].get("name") if len(visuals) == 1 else ""
    uri = visuals[0].findtext("geometry/mesh/uri", "") if len(visuals) == 1 else ""
    grid = kind == "orthophoto" and uri == "surface.obj"
    obj = kind == "photogrammetry" and uri.endswith(".obj")
    dae = kind == "photographed" and uri.endswith(".dae")
    if not (grid or obj or dae):
        index, _, receipt = compile_optical_map(
            world_path, expected_world_sha256=expected_world_sha256
        )
        return index, receipt
    if (
        xml.tag != "sdf"
        or any(
            len(xml.findall(path)) != 1
            for path in ("world", ".//model", ".//link", "world/model/link/visual")
        )
        or xml.findtext("world/model/static", "").strip() not in {"true", "1"}
        or any(
            xml.find(".//" + tag) is not None
            for tag in (
                "pose",
                "scale",
                "frame",
                "actor",
                "plugin",
                "include",
                "population",
                "state",
            )
        )
        or [child.tag for child in visuals[0]] not in (["geometry"], ["geometry", "cast_shadows"])
        or [child.tag for child in visuals[0].find("geometry")] != ["mesh"]
        or [child.tag for child in visuals[0].find("geometry/mesh")] != ["uri"]
    ):
        raise ValueError("GAZEBO_SURVEY_TRANSFORM_OR_MATERIAL_UNSUPPORTED")
    dependencies = {}

    def resource(name, limit):
        content = read_plugin_file(world_path.parent / portable_plugin_path(name), limit=limit)
        dependencies[name] = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        return content

    if dae:
        xyz, faces, filename = _collada_surface(resource(uri, COLLADA_BYTES))
        textures = [(Path(uri).parent / portable_plugin_path(filename)).as_posix()]
    else:
        xyz, faces, filename, selected = _read_obj(resource(uri, MAX_BYTES))
        mtl = (Path(uri).parent / filename).as_posix()
        textures = [
            (Path(mtl).parent / name).as_posix()
            for name in _opaque_textures(resource(mtl, 65536), selected)
        ]
    for texture in textures:
        with Image.open(io.BytesIO(resource(texture, 64 * 1024**2))) as image:
            if image.format != "JPEG" or image.mode not in {"L", "RGB"}:
                raise ValueError("GAZEBO_SURVEY_OPAQUE_TEXTURE_REQUIRED")
            image.verify()
    if grid:
        index = GazeboTerrainIndex(_terrain_tiles(xyz, faces))
        rendered = len(faces)
    else:
        if not np.isfinite(xyz).all() or np.max(np.abs(xyz)) > 1e6:
            raise ValueError("GAZEBO_SURVEY_VERTEX_INVALID")
        triangles = xyz[faces]
        cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        visible = (cross != 0).any(axis=1)
        rendered = int(visible.sum())
        if not rendered:
            raise ValueError("GAZEBO_SURVEY_EMPTY_RENDER_MESH")
        index = GazeboTerrainIndex(_photo_tiles(triangles[visible]))
    return index, {
        "schema": "dronedream.optical-map.v1",
        "source_world_sha256": digest,
        "resource_dependencies": dependencies,
        "primitive_counts": index.primitive_counts,
        "survey_render_triangle_count": rendered,
        "zero_area_faces": len(faces) - rendered,
        "resource_lineage_checked": False,
        "ineligible_occluder_count": 0,
        "excluded_dynamic_models": [],
        "covariance_qualified": False,
        "flight_qualification_granted": False,
        "collision_geometry_used": False,
    }
