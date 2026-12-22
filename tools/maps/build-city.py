"""Convert observed 3D Tiles into aligned ENU GLB, Gazebo OBJ and collision meshes.

Run with Blender --background --factory-startup --python this-file -- ... .
All output is a reproducible build artifact. Geometry is never invented to fill
photogrammetric holes; the same clipped triangles drive rendering and physics.
"""

import argparse
import hashlib
import json
import math
import struct
import sys
import tempfile
import time
from pathlib import Path
from xml.etree import ElementTree as ET

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helsinki_photogrammetry import read_glb

sys.path.pop(0)


def ecef_origin(lon, lat, height):
    lon, lat = math.radians(lon), math.radians(lat)
    eccentricity = 6.6943799901413165e-3
    radius = 6378137.0 / math.sqrt(1.0 - eccentricity * math.sin(lat) ** 2)
    position = np.array(
        [
            (radius + height) * math.cos(lat) * math.cos(lon),
            (radius + height) * math.cos(lat) * math.sin(lon),
            (radius * (1.0 - eccentricity) + height) * math.sin(lat),
        ]
    )
    rotation = np.array(
        [
            [-math.sin(lon), math.cos(lon), 0.0],
            [-math.sin(lat) * math.cos(lon), -math.sin(lat) * math.sin(lon), math.cos(lat)],
            [math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)],
        ]
    )
    return position, rotation


def local_vertices(vertices, world, tile_transform, rtc, origin, rotation):
    """Use float64 until ECEF subtraction, avoiding metre-scale float32 loss."""
    relative = vertices.astype(np.float64) @ world[:3, :3].T + world[:3, 3]
    absolute = (relative + rtc) @ tile_transform[:3, :3].T + tile_transform[:3, 3]
    return (absolute - origin) @ rotation.T


def crop_mesh(obj, extent):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    x0, y0, x1, y1 = extent
    for point, normal in [
        ((x0, 0, 0), (-1, 0, 0)),
        ((x1, 0, 0), (1, 0, 0)),
        ((0, y0, 0), (0, -1, 0)),
        ((0, y1, 0), (0, 1, 0)),
    ]:
        bmesh.ops.bisect_plane(
            bm,
            geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
            plane_co=point,
            plane_no=normal,
            dist=1.0e-5,
            clear_outer=True,
            clear_inner=False,
        )
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    degenerate = [face for face in bm.faces if face.calc_area() < 1.0e-8]
    bmesh.ops.delete(bm, geom=degenerate, context="FACES")
    loose = [vertex for vertex in bm.verts if not vertex.link_faces]
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def source_triangle_count(document):
    return sum(
        document["accessors"][primitive["indices"]]["count"] // 3
        for mesh in document.get("meshes", [])
        for primitive in mesh["primitives"]
        if primitive.get("mode", 4) == 4 and "indices" in primitive
    )


def simplify_for_interaction(obj, ratio):
    faces = len(obj.data.polygons)
    if faces < 16 or ratio >= 1:
        return
    # A glTF vertex can be split at a normal or a UV seam. Collapse needs
    # geometric neighbours; disconnected triangles can otherwise disappear
    # individually and leave real holes in the Gazebo collision surface.
    # UVs live on face corners, so joining coincident positions retains seams.
    topology = bmesh.new()
    topology.from_mesh(obj.data)
    bmesh.ops.remove_doubles(topology, verts=list(topology.verts), dist=1.0e-5)
    topology.to_mesh(obj.data)
    topology.free()
    obj.data.update()
    modifier = obj.modifiers.new("Interactive detail", "DECIMATE")
    modifier.ratio = max(ratio, 12 / faces)
    modifier.use_collapse_triangulate = True
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=modifier.name)
    # Collapse can leave duplicate polygons. The glTF exporter discards them;
    # normalize once here so Blender, Gazebo and the height samples agree.
    obj.data.validate(clean_customdata=False)


