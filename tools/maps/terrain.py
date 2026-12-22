"""Distil eroded radial landforms for the offline WebGL mesh generator."""

import argparse
import json
from pathlib import Path

import torch
from torch import nn


def basins(n, device):
    # Periodic in azimuth. A single summit and a common foot make the decoder
    # independent of a particular mesh resolution or tessellation.
    x = torch.arange(64, device=device)[None, None, :] * (torch.pi / 32)
    y = torch.linspace(0, 1, 25, device=device)[None, :, None]
    style = torch.randn(n, 8, device=device).clamp(-2, 2)
    a, b, c, d, e, f, g, k = style[:, :, None, None].unbind(1)
    slopes = .17 * (x * 2 + a + y).cos() + .09 * (x * 3 + b - y).sin()
    slopes += .07 * (x * 5 + c + y * d).cos() + .07 * e + .08 * (x + k).sin()
    slopes += .042 * torch.tanh(3 * (y * 18 + f + slopes * 6).sin())
    shoulders = (torch.pi * y).sin()
    h = (.5 - .5 * (torch.pi * y).cos() + shoulders * slopes).clamp(.0, 1.18)
    # Orographic precipitation varies with both windward slope and basin.
    # Vary sediment cohesion independently so cliffs and soft foothills coexist.
    rain = (.008 + .004 * (g + x).cos()) * (1 + .32 * k.tanh())
    cohesion = .05 + .024 * a.tanh()
    water = torch.zeros_like(h)
    # Route rainfall down the steepest slopes. Thermal relaxation moves
    # loose sediment into gullies. Do not wrap the radial axis.
    for _ in range(48):
        head = h + water
        drops = torch.stack([head - head.roll(i, j) for i, j in
                             [(1, 1), (-1, 1), (1, 2), (-1, 2)]]).relu()
        drops[0, :, 0] = 0
        drops[1, :, -1] = 0
        out = water * drops / drops.sum(0).clamp_min(.001)
        water = rain + .92 * (out[0].roll(-1, 1) + out[1].roll(1, 1)
                              + out[2].roll(-1, 2) + out[3].roll(1, 2))
        water[:, 0] = 0
        h = h - .15 * shoulders * water.sqrt() * drops.amax(0)
        diff = h.roll(1, 2) + h.roll(-1, 2) + h.roll(1, 1) + h.roll(-1, 1) - 4 * h
        h = (h + cohesion * shoulders * diff).clamp(0, 1.2)
    # One common summit, including on steep asymmetric slopes. The last
    # rings must approach the apex continuously at every mesh resolution.
    rim = ((y - .78) / .22).clamp(0, 1)
    h = torch.lerp(h, torch.ones_like(h), rim.square() * (3 - 2 * rim))
    # Train a small implicit network. Conditioning codes are learned with
    # the surface, and reused for the same mountain at all distances.
    coords = torch.cat([t.expand(1, 25, 64) for t in [
        y * 2 - 1, (y * 6).sin(), (y * 12).cos(),
        *[fn(x * m) for m in (1, 2, 3, 5, 8) for fn in (torch.cos, torch.sin)]
    ]]).flatten(1).T
    return style, coords, h.flatten(1)


def train(dest, steps):
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(8123)
    torch.set_float32_matmul_precision("high")
    style, xy, z = basins(96, device)
    codes = nn.Parameter(style)
    net = nn.Sequential(nn.Linear(21, 48), nn.Tanh(), nn.Linear(48, 32), nn.Tanh(),
                        nn.Linear(32, 1)).to(device)
    opt = torch.optim.Adam([*net.parameters(), codes], lr=.004)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, eta_min=.00015)
    test = torch.rand_like(z) < .12
    pool = (~test).nonzero()
    # Only train finite differences when both endpoints are in the fit set.
    neighbour = torch.arange(z.size(1), device=device)
    across = neighbour - neighbour % 64 + (neighbour + 1) % 64
    up = (neighbour + 64).clamp_max(z.size(1) - 1)
    up = torch.where(neighbour >= 24 * 64, neighbour, up)
    for step in range(steps):
        i, j = pool[torch.randint(len(pool), (4096,), device=device)].T
        other = (across if step % 2 else up)[j]
        other = torch.where(test[i, other], j, other)
        features = torch.cat([xy[j], xy[other]])
        pred = net(torch.cat([features, codes[i].repeat(2, 1)], dim=1)).flatten()
        first, second = pred.chunk(2)
        error = first - z[i, j]
        slope_error = second - z[i, other] - error
        loss = error.square().mean() + .7 * slope_error.square().mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        schedule.step()
    with torch.no_grad():
        i, j = test.nonzero().T
        x = torch.cat([xy[j], codes[i].mul(4096).round() / 4096], dim=1)
        layers = []
        for m in net:
            if isinstance(m, nn.Linear):
                w = torch.cat([m.weight, m.bias[:, None]], dim=1).mul(4096).round()
                layers.append(w.int().tolist())
                x = nn.functional.linear(x, w[:, :-1] / 4096, w[:, -1] / 4096)
            else:
                x = m(x)
        error = (x.flatten() - z[i, j]).abs().mean().item()
        print(device, "held-out vertices", len(i), "normalized MAE", error)
        if not error < .06:
            raise RuntimeError("Terrain reconstruction error too large")
        data = {"codes": codes.mul(4096).round().int().tolist(), "layers": layers}
        dest.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--steps", type=int, default=14000)
    args = parser.parse_args()
    train(args.dest, args.steps)
