"""Fit the colours of surveyed surface Gaussians to calibrated OPF photographs."""

import hashlib
import json
import math

import numpy as np
import torch
from city_gaussians import PROPERTIES, SH_C0
from gsplat import rasterization
from PIL import Image


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def surface_records(path):
    with path.open("rb") as source:
        columns = []
        count = 0
        for line in source:
            fields = line.decode("ascii").split()
            if fields[:2] == ["element", "vertex"]:
                count = int(fields[2])
            elif fields[:2] == ["property", "float"]:
                columns.append(fields[2])
            elif fields == ["end_header"]:
                break
        offset = source.tell()
    if (
        columns != PROPERTIES
        or not count
        or path.stat().st_size != offset + count * 4 * len(columns)
    ):
        raise ValueError("Expected a complete DroneDream surface Gaussian cloud")
    return np.memmap(path, dtype="<f4", offset=offset, mode="r", shape=(count, len(columns)))


def fit_surface(scene, source, surface, offset_file, output, epochs, seed, prior=None):
    survey = json.loads((surface.parent / "scene.json").read_bytes())
    photo_source = json.loads((source / "source.json").read_bytes())
    frame = photo_source["reference_frame"]["base_to_canonical"]
    if (
        frame["swap_xy"]
        or frame["scale"] != [1, 1, 1]
        or survey["coordinate_frame"] != "ENU"
        or digest(surface) != survey["sha256"]
    ):
        raise ValueError("Surface and OPF reference metrics must match their receipts")
    output.mkdir(parents=True, exist_ok=True)
    records = surface_records(surface)
    shift = (np.loadtxt(offset_file).reshape(3) + np.array(frame["shift"]) - scene.center).astype(
        "f4"
    )

    def gpu(values):
        return torch.tensor(np.ascontiguousarray(values), dtype=torch.float32, device="cuda")

    means = (gpu(records[:, :3]) + gpu(shift)) / scene.radius
    scales = gpu(records[:, 10:13]).exp() / scene.radius
    rotations = gpu(records[:, 13:17])
    opacity = gpu(records[:, 9]).sigmoid()
    color_records = records
    prior_hash = None
    if prior is not None:
        previous = json.loads(prior.with_name("scene.json").read_bytes())
        prior_hash = digest(prior)
        if (
            previous.get("representation") != "photo_fitted_surface_gaussians"
            or previous.get("surface_sha256") != survey["sha256"]
            or previous["sha256"] != prior_hash
        ):
            raise ValueError("Prior colours must come from the same surveyed surface")
        color_records = surface_records(prior)
        if len(color_records) != len(records):
            raise ValueError("Prior colour count differs from the surveyed surface")
    colors = (gpu(color_records[:, 6:9]) * SH_C0 + 0.5).clamp(0, 1)
    support = torch.zeros_like(opacity, dtype=torch.int32)
    margin = scales.amax(dim=1) * 5
    generator = np.random.default_rng(seed)
    test = [v for v in scene.views if v["split"] == "test"]
    train = [v for v in scene.views if v["split"] == "train"]

    def project(view, factor, updating):
        reference, K = scene.pixels(view, factor)
        h, w = reference.shape[:2]
        pose = gpu(view["w2c"])
        camera_xyz = means @ pose[:3, :3].T + pose[:3, 3]
        x, y, z = camera_xyz.unbind(1)
        fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
        u, v = x * fx + cx * z, y * fy + cy * z
        border = margin * (torch.maximum(fx, fy) + max(w, h))
        ids = torch.where(
            (z > 0.001)
            & (u >= -border)
            & (u <= w * z + border)
            & (v >= -border)
            & (v <= h * z + border)
        )[0]
        # A fourth channel accumulates each visible primitive's pixel weight using
        # the same transmittance as RGB, including occlusion by other surfaces.
        appearance = torch.cat((colors[ids], torch.zeros_like(opacity[ids, None])), dim=1)
        appearance.requires_grad_(updating)
        raster, _, _ = rasterization(
            means[ids],
            rotations[ids],
            scales[ids],
            opacity[ids],
            appearance,
            pose[None],
            K[None],
            w,
            h,
            packed=True,
            near_plane=0.001,
            far_plane=1e4,
        )
        rgb = raster[0, :, :, :3].clamp(0, 1)
        if updating:
            error = (rgb.detach() - reference).clamp(-0.15, 0.15)
            gradient = torch.cat((error, torch.ones_like(error[:, :, :1])), dim=2)[None]
            (grad,) = torch.autograd.grad(raster, appearance, grad_outputs=gradient)
            visible = grad[:, 3] > 0.08
            indices = ids[visible]
            # Averaging across independent photos limits the effect of shadows,
            # moving objects and small alignment differences on facade colours.
            gain = 1 / (3 + support[indices]).float().sqrt()
            colors[indices] = (
                colors[indices] - gain[:, None] * grad[visible, :3] / grad[visible, 3:4]
            ).clamp(0, 1)
            support[indices] += 1
        return rgb.detach(), reference

    def evaluate():
        scores = []
        for i, view in enumerate(test):
            rgb, target = project(view, 4, False)
            mse = (rgb - target).square().mean().item()
            scores.append({"image": view["name"], "psnr": -10 * math.log10(max(1e-12, mse))})
            if i < 3:
                Image.fromarray((rgb * 255).round().byte().cpu().numpy()).save(
                    output / f"heldout-{i:02d}.png"
                )
        return {"views": scores, "mean_psnr": float(np.mean([item["psnr"] for item in scores]))}

    initial = evaluate()
    print("Survey appearance on held-out photos:", initial["mean_psnr"], flush=True)
    for epoch in range(epochs):
        for i, index in enumerate(generator.permutation(len(train))):
            project(train[index], 4 if epoch == 0 else 2, True)
            if i % 25 == 0:
                print(f"Appearance pass {epoch + 1}, photo {i + 1}/{len(train)}", flush=True)
    fitted = evaluate()
    out = output / "scene.ply"
    temporary = out.with_suffix(".tmp")
    with surface.open("rb") as original, temporary.open("wb") as target:
        for line in original:
            if line.startswith(b"comment textured surface sampling in the source map frame"):
                target.write(

                        b"comment photo-fitted surface in normalized OPF coordinates; transf"
                        b"orm in scene.json\n"

                )
            else:
                target.write(line)
            if line.strip() == b"end_header":
                break
        for begin in range(0, len(records), 100000):
            block = np.array(records[begin : begin + 100000])
            span = slice(begin, begin + len(block))
            block[:, :3] = means[span].cpu().numpy()
            block[:, 10:13] -= math.log(scene.radius)
            block[:, 6:9] = ((colors[span] - 0.5) / SH_C0).cpu().numpy()
            target.write(block.tobytes())
    temporary.replace(out)
    result = {
        "representation": "photo_fitted_surface_gaussians",
        "source": str(source.resolve()),
        "source_sha256": digest(source / "source.json"),
        "coordinate_frame": "opf-normalized",
        "source_center": scene.center.tolist(),
        "source_radius": scene.radius,
        "source_reference_frame": photo_source["reference_frame"],
        "surface_sha256": survey["sha256"],
        "mesh_offset_sha256": digest(offset_file),
        "license": survey["license"],
        "attribution": survey["attribution"],
        "gaussians": len(records),
        "updated_gaussians": (support > 0).sum().item(),
        "training_views": len(train),
        "heldout_views": len(test),
        "epochs": epochs,
        "seed": seed,
        "scope": "Held-out colours. The publisher's surface and texture may include those views.",
        "initial_quarter_resolution": initial,
        "fitted_quarter_resolution": fitted,
        "complete": True,
        "sha256": digest(out),
    }
    if prior is not None:
        result["prior_appearance_sha256"] = prior_hash
    (output / "scene.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("Fitted appearance on held-out photos:", fitted["mean_psnr"], flush=True)
