import {
  angle,
  clamp,
  dist,
  flat,
  height,
  mix,
  moving,
  offset,
  occluded,
  laneHeading,
  opening,
  type Lane,
  framing,
  sidestep,
  path,
  peak,
  point,
  towards,
  vantage,
  visible,
  type Actor,
  type Field,
  type Place,
  type Point,
  type Stop,
  type Landmark,
  siteNames,
  isVisual,identifySite,
} from "../world/space";

import {elevation} from "../world/atlas";
import {colorName} from "../world/mind";
import {breeze,phase,sunlight} from "../world/geography";
import type {Vision} from "../view/vision";
import { Approach, Frontier, localize, odometry, navigate, register, trustMatch, Revisits, type Fix, type Scan } from "./scout";

export const modes = ["manual", "assist", "auto"] as const;
export type Mode = (typeof modes)[number];
export const presets = {
  Relaxed: [4, 2, 1, 1.4],
  Cinematic: [5, 1.5, 0.7, 1.5],
  Explorer: [9, 4, 1.4, 1.2],
  Endurance: [5.5, 1.8, 0.95, 1.35],
  Efficient: [10, 3, 1.1, 1],
  Precise: [3, 2.5, 0.9, 0.8],
  Custom: [6, 3, 1.2, 1],
};
// Small local regression policy fitted to the best simulated demonstration.
// Features: remaining leg length, closing speed, heading error and depth.
// The model may ease the commanded speed but can never lift a flight limit.
export type Lesson = [number, number, number, number, number];
export function features(s: Pick<State,"p"|"v"|"yaw"|"range">, goal: Point): Lesson {
  const d = flat(s.p, goal),
    yaw = towards(s.p, goal);
  const approach = s.v.x * Math.sin(yaw) + s.v.y * Math.cos(yaw);
  return [
    Math.min(20, d) / 10,
    approach / 6,
    Math.abs(angle(yaw - s.yaw)) / Math.PI,
    Math.min(24, ...s.range.slice(9, 16)) / 24,
    0,
  ];
}
export function predict(lessons: Lesson[], input: Lesson) {
  let weight = 0,
    speed = 0;
  for (const row of lessons) {
    let error = 0;
    for (let i = 0; i < 4; i++) error += (row[i] - input[i]) ** 2;
    const kernel = Math.exp(-error * 11);
    weight += kernel;
    speed += kernel * row[4];
  }
  return weight < 0.02 ? Infinity : Math.max(1.2, speed / weight);
}
export const defaults = {
  lessons: [] as Lesson[],
  style: "Explorer" as keyof typeof presets,
  tuning: [6, 3, 1.2, 1],
  weather: "clear",
  art:undefined as import("../world/art").Art|undefined,
  regions:[] as import("../world/neural").Region[],
  wind: 1,
  cycle: false,
  hour: 16.5,
  color: "#f5be49",
  name: "Skylark",
  kit: "depth",
  optic: "standard",
  mount: "fixed",
  sensor: "kit",
  shirts: {} as Record<number,string>,
  battery: 1,
  blades: 1,
  motor: 1,
  frameMass: 0,
  payload: 0,
  realism: false,
  assist: "level" as "level" | "wall" | "course" | "focus" | "lane" | "bypass",
  spacing: 4,
  motorVolume: .8,
  ambience: .8,
  voiceVolume: 1,
  vibration: true,
  descent: 2.5,
  zh: false,
};
export type Config = typeof defaults;
export type World = { indoor?:boolean; field: Field; places: Place[]; home: Point; actors: Actor[]; lanes?:Lane[]; map: string };
export const challenges = [
  ["First flight", "初次起飞"],
  ["Lake orbit", "湖畔漫游"],
  ["Clock tower", "寻找钟楼"],
  ["Five landmarks", "校园摄影师"],
  ["Golden hour", "黄昏时分"],
  ["Bird’s eye", "鸟瞰校园"],
  ["Fog return", "迷雾归航"],
  ["Economy flight", "最佳航线"],
  ["Facade inspection", "外墙巡检"],
  ["Bridge inspection", "桥梁巡检"],
  ["Survey grid", "校园测绘"],
  ["Supply drop", "模拟配送"],
  ["Field survey", "农田巡视"],
  ["Search beacon", "搜救信标"],
  ["Sensor check", "设备检查"],
  ["Motor fault", "故障返航"],
  ["Solar array drill", "光伏板模拟巡检"],
  ["Depth outage", "测距中断处置"],
];
export const badges = [
  "Hello, Sky!",
  "Welcome Home",
  "Golden Hour",
  "A New Perspective",
  "Campus Explorer",
  "Smooth Operator",
  "Trust the Pilot",
  "Back Before Dark",
];
export function queueKey(s: State) {
  return JSON.stringify([s.sequence,s.done.length,s.stops.map(q=>[q.x,q.y,q.z,q.name,q.shot,q.review,q.dwell])]);
}

export type Command =
  | {kind:"vision";reading:Vision;t:number;sequence:number;yaw:number;source?:Point}
  | { kind: "mode"; mode: Mode }
  | { kind: "go"; stops: Stop[]; home: boolean; challenge?: number; limit?:number; tuning?:number[] }
  | { kind:"reorder"; from:number; to:number; key:string }
  | { kind: "detour"; stop: Stop }
  | { kind: "cancel" | "cancelReturn" }
  | { kind:"scout"; blind?:boolean; seek?:boolean; target?:Landmark; pacing?:number[]; history?:Point[] }
  | { kind: "turn"; degrees: number }
  | { kind: "focus"; point?: Point; actor?:number }
  | { kind:"race"; gates:Point[] }
  | { kind: "insert"; stops: Stop[] }
  | { kind: "input"; axes: number[] }
  | { kind: "pause"; value: boolean }
  | { kind: "config"; settings: Config }
  | { kind: "capture"; id: number; ok: boolean; quality?: number; subject?:Vision }
  | { kind: "home" | "launch" | "hold" | "reset" | "repair" | "land" }
  | { kind: "speed"; value: number };
export const initial = (home: Point) => ({
  p: { ...home },
  v: point(),
  a: point(),
  yaw: 0,
  rate: 0,
  t: 0,
  mode: "assist" as Mode,
  armed: false,
  paused: false,
  crash: false,
  phase: "ready",
  route: [] as Point[],
  stops: [] as Stop[],
  done: [] as Stop[],
  origin: { ...home },
  message: "",
  reason: "",
  heading: undefined as number | undefined,
  lock: undefined as Point | undefined,
  subject: undefined as number|undefined,
  race: undefined as {gates:Point[];next:number;time?:number}|undefined,
  course: 0,
  survey: 0,
  outfit: undefined as {index:number; t:number; color:string; stable?:string; changed?:number}|undefined,
  vision: undefined as (Vision & {t:number; yaw:number;source?:Point})|undefined,
  discoveries: [] as {p:Point;label:string;confidence:number}[],
  explored: [] as Point[],
  blocked: [] as Point[],
  lastRecovery: 0,
  scans: [] as Scan[],
  history: [] as Point[],
  fix: undefined as Fix|undefined,
  // Sortie totals survive command replacement, manual takeover and saves.
  // Mission-local photos and done are deliberately reset by a new order.
  reviews:0,
  clockGaps:0,
  visionUpdates:0,
  visualControl:0,
  alignments:0,
  riskSamples:0,
  riskAdjustments:0,
  languageAdjustments:0,
  lastRisk:-1,
  visualStamp:-1,
  policy: undefined as ReturnType<typeof navigate>,
  mapped: 0,
  trail: [] as Point[],
  tracking: false,
  blind: false,
  corrections:0,
  revisits:0,
  seek:false,
  target:undefined as Landmark|undefined,
  inspected:[] as Point[],
  sightings:0,
  pacing:[] as number[],
  found:false,
  sweeps: 0,
  best: undefined as (Stop & {rank:number}) | undefined,
  lane: undefined as number|undefined,
  bypass: 0,
  caution: 0,
  lastEnergy: 100,
  lastQuality: -1,
  learned: Infinity,
  recommendations: 0,
  limited: 0,
  range: [] as number[],
  rangeLimit:0,
  actors: [] as Point[],
  light: 1,
  wet: 0,
  snow: 0,
  sight: 100,
  scan: 0,
  dropoutUntil: 0,
  freshScans: 0,
  coverage: -1,
  energy: 100,
  length: 0,
  furthest: 0,
  speed: 0,
  mission: -1,
  returning: false,
  recalled: false,
  landHere: false,
  goHome: false,
  wait: 0,
  settled: 0,
  capture: 0,
  photos: 0,
  failed: false,
  autonomous: true,
  avoid: 0,
  load: 0,
  fault: false,
  checks: 0,
  peakAcceleration: 0,
  day: 0,
  flight: 0,
  started: 0,
  speedLimit: Infinity,
  sequence: 0,
  events: [] as { t: number; label: string }[],
  result: "",
  iteration: 0,
});
export type State = ReturnType<typeof initial>;

// Presentation only. Use both recorded velocities for smooth acceleration.
// Limit Hermite tangents to twice the secant, so no axis can overshoot.
type Pose = Pick<State, "p" | "v" | "t" | "armed">;
export function trace(a: Pose, b: Pose, fraction: number) {
  const dt=b.t-a.t, f=clamp(fraction,0,1);
  if(!(dt>0 && dt<=.15) || a.armed!==b.armed || !a.v || !b.v)
    return mix(a.p,b.p,f);
  const axis=(key:"x"|"y"|"z")=>{
    const start=a.p[key], d=b.p[key]-start;
    const u=a.v[key]*dt, v=b.v[key]*dt;
    const line=start+d*f;
    if(!Number.isFinite(u+v) || !d || (!u && !v))return line;
    const limit=(step:number)=>clamp(step/d,0,2)*d;
    return line+f*(1-f)*((1-f)*(limit(u)-d)-f*(limit(v)-d));
  };
  return point(axis("x"),axis("y"),axis("z"));
}

