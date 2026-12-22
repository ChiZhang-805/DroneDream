"""Explicit simulation route control, independent of learned actor availability."""

import math

PROFILE = "independent-route-v1"


# 功能：校验独立路线控制的互斥权限；不授权真实飞行或跳过感知/碰撞检查。
# 输入：显式模式与运行依赖；输出：非法组合在创建进程前拒绝。
def validate_route_control_mode(*, enabled, model_required=False, provider=None,
                                hybrid=False, teacher=False, training=False,
                                fusion=True, heading="route-tangent-relative"):
    if type(enabled) is not bool:
        raise ValueError("ROUTE_CONTROL_FLAG_INVALID")
    if not enabled:
        return
    if model_required or provider is not None or hybrid or teacher or training:
        raise ValueError("ROUTE_CONTROL_AUTHORITY_CONFLICT")
    if not fusion or heading != "route-tangent-relative":
        raise ValueError("ROUTE_CONTROL_REQUIRES_FUSED_POSE_AND_ROUTE_HEADING")


# 功能：只接纳具有独立传感器来源的当前状态；路线绝不作为定位测量。
# 输入：观测来源、原始健康结论；输出：可送入局部安全求解器，不等于允许运动。
def route_observation_eligible(source, healthy):
    return healthy is True and source == "onboard"


# 功能：
#   仅在仿真中，当三维静态路线、定位和当前真值观测仍新鲜时，允许短时视觉掉帧
#   降级为低速静态路线跟踪。该函数不授权真机，也不绕过后续全路径覆盖和净空复验。
# 输入：
#   source：当前位姿观测来源。
#   identity_ok：PX4 与 Gazebo 受控实体身份是否仍匹配。
#   stream_age_seconds：仿真真值观测年龄。
#   qualified_route_clearance_m：签名路线的最小三维净空。
#   required_clearance_m：当前机体、负载和误差需要的净空。
#   localization_covariance_m2：当前原生定位协方差上界。
#   dynamic_obstacle_count：仿真真值观测到的动态障碍数量。
# 输出：
#   eligible：可以进入后续低速几何复验时为 True。
def qualified_simulation_route_fallback_eligible(
    *,
    source,
    identity_ok,
    stream_age_seconds,
    qualified_route_clearance_m,
    required_clearance_m,
    localization_covariance_m2,
    dynamic_obstacle_count,
    maximum_stream_age_seconds=0.5,
):
    numeric = (
        stream_age_seconds,
        qualified_route_clearance_m,
        required_clearance_m,
        localization_covariance_m2,
        maximum_stream_age_seconds,
    )
    if (
        source != "simulation-ground-truth"
        or identity_ok is not True
        or type(dynamic_obstacle_count) is not int
        or dynamic_obstacle_count != 0
        or any(type(value) not in (int, float) or not math.isfinite(value) for value in numeric)
    ):
        return False
    return bool(
        0.0 <= stream_age_seconds <= maximum_stream_age_seconds
        and maximum_stream_age_seconds > 0.0
        and required_clearance_m > 0.0
        and qualified_route_clearance_m >= required_clearance_m
        and localization_covariance_m2 >= 0.0
    )


def inspection_points(actions, checkpoints):
    """Bind a camera aim, never a flight coordinate, to this revision's exact waypoint."""
    by_point = {}
    if actions is None or checkpoints is None:
        return {}
    for item in checkpoints.checkpoints:
        for step in actions.steps:
            if (step.trigger != "checkpoint" or step.checkpoint_id != item.checkpoint_id
                    or step.action != "inspection.capture-rgb"
                    or item.target_node != step.target_node):
                continue
            spec = step.parameters.get("observation")
            if not isinstance(spec, dict) or spec.get("viewpoint_mode") != "local-view":
                continue
            context = spec.get("map_context") or {}
            if not isinstance(context, dict):
                continue
            landmark = context.get("landmark")
            if (not isinstance(landmark, dict) or context.get("coordinate_frame") != "ENU"
                    or spec.get("target_node") != item.target_node):
                continue
            anchor = (landmark.get("east_m"), landmark.get("north_m"))
            if all(type(x) in (int, float) and math.isfinite(x) for x in anchor):
                key = f"source-waypoint-{item.track_point_index:04d}"
                by_point.setdefault(key, set()).add(anchor)
    return {key: list(next(iter(points))) for key, points in by_point.items() if len(points) == 1}


