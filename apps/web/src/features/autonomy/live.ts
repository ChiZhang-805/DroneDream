import { useEffect, useRef, useState, type RefObject } from "react";
import { getAgentCoreLiveFrame, getAgentCoreLiveTelemetry, type AgentCoreLiveSource, type AgentCoreLiveTelemetry, type FlightPerception } from "./agentCore";

// WSL wall time can differ from desktop time. Age an exposure on its source
// clock plus time since requesting it. This clock never grants flight authority.
const received = new WeakMap<AgentCoreLiveTelemetry, number>();
export function sourceTime(sample: AgentCoreLiveTelemetry, now = performance.now()) {
  const start = received.get(sample);
  return start === undefined ? Date.now() : sample.updated_at_unix_ms + Math.max(0, now - start);
}

// Gazebo stamps measure motion. Guest UTC can jump by seconds during a flight.
// Keep UTC on the original sample for the separate freshness and fusion checks.
export function sceneTime(sample: AgentCoreLiveTelemetry) {
  const stamp = sample.simulation_time_ns;
  return stamp != null && Number.isSafeInteger(stamp) && stamp >= 0 ? stamp / 1e6 : undefined;
}

export function poseInterval(previous: AgentCoreLiveTelemetry | null, sample: AgentCoreLiveTelemetry) {
  if (!previous || sample.execution_id !== previous.execution_id) return Infinity;
  const from = sceneTime(previous);
  const to = sceneTime(sample);
  if (from !== undefined && to !== undefined) return to - from;
  const delta = sample.updated_at_unix_ms - previous.updated_at_unix_ms;
  // Cut once on a clock-domain change. Never interpolate between UTC and scene time.
  return from !== to && delta > 0 ? Infinity : delta;
}

// A static map is a prior. Only show measured returns with fresh synchronized depth.
export function fresh(view: FlightPerception | undefined, now: number) {
  return !!view && view.source === "onboard" && view.healthy === true &&
    Number.isFinite(view.stamp) && now >= view.stamp && now - view.stamp < 550 &&
    typeof view.depth_stamp === "number" && Number.isFinite(view.depth_stamp) &&
    now >= view.depth_stamp && now - view.depth_stamp < 550;
}

// This stamp covers three sampled PX4 aiding sources. It does not extend
// the age of a map, camera frame or flight command.
export function navigationSample(value: AgentCoreLiveTelemetry["fusion"], now: number) {
  const stamp = value?.navigation_ms;
  return typeof stamp === "number" && Number.isSafeInteger(stamp) && stamp > 0 &&
    now >= stamp && now - stamp < 2200;
}

export function mapSignal(value: AgentCoreLiveTelemetry["fusion"], now: number) {
  if (!value) return null;
  if (value.degraded) return "native";
  const stamp = value.readback_ms;
  const partial = value.partial;
  if (partial && partial.stamp > (stamp ?? 0) && now >= partial.stamp && now - partial.stamp < 750 &&
      Number.isInteger(partial.rank) && partial.rank >= 0 && partial.rank <= 3) return "partial";
  if (stamp === null) return "waiting";
  if (!(stamp <= now && now - stamp < 750)) return "gap";
  const aid = value.aid;
  if (aid && now >= aid.stamp && now - aid.stamp < 2000) {
    if (aid.xy === "rejected" || aid.z === "rejected") return "rejected";
    if (aid.xy === "fused" && aid.z === "fused") return "fused";
    if (aid.xy === "fused" && aid.z === "waiting") return "horizontal";
    if (aid.xy === "waiting" && aid.z === "fused") return "height";
  }
  return "received";
}

// Reject reflections, shear and non-unit scale before drawing a camera frustum
// or pivoting an aircraft about a measured centre. A determinant of one alone
// also permits skewed bases and reciprocal axis scales.
export function bodyFrame(axes?: number[][]): axes is number[][] {
  if (!Array.isArray(axes) || axes.length !== 3 || !axes.every(row =>
    Array.isArray(row) && row.length === 3 && row.every(Number.isFinite) &&
    Math.abs(Math.hypot(...row) - 1) < .001)) return false;
  const [a,b,c] = axes;
  const cross = [a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]];
  return Math.abs(a[0]*b[0] + a[1]*b[1] + a[2]*b[2]) < .001 &&
    Math.abs(cross[0]*c[0] + cross[1]*c[1] + cross[2]*c[2] - 1) < .001 &&
    Math.hypot(cross[0]-c[0], cross[1]-c[1], cross[2]-c[2]) < .001;
}

