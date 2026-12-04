"""Compare visibility-tested calibrated photo textures with a survey's original UV atlas."""

import argparse
import ctypes
import json
import shutil
from pathlib import Path

import cv2
import numpy as np


def read_obj(path):
    positions, uv, faces = [], [], []
    with path.open("rb") as stream:
        for line in stream:
            if line.startswith(b"v "):
                positions.append(line[2:])
            elif line.startswith(b"vt "):
                uv.append(line[3:])
            elif line.startswith(b"f "):
                faces.append(line[2:].replace(b"/", b" "))
    vertex = np.fromstring(b" ".join(positions), dtype="f4", sep=" ").reshape(-1, 3)
    tex = np.fromstring(b" ".join(uv), dtype="f4", sep=" ").reshape(-1, 2)
    indices = np.fromstring(b" ".join(faces), dtype="i4", sep=" ").reshape(-1, 3, 2) - 1
    if indices.min() < 0:
        raise ValueError("Expected absolute OBJ vertex/UV pairs")
    return vertex, tex, indices[:, :, 0].copy(), indices[:, :, 1].copy()


def project(world, view, factor):
    pose, K = np.array(view["w2c"], "f4"), np.array(view["K"], "f4")
    p = world @ pose[:3, :3].T + pose[:3, 3]
    p[:, :2] = (
        (p[:, :2] / np.maximum(0.001, p[:, 2:3])) * K.diagonal()[:2] + K[:2, 2]
    ) / factor - 0.5
    return np.ascontiguousarray(p)


def rasterize(lib, p, faces, size):
    width, height = size
    depth = np.full((height, width), np.inf, "f4")
    ids = np.full((height, width), -1, "i4")
    weights = np.empty((height, width, 2), "f4")
    lib.raster(
        *[ctypes.c_void_p(a.ctypes.data) for a in (p, faces)],
        len(faces),
        width,
        height,
        *[ctypes.c_void_p(a.ctypes.data) for a in (depth, ids, weights)],
    )
    return depth, ids, weights


def area(triangles):
    a = triangles[:, 1] - triangles[:, 0]
    b = triangles[:, 2] - triangles[:, 0]
    return np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) * 0.5


def facade_scores(vertex, faces, scores, views, photos):
    """Compare three interior samples on walls seen from at least three cameras."""
    triangles = vertex[faces]
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    is_wall = np.abs(normal[:, 2]) <= 0.5 * np.linalg.norm(normal, axis=1)
    observed = scores[1:] > 0
    walls = np.flatnonzero(is_wall & (observed.sum(axis=0) >= 3))
    adjusted = np.zeros_like(scores)
    adjusted[0] = scores[0]
    if not len(walls):
        return adjusted
    weights = np.full((3, 3), 0.2, dtype="f4")
    np.fill_diagonal(weights, 0.6)
    points = weights @ triangles[walls]
    samples = np.full((len(photos), len(walls), 3, 3), np.nan, dtype="f4")
    for i, (view, photo) in enumerate(zip(views, photos, strict=True)):
        valid = observed[i, walls]
        xy = project(points[valid].reshape(-1, 3), view, 1)[:, :2]
        x, y = xy.round().astype(int).T
        samples[i, valid] = photo[y, x].reshape(-1, 3, 3)
    median = np.nanmedian(samples, axis=0)
    deviation = np.abs(samples - median).mean(axis=(2, 3))
    # Brightness or alignment outliers receive a lower score than views that
    # independently see the same surface colour. The original atlas competes too.
    adjusted[1:, walls] = scores[1:, walls] / (1 + (np.nan_to_num(deviation) / 20) ** 2)
    return adjusted


