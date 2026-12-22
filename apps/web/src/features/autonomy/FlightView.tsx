import { useEffect, useRef, useState, type RefObject } from "react";
import {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Camera, Compass, Focus, Map as MapIcon,
  Maximize, Minimize, Minus, Orbit, Plus, Radar, RotateCcw, Scan, Video,
} from "lucide-react";

import { controller, inputs, mapped, pilotAxes, readControls, stickValue } from "../flight/control/controls";
import type { AgentCoreLiveSource, AgentCoreLiveTelemetry } from "./agentCore";
import { claimPilot, steerPilot, submitAgentCoreRuntimeMessage } from "./agentCore";
import { forecast, fresh, mapSignal, navigationSample, sourceTime, useCameraFrame, usePosition } from "./live";
import { catalogAssetDefinitions } from "./assetPresentation";
import { InlineMissionMap } from "./MissionMap";
import type { Action, View, createObserver } from "./observer";
import type { AutonomyWorkspaceState } from "./workspaceStore";

type FlightProps = {
  chinese: boolean;
  workspace: AutonomyWorkspaceState;
  threadId: string;
  sources: AgentCoreLiveSource[];
  follow: boolean;
  ended?: boolean;
  canvasRef?: RefObject<HTMLCanvasElement>;
  recording?: boolean;
};

function sceneKeys(workspace: AutonomyWorkspaceState, pose: AgentCoreLiveTelemetry | null) {
  const resolve = (kind: "vehicle" | "map", id?: string, digest?: string) => {
    const asset = kind === "map" ? workspace.mapPack : workspace.aircraft;
    const selected = id ?? asset.agentCoreAssetId;
    if (!selected || (id && asset.agentCoreAssetId && asset.agentCoreAssetId !== id)
      || (digest && asset.agentCoreContentSha256 && digest !== asset.agentCoreContentSha256)) return null;
    if (import.meta.env.DEV && kind === "map" && selected === "dronedream.haining" && digest) return "haining";
    return catalogAssetDefinitions(kind).find(item => item.assetId === selected || item.resourceId === selected
      || item.key === selected || (selected === "dronedream.my-drone.v1" && item.key === "x500-depth"))?.key ?? null;
  };
  return {
    map: resolve("map", pose?.map_id, pose?.map_content_sha256),
    aircraft: resolve("vehicle", pose?.vehicle_id, pose?.vehicle_content_sha256),
  };
}

const views = [
  ["chase", Focus, "跟随", "Follow"],
  ["perception", Radar, "感知", "Perception"],
  ["free", Orbit, "自由", "Orbit"],
  ["overhead", Scan, "俯视", "Top"],
] as const;
const stations = [
  ["belfry", "钟楼", "Tower"],
  ["shore", "湖岸", "Lakeside"],
  ["qier", "湖桥", "Bridge"],
] as const;
const actions = [
  ["left", ArrowLeft, "左转", "Orbit left"], ["right", ArrowRight, "右转", "Orbit right"],
  ["up", ArrowUp, "升高", "Raise view"], ["down", ArrowDown, "降低", "Lower view"],
  ["closer", Plus, "拉近", "Zoom in"], ["farther", Minus, "拉远", "Zoom out"],
  ["reset", RotateCcw, "重置视角", "Reset view"],
] as const;

