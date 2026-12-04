"""Compare the appearance-only model and the measured detail at identical held-out poses."""

import argparse
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np
import torch
from gsplat import rasterization
from PIL import Image, ImageDraw


def psnr(output, reference):
    error = np.mean((output.astype("f4") - reference.astype("f4")) ** 2)
    return float(10 * np.log10(255**2 / max(1.0e-8, error)))


def ssim(image, target):
    a, b = (cv2.cvtColor(value, cv2.COLOR_RGB2GRAY).astype("f4") / 255 for value in (image, target))

    def smooth(values):
        return cv2.GaussianBlur(values, (11, 11), 1.5)

    ma, mb = smooth(a), smooth(b)
    ratio = ((2 * ma * mb + 0.01**2) * (2 * (smooth(a * b) - ma * mb) + 0.03**2)) / (
        (ma**2 + mb**2 + 0.01**2) * (smooth(a * a) + smooth(b * b) - ma**2 - mb**2 + 0.03**2)
    )
    return float(ratio[5:-5, 5:-5].mean())


@torch.inference_mode()
def compare(base, surface, photos, output):
    spec = importlib.util.spec_from_file_location(
        "ply_camera", Path(__file__).with_name("benchmark-ply.py")
    )
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)
    scene = json.loads(base.with_suffix(".json").read_bytes())
    cloud = renderer.load_cloud(base)
    detail = renderer.load_survey_layer(surface, scene)
    output.mkdir(parents=True, exist_ok=True)
    scores = []
    for i, v in enumerate(view for view in scene["views"] if view["split"] == "test"):
        with Image.open(photos / v["name"]) as image:
            w, h = image.size
            for mode in ("view", "detail"):
                K = np.asarray(v["K"]).copy()
                if mode == "view":
                    target = image.resize(((w + 3) // 4, (h + 3) // 4), Image.Resampling.LANCZOS)
                    K[0] *= target.width / w
                    K[1] *= target.height / h
                else:
                    x, y = (w - 1024) // 2, (h - 1024) // 2
                    target = image.crop((x, y, x + 1024, y + 1024))
                    K[0, 2] -= x
                    K[1, 2] -= y
                params = dict(
                    viewmats=torch.tensor([v["w2c"]], dtype=torch.float32, device="cuda"),
                    Ks=torch.as_tensor(K[None], dtype=torch.float32, device="cuda"),
                    width=target.width,
                    height=target.height,
                    packed=True,
                    near_plane=0.001,
                    far_plane=1.0e4,
                    rasterize_mode="antialiased",
                )
                photo, alpha, _ = rasterization(**cloud, **params, render_mode="RGB+ED")
                front, coverage, _ = rasterization(**detail, **params, render_mode="RGB+ED")
                refined, _ = renderer.blend_survey_detail(photo, front, coverage, alpha)

                def pixels(value):
                    return (value[0].clamp(0, 1).cpu().numpy() * 255).round().astype("u1")

                before, after = pixels(photo[..., :3]), pixels(refined)
                reference = np.asarray(target)
                scores.append(
                    dict(
                        image=v["name"],
                        mode=mode,
                        before=psnr(before, reference),
                        after=psnr(after, reference),
                        ssim_before=ssim(before, reference),
                        ssim_after=ssim(after, reference),
                    )
                )
                if mode == "view":
                    Image.fromarray(after).save(output / f"view-{i}.jpg", quality=96)
                if i in (2, 5) and mode == "detail":
                    panel = Image.new("RGB", (3 * 1024, 1056), "#212327")
                    caption = ImageDraw.Draw(panel)
                    for j, (arr, title) in enumerate(
                        (
                            (before, "Photo Gaussians"),
                            (after, "With measured surface"),
                            (reference, "Held-out photograph"),
                        )
                    ):
                        panel.paste(Image.fromarray(arr), (j * 1024, 32))
                        caption.text((j * 1024 + 10, 10), title, fill="white")
                    panel.save(output / f"detail-{i}.jpg", quality=97)
    mean = {
        mode: {
            key: float(np.mean([row[key] for row in scores if row["mode"] == mode]))
            for key in ("before", "after", "ssim_before", "ssim_after")
        }
        for mode in ("view", "detail")
    }
    (output / "evaluation.json").write_text(
        json.dumps(
            dict(
                views=scores,
                mean=mean,
                base_sha256=scene["sha256"],
                detail_sha256=json.loads(surface.with_suffix(".json").read_bytes())["sha256"],
                crop="1024px native central square",
                background="black",
            ),
            indent=2,
        )
    )
    print(mean, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("base", "surface", "photos", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    args = parser.parse_args()
    compare(args.base, args.surface, args.photos, args.output)
