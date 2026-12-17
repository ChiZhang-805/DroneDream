"""Short local displacements from synchronized simulator RGB, depth and inertial attitude.

The starting position is explicitly native. Neither the local window nor its
velocity is an independent global observation for EKF fusion.
"""
import math

import numpy as np

from .quaternion import rotate_vectors

_PATCH = np.array([(i, j) for i in (-3, 0, 3) for j in (-3, 0, 3)]
                  + [(-1, -1), (1, -1), (-1, 1), (1, 1)])
_SEARCH = np.array([(x, y) for x in range(-5, 6) for y in range(-5, 6)])


def _patch(image, xy):
    # Both search centres have a ten-pixel guard. A single linear gather
    # avoids allocating two additional index grids per match.
    width = image.shape[1]
    base = xy[..., 1]*width + xy[..., 0]
    return image.ravel()[base[..., None] + (_PATCH[:, 1]*width + _PATCH[:, 0])]


def _match(a, b, xy, center):
    """Two-dimensional corners, photometric error and a distinct second minimum."""
    patch = _patch(a, xy)
    grid = center[:, None, :] + _SEARCH
    error = np.abs(_patch(b, grid) - patch[:, None, :]).sum(axis=2, dtype=np.int32)
    k = error.argmin(axis=1)
    row = np.arange(len(k))
    best = error[row, k]
    error[row, k] = 1_000_000
    ok = (best < 13*18) & (best+12 < .95*error.min(axis=1))
    return grid[row, k], ok


def _xyz(xy, depth, focal, center, ratio, bounds):
    uv = (center-xy) / focal
    # Pixel centres, two independent focal lengths. Measured depth is axial.
    i, j = np.rint((np.array(depth.shape[::-1])-1)*.5 - uv*ratio).astype(int).T
    valid = (i >= 0) & (i < depth.shape[1]) & (j >= 0) & (j < depth.shape[0])
    z = depth[j.clip(0, depth.shape[0]-1), i.clip(0, depth.shape[1]-1)]
    valid &= np.isfinite(z) & (z > bounds[0]) & (z < bounds[1] - .001)
    return np.c_[np.ones(len(xy)), uv] * np.where(valid, z, 0.)[:, None], valid


