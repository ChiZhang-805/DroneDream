"""Build a local Gazebo map for the DroneDream asset importer from prepared imagery."""

import argparse
import hashlib
import json
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "Agent-Core" / "src"))

from campus_navigation import contracts
from dronedream_agent_core.asset_packages import (
    AssetFile,
    AssetIR,
    AssetSource,
    DDPkgManifest,
    SimulationTarget,
    inspect_ddpkg,
    package_content_sha256,
)
from dronedream_agent_core.assets import load_map_catalog
from dronedream_agent_core.contracts import MapAsset
from dronedream_agent_core.resources.sources import (
    _role,
    _runtime_extensions,
    _structured_summaries,
)

WORKSPACE = Path(__file__).resolve().parents[3]


def simulation_reference(world, latitude, longitude, elevation, magnetic_field):
    spherical = ET.SubElement(world, "spherical_coordinates")
    for key, value in (
        ("surface_model", "EARTH_WGS84"),
        ("world_frame_orientation", "ENU"),
        ("latitude_deg", latitude),
        ("longitude_deg", longitude),
        ("elevation", elevation),
        ("heading_deg", 0),
    ):
        ET.SubElement(spherical, key).text = str(value)
    # WMM-2025 for 2026.0 at the map origin, in east/north/up tesla.
    ET.SubElement(world, "magnetic_field").text = magnetic_field
    physics = ET.SubElement(world, "physics", name="real_time", type="ode")
    ET.SubElement(physics, "max_step_size").text = "0.004"
    ET.SubElement(physics, "real_time_update_rate").text = "250"


def haining(source, _staging):
    scene = ET.parse(source / "scene.sdf")
    world = scene.getroot().find("world")
    for child in list(world):
        if child.tag == "plugin" or child.get("name") == "reference_camera":
            world.remove(child)
    longitude, latitude = json.loads((source / "geometry.json").read_bytes())["origin_lon_lat"]
    simulation_reference(world, latitude, longitude, 0, "-3.65334e-6 3.34976e-5 -3.55095e-5")
    credits = (
        "Zhejiang University International Campus, Haining. Local study only. "
        "Campus imagery: Zhejiang University International Campus and its 720yun tour. "
        "Ground imagery: Esri World Imagery and its imagery providers. "
        "Footprints: OpenStreetMap contributors (ODbL). See geometry.json for coverage "
        "and sources. Dimensions and heights include estimates. No redistribution grant "
        "has been established for the combined photographic asset."
    )
    files = [source / name for name in ("surface.dae", "texture.jpg", "geometry.json")]
    return "ZJU Haining Campus", scene.getroot(), files, credits


