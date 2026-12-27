"""Train a photo-derived Gaussian scene with gsplat 1.5.3 on one GPU.

Uses calibrated COLMAP pinhole images, a fixed held-out color split, and native
pixel crops after whole-view training. This is offline scene preparation; the
output does not establish metric scale, collision geometry or flight readiness.
The optimization follows gsplat's Apache-2.0 simple_trainer / MCMC example:
https://github.com/nerfstudio-project/gsplat/tree/v1.5.3/examples
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import random
import time
import zipfile
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from scipy.spatial import cKDTree


def write_json(path, value):
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(value, indent=2) + "\n")
    staged.replace(path)


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class PhotoScene:
    def __init__(self, root, image_cache=24):
        self.root = Path(root)
        self.image = functools.lru_cache(maxsize=image_cache)(self._read_image)
        receipt = json.loads((self.root / "source.json").read_text())
        if not receipt["complete"]:
            raise ValueError("The photo source has not finished downloading")
        scale_path = self.root / "scale.json"
        if (
            scale_path.exists()
            and json.loads(scale_path.read_text()).get("status")
            == "inconsistent_camera_observations"
        ):
            raise ValueError(

                    "Source camera poses disagree with observed markers; repair "
                    "calibration before training"

            )
        definition = receipt.get("definition", {})
        self.image_folder = definition.get("images", "images")
        self.archive = None
        if "archive" in definition:
            name = definition["archive"]
            if (Path(name).name != name or not name.endswith(".zip")
                    or Path(self.image_folder).anchor or ".." in Path(self.image_folder).parts):
                raise ValueError("Invalid linked photo source")
            with zipfile.ZipFile(self.root.parent / name) as bundle:
                binding = hashlib.sha256()
                prefix = self.image_folder.split("/")[0] + "/"
                for entry in bundle.infolist():
                    if entry.filename.startswith(prefix):
                        record = [entry.filename, entry.file_size, entry.CRC]
                        binding.update(json.dumps(record).encode())
                if binding.hexdigest() != definition["index"]:
                    raise ValueError("Linked scene changed, prepare the camera block again")
            self.archive = zipfile.ZipFile(self.root.parent / name)
        if "calibrated_views" in definition:
            self.views = json.loads((self.root / definition["calibrated_views"]).read_bytes())
            for view in self.views:
                view["K"] = np.asarray(view["K"], dtype=np.float64)
                view["w2c"] = np.asarray(view["w2c"], dtype=np.float64)
            with np.load(self.root / definition["seed_points"]) as seed:
                positions, colors = seed["positions"], seed["colors"]
        else:
            self.views, positions, colors = self._colmap_inputs(definition)
        if any(Path(v["name"]).anchor or ".." in Path(v["name"]).parts for v in self.views):
            raise ValueError("Invalid photograph path")
        if receipt.get("registered_views", len(self.views)) != len(self.views) or receipt.get(
            "seed_points", len(positions)
        ) != len(positions):
            raise ValueError("Reconstruction differs from selected camera and point counts")
        centers = np.array([np.linalg.inv(v["w2c"])[:3, 3] for v in self.views])
        self.center = centers.mean(0)
        self.radius = float(np.linalg.norm(centers - self.center, axis=1).max())
        if not self.radius > 0 or not math.isfinite(self.radius):
            raise ValueError("Calibrated views require a finite, non-zero baseline")
        for view in self.views:
            c2w = np.linalg.inv(view["w2c"])
            c2w[:3, 3] = (c2w[:3, 3] - self.center) / self.radius
            view["w2c"] = np.linalg.inv(c2w).astype(np.float32)
        self.points = ((positions - self.center) / self.radius).astype(np.float32)
        self.colors = colors.astype(np.float32) / 255

    def _colmap_inputs(self, definition):
        import pycolmap

        reconstruction = pycolmap.Reconstruction(
            str(self.root / definition.get("reconstruction", "sparse/0"))
        )
        images = sorted(reconstruction.images.values(), key=lambda im: im.name)
        views = []
        for index, im in enumerate(images):
            camera = reconstruction.cameras[im.camera_id]
            if camera.model.name not in ("PINHOLE", "SIMPLE_PINHOLE"):
                raise ValueError("Undistort the source photos before training")
            matrix = np.eye(4)
            matrix[:3] = im.cam_from_world().matrix()
            views.append(
                {
                    "name": im.name,
                    "w2c": matrix,
                    "K": camera.calibration_matrix(),
                    "size": [camera.width, camera.height],
                    "split": "test" if index % 8 == 0 else "train",
                }
            )
        points = list(reconstruction.points3D.values())
        return views, np.array([p.xyz for p in points]), np.array([p.color for p in points])

    def _read_image(self, name, factor):
        base = zipfile.Path(self.archive) if self.archive is not None else self.root
        original = base / self.image_folder / name
        reduced = base / f"{self.image_folder}_{factor}" / name
        path = reduced if factor != 1 and reduced.exists() else original
        with path.open("rb") as fp, Image.open(fp) as source:
            image = source.convert("RGB")
            if factor != 1 and path == original:
                image = image.resize(
                    (math.ceil(image.width / factor), math.ceil(image.height / factor)),
                    Image.Resampling.LANCZOS,
                )
            return np.asarray(image).copy()

    def pixels(self, view, factor, crop=None):
        image = self.image(view["name"], factor)
        height, width = image.shape[:2]
        K = view["K"].copy()
        K[0] *= width / view["size"][0]
        K[1] *= height / view["size"][1]
        if crop is not None:
            x, y, width, height = crop
            image = image[y : y + height, x : x + width]
        return (
            torch.from_numpy(image.copy()).cuda().float() / 255,
            torch.tensor(K, dtype=torch.float32, device="cuda"),
        )


def ssim(a, b):
    # Gaussian-window SSIM, evaluated without zero-padded borders.
    a, b = a.permute(2, 0, 1)[None], b.permute(2, 0, 1)[None]
    x = torch.arange(-5, 6, device=a.device, dtype=a.dtype)
    window = torch.exp(-x.square() / (2 * 1.5**2))
    window /= window.sum()
    kernel = (window[:, None] * window[None, :]).expand(3, 1, 11, 11).contiguous()
    joined = torch.cat([a, b, a * a, b * b, a * b], dim=0)
    ma, mb, aa, bb, ab = F.conv2d(joined, kernel, groups=3).split(1)
    score = (
        (2 * ma * mb + 0.01**2)
        * (2 * (ab - ma * mb) + 0.03**2)
        / ((ma * ma + mb * mb + 0.01**2) * (aa - ma * ma + bb - mb * mb + 0.03**2))
    )
    return score.mean()


def initial_splats(scene):
    distances = cKDTree(scene.points).query(scene.points, k=4, workers=4)[0][:, 1:]
    scale = np.sqrt(np.mean(distances**2, axis=1)).clip(1e-7)
    count = len(scale)
    colors = np.zeros((count, 16, 3), dtype=np.float32)
    colors[:, 0] = (scene.colors - 0.5) / 0.28209479177387814
    values = {
        "means": scene.points,
        "scales": np.repeat(np.log(scale)[:, None], 3, axis=1),
        "quats": np.random.random((count, 4)).astype(np.float32),
        "opacities": np.full(count, math.log(0.1 / 0.9), np.float32),
        "sh0": colors[:, :1],
        "shN": colors[:, 1:],
    }
    return {k: torch.as_tensor(v, dtype=torch.float32, device="cuda") for k, v in values.items()}


def render(splats, view, K, width, height, degree=3, crop=None):
    from gsplat import rasterization
    from gsplat.cuda._wrapper import (
        fully_fused_projection,
        isect_offset_encode,
        isect_tiles,
        rasterize_to_pixels,
        spherical_harmonics,
    )

    if crop is None:
        return rasterization(
            means=splats["means"],
            quats=splats["quats"],
            scales=splats["scales"].exp(),
            opacities=splats["opacities"].sigmoid(),
            colors=torch.cat([splats["sh0"], splats["shN"]], dim=1),
            viewmats=torch.tensor(view["w2c"][None], device="cuda"),
            Ks=K[None],
            width=width,
            height=height,
            sh_degree=degree,
            packed=True,
            near_plane=0.001,
            far_plane=1e4,
            rasterize_mode="antialiased",
        )
    # Project against the FULL sensor before clipping. Passing a cropped K and
    # smaller sensor into perspective projection changes gsplat's FoV covariance
    # clamp, creating a different footprint and seams between training patches.
    viewmat = torch.tensor(view["w2c"][None], device="cuda")
    opacity = splats["opacities"].sigmoid()
    _, camera_ids, ids, radii, xy, depths, conics, compensation = fully_fused_projection(
        splats["means"],
        None,
        splats["quats"],
        splats["scales"].exp(),
        viewmat,
        K[None],
        width,
        height,
        packed=True,
        near_plane=0.001,
        far_plane=1e4,
        calc_compensations=True,
        opacities=opacity,
    )
    x, y, width, height = crop
    xy = xy - xy.new_tensor([x, y])
    center = torch.inverse(viewmat)[0, :3, 3]
    sh = torch.cat([splats["sh0"][ids], splats["shN"][ids]], dim=1)
    colors = (
        spherical_harmonics(
            degree, splats["means"][ids] - center, sh, masks=(radii > 0).all(dim=-1)
        )
        .add(0.5)
        .clamp_min(0)
    )
    opacity = opacity[ids] * compensation
    tile_width, tile_height = math.ceil(width / 16), math.ceil(height / 16)
    _, intersections, flattened = isect_tiles(
        xy,
        radii,
        depths,
        16,
        tile_width,
        tile_height,
        packed=True,
        n_images=1,
        image_ids=camera_ids,
        gaussian_ids=ids,
    )
    offsets = isect_offset_encode(intersections, 1, tile_width, tile_height)
    rgb, alpha = rasterize_to_pixels(
        xy, conics, colors, opacity, width, height, 16, offsets, flattened, packed=True
    )
    return rgb, alpha, {"means2d": xy, "gaussian_ids": ids}


@torch.no_grad()
def evaluate(splats, scene, output, step, native=False):
    results = []
    views = [v for v in scene.views if v["split"] == "test"]
    factor = 1 if native else 4
    # Full-resolution validation uses every pixel, tiled only to bound VRAM.
    for index, view in enumerate(views):
        actual = scene.image(view["name"], factor)
        height, width = actual.shape[:2]
        predicted = np.zeros_like(actual)
        squared_error = 0.0
        tile = 768 if native else max(width, height)
        for y in range(0, height, tile):
            for x in range(0, width, tile):
                w, h = min(tile, width - x), min(tile, height - y)
                pixels, K = scene.pixels(view, factor, (x, y, w, h))
                rgb = render(splats, view, K, width, height, crop=(x, y, w, h) if native else None)[
                    0
                ][0].clamp(0, 1)
                squared_error += (rgb - pixels).square().sum().item()
                predicted[y : y + h, x : x + w] = (rgb.cpu().numpy() * 255).round().astype(np.uint8)
        psnr = -10 * math.log10(max(1e-12, squared_error / (width * height * 3)))
        results.append({"image": view["name"], "psnr": psnr, "width": width, "height": height})
        if index < 3 or native:
            Image.fromarray(predicted).save(output / f"heldout-{index:02d}.png")
        print(f"Eval {step}: {index + 1}/{len(views)} {psnr:.3f} dB", flush=True)
    report = {
        "step": step,
        "native_resolution": native,
        "views": results,
        "mean_psnr": float(np.mean([v["psnr"] for v in results])),
        "scope": "Held-out RGB views; publisher geometry can include held-out views",
        "flight_qualified": False,
        "installed_sensor_connected": False,
    }
    write_json(output / ("native-evaluation.json" if native else "evaluation.json"), report)
    return report


@torch.no_grad()
def midpoint(args):
    """Render between adjacent cameras of a single registered video shot."""
    from scipy.spatial.transform import Rotation, Slerp

    scene = PhotoScene(args.source, args.image_cache)
    i = len(scene.views) // 2
    if i == 0:
        raise ValueError("Two registered cameras are required")
    left, right = scene.views[i - 1 : i + 1]
    if left["size"] != right["size"] or not np.allclose(left["K"], right["K"]):
        raise ValueError("Use a single shot with shared camera intrinsics")
    poses = np.linalg.inv(np.stack([left["w2c"], right["w2c"]])).astype(float)
    if np.linalg.norm(poses[1, :3, 3] - poses[0, :3, 3]) < 1e-6:
        raise ValueError("No measurable camera baseline")
    pose = np.eye(4)
    pose[:3, :3] = Slerp([0, 1], Rotation.from_matrix(poses[:, :3, :3]))(0.5).as_matrix()
    pose[:3, 3] = poses[:, :3, 3].mean(axis=0)
    view = dict(left, w2c=np.linalg.inv(pose).astype(np.float32))
    # The optimizer state includes NumPy RNG data. As with --resume, only
    # open a trusted local trainer checkpoint, never an imported map package.
    saved = torch.load(args.output / "checkpoint.pt", map_location="cuda", weights_only=False)
    if saved["source_sha256"] != file_sha256(args.source / "source.json"):
        raise ValueError("Checkpoint source differs from the current photo receipt")
    w, h = view["size"]
    width = min(1536, w)
    height = round(h * width / w)
    intrinsics = view["K"].copy()
    intrinsics[0] *= width / w
    intrinsics[1] *= height / h
    K = torch.as_tensor(intrinsics, dtype=torch.float32, device="cuda")
    rgb = render(saved["splats"], view, K, width, height)[0][0]
    Image.fromarray((rgb.clamp(0, 1) * 255).byte().cpu().numpy()).save(args.output / "midpoint.png")
    print(f"Interpolated camera between {left['name']} and {right['name']}")


def train(args):
    from gsplat import export_splats
    from gsplat.strategy import MCMCStrategy

    torch.set_num_threads(4)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    scene = PhotoScene(args.source, args.image_cache)
    checkpoint = output / "checkpoint.pt"
    saved = torch.load(checkpoint, map_location="cuda", weights_only=False) if args.resume else None
    values = saved["splats"] if saved else initial_splats(scene)
    splats = torch.nn.ParameterDict({k: torch.nn.Parameter(v) for k, v in values.items()})
    rates = {
        "means": 1.6e-4,
        "scales": 5e-3,
        "quats": 1e-3,
        "opacities": 5e-2,
        "sh0": 2.5e-3,
        "shN": 2.5e-3 / 20,
    }
    optimizers = {k: torch.optim.Adam([v], lr=rates[k], eps=1e-15) for k, v in splats.items()}
    start = saved["step"] + 1 if saved else 0
    if saved:
        for k, optimizer in optimizers.items():
            optimizer.load_state_dict(saved["optimizers"][k])
        torch.set_rng_state(saved["torch_rng"].cpu())
        torch.cuda.set_rng_state(saved["cuda_rng"].cpu())
        np.random.set_state(saved["numpy_rng"])
        random.setstate(saved["python_rng"])
    refine_until = args.steps - 5000 if args.refine_until is None else args.refine_until
    strategy = MCMCStrategy(cap_max=args.max_gaussians, refine_stop_iter=refine_until)
    strategy.check_sanity(splats, optimizers)
    state = strategy.initialize_state()
    source_hash = hashlib.sha256((args.source / "source.json").read_bytes()).hexdigest()
    reference = json.loads((args.source / "source.json").read_bytes()).get("reference_frame")
    description = {
        "source": str(args.source.resolve()),
        "source_sha256": source_hash,
        "representation": "photo_trained_gaussians",
        "gsplat": "1.5.3",
        "coordinate_frame": "opf-normalized" if reference else "colmap-normalized",
        "units": "metres before normalization" if reference else "arbitrary source scale",
        "coordinates": "normalized OPF canonical frame"
        if reference
        else "normalized COLMAP world, metric scale unknown",
        "source_reference_frame": reference,
        "source_center": scene.center.tolist(),
        "source_radius": scene.radius,
        "views": [{**v, "K": v["K"].tolist(), "w2c": v["w2c"].tolist()} for v in scene.views],
        "settings": {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
        "flight_qualified": False,
        "installed_sensor_connected": False,
    }
    if saved and saved["source_sha256"] != source_hash:
        raise ValueError("Checkpoint source differs from the current photo receipt")
    # MCMC replaces tensors during densification. Do not retain the resumed
    # checkpoint's old GPU tensors after the optimizers have adopted their state.
    del saved, values
    write_json(output / "scene.json", description)
    train_views = [v for v in scene.views if v["split"] == "train"]
    started = time.monotonic()

    def save(step):
        staged = checkpoint.with_suffix(".tmp")
        torch.save(
            {
                "step": step,
                "splats": splats.state_dict(),
                "source_sha256": source_hash,
                "optimizers": {k: v.state_dict() for k, v in optimizers.items()},
                "torch_rng": torch.get_rng_state(),
                "cuda_rng": torch.cuda.get_rng_state(),
                "numpy_rng": np.random.get_state(),
                "python_rng": random.getstate(),
            },
            staged,
        )
        staged.replace(checkpoint)

    for step in range(start, args.steps):
        view = random.choice(train_views)
        native = step >= args.native_start and step % 4 != 0
        factor = 1 if native else 4
        crop = None
        if native:
            width, height = view["size"]
            edge = min(args.crop, width, height)
            crop = (
                random.randrange(width - edge + 1),
                random.randrange(height - edge + 1),
                edge,
                edge,
            )
        pixels, K = scene.pixels(view, factor, crop)
        height, width = scene.image(view["name"], factor).shape[:2]
        degree = min(3, step // 1000)
        rendered, _, info = render(splats, view, K, width, height, degree, crop=crop)
        rgb = rendered[0]
        loss = 0.8 * F.l1_loss(rgb, pixels) + 0.2 * (1 - ssim(rgb, pixels))
        loss = (
            loss
            + 0.01 * splats["opacities"].sigmoid().mean()
            + 0.01 * splats["scales"].exp().mean()
        )
        loss.backward()
        lr = rates["means"] * 0.01 ** (step / args.steps)
        optimizers["means"].param_groups[0]["lr"] = lr
        for optimizer in optimizers.values():
            optimizer.step()
            optimizer.zero_grad(set_to_none=True)
        strategy.step_post_backward(splats, optimizers, state, step, info, lr=lr)
        if step % 100 == 0:
            progress = {
                "step": step,
                "steps": args.steps,
                "gaussians": len(splats["means"]),
                "loss": loss.item(),
                "native_pixel_crops": step >= args.native_start,
                "sampling": "75% native crops, 25% complete views"
                if step >= args.native_start
                else "complete views",
                "elapsed_seconds": time.monotonic() - started,
                "gpu_peak_gib": torch.cuda.max_memory_allocated() / 1024**3,
            }
            write_json(output / "progress.json", progress)
            print(json.dumps(progress), flush=True)
        if (step + 1) % args.save_every == 0 or step + 1 == args.steps:
            save(step)
        if (step + 1) in (1000, 7000, args.steps):
            evaluate(splats, scene, output, step)
    evaluate(splats, scene, output, args.steps - 1, native=True)
    export_splats(
        **{k: splats[k].detach() for k in splats}, format="ply", save_to=str(output / "scene.ply")
    )
    description.update(
        {
            "complete": True,
            "gaussians": len(splats["means"]),
            "sha256": file_sha256(output / "scene.ply"),
        }
    )
    write_json(output / "scene.json", description)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=40000)
    parser.add_argument("--native-start", type=int, default=10000)
    parser.add_argument("--crop", type=int, default=1024)
    parser.add_argument("--max-gaussians", type=int, default=2000000)
    parser.add_argument(
        "--refine-until",
        type=int,
        help="Last densification interval for a shorter block training run",
    )
    parser.add_argument("--image-cache", type=int, default=24)
    parser.add_argument("--save-every", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--midpoint", action="store_true",
                        help="Render a trusted local video checkpoint without retraining")
    parser.add_argument(
        "--surface", type=Path, help="Fit appearance on the measured Gaussian surface"
    )
    parser.add_argument(
        "--appearance-prior",
        type=Path,
        help="Continue fitting colours on the identical measured surface",
    )
    parser.add_argument(
        "--mesh-offset", type=Path, help="Original survey mesh offset for OPF registration"
    )
    parser.add_argument("--appearance-epochs", type=int, default=2)
    args = parser.parse_args()
    if args.midpoint:
        if args.surface or args.appearance_prior or args.resume:
            parser.error("--midpoint is a separate render operation")
        midpoint(args)
    elif args.surface:
        if not args.mesh_offset or args.appearance_epochs < 1:
            parser.error("Surface fitting requires a survey offset and at least one training epoch")
        from surface_appearance import fit_surface

        fit_surface(
            PhotoScene(args.source, args.image_cache),
            args.source,
            args.surface,
            args.mesh_offset,
            args.output,
            args.appearance_epochs,
            args.seed,
            args.appearance_prior,
        )
    else:
        if args.appearance_prior:
            parser.error("--appearance-prior requires --surface")
        train(args)