function Observer({ canvasRef, view, pose, workspace, chinese, onFailure }: {
  canvasRef: RefObject<HTMLCanvasElement>;
  view: View;
  pose: AgentCoreLiveTelemetry;
  workspace: AutonomyWorkspaceState;
  chinese: boolean;
  onFailure: () => void;
}) {
  const instance = useRef<ReturnType<typeof createObserver> | null>(null);
  const [photo, setPhoto] = useState<"loading" | "ready" | "missing">("loading");
  const wide = stations.some(([key]) => view === key);
  const [layers, setLayers] = useState<{ map?: boolean; aircraft?: boolean }>({});
  const { map, aircraft } = sceneKeys(workspace, pose);
  // Selection uses the qualified package. The local mesh and photo layers
  // are registered against the source map before the pair receipt is added.
  const mapDigest = map === "haining"
    ? pose.map_source_content_sha256 ?? pose.map_content_sha256
    : pose.map_content_sha256;
  const route = workspace.mission.compiledPlan?.routePositionsM;
  const current = useRef({ pose, view, route, onFailure });
  useEffect(() => {
    current.current = { pose, view, route, onFailure };
    instance.current?.setView(view);
    instance.current?.setPose(pose);
  }, [pose, view, route, onFailure]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    let closed = false;
    const fail = () => { if (!closed) current.current.onFailure(); };
    canvas.addEventListener("webglcontextlost", fail);
    setLayers({});
    void import("./observer").then(({ createObserver }) => {
      if (closed) return;
      const scene = createObserver(canvas, {
        map, mapDigest, aircraft, route: current.current.route ?? [],
        onPhoto: state => { if (!closed) setPhoto(state); },
        onStatus: (layer, ready) => setLayers(old => ({ ...old, [layer]: ready })),
      });
      instance.current = scene;
      scene.setView(current.current.view);
      scene.setPose(current.current.pose);
    }).catch(fail);
    return () => {
      closed = true;
      canvas.removeEventListener("webglcontextlost", fail);
      instance.current?.dispose();
      instance.current = null;
    };
  }, [aircraft, canvasRef, map, mapDigest]);

  const act = (action: Action) => instance.current?.act(action);
  const label = view === "free" ? (chinese ? "拖动旋转，滚轮缩放，右键平移" : "Drag to orbit, scroll to zoom, right-drag to pan")
    : (chinese ? "仿真位置重建" : "Simulation telemetry");
  return <>
    <canvas ref={canvasRef} aria-label={label} className="flight-canvas" />
    {layers.map === undefined || layers.aircraft === undefined
      ? <span className="flight-notice" role="status">{chinese ? "正在载入场景…" : "Loading scene…"}</span>
      : !layers.map || !layers.aircraft
        ? <span className="flight-note">{[
          !layers.map && (chinese ? "地图不可用，显示坐标网格" : "Map unavailable · grid only"),
          !layers.aircraft && (chinese ? "机型不可用，显示位置标记" : "Model unavailable · position marker"),
        ].filter(Boolean).join(" · ")}</span>
        : view === "free" ? <span className="flight-note">{label}</span> : null}
    {wide && layers.map && layers.aircraft && <span className="flight-note flight-station" role="status">
      {photo === "ready" ? (chinese ? "实景机位 · 小窗跟随无人机" : "Photo view · Live chase inset")
        : photo === "missing" ? (chinese ? "实景不可用，显示跟随镜头" : "Photo unavailable · Following")
          : (chinese ? "正在加载实景…" : "Loading photo scene…")}
    </span>}
    {view !== "overhead" && <div className={wide ? "flight-orbit flight-pan" : "flight-orbit"}>
      {actions.filter(([key]) => view === "free" || (wide && photo === "ready"
          ? ["left", "right", "reset"] : ["closer", "farther", "reset"]).includes(key))
        .map(([key, Icon, zh, en]) => <button key={key} type="button" aria-label={chinese ? zh : en}
          title={chinese ? zh : en} onClick={() => act(key)}><Icon aria-hidden="true" /></button>)}
    </div>}
  </>;
}