def write_obj_chunks(obj, directory, max_faces=8192):
    """Bound each surface index; retain identical visual/collision triangles."""
    mesh = obj.data
    mesh.calc_loop_triangles()
    uv = mesh.uv_layers.active
    resources = []
    # Source tiles use one photographic atlas. Preserve material grouping for
    # glTF sources with multiple primitives as well.
    groups = {}
    for triangle in mesh.loop_triangles:
        groups.setdefault(triangle.material_index, []).append(triangle)
    for material_index, faces in groups.items():
        material = mesh.materials[material_index]
        image = next(
            node.image
            for node in material.node_tree.nodes
            if node.type == "TEX_IMAGE" and node.image
        )
        # glTF embeds the original photographic atlas. Preserve its bytes;
        # another JPEG encoding loses detail before Gaussian sampling begins.
        payload = bytes(image.packed_file.data) if image.packed_file else None
        extension = ".jpg" if payload and payload.startswith(b"\xff\xd8") else ".png"
        texture = directory / "textures" / (image.name + extension)
        texture.parent.mkdir(exist_ok=True)
        if not texture.exists():
            if payload:
                texture.write_bytes(payload)
            else:
                image.filepath_raw = str(texture)
                image.file_format = "PNG"
                image.save()
        for first in range(0, len(faces), max_faces):
            name = f"{obj.name}-{material_index}-{first // max_faces}"
            output = directory / (name + ".obj")
            batch = faces[first : first + max_faces]
            # UV seams are deliberately split; topology remains an open observed
            # surface, and must not be advertised as a closed solid volume.
            lines = [f"mtllib {name}.mtl", f"o {name}", "usemtl photo"]
            for triangle in batch:
                for index in triangle.vertices:
                    vertex = mesh.vertices[index].co
                    lines.append("v {:.6f} {:.6f} {:.6f}".format(*tuple(vertex)))
            for triangle in batch:
                for loop in triangle.loops:
                    lines.append("vt {:.7f} {:.7f}".format(*tuple(uv.data[loop].uv)))
            for triangle in batch:
                for _ in triangle.vertices:
                    lines.append("vn {:.7f} {:.7f} {:.7f}".format(*tuple(triangle.normal)))
            for i in range(len(batch)):
                ids = [i * 3 + j + 1 for j in range(3)]
                lines.append("f " + " ".join(f"{j}/{j}/{j}" for j in ids))
            output.write_text("\n".join(lines) + "\n", encoding="utf-8")
            output.with_suffix(".mtl").write_text(
                (
                    'newmtl photo\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nd 1\nillum 1\nmap_Kd textures/'
                    f'{texture.name}'
                    '\n'
                ),
                encoding="utf-8",
            )
            resources.append(
                {
                    "uri": f"meshes/{output.name}",
                    "triangles": len(batch),
                    "texture": f"meshes/textures/{texture.name}",
                }
            )
    return resources


class SurfaceGrid:
    """Merge per-tile ray casts without retaining the entire city in RAM."""

    def __init__(self, extent, spacing):
        x0, y0, x1, y1 = extent
        self.x = np.arange(x0, x1 + 0.001, spacing)
        self.y = np.arange(y0, y1 + 0.001, spacing)
        self.heights = np.full((len(self.y), len(self.x)), -np.inf)
        self.lowest, self.highest = math.inf, -math.inf
        self.vertices = self.triangles = 0

    def include(self, obj):
        vertices = [tuple(v.co) for v in obj.data.vertices]
        faces = [tuple(p.vertices) for p in obj.data.polygons]
        points = np.asarray(vertices)
        low, high = points.min(axis=0), points.max(axis=0)
        self.lowest = min(self.lowest, float(low[2]))
        self.highest = max(self.highest, float(high[2]))
        self.vertices += len(vertices)
        self.triangles += len(faces)
        tree = BVHTree.FromPolygons(vertices, faces, all_triangles=True)
        for iy in np.flatnonzero((self.y >= low[1]) & (self.y <= high[1])):
            for ix in np.flatnonzero((self.x >= low[0]) & (self.x <= high[0])):
                hit, _, _, _ = tree.ray_cast(
                    Vector((self.x[ix], self.y[iy], high[2] + 1)),
                    Vector((0, 0, -1)),
                    high[2] - low[2] + 2,
                )
                if hit is not None:
                    self.heights[iy, ix] = max(self.heights[iy, ix], hit.z)

    def samples(self):
        return [
            [round(float(value), 3) if math.isfinite(value) else None for value in row]
            for row in self.heights
        ]