def inspection_rate(anchor, mount, attitude, position, *, distance, speed, limit):
    """Settle the lens toward the subject only on a slow, observed terminal approach."""
    if (type(anchor) not in (tuple, list) or len(anchor) != 2 or mount is None
            or not all(type(x) in (float, int) and math.isfinite(x)
                       for x in (*anchor, distance, speed, limit))
            or not 0 <= distance < 2.5 or not 0 <= speed < .85 or limit <= 0):
        return None
    from dronedream_agent_core.localization.quaternion import rotate_vector

    lens = rotate_vector(mount.orientation_body_from_sensor, (1., 0., 0.))
    ahead = rotate_vector(attitude, lens)
    offset = mount.translation_body_m
    shift = rotate_vector(attitude, (offset.x, offset.y, offset.z))
    east, north = anchor[0]-position.x-shift[0], anchor[1]-position.y-shift[1]
    if math.hypot(east, north) < 1 or math.hypot(*ahead[:2]) < .5:
        return None
    delta = math.degrees(math.atan2(ahead[1]*east-ahead[0]*north, ahead[0]*east+ahead[1]*north))
    cap = min(10., limit) * min(1., (2.5-distance)/1.5, (.85-speed)/.45)
    return 0. if abs(delta) < 1.5 else max(-cap, min(cap, delta))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


class ViewSearch:
    """Select one stable side of a weak horizontal axis on a straight transit leg."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.goal = self.side = self.started = self.last = None

    def from_hint(self, hint, goal, position, target, now):
        """A refreshed route target must never renew the age of its camera cue."""
        stamp = hint.get("sampled_monotonic") if isinstance(hint, dict) else None
        if (type(stamp) not in (float, int) or not 0 <= stamp <= now
                or now >= stamp + .2):
            self.reset()
            return None
        return self.angle(hint.get("axes"), goal, position, target, now)

    def angle(self, axes, goal, position, target, now):
        if (not isinstance(axes, list) or not 1 <= len(axes) <= 3 or not goal
                or not math.isfinite(now)):
            self.reset()
            return None
        east, north = target.x-position.x, target.y-position.y
        length = math.hypot(east, north)
        if length < 3. or not math.isfinite(length):
            self.reset()
            return None
        scores = []
        for axis in axes:
            if (not isinstance(axis, list) or len(axis) != 3
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in axis)
                    or abs(math.hypot(*axis)-1.) > .01):
                self.reset()
                return None
            forward = (east*axis[0]+north*axis[1])/length
            right = (north*axis[0]-east*axis[1])/length
            # Flipping the sign of a null-space vector must not flip the view.
            scores.append((math.hypot(forward, right), right*forward))
        strength, side = max(scores)
        if strength < .55:
            self.reset()
            return None
        if self.goal != goal or not 0 <= now-self.last < .5:
            self.goal, self.started = goal, now
            self.side = -1. if side < -.05 else 1.
        self.last = now
        return self.side * min(17., 6.*(now-self.started))


class DepthPreview:
    """Learn forward travel between successive fresh depth/position pairs on one leg."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.weights = [0.] * 6
        self.previous = None
        self.count = 0
        self.travel = 0.

    def predict(self, observation, frame, axis, distance, coverage):
        depth = frame.observed_at_unix_ms
        stamp = observation.state_observed_at_unix_ms
        p, v = observation.current_position_m, observation.current_velocity_mps
        position = (p.x, p.y, p.z)
        closing = _dot(axis, (v.x, v.y, v.z))
        if self.previous:
            seen, last, origin, heading, features = self.previous
            if depth == seen:
                return self.travel
            moved = tuple(a-b for a, b in zip(position, origin, strict=True))
            if (not 0 < depth - seen <= 400 or not 0 < stamp - last <= 400
                    or _dot(axis, heading) < .8 or math.hypot(*moved) > 2.):
                self.reset()
            else:
                # Fit the distance along the previous sight line, never a label
                # derived from the route plan or a future simulator pose.
                error = _dot(moved, heading) - _dot(features, self.weights)
                gain = .4 * max(-.4, min(.4, error)) / _dot(features, features)
                self.weights = [w+gain*x for w, x in zip(self.weights, features, strict=True)]
                self.count += 1
        x = (1., min(1., max(0., closing / 2)), 1. / (1. + distance), coverage,
             min(1., observation.stream_age_seconds * 2), min(1., self.travel * 3))
        self.previous = (depth, stamp, position, axis, x)
        self.travel = (min(.4, max(0., _dot(x, self.weights)), .3 * max(0., closing))
                       if self.count >= 3 else 0.)
        return self.travel


