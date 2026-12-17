import xml.etree.ElementTree as E

import numpy as np
from haining_paths import STUDY

root = STUDY


def e(a, tag, v=None, **kw):
    it = E.SubElement(a, tag, kw)
    if v is not None:
        it.text = str(v)
    return it


def export(p):
    obj = (p / "surface.obj").read_text().splitlines()

    def floats(prefix):
        return np.array(
            [line[len(prefix) :].split() for line in obj if line.startswith(prefix)], float
        )

    V = floats("v ")
    uv = floats("vt ")
    F = np.array(
        [
            [int(s.split("/")[0]) - 1 for s in line[2:].split()]
            for line in obj
            if line.startswith("f ")
        ]
    )
    normal = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    norm = np.zeros_like(V)
    for i in range(3):
        np.add.at(norm, F[:, i], normal)
    norm /= np.maximum(np.linalg.norm(norm, axis=1, keepdims=True), 1e-8)
    doc = E.Element(
        "COLLADA", xmlns="http://www.collada.org/2005/11/COLLADASchema", version="1.4.1"
    )
    asset = e(doc, "asset")
    e(asset, "created", "2026-11-14T00:00:00Z")
    e(asset, "modified", "2026-11-14T00:00:00Z")
    e(asset, "unit", meter="1", name="meter")
    e(asset, "up_axis", "Z_UP")
    img = e(e(doc, "library_images"), "image", id="photo")
    e(img, "init_from", "texture.jpg")
    eff = e(e(doc, "library_effects"), "effect", id="photomat")
    profile = e(eff, "profile_COMMON")
    surf = e(e(profile, "newparam", sid="surface"), "surface", type="2D")
    e(surf, "init_from", "photo")
    samp = e(e(profile, "newparam", sid="sampler"), "sampler2D")
    e(samp, "source", "surface")
    lam = e(e(profile, "technique", sid="common"), "lambert")
    e(e(lam, "diffuse"), "texture", texture="sampler", texcoord="UVMap")
    mat = e(e(doc, "library_materials"), "material", id="material")
    e(mat, "instance_effect", url="#photomat")
    geom = e(e(doc, "library_geometries"), "geometry", id="surface-mesh")
    mesh = e(geom, "mesh")
    for key, arr, fields in [("pos", V, "XYZ"), ("norm", norm, "XYZ"), ("uv", uv, "ST")]:
        src = e(mesh, "source", id=key)
        e(
            src,
            "float_array",
            " ".join(f"{x:.6f}".rstrip("0").rstrip(".") for x in arr.ravel()),
            id=key + "-data",
            count=str(arr.size),
        )
        acc = e(
            e(src, "technique_common"),
            "accessor",
            source="#" + key + "-data",
            count=str(len(arr)),
            stride=str(len(fields)),
        )
        for field in fields:
            e(acc, "param", name=field, type="float")
    vertices = e(mesh, "vertices", id="verts")
    e(vertices, "input", semantic="POSITION", source="#pos")
    tris = e(mesh, "triangles", count=str(len(F)), material="surface-material")
    for sem, src, extra in [
        ("VERTEX", "#verts", {}),
        ("NORMAL", "#norm", {}),
        ("TEXCOORD", "#uv", {"set": "0"}),
    ]:
        e(
            tris,
            "input",
            semantic=sem,
            source=src,
            offset={"VERTEX": "0", "NORMAL": "1", "TEXCOORD": "2"}[sem],
            **extra,
        )
    e(tris, "p", " ".join(map(str, np.repeat(F.ravel(), 3))))
    vs = e(e(doc, "library_visual_scenes"), "visual_scene", id="world")
    node = e(vs, "node", id="surface")
    ig = e(node, "instance_geometry", url="#surface-mesh")
    bound = e(
        e(e(ig, "bind_material"), "technique_common"),
        "instance_material",
        symbol="surface-material",
        target="#material",
    )
    e(bound, "bind_vertex_input", semantic="UVMap", input_semantic="TEXCOORD", input_set="0")
    e(e(doc, "scene"), "instance_visual_scene", url="#world")
    E.ElementTree(doc).write(p / "surface.dae", encoding="utf-8", xml_declaration=True)
    file = p / "scene.sdf"
    d = E.parse(file)
    world = d.find("world")
    world.find("scene/ambient").text = ".32 .32 .32 1"
    vis = world.find("model/link/visual")
    vis.find("geometry/mesh/uri").text = "surface.dae"
    if vis.find("material") is not None:
        vis.remove(vis.find("material"))
    if world.find("light") is None:
        light = e(world, "light", name="sun", type="directional")
        e(light, "direction", "1 0 -0.35")
        e(light, "diffuse", ".85 .85 .85 1")
        e(light, "cast_shadows", "false")
    d.write(file, encoding="utf-8", xml_declaration=True)


