"""Create a metric Gazebo world from aligned ETH3D laser sweeps and calibrated photographs."""

import argparse
import ctypes
import hashlib
import importlib.util
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import cv2
import numpy as np
import pymeshlab
from scipy.spatial import cKDTree


def scan_positions(path):
    with path.open("rb") as f:
        header = []
        while (line := f.readline()) != b"end_header\n":
            if not line:
                raise ValueError("Incomplete scan PLY")
            header.append(line.strip())
        n = int(next(row for row in header if row.startswith(b"element vertex ")).split()[-1])
        begin = header.index(next(row for row in header if row.startswith(b"element vertex "))) + 1
        if header[begin : begin + 3] != [
            b"property float " + axis for axis in (b"x", b"y", b"z")
        ] or not header[begin + 3].startswith(b"element "):
            raise ValueError("Unexpected survey PLY schema")
        return np.memmap(path, dtype="<f4", mode="r", offset=f.tell(), shape=(n, 3))


def geometry(scan_dir, bounds, spacing):
    blocks, scanners = [], []
    raw_count = 0
    rng = np.random.default_rng(47)
    for record in ET.parse(scan_dir / "scan_alignment.mlp").findall(".//MLMesh"):
        transform = np.fromstring(record.findtext("MLMatrix44"), sep=" ").reshape(4, 4)
        cloud = scan_positions(scan_dir / record.get("filename"))
        raw_count += len(cloud)
        # Stratified thinning before fusion; distribute selections across scan lines.
        samples = np.arange(0, len(cloud) - 4, 4) + rng.integers(
            0, 4, size=len(range(0, len(cloud) - 4, 4))
        )
        pts = cloud[samples] @ transform[:3, :3].T + transform[:3, 3]
        pts = pts[((pts >= bounds[0]) & (pts <= bounds[1])).all(axis=1)]
        blocks.append(pts.astype("f4"))
        scanners.append(np.tile(transform[:3, 3], (len(pts), 1)).astype("f4"))
    pts = np.concatenate(blocks)
    camera = np.concatenate(scanners)
    keys = np.floor((pts - bounds[0]) / spacing).astype("i4")
    codes = np.ravel_multi_index(keys.T, keys.max(axis=0) + 1)
    _, first, labels, counts = np.unique(
        codes, return_index=True, return_inverse=True, return_counts=True
    )
    samples = np.column_stack([np.bincount(labels, weights=pts[:, j]) / counts for j in range(3)])
    directions = camera[first] - samples
    del pts, camera, blocks, scanners
    tree = cKDTree(samples)
    normals = np.zeros_like(samples)
    for i in range(0, len(samples), 24000):
        section = slice(i, i + 24000)
        neighbors = samples[tree.query(samples[section], k=16, workers=4)[1]]
        local = neighbors - neighbors.mean(axis=1, keepdims=True)
        _, vectors = np.linalg.eigh(np.swapaxes(local, 1, 2) @ local)
        n = vectors[:, :, 0]
        normals[section] = n * np.where(np.sum(n * directions[section], axis=1) < 0, -1, 1)[:, None]
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(vertex_matrix=samples, v_normals_matrix=normals))
    ms.generate_surface_reconstruction_screened_poisson(depth=10, threads=4)
    mesh = ms.current_mesh()
    v = mesh.vertex_matrix().astype("f4")
    faces = mesh.face_matrix().astype("i4")
    distances = tree.query(v, workers=4)[0]
    supported = distances[faces].max(axis=1) < 2.5 * spacing
    faces = faces[supported]
    return (
        v,
        faces,
        dict(
            raw_scan_points=raw_count,
            fused_points=len(samples),
            fusion_spacing_m=spacing,
            supported_faces=len(faces),
            all_poisson_faces=len(supported),
        ),
    )