def braking_distance(speed, acceleration, jerk):
    """Symmetric triangular or trapezoidal acceleration, starting and ending flat."""
    if speed < acceleration**2 / jerk:
        return speed * math.sqrt(speed / jerk)
    return .5 * speed * (acceleration / jerk + speed / acceleration)


def stopping_speed(distance, speed, acceleration, delay, jerk):
    """Upper preference only. Collision, hover and escape checks remain downstream."""
    if not all(math.isfinite(v) and v >= 0 for v in (distance, speed, acceleration, delay, jerk)):
        raise ValueError("INVALID_BRAKING_INPUT")
    if not acceleration or not jerk:
        return 0.
    if speed*delay + braking_distance(speed, acceleration, jerk) <= distance:
        return speed
    lo, hi = 0., speed
    for _ in range(16):
        mid = .5*(lo+hi)
        if mid*delay + braking_distance(mid, acceleration, jerk) <= distance:
            lo = mid
        else:
            hi = mid
    return lo


def cruise_limit(speed, ceiling):
    """Reserve tracking headroom under an explicit in-flight speed ceiling."""
    return speed if ceiling is None else min(speed, .97 * ceiling)


def approach_speed(observation, frame, *, goal_distance, speed, acceleration, clearance,
                   now_ms, preview=None, transport_ms=20):
    """Prefer a smooth stop before a goal or a measured obstruction on this leg.

    This is a speed preference upstream of the full swept-volume safety check.
    Neither missing returns nor the straight ray test can grant free space.
    """
    if (observation.source != "onboard" or not observation.stream_healthy or frame is None
            or not 0 <= now_ms - frame.observed_at_unix_ms <= 500
            or not 0 <= observation.stream_age_seconds <= .5):
        if preview is not None:
            preview.reset()
        return speed
    origin, target = observation.current_position_m, observation.target_position_m
    course = (target.x - origin.x, target.y - origin.y, target.z - origin.z)
    length = math.hypot(*course)
    if length < .001:
        return speed
    axis = tuple(v / length for v in course)
    # The planner limits each velocity step to 0.2 s of acceleration.
    # PX4 tracks that step over multiple sensor cycles. Allow 0.8 s to
    # settle a step when planning a routine stop, leaving the full physical
    # envelope for the independent emergency checks.
    a = .25 * acceleration
    delay = .2 + max(observation.stream_age_seconds, (now_ms-frame.observed_at_unix_ms)/1000)
    # Charge the observed time in excess of the nominal transport allowance.
    # Use a gentle 300 ms braking ramp for nominal approach, never for emergencies.
    delay += max(0., transport_ms-20) / 1000.
    jerk = a / .3
    distance = min(goal_distance, speed * delay + braking_distance(speed, a, jerk) + .4)
    hits = 0
    for ray in frame.range_rays:
        if not ray.hit or ray.confidence < .5:
            continue
        hits += 1
        end = ray.endpoint_m
        delta = (end.x - origin.x, end.y - origin.y, end.z - origin.z)
        forward = _dot(axis, delta)
        if not 0 < forward < min(length, distance) + clearance:
            continue
        lateral_sq = max(0., _dot(delta, delta) - forward**2)
        if lateral_sq < clearance**2:
            distance = min(distance, max(0., forward - math.sqrt(clearance**2 - lateral_sq)))
    if preview is not None and observation.state_observed_at_unix_ms is not None:
        # Hold back one predicted frame of travel. This can only reduce a
        # preference. It does not relax collision, freshness or motion checks.
        travel = preview.predict(observation, frame, axis, distance,
                                 hits / max(1, len(frame.range_rays)))
        distance = max(0., distance - travel)
    # Only set a preference. Braking to zero remains the safety planner's job.
    return min(speed, max(.08, stopping_speed(distance, speed, a, delay, jerk)))