def observer(package, output):
    """Create a local, tiled ENU observer from the exact packaged Gazebo surface."""
    import hashlib
    import json
    import struct
    import zipfile

    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["asset_id"] != "dronedream.haining":
            raise ValueError("Expected the Haining map")
        files = {entry["path"]: entry["sha256"] for entry in manifest["files"]}

        def member(name):
            path = "normalized/map/gazebo/" + name
            data = archive.read(path)
            if hashlib.sha256(data).hexdigest() != files[path]:
                raise ValueError(f"Modified map component: {name}")
            return data

        mesh = E.fromstring(member("surface.dae")).find(".//{*}mesh")
        photo = member("texture.jpg")

    def values(key, size):
        node = mesh.find(f"{{*}}source[@id='{key}']/{{*}}float_array")
        return np.fromstring(node.text, dtype="<f4", sep=" ").reshape(-1, size)

    vertices = values("pos", 3)[:, [0, 2, 1]]
    vertices[:, 2] *= -1  # ENU to glTF: east, up, south
    uv = values("uv", 2)
    uv[:, 1] = 1 - uv[:, 1]
    indices = np.fromstring(mesh.findtext("{*}triangles/{*}p"), dtype="<u4", sep=" ").reshape(-1, 3)
    if not np.all(indices == indices[:, :1]) or len(vertices) != len(uv):
        raise ValueError("Expected shared position and texture indices")
    triangles = indices[:, 0].reshape(-1, 3)
    tiles = np.floor(vertices[triangles].mean(axis=1)[:, [0, 2]] / 64)
    _, ids = np.unique(tiles, axis=0, return_inverse=True)
    ids = ids.ravel()
    binary = bytearray()
    views, accessors, meshes = [], [], []

    def chunk(data):
        views.append(dict(buffer=0, byteOffset=len(binary), byteLength=len(data)))
        binary.extend(data)
        binary.extend(bytes(-len(binary) % 4))
        return len(views) - 1

    def array(data, kind):
        spec = dict(
            bufferView=chunk(data.tobytes()),
            type=kind,
            count=len(data),
            componentType=5125 if kind == "SCALAR" else 5126,
        )
        if kind == "VEC3":
            spec.update(min=data.min(axis=0).tolist(), max=data.max(axis=0).tolist())
        accessors.append(spec)
        return len(accessors) - 1

    for block in np.split(np.argsort(ids), np.cumsum(np.bincount(ids))[:-1]):
        unique, local = np.unique(triangles[block], return_inverse=True)
        attrs = dict(POSITION=array(vertices[unique], "VEC3"), TEXCOORD_0=array(uv[unique], "VEC2"))
        meshes.append(
            dict(
                primitives=[
                    dict(
                        attributes=attrs,
                        material=0,
                        indices=array(local.ravel().astype("<u4"), "SCALAR"),
                    )
                ]
            )
        )
    texture = chunk(photo)
    model = dict(
        asset={"version": "2.0"},
        buffers=[dict(byteLength=len(binary))],
        bufferViews=views,
        accessors=accessors,
        meshes=meshes,
        images=[dict(bufferView=texture, mimeType="image/jpeg")],
        textures=[dict(source=0)],
        materials=[
            dict(
                doubleSided=True,
                pbrMetallicRoughness=dict(
                    metallicFactor=0, roughnessFactor=1, baseColorTexture=dict(index=0)
                ),
            )
        ],
        nodes=[dict(mesh=i) for i in range(len(meshes))],
        scene=0,
        scenes=[
            dict(
                nodes=list(range(len(meshes))),
                extras=dict(contentSha256=manifest["content_sha256"]),
            )
        ],
    )
    header = json.dumps(model, separators=(",", ":")).encode("ascii")
    header += b" " * (-len(header) % 4)
    with output.open("wb") as file:
        file.write(
            struct.pack(
                "<4sIII4s", b"glTF", 2, 28 + len(header) + len(binary), len(header), b"JSON"
            )
        )
        file.write(header)
        file.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        file.write(binary)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--observer", type=Path, help="Pack only this local Haining ddpkg for the viewer"
    )
    args = parser.parse_args()
    if args.observer:
        observer(args.observer, args.observer.with_name("observer.glb"))
        raise SystemExit
    for p in (root / "gazebo").iterdir():
        if (p / "surface.obj").is_file():
            export(p)