export function movingTracks(view: FlightPerception | undefined, now: number) {
  if (!view || !fresh(view, now) || !Array.isArray(view.motion) || view.motion.length > 12) return [];
  return view.motion.filter(t => t && Array.isArray(t.origin) && t.origin.length === 3 &&
    t.origin.every(Number.isFinite) && Array.isArray(t.velocity) && t.velocity.length === 3 &&
    t.velocity.every(Number.isFinite) && Math.hypot(...t.velocity) <= 20 &&
    Number.isFinite(t.until) && t.until > now && t.until <= view.depth_stamp! + 300);
}

export function forecast(view: FlightPerception | undefined, now: number) {
  return view && fresh(view, now) && ["continue","slow"].includes(view.action ?? "") &&
    Number.isFinite(view.until) && view.until > now && view.until - view.stamp <= 1000
    && Array.isArray(view.prediction) && view.prediction.length <= 24 && measuredRoute(view.prediction)
    && view.prediction.some(v => Math.hypot(...v.map((n,i) => n-view.prediction[0][i])) >= .08)
    ? view.prediction : [];
}

export function measuredRoute(points: unknown): points is number[][] {
  return Array.isArray(points) && points.length > 0 && points.every(
    row => Array.isArray(row) && row.length === 3 && row.every(Number.isFinite),
  );
}

export function hasObserver(sources: AgentCoreLiveSource[]) {
  return sources.some(item => item.mode === "simulation" && item.kind === "gps"
    && item.transport === "agent-core-telemetry" && item.ready);
}

export function usePosition(thread: string, active: boolean, fast: boolean) {
  const [pose, setPose] = useState<AgentCoreLiveTelemetry | null>(null);
  const [stale, setStale] = useState(false);
  const last = useRef<AgentCoreLiveTelemetry | null>(null);
  const lastThread = useRef(thread);
  useEffect(() => {
    if (!active || !thread) return;
    if (last.current && lastThread.current !== thread) {
      last.current = null;
      setPose(null);
      setStale(false);
    }
    lastThread.current = thread;
    let closed = false;
    let timer = 0;
    const poll = async () => {
      if (closed) return;
      const started = performance.now();
      if (!document.hidden) {
        try {
          const value = await getAgentCoreLiveTelemetry(thread);
          if (closed) return;
          const previous = last.current;
          if (value.mode === "simulation" && value.coordinate_frame === "gazebo-enu" &&
              [value.east_m, value.north_m, value.up_m, value.updated_at_unix_ms].every(Number.isFinite) &&
              poseInterval(previous, value) > 0) {
            const sample = value.route_points_m === undefined || measuredRoute(value.route_points_m)
              ? value : { ...value, route_points_m: undefined };
            received.set(sample, started);
            last.current = sample;
            setPose(sample);
            setStale(sourceTime(sample) - sample.updated_at_unix_ms > 1800);
          }
        } catch { /* Hold the last measured pose. The freshness timer runs independently. */ }
      }
      // Include request latency in the cadence, with at most one request in flight.
      const wait = fast ? Math.max(12, 60 - (performance.now() - started)) : 260;
      if (!closed) timer = window.setTimeout(poll, document.hidden ? 500 : wait);
    };
    void poll();
    const watch = window.setInterval(() => {
      const sample = last.current;
      if (sample && sourceTime(sample) - sample.updated_at_unix_ms > 1800) setStale(true);
    }, 500);
    return () => { closed = true; window.clearTimeout(timer); window.clearInterval(watch); };
  }, [thread, active, fast]);
  return { pose: thread === lastThread.current ? pose : null, stale };
}

// Shared by the in-chat screen and the independent Live player. Never send
// frame data, view changes or browser camera positions to the mission model.
export function useCameraFrame(thread: string, id: string | null, ref: RefObject<HTMLCanvasElement>) {
  const [frameState, setFrameState] = useState<"loading" | "ready" | "lost">("loading");
  useEffect(() => {
    setFrameState("loading");
    if (!thread || !id) return;
    let closed = false;
    let timer = 0;
    let last = performance.now();
    const draw = async () => {
      if (closed) return;
      if (!document.hidden) {
        try {
          const frame = await getAgentCoreLiveFrame(thread, id);
          if (closed) return;
          const bitmap = await createImageBitmap(frame);
          try {
            const canvas = ref.current;
            if (!closed && canvas) {
              if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
                canvas.width = bitmap.width;
                canvas.height = bitmap.height;
              }
              canvas.getContext("2d")?.drawImage(bitmap, 0, 0);
              setFrameState("ready");
              last = performance.now();
            }
          } finally { bitmap.close(); }
        } catch {
          if (!closed && performance.now() - last > 1500) setFrameState("lost");
        }
      }
      if (!closed) timer = window.setTimeout(draw, id === "gazebo-onboard" ? 230 : 95);
    };
    void draw();
    return () => { closed = true; window.clearTimeout(timer); };
  }, [thread, id, ref]);
  return frameState;
}