class RoutePace:
    """Online lag forecast for the simulator's reference clock, never a motion grant.

    Fit normalized least squares to the next ~200 ms of measured lag change.
    Train only once per new accepted depth input, with no learned state across goals.
    A forecast may postpone one reference step. The executor still samples the full
    safety pipeline every tick and keeps its independent recovery thresholds.
    """

    def __init__(self):
        self.goal = None
        self.samples = self.predictions = self.delays = self.updates = 0
        self.reset()

    def reset(self):
        self.weights = [0.0] * 6
        self.history = []
        self.fraction = 0.0
        self.trained = 0
        self.forecast = None
        self.source = None

    def advance(self, command, *, now_ms, lag, speed, can_defer=True):
        budget = getattr(command, "observation_budget", None)
        if (budget is None or command.source != "onboard"
                or command.decision.action not in {"continue", "slow"}
                or command.tracking_recovery_active
                or budget.disposition != "control-eligible"
                or not command.generated_at_unix_ms <= now_ms < min(
                    command.valid_until_unix_ms, budget.control_deadline_unix_ms)):
            self.reset()
            return True
        source = budget.source_observed_at_unix_ms
        if source > now_ms or not all(math.isfinite(v) and v >= 0 for v in (lag, speed)):
            self.reset()
            return True
        if (self.goal != command.navigation_goal_id
                or self.source is not None and not 0 <= source - self.source <= 500):
            self.reset()
            self.goal = command.navigation_goal_id
        if self.source != source:
            self.source = source
            self.samples += 1
            velocity = command.decision.selected_velocity_mps
            demand = math.hypot(velocity.x, velocity.y, velocity.z)
            features = (
                1.0, min(1.0, lag), min(1.0, speed / 3),
                max(-1.0, min(1.0, demand - speed)),
                min(1.0, max(0, now_ms - source) / 400),
                1.0 / (1.0 + max(0.0, budget.clearance_margin_m)),
            )
            while self.history and source - self.history[0][0] >= 180:
                stamp, x, before = self.history.pop(0)
                if source - stamp > 400:
                    continue
                residual = (lag - before) * 200 / (source - stamp) - _dot(
                    self.weights, x
                )
                gain = .35 * max(-.25, min(.25, residual)) / _dot(x, x)
                self.weights = [w + gain * v for w, v in zip(self.weights, x, strict=True)]
                self.updates += 1
                self.trained += 1
            self.history.append((source, features, lag))
            self.forecast = max(0., min(1., lag + _dot(self.weights, features)))
        if not can_defer or self.trained < 3 or lag < .12 or speed < .06:
            self.fraction = 0.
            return True
        self.predictions += 1
        # Spread small reductions over ticks rather than repeatedly freezing
        # the reference at the hard lag threshold. Never catch up in bursts.
        self.fraction += max(0., min(.46, (self.forecast - .2) * 1.8))
        if self.fraction < 1:
            return True
        self.fraction -= 1
        self.delays += 1
        return False

    def summary(self):
        return {"observations": self.samples, "updates": self.updates,
                "predictions": self.predictions, "deferred_steps": self.delays}