def world_document(resources, origin, name):
    sdf = ET.Element("sdf", version="1.9")
    world = ET.SubElement(sdf, "world", name=name.replace("-", "_"))
    for system, filename in [
        ("Physics", "physics"),
        ("UserCommands", "user-commands"),
        ("SceneBroadcaster", "scene-broadcaster"),
        ("Sensors", "sensors"),
    ]:
        plugin = ET.SubElement(
            world,
            "plugin",
            filename=f"gz-sim-{filename}-system",
            name=f"gz::sim::systems::{system}",
        )
        if system == "Sensors":
            ET.SubElement(plugin, "render_engine").text = "ogre2"
    physics = ET.SubElement(world, "physics", name="physics", type="ignored")
    ET.SubElement(physics, "max_step_size").text = "0.004"
    ET.SubElement(physics, "real_time_factor").text = "1"
    ET.SubElement(world, "gravity").text = "0 0 -9.80665"
    scene = ET.SubElement(world, "scene")
    ET.SubElement(scene, "ambient").text = "0.8 0.8 0.8 1"
    ET.SubElement(scene, "background").text = "0.65 0.78 0.9 1"
    light = ET.SubElement(world, "light", name="sun", type="directional")
    ET.SubElement(light, "direction").text = "-0.5 0.3 -1"
    ET.SubElement(light, "diffuse").text = "0.6 0.6 0.6 1"
    coords = ET.SubElement(world, "spherical_coordinates")
    for tag, value in [
        ("surface_model", "EARTH_WGS84"),
        ("world_frame_orientation", "ENU"),
        ("latitude_deg", origin[1]),
        ("longitude_deg", origin[0]),
        ("elevation", origin[2]),
        ("heading_deg", 0),
    ]:
        ET.SubElement(coords, tag).text = str(value)
    model = ET.SubElement(world, "model", name="observed_city")
    ET.SubElement(model, "static").text = "true"
    link = ET.SubElement(model, "link", name="surface")
    for i, item in enumerate(resources):
        for kind in ("visual", "collision"):
            element = ET.SubElement(link, kind, name=f"{kind}_{i}")
            geometry = ET.SubElement(element, "geometry")
            mesh = ET.SubElement(geometry, "mesh")
            ET.SubElement(mesh, "uri").text = item["uri"]
            if kind == "visual":
                material = ET.SubElement(element, "material")
                ET.SubElement(material, "double_sided").text = "true"
                ET.SubElement(material, "ambient").text = "1 1 1 1"
                ET.SubElement(material, "diffuse").text = "1 1 1 1"
                pbr = ET.SubElement(ET.SubElement(material, "pbr"), "metal")
                ET.SubElement(pbr, "albedo_map").text = item["texture"]
                ET.SubElement(pbr, "roughness").text = "1"
                ET.SubElement(pbr, "metalness").text = "0"
    ET.indent(sdf)
    return ET.tostring(sdf, encoding="unicode")