def _corners(a, block=12, threshold=8):
    # Rank corners in each region by the weaker of the two gradient axes.
    p = a[2:-2:2, 2:-2:2]
    dx = np.abs(a[2:-2:2, 4::2]-p)
    dy = np.abs(a[4::2, 2:-2:2]-p)
    score = np.minimum(dx, dy)
    rows, cols = (score.shape[0]//block)*block, (score.shape[1]//block)*block
    if not rows or not cols:
        return None
    blocks = score[:rows, :cols].reshape(rows//block, block, cols//block, block)
    bins = blocks.transpose(0, 2, 1, 3).reshape(-1, block*block)
    k = bins.argmax(axis=1)
    y, x = np.divmod(np.arange(len(k)), cols//block)
    xy = 2 + 2*np.c_[x*block + k%block, y*block + k//block]
    xy = xy[bins.max(axis=1) >= threshold]
    if len(xy) < 6:
        return None
    return xy if len(xy) <= 200 else xy[np.linspace(0, len(xy)-1, 200, dtype=int)]


def bearing(a, b, rotation_a, rotation_b, focal):
    """Horizontal camera travel from parallax only. No depth or scale claim."""
    h, w = a.shape
    center = np.array([w-1, h-1])*.5
    xy = _corners(a, block=8, threshold=6)
    if xy is None:
        return None
    rays = np.c_[np.ones(len(xy)), (center-xy)/focal] @ rotation_a @ rotation_b.T
    slope = rays[:, 1:] / np.maximum(.1, rays[:, :1])
    expected = center - focal*slope
    valid = (rays[:, 0] > .2) & (xy >= 10).all(1) & (xy < [w-10, h-10]).all(1)
    valid &= (expected >= 10).all(1) & (expected < [w-11, h-11]).all(1)
    if valid.sum() < 8:
        return None
    xy, slope, expected = xy[valid], slope[valid], expected[valid]
    to, good = _match(a, b, xy, np.rint(expected).astype(int))
    back, reverse = _match(b, a, to, xy)
    shift = to - expected
    size = np.linalg.norm(shift, axis=1)
    mask = good & reverse & (back == xy).all(axis=1) & (size >= .85)
    if mask.sum() < 8:
        return None
    slope, xy = slope[mask], xy[mask]
    observed = shift[mask]/size[mask, None]
    # Project unit horizontal directions onto the rotation-compensated
    # image. Unknown depths scale each vector, never reverse it.
    dirs = np.arange(72)*(math.pi/36)
    vectors = np.c_[np.cos(dirs), np.sin(dirs)]
    local = vectors @ rotation_b[:, :2].T
    projected = local[None, :, 1:] - slope[:, None, :]*local[None, :, :1]
    norm = np.linalg.norm(projected, axis=2)
    score = (projected*observed[:, None, :]).sum(2)/np.maximum(.08, norm)
    votes = np.maximum(0., score-.85).sum(0)
    k = int(votes.argmax())
    agree = score[:, k] >= .90
    if agree.sum() < max(8, .62*len(xy)):
        return None
    if np.any(np.ptp(xy[agree], axis=0) < np.array([w*.22, h*.12])):
        return None
    rivals = (vectors @ vectors[k]) < math.cos(math.radians(35))
    if votes[rivals].max() > votes[k]*.91:
        return None
    return vectors[k], int(agree.sum())


def travel_hint(first, second, focal):
    """Cross-check optical direction against measured camera displacement.

    No metre scale, map correction or independent velocity is inferred here.
    """
    stamp, frame, origin, rotation = first
    now, current, position, attitude = second
    if (not 100_000_000 <= now-stamp <= 480_000_000 or frame.shape != current.shape
            or frame.dtype != np.int16 or current.dtype != np.int16):
        return None
    delta = position-origin
    distance = np.linalg.norm(delta[:2])
    if not (.045 <= distance <= 2. and abs(delta[2]) < min(.05, .25*distance)):
        return None
    result = bearing(frame, current, rotation, attitude, focal)
    if result is None:
        return None
    unit, matches = result
    cosine = unit @ delta[:2]/distance
    if not math.cos(math.radians(25)) < cosine <= 1.000001:
        return None
    return dict(previous_ns=stamp, source_ns=now, direction_en=unit.tolist(),
                matches=matches, agreement_deg=math.degrees(math.acos(min(1., cosine))))


def displacement(old, new, focal, ratio, bounds, *, predicted=None):
    """Match both ways, undo rotation and camera lever arm, vote in ENU metres."""
    a, depth, r, lever = old
    b, current, rotation, offset = new
    h, w = a.shape
    center = np.array([w-1, h-1])*.5
    xy = _corners(a)
    if xy is None:
        return None
    source, valid = _xyz(xy, depth, focal, center, ratio, bounds)
    # Use native velocity only to place the search window, never to score
    # agreement, estimate patch depth or fill in an unmatched displacement.
    prior = 0. if predicted is None else predicted
    rotated = (source @ r + lever - offset - prior) @ rotation.T
    expected = np.rint(center - focal * rotated[:, 1:] /
                       np.maximum(.1, rotated[:, :1])).astype(int)
    valid &= (rotated[:, 0] > .2) & (xy >= 10).all(1) & (xy < [w-10, h-10]).all(1)
    valid &= (expected >= 10).all(1) & (expected < [w-10, h-10]).all(1)
    if np.count_nonzero(valid) < 6:
        return None
    source, xy, expected = source[valid][:64], xy[valid][:64], expected[valid][:64]
    to, good = _match(a, b, xy, expected)
    if good.sum() < 6:
        return None
    to, xy, source = to[good], xy[good], source[good]
    back, reverse = _match(b, a, to, xy)
    target, valid = _xyz(to, current, focal, center, ratio, bounds)
    valid &= reverse & (back == xy).all(axis=1)
    moves = (source @ r + lever - target @ rotation - offset)[valid]
    if len(moves) < 6:
        return None
    m = np.median(moves, axis=0)
    errors = np.linalg.norm(moves-m, axis=1)
    mask = errors <= .055
    if mask.sum() < max(6, len(moves)*.65):
        return None
    extent = np.ptp(xy[valid][mask], axis=0)
    if extent[0] < w*.18 or extent[1] < h*.12:
        return None
    return np.median(moves[mask], axis=0), int(mask.sum()), float(np.median(errors[mask]))


class LocalFlow:
    """One aligned colour-depth pair per source time. No route or truth input."""

    def __init__(self, frames, mount, rgb):
        self.previous = self.anchor = self.pending = None
        self.views = []
        self.mount = mount
        self.enabled = bool(rgb and mount and rgb.translation_body_m == mount.translation_body_m
                            and rgb.orientation_body_from_sensor
                            == mount.orientation_body_from_sensor
                            and frames.get("rgb_mount_verified")
                            and frames.get("depth_mount_verified"))
        if self.enabled:
            self.fovs = [frames[k]["horizontal_fov_rad"] for k in ("rgb_optics", "depth_optics")]

    def direction(self):
        """Run the optional direction check once, after critical control publication."""
        pending, self.pending = self.pending, None
        return travel_hint(*pending) if pending else None

    def update(self, images, depth, clock, scan):
        self.pending = None
        if (not self.enabled or clock is None or clock.simulation_ns is None
                or not clock.epoch or not clock.scene_sha256):
            return None
        pairs = [(msg, t) for msg, _, t in images if t and t.simulation_ns is not None
                 and t.epoch == clock.epoch and t.scene_sha256 == clock.scene_sha256
                 and t.clock_kind == clock.clock_kind == "native-simulation"
                 and abs(t.simulation_ns-clock.simulation_ns) <= 20_000_000]
        if not pairs:
            return None
        msg, t = min(pairs, key=lambda p: abs(p[1].simulation_ns-clock.simulation_ns))
        w, h = msg.width, msg.height
        if (msg.pixel_format_type != 3 or not 64 <= w <= 1280 or not 64 <= h <= 720
                or w % 2 or h % 2 or msg.step < w*3 or len(msg.data) != msg.step*h
                or depth.step < depth.width*4 or len(depth.data) != depth.step*depth.height
                or depth.width < 2 or depth.height < 2):
            self.previous = self.anchor = None
            self.views.clear()
            return None
        # Green channel only, independently of surface colour labels.
        a = np.ndarray((h, w), np.uint8, msg.data, offset=1,
                       strides=(msg.step, 3)).astype(np.int16)
        d = np.ndarray((depth.height, depth.width), "<f4", depth.data,
                       strides=(depth.step, 4)).copy()
        rotation = rotate_vectors(scan.body_orientation_world_from_body, np.eye(3))
        camera = rotate_vectors(self.mount.orientation_body_from_sensor, np.eye(3)) @ rotation
        lever = self.mount.translation_body_m
        pair = (a, d, camera, np.array([lever.x, lever.y, lever.z]) @ rotation)
        pos = scan.body_position_world_enu_m
        native = np.array([pos.x, pos.y, pos.z])
        key = (clock.epoch, clock.scene_sha256, a.shape, d.shape)
        old = self.previous
        if old and key == old[0] and (clock.simulation_ns <= old[1] or t.simulation_ns <= old[2]):
            return None
        self.previous = (key, clock.simulation_ns, t.simulation_ns, pair, native)
        self.anchor, anchor = None, self.anchor
        if not old or old[0] != key:
            self.views.clear()
        # Bearing uses the optical centre and a short independently timed
        # RGB baseline. Never cross a camera restart or a source-time gap.
        current = (t.simulation_ns, a, native + pair[3], camera)
        self.views = [item for item in self.views[-4:]
                      if 0 < t.simulation_ns-item[0] <= 480_000_000]
        prior = min(self.views, key=lambda x: abs(t.simulation_ns-x[0]-260_000_000),
                    default=None)
        aligned = abs(t.simulation_ns-clock.simulation_ns) <= 10_000_000
        if aligned:
            self.views.append(current)
        if not old or old[0] != key:
            return None
        dt = (clock.simulation_ns-old[1])/1e9
        if not .035 <= dt <= .4 or abs((t.simulation_ns-old[2])/1e9-dt) > .025:
            return None
        v = scan.body_velocity_world_enu_mps
        match = displacement(old[3], pair, .5*w/math.tan(.5*self.fovs[0]),
                             .5*depth.width/math.tan(.5*self.fovs[1]),
                             (self.mount.minimum_range_m, self.mount.maximum_range_m),
                             predicted=np.array([v.x, v.y, v.z])*dt)
        if match is None:
            if aligned and prior is not None:
                self.pending = prior, current, .5*w/math.tan(.5*self.fovs[0])
            return None
        delta, n, spread = match
        error = float(np.linalg.norm(delta-(native-old[4])))
        if np.linalg.norm(delta) > min(1., dt*5) or error > .12:
            return None
        if anchor is None or clock.simulation_ns-anchor[0] > 1_500_000_000:
            anchor = old[1], old[4]
        position = anchor[1]+delta
        if np.linalg.norm(position-native) > .2:
            return None
        self.anchor = anchor[0], position
        return dict(source_ns=clock.simulation_ns, rgb_ns=t.simulation_ns, previous_ns=old[1],
                    native_anchor_ns=anchor[0], position_enu_m=position.tolist(),
                    velocity_enu_mps=(delta/dt).tolist(), matches=n, spread_m=spread,
                    native_difference_m=error, sample_ms=clock.source_unix_ns//1_000_000)