class CruisePolicy:
    """Learn next gyro and speed responses from accepted simulation controls.

    Three normalized LMS heads. The action space only damps the current route
    demand. No positive acceleration, heading reversal or independent lease.
    """

    def __init__(self):
        self.yaw = [0.] * 3
        self.speed = [0.] * 4
        self.surge = [0.] * 4
        self.surge_updates = 0
        self.updates = 0
        self.reset()

    def reset(self):
        self.previous = None

    @staticmethod
    def _learn(weights, inputs, output):
        residual = output - _dot(weights, inputs)
        gain = .35 * max(-1., min(1., residual)) / (.06 + _dot(inputs, inputs))
        for i, x in enumerate(inputs):
            weights[i] = max(-1.5, min(1.5, weights[i] + gain*x))

    def step(self, sample, receipt, flow, *, now_ms, goal, rate, limit, distance=None):
        old, self.previous = self.previous, None
        stamp, imu = sample.observed_at_unix_ms, sample.imu_timestamp_us
        gyro = sample.angular_velocity_body_rad_s
        if (not isinstance(receipt, dict) or gyro is None or imu is None
                or receipt.get("goal", goal) != goal
                or not 0 <= now_ms-stamp <= 250
                or any(type(receipt.get(k)) not in (int, float) or not math.isfinite(receipt[k])
                       for k in ("accepted_ms", "yaw_dps", "speed_mps", "sequence", "brakes"))
                or not 0 <= now_ms-receipt["accepted_ms"] <= 260
                or abs(receipt["yaw_dps"]) > 45 or not 0 <= receipt["speed_mps"] <= 12):
            return None
        velocity = sample.velocity_world_enu_mps
        speed = math.hypot(velocity.x, velocity.y)
        turn = -math.degrees(gyro.z)
        if not (speed <= 12. and abs(turn) <= 90. and math.isfinite(rate)
                and math.isfinite(limit) and limit > 0.):
            return None
        if distance is not None:
            if not math.isfinite(distance) or distance <= 0.:
                return None
            # The route controller already caps its nominal speed by distance.
            # Regulate that actual demand, not an unreachable airframe limit.
            limit = min(limit, distance)
        visual = None
        if flow and 0 <= now_ms-flow["sample_ms"] <= 300 and flow["sample_ms"] <= stamp:
            e, n, _ = flow["velocity_enu_mps"]
            if math.hypot(e-velocity.x, n-velocity.y) < .65:
                visual = math.hypot(e, n)
        # Mask missing optical velocity. A zero measurement remains informative.
        x = (turn/30, receipt["yaw_dps"]/30, turn*speed/90)
        z = (speed/3, receipt["speed_mps"]/3, (visual or 0.)/3, abs(turn)*speed/90)
        if old and (imu <= old[0] or stamp <= old[1]
                    or receipt["sequence"] < old[3]["sequence"]
                    or receipt["accepted_ms"] < old[3]["accepted_ms"]
                    or receipt["brakes"] < old[3]["brakes"]):
            # Keep the watermark through any number of duplicate deliveries.
            self.previous = old
            return None
        # A fresh post-brake state can use the learned vehicle response, but
        # the discontinuity must never be labelled as a response to thrust.
        learned = bool(old and old[2] == goal and 15_000 <= imu-old[0] <= 350_000
                       and 15 <= stamp-old[1] <= 500 and old[3]["brakes"] == receipt["brakes"]
                       and old[3]["sequence"] < receipt["sequence"]
                       and old[3]["accepted_ms"] < receipt["accepted_ms"]
                       and old[3]["accepted_ms"] < stamp)
        # Predict the next change in horizontal speed from contiguous actual
        # responses. A missing sample breaks the derivative, not the weights.
        trend = None
        if learned:
            self._learn(self.yaw, old[4], turn/30)
            self._learn(self.speed, old[5], speed/3)
            self.updates += 1
            delta = speed - 3*old[5][0]
            if 40_000 <= imu-old[0] <= 280_000 and abs(delta) <= 1.:
                trend = (delta, (receipt["speed_mps"]-speed)/3,
                         (receipt["speed_mps"]-old[3]["speed_mps"])/3,
                         0. if visual is None else visual-speed)
                if old[6] is not None:
                    self._learn(self.surge, old[6], delta)
                    self.surge_updates += 1
        self.previous = imu, stamp, goal, receipt.copy(), x, z, trend
        if self.updates < 6:
            return None
        predicted = 30 * _dot(self.yaw, x)
        forward = max(0., 3 * _dot(self.speed, z))
        # Bound the learned correction even if a feature distribution shifts.
        def damp(v):
            if rate*predicted <= 0:
                return rate
            damping = min(.18*abs(rate), (.08 + .04*min(2., v))*abs(predicted))
            return rate - math.copysign(damping, rate)
        blind = max(0., 3*_dot(self.speed, (z[0], z[1], 0., z[3])))
        def anticipate(inputs):
            if inputs is None or self.surge_updates < 6:
                return 0.
            return max(0., min(.3, _dot(self.surge, inputs)))
        rise = anticipate(trend)
        blind_rise = anticipate((*trend[:3], 0.) if trend else None)
        def cap(v, increase):
            # Avoid a standing speed penalty in straight steady flight. Keep
            # turn damping and anticipate an overshoot, never boost thrust.
            margin = .22*max(0., v-limit) + .004*min(30., abs(predicted))*min(v, 2.)
            margin += .35*min(increase, max(0., speed+increase-limit))
            return max(.85*limit, limit-margin)
        return dict(updates=self.updates, learned=learned, feedback=receipt, source_us=imu,
                    surge_updates=self.surge_updates, surge_inputs=trend,
                    surge_weights=self.surge.copy(), predicted_rise_mps=rise,
                    without_surge_mps=cap(forward, 0.),
                    weights=[self.yaw.copy(), self.speed.copy()], inputs=[x, z],
                    prediction=[predicted, forward], visual_mps=visual,
                    nominal_yaw_dps=rate, requested_yaw_dps=damp(forward),
                    without_flow_yaw_dps=damp(blind),
                    nominal_mps=limit, requested_mps=cap(forward, rise),
                    without_flow_mps=cap(blind, blind_rise))