function PerceptionStatus({ pose, chinese }: {pose: AgentCoreLiveTelemetry; chinese: boolean}) {
  const [,setClock] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => setClock(n=>n+1),200);
    return () => window.clearInterval(id);
  },[]);
  const now = sourceTime(pose);
  const p = pose.perception;
  const seen = fresh(p,now);
  const signal = mapSignal(pose.fusion, now);
  const localization = {
    waiting:["等待地图回读","Awaiting map"],
    native:["原生定位","Native pose"],
    received:["地图回读","Map receipt"],
    partial:["局部几何约束","Partial geometry"],
    fused:["飞控已融合（采样）","Fusion sampled"],
    horizontal:["水平融合（采样）","Horizontal fusion sampled"],
    height:["高度融合（采样）","Altitude fusion sampled"],
    rejected:["飞控拒收（采样）","Rejection sampled"],
    gap:["地图回读间断","Map gap"],
  };
  const phase = pose.phase ?? "";
  const review = phase === "ACTION" && pose.review && now >= pose.review.stamp && now - pose.review.stamp < 60000
    ? pose.review.stage : "";
  const names:Record<string,[string,string]>={
    PERCEPTION_REFRESH_HOLD:["等待新观测","Awaiting a fresh observation"],
    STATIC_CORRIDOR_CONTROL_CONTINUITY:["沿已核验通道飞行","Following checked corridor"],
    TRACKING_RECOVERY:["恢复航迹","Recovering course"],
    TAKEOFF:["正在起飞","Taking off"], PREFLIGHT:["准备起飞","Preflight"],
    CHECKPOINT:["核对任务进度","Checking progress"], LANDING:["正在降落","Landing"],
    COMPLETE:["飞行结束","Flight complete"], HOLDING:["悬停","Holding"], ACTION:["执行任务动作","Performing action"],
    review:["分析机载画面","Reviewing camera frame"], adjust:["调整观察位置","Changing viewpoint"],
    recheck:["重新观察目标","Checking new view"],restore:["恢复飞行姿态","Resuming course"],
  };
  const looking = phase === "TRACK" && p && seen && p.until > now && p.until - p.stamp <= 1000
    && ["slow","continue"].includes(p.action ?? "") ? p.looking : undefined;
  const status = Object.hasOwn(names, review) ? names[review]
    : looking === "geometry" ? ["寻找定位参照","Seeking landmarks"]
    : looking === "subject" ? ["对准观察目标","Framing subject"]
    : Object.hasOwn(names, phase)
    ? names[phase] : phase === "TRACK" ? ["航线跟踪","Route tracking"] : ["仿真运行中","Simulation"];
  const moving = p && now >= p.stamp && now-p.stamp<550 && Array.isArray(p.velocity)
    && p.velocity.length===3 && p.velocity.every(Number.isFinite);
  return <div className="flight-sense">
    <strong>{status[chinese?0:1]}</strong>
    {moving && <span>{Math.hypot(...p.velocity).toFixed(1)} m/s</span>}
    {signal && <span>{localization[signal][chinese?0:1]}</span>}
    {pose.mode === "simulation" && signal !== "fused" && navigationSample(pose.fusion, now) &&
      <span>{chinese ? "卫星与气压融合（采样）" : "GNSS + barometer sampled"}</span>}
    <span className="flight-past">{chinese?"航迹":"Flown"}</span>
    <span className={seen?"flight-depth":""}>{!seen ? (chinese?"地图参考":"Map only")
      : p?.optical === "motion" ? (chinese?"深度与视觉位移":"Depth + visual motion")
      : p?.optical === "direction" ? (chinese?"深度与视觉方向":"Depth + visual direction")
      : (chinese?"深度":"Depth")}</span>
    {!!forecast(p,now).length && <span className="flight-future">{chinese?"预测":"Predicted"}</span>}
  </div>;
}

type Driving = "manual" | "assist" | "auto";