def prepare_tum_geometry(source_obj, staging):
    "Preserve every UV and triangle. Supply normals for Gazebo and a metre-grid collision surface."
    with source_obj.open(encoding="ascii") as stream:
        positions, face_lines = [], []
        for line in stream:
            if line.startswith("v "):
                positions.append(line[2:])
            elif line.startswith("f "):
                face_lines.append(line[2:])
    vertices = np.fromstring(" ".join(positions), sep=" ", dtype=np.float64).reshape(-1, 3)
    refs = np.fromstring(" ".join(face_lines).replace("/", " "), sep=" ", dtype=np.int32).reshape(
        -1, 3, 2
    )
    faces = refs[:, :, 0] - 1
    normals = np.zeros_like(vertices)
    facet = np.cross(
        vertices[faces[:, 1]] - vertices[faces[:, 0]], vertices[faces[:, 2]] - vertices[faces[:, 0]]
    )
    for column in faces.T:
        np.add.at(normals, column, facet)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-15)
    # Keep the roof/wall and window-reveal creases visible in Gazebo. Averaging
    # normals across those corners rounds off the original photographic mesh.
    face_normals = facet / np.maximum(np.linalg.norm(facet, axis=1, keepdims=True), 1e-15)
    sharp = np.einsum("fci,fi->fc", normals[faces], face_normals) < np.cos(np.deg2rad(45))
    sharp_faces = np.flatnonzero(sharp.any(axis=1))
    normal_ids = refs[:, :, 0].copy()
    normal_ids[sharp_faces] = np.where(
        sharp[sharp_faces],
        len(normals) + np.arange(1, len(sharp_faces) + 1)[:, None],
        normal_ids[sharp_faces],
    )
    visual = staging / source_obj.name
    with (
        source_obj.open(encoding="ascii") as original,
        visual.open("w", encoding="ascii", newline="\n") as out,
    ):
        for line in original:
            if line.startswith("f "):
                break
            out.write(line)
        np.savetxt(out, normals, fmt="vn %.7g %.7g %.7g")
        np.savetxt(out, face_normals[sharp_faces], fmt="vn %.7g %.7g %.7g")
        indices = np.dstack((refs, normal_ids)).reshape(-1, 9)
        np.savetxt(out, indices, fmt="f %d/%d/%d %d/%d/%d %d/%d/%d")

    cells, mapping = np.unique(
        np.floor(vertices / 0.5).astype(np.int32), axis=0, return_inverse=True
    )
    mapping = mapping.ravel()
    centers = np.zeros((len(cells), 3))
    np.add.at(centers, mapping, vertices)
    centers /= np.bincount(mapping)[:, None]
    triangles = centers[mapping[faces]]
    facet = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(facet, axis=1)
    valid = lengths > 1e-8
    records = np.zeros(
        int(valid.sum()),
        dtype=[("normal", "<f4", 3), ("triangle", "<f4", (3, 3)), ("attribute", "<u2")],
    )
    records["normal"] = facet[valid] / lengths[valid, None]
    records["triangle"] = triangles[valid]
    collision = staging / "collision.stl"
    with collision.open("wb") as out:
        out.write(b"DroneDream TUM collision".ljust(80, b"\x00"))
        out.write(len(records).to_bytes(4, "little"))
        records.tofile(out)
    return visual, collision


def munich(source, staging):
    mesh = "TUM_Downtown_Photogrammetry_20241217_Mesh"
    visual, collision = prepare_tum_geometry(source / (mesh + ".obj"), staging)
    world = ET.fromstring(

            '<sdf version="1.9"><world name="tum_downtown">\n      <scene><ambient>0.75 0.75 '
            "0.75 1</ambient><background>0.66 0.78 0.88 1</background></scene>\n      <light "
            'name="sun" type="directional"><direction>0.25 0.25 '
            "-1</direction><intensity>2.2</intensity>\n        <diffuse>0.45 0.45 0.45 "
            "1</diffuse><cast_shadows>false</cast_shadows></light>\n      <model "
            'name="campus"><static>true</static><link name="surface">\n        <visual '
            'name="photogrammetry"><geometry><mesh><uri>'
            f"{mesh}"
            ".obj</uri></mesh></geometry>\n        <cast_shadows>false</cast_shadows></visual>\n "
            '       <collision name="surface"><geometry><mesh><uri>collision.stl</uri></mesh></'
            "geometry></collision>\n      </link></model></world></sdf>"

    )
    metadata = json.loads((source / "source.json").read_text(encoding="utf-8"))["definition"]
    # The survey mesh origin is (690956, 5336042, 604) in UTM zone 32N.
    simulation_reference(
        world.find("world"), 48.1489369663, 11.5673776910, 604, "1.56728e-6 2.10082e-5 -4.39994e-5"
    )
    credits = (
        metadata["attribution"] + "\nhttps://doi.org/10.5281/zenodo.15282970\n"
        "CC BY 4.0: https://creativecommons.org/licenses/by/4.0/\n"
        "Original textured triangles and coordinates preserved. Crease-aware shading normals and a "
        "collision mesh clustered on a 0.5 m grid added for Gazebo. "
        "Local axes are metres relative to the original mesh offset in UTM zone 32N."
    )
    files = [
        visual,
        collision,
        *(source / (mesh + extension) for extension in (".mtl", ".jpg", "_offset.xyz")),
    ]
    return "TUM Downtown Campus", world, files, credits


