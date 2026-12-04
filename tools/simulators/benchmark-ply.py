"""Render a binary Gaussian PLY using camera poses in the model's coordinate system."""

import argparse
import hashlib
import json
import math
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import torch
from defusedxml.ElementTree import parse as parse_xml
from PIL import Image


def load_cloud(path, skip_vertices=0):
    columns = []
    with path.open("rb") as stream:
        for line in stream:
            fields = line.decode("ascii").split()
            if fields[:2] == ["element", "vertex"]:
                count = int(fields[2])
            elif fields[:2] == ["property", "float"]:
                columns.append(fields[2])
            elif fields == ["end_header"]:
                break
        offset = stream.tell()
    points = np.memmap(path, dtype="<f4", offset=offset, mode="r", shape=(count, len(columns)))
    if skip_vertices:
        points = points[skip_vertices:]
        count = len(points)

    def group(names):
        return torch.from_numpy(
            np.ascontiguousarray(points[:, [columns.index(c) for c in names]])
        ).cuda()

    sh0 = group([f"f_dc_{i}" for i in range(3)])
    rest = [c for c in columns if c.startswith("f_rest_")]
    harmonics = sh0[:, None]
    if rest:
        harmonics = torch.cat([harmonics, group(rest).reshape(count, 3, -1).transpose(1, 2)], dim=1)
    return dict(
        means=group(["x", "y", "z"]),
        quats=torch.nn.functional.normalize(group([f"rot_{i}" for i in range(4)])),
        scales=group([f"scale_{i}" for i in range(3)]).exp(),
        opacities=group(["opacity"]).ravel().sigmoid(),
        colors=harmonics.contiguous(),
        sh_degree=math.isqrt(harmonics.shape[1]) - 1,
    )


def view_matrix(position, target, up):
    position = np.array(position, dtype=float)
    forward = target - position
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    matrix = np.eye(4)
    matrix[:3, :3] = np.stack([right, np.cross(forward, right), forward])
    matrix[:3, 3] = -matrix[:3, :3] @ position
    return torch.as_tensor(matrix, dtype=torch.float32, device="cuda")[None]


def opf_from_world(scene, mesh_offset):
    frame = scene["source_reference_frame"]["base_to_canonical"]
    if (
        scene["coordinate_frame"] != "opf-normalized"
        or frame["swap_xy"]
        or frame["scale"] != [1, 1, 1]
    ):
        raise ValueError("The source must use the surveyed metric OPF axes")
    radius = scene["source_radius"]
    matrix = np.eye(4)
    matrix[:3, :3] /= radius
    matrix[:3, 3] = (mesh_offset + np.array(frame["shift"]) - scene["source_center"]) / radius
    return matrix


def camera_axes(model_from_world):
    # Survey fits can have slight shear. Keep their full transform for camera
    # positions, but use the closest proper rotation for the optical axes.
    left, singular, right = np.linalg.svd(model_from_world[:3, :3])
    axes = left @ right
    if singular[-1] <= 0 or np.linalg.det(axes) < 0:
        raise ValueError(
            "Cannot project a camera through a singular or mirrored survey registration"
        )
    return axes, float(singular.mean()), singular