// Keep the operator token in memory for this execution only. The selected
// button follows the executor's acknowledgement, never the HTTP enqueue.
export function PilotBar({ threadId, pose, stale, chinese }: {
  threadId: string; pose: AgentCoreLiveTelemetry; stale: boolean; chinese: boolean;
}) {
  const keys = useRef(new Set<string>());
  const [controls] = useState(readControls);
  const padReady=useRef<number|null>(null);
  const { keys: layout } = controls;
  const lease = useRef<{ id: string; token: string; sequence: number } | null>(null);
  const requested = useRef<Driving | null>("auto");
  const [pending, wait] = useState(false);
  const [error, fail] = useState(false);
  const live = useRef({ pose, stale });
  const [focus, setFocus] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const choose = (mode: Driving) => {
    if (stale || !pose.pilot || (pose.pilot.mode !== "auto" && !lease.current)) return;
    keys.current.clear();
    padReady.current=null;
    requested.current = mode;
    fail(false);
    panel.current?.focus({ preventScroll: true });
  };
  useEffect(() => {
    live.current = { pose, stale };
    if (stale || !pose.pilot || pose.mode!=="simulation") {
      keys.current.clear();
      padReady.current=null;
    }
  }, [pose, stale]);
  useEffect(() => {
    let active = true, busy = false, next = 0, claimDeadline = 0;
    const pressed = keys.current;
    const clear = () => {pressed.clear();padReady.current=null;};
    let moving=false;
    const tick = async () => {
      const { pose: sample, stale: lost } = live.current;
      const state = sample.pilot;
      if (sample.mode!=="simulation" || !active || busy || !state || lost || document.hidden || performance.now() < next) return;
      let access = lease.current;
      const mode = requested.current;
      if (access && !access.token && performance.now() > claimDeadline) {
        lease.current = null;
        requested.current = "auto";
        clear();
        wait(false);
        fail(true);
        return;
      }
      if (state.mode === "auto" && access?.id === state.message_id && state.outcome === "resumed") {
        lease.current = null;
        requested.current = "auto";
        clear();
        wait(false);
        return;
      }
      if (!mode || (!access && (mode === "auto" || state.mode !== "auto"))) return;
      if (!sample.execution_id || !sample.plan_revision_id) return;
      busy = true;
      try {
        if (!access) {
          wait(true);
          const receipt = await submitAgentCoreRuntimeMessage(threadId, "/pilot takeover",
            sample.execution_id, sample.plan_revision_id);
          if (!active) return;
          access = { id: receipt.message_id, token: "", sequence: 0 };
          claimDeadline = performance.now() + 30000;
          lease.current = access;
        }
        if (!access.token) {
          // Grant is available only after the stable hold and policy checks.
          if (state.message_id !== access.id || state.outcome !== "claimable") return;
          const result = await claimPilot(threadId, access.id);
          if (active) access.token = result.grant_token;
          return;
        }
        if (state.message_id !== access.id || state.sequence < access.sequence) return;
        if (state.outcome === "stopped") {
          clear();
          lease.current = null;
          requested.current = "auto";
          wait(false);
          fail(true);
          return;
        }
        wait(false);
        if (state.outcome === "no-route" && mode === "auto" && access.sequence > 0) {
          requested.current = null;
          clear();
          return;
        }
        // Only the focused simulation panel can steer after the executor
        // confirms the new mode. A gamepad alone can never request a grant.
        const focused=mode!=="auto" && state.mode===mode && document.activeElement===panel.current;
        const pad=focused && document.hasFocus() ? controller() : undefined;
        if (!pad || pad.index!==padReady.current) {
          padReady.current=pad && [0,1,2,3].every(i=>stickValue(controls,pad,i)===0)
            ? pad.index : null;
        }
        const axes=focused ? pilotAxes(inputs(controls,pressed,padReady.current===null ? undefined : pad),
          sample.body_heading_deg) : [0,0,0,0];
        const move=axes.some(Boolean);
        // Send one neutral sample on release, then avoid idle traffic.
        if (state.mode===mode && !move && !moving) return;
        const sent = await steerPilot(threadId, access.id, access.token,
          mode === "auto" ? "resume" : mode, axes);
        moving=move;
        access.sequence = sent.sequence;
        next = performance.now() + 165;
        if (active) fail(false);
      } catch {
        if (!active) return;
        clear();
        if (lease.current && !lease.current.token && state.outcome === "claimable") {
          next = performance.now() + 300;
          return;
        }
        requested.current = state.mode === "hold" ? "assist" : state.mode;
        wait(false);
        fail(true);
        next = performance.now() + 500;
      } finally { busy = false; }
    };
    const timer = window.setInterval(() => void tick(), 45);
    window.addEventListener("blur", clear);
    document.addEventListener("visibilitychange", clear);
    return () => {
      active = false;
      clear();
      lease.current = null;
      window.clearInterval(timer);
      window.removeEventListener("blur", clear);
      document.removeEventListener("visibilitychange", clear);
    };
  }, [threadId, controls]);
  const state = pose.pilot;
  if (!state || pose.mode !== "simulation") return null;
  const t = (zh: string, en: string) => chinese ? zh : en;
  const steering = state.mode === "manual" || state.mode === "assist";
  return <div className="flight-pilot" role="group" ref={panel} tabIndex={0}
    aria-label={t("仿真驾驶", "Simulation pilot")} onFocus={() => setFocus(true)}
    onBlur={() => { keys.current.clear(); padReady.current=null; setFocus(false); }}
    onKeyDown={event => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      if (/^Digit[123]$/.test(event.code)) {
        if (!event.repeat) choose((["manual", "assist", "auto"] as const)[Number(event.code[5]) - 1]);
      } else if (steering && mapped(controls, event.code)) {
        if (!event.repeat && !stale && !pending) keys.current.add(mapped(controls, event.code));
      } else return;
      event.stopPropagation();
      event.preventDefault();
    }}
    onKeyUp={event => keys.current.delete(mapped(controls, event.code))}>
    {(["manual", "assist", "auto"] as const).map((mode, i) =>
      <button key={mode} type="button" disabled={stale || pending || (pose.phase === "HOLDING" && state.mode === "auto")}
        aria-pressed={state.mode === mode} onClick={() => choose(mode)}>
        {chinese ? ["手动", "辅助", "自主"][i] : ["Manual", "Assist", "Auto"][i]}
      </button>)}
    <span role="status">{stale ? t("等待定位", "Waiting for pose")
      : error ? t("未接管，请重试", "Control unavailable")
      : pending ? t("正在悬停接管", "Taking control")
      : state.outcome === "no-route" ? t("没有安全航线，请手动调整位置", "No safe path. Move manually")
      : state.outcome === "settling" ? t("正在稳定机身", "Stabilizing")
      : state.outcome === "limited" ? t("已限制位移", "Movement limited")
      : state.outcome === "sensing" ? t("等待感知更新", "Waiting for sensors")
      : state.outcome === "stale" ? t("输入已过期", "Input expired")
      : state.outcome === "blocked" ? t("保护悬停", "Protective hold")
      : steering && focus ? [layout.slice(0, 4), t("移动", "move"), "·", layout.slice(4, 6), t("降升", "down/up"), "·", layout.slice(6), t("转向", "turn")].join(" ") : ""}</span>
  </div>;
}