def uiuc(source, staging, imagery):
    """Project the co-registered aerial photo on a metre-grid measured surface."""
    metadata = json.loads((source / "source.json").read_bytes())
    photo = json.loads(imagery.with_suffix(".json").read_bytes())
    extent = photo["extent"]
    if extent["spatialReference"]["latestWkid"] != 6455:
        raise ValueError(
            "The orthophoto must use the LiDAR horizontal coordinate system, EPSG:6455"
        )
    e, n, h = metadata["origin_source_units"]
    metres = metadata["source_unit_to_metre"][0]
    left, bottom, right, top = [
        (extent[k] - v) * metres for k, v in (("xmin", e), ("ymin", n), ("xmax", e), ("ymax", n))
    ]
    spacing = 1.0
    cols, rows = int((right - left) / spacing), int((top - bottom) / spacing)
    path = source / metadata["points"]["uri"]
    dtype = np.dtype(
        [
            ("x", "<f4"),
            ("y", "<f4"),
            ("z", "<f4"),
            ("intensity", "<u2"),
            ("classification", "u1"),
            ("return_number", "u1"),
        ]
    )
    with path.open("rb") as stream:
        header = stream.read(2048).split(b"end_header\n", 1)[0] + b"end_header\n"
    if (
        b"property uchar return_number\nend_header" not in header
        or path.stat().st_size != len(header) + metadata["point_count"] * dtype.itemsize
    ):
        raise ValueError("Unexpected layout in the local LiDAR export")
    with imagery.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != photo["sha256"]:
            raise ValueError("The ortho image differs from its acquisition receipt")
    points = np.memmap(path, mode="r", dtype=dtype, offset=len(header))
    first = points[points["return_number"] == 1]
    ix = np.floor((first["x"] - left) / spacing).astype(int)
    iy = np.floor((first["y"] - bottom) / spacing).astype(int)
    valid = (ix >= 0) & (iy >= 0) & (ix < cols) & (iy < rows)
    # A median of first returns keeps a single outlying return from setting a roof height.
    cells = iy[valid] * cols + ix[valid]
    z = first["z"][valid]
    order = np.lexsort((z, cells))
    ids, starts, counts = np.unique(cells[order], return_index=True, return_counts=True)
    heights = np.full(rows * cols, np.nan)
    heights[ids] = (z[order[starts + counts // 2]] + z[order[starts + (counts - 1) // 2]]) / 2
    facade_source = WORKSPACE / "Caches/maps/photos/uiuc-engineering/facades"
    facade_name = "Champaign-Urbana area IMG 1135.jpg"
    photo_credit = json.loads((facade_source / "sources.json").read_bytes())[facade_name]
    raw = (facade_source / facade_name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != photo_credit["sha256"]:
        raise ValueError("Grainger facade photograph differs from the acquisition record")
    grid_heights = heights.reshape(rows, cols)
    texture, aerial_scale, wall_uv = grainger_atlas(staging, imagery, facade_source / facade_name)
    wall = grainger_elevation(grid_heights, left, bottom, spacing)
    mesh, mat, n_faces = write_measured_surface(
        staging,
        texture,
        grid_heights,
        (left, bottom, right, top),
        spacing,
        aerial_scale=aerial_scale,
        wall=(wall, wall_uv),
    )
    origin = metadata["origin_geographic"]
    sdf = surface_world(
        "uiuc_engineering",
        origin["latitude"],
        origin["longitude"],
        h * metres,
        "-1.24680e-6 2.01461e-5 -4.78398e-5",
    )
    survey = staging / "survey.json"
    survey.write_text(
        json.dumps(
            dict(
                lidar=metadata["source"]["sha256"],
                orthophoto=photo,
                cell_m=spacing,
                observed_cells=len(ids),
                grid_cells=rows * cols,
                triangles=n_faces,
                west_bay=dict(photo_sha256=photo_credit["sha256"], corners_m=wall.tolist()),
                origin=origin,
                vertical_datum=metadata["vertical_datum"],
            ),
            indent=2,
        )
    )
    return (
        "UIUC Engineering Campus",
        sdf,
        [mesh, mat, texture, survey],
        (
            "Champaign-Urbana 2019 LiDAR, Illinois State Geological Survey and USGS. "
            + photo["attribution"]
            + " Terrain and roofs use the median first return in each measured cell. "
            "The photograph of the Grainger Library's southwest wing is by Dori (2003), CC BY 2.0, "
            + photo_credit["source"]
            + ", "
            + photo_credit["license_url"]
            + (
                ". Only the identifiable south-facing front of the west wing uses the "
                "registered part of that image. The other walls use aerial texture; the "
                "survey does not document interiors."
            )
        ),
    )


def survey_triangles(grid, heights):
    """Retain measured roof edges and the valid triangle in a three-sample cell."""
    bl, br, tl, tr = (
        a.ravel() for a in (grid[:-1, :-1], grid[:-1, 1:], grid[1:, :-1], grid[1:, 1:])
    )
    zbl, zbr, ztl, ztr = (
        a.ravel() for a in (heights[:-1, :-1], heights[:-1, 1:], heights[1:, :-1], heights[1:, 1:])
    )
    primary = (bl != 0) & (tr != 0)
    alternate = (br != 0) & (tl != 0)
    main = primary & (~alternate | (np.abs(zbl - ztr) <= np.abs(zbr - ztl)))
    other = alternate & ~main
    faces = []
    for select, a, b, c in (
        (main, bl, br, tr),
        (main, bl, tr, tl),
        (other, bl, br, tl),
        (other, br, tr, tl),
    ):
        valid = select & (a != 0) & (b != 0) & (c != 0)
        faces.append(np.column_stack((a[valid], b[valid], c[valid])))
    return np.concatenate(faces)


def grainger_elevation(heights, left, bottom, spacing):
    """Register the observed west bay to independent ground-to-eave transitions in the survey."""
    x = left + (np.arange(heights.shape[1]) + 0.5) * spacing
    y = bottom + (np.arange(heights.shape[0]) + 0.5) * spacing
    west, east = -39.3, -14.5
    rows = np.flatnonzero((y >= 247) & (y <= 255))
    columns = np.flatnonzero((x > west + 1) & (x < east - 1))
    sample = heights[np.ix_(rows, columns)]
    rises, bays = np.where(np.diff(sample, axis=0) > 10)
    if len(np.unique(bays)) < 4:
        raise ValueError("Too few measured facade edges to register the Grainger photograph")
    ground = np.median(sample[rises, bays])
    eave = np.median(sample[rises + 1, bays])
    # Use the outside sample at the base of the one-cell DSM slope. The aerial
    # measurement cannot resolve recesses, so the photographed bay stays planar.
    boundary = np.polyfit(x[columns[bays]], y[rows[rises]], 1)
    y_west, y_east = np.polyval(boundary, [west, east])
    return np.array(
        [[west, y_west, ground], [east, y_east, ground], [east, y_east, eave], [west, y_west, eave]]
    )


def grainger_atlas(staging, imagery, facade):
    from PIL import Image

    with Image.open(imagery) as aerial, Image.open(facade) as photo:
        # Pad the actual southwest bay crop on every side to avoid mipmap seams.
        window = (66, 463, 485, 710)
        patch = photo.crop(window).convert("RGB")
        width, height = aerial.size
        atlas = Image.new("RGB", (width + patch.width, height))
        atlas.paste(aerial, (0, 0))
        atlas.paste(patch, (width, 0))
        texture = staging / "surface-atlas.jpg"
        atlas.save(texture, quality=97, subsampling=0)
        corners = np.array([[74, 700], [476, 699], [475, 473], [77, 472]], dtype=float)
        corners[:, 0] = (width + corners[:, 0] - window[0]) / atlas.width
        corners[:, 1] = 1 - (corners[:, 1] - window[1]) / atlas.height
        return texture, width / atlas.width, corners


def write_measured_surface(staging, imagery, heights, bounds, spacing, aerial_scale=1.0, wall=None):
    left, bottom, right, top = bounds
    rows, cols = heights.shape
    heights = heights.ravel()
    ids = np.flatnonzero(np.isfinite(heights))
    x = left + (ids % cols + 0.5) * spacing
    y = bottom + (ids // cols + 0.5) * spacing
    indices = np.zeros(rows * cols, dtype=int)
    indices[ids] = np.arange(1, len(ids) + 1)
    grid = indices.reshape(rows, cols)
    faces = survey_triangles(grid, heights.reshape(rows, cols))
    vertices = np.column_stack((x, y, heights[ids]))
    normals = np.zeros_like(vertices)
    corners = vertices[faces - 1]
    facet = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    for column in faces.T:
        np.add.at(normals, column - 1, facet)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-15)
    uv = np.column_stack(
        (aerial_scale * (x - left) / (right - left), (y - bottom) / (top - bottom))
    )
    if wall is not None:
        wall_points, wall_uv = wall
        normal = np.cross(wall_points[1] - wall_points[0], wall_points[2] - wall_points[0])
        faces = np.vstack((faces, len(vertices) + np.array([[1, 2, 3], [1, 3, 4]])))
        vertices = np.vstack((vertices, wall_points))
        uv = np.vstack((uv, wall_uv))
        normals = np.vstack((normals, np.tile(normal / np.linalg.norm(normal), (4, 1))))
    mesh = staging / "surface.obj"
    with mesh.open("w", encoding="ascii", newline="\n") as out:
        out.write("mtllib surface.mtl\n")
        np.savetxt(out, vertices, fmt="v %.4f %.4f %.4f")
        np.savetxt(out, uv, fmt="vt %.7f %.7f")
        np.savetxt(out, normals, fmt="vn %.6f %.6f %.6f")
        fmt = "f %d/%d/%d %d/%d/%d %d/%d/%d"
        out.write("usemtl campus\n")
        np.savetxt(out, np.repeat(faces, 3, axis=1), fmt=fmt)
    mat = staging / "surface.mtl"
    mat.write_text(f"newmtl campus\nKa 1 1 1\nKd 1 1 1\nmap_Kd {imagery.name}\n", encoding="ascii")
    return mesh, mat, len(faces)


def surface_world(name, latitude, longitude, elevation, field):
    sdf = ET.fromstring(

            '<sdf version="1.9"><world name="'
            f"{name}"
            '">\n      <scene><ambient>0.8 0.8 0.8 1</ambient><background>0.66 0.78 0.88 '
            '1</background></scene>\n      <light name="sun" type="directional"><direction>0.25 '
            "0.25 -1</direction><diffuse>0.4 0.4 0.4 1</diffuse></light>\n      <model "
            'name="campus"><static>true</static><link name="survey">\n      <visual '
            'name="orthophoto"><geometry><mesh><uri>surface.obj</uri></mesh></geometry></visual'
            '>\n      <collision name="surface"><geometry><mesh><uri>surface.obj</uri></mesh></g'
            "eometry></collision>\n      </link></model></world></sdf>"

    )
    simulation_reference(sdf.find("world"), latitude, longitude, elevation, field)
    return sdf


def restore_delft_roofs(heights, building_data, west, south, spacing):
    """Fill missing DSM cells inside surveyed LoD2.2 roof polygons in the same RD/NAP frame."""
    from shapely import Polygon, intersects_xy

    original = heights.copy()
    for page in building_data["pages"]:
        data = page["response"]
        header = data["metadata"]
        if not header["metadata"]["referenceSystem"].endswith("/7415"):
            raise ValueError("Delft buildings must use RD New and NAP heights")
        transform = header["transform"]
        for feature in data["features"]:
            vertices = np.asarray(feature["vertices"]) * transform["scale"] + transform["translate"]
            for obj in feature["CityObjects"].values():
                for solid in obj.get("geometry", []):
                    if solid["type"] != "Solid" or solid["lod"] != "2.2":
                        continue
                    semantics = solid["semantics"]
                    for shell, labels in zip(solid["boundaries"], semantics["values"], strict=True):
                        for rings, label in zip(shell, labels, strict=True):
                            if (
                                label is None
                                or semantics["surfaces"][label]["type"] != "RoofSurface"
                            ):
                                continue
                            outer = vertices[rings[0]]
                            polygon = Polygon(
                                outer[:, :2], [vertices[ring, :2] for ring in rings[1:]]
                            )
                            if not polygon.is_valid or polygon.area < spacing**2:
                                continue
                            x0, y0, x1, y1 = polygon.bounds
                            cols = np.arange(
                                max(0, int(np.floor((x0 - west) / spacing))),
                                min(heights.shape[1], int(np.ceil((x1 - west) / spacing))),
                            )
                            rows = np.arange(
                                max(0, int(np.floor((y0 - south) / spacing))),
                                min(heights.shape[0], int(np.ceil((y1 - south) / spacing))),
                            )
                            col, row = np.meshgrid(cols, rows)
                            x, y = west + (col + 0.5) * spacing, south + (row + 0.5) * spacing
                            inside = intersects_xy(polygon, x, y)
                            col, row = col[inside], row[inside]
                            center = outer.mean(axis=0)
                            slopes, _, rank, _ = np.linalg.lstsq(
                                outer[:, :2] - center[:2], outer[:, 2] - center[2], rcond=None
                            )
                            if rank != 2:
                                continue
                            z = (
                                (x[inside] - center[0]) * slopes[0]
                                + (y[inside] - center[1]) * slopes[1]
                                + center[2]
                            )
                            old = original[row, col]
                            known = np.isfinite(old)
                            # Require agreement with measurements on this same roof plane.
                            if known.sum() < 3 or np.median(np.abs(old[known] - z[known])) > 1.5:
                                continue
                            missing = ~known
                            heights[row[missing], col[missing]] = np.fmax(
                                heights[row[missing], col[missing]], z[missing]
                            )
    return int(np.count_nonzero(np.isfinite(heights) & ~np.isfinite(original)))


def delft(source, staging):
    from PIL import Image

    survey = source / "survey.json"
    record = json.loads(survey.read_bytes())
    west, south, east, north = record["bbox_rd_m"]
    imagery = source / "pdok-rgb.jpg"
    surface = source / "ahn-dsm.tif"
    for path, key in ((imagery, "photo_sha256"), (surface, "surface_sha256")):
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != record["sources"][key]:
                raise ValueError(f"Survey input changed: {path}")
    with Image.open(surface) as raster:
        heights = np.flipud(np.asarray(raster, dtype=np.float32)).copy()
        scale = raster.tag_v2[33550]
        tie = raster.tag_v2[33922]
        if not np.allclose(scale[:2], (0.5, 0.5)) or not np.allclose(
            tie[3:5], (west, north), atol=0.01, rtol=0
        ):
            raise ValueError("AHN georeferencing does not match the orthophoto")
        nodata = raster.tag_v2.get(42113)
        if nodata is not None:
            heights[heights == np.float32(str(nodata).strip("\x00"))] = np.nan
        heights[np.abs(heights) > 1000] = np.nan
    width, depth = east - west, north - south
    if heights.shape != (round(depth / 0.5), round(width / 0.5)):
        raise ValueError("AHN dimensions differ from the requested extent")
    roof_data = json.loads((source / "buildings.city.json").read_bytes())
    restored = restore_delft_roofs(heights, roof_data, west, south, 0.5)
    print(f"Delft: filled {restored} missing half-metre roof samples from 3DBAG", flush=True)
    mesh, material, _ = write_measured_surface(
        staging, imagery, heights, (-width / 2, -depth / 2, width / 2, depth / 2), 0.5
    )
    longitude, latitude = record["origin_lon_lat"]
    sdf = surface_world(
        "delft_aula_library",
        latitude,
        longitude,
        0,
        " ".join(str(v) for v in record["magnetic_enu_t"]),
    )
    credits = (
        record["attribution"]
        + " Survey surface and top-down texture. Roof gaps at the Aula and Library "
        "supplemented with © 3DBAG by tudelft3d and 3DGI, CC BY 4.0 (https://3dbag.nl/). "
        "The separate research Gaussian model is not used by this mesh."
    )
    return "TU Delft Aula and Library", sdf, [mesh, material, imagery, survey], credits


def write_map(key, name, scene, files, credits, folder, *, world_bytes=None):
    """Write the current package directly, keeping simulator-relative URI paths intact."""
    scene_file = folder / "world.sdf"
    scene_file.write_bytes(
        world_bytes if world_bytes is not None else ET.tostring(scene, encoding="utf-8")
    )
    license_file = folder / "ATTRIBUTION.txt"
    license_file.write_text(credits, encoding="utf-8", newline="")
    prefix = "normalized/map/gazebo/"
    entrypoint = prefix + scene_file.name
    package = folder / "map.ddpkg"
    asset_id = "dronedream." + key
    indexed = []
    with zipfile.ZipFile(package, "x", compression=zipfile.ZIP_DEFLATED) as archive:

        def store(path, payload):
            info = zipfile.ZipInfo(path)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, payload)

        for item in sorted([scene_file, license_file, *files], key=lambda p: p.name):
            path = prefix + item.name
            payload = item.read_bytes()
            store(path, payload)
            indexed.append(
                AssetFile(
                    path=path,
                    sha256=hashlib.sha256(payload).hexdigest(),
                    size_bytes=len(payload),
                    role="license" if item == license_file else _role(path),
                    media_type="application/xml"
                    if item == scene_file
                    else "application/json"
                    if item.suffix == ".json"
                    else "application/octet-stream",
                )
            )
        target = SimulationTarget(
            target_id="gazebo-harmonic",
            simulator="gazebo-harmonic",
            simulator_version="runtime-detected",
            entrypoint=entrypoint,
        )
        xml = scene_file.read_bytes()
        geometry, physics, _, sensors, semantics, interfaces, readiness = _structured_summaries(
            [(entrypoint, xml)], indexed, kind="map", targets=[target], capabilities=["gazebo"]
        )
        graph = MapAsset.model_validate_json((folder / "navigation-graph.json").read_bytes())
        catalog = load_map_catalog(folder / "semantic.json", qualified_graph=graph)
        semantics = semantics.model_copy(
            update=dict(
                named_place_count=len(catalog.entities) + len(catalog.planar_landmarks),
                navigation_graph_path=prefix + "navigation-graph.json",
                traversability_path=prefix + "traversability.json",
            )
        )
        ir = AssetIR(
            asset_id=asset_id,
            name=name,
            version="0.1.0",
            kind="map",
            source=AssetSource(
                adapter_id="dronedream.first-party-map",
                adapter_version="1.0.0",
                application="DroneDream",
                source_format="dronedream-native",
                source_sha256=package_content_sha256(indexed),
            ),
            coordinate_frame="map_enu",
            files=indexed,
            simulation_targets=[target],
            runtime_extensions=_runtime_extensions(xml, entrypoint),
            geometry=geometry,
            physics=physics,
            sensors=sensors,
            semantics=semantics,
            interfaces=interfaces,
            readiness=readiness,
            capabilities=["gazebo", "semantic-map"],
            license_expression="CC-BY-4.0 AND ODbL-1.0" if key == "tum-downtown" else "NOASSERTION",
        )
        data = ir.model_dump_json().encode()
        ir_file = AssetFile(
            path="normalized/asset-ir.json",
            role="asset_ir",
            media_type="application/json",
            sha256=hashlib.sha256(data).hexdigest(),
            size_bytes=len(data),
        )
        store(ir_file.path, data)
        members = [*indexed, ir_file]
        manifest = DDPkgManifest(
            package_id=asset_id + ".0.1.0",
            asset_id=asset_id,
            asset_kind="map",
            content_sha256=package_content_sha256(members),
            files=members,
            created_at=datetime.now(timezone.utc),
        )
        store("manifest.json", manifest.model_dump_json().encode())
    return package


def package_photo_texture(source, destination, surveyed_scene):
    """Package a photographed Munich facade with the navigation data of its unchanged survey."""
    scene = source / "scene"
    world_bytes = (scene / "world.sdf").read_bytes()
    world = ET.fromstring(world_bytes)
    survey = ET.parse(surveyed_scene / "world.sdf")
    collision = world.findtext(".//collision/geometry/mesh/uri")
    visual = world.findtext(".//visual/geometry/mesh/uri")

    def file_hash(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    if (
        collision != survey.findtext(".//collision/geometry/mesh/uri")
        or file_hash(scene / collision) != file_hash(surveyed_scene / collision)
        or ET.tostring(world.find("world/spherical_coordinates")).strip()
        != ET.tostring(survey.find("world/spherical_coordinates")).strip()
    ):
        raise ValueError(
            "The photographed facade must share the original collision mesh and survey origin"
        )
    credits = (scene / "ATTRIBUTION.txt").read_text(encoding="utf-8")
    credits += "\nFacade textures reprojected from calibrated TUM photographs."
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        folder = Path(temporary)
        material = (scene / visual).with_suffix(".mtl")
        textures = [
            scene / line.split(maxsplit=1)[1]
            for line in material.read_text().splitlines()
            if line.startswith("map_Kd ")
        ]
        files = [
            scene / visual,
            material,
            *dict.fromkeys(textures),
            scene / collision,
            *surveyed_scene.glob("*_offset.xyz"),
        ]
        for name in ("semantic.json", "traversability.json", "navigation-graph.json"):
            path = folder / name
            path.write_bytes((surveyed_scene / name).read_bytes())
            files.append(path)
        packed = write_map(
            "tum-downtown",
            "TUM Downtown Campus",
            world,
            files,
            credits,
            folder,
            world_bytes=world_bytes,
        )
        inspect_ddpkg(packed)
        packed.replace(destination)
    print("Packaged photographed TUM Downtown Campus", destination, flush=True)


def build(key, source, destination, imagery=None, streets=None):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        folder = Path(temporary)
        if key == "uiuc-engineering":
            if imagery is None:
                raise ValueError(
                    "UIUC requires a georeferenced orthophoto and its JSON acquisition receipt"
                )
            name, scene, files, credits = uiuc(
                source.resolve(), folder.resolve(), imagery.resolve()
            )
        else:
            builder = {"haining": haining, "tum-downtown": munich, "delft-aula-library": delft}[key]
            name, scene, files, credits = builder(source.resolve(), folder.resolve())
        # Photogrammetry already includes the light present in the source photos.
        # Give shaded facades neutral fill; keep one directional light for relief.
        scene.find("world/scene/ambient").text = "1 1 1 1"
        scene.find("world/light/diffuse").text = "0.95 0.93 0.90 1"
        mesh_name = scene.findtext(".//collision/geometry/mesh/uri")
        mesh = next(path for path in files if path.name == mesh_name)
        osm = (
            streets
            or WORKSPACE
            / "Caches/maps/campus"
            / ("uiuc" if key == "uiuc-engineering" else key)
            / "campus-streets.osm"
        )
        semantic, graph = contracts(key, name, source, mesh, osm)
        for filename, obj in (
            ("semantic.json", semantic),
            ("traversability.json", semantic["traversability"]),
            ("navigation-graph.json", graph),
        ):
            target = folder / filename
            target.write_text(
                json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
            )
            files.append(target)
        credits += "\nLandmark locations and names © OpenStreetMap contributors, ODbL 1.0. https://www.openstreetmap.org/copyright"
        package = write_map(key, name, scene, files, credits, folder)
        asset = inspect_ddpkg(package).asset_ir
        if asset.name != name or asset.kind != "map" or not asset.simulation_targets:
            raise ValueError(f"Unexpected package contents for {name}")
        package.replace(destination)
    print(name, destination, destination.stat().st_size, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scene", choices=("haining", "tum-downtown", "uiuc-engineering", "delft-aula-library")
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--imagery", type=Path)
    parser.add_argument("--streets", type=Path, help="OSM XML extract covering the campus")
    parser.add_argument(
        "--surveyed-scene",
        type=Path,
        help=(
            "Reuse the Munich navigation and collision survey when packaging calibrated "
            "facade textures"
        ),
    )
    args = parser.parse_args()
    if args.surveyed_scene:
        if args.scene != "tum-downtown":
            parser.error("--surveyed-scene supports the photographed Munich campus")
        package_photo_texture(args.source, args.destination, args.surveyed_scene)
    else:
        build(args.scene, args.source, args.destination, args.imagery, args.streets)
