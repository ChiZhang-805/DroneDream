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
            " ".join(f"{x:.6f}" for x in arr.ravel()),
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


if __name__ == "__main__":
    for p in (root / "gazebo").iterdir():
        if (p / "surface.obj").is_file():
            export(p)