def import_tile(path, raw, output):
    if path.is_file():
        bpy.ops.import_scene.gltf(filepath=str(path))
        return
    # Blender imports by filename. Keep one tile only until its embedded
    # meshes and textures have been loaded into the scene.
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        transient = Path(scratch) / path.name
        transient.write_bytes(raw)
        bpy.ops.import_scene.gltf(filepath=str(transient))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extent", type=float, nargs=4, help="Defaults to the acquired map region")
    parser.add_argument("--name", default="city-scene")
    parser.add_argument("--surface-grid", type=float, default=2.0)
    parser.add_argument(
        "--partitioned",
        action="store_true",
        help="Export each source tile separately without a whole-city Blender scene",
    )
    parser.add_argument(
        "--triangle-budget",
        type=int,
        help="Approximate visual and collision triangle budget for an interactive whole-map export",
    )
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    args.source = args.source.resolve()
    args.output = args.output.resolve()
    source_bytes = args.source.read_bytes()
    manifest = json.loads(source_bytes)
    builder_sha256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if args.extent is None:
        args.extent = manifest["extent_enu_m"]
    source_root = args.source.parent
    interaction_ratio = 1.0
    if args.triangle_budget is not None:
        if args.triangle_budget <= 0:
            parser.error("--triangle-budget must be positive")
        source_triangles = 0
        for tile in manifest["tiles"]:
            raw = read_glb(source_root, tile)
            size, chunk_type = struct.unpack_from("<II", raw, 12)
            if chunk_type != 0x4E4F534A:
                raise ValueError(f"Missing GLB JSON chunk in {tile['glb']}")
            source_triangles += source_triangle_count(json.loads(raw[20 : 20 + size]))
        interaction_ratio = min(1.0, args.triangle_budget / max(1, source_triangles))
    origin, rotation = ecef_origin(*manifest["origin_wgs84"])
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    args.output.mkdir(parents=True, exist_ok=True)
    mesh_dir = args.output / "meshes"
    mesh_dir.mkdir(exist_ok=True)
    objects, resources, invisible_tiles = [], [], []
    partitions = []
    surface = SurfaceGrid(args.extent, args.surface_grid)
    object_count = 0
    glb_hashes = {}
    started = time.monotonic()
    for number, tile in enumerate(manifest["tiles"]):
        raw = read_glb(source_root, tile)
        glb_hashes[tile["glb"]] = hashlib.sha256(raw).hexdigest()
        length = struct.unpack_from("<I", raw, 12)[0]
        document = json.loads(raw[20 : 20 + length])
        materials = document.get("materials", [])
        if materials and all(
            m.get("alphaMode") == "BLEND"
            and m.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])[3] == 0
            for m in materials
        ):
            # Helsinki includes invisible coarse scaffolding. It is neither
            # observed opaque geometry nor a legitimate collision surface.
            invisible_tiles.append(tile["url"])
            continue
        existing = set(bpy.data.objects)
        import_tile(source_root / tile["glb"], raw, args.output)
        imported = set(bpy.data.objects) - existing
        helpers = [obj for obj in imported if obj.type != "MESH"]
        transform = np.array(tile["transform"], dtype=np.float64).reshape((4, 4), order="F")
        for obj in sorted(imported, key=lambda o: o.name):
            if obj.type != "MESH":
                continue
            points = np.empty(len(obj.data.vertices) * 3, dtype=np.float64)
            obj.data.vertices.foreach_get("co", points)
            points = local_vertices(
                points.reshape((-1, 3)),
                np.array(obj.matrix_world),
                transform,
                np.array(tile["rtc_center_ecef_m"]),
                origin,
                rotation,
            )
            obj.parent = None
            obj.matrix_world = Matrix.Identity(4)
            obj.data.vertices.foreach_set("co", points.flatten())
            obj.name = f"tile-{number:04d}-{object_count:04d}"
            crop_mesh(obj, args.extent)
            if not obj.data.polygons:
                bpy.data.objects.remove(obj, do_unlink=True)
                continue
            simplify_for_interaction(obj, interaction_ratio)
            for material_index, material in enumerate(obj.data.materials):
                for node_index, node in enumerate(material.node_tree.nodes):
                    if node.type == "TEX_IMAGE" and node.image:
                        node.image.name = (
                            f"photo-{number:04d}-{object_count:04d}-{material_index}-{node_index}"
                        )
            object_count += 1
            surface.include(obj)
            resources.extend(write_obj_chunks(obj, mesh_dir))
            if args.partitioned:
                bpy.ops.object.select_all(action="DESELECT")
                obj.select_set(True)
                tile_path = args.output / "tiles" / (obj.name + ".glb")
                tile_path.parent.mkdir(exist_ok=True)
                bpy.ops.export_scene.gltf(
                    filepath=str(tile_path),
                    export_format="GLB",
                    use_selection=True,
                    export_yup=True,
                    export_normals=False,
                )
                vertices = np.array([tuple(v.co) for v in obj.data.vertices])
                partitions.append(
                    {
                        "uri": tile_path.relative_to(args.output).as_posix(),
                        "bounds_enu_m": [
                            vertices.min(axis=0).tolist(),
                            vertices.max(axis=0).tolist(),
                        ],
                        "sha256": hashlib.sha256(tile_path.read_bytes()).hexdigest(),
                    }
                )
                bpy.data.objects.remove(obj, do_unlink=True)
            else:
                objects.append(obj)
        for obj in helpers:
            bpy.data.objects.remove(obj, do_unlink=True)
        if args.partitioned:
            bpy.data.orphans_purge(do_recursive=True)
        print(f"Converted {number + 1}/{len(manifest['tiles'])}", flush=True)
    samples = surface.samples()
    (args.output / "surface.json").write_text(
        json.dumps(
            {
                "schema_version": "dronedream.observed-surface.v1",
                "extent_enu_m": args.extent,
                "spacing_m": args.surface_grid,
                "sampling": "highest observed surface, not bare earth",
                "missing": None,
                "height_m": samples,
            },
            separators=(",", ":"),
        )
        + "\n"
    )
    (args.output / "world.sdf").write_text(
        world_document(resources, manifest["origin_wgs84"], args.name)
    )
    if not args.partitioned:
        bpy.ops.object.select_all(action="DESELECT")
        for obj in objects:
            obj.select_set(True)
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str(args.output / "scene.blend"))
        bpy.ops.export_scene.gltf(
            filepath=str(args.output / "scene.glb"),
            export_format="GLB",
            use_selection=True,
            export_yup=True,
            export_normals=False,
        )
    metrics = {
        "source": manifest,
        "extent_enu_m": args.extent,
        "vertices": surface.vertices,
        "source_manifest_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "source_glb_sha256": glb_hashes,
        "builder_sha256": builder_sha256,
        "triangles": surface.triangles,
        "mesh_chunks": len(resources),
        "partitioned": args.partitioned,
        "partitions": partitions,
        "requested_triangle_budget": args.triangle_budget,
        "simplification_ratio": interaction_ratio,
        "texture_encoding": "original embedded bytes; lossless PNG for unpacked images",
        "surface_min_m": surface.lowest,
        "surface_max_m": surface.highest,
        "surface_samples": sum(len(row) for row in samples),
        "surface_missing_samples": sum(v is None for row in samples for v in row),
        "surface_missing_interior_samples": sum(
            v is None for row in samples[1:-1] for v in row[1:-1]
        ),
        "conversion_seconds": time.monotonic() - started,
        "flight_qualified": False,
        "excluded_transparent_tiles": invisible_tiles,
        "resources": resources,
    }
    (args.output / "scene.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: v
                for k, v in metrics.items()
                if k not in {"source", "resources", "source_glb_sha256"}
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