@torch.inference_mode()
def serve_camera(
    source,
    scene_path,
    offset_path,
    registration=None,
    world_sha256=None,
    survey_world=None,
    detail_layer=None,
    detail_world=None,
):
    """Render read-only Gazebo camera poses into a surveyed or same-world Gaussian asset."""
    from scipy.spatial.transform import Rotation

    checksum = hashlib.sha256()
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            checksum.update(block)
    if scene_path:
        scene = json.loads(scene_path.read_bytes())
        if survey_world:
            geometry = json.loads(survey_world.read_bytes())
            if (
                geometry["coordinate_system"] != "ETH3D aligned survey metres"
                or geometry["photo_source_sha256"] != scene["source_sha256"]
            ):
                raise ValueError(
                    "The laser world and Gaussian scene must use the same metric calibration"
                )
            model_from_world = np.eye(4)
            model_from_world[:3, 3] = -np.asarray(scene["source_center"])
            model_from_world[:3] /= scene["source_radius"]
        else:
            model_from_world = opf_from_world(scene, np.loadtxt(offset_path).reshape(3))
        expected = scene["sha256"]
    elif registration:
        fit = json.loads(registration.read_bytes())["survey_fit"]["point_to_plane_refinement"]
        model_from_world = np.linalg.inv(np.asarray(fit["matrix"], dtype=float))
        expected = world_sha256
    else:
        model_from_world = np.eye(4)
        expected = world_sha256
    if checksum.hexdigest() != expected:
        raise ValueError("Gaussian cloud differs from the bound source")
    axes, scale, singular = camera_axes(model_from_world)
    cloud = load_cloud(source)
    detail = (
        load_survey_layer(detail_layer, scene, model_from_world, detail_world)
        if detail_layer
        else None
    )
    cv_from_link = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, -1.0], [1.0, 0.0, 0.0]])
    out = sys.stdout.buffer
    detail_receipt = (
        json.loads(detail_layer.with_suffix(".json").read_bytes()) if detail_layer else {}
    )
    out.write(
        (
            json.dumps(
                {
                    "model_sha256": checksum.hexdigest(),
                    "renderer": "gsplat",
                    "default_resolution": [1280, 720],
                    "model_from_world": model_from_world.tolist(),
                    "survey_axis_scales": singular.tolist(),
                    "surface_layer": detail_layer.name if detail_layer else None,
                    "surface_sha256": detail_receipt.get("sha256"),
                    "detail_world_sha256": detail_receipt.get("world_sha256"),
                }
            )
            + "\n"
        ).encode()
    )
    out.flush()
    for line in sys.stdin.buffer:
        frame = json.loads(line)
        center = (model_from_world @ np.append(frame["position"], 1.0))[:3]
        view = np.eye(4)
        view[:3, :3] = (
            cv_from_link @ Rotation.from_quat(frame["orientation_xyzw"]).as_matrix().T @ axes.T
        )
        view[:3, 3] = -view[:3, :3] @ center
        width, height = frame.get("resolution", [1280, 720])
        focal = width / (2 * math.tan(frame["horizontal_fov"] / 2))
        intrinsics = torch.tensor(
            [[[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]]],
            dtype=torch.float32,
            device="cuda",
        )
        view_gpu = torch.as_tensor(view[None], dtype=torch.float32, device="cuda")
        rgb, alpha = render_layers(
            cloud,
            detail,
            view_gpu,
            intrinsics,
            width,
            height,
            frame.get("near_m", 0.05) * scale,
            frame.get("far_m", 4500.0) * scale,
        )
        background = torch.tensor([0.66, 0.78, 0.88], device="cuda")
        pixels = (
            ((rgb[0] + (1 - alpha[0]) * background).clamp(0, 1) * 255)
            .byte()
            .cpu()
            .numpy()
            .tobytes()
        )
        out.write(pixels)
        out.flush()


def load_survey_layer(path, scene, model_from_world=None, detail_world=None):
    metadata = json.loads(path.with_suffix(".json").read_bytes())
    skip_vertices = 0
    if detail_world:
        collision_uri = parse_xml(detail_world).findtext(".//collision/geometry/mesh/uri")
        collision = detail_world.parent / collision_uri
        with collision.open("rb") as stream:
            collision_hash = hashlib.sha256()
            for block in iter(lambda: stream.read(8 * 1024**2), b""):
                collision_hash.update(block)
        if (
            metadata["coordinate_system"] != "Gazebo world metres"
            or metadata["world_sha256"] != hashlib.sha256(detail_world.read_bytes()).hexdigest()
            or metadata["collision_sha256"] != collision_hash.hexdigest()
        ):
            raise ValueError("Facade layer and source world differ")
        skip_vertices = metadata["atlas_prefix_vertices"]
    elif (
        metadata["photo_source_sha256"] != scene["source_sha256"]
        or metadata["coordinate_system"] != "ETH3D aligned survey metres"
    ):
        raise ValueError("Detail layer and base use different survey frames")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024**2), b""):
            digest.update(chunk)
    if metadata["sha256"] != digest.hexdigest():
        raise ValueError("Detail cloud differs from its survey receipt")
    surface = load_cloud(path, skip_vertices=skip_vertices)
    if detail_world:
        surface["means"].div_(scene["source_radius"]).add_(
            surface["means"].new_tensor(model_from_world[:3, 3])
        )
    else:
        surface["means"].sub_(surface["means"].new_tensor(scene["source_center"])).div_(
            scene["source_radius"]
        )
    surface["scales"].div_(scene["source_radius"])
    return surface


def render_layers(cloud, detail, view, intrinsics, width, height, near, far):
    from gsplat import rasterization

    camera = dict(
        viewmats=view,
        Ks=intrinsics,
        width=width,
        height=height,
        packed=True,
        near_plane=near,
        far_plane=far,
        rasterize_mode="antialiased" if detail is not None else "classic",
    )
    rgb, alpha, _ = rasterization(
        **cloud, **camera, render_mode="RGB+ED" if detail is not None else "RGB"
    )
    if detail is not None:
        front, coverage, _ = rasterization(**detail, **camera, render_mode="RGB+ED")
        rgb, weight = blend_survey_detail(rgb, front, coverage, alpha)
        alpha = weight * coverage + (1 - weight * coverage) * alpha
    return rgb, alpha


