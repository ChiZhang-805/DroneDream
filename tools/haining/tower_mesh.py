"""Native Gazebo companion surface for the observed, dimensionless tower fragment."""

import xml.etree.ElementTree as ET

import cv2
import numpy as np
from pack_gazebo import export
from PIL import Image


def export_tower_mesh(folder, patches, photos, rotation, translation, axis, K):
    atlas = np.vstack(photos)
    Image.fromarray(atlas).save(folder / "texture.jpg", quality=96)
    h, w = photos[0].shape[:2]
    positions = []
    uvs = []
    triangles = []
    for corners, pixels, camera, tri, omit_sky in patches:
        count = 28
        a, b = np.meshgrid(np.linspace(0, 1, count + 1), np.linspace(0, 1, count + 1))
        a = a.flatten()
        b = b.flatten()
        v = (
            corners[0]
            + a[:, None] * (corners[1] - corners[0])
            + b[:, None] * (corners[-1] - corners[0])
        )
        if tri:
            uv = (
                pixels[0]
                + a[:, None] * (pixels[1] - pixels[0])
                + b[:, None] * (pixels[2] - pixels[0])
            )
        else:
            H = cv2.getPerspectiveTransform(np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]), pixels)
            uv = cv2.perspectiveTransform(np.float32(np.c_[a, b])[:, None, :], H)[:, 0, :]
        start = len(positions)
        positions.extend((v @ rotation.T + translation) @ axis.T)
        uvs.extend(np.c_[(uv[:, 0] + 0.5) / w, 1 - (uv[:, 1] + 0.5 + camera * h) / (2 * h)])
        for row in range(count):
            for col in range(count):
                z = row * (count + 1) + col
                for ids in [[z, z + 1, z + count + 1], [z + 1, z + count + 2, z + count + 1]]:
                    if tri and max((a + b)[ids]) > 1.00001:
                        continue
                    if omit_sky:
                        xy = (
                            np.rint(np.mean(uv[ids], axis=0))
                            .astype(int)
                            .clip([0, 0], [w - 1, h - 1])
                        )
                        r, g, blue = photos[camera][xy[1], xy[0]].astype(float)
                        if blue > r * 1.32 and g > r * 1.12 and blue > 85:
                            continue
                    triangles.append(np.array(ids) + start + 1)
    with (folder / "surface.obj").open("w") as f:
        for v in positions:
            f.write("v {:.6f} {:.6f} {:.6f}\n".format(*tuple(v)))
        for uv in uvs:
            f.write("vt {:.8f} {:.8f}\n".format(*tuple(uv)))
        for ids in triangles:
            f.write("f " + " ".join(f"{i}/{i}" for i in ids) + "\n")
    file = folder / "scene.sdf"
    xml = ET.parse(file)
    world = xml.find("world")
    model = ET.fromstring(

            "<model name='tower_facades'><static>true</static><link name='surface'><visual "
            "name='photographed'><geometry><mesh><uri>surface.dae</uri></mesh></geometry><c"
            "ast_shadows>false</cast_shadows></visual></link></model>"

    )
    world.insert(0, model)
    ET.SubElement(world.find("scene"), "background").text = ".288 .308 .32 1"
    ET.SubElement(world.find(".//sensor/camera"), "horizontal_fov").text = str(
        2 * np.arctan(320 / K[0, 0])
    )
    xml.write(file)
    export(folder)