// Never extrapolate a flight state past a confirmed pose.
export function interpolate(a: State, b: State, t: number): State {
  if (
    b.paused ||
    a.paused ||
    b.crash ||
    a.crash ||
    a.sequence !== b.sequence ||
    a.armed !== b.armed ||
    b.t <= a.t ||
    b.t - a.t > 0.15 ||
    t >= b.t
  )
    return b;
  const f = clamp((t - a.t) / (b.t - a.t), 0, 1);
  return {
    ...b,
    t: Math.max(a.t, t),
    p: trace(a,b,f),
    a: mix(a.a, b.a, f),
    v: mix(a.v, b.v, f),
    speed: a.speed + (b.speed - a.speed) * f,
    yaw: a.yaw + angle(b.yaw - a.yaw) * f,
  };
}
export function lidar(c:Config) {
  return c.sensor==="laser" || ((!c.sensor || c.sensor==="kit") && c.kit==="lidar");
}
export function optics(c:Config) {
  return c.optic==="wide" ? 74 : c.optic==="tele" ? 35 : 51;
}
export function equipment(c: Config) {
  const accessories=(c.optic==="tele"?.12:c.optic==="wide"?.045:0) +
    (c.mount==="stabilized" && c.kit!=="gimbal"?.17:0) + (c.sensor==="laser" && c.kit!=="lidar"?.12:0);
  const mass =
    2.125 + accessories + (c.payload ?? 0) + (c.frameMass ?? 0) +
    0.48 * (c.battery - 1) +
    (c.kit === "gimbal" ? 0.23 : c.kit === "lidar" ? 0.12 : 0) +
    0.04 * (c.blades - 1);
  return {
    mass,
    wh: 77 * c.battery,
    power: (185 * (mass / 2.125) ** 1.5) / c.blades + (lidar(c) ? 15 : 7) + 30*accessories,
  };
}
const dt = 1 / 120;
// Measure a forward crossing in the same vertical plane as the visible ring.
export function crossedGate(origin:Point,gate:Point,p:Point,v:Point,dt:number) {
  const dx=gate.x-origin.x,dy=gate.y-origin.y;
  const past=(p.x-gate.x)*dx+(p.y-gate.y)*dy,rate=v.x*dx+v.y*dy;
  if(!(rate>0 && past>=0 && past<rate*dt))return false;
  const t=past/rate;
  return Math.hypot(p.x-v.x*t-gate.x,p.y-v.y*t-gate.y,p.z-v.z*t-gate.z)<=1.55;
}

// Reject a merely exposed thumbnail for a named landmark. Keep ordinary
// survey frames separate, since they can still carry range information.
export const minimumPhoto = (stop?:Stop) => (stop?.place || stop?.identify) && stop.look ? 30 : 10;
export const documented = (stop:Stop) => !!stop.shot && stop.takenAt!==undefined &&
  Number.isFinite(stop.quality) && stop.quality!>=minimumPhoto(stop) &&
  (!stop.identify || stop.observed===stop.identify);

export function restore(home:Point,saved?:State) {
  const state=initial(home);
  if(!saved)return state;
  return {...state,...saved,reviews:saved.reviews??
    saved.done.filter(stop=>stop.review && documented(stop)).length};
}