def blend_survey_detail(photo_depth, surface_depth, coverage, alpha):
    # The laser colours come from different exposures. Transfer the broad
    # illumination of the trained view while retaining high-frequency brickwork.
    import torch.nn.functional as F

    photo, depth = photo_depth[..., :3], photo_depth[..., 3:]
    front, surface_z = surface_depth[..., :3], surface_depth[..., 3:]
    height, width = front.shape[1:3]
    small = (max(1, height // 32), max(1, width // 32))
    residual = (coverage * photo - front).permute(0, 3, 1, 2)
    values = torch.cat((residual, coverage.permute(0, 3, 1, 2)), dim=1)
    averages = F.adaptive_avg_pool2d(values, small)
    averages = F.avg_pool2d(averages, 3, stride=1, padding=1, count_include_pad=False)
    averages = F.interpolate(averages, size=(height, width), mode="bilinear", align_corners=False)
    correction = (averages[:, :3] / averages[:, 3:].clamp_min(0.1)).permute(0, 2, 3, 1)
    corrected = front + 0.85 * coverage * correction.clamp(-0.25, 0.25)
    # Preserve observed foreground when the measured wall is behind it. Avoid
    # transferring colour across moving objects or inconsistent silhouettes.
    relative_gap = (surface_z - depth) / surface_z.clamp_min(1e-4)
    visibility = (1 - (relative_gap - 0.03).clamp_min(0) / 0.12).clamp(0, 1)
    visibility = torch.maximum(visibility, 1 - alpha)
    disagreement = (corrected - coverage * photo).abs().mean(dim=-1, keepdim=True)
    agreement = (1 - (disagreement - 0.045).clamp_min(0) / 0.18).clamp(0, 1)
    weight = visibility * agreement
    return photo + weight * (corrected - coverage * photo), weight


@torch.inference_mode()
def benchmark(
    source, path, output, up, registration=None, animated=False, opf_scene=None, mesh_offset=None
):
    from gsplat import rasterization

    output.mkdir(parents=True, exist_ok=True)
    cloud = load_cloud(source)
    width, height = 1280, 720
    focal = width / (2 * math.tan(1.18 / 2))
    intrinsics = torch.tensor(
        [[[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]]], device="cuda"
    )
    background = torch.tensor([[0.66, 0.78, 0.88]], device="cuda")
    record = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(record, dict):
        poses = [{"xyz": view["position"], "look_at": view["target"]} for view in record["frames"]]
    else:
        poses = record
    source_units_per_metre = 1.0
    alignment = {}
    if opf_scene is not None:
        scene = json.loads(opf_scene.read_bytes())
        checksum = hashlib.sha256()
        with source.open("rb") as stream:
            for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
                checksum.update(block)
        digest = checksum.hexdigest()
        if digest != scene["sha256"]:
            raise ValueError("Gaussian model differs from the trained OPF scene")
        model_from_world = opf_from_world(scene, np.loadtxt(mesh_offset).reshape(3))
        source_units_per_metre = 1.0 / scene["source_radius"]
        alignment = {
            "scene_sha256": hashlib.sha256(opf_scene.read_bytes()).hexdigest(),
            "mesh_offset_sha256": hashlib.sha256(mesh_offset.read_bytes()).hexdigest(),
            "model_sha256": digest,
        }
    elif registration is not None:
        fit = json.loads(registration.read_bytes())["survey_fit"]["point_to_plane_refinement"]
        model_from_world = np.linalg.inv(np.asarray(fit["matrix"], dtype=float))
        source_units_per_metre = 1.0 / fit["scale_m_per_unit"]
        alignment = {"registration_sha256": hashlib.sha256(registration.read_bytes()).hexdigest()}
    if alignment:
        poses = [
            {key: (model_from_world @ np.append(value, 1))[:3] for key, value in pose.items()}
            for pose in poses
        ]
        up_model = model_from_world[:3, :3] @ np.asarray(up, dtype=float)
        up = (up_model / np.linalg.norm(up_model)).tolist()
    samples = np.linspace(0, len(poses) - 1, min(30, len(poses)), dtype=int)
    times = []
    frames = []
    for step, i in enumerate([samples[0], *samples]):
        view = view_matrix(poses[i]["xyz"], np.asarray(poses[i]["look_at"], dtype=float), up)
        torch.cuda.synchronize()
        started = time.perf_counter()
        rgb, alpha, meta = rasterization(
            **cloud,
            viewmats=view,
            Ks=intrinsics,
            width=width,
            height=height,
            packed=True,
            near_plane=0.05 * source_units_per_metre,
            far_plane=4500.0 * source_units_per_metre,
        )
        torch.cuda.synchronize()
        times.append(time.perf_counter() - started)
        save_still = i in (samples[0], samples[len(samples) // 2], samples[-1])
        if step and (save_still or animated):
            pixels = ((rgb[0] + (1 - alpha[0]) * background).clamp(0, 1) * 255).byte().cpu().numpy()
            image = Image.fromarray(pixels)
            if save_still:
                image.save(output / f"pose-{i}.jpg", quality=95)
            if animated:
                frames.append(image.resize((960, 540), Image.Resampling.LANCZOS))
        del rgb, alpha, meta
    receipt = dict(
        device=torch.cuda.get_device_name(),
        primitives=len(cloud["means"]),
        resolution=[width, height],
        sampled_poses=len(samples),
        renderer="gsplat",
        stage="forward render only",
        camera_up=up,
        camera_pose_source=path.name,
        gazebo_pose_world=record.get("gazebo_world") if isinstance(record, dict) else None,
        warmup_s=times[0],
        median_ms=1000 * statistics.median(times[1:]),
        p95_ms=1000 * np.quantile(times[1:], 0.95),
        peak_tensor_mib=torch.cuda.max_memory_allocated() / 2**20,
    )
    if alignment:
        receipt.update(
            **alignment,
            camera_pose_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            source_units_per_metre=source_units_per_metre,
            stage="offline Gaussian render using registered simulation camera poses",
        )
    if frames:
        frames[0].save(
            output / "camera.webp",
            save_all=True,
            append_images=frames[1:],
            duration=125,
            loop=0,
            quality=90,
            method=4,
        )
        receipt["animation"] = {"file": "camera.webp", "frames": len(frames), "fps": 8}
    (output / "result.json").write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ply", type=Path)
    parser.add_argument("camera_path", type=Path, nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument(
        "--gazebo-stdio",
        action="store_true",
        help="Serve live Gazebo inspection-camera poses over pipes",
    )
    parser.add_argument("--up", nargs=3, type=float, default=[0, 0, 1], metavar=("X", "Y", "Z"))
    alignment = parser.add_mutually_exclusive_group()
    alignment.add_argument(
        "--registration",
        type=Path,
        help="Survey registration from model coordinates into the Gazebo world",
    )
    alignment.add_argument(
        "--opf-scene",
        type=Path,
        help="Trained OPF scene manifest with its survey frame and normalization",
    )
    alignment.add_argument(
        "--survey-scene",
        type=Path,
        help="Photo Gaussian manifest in the laser world's metric calibration",
    )
    parser.add_argument(
        "--survey-world",
        type=Path,
        help="Metric laser geometry receipt for the live inspection camera",
    )
    parser.add_argument(
        "--detail-layer",
        type=Path,
        help="Photographed metric surface Gaussians to composite over the survey scene",
    )
    parser.add_argument(
        "--detail-world", type=Path, help="Native world used to sample an OPF facade detail layer"
    )
    parser.add_argument(
        "--mesh-offset", type=Path, help="Publisher's XYZ survey offset for the Gazebo mesh"
    )
    parser.add_argument(
        "--world-sha256",
        help=(
            "Bind the Gaussian file used with a surveyed registration or in the package world frame"
        ),
    )
    parser.add_argument("--animation", action="store_true", help="Save the sampled path as a WebP")
    args = parser.parse_args()
    if bool(args.opf_scene) != bool(args.mesh_offset):
        parser.error("--opf-scene and --mesh-offset must be supplied together")
    if bool(args.survey_scene) != bool(args.survey_world) or (
        args.survey_scene and not args.gazebo_stdio
    ):
        parser.error("--survey-scene and --survey-world are paired options for the live camera")
    if args.detail_world and not (args.opf_scene and args.detail_layer and args.gazebo_stdio):
        parser.error("--detail-world needs a calibrated OPF camera and a metric facade layer")
    if args.detail_layer and not (args.survey_scene or args.detail_world):
        parser.error("--detail-layer needs a calibrated metric scene")
    if args.gazebo_stdio:
        scene = args.opf_scene or args.survey_scene
        if bool(scene) == bool(args.world_sha256) or args.camera_path or args.output:
            parser.error(
                "Bind the live Gaussian asset to its scene or world SHA-256 and supply "
                "poses on stdin"
            )
        serve_camera(
            args.ply,
            scene,
            args.mesh_offset,
            args.registration,
            args.world_sha256,
            args.survey_world,
            args.detail_layer,
            args.detail_world,
        )
    elif args.camera_path and args.output:
        benchmark(
            args.ply,
            args.camera_path,
            args.output,
            args.up,
            args.registration,
            args.animation,
            args.opf_scene,
            args.mesh_offset,
        )
    else:
        parser.error("Provide camera_path and output for the offline camera benchmark")