def texture(v, faces, views, lib, project, rasterize):
    centroids = v[faces].mean(axis=1)
    tri = v[faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(1e-9, np.linalg.norm(n, axis=1)[:, None])
    best = np.zeros(len(faces), "f4")
    winner = np.full(len(faces), -1, "i4")
    for i, view in enumerate(views):
        width, height = view["size"]
        p = project(v, view, 4)
        ds, _, _ = rasterize(lib, p, faces, (width // 4, height // 4))
        center = project(centroids, view, 4)
        x, y = np.rint(center[:, :2]).astype("i4").T
        inside = (
            (p[faces, 0] > 1)
            & (p[faces, 0] < ds.shape[1] - 2)
            & (p[faces, 1] > 1)
            & (p[faces, 1] < ds.shape[0] - 2)
            & (p[faces, 2] > 0.1)
        ).all(axis=1)
        depth = ds[np.clip(y, 0, ds.shape[0] - 1), np.clip(x, 0, ds.shape[1] - 1)]
        camera = np.linalg.inv(view["w2c"])[:3, 3]
        ray = camera - centroids
        length = np.maximum(0.05, np.linalg.norm(ray, axis=1))
        cosine = np.sum(n * ray, axis=1) / length
        score = np.maximum(0, cosine) ** 2 * view["K"][0][0] / length
        good = (
            inside & (np.abs(depth - center[:, 2]) < 0.08 + 0.002 * center[:, 2]) & (score > best)
        )
        best[good], winner[good] = score[good], i
    return winner


def cluster_surface(vertices, faces, cell):
    # Spatial clustering keeps the visual surface inexpensive to load in Ogre.
    lower = vertices.min(axis=0)
    grid = np.floor((vertices - lower) / cell).astype(np.int32)
    keys = np.ravel_multi_index(grid.T, grid.max(axis=0) + 1)
    _, labels, counts = np.unique(keys, return_inverse=True, return_counts=True)
    points = np.column_stack(
        [np.bincount(labels, weights=vertices[:, axis]) / counts for axis in range(3)]
    )
    triangles = labels[faces]
    triangles = triangles[
        (triangles[:, 0] != triangles[:, 1])
        & (triangles[:, 1] != triangles[:, 2])
        & (triangles[:, 0] != triangles[:, 2])
    ]
    _, first = np.unique(np.sort(triangles, axis=1), axis=0, return_index=True)
    return points.astype("f4"), triangles[np.sort(first)].astype("i4")


def export(output, data, v, f, labels, views, project):
    output.mkdir(exist_ok=True, parents=True)
    kept = f[labels >= 0]
    with (output / "facade.obj").open("w") as obj, (output / "facade.mtl").open("w") as mtl:
        obj.write("mtllib facade.mtl\n")
        np.savetxt(obj, v, fmt="v %.6f %.6f %.6f")
        normal = np.zeros_like(v)
        cross = np.cross(v[kept[:, 1]] - v[kept[:, 0]], v[kept[:, 2]] - v[kept[:, 0]])
        for col in kept.T:
            np.add.at(normal, col, cross)
        normal /= np.maximum(np.linalg.norm(normal, axis=1)[:, None], 1e-9)
        np.savetxt(obj, normal, fmt="vn %.7f %.7f %.7f")
        offset = 0
        for i, view in enumerate(views):
            chosen = f[labels == i]
            if len(chosen) == 0:
                continue
            ids, inv = np.unique(chosen.ravel(), return_inverse=True)
            uv = (project(v[ids], view, 1)[:, :2] + 0.5) / np.array(view["size"], "f4")
            uv[:, 1] = 1 - uv[:, 1]
            np.savetxt(obj, uv, fmt="vt %.8f %.8f")
            obj.write(f"o surface{i}\nusemtl photo{i}\n")
            pairs = np.stack([chosen + 1, inv.reshape(-1, 3) + offset + 1, chosen + 1], axis=2)
            np.savetxt(obj, pairs.reshape(-1, 9), fmt="f %d/%d/%d %d/%d/%d %d/%d/%d")
            offset += len(ids)
            name = f"photo-{i}.jpg"
            # Limit decoded Ogre texture memory; full-size training images stay on disk.
            image = cv2.imread(str(data / "images" / view["name"]))
            size = np.rint(np.array(view["size"]) * min(1, 2560 / max(view["size"]))).astype(int)
            cv2.imwrite(
                str(output / name),
                cv2.resize(image, tuple(size), interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 96],
            )
            mtl.write(f"newmtl photo{i}\nKa 1 1 1\nKd 1 1 1\nillum 0\nmap_Kd {name}\n")
    collision = pymeshlab.MeshSet()
    collision.add_mesh(pymeshlab.Mesh(vertex_matrix=v.astype("f8"), face_matrix=f))
    collision.meshing_decimation_quadric_edge_collapse(
        targetfacenum=min(120000, len(f)), preserveboundary=True
    )
    collision.save_current_mesh(str(output / "collision.stl"), binary=True)
    (output / "world.sdf").write_text(

            '<sdf version="1.9"><world name="eth3d_facade">\n  <scene><ambient>1 1 1 '
            "1</ambient><background>0.72 0.80 0.88 1</background></scene>\n  <light "
            'type="directional" name="sun"><direction>0.2 0.3 '
            "-1</direction><cast_shadows>false</cast_shadows></light>\n  <model "
            'name="facade"><static>true</static><link name="survey">\n    <visual '
            'name="photos"><geometry><mesh><uri>facade.obj</uri></mesh></geometry></visual>\n   '
            ' <collision name="measured"><geometry><mesh><uri>collision.stl</uri></mesh></geome'
            "try></collision>\n  </link></model></world></sdf>"

    )
    (output / "ATTRIBUTION.txt").write_text(
        (
            "ETH3D high-resolution multi-view stereo dataset, facade. Schöps et al., CVPR "
            "2017.\nhttps://www.eth3d.net/datasets\nCC BY-NC-SA 4.0. "
            "https://creativecommons.org/licenses/by-nc-sa/4.0/\nLocal derivative: aligned, "
            "fused, meshed, projected photographs.\n"
        ),
        encoding="utf-8",
    )
    return collision.current_mesh().face_number()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("scan", "data", "raster", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument(
        "--display-cell",
        type=float,
        default=0.105,
        help="Display mesh clustering in metres; zero retains the full surveyed surface",
    )
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location(
        "photo_projection", Path(__file__).with_name("retexture-survey.py")
    )
    projection = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(projection)
    with np.load(args.data / "seeds.npz") as seed:
        bounds = np.percentile(seed["positions"], [1, 99], axis=0) + np.array([[-0.5], [0.5]])
    v, f, report = geometry(args.scan, bounds, 0.045)
    print(f"Laser fusion produced {len(f)} supported faces", flush=True)
    if args.display_cell > 0:
        v, f = cluster_surface(v, f, args.display_cell)
    report["display_cell_m"] = args.display_cell
    report["display_faces"] = len(f)
    views = [
        v for v in json.loads((args.data / "views.json").read_bytes()) if v["split"] == "train"
    ][::4]
    lib = ctypes.CDLL(str(args.raster.resolve()))
    labels = texture(v, f, views, lib, projection.project, projection.rasterize)
    collision_count = export(args.output, args.data, v, f, labels, views, projection.project)
    report.update(
        textured_faces=int((labels >= 0).sum()),
        collision_faces=collision_count,
        camera_textures=[v["name"] for v in views],
        extent_m=(v[f].max(axis=(0, 1)) - v[f].min(axis=(0, 1))).tolist(),
        coordinate_system="ETH3D aligned survey metres",
        photo_source_sha256=hashlib.sha256((args.data / "source.json").read_bytes()).hexdigest(),
        flight_qualified=False,
    )
    (args.output / "geometry.json").write_text(json.dumps(report, indent=2))
    print(report, flush=True)