export class Pilot {
  s: State;
  private frontier=new Frontier();
  private revisits=new Revisits();
  axes = [0, 0, 0, 0];
  constructor(
    public w: World,
    public c: Config,
    state?: State,
  ) {
    this.s = restore(w.home,state);
    this.s.paused = false;
    this.s.speedLimit ??= Infinity;
    for(const scan of this.s.scans) this.frontier.integrate(scan);
    this.sense();
  }
  say(en: string, zh: string) {
    const s = this.s;
    s.message = this.c.zh ? zh : en;
    s.events.push({ t: s.t, label: s.message });
    if (s.events.length > 96) s.events.shift();
  }
  // Inspect the remaining legs before committing a replacement mission.
  // Keep only the next path in state so each departure still uses a fresh pose.
  private reachable(stops: Stop[], home: boolean, tuning=this.tuning, limit=this.s.speedLimit) {
    const s = this.s;
    let start = s.p;
    const speed = Math.min(limit,tuning[0]);
    const margin = tuning[3];
    for (const q of stops) {
      if (![q.x,q.y,q.z].every(Number.isFinite) || q.z > 105 || q.z < .5 ||
          height(this.w.field,q.x,q.y,.5,q.z+.5) > q.z-.5 ||
          !path(this.w.field,start,q,speed,4,margin)) return false;
      start = q;
    }
    return !home || !!path(this.w.field,start,{...(s.armed ? s.origin : s.p),z:4},speed,4,margin);
  }
  private cameraSince=-1;
  private clearAdvice() {
    this.approach.clear();
    this.sweep=undefined;
    this.s.policy=this.s.vision=undefined;
    this.s.caution=0;
    this.cameraSince=this.s.t;
  }
  command(cmd: Command): true | void {
    const s = this.s;
    if(cmd.kind==="vision") {
      // A late GPU readback belongs to the capture pose. Never project a
      // facade from the newer control position, or fuse it after a fly-by.
      const currentPose=s.fix?.p??s.p;
      const source=cmd.source??currentPose;
      const {near:channels,confidence,range,detail,balance}=cmd.reading;
      if(cmd.t<this.cameraSince || ![confidence,range,detail,balance].every(Number.isFinite) ||
         confidence<0 || confidence>1 || range<0 ||
         (channels && (channels.length!==3 || !Array.from(channels).every(x=>x>=0 && x<=1))))return;
      if(![source.x,source.y,source.z,cmd.t,cmd.yaw].every(Number.isFinite) ||
         dist(source,currentPose)>2 || Math.abs(source.z-currentPose.z)>.85)return;
      if(!s.armed || s.paused || s.crash || s.dropoutUntil || s.sequence!==cmd.sequence ||
        cmd.t>s.t || s.t-cmd.t>.45 || Math.abs(angle(cmd.yaw-s.yaw))>.24 ||
        (s.vision && cmd.t<=s.vision.t)) return;
      const prev=s.vision, current=cmd.reading.near;
      const smoothing=prev?.near && prev.source && dist(prev.source,source)<1.25 && prev.near.length===3 && cmd.t-prev.t<.35 &&
        Math.abs(angle(prev.yaw-cmd.yaw))<.12 ?prev.near:undefined;
      const near=smoothing?current?.map((x,i)=>.7*x+.3*smoothing[i]):current;
      s.vision={...cmd.reading,near,t:cmd.t,yaw:cmd.yaw,source:{...source}};
      if(near) s.visionUpdates++;
      const v=s.vision;
      // Compare repeated readings of the same simulated person. A change
      // requested by the scene editor is not evidence of a visible change.
      if(v.person && this.w.actors[v.person.index]?.kind<=2 && colorName(v.person.color,false)) {
        const {index,color}=v.person;
        const prior=s.outfit?.index===index && cmd.t-s.outfit.t<3 ? s.outfit:undefined;
        const confirmed=prior?.color===color && cmd.t-prior.t<=.85;
        const changed=confirmed && prior.stable && prior.stable!==color;
        s.outfit={index,color,t:cmd.t,stable:confirmed?color:prior?.stable,changed:changed?cmd.t:prior?.changed};
      }
      if(v.confidence>=.65 && (v.label==="facade" || v.label==="canopy") && v.range>1 && v.range<Math.min(29,s.sight)) {
        const p=offset(source,cmd.yaw,v.range);
        if(!s.discoveries.some(x=>flat(x.p,p)<5)) {
          s.discoveries.push({p,label:v.label,confidence:v.confidence});
          if(s.discoveries.length>64) s.discoveries.shift();
        }
      }
      return;
    }
    if (cmd.kind === "pause") {
      this.clearAdvice();
      s.paused = cmd.value;
      this.axes = [0, 0, 0, 0];
      return;
    }
    if (cmd.kind === "config") {
      this.clearAdvice();
      this.c = cmd.settings;
      this.match=undefined;
      this.sense();
      return;
    }
    if (cmd.kind === "reset" || cmd.kind === "repair") {
      this.cameraSince=-1;
      this.approach.clear();
      this.s = { ...initial(this.w.home), sequence: s.sequence };
      this.axes = [0, 0, 0, 0];
      this.sense();
      return;
    }
    if (s.crash || (s.paused && cmd.kind !== "capture")) return;
    if (cmd.kind === "input") {
      this.axes = cmd.axes;
      return;
    }
    if (cmd.kind === "capture") {
      if (s.capture !== cmd.id || !cmd.id) return;
      s.capture = 0;
      if (cmd.quality !== undefined) s.lastQuality = cmd.quality;
      const goal=s.stops[0];
      const usable=cmd.ok && (cmd.quality===undefined ? !goal?.place :
        Number.isFinite(cmd.quality) && cmd.quality>=minimumPhoto(goal));
      const detected=cmd.subject?.landmark;
      const observed=detected && Number.isFinite(detected.score) && detected.score>=.88 &&
        detected.score<=1 ? (detected.source==="clip" && isVisual(detected.name) ?
          detected.name : identifySite(detected.name)) : undefined;
      if(s.target && goal?.look && s.tracking && s.blind){
        const fix=s.fix;
        const range=s.range[12],look=goal.look;
        const fresh=fix && fix.confidence>=.65 && !s.dropoutUntil && s.t>=s.scan && s.t-s.scan<.14;
        const approach=fix && flat(fix.p,goal)<.5 && Math.abs(angle(towards(fix.p,look)-s.yaw))<.08;
        const aligned=fresh && approach && range>1 && range<Math.min(36,s.sight) &&
          flat(offset(fix.p,s.yaw,range),look)<4;
        const accepted=usable && aligned && observed===s.target && (cmd.quality??0)>=30;
        if(accepted){
          goal.takenAt=s.t;
          goal.quality=cmd.quality;
          goal.observed=observed;
          s.photos++;
          s.sightings++;
          const previous=s.done.find(q=>q.observed===s.target && q.look && flat(q.look,look)<.25 &&
            documented(q) && q.takenAt!<s.t && flat(q,goal)>1.7);
          if(previous && goal.review){
            s.reviews++;
            s.found=true;
            s.best={...goal,rank:cmd.quality!};
            s.survey=0;
            this.advance();
            return;
          }
        }
        if(!cmd.ok && cmd.quality===undefined){
          s.failed=true;
          this.home();
          this.say("Could not save search photo · returning","无法保存搜寻照片，正在返航");
          return;
        }
        if(!goal.review && this.retry())return;
        this.advance();
        return;
      }
      const expected=goal?.identify ?? (this.w.field.atlas && goal?.place && identifySite(goal.name));
      const mismatch=usable && expected && observed!==expected && (!!goal?.identify || !!observed);
      if (mismatch) {
        if(this.retry())return;
        s.failed=true;
        this.home();
        this.say("Landmark unconfirmed · returning","未能从画面确认地标，正在返航");
        return;
      }
      if (!usable && cmd.quality !== undefined && this.retry()) return;
      if (usable) {
        s.photos++;
        if (goal) {
          goal.quality = cmd.quality;
          if (observed) goal.observed=observed;
          goal.takenAt = s.t;
          if(goal.review && documented(goal))s.reviews++;
          if(s.tracking) {
            const facade=cmd.subject?.label==="facade" && cmd.subject.confidence>=.65 &&
              cmd.subject.range>0 && cmd.subject.range<Math.min(29,s.sight);
            if(facade) s.found=true;
            const rank=(goal.quality??0)+(facade?(s.seek?110:24):0);
            if(rank>(s.best?.rank??0)) s.best={...goal,rank};
            // A sharp photo of foliage still leaves a building request open.
            // Keep the picture, but ask for an independent line of sight.
            if(s.seek && !s.found && goal.look && !goal.review && this.retry())return;
          }
        }
        this.advance();
      } else {
        s.failed = true;
        this.home();
        this.say("Shot unavailable · returning", "未取得有效照片，正在返航");
      }
      return;
    }
    if (cmd.kind === "focus") {
      s.lock = cmd.point;
      s.subject = cmd.point && cmd.actor!==undefined && this.w.actors[cmd.actor]?cmd.actor:undefined;
      return;
    }
    if (cmd.kind === "cancelReturn" && !s.returning) {
      s.goHome = false;
      this.say("Hold after the last objective", "完成目标后悬停");
      return true;
    }
    if (cmd.kind === "cancel" || cmd.kind === "cancelReturn") {
      if (!s.armed || s.energy < 10 || s.phase === "landing") {
        this.say("Cannot cancel in this state", "当前状态无法取消");
        return;
      }
      s.stops = [];
      s.returning = s.landHere = s.goHome = false;
      s.failed = true;
      s.survey = 0;
      this.command({kind:"hold"});
      this.say("Cancelled · holding", "已取消，原地悬停");
      return true;
    }
    if (cmd.kind === "turn") {
      if (!s.armed || s.phase === "landing") return;
      this.command({kind:"hold"});
      s.heading = angle(s.yaw + cmd.degrees * Math.PI/180);
      return true;
    }
    if (s.blind && s.armed && ["insert","detour","go","reorder"].includes(cmd.kind)){
      this.say("No prior map · finish the survey before loading a mapped route","无图探索中，落地后可加载地图航线");
      return;
    }
    if (cmd.kind==="reorder") {
      const { from, to, key } = cmd;
      if (s.dropoutUntil || !s.armed || s.mode!=="auto" || s.returning || s.phase==="landing" ||
          s.capture || s.survey || s.mission>=0 || key!==queueKey(s) ||
          ![from,to].every(i=>Number.isInteger(i) && i>=0 && i<s.stops.length) ||
          s.stops.some(q=>q.action || q.review || q.ring)) {
        this.say("Route changed or locked", "航线已变化或当前任务不可调整");
        return;
      }
      const next = s.stops.slice();
      next.splice(to,0,...next.splice(from,1));
      if (!this.reachable(next,s.goHome)) {
        this.say("No clear route · mission unchanged","航点不可达，保留原任务");
        return;
      }
      s.stops=next;
      this.plan();
      this.say("Replanned from here", "已从当前位置重新规划");
      return true;
    }
    if (cmd.kind==="insert" || cmd.kind==="detour") {
      const stops=cmd.kind==="insert"?cmd.stops:[cmd.stop];
      if (s.dropoutUntil || s.energy<10 || !s.armed || s.phase==="landing" ||
          !stops.length || s.stops.length+stops.length>256) {
        this.say("Cannot add stops · route unchanged","暂时无法插入航点，保留原航线");
        return;
      }
      if (!this.reachable([...stops,...s.stops],s.goHome || s.returning)) {
        this.say("No clear route · mission unchanged","航点不可达，保留原任务");
        return;
      }
      this.prepend(stops);
      if (s.mode === "auto") return true;
      return;
    }
    if (cmd.kind === "scout") {
      if(cmd.target && (!cmd.blind || (!isVisual(cmd.target) && !identifySite(cmd.target)) || !this.w.field.atlas || this.w.indoor))return;
      if (s.armed || s.energy<=20) {
        this.say("Start on the ground with over 20% charge","请落地并充电至 20% 以上");
        return;
      }
      // Seek low facades at window height. A wider outdoor survey can
      // cross the canopy of smaller trees and see further.
      const z=Math.min(this.w.indoor?3:cmd.target?(cmd.target==="Footbridge"?3.1:isVisual(cmd.target)?8:12):cmd.seek?3.1:9,this.w.field.ceiling??110);
      const lift={...s.p,z};
      if(cmd.blind) {
        if(peak(this.w.field,s.p,lift,.95,true)>.25) {
          this.say("Launch column blocked","起飞上方有障碍");
          return;
        }
        s.mode="assist";
        this.command({kind:"launch"});
        if(!s.armed) return;
        s.blind=s.autonomous=s.goHome=true;
        s.mode="auto";s.phase="cruise";
        s.route=[lift];s.stops=[lift];
        s.fix={p:{...s.origin},t:s.t,error:.015,confidence:.985};
        this.match=this.sweep=undefined;
        this.say("Local odometry · no GPS or prior map","无 GPS 探索 · 从起点测距建图");
      }
      if (cmd.blind || this.command({kind:"go",stops:[lift],home:true})) {
        this.levels=[];
        s.survey=8;
        s.tracking=true;
        s.seek=!!cmd.seek || !!cmd.target;
        s.target=cmd.target;
        s.pacing=cmd.pacing?.slice(0,8)??[];
        s.scans=[];
        s.history=cmd.blind?[]:cmd.history?.slice(-64)??[];
        this.frontier=new Frontier();
        this.revisits=new Revisits();
        return true;
      }
      return;
    }
    if (cmd.kind === "speed") {
      if(!Number.isFinite(cmd.value))return;
      s.speedLimit = clamp(cmd.value, 1, 14);
      this.say("Speed limit updated", "已调整限速");
      return true;
    }
    if (cmd.kind === "mode" || cmd.kind === "hold") {
      const next = cmd.kind === "mode" ? cmd.mode : "assist";
      if (next === s.mode && cmd.kind !== "hold") return true;
      this.axes = [0, 0, 0, 0];
      s.mode = next;
      this.clearAdvice();
      s.course = s.yaw;
      s.heading = undefined;
      s.capture = 0;
      s.wait = 0;
      s.settled = 0;
      s.route = [];
      s.reason = "";
      s.avoid = s.caution = 0;
      s.learned = Infinity;
      if (next === "auto" && s.armed) {
        if (s.landHere) {
          if (height(this.w.field, s.p.x, s.p.y, 1) > 0.25) {
            s.mode = "assist";
            s.phase = "hold";
            this.say("Find open ground", "请移到空旷地点降落");
            return;
          }
          s.phase = "landing";
        } else if(s.blind) {
          const anchor=s.fix?.p;
          const resume=s.stops[0];
          const fresh=anchor && s.fix && s.fix.confidence>=.65 && !s.dropoutUntil &&
            s.t>=s.scan && s.t-s.scan<.14;
          if(!fresh) {
            s.mode="assist";s.phase="hold";
            this.say("Waiting for fresh local measurements","等待新的定位和测距数据");
          } else if(s.returning || !resume) this.home();
          else if(dist(anchor,resume)<.25 ||
                  (Math.abs(anchor.z-resume.z)<.4 && this.frontier.corridor(anchor,resume))) {
            s.route=[resume];s.phase="cruise";
          } else if(s.tracking && !resume.review && !resume.action && s.stops.length===1 &&
                    anchor.z>1.5 && (s.survey || resume.shot)) {
            // A survey point can be replaced, but an unobserved one cannot be
            // credited. Stop, then measure a new sector at the takeover height.
            if(resume.shot) s.survey=Math.min(8,s.survey+1);
            s.stops=[];s.phase="hold";s.sweeps=0;
            this.frontier=new Frontier();
            s.mapped=0;
            this.say("Rescanning from here","正在从当前位置重新测量");
          } else {
            s.mode="assist";s.phase="hold";
            this.say("Outside measured corridor · holding","已离开实测走廊，保持悬停");
          }
          return s.mode==="auto" ? true : undefined;
        } else if (s.returning && flat(s.p, s.origin) < 0.6 && s.p.z < 4) {
          s.phase = "landing";
        } else {
          if (!this.reachable(s.stops,s.goHome || s.returning)) {
            s.mode = "assist";
            s.phase = "hold";
            this.say("No clear route · holding", "剩余航线不可达，辅助悬停");
            return;
          }
          this.plan();
          if (s.mode !== "auto") return;
        }
      } else if (s.armed) {
        s.autonomous = false;
        s.phase = next === "manual" ? "manual" : "hold";
      }
      this.say("Control · " + next, "控制权已切换 · " + { manual: "手动", assist: "辅助", auto: "自主" }[next]);
      return true;
    }
    if (cmd.kind==="go" && s.armed && (s.phase==="landing" || s.dropoutUntil || s.energy<10)) {
      this.say("Still landing, recovering or low on energy · route unchanged","正在降落、等待测距或电量不足，保留原航线");
      return;
    }
    if (cmd.kind === "go" && (!cmd.stops.length || cmd.stops.length > 256 ||
        !this.reachable(cmd.stops,cmd.home,cmd.tuning,cmd.limit ?? (s.armed ? s.speedLimit : 14)))) {
      this.say("No clear route · mission unchanged", "航点不可达，保留原任务");
      return;
    }
    if(cmd.kind==="race"){
      if(s.armed || s.crash || s.paused || s.energy<20 || cmd.gates.length<2 || cmd.gates.length>32 ||
         cmd.gates.some((q,i)=>![q.x,q.y,q.z].every(Number.isFinite) ||
           q.z<3 || q.z>Math.min(100,this.w.field.ceiling??110)-1 ||
           height(this.w.field,q.x,q.y,1.8)>q.z-2 || flat(q,cmd.gates[i-1]??s.p)<3) ||
         !this.reachable(cmd.gates,true)){
        this.say("Redraw with clear, separated gates","请在开阔处重画赛道，间隔至少 3 米");
        return;
      }
      s.mode="assist";
      if(!this.command({kind:"launch"}))return;
      s.race={gates:cmd.gates.map(({x,y,z})=>point(x,y,z)),next:0};
      return true;
    }
    if (cmd.kind === "launch" && s.armed) return;
    if (!s.armed) {
      if (cmd.kind === "home" || cmd.kind === "land") return;
      if (s.energy < 10) {
        this.say("Recharge in Hangar", "请到机库充电");
        return;
      }
      Object.assign(s, initial(s.p), {
        energy: s.energy,
        lastEnergy: s.energy,
        wet:s.wet,snow:s.snow,
        course: s.yaw,
        lock: s.lock,subject:s.subject,
        t: s.t,
        armed: true,
        started: s.t,
        mode: s.mode,
        autonomous: cmd.kind === "go" || s.mode === "auto",
        yaw: s.yaw,
        sequence: s.sequence + 1,
      });
      this.sense();
    }
    if (cmd.kind === "launch") {
      if (s.mode === "auto") {
        s.stops = [{ ...s.p, z: 6 }];
        this.plan();
      } else {
        s.autonomous = false;
        s.phase = "launch";
      }
      this.say("Lifting off", "正在起飞");
      return true;
    }
    this.axes = [0, 0, 0, 0];
    if (cmd.kind === "home") {
      if (s.stops.length || s.survey) {
        s.recalled=!s.failed;
        s.failed=true;
      }
      this.home();
      return s.mode==="auto" ? true : undefined;
    }
    if (cmd.kind === "land") {
      if (height(this.w.field, s.p.x, s.p.y, 1) > 0.25) {
        this.say("Find open ground", "请移到空旷地点降落");
        return;
      }
      if (s.stops.length || s.survey) s.failed = true;
      s.survey = 0;
      s.stops = [];
      s.route = [];
      s.mode = "auto";
      s.phase = "landing";
      s.returning = false;
      s.landHere = true;
      s.capture = 0;
      return true;
    }
    if (cmd.kind !== "go" || !cmd.stops.length) return;
    this.clearAdvice();
    s.mode = "auto";
    if (cmd.limit!==undefined) s.speedLimit = clamp(cmd.limit,1,14);
    if (cmd.tuning) this.c={...this.c,style:"Custom",tuning:cmd.tuning,lessons:[]};
    s.tracking=s.seek=s.found=false;
    s.stops = cmd.stops;
    s.survey = 0;
    s.goHome = cmd.home;
    s.returning = false;
    s.landHere = false;
    s.mission = cmd.challenge ?? -1;
    s.done = [];
    s.failed = false;
    s.recalled = false;
    s.photos = 0;
    s.lastQuality = -1;
    s.load = s.mission === 11 ? 0.32 : 0;
    s.checks = 0;
    s.dropoutUntil = 0;
    s.freshScans = 0;
    this.plan();
    if (s.mode === "auto") {
      this.say("Course set", "已规划航线");
      return true;
    }
    return;
  }
  private prepend(stops: Stop[]) {
    this.clearAdvice();
    const s = this.s;
    s.tracking=s.seek=s.found=false;
    s.survey=0;
    s.stops.unshift(...stops);
    if (s.returning) s.goHome = true;
    s.returning = false;
    s.landHere = false;
    s.mode = "auto";
    this.axes = [0,0,0,0];
    this.plan();
    if (s.mode === "auto") this.say("Detour · keeping mission", "临时调整，保留原任务");
  }
  home() {
    const s = this.s;
    s.mode = "auto";
    s.stops = [];
    s.returning = true;
    s.survey = 0;
    s.landHere = false;
    s.goHome = true;
    if(s.blind) {
      // Breadcrumbs come exclusively from this flight. Do not replace them
      // with a route through unmeasured space if a corridor becomes blocked.
      const anchor=s.fix?.p;
      s.route=[];s.capture=s.wait=s.avoid=0;
      if(!anchor || !s.fix || s.fix.confidence<.65) {
        s.mode="assist";s.phase="hold";s.failed=true;
        this.say("Odometry lost · holding","相对定位失效，保持悬停");
        return;
      }
      const back=s.trail.slice().reverse().filter((q,i)=>i || dist(q,anchor)>.25);
      if(!back.length && flat(anchor,s.origin)>.25) back.push({...s.origin,z:anchor.z});
      s.route=back;s.phase="return";
      this.say("Retracing local observations","沿本次实测轨迹返航");
      return;
    }
    if (s.tracking && s.trail.length) {
      const route=s.trail.slice().reverse().map(q=>({...q}));
      route.push({...s.origin,z:4});
      if(route.every((q,i)=>peak(this.w.field,route[i-1]??s.p,q,.85,true)<Math.min(q.z,(route[i-1]??s.p).z)-.7)) {
        s.route=route.filter((q,i)=>i || dist(q,s.p)>.2);
        s.capture=0;s.wait=0;s.phase="return";s.avoid=0;
        this.say("Retracing observed corridor","沿实测通道原路返航");
        return;
      }
    }
    this.plan();
    if (s.mode === "auto") this.say("Returning to launch", "正在返航");
  }
  get tuning() {
    return this.c.style === "Custom" ? this.c.tuning : presets[this.c.style];
  }
  plan() {
    const s = this.s;
    s.capture = 0;
    s.wait = 0;
    s.settled = 0;
    s.coverage = -1;
    s.avoid = 0;
    s.learned = Infinity;
    const goal: Stop | undefined = s.returning ? { ...s.origin, z: 4 } : s.stops[0];
    if (!goal) {
      s.route = [];
      s.phase = "hold";
      return;
    }
    const route = path(this.w.field, s.p, goal, Math.min(s.speedLimit, this.tuning[0]), 4, this.tuning[3]);
    if (!route) {
      s.route = [];
      s.mode = "assist";
      s.phase = "hold";
      s.failed = true;
      this.say("No clear route · holding", "未找到安全路线，辅助悬停");
      return;
    }
    s.route = route;
    s.phase = s.returning ? "return" : "cruise";
  }
  advance() {
    const s = this.s,
      stop = s.stops.shift();
    if (!stop) return;
    // An abandoned survey candidate contributes no photographic evidence.
    if(!s.tracking || !stop.shot || stop.takenAt!==undefined) s.done.push(stop);
    if (stop.action === "drop") {
      if(stop.takenAt===undefined || (stop.quality??0)<10 || dist(s.p,stop)>1 ||
         s.actors.some((a,i)=>flat(a,stop)<this.w.actors[i].radius+1.5)){
        s.failed=true;
        this.home();
        this.say("Drop zone unconfirmed · cargo retained","投放区未确认，携货返航");
        return;
      }
      s.load=0;
    }
    if (stop.action === "fault") s.fault = true;
    if (stop.action==="interrupt") {
      s.dropoutUntil=s.t+1.4;
      s.caution=s.bypass=0;
      s.freshScans=0;
      s.learned=Infinity;
      s.range=[];
    }
    if (stop.action==="restore" && s.freshScans>=3) s.checks++;
    if (stop.action === "check" && s.range.some((d) => d > 0) && s.energy > 10) s.checks++;
    if (!stop.pass)
      this.say((stop.name ?? "Point") + " · reached", (stop.name ?? "目标") + " · 已抵达");
    if(s.survey>0 && !s.stops.length && this.explore()) return;
    if(s.tracking && !s.photos) s.failed=true;
    if (s.stops.length) this.plan();
    else if (s.goHome) this.home();
    else {
      s.phase = "hold";
      s.wait = 0;
    }
  }
  private explore() {
    const s=this.s;
    const fix=s.fix;
    if (!fix || fix.confidence<.65 || s.t-s.scan>.14 || s.dropoutUntil) {
      s.failed=true;
      return false;
    }
    const p=fix.p;
    if(this.levels.length){
      // During ascent we can cross the whole silhouette of a short object.
      // Start mapping at the middle of the best measured vertical segment.
      // Return down the already cleared launch column before opening a map.
      const candidates=this.levels;
      this.levels=[];
      if(isVisual(s.target) && s.blind && !s.scans.length && flat(p,s.origin)<.4){
        const best=candidates.sort((a,b)=>b.score-a.score)[0];
        const band=candidates.filter(q=>Math.abs(q.depth-best.depth)<2.5 && q.score>=best.score*.65)
          .sort((a,b)=>a.z-b.z);
        const z=band[Math.floor(band.length/2)].z;
        if(band.length>=3 && z>=2.7 && z<p.z-.6){
          const q={...p,z};
          s.stops.push(q);s.route=[q];s.phase="cruise";
          s.wait=s.settled=s.coverage=0;
          this.say("Rechecking a lower return","下降至测距候选高度重观");
          return true;
        }
      }
    }
    const scan:Scan={p,hits:[],shots:s.photos,beams:[],yaw:s.yaw};
    // A denser depth sweep at each station. Moving returns end a ray
    // but do not become walls. Upper range is capped by the active sensor.
    const max=Math.min(s.target?36:24,lidar(this.c)?55:s.sight);
    scan.reach=max;
    for(let i=-36;i<=36;i++) {
      const yaw=s.yaw+i*.035;
      let hit=offset(p,yaw,max);
      for(let d=.5;d<max;d+=.5) {
        // Range is sensed at the physical origin. Project the return from
        // the estimated pose so localization error remains visible to mapping.
        const q=offset(s.p,yaw,d);
        if(s.actors.some((a,k)=>a.z<=q.z && a.z+this.w.actors[k].size>=q.z && flat(a,q)<this.w.actors[k].radius+.4)) {
          hit=offset(p,yaw,d); break;
        }
        if(height(this.w.field,q.x,q.y,0,q.z+.35)>=q.z-.9) {
          hit=offset(p,yaw,d);scan.hits.push(hit);break;
        }
      }
      scan.beams!.push(hit);
    }
    this.frontier.integrate(scan);
    s.mapped=this.frontier.count;
    s.scans.push(scan);
    if(!s.sweeps) {
      s.explored.push({...p});
      s.trail.push({...p});
    }
    // Reject an unsafe candidate without losing the remaining measured options.
    const permitted=(q:Point)=>{
      if(s.blocked.some(b=>flat(b,q)<3))return false;
      // Check the end of the stopping envelope as well as the corridor.
      // A reachable point against a wall can otherwise trigger repeated
      // protective stops during the last metre of approach.
      const ahead=offset(q,towards(p,q),1.8);
      if(s.blind) {
        // Include the reverse approach at the previous station; otherwise
        // the stopping margin can intersect an unseen wall on the way home.
        if(!this.frontier.corridor(q,ahead))return false;
        return this.frontier.corridor(p,offset(p,towards(q,p),1.8));
      }
      return peak(this.w.field,s.p,q,1.05,true)<Math.min(s.p.z,q.z)-1 &&
        peak(this.w.field,q,ahead,.65,true)<q.z-.75;
    };
    const reserve=10+s.trail.reduce((d,q,i)=>d+flat(q,s.trail[i-1]??q),0)*.12;
    const turnForScan=()=>{
      s.sweeps++;
      s.stops.push({...p,heading:angle(s.yaw+2.08)});
      s.wait=s.settled=0;
      this.say("Scanning the next sector","转身扫描侧后方");
      return true;
    };
    if(s.target && s.energy>reserve){
      // A return corridor behind the launch pad needs a second bearing.
      // Keep the first cone; do not discard it after turning to scan.
      const v=s.vision;
      const hint=v?.landmark?.name===s.target && (!isVisual(s.target) || v.landmark.source==="clip") && v.landmark.score>=.88 && v.source &&
        v.range>1 && v.range<max ? offset(v.source,v.yaw,v.range):undefined;
      const bearings=s.scans.slice(-1-s.sweeps).map(f=>this.frontier.subjects(f,s.inspected,hint));
      // Prefer a return reproduced by overlapping sectors over an isolated
      // cluster on one fringe. This ranks inspections, never identifications.
      const candidates=bearings.flatMap((items,i)=>items.map(({look,score})=>({
        look,score:score+(bearings.some((other,j)=>i!==j && other.some(q=>flat(q.look,look)<4))?4:0)
      }))).sort((a,b)=>b.score-a.score);
      for(const {look} of candidates){
        const q=this.frontier.approach(p,look,Math.min(s.sight,20),permitted);
        if(!q)continue;
        s.inspected.push(look);
        s.stops.push({...q,look,shot:true,identify:s.target,name:isVisual(s.target)?s.target.slice(7):this.c.zh?siteNames(s.target)?.[0]:s.target});
        s.sweeps=0;s.survey--;s.route=[q];s.phase="cruise";
        s.wait=s.settled=s.coverage=0;
        this.say("Inspecting a range candidate","正在靠近测距候选，等待画面确认");
        return true;
      }
      // A measured facade may be in front while part of the reverse
      // braking envelope is still in the blind sector behind us.
      if(candidates.length && s.sweeps<2)return turnForScan();
    }
    const next=this.frontier.choose(p,s.yaw,s.explored,s.sight,s.discoveries,permitted,s.history,s.seek && !s.found);
    // World geometry has veto power only. It cannot nominate a destination.
    if(s.energy>reserve && next) {
      const look=next.look && (s.blind || visible(this.w.field,next.q,next.look)) ? next.look:undefined;
      if(s.target) s.stops.push({...next.q,heading:towards(p,next.q)});
      else s.stops.push({...next.q,look,shot:true,name:this.c.zh?(look?"立面候选":"探索点"):(look?"Facade candidate":"Survey point")});
      s.sweeps=0;
      s.survey--;
      s.route=[next.q];
      s.phase="cruise";s.wait=s.settled=s.coverage=0;
      this.say("Following measured free space","沿已测通道探索未知边界");
      return true;
    }
    if (s.energy>reserve && s.sweeps<2)return turnForScan();
    if(!s.photos) s.failed=true;
    s.survey=0;
    return false;
  }
  retry() {
    const s = this.s,
      goal = s.stops[0];
    if (s.tracking) {
      // A weak survey frame does not invalidate the rest of a sweep.
      // Don't mark the failed photograph as taken or invent new evidence.
      if (goal?.look && !goal.review && !s.dropoutUntil && s.energy>20) {
        for(const side of [3,-3,2,-2]) {
          const anchor=s.blind && s.fix?s.fix.p:s.p;
          const q=offset(anchor,towards(anchor,goal.look)+Math.PI/2,side);
          if(!this.frontier.corridor(anchor,q)) continue;
          if(s.blind && (!this.frontier.corridor(q,offset(q,towards(anchor,q),1.8)) ||
              !this.frontier.corridor(anchor,offset(anchor,towards(q,anchor),1.8)))) continue;
          if(!s.blind && (peak(this.w.field,s.p,q,.95,true)>q.z-1 ||
            !visible(this.w.field,q,goal.look) || occluded(q,goal.look,this.w.actors,s.actors))) continue;
          s.trail.push({...anchor});
          if(goal.takenAt!==undefined)s.done.push(goal);
          s.stops[0]={...goal,...q,review:true,takenAt:undefined,quality:undefined,observed:undefined};
          s.route=[q];s.capture=0;s.phase="cruise";s.settled=s.wait=0;
          this.say("Reframing from the surveyed corridor","沿实测通道平移，重新观察");
          return true;
        }
      }
      // A facade nominated by the survey can be hidden by a canopy. Take
      // one independent panorama towards a measured opening. This must
      // never substitute a different subject for a specific search.
      if(goal?.look && goal.shot && !s.seek && !goal.place && !goal.action &&
         goal.takenAt===undefined && !s.dropoutUntil && s.energy>20 &&
         s.t>=s.scan && s.t-s.scan<.14 && s.range.length===25) {
        const anchor=s.blind?s.fix?.p:s.p;
        let best=5, direction=0;
        for(let i=2;i<23;i++){
          if(Math.abs(i-12)<5) continue;
          const free=Math.min(...s.range.slice(i-2,i+3));
          if(free>best){best=free;direction=i-12;}
        }
        if(anchor && direction && (!s.blind || (s.fix?.confidence??0)>=.65)){
          s.stops[0]={...anchor,heading:angle(s.yaw+direction*.105),shot:true,
            name:this.c.zh?"环境全景":"Survey panorama"};
          s.route=[];s.phase="observe";s.wait=s.settled=s.coverage=s.capture=0;
          this.say("View blocked · photographing the open sector","视线被挡，转向开阔区域拍摄");
          return true;
        }
      }
      if ((s.survey || s.photos) && goal && !s.dropoutUntil && s.energy>20) {
        s.capture=0;
        this.advance();
        return true;
      }
      return false;
    }
    if (!goal?.look || goal.action || goal.ring || goal.reshoot) return false;
    const target = goal.look;
    if(isVisual(goal.identify) && goal.place && !goal.side){
      // A long object seen end-on may have a perfectly sharp but ambiguous
      // silhouette. Reacquire its centre from a new bearing, keeping evidence
      // separate from unsuccessful poses and from the next requested shot.
      const site=this.w.places.find(p=>p.en===goal.place);
      const attempts=[...(goal.inspected??[]),{...s.p}];
      if(!site || s.dropoutUntil || s.energy<=20 || attempts.length>3)return false;
      const confirmed=s.done.filter(q=>q.place===goal.place && q.observed===goal.identify && documented(q));
      const anchor=confirmed.at(-1)??attempts[0];
      const views=confirmed.length?[.5,-.5,.88,-.88,1.45,-1.45]:[1.45,-1.45,.8,-.8,2.3,-2.3];
      const later=s.stops.slice(1);
      for(const rotation of views){
        const next=vantage(this.w.field,anchor,site,site.distance,rotation);
        if(!next?.look || [...attempts,...confirmed].some(q=>flat(q,next)<=2 ||
           Math.abs(angle(towards(site,next)-towards(site,q)))<.28) ||
           later.some(q=>q.place===goal.place && flat(q,next)<=2))continue;
        const eye=point(next.x,next.y,next.z+.17);
        if(dist(eye,next.look)>s.sight || !visible(this.w.field,eye,next.look) ||
           occluded(eye,next.look,this.w.actors,s.actors) ||
           framing(this.w.field,eye,next.look,this.w.actors,s.actors)<67 ||
           !this.reachable([next,...later],s.goHome))continue;
        s.stops[0]={...goal,...next,inspected:attempts};
        this.plan();
        this.say("Checking another silhouette","换个方向重新辨认轮廓");
        return true;
      }
      return false;
    }
    // A second view can lose the silhouette even with an unobstructed ray.
    // Approach from the other side of a confirmed bearing, never reuse its image.
    const prior=goal.identify && goal.place && goal.review && !goal.side &&
      [...s.done].reverse().find(q=>q.place===goal.place && q.observed===goal.identify && documented(q));
    const site=prior && this.w.places.find(p=>p.en===goal.place);
    if(prior && site && !s.dropoutUntil && s.energy>20){
      const sign=angle(towards(site,s.p)-towards(site,prior))>=0?-1:1;
      for(const rotation of [.38*sign,-.38*sign,.6*sign]){
        const next=vantage(this.w.field,prior,site,site.distance,rotation);
        if(!next?.look || flat(next,s.p)<=2 ||
           s.done.some(q=>q.place===goal.place && flat(next,q)<=2) ||
           Math.abs(angle(towards(site,next)-towards(site,prior)))<.24) continue;
        const eye=point(next.x,next.y,next.z+.17);
        if(dist(eye,next.look)>s.sight || !visible(this.w.field,eye,next.look) ||
           occluded(eye,next.look,this.w.actors,s.actors) ||
           framing(this.w.field,eye,next.look,this.w.actors,s.actors)<67 ||
           !this.reachable([next,...s.stops.slice(1)],s.goHome)) continue;
        s.stops[0]={...goal,...next,action:"retry",review:true};
        this.plan();
        this.say("Rechecking from a new angle","换个角度重新辨认地标");
        return true;
      }
    }
    const suggestion=sidestep(this.w.field,this.w.actors,s.actors,s.p,target,s.sight);
    if (suggestion && !(goal.review && s.done.some(q=>q.place===goal.place && flat(suggestion.p,q)<=2)) &&
        this.reachable([suggestion.p,...s.stops.slice(1)],s.goHome)) {
      s.stops[0]={...goal,...suggestion.p,action:"retry",review:true};
      this.plan();
      const metres=Math.abs(suggestion.side);
      this.say("Clearer view · moving "+(suggestion.side>0?"right ":"left ")+metres+" m",
        "避开遮挡，向"+(suggestion.side>0?"右":"左")+"平移 "+metres+" 米重拍");
      return true;
    }
    for (const side of [0.55, -0.55, 1, -1]) {
      const next = vantage(this.w.field, s.p, target, Math.min(12, s.sight * 0.55), side);
      if (!next || flat(next, s.p) < 2 || !visible(this.w.field, next, target)) continue;
      const eye=point(next.x,next.y,next.z+.17);
      if(dist(eye,target)>s.sight || framing(this.w.field,eye,target,this.w.actors,s.actors)<67 ||
         (goal.review && s.done.some(q=>q.place===goal.place && flat(next,q)<=2)))continue;
      if (occluded(next,target,this.w.actors,s.actors) ||
          !this.reachable([next,...s.stops.slice(1)],s.goHome)) continue;
      s.stops[0] = { ...goal, ...next, look: target, action: "retry", review: true };
      this.plan();
      this.say("Poor view · moving for a second look", "画面不清，正在换位重观");
      return true;
    }
    return false;
  }
  arrive() {
    const s = this.s,
      g = s.stops[0];
    if (s.returning) {
      s.phase = "landing";
      this.say("Landing at launch", "回到起点，正在降落");
      return;
    }
    if (!g) {
      s.phase = "hold";
      return;
    }
    if (s.capture) {
      s.wait+=dt;
      if (s.wait>8) {
        s.failed=true;
        this.home();
        this.say("Capture timeout","拍摄超时，正在返航");
      }
      return;
    }
    if (g.pass && !g.shot && !g.dwell) {
      this.advance();
      return;
    }
    if (s.phase !== "observe") {
      s.phase = "observe";
      this.say(
        g.review ? "Checking second angle" : "On station",
        g.review ? "已平移，重新观察" : "已抵达，正在观察",
      );
    }
    if (g.look) {
      if (Math.hypot(s.v.x, s.v.y, s.v.z) > 0.4) {
        s.settled = 0;
        return;
      }
      const station=s.blind && s.fix?s.fix.p:s.p;
      const diff = flat(station,g.look)<.35 ? 0 : angle(towards(station, g.look) - s.yaw);
      if (Math.abs(diff) > 0.045) {
        s.settled = 0;
        return;
      }
      const eye=point(s.p.x,s.p.y,s.p.z+.17);
      const blocked=occluded(eye,g.look,this.w.actors,s.actors);
      if (blocked && s.wait<1.25) {
        if (!s.wait) this.say("Waiting for traffic to clear","前景被遮挡，等待视野恢复");
        s.wait+=dt;
        s.settled=0;
        return;
      }
      if (blocked || (!s.blind && !visible(this.w.field,eye,g.look)) || dist(eye,g.look)>s.sight) {
        if (this.retry()) return;
        s.failed = true;
        this.home();
        this.say("Target unconfirmed · returning", "目标不可确认，正在返航");
        return;
      }
    }
    if (!g.look && g.heading !== undefined && Math.abs(angle(g.heading - s.yaw)) > .045) {
      s.settled = 0;
      return;
    }
    s.settled += dt;
    if (s.settled < Math.max(0.75,g.dwell ?? 0)) return;
    if (!g.shot) {
      this.advance();
      return;
    }
    s.wait=0;
    if (g.look) {
      if(s.blind){
        const d=flat(s.fix?.p??s.p,g.look);
        s.coverage=!s.dropoutUntil && s.t>=s.scan && s.t-s.scan<.14 && s.range.length===25?
          Math.round(100*s.range.slice(11,14).filter(r=>r>=d-.6).length/3):0;
      }else s.coverage=framing(this.w.field,point(s.p.x,s.p.y,s.p.z+.17),g.look,this.w.actors,s.actors);
      if (s.coverage<45) {
        if (this.retry()) return;
        s.failed=true;
        this.home();
        this.say("Subject obscured · returning","主体遮挡过多，正在返航");
        return;
      }
    }
    s.capture=++s.iteration;
  }
  private levels:{z:number;depth:number;score:number}[]=[];
  private sensed=-1;
  private approach=new Approach();
  private match?:{p:Point; yaw:number; ranges:number[]; range:number; sequence:number; t:number};
  private sweep?:{t:number; yaw:number; front:number; sequence:number; speed:number;closing:number};
  sense() {
    this.sensed=this.s.t;
    const at=this.s.vision?.source,pose=this.s.fix?.p??this.s.p;
    if(this.s.vision && (this.s.t-this.s.vision.t>.65 || this.s.dropoutUntil ||
      (at && (dist(at,pose)>2 || Math.abs(at.z-pose.z)>.85)) ||
      Math.abs(angle(this.s.yaw-this.s.vision.yaw))>.32)) this.s.vision=undefined;
    const s = this.s,
      c = this.c;
    s.day = (c.hour + (c.cycle ? s.t / 3600 : 0)) % 24;
    const earth=this.w.field.atlas?.design.earth;
    s.light = this.w.indoor ? .94 : earth?sunlight(earth,s.day,phase(earth,c.art?.season,s.armed?s.flight:0)).light:
      clamp(0.25 + Math.sin(((s.day - 6) * Math.PI) / 12), 0.02, 1);
    const weather: Record<string, number> = { rain: 48, storm: 27, fog: 18, snow: 36, cloud: 110, overcast: 85 };
    s.sight = this.w.indoor ? 54 : (weather[c.weather] ?? 160) * (0.34 + 0.66 * s.light);
    const range = lidar(c) ? 55 : Math.min(36, s.sight);
    if(s.blind) {
      // Remain relative to launch even after an outage, reload or takeover.
      s.fix??={p:{...s.origin},t:s.t,error:5,confidence:0};
    } else s.fix=localize(s.fix,s.t,s.p,s.v,s.a,!s.dropoutUntil);
    s.policy=undefined;
    s.actors = this.w.actors.map((a) => moving(a, s.t));
    if(s.subject!==undefined){
      const i=s.subject, q=s.actors[i],body=this.w.actors[i];
      const target=q && body && point(q.x,q.y,q.z+body.size*.6);
      const eye=point(s.p.x,s.p.y,s.p.z+.17);
      // Occlusion suspends the lock. Do not silently switch identities.
      s.lock=target && !s.dropoutUntil && dist(eye,target)<s.sight &&
        visible(this.w.field,eye,target) &&
        !occluded(eye,target,this.w.actors.filter((_,j)=>j!==i),s.actors.filter((_,j)=>j!==i))
        ? target:undefined;
    }
    if (s.dropoutUntil>s.t) {
      this.approach.clear();
      this.sweep=this.match=undefined;
      s.caution=s.bypass=0;
      s.learned=Infinity;
      return;
    }
    if (s.dropoutUntil && s.t-s.scan>=.0499 && s.freshScans<3) {
      s.freshScans++;
      if (s.freshScans===3) {
        s.lastRecovery=s.t;
        s.dropoutUntil=0;
        this.say("Depth recovered · resuming","连续测距已恢复，继续任务");
      }
    }
    s.rangeLimit=range;
    s.range = Array.from({ length: 25 }, (_, i) => {
      const yaw = s.yaw + (i - 12) * 0.105;
      for (let d = 0.5; d < range; d += 0.5) {
        const p = offset(s.p, yaw, d);
        if (height(this.w.field, p.x, p.y, 0,p.z) >= Math.max(0.3, p.z)) return d;
        if (
          s.actors.some(
            (q, k) => q.z <= p.z && q.z + this.w.actors[k].size >= p.z && flat(p, q) < this.w.actors[k].radius,
          )
        )
          return d;
      }
      return range;
    });
    if(isVisual(s.target) && s.blind && !s.dropoutUntil && s.fix.confidence>=.65 &&
       s.tracking && !s.scans.length && s.phase==="cruise" && s.v.z>.25 &&
       s.fix.p.z>=2.7 && flat(s.fix.p,s.origin)<.4 && this.levels.length<80){
      const depth=s.range[12];
      if(depth>6 && depth<Math.min(34,range)){
        const width=s.range.slice(8,17).filter(d=>d<range && Math.abs(d-depth)<4).length;
        const match=s.vision?.landmark;
        const recognised=match?.name===s.target && match.source==="clip" && match.score>=.88;
        if(width>=2 || recognised)this.levels.push({z:s.fix.p.z,depth,score:width+(recognised?6:0)});
      }
    }
    if(s.blind && !s.dropoutUntil && s.fix.confidence>=.65 && s.armed && s.phase!=="landing" &&
        Math.abs(s.rate)<.6 && Math.abs(s.v.z)<.4 && s.fix.p.z>1) {
      const update=this.revisits.sample({p:s.fix.p,yaw:s.yaw,ranges:s.range,range},s.t,s.returning);
      if(update) {
        s.fix.p.x+=update.x;s.fix.p.y+=update.y;s.revisits++;
        // This scan already constrained the estimate. Don't apply it again
        // against the preceding incremental frame.
        this.match=undefined;
      }
    }
    const reference=this.match;
    if(reference && !s.dropoutUntil && reference.sequence===s.sequence &&
       s.t>reference.t && s.t-reference.t<=.23 && s.speed>.25){
      const current={p:s.fix.p,yaw:s.yaw,ranges:s.range,range};
      const match=register(reference,current);
      if(match){
        // Depth is quantised to 50 cm. Use it as a weak horizontal constraint,
        // never as a substitute for a lost receiver or clearance measurements.
        const support=trustMatch(reference,current,match);
        s.alignments++;
        const weight=(s.blind?.018:Math.min(.09,match.count*.004))*clamp((support-.48)/.34,0,1);
        s.fix.p.x+=match.x*weight;s.fix.p.y+=match.y*weight;
        s.fix.matches=match.count;
        if(s.blind && weight>0) {
          s.corrections++;
          // Incremental matches limit growth, but do not prove absolute accuracy.
          s.fix.error=Math.max(.015,s.fix.error-.00002);
        } else if(!s.blind) s.fix.error=Math.max(s.fix.error,flat(s.fix.p,s.p));
      }
    }
    if(!reference || s.t-reference.t>=.15 || s.t<=reference.t || reference.sequence!==s.sequence)
      this.match={p:s.fix.p,yaw:s.yaw,ranges:s.range,range,sequence:s.sequence,t:s.t};
    s.scan = s.t;
    const forward=s.v.x*Math.sin(s.yaw)+s.v.y*Math.cos(s.yaw);
    // The counterfactual concerns a forward approach, never a sideways pan,
    // descent or a missing measurement. Manual flight is advisory only.
    const supported=!s.dropoutUntil && s.armed && forward>1 &&
      forward>.85*s.speed && Math.abs(s.rate)<.35 && Math.min(...s.range.slice(11,14))<range-.01;
    if(!supported)this.approach.clear();
    const risk=supported?this.approach.sample(s.range,s.speed,s.t,s.yaw,s.sequence):0;
    if(supported && s.mode==="auto")s.riskSamples++;
    // Smooth only the advisory channel. The stopping envelope and motor
    // reserve below remain immediate even after a handover.
    s.caution=supported?(s.mode==="auto"?.32:.7)*risk+
      (s.mode==="auto"?.68:.3)*(s.caution??0):0;
    s.lane=s.mode==="assist" && c.assist==="lane" ? laneHeading(s.p,s.yaw,this.w.lanes??[]) : undefined;
    s.bypass=s.mode==="assist" && c.assist==="bypass" && this.axes[1]>.1 && !this.axes[0] && !this.axes[3]
      ? opening(s.range,clamp(4+s.speed*1.4,6,18),s.bypass) : 0;
    s.learned = Infinity;
    if(!s.dropoutUntil && s.mode==="auto" && s.route.length && s.fix.confidence>.65) {
      const front=Math.min(...s.range.slice(10,15)),prior=this.sweep;
      const age=prior?s.t-prior.t:Infinity;
      const valid=prior && prior.sequence===s.sequence && age>=0 && age<=.32 &&
        Math.abs(angle(s.yaw-prior.yaw))<.075;
      // Reject apparent closing caused by a pan, a pause or the end of a dropout.
      const observed=valid && front<range-.1 && prior.front<range-.1;
      const closing=!observed?0:age<.15?prior.closing:
        Math.min(10,prior.closing*.3+.7*Math.max(0,(prior.front-front)/age-(prior.speed+s.speed)*.5));
      if(!observed || age>=.15) this.sweep={front,yaw:s.yaw,t:s.t,sequence:s.sequence,speed:s.speed,closing};
      const reading=s.vision && s.vision.label!=="unknown" ? s.vision:undefined;
      s.policy=navigate(s.range,angle(towards(s.fix.p,s.route[0])-s.yaw),s.speed,
        {closing,near:s.vision?.near,detail:reading?.detail,confidence:reading?.confidence,balance:reading?.balance});
      // Slow to acquire a moving image only when the current centre beam
      // and the recognized object agree with the surveyed inspection point.
      const view=s.vision, goal=s.stops[0];
      if(s.policy && s.target && s.blind && !s.returning && goal?.look && view?.source &&
         view.landmark?.name===s.target && (!isVisual(s.target) || view.landmark.source==="clip") && view.landmark.score>=.88 &&
         view.range>0 && view.range<Math.min(25,range) && s.t-view.t<.6 &&
         flat(offset(view.source,view.yaw,view.range),goal.look)<3.8 &&
         s.range[12]<range && flat(offset(s.fix.p,s.yaw,s.range[12]),goal.look)<3.8){
        // Give the camera time for further updates over the last few
        // metres. Express the acquisition speed in metres/second so a
        // faster aircraft cannot rush through the observation window.
        const approach=clamp((s.range[12]-17)/8,0,1);
        const cruise=Math.max(1,Math.min(this.tuning[0],s.speedLimit,s.fault?3:15,Math.max(2,s.sight/3)));
        const floor=Math.min(1,2.4/cruise);
        const cap=floor+(1-floor)*approach*approach*(3-2*approach);
        if(cap<s.policy.throttle){
          s.policy.visual??={turn:s.policy.turn,throttle:s.policy.throttle};
          s.policy.throttle=cap;
        }
      }
      if(s.policy && s.vision && s.vision.confidence>.68 && s.vision.range>0 && s.vision.range<Math.min(13,s.sight) &&
         (s.vision.label==="canopy" || s.vision.label==="facade")) {
        const cap=s.vision.label==="canopy"?.56:.75;
        s.policy.throttle=Math.min(s.policy.throttle,cap);
        if(s.policy.visual) s.policy.visual.throttle=Math.min(s.policy.visual.throttle,cap);
      }
    }
    else this.sweep=undefined;
    if (!s.dropoutUntil && s.mode === "auto" && s.route.length && this.c.lessons?.length && this.c.style === "Custom") {
      s.learned = predict(this.c.lessons, features(s, s.route[0]));
      if (Number.isFinite(s.learned)) s.recommendations++;
    }
  }
  finish(crash = false) {
    this.approach.clear();
    const s = this.s;
    s.reason = "";
    s.caution=0;
    s.armed = false;
    s.phase = crash ? "crash" : "landed";
    s.crash = crash;
    s.capture = 0;
    s.v = point();
    s.a = point();
    s.rate = 0;
    s.speed = 0;
    const inspected=s.done.filter(q=>q.place && documented(q));
    const ok =
      !crash &&
      !s.failed &&
      (!s.race || s.race.time!==undefined) &&
      (!s.seek || s.found) &&
      (!s.target || (s.sightings>=2 && s.found)) &&
      s.returning &&
      flat(s.p, s.origin) < 0.6 &&
      !s.stops.length &&
      (s.mission !== 3 || s.photos >= 5) &&
      (s.mission !== 4 || (s.day >= 16 && s.day < 19)) &&
      (s.mission !== 6 || this.c.weather === "fog") &&
      (s.mission !== 7 || (s.peakAcceleration < 5 && s.energy > 90)) &&
      (s.mission !== 8 || inspected.length>=3) &&
      (s.mission !== 9 || inspected.length>=2) &&
      (s.mission !== 11 || (!s.load && s.done.some(q=>q.action==="drop" && documented(q)))) &&
      (s.mission !== 13 || s.done.some(q=>q.action==="beacon" && documented(q))) &&
      (s.mission !== 14 || s.checks > 0) &&
      (s.mission !== 15 || s.fault) &&
      (s.mission !== 16 || s.done.filter(q=>q.action==="panel" && q.takenAt!==undefined).length===2) &&
      (s.mission !== 17 || s.checks===1);
    s.result = ok ? "complete" : crash ? "impact" : "incomplete";
    if(!crash && s.recalled && s.returning && flat(s.p,s.origin)<.6) {
      this.say("Returned as requested · mission ended early","已按指令返航落地，原任务提前结束");
      return;
    }
    this.say(
      crash ? "Impact · repair required" : ok ? "Home · landed" : "Landed · objective incomplete",
      crash ? "碰撞，等待修复" : ok ? "任务完成，已返航落地" : "已落地，目标未完成",
    );
  }
  step() {
    const s = this.s,
      c = this.c;
    if (s.paused || s.crash) return;
    s.t += dt;
    // Ground conditions evolve on simulation time, including on the pad.
    // A pause, rewind or replay must not depend on the host frame rate.
    if(!this.w.indoor){
      const rain=c.weather==="rain" || c.weather==="storm", freezing=c.weather==="snow";
      const melt=Math.min(s.snow,dt*(freezing?0:rain?.075:.008+.022*s.light));
      s.snow=clamp(s.snow+(freezing?dt/26:0)-melt,0,1);
      const water=rain?(c.weather==="storm"?.36:.16):freezing?-.08:-.009-.022*s.light;
      s.wet=clamp(s.wet+water*dt+melt*1.4,0,1);
    }
    if (s.t - s.scan >= 0.0499 && (s.dropoutUntil<=s.t || s.t-this.sensed>=.0499)) this.sense();
    if (!s.armed) return;
    const { p, v, a } = s,
      auto = s.mode === "auto",
      manual = s.mode === "manual";
    const nav=s.blind && s.fix?s.fix.p:p;
    if(s.blind && !auto && s.fix && s.fix.confidence>=.65 && nav.z>.7) {
      // A takeover during the initial ascent can precede the first survey
      // station. Keep the launch column on the breadcrumb route.
      if(!s.trail.length) s.trail.push({...s.origin,z:nav.z});
      if(dist(nav,s.trail[s.trail.length-1])>1.5) s.trail.push({...nav});
    }
    if(auto && s.blind && (!s.fix || s.fix.confidence<.65)) {
      s.failed=true;this.command({kind:"hold"});
      this.say("Odometry uncertain · holding","相对定位不可靠，保持悬停");
      return;
    }
    const [cruise, accel, turn] = this.tuning;
    const spec = equipment(c),
      mass = spec.mass + s.load;
    const limit = Math.min(cruise, s.speedLimit, s.fault ? 3 : 15, Math.max(2, s.sight / 3));
    const force = clamp(((accel * 2.125) / mass) * c.motor * (s.fault ? 0.65 : 1), 1, 6);
    let vx = 0,
      vy = 0,
      vz = 0,
      rate = 0;
    s.flight = s.t - s.started;
    if (s.energy <= 0) {
      this.finish(true);
      return;
    }
    if (!s.returning && s.phase !== "landing" && s.energy < 5 + (flat(s.origin, nav) / Math.max(1, limit)) * 0.12) {
      s.failed = true;
      this.home();
      this.say("Reserve power · returning", "电量不足，正在返航");
      return;
    }
    if (!manual && s.dropoutUntil) {
      // Keep position during the training outage. Do not integrate an old
      // learned speed or continue advancing mission waypoints.
      vx=-v.x*.4;
      vy=-v.y*.4;
      vz=-v.z*.4;
    } else if (auto && s.phase === "landing") {
      vx = clamp((s.origin.x - nav.x) * 2, -1, 1) * (s.returning ? 1 : 0);
      vy = clamp((s.origin.y - nav.y) * 2, -1, 1) * (s.returning ? 1 : 0);
      vz = -clamp(nav.z * 1.25, 0.28, clamp(c.descent, .5, 3));
    } else if (auto) {
      const q = s.route[0],
        g = s.stops[0];
      if (q) {
        const d = flat(nav, q),
          yaw = towards(nav, q);
        // Blend only the last metre of an explicit pass. Do not skip a
        // clearance manoeuvre, a photo, a requested dwell or a landing.
        const passing = g?.pass && !g.shot && !g.dwell && s.route.length===1 &&
          (s.stops.length>1 || s.goHome) && Math.abs(q.z-nav.z)<.55;
        if (passing && d<.85) {
          this.advance();
          return;
        }
        const approach = Math.min(limit, Math.max(passing ? 1.6 : 0,
          Math.min(d * 1.45, Math.sqrt(1.4 * force * d))));
        // A school circuit contains short legs. Limit its authority on
        // long traversals so a turn sample cannot throttle the whole route.
        const advice=s.policy && !s.dropoutUntil && s.t-s.scan<.14 && d>2 ? s.policy:undefined;
        const normal = Math.min(approach, Math.max(approach * 0.78, s.learned), limit*(advice?.throttle??1));
        // A command can soften cruise speed on complex legs. It can never
        // move a waypoint, initiate flight, or change a requested speed.
        const proposed=g?.pace??(s.tracking?s.pacing[7-s.survey]:undefined);
        const pace=!s.returning && Number.isFinite(proposed)?clamp(proposed!, .85,1):1;
        const guided=Math.min(normal,limit*pace);
        const hazard=advice && Math.abs(angle(yaw-s.yaw))<.33 ?
          clamp((s.caution-.32)/.48,0,1):0;
        // Let the forward sensors see a new bearing before accelerating
        // into it. Keep the final alignment and vertical lift independent.
        const headingError=angle(yaw-s.yaw);
        const facing=clamp((1.55-Math.abs(headingError))/1.14,0,1);
        const turnCap=s.blind && d>.8 ? limit*facing : limit;
        // Forward depth cannot steer a U-turn. Adding a correction before
        // wrapping at pi reverses the chosen turn at every new sensor tick.
        const influence=facing*clamp((d-2)/5,0,1);
        const speed=Math.min(guided,turnCap,limit*(1-.42*hazard));
        if(s.lastRisk!==s.scan){
          s.lastRisk=s.scan;
          if(guided<normal-.005)s.languageAdjustments++;
          if(speed<Math.min(guided,turnCap)-.005)s.riskAdjustments++;
        }
        if(advice?.visual && s.visualStamp!==s.scan &&
          ((Math.abs(advice.visual.turn-advice.turn)*influence>.001) ||
          (speed<Math.min(approach,Math.max(approach*.78,s.learned),limit*advice.visual.throttle,
            limit*pace,turnCap,limit*(1-.42*hazard))-.005 &&
           advice.throttle<advice.visual.throttle))) {
          s.visualControl++;s.visualStamp=s.scan;
        }
        if (speed < approach - 0.05) s.limited += dt;
        vx = Math.sin(yaw) * speed;
        vy = Math.cos(yaw) * speed;
        vz = clamp((q.z - nav.z) * 1.6, -3.8, 4.5);
        // Blend into yaw, never move the track outside its validated corridor.
        if (d > 0.8) rate = (headingError+(advice?.turn??0)*influence)*2.6;
        else if (!s.returning && g?.look) rate = angle(towards(nav, g.look) - s.yaw) * 2.6;
        if (dist(nav, q) < 0.23 && Math.hypot(v.x, v.y, v.z) < 0.6) s.route.shift();
      } else if (s.returning || g) {
        if (g?.look && flat(nav,g.look)>=.35) rate = angle(towards(nav, g.look) - s.yaw) * 2.6;
        else if (g?.heading !== undefined) rate = angle(g.heading - s.yaw) * 2.6;
        this.arrive();
      } else if(s.blind && s.tracking && s.survey>0 && s.phase==="hold" &&
                s.speed<.25 && Math.abs(v.z)<.3 && !s.dropoutUntil && s.t-s.scan<.14) {
        if(!this.explore()) this.home();
      }
    } else {
      const [right, forward, up, yaw] = this.axes;
      const norm = Math.max(1, Math.hypot(right, forward));
      vx = ((forward * Math.sin(s.yaw) + right * Math.cos(s.yaw)) * limit) / norm;
      vy = ((forward * Math.cos(s.yaw) - right * Math.sin(s.yaw)) * limit) / norm;
      vz = up * 4;
      rate = yaw * turn;
      if (yaw) {
        s.course = s.yaw;
        s.heading = undefined;
      } else if (s.heading !== undefined) {
        rate = angle(s.heading-s.yaw)*2.8;
        if (Math.abs(angle(s.heading-s.yaw)) < .012) {
          s.course = s.heading;
          s.heading = undefined;
        }
      } else if (!manual && c.assist === "focus" && s.lock) {
        rate = angle(towards(s.p,s.lock)-s.yaw)*2.6;
      } else if (!manual && c.assist==="lane" && s.lane!==undefined && forward && !right) {
        rate=angle(s.lane-s.yaw)*1.8;
      } else if (!manual && c.assist==="bypass" && forward>.1 && !right && s.bypass) {
        // Bias the velocity only while the pilot holds forward. A manual
        // turn or lateral input wins immediately. Braking below still applies.
        const heading=s.yaw+s.bypass*.105;
        const v=Math.min(3,limit*forward);
        vx=v*Math.sin(heading);
        vy=v*Math.cos(heading);
      } else if (!manual && c.assist === "course") {
        rate = angle(s.course-s.yaw)*2.6;
      }
      if (!manual && c.assist === "wall" && !forward && right && s.range[12] < 15) {
        const along = clamp((s.range[12]-c.spacing)*.7,-1,1);
        vx += along*Math.sin(s.yaw);
        vy += along*Math.cos(s.yaw);
      }
      if (s.phase === "launch") {
        if (up || p.z >= 3.8) {
          s.phase = manual ? "manual" : "hold";
          if (p.z >= 3.8) this.say(manual ? "Manual flight" : "Assisted flight", manual ? "手动飞行" : "辅助飞行");
        } else vz = clamp((4 - p.z) * 2, 0.45, 3);
      }
    }
    s.reason = !manual && s.dropoutUntil ? "range" : "";
    // Pull down just the forward component as a facade fills the view.
    // Retain lateral and reverse authority. The independent stopping-envelope
    // check below still clamps unsafe approaches, including late handovers.
    if(!manual && !auto && c.assist!=="wall" && !s.dropoutUntil && s.t-s.scan<.14 &&
       s.range.length===25 && this.axes[1]>.05) {
      const east=Math.sin(s.yaw),north=Math.cos(s.yaw);
      const closing=vx*east+vy*north;
      const clearance=Math.min(...s.range.slice(11,14));
      const range=lidar(c)?55:Math.min(36,s.sight);
      if(clearance<range-.01 && closing>0) {
        const space=Math.max(0,clearance-Math.max(2.25,Math.min(c.spacing,5)));
        const ease=clamp((s.caution??0)/.8,0,1);
        const target=Math.min(Math.sqrt((1.32-.51*ease)*force*space),space*.95);
        if(closing>target){
          vx-=(closing-target)*east;vy-=(closing-target)*north;
          s.reason="clearance";
        }
      }
    }
    let braking = force;
    if (!manual) {
      const speed = Math.hypot(v.x, v.y),
        intent = Math.hypot(vx, vy);
      const stop = (speed * speed) / (2 * force) + speed * 0.32 + 1;
      const bearing = speed > 0.5 ? Math.atan2(v.x, v.y) : Math.atan2(vx, vy);
      const dest = offset(p, bearing, stop);
      const top = peak(this.w.field, p, dest, 0.58,true);
      const near = s.actors.some((q, i) => {
        const obj = this.w.actors[i],
          next = moving(obj, s.t + 0.6);
        // Closest approach inside the whole interval, including a fast
        // crossing that is already clear at both endpoint samples.
        const dx=q.x-p.x,dy=q.y-p.y;
        const rx=(next.x-q.x)/.6-v.x,ry=(next.y-q.y)/.6-v.y;
        const eta=clamp(-(dx*rx+dy*ry)/(rx*rx+ry*ry || 1),0,.6);
        const gap=p.z+v.z*eta-q.z-(next.z-q.z)*eta/.6;
        if(gap>=-.6 && gap<=obj.size+.75 && Math.hypot(dx+rx*eta,dy+ry*eta)<obj.radius+1.6)return true;
        return (
          p.z >= q.z - 0.6 &&
          p.z <= q.z + obj.size + 0.75 &&
          (flat(p, q) < obj.radius + 2 ||
            flat(dest, next) < obj.radius + 2 ||
            flat(point(p.x + v.x * 0.6, p.y + v.y * 0.6), next) < obj.radius + 1.6)
        );
      });
      if (near || ((intent > 0.05 || speed > 0.5) && top > Math.max(0.25, p.z - 0.65))) {
        // A late handover can require much more than the preferred cruise
        // acceleration. Respect the simulated thrust reserve and motor lag.
        let clear = stop;
        for (let d = 0.2; d <= stop; d += 0.2) {
          const q = offset(p, bearing, d);
          if (height(this.w.field, q.x, q.y, 0.58,q.z+.32) > Math.max(0.25, p.z - 0.65)) {
            clear = d - 0.2;
            break;
          }
        }
        const required = (speed * speed) / (2 * Math.max(0.05, clear - 0.5 - speed * 0.095));
        const reserve = ((9.4 * c.motor * 2.125) / mass) * (s.fault ? 0.65 : 1);
        braking = Math.max(force, Math.min(reserve, near ? reserve : required));
        vx = vy = 0;
        s.avoid += dt;
        s.reason = near ? "traffic" : "clearance";
        const surveying=auto && s.tracking && !s.returning;
        if (Number.isFinite(top) && p.z < 100 && (near || (auto && s.phase !== "landing"))) {
          // Keep the survey plane when stopped at a static obstruction.
          // Do not climb blindly into a different, unmeasured cross section.
          vz=(s.blind || (surveying && clear>.4 && speed<.5)) && !near?0:Math.max(vz,2);
        }
        if (auto && s.avoid > 2 && !near) {
          if (surveying) {
            const missed=s.stops[0];
            if(missed && s.survey && s.blocked.length<2 && s.energy>20 && !s.dropoutUntil &&
                s.fix && s.fix.confidence>=.65 && s.t-s.scan<.14 && speed<.25 && Math.abs(v.z)<.3 &&
                height(this.w.field,p.x,p.y,.6,p.z+.32)<p.z-.7){
              s.blocked.push({...missed});
              s.route=[];
              s.stops=[{...nav,heading:angle(s.yaw+2.08)}];
              s.capture=s.wait=s.settled=s.sweeps=s.avoid=0;
              s.phase="observe";
              this.say("Blocked · scanning another sector","通道受阻，正在转向重新测量");
              return;
            }
            s.failed=true;this.home();
            this.say("Survey path blocked · returning","测绘通道受阻，正在返航");
          }
          else if(s.blind){
            s.failed=true;s.mode="assist";s.phase="hold";s.route=[];
            this.say("Return path blocked · holding","返航通道受阻，保持悬停");
          } else this.plan();
          return;
        }
      } else s.avoid = 0;
      const floor = height(this.w.field, p.x, p.y, 0.5,p.z+.32);
      const atlas=this.w.field.atlas;
      if(atlas && vz>0 && elevation(atlas,p.x,p.y,.55,p.z,true)-p.z<.85+Math.max(0,v.z)**2/8) vz=0;
      if (floor > 0.25 && vz < 0 && p.z - floor < 1 + (v.z * v.z) / 10) vz = 0;
    }
    const gust = (this.w.indoor?0:c.wind) * (0.48 + 0.23 * Math.sin(s.t * 0.6) + 0.1 * Math.cos(s.t * 2.2));
    const windX = gust * breeze.east,
      windY = gust * breeze.north;
    // Relative airflow sets drag and battery demand. The assisted controller
    // compensates drag within its existing acceleration limit.
    const airX=v.x-gust*.89,airY=v.y-gust*.46;
    const airspeed=Math.hypot(airX,airY);
    const drag=c.realism?.017*airspeed/mass:0;
    const airForceX=windX-drag*airX,airForceY=windY-drag*airY;
    const response = manual ? 1.55 : braking > force ? 7 : 3.8;
    const dx = (vx - v.x) * response - (manual ? 0 : airForceX),
      dy = (vy - v.y) * response - (manual ? 0 : airForceY);
    const scale = Math.max(1, Math.hypot(dx, dy) / braking);
    const lag = 1 - Math.exp(-dt * (braking > force ? 24 : c.style === "Cinematic" ? 7 : c.realism ? clamp(12*c.motor*2.125/mass,6,17) : 13));
    a.x += (dx / scale - a.x) * lag;
    a.y += (dy / scale - a.y) * lag;
    a.z += (clamp((vz - v.z) * 4, -5, 5) - a.z) * lag;
    s.rate += (clamp(rate, -turn, turn) - s.rate) * lag;
    s.yaw = angle(s.yaw + s.rate * dt);
    v.x += (a.x + airForceX) * dt;
    v.y += (a.y + airForceY) * dt;
    v.z += a.z * dt;
    s.speed = Math.hypot(v.x, v.y, v.z);
    p.x += v.x * dt;
    p.y += v.y * dt;
    p.z += v.z * dt;
    if(s.blind && s.fix) s.fix=odometry(s.fix,s.t,v);
    const ceiling=this.w.field.ceiling??110;
    if (p.z > ceiling) {
      p.z = ceiling;
      v.z = Math.min(0, v.z);
    }
    if(s.race && s.race.time===undefined) {
      const lap=s.race;
      if(auto) {
        if(s.returning || s.phase==="landing") s.failed=true;
        s.race=undefined;
      }
      else if(crossedGate(lap.gates[lap.next-1]??s.origin,lap.gates[lap.next],p,v,dt)
          && ++lap.next===lap.gates.length){
        lap.time=s.flight;
        this.say("Finish · return to save","完成冲线，返航落地后保存成绩");
      }
    }
    s.length += s.speed * dt;
    s.furthest = Math.max(s.furthest, flat(p, s.origin));
    s.peakAcceleration = Math.max(s.peakAcceleration, Math.hypot(a.x, a.y));
    const power =
      spec.power * (mass / spec.mass) ** 1.5 +
      Math.max(0, v.z) * mass * 14 +
      (c.realism ? airspeed**2+v.z**2 : s.speed**2) * 0.75 +
      Math.hypot(a.x, a.y) * 8;
    s.energy = Math.max(0, s.energy - ((power * dt) / (36 * spec.wh)) * (!this.w.indoor && c.weather === "snow" ? 1.28 : 1));
    const floor = height(this.w.field, p.x, p.y,.4,p.z+.2);
    if (
      (floor > 0.25 && p.z < floor + 0.18) ||
      s.actors.some(
        (q, i) =>
          p.z > q.z - 0.25 &&
          p.z < q.z + this.w.actors[i].size + 0.25 &&
          flat(p, q) < this.w.actors[i].radius + 0.38,
      )
    ) {
      this.finish(true);
      return;
    }
    if (p.z <= 0 && v.z < 0) {
      p.z = 0;
      this.finish(s.speed > 1.45);
    }
  }
}
export class Clock {
  last?: number;
  steps = 0;
  elapsed = 0;
  gaps = 0;
  debt = 0;
  tick(now: number, pilot: Pilot) {
    const delta = this.last === undefined ? 0 : (now - this.last) / 1000;
    this.last = now;
    if (pilot.s.paused || pilot.s.crash) return;
    if (delta < 0 || delta > 0.5) {
      this.gaps++;
      if(pilot.s.armed)pilot.s.clockGaps++;
      pilot.command({ kind: "pause", value: true });
      pilot.say("Clock gap · paused", "时钟中断，已暂停");
      return;
    }
    this.elapsed += delta;
    this.debt += delta;
    while (this.debt + 1e-12 >= dt) {
      pilot.step();
      this.steps++;
      this.debt = Math.max(0, this.debt - dt);
      if (pilot.s.crash) {
        this.elapsed -= this.debt;
        this.debt = 0;
        break;
      }
    }
  }
}