def choose_materials(lib, vertex, faces, views, atlas_area, photos=None):
    baseline = np.maximum(1, atlas_area * 1.5)
    scores = [baseline]
    mappings = []
    for _index, view in enumerate(views, 1):
        width, height = view["size"]
        p = project(vertex, view, 2)
        _, ids, _ = rasterize(lib, p, faces, (width // 2, height // 2))
        visible = np.bincount(ids[ids >= 0], minlength=len(faces))
        corners = p[faces]
        projected = area(corners[:, :, :2])
        inside = (
            (corners[:, :, 0] > 4)
            & (corners[:, :, 0] < width / 2 - 5)
            & (corners[:, :, 1] > 4)
            & (corners[:, :, 1] < height / 2 - 5)
            & (corners[:, :, 2] > 0.1)
        ).all(axis=1)
        # Only transfer faces almost completely visible to the source camera.
        select = (
            inside & (projected > 6) & (visible >= 0.96 * projected) & (projected * 4 > baseline)
        )
        scores.append(np.where(select, projected * 4, 0))
        maps = (p[:, :2] + 0.5) / np.array([width / 2, height / 2], "f4")
        maps[:, 1] = 1 - maps[:, 1]
        mappings.append(maps)
    scores = np.array(scores, dtype="f4")
    if photos is not None:
        scores = facade_scores(vertex, faces, scores, views, photos)
    best = scores.max(axis=0)
    materials = scores.argmax(axis=0).astype("i4")
    # UV seams can duplicate vertices. Vote across welded edges to avoid
    # changing the source photograph on every triangle of a continuous facade.
    _, welded = np.unique(vertex, axis=0, return_inverse=True)
    welded = welded.reshape(-1)
    neighbors = np.repeat(np.arange(len(faces), dtype="i4")[:, None], 3, axis=1)
    edges = np.sort(welded[faces[:, [[0, 1], [1, 2], [2, 0]]]], axis=2).reshape(-1, 2)
    order = np.lexsort((edges[:, 1], edges[:, 0]))
    same = np.all(edges[order[:-1]] == edges[order[1:]], axis=1)
    left, right = order[:-1][same], order[1:][same]
    neighbors.flat[left] = right // 3
    neighbors.flat[right] = left // 3
    for _ in range(5):
        adjacent = materials[neighbors]
        utility = scores / np.maximum(best, 1)
        for i in range(1, len(scores)):
            utility[i] += 0.32 * (adjacent == i).sum(axis=1) * (scores[i] >= 0.55 * best)
        materials = utility.argmax(axis=0).astype("i4")
    return materials, mappings


def render(ids, weights, faces, texture_faces, tex, atlas, mats, mappings, photos, changed):
    result = np.zeros((*ids.shape, 3), "u1")
    mask = ids >= 0
    assignment = mats[np.maximum(ids, 0)] if changed else np.zeros_like(ids)
    for material in np.unique(assignment[mask]):
        y, x = np.nonzero(mask & (assignment == material))
        # OpenCV's remap limit applies to both dimensions.
        for start in range(0, len(y), 24000):
            yy, xx = y[start : start + 24000], x[start : start + 24000]
            triangles = ids[yy, xx]
            mix = weights[yy, xx]
            mix = np.column_stack((mix, 1 - mix.sum(axis=1)))
            if material:
                coords = mappings[material - 1][faces[triangles]]
                image = photos[material - 1]
            else:
                coords = tex[texture_faces[triangles]]
                image = atlas
            uv = (coords * mix[:, :, None]).sum(axis=1)
            uv[:, 1] = 1 - uv[:, 1]
            sample = (uv * [image.shape[1], image.shape[0]] - 0.5).astype("f4")[:, None, :]
            result[yy, xx] = cv2.remap(
                image, sample, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            )[:, 0]
    return result


def export_scene(
    scene, base, vertex, tex, faces, texture_faces, materials, mappings, views, image_dir
):
    scene.mkdir(parents=True, exist_ok=True)
    from xml.etree import ElementTree as ET

    world = ET.parse(base / "world.sdf")
    original = Path(world.find(".//visual/geometry/mesh/uri").text)
    world.find(".//visual/geometry/mesh/uri").text = "campus.obj"
    world.write(scene / "world.sdf", encoding="utf-8")
    shutil.copy2(base / "collision.stl", scene / "collision.stl")
    shutil.copy2(base / "ATTRIBUTION.txt", scene / "ATTRIBUTION.txt")
    images = [base / original.with_suffix(".jpg")] + [image_dir / v["name"] for v in views]
    with (scene / "campus.obj").open("w") as obj, (scene / "campus.mtl").open("w") as mtl:
        obj.write("mtllib campus.mtl\n")
        np.savetxt(obj, vertex, fmt="v %.7g %.7g %.7g")
        normal_rows = []
        with (base / original).open("rb") as previous:
            for line in previous:
                if line.startswith(b"vn "):
                    obj.write(line.decode("ascii"))
                elif line.startswith(b"f "):
                    triangles = line.split()[1:]
                    normal_rows.append(b" ".join(t.rsplit(b"/", 1)[1] for t in triangles))
        normals = np.fromstring(b" ".join(normal_rows), dtype="i4", sep=" ").reshape(-1, 3)
        offset = 0
        for i in np.unique(materials):
            chosen = np.flatnonzero(materials == i)
            indices = texture_faces[chosen] if i == 0 else faces[chosen]
            used, inverse = np.unique(indices.flatten(), return_inverse=True)
            coords = tex[used] if i == 0 else mappings[i - 1][used]
            np.savetxt(obj, coords, fmt="vt %.8g %.8g")
            obj.write(f"o surface{i}\nusemtl photo{i}\n")
            pairs = np.stack(
                (faces[chosen] + 1, inverse.reshape(-1, 3) + offset + 1, normals[chosen]), axis=2
            )
            np.savetxt(obj, pairs.reshape(-1, 9), fmt="f %d/%d/%d %d/%d/%d %d/%d/%d")
            offset += len(used)
            filename = f"texture-{i}.jpg"
            shutil.copy2(images[i], scene / filename)
            mtl.write(f"newmtl photo{i}\nKa 1 1 1\nKd 1 1 1\nillum 0\nmap_Kd {filename}\n")


def main(args):
    data, source, result = args.data, args.survey, args.evidence
    result.mkdir(parents=True, exist_ok=True)
    views = json.loads((data / "views.json").read_text())
    train = [v for v in views if v["split"] == "train"]
    heldout = [v for v in views if v["split"] == "test"]
    lib = ctypes.CDLL(str(args.raster.resolve()))
    lib.raster.restype = None
    vertex, tex, faces, tf = read_obj(next(source.glob("*.obj")))
    offset = (
        np.loadtxt(next(source.glob("*offset.xyz")))
        + json.loads((data / "source.json").read_text())["reference_frame"]["base_to_canonical"][
            "shift"
        ]
    )
    world = vertex + offset.astype("f4")
    atlas = cv2.imread(str(next(source.glob("*.jpg"))))
    photos = [cv2.imread(str(data / "images" / v["name"])) for v in train]
    mats, maps = choose_materials(
        lib,
        world,
        faces,
        train,
        area(tex[tf]) * atlas.shape[0] * atlas.shape[1],
        photos if args.facade_consensus else None,
    )
    evaluations = [(v, data, True) for v in heldout]
    if args.evaluation_data:
        additional = args.evaluation_data
        if (
            json.loads((additional / "source.json").read_bytes())["reference_frame"]
            != json.loads((data / "source.json").read_bytes())["reference_frame"]
        ):
            raise ValueError("Evaluation photos use a different survey reference frame")
        existing = {v["name"] for v in views}
        evaluations.extend(
            (v, additional, False)
            for v in json.loads((additional / "views.json").read_bytes())
            if v["split"] == "test" and v["name"] not in existing
        )
    measurements = []
    for index, (v, photo_data, save_images) in enumerate(evaluations):
        # Native pixel crop from center, preserving intrinsics and source detail.
        w, h = v["size"]
        size = (min(1920, w), min(1080, h))
        x, y = (w - size[0]) // 2, (h - size[1]) // 2
        p = project(world, v, 1)
        p[:, :2] -= [x, y]
        _, ids, weights = rasterize(lib, p, faces, size)
        actual = cv2.imread(str(photo_data / "images" / v["name"]))[
            y : y + size[1], x : x + size[0]
        ]
        before, after = [
            render(ids, weights, faces, tf, tex, atlas, mats, maps, photos, m)
            for m in (False, True)
        ]
        visible = ids >= 0
        changed = visible & (mats[ids.clip(0)] != 0)

        def psnr(pred, mask, *, actual=actual):
            if not mask.any():
                return None
            return float(
                10
                * np.log10(
                    255**2 / max(1e-12, np.mean((pred[mask].astype("f4") - actual[mask]) ** 2))
                )
            )

        report = {
            "view": v["name"],
            "size": size,
            "rendered_pixels": int(visible.sum()),
            "changed_pixels": int(changed.sum()),
            "before_all": psnr(before, visible),
            "after_all": psnr(after, visible),
            "before_changed": psnr(before, changed),
            "after_changed": psnr(after, changed),
        }
        measurements.append(report)
        if save_images:
            for name, image in [("survey", before), ("repair", after), ("photo", actual)]:
                cv2.imwrite(str(result / f"{index}-{name}.png"), image)
        print(report, flush=True)
    (result / "measurements.json").write_text(
        json.dumps(
            {
                "total_faces": len(faces),
                "retextured_faces": int((mats > 0).sum()),
                "training_photos": [v["name"] for v in train],
                "heldout_appearance": measurements,
                "facade_consensus": args.facade_consensus,
                "publisher_geometry_may_include_heldout": True,
            },
            indent=2,
        )
    )
    export_scene(args.output, args.base, vertex, tex, faces, tf, mats, maps, train, data / "images")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("data", "survey", "output", "base", "raster", "evidence"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--facade-consensus", action="store_true")
    parser.add_argument("--evaluation-data", type=Path)
    main(parser.parse_args())