export function FlightView({ chinese, workspace, threadId, sources, follow, ended = false, canvasRef, recording }: FlightProps) {
  const root = useRef<HTMLDivElement>(null);
  const ownCanvas = useRef<HTMLCanvasElement>(null);
  const canvas = canvasRef ?? ownCanvas;
  const [fullscreen, setFullscreen] = useState(false);
  const [choice, setChoice] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const view = choice ?? (follow ? "chase" : "map");
  const visual = views.find(([key]) => key === view)?.[0]
    ?? (import.meta.env.DEV ? stations.find(([key]) => key === view)?.[0] : undefined);
  const { pose, stale } = usePosition(threadId, !ended, Boolean(visual));
  const cameras = sources.filter(source => (source.kind === "simulation" || source.kind === "camera")
    && (source.ready || source.id === "gazebo-onboard"));
  const source = cameras.find(item => item.ready && "feed/" + item.id === view);
  const frame = useCameraFrame(threadId, !ended && source?.transport === "agent-core-frame" ? source.id : null, canvas);
  const label = (item: AgentCoreLiveSource) => {
    if (item.id === "gazebo-onboard") return chinese ? "机载" : "Onboard";
    if (item.id === "gazebo-render") return chinese ? "仿真" : "Gazebo";
    return item.label;
  };
  const select = (id: string) => {
    if (recording && !visual) return;
    setFailed(false);
    setChoice(id);
  };
  const { map } = sceneKeys(workspace, pose);
  const route = view === "map" ? pose?.route_points_m?.map(([x, y, z]) => ({ x, y, z })) : null;
  const waiting = visual && !pose;
  const cameraLost = view.startsWith("feed/") && !source;
  const heading = pose?.body_heading_deg;
  const t = (zh: string, en: string) => chinese ? zh : en;
  useEffect(() => {
    const check = () => setFullscreen(document.fullscreenElement === root.current);
    document.addEventListener("fullscreenchange", check);
    return () => document.removeEventListener("fullscreenchange", check);
  }, []);
  const fullLabel = fullscreen ? t("退出全屏", "Exit fullscreen") : t("全屏观看", "Fullscreen");
  return <div ref={root} className="flight-view">
    <div className="flight-screen">
      {!ended && pose?.execution_id && <PilotBar key={pose.execution_id}
        threadId={threadId} pose={pose} stale={stale} chinese={chinese} />}
      {visual && pose && !failed && <Observer key={pose.execution_id ?? threadId} canvasRef={canvas}
        chinese={chinese} pose={pose} view={visual} workspace={workspace} onFailure={() => setFailed(true)} />}
      {view === "map" && <InlineMissionMap threadId={threadId} chinese={chinese}
        routePositions={route?.length ? route : workspace.mission.compiledPlan?.routePositionsM ?? []}
        telemetry={pose} bounds={workspace.mapPack.boundsM}
        catalogKey={map} />}
      {source?.transport === "agent-core-frame" && <canvas key={source.id} ref={canvas} aria-label={label(source)} />}
      {source?.transport === "video" && source.url && <video src={source.url} autoPlay playsInline muted />}
      {source?.transport === "image" && source.url && <img src={source.url} alt={label(source)} />}
      {visual && failed && <div className="flight-notice" role="status">
        {t("三维画面不可用", "3D scene unavailable")}
        <button type="button" onClick={() => select(view)}>{t("重试", "Retry")}</button>
        <button type="button" onClick={() => select("map")}>{t("查看二维地图", "Show 2D map")}</button>
      </div>}
      {(waiting || cameraLost || (source?.transport === "agent-core-frame" && frame !== "ready")) &&
        <span className="flight-notice" role="status">{ended ? t("本次仿真已结束", "Simulation ended")
          : waiting ? t("等待仿真定位…", "Waiting for position…")
          : cameraLost || frame === "lost" ? t("画面中断，正在重连…", "Reconnecting camera…")
          : t("等待相机画面…", "Waiting for camera…")}</span>}
      {view==="perception" && pose && !failed && !stale && !ended &&
        <PerceptionStatus pose={pose} chinese={chinese} />}
      {visual && pose && !failed && <div className="flight-hud" aria-live="off">
        <span>{ended ? t("最后位置", "Last position") : stale ? t("定位已暂停", "Position paused")
          : t("仿真重建", "3D simulation")}</span>
        <span>{t("相对高度", "Relative height")} {pose.up_m!.toFixed(1)} m</span>
        {typeof heading === "number" && Number.isFinite(heading) && <span>
          <Compass aria-hidden="true" />{Math.round(heading) % 360}°
        </span>}
      </div>}
    </div>
    <div className="flight-bar">
      <div className="flight-modes" role="group" aria-label={t("切换运行视角", "Switch live view")}>
        {follow && views.map(([key, Icon, zh, en]) =>
          <button key={key} type="button" disabled={recording && !visual} onClick={() => select(key)} aria-pressed={view === key}>
            <Icon aria-hidden="true" />{t(zh, en)}
          </button>)}
        {import.meta.env.DEV && follow && map === "haining" && stations.map(([key, zh, en]) =>
          <button key={key} type="button" disabled={recording && !visual} onClick={() => select(key)}
            aria-pressed={view === key}>{t(zh, en)} · 3DGS</button>)}
        {cameras.map(item => <button key={item.id} type="button" disabled={recording || !item.ready}
          title={!item.ready ? t("机载相机尚未就绪", "Onboard camera not ready") : undefined}
          onClick={() => select("feed/" + item.id)} aria-pressed={source?.id === item.id}>
          {item.id === "gazebo-render" ? <Video aria-hidden="true" /> : <Camera aria-hidden="true" />}{label(item)}
        </button>)}
        <button type="button" disabled={recording} onClick={() => select("map")} aria-pressed={view === "map"}>
          <MapIcon aria-hidden="true" />{t("二维", "2D")}
        </button>
      </div>
      {document.fullscreenEnabled && <button type="button" className="flight-fullscreen" aria-label={fullLabel} title={fullLabel}
        onClick={() => { void (fullscreen ? document.exitFullscreen() : root.current?.requestFullscreen())?.catch(() => setFullscreen(false)); }}>
        {fullscreen ? <Minimize aria-hidden="true" /> : <Maximize aria-hidden="true" />}
      </button>}
    </div>
  </div>;
}
