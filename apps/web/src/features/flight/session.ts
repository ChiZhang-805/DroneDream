import {Genie} from "./world/genie";
import {keepWorld,sculptorStatus} from "./world/neural";
import {revise} from "./world/art";
import {phase,twilight} from "./world/geography";
import { camera, lens, type Lens } from "./view/camera";
import { controller, inputs, readControls, saveControls, stickValue, type Controls } from "./control/controls";
import { sound } from "./view/audio";
import { compose, keyframe, cuts, score, Quality } from "./view/replay";
import { defaults, documented, minimumPhoto, presets, restore, interpolate, trace, type Command, type Config, type Mode, type State } from "./control/pilot";
import { item, photoLabel, picture, record, sample, video, write, type Entry, type RecordData, type Sample } from "./library";
import type { Frame } from "./control/runtime";
import { cue, schedule, climate, colorName, offlineIntent, shirt, imagine, canvasIntent, describeScene, localSubject, inspiration, outline, address, recipe, type Concept } from "./world/mind";
import {visionName} from "./view/vision";
import { maps, mapLabels, mapName, loadWorld } from "./world/load";
import { preference } from "./control/academy";
import { remember, type SurveyMemory } from "./control/scout";
import { fieldCommands, quantities, bookmarkIndex, request, type Itinerary } from "./control/missions";
import { isVisual,clamp, flat, angle, visible, towards, measured, type Stop, type Point } from "./world/space";

export const fresh = () => ({
  config: { ...defaults },
  lens: { ...lens },
  map: maps[0][0],
  worlds: [] as string[],
  expanding: [] as string[],
  labels: {} as Record<string,string>,
  climates: {} as Record<string,Pick<Config,"hour"|"weather"|"cycle"|"art"|"regions">>,
  outfits: {} as Record<string,Config["shirts"]>,
  cues:{} as Record<string,{at:number;update:ReturnType<typeof climate>}[]>,
  discoveries:{} as Record<string,string[]>,
  circuits:{} as Record<string,{gates:Point[];best?:number}>,
  time: 0,
  distance: 0,
  furthest: 0,
  sorties: 0,
  success: 0,
  automatic: 0,
  photos: 0,
  badges: [] as number[],
  visited: {} as Record<string, string[]>,
  observed: {} as Record<string,string[]>,
  airtime: {} as Record<string,number>,
  fleet: {} as Record<string,number>,
  tiles: {} as Record<string, string[]>,
  surveys: {} as Record<string, SurveyMemory>,
  stars: {} as Record<string, (Point & {name?: string; heading?: number})[]>,
  templates: {} as Record<string,Itinerary[]>,
  undo: undefined as undefined | Pick<Config,"style"|"tuning"|"lessons"|"descent">,
  welcome: true,
  autosave: true,
  missions: [] as number[],
  best: {} as Record<string, number>,
  service: [] as string[],
  autoshot: false,
  scoreMusic: true,
  voice: false,
});
export type Profile = ReturnType<typeof fresh>;
const id = "DroneDream.local.flight";
export function profile(zh: boolean) {
  const p = fresh();
  try {
    const raw = JSON.parse(localStorage.getItem(id) ?? "null");
    if (raw?.config && typeof raw.map==="string" && mapName(raw.map)) Object.assign(p, raw);
    else if (!raw && p.map==="kumpula-campus") {
      // A local scene needs neither a catalog download nor a running inference server.
      // Never replace a pilot's saved map or an explicitly enabled campus.
      const first=outline(zh?"红砖钟楼、步行桥和樱花河谷小镇":
        "Red brick clock tower, footbridge and cherry blossom village by a river valley",305);
      const map=address(first.spec);
      if(recipe(map)){
        p.map=map;
        p.worlds.push(map);
        p.labels[map]=zh?"春溪镇":"Springbrook";
        p.climates[map]={hour:16.5,weather:"clear",cycle:false,art:undefined,regions:[]};
      }
    }
  } catch {
    /* Continue in memory when persistence is unavailable. */
  }
  p.config = { ...defaults, ...p.config, zh };
  p.worlds=Array.isArray(p.worlds)?[...new Set(p.worlds.filter(w=>typeof w==="string" && w.startsWith("dream.")))]:[];
  p.labels=Object.fromEntries(Object.entries(p.labels??{}).filter(([,v])=>typeof v==="string" && v.trim()));
  p.lens = { ...lens, ...p.lens };
  p.cues=Object.fromEntries(Object.entries(p.cues??{}).map(([map,q])=>[map,schedule(q)]));
  p.circuits=Object.fromEntries(Object.entries(p.circuits??{}).filter(([,course])=>
    Array.isArray(course?.gates) && course.gates.length>=2 && course.gates.length<=32 &&
    course.gates.every(q=>[q?.x,q?.y,q?.z].every(Number.isFinite))));
  p.discoveries=Object.fromEntries(Object.entries(p.discoveries??{}).filter(([,seen])=>Array.isArray(seen)));
  return p;
}
const save = (p: Profile) => {
  try {
    localStorage.setItem(id, JSON.stringify(p));
    return true;
  } catch {
    return false;
  }
};
const unique = <T>(arr: T[], value: T) => {
  if (!arr.includes(value)) arr.push(value);
};
export class Session {
  readonly genie=new Genie();
  private worker!: Worker;
  private failures = 0;
  private offline = false;
  private lastFrame=0;
  private returnRequest?:{sequence:number;epoch:number;deadline:number};
  private awaiting=false;
  private recover?:()=>void;
  private playing=0;
  private customFrame=false;
  private recovering=false;
  get disconnected() { return this.offline; }
  get latencyMs() {
    return this.s.paused || this.replay ? 0 : Math.max(0,performance.now()-this.lastFrame);
  }
  reconnect() {
    if (!this.offline || this.aborted || this.lost) return;
    try {
      this.connect(this.s,true);
    } catch {
      this.offline=true;
      this.notice(this.say("恢复失败，请从存档重新进入","Recovery failed. Reopen a saved flight."));
    }
  }
  frame: Frame;
  private epoch = 0;
  private nextSave = 15;
  private nextPoint = 0;
  private lastRecorded?:Config;
  private nextVision=0;
  private observing=false;
  private directed?:{view:Lens;t:number;phase:string};
  private opticalErrors=0;
  opticsFailed=false;
  private sortie: string = crypto.randomUUID();
  private clip?: {plan:ReturnType<typeof cuts>; elapsed:number};
  quality = new Quality();
  summary?: Pick<Entry,"key"|"label"|"reviews"|"error"|"score"|"session"> & {saved:boolean};
  full = false;
  drawn: Stop[] = [];
  pickedActor?:number;
  latency = 0;
  private poses: State[] = [];
  private lost = false;
  track: Sample[] = [];
  replay?: RecordData;
  cursor = 0;
  playback = 0;
  fps = 0;
  raf = 0;
  garage = false;
  shoot = false;
  pin?: Point;
  mouse = [0, 0];
  joystick?: { axes: number[]; release: () => void };
  get timing() {
    const {wall,seconds}=this.frame;
    const rate=!this.replay && wall>0 ? (seconds/wall).toFixed(2)+"× " : "";
    return rate+(this.fps>0 ? Math.round(this.fps)+" FPS" : "");
  }
  capture = 0;
  keys = new Set<string>();
  held = new Set<string>();
  pad = new Set<number>();
  private padIndex = -1;
  get cutting() { return !!this.clip; }
  controls = readControls();
  private rumbleAt = 0;
  adjust(update: Partial<Controls>) {
    this.clear();
    this.held.add("locked");
    this.controls = { ...this.controls, ...update };
    if (!saveControls(this.controls)) this.notice(this.say("本次有效，无法保存", "Storage unavailable · session only"));
  }
  gamepad = controller;
  calibrate() {
    const center = this.gamepad()?.axes.slice(0,4);
    if (!center || center.length !== 4 || center.some(v => !Number.isFinite(v) || Math.abs(v) > .25)) {
      this.notice(this.say("连接标准手柄并松开摇杆", "Connect a standard controller and release both sticks"));
      return;
    }
    this.adjust({ center });
    this.notice(this.say("已校准中位", "Center calibrated"));
  }
  audio?: ReturnType<typeof sound>;
  rec?: ReturnType<typeof video>;
  clipRate=1;
  heroFirst=false;
  music?:File;
  private encoding = false;
  aborted = false;
  private ticket = 0;
  private pending = new Map<number,()=>void>();
  lastCommand?: Command;
  private names:Map<string,string>;
  album: Entry[] = [];
  lesson = "";
  teach?: () => void;
  flash = 0;
  lastSpoken = "";
  nextShot = 0;
  lastShot?: Point;
  private resumePaused = false;
  constructor(
    public canvas: HTMLCanvasElement,
    public data: Awaited<ReturnType<typeof loadWorld>>,
    public view: Awaited<ReturnType<typeof camera>>,
    public prefs: Profile,
    public sync: (frame: Frame) => void,
    public notice: (m: string) => void,
    public refresh: () => void,
    resume?: RecordData,
    initial=restore(data.world.home,resume?.state),
  ) {
    const world = data.world;
    this.frame = { s: initial, wall: 0, seconds: 0, gaps: 0 };
    if (resume?.track) this.track = this.expand(resume.track);
    if (resume?.session) this.sortie = resume.session;
    this.nextSave = this.s.t+15;
    if(world.map.startsWith("dream.") && !prefs.worlds.includes(world.map)) {
      prefs.worlds.unshift(world.map);
    }
    this.names=mapLabels(prefs.worlds,prefs.labels,prefs.config.zh);
    prefs.templates[world.map] ??= [];
    prefs.tiles[world.map] ??= [];
    prefs.visited[world.map] ??= [];
    prefs.observed[world.map] ??= [];
    prefs.stars[world.map] ??= [];
    this.view.draw(this.frame.s, prefs.config, {...prefs.lens,hide:false});
    if(!this.frame.s.armed)this.view.warmup();
    this.persist();
    canvas.addEventListener("webglcontextlost", this.contextLost);
    canvas.addEventListener("webglcontextrestored", this.contextRestored);
    this.connect(resume?.state,!!resume?.state?.armed);
    this.start();
  }
  private connect(state?: State, paused = false) {
    const worker = this.worker = new Worker(new URL("./control/runtime.ts", import.meta.url), { type:"module" });
    this.offline = false;
    this.lastFrame=performance.now();
    this.awaiting=true;
    this.recovering=paused;
    worker.onmessage = ({data}:MessageEvent<Frame>) => {
      if (this.worker === worker) this.receive(data);
    };
    const failed = () => {
      if (this.aborted || this.worker !== worker || this.offline) return;
      this.offline = true;
      this.genie.stop();
      this.view.surfaces?.cancel();
      worker.terminate();
      this.epoch++; this.pending.clear();
      this.held.add("locked");
      this.keys.clear();
      this.mouse = [0,0];
      this.joystick?.release();
      this.capture = 0;
      this.shoot = false;
      this.poses = [];
      this.playback = 0;
      if (this.rec) this.film();
      const s = {...this.s,paused:true,wait:0,capture:0};
      this.frame = {...this.frame,s,epoch:this.epoch};
      this.sync(this.frame);
      if (this.failures++ === 0) {
        try {
          this.connect(s,true);
          return;
        } catch {
          this.offline = true;
        }
      }
      if (s.armed && !this.full) this.archive("save",s);
      this.notice(this.say("飞行线程不可用，请重新打开场景","Pilot unavailable · reopen the scene"));
    };
    this.recover=failed;
    worker.onerror=worker.onmessageerror=failed;
    worker.postMessage({kind:"init",world:this.w,config:this.prefs.config,state,paused,epoch:this.epoch});
  }
  private compact(track: Sample[]) {
    let previous: Config | undefined;
    return track.map(row => {
      if (!row.settings) return row;
      if (previous === row.settings) return { ...row, settings: undefined };
      previous = row.settings;
      return row;
    });
  }
  private expand(track: Sample[]) {
    let settings: Config | undefined;
    return track.map(row => {
      settings = row.settings ?? settings;
      return row.checkpoint ? { ...row, settings } : row;
    });
  }
  get w() {
    return this.data.world;
  }
  private contextLost = (event: Event) => {
    event.preventDefault();
    this.lost = true;
    this.genie.stop();
    this.view.surfaces?.cancel();
    this.clear();
    if (this.replay) this.playback = 0;
    else this.send({ kind: "pause", value: true });
    if (this.rec) this.film();
    this.notice(this.say("画面中断，已暂停飞行", "Rendering interrupted · paused"));
  };
  private contextRestored = () => {
    if (!this.lost) return;
    this.lost = false;
    this.view.restore();
    this.opticsFailed=false;
    this.notice(this.say("画面已恢复，按空格继续", "View restored · press Space to resume"));
  };
  get s() {
    return this.frame.s;
  }
  say(zh: string, en: string) {
    return this.prefs.config.zh ? zh : en;
  }
  persist() {
    const {map,config}=this.prefs;
    if(map===this.w.map) this.prefs.climates[map]={hour:config.hour,weather:config.weather,cycle:config.cycle,art:config.art,regions:config.regions};
    if (!save(this.prefs)) this.notice(this.say("本机空间不足", "Local storage full"));
    if(map===this.w.map && map.startsWith("dream.") && !this.replay) this.checkpoint();
  }
  private saving?:Promise<void>;
  private previous="";
  worldSaved=false;
  private queued=false;
  checkpoint(force=false){
    if(this.saving){this.queued=true;return this.saving;}
    const map=this.w.map;
    if(!map.startsWith("dream.")||this.replay)return Promise.resolve();
    const write=async()=>{
      do{
        this.queued=false;
        const climate=this.prefs.climates[map];
        if(!climate)return;
        const hour=this.s.day??climate.hour;
        const signature=JSON.stringify([climate,Math.floor(hour*60),this.generated,this.prefs.tiles[map]?.length]);
        if(!force&&signature===this.previous)continue;
        try{
          await keepWorld(map,hour,climate.weather,climate);
          this.worldSaved=true;
          this.previous=signature;
        }catch{
          this.worldSaved=false;
          if(!this.aborted)this.notice(this.say("世界未写入本机，请检查存储并导出","World not saved. Check storage and export."));
        }
      }while(this.queued);
    };
    this.saving=write().finally(()=>{this.saving=undefined;});
    return this.saving;
  }
  mapLabel(id:string) {
    return this.names.get(id) ?? mapName(id)?.[this.prefs.config.zh?2:1];
  }
  renameWorld(value:string) {
    const p=this.prefs;
    p.labels[this.w.map]=value.trim();
    this.names=mapLabels(p.worlds,p.labels,p.config.zh);
    this.persist();
    this.sync({...this.frame});
  }
  config(update: Partial<Config>) {
    const p = this.prefs;
    p.config = { ...p.config, ...update };
    if(update.zh!==undefined)this.names=mapLabels(p.worlds,p.labels,p.config.zh);
    if(!this.replay) this.sync({...this.frame});
    this.persist();
    this.worker.postMessage({ kind: "config", settings: p.config });
  }
  camera(update: Partial<Lens>) {
    if (this.replay && !this.rec && ["shot","view","distance","lift","pan","pitch","zoom","fov"]
      .some(k=>k in update)) this.customFrame=true;
    if (this.replay && this.playback && update.shot !== undefined) {
      if (update.shot === 7) this.playback = 8;
      else if (this.prefs.lens.shot === 7) this.playback = 1;
    }
    if ((update.view !== undefined || update.shot !== undefined) && update.director === undefined)
      update = { ...update, director:false };
    this.prefs.lens = { ...this.prefs.lens, ...update };
    if(!this.replay) this.sync({...this.frame});
    this.persist();
  }
  clear() {
    this.joystick?.release();
    this.returnRequest=undefined;
    this.padIndex = -1;
    this.held.clear();
    this.keys.clear();
    this.mouse = [0, 0];
    this.worker.postMessage({ kind: "input", axes: [0, 0, 0, 0] });
  }
  private queryTicket=0;
  send(cmd:Command,accepted?:()=>void){
    if(cmd.kind!=="capture")this.queryTicket++;
    const query=cmd.kind==="scout"?cmd.target:cmd.kind==="detour"?cmd.stop.identify:
      cmd.kind==="go" || cmd.kind==="insert"?cmd.stops.find(stop=>isVisual(stop.identify))?.identify:undefined;
    if(!isVisual(query))return this.dispatch(cmd,accepted);
    if(this.aborted || this.replay || this.offline || this.lost)return;
    const ticket=this.queryTicket,epoch=this.epoch,sequence=this.s.sequence;
    // Loading a large model must never trigger a delayed takeoff. A cold
    // start is explicit in Resources. Only probe an already running helper.
    void sculptorStatus().then(status=>{
      if(this.aborted || this.epoch!==epoch || this.queryTicket!==ticket ||
         this.s.sequence!==sequence || this.s.paused || document.hidden)return;
      if(status?.vision!==true || (!status.translator && /[\u3400-\u9fff]/.test(query))){
        this.notice(this.say("请在模型管理中启动带视觉编码器的本机 GPU 生成器，中文目标还需翻译模型",
          "Start the local GPU generator with CLIP in Models. Chinese queries also need the translator."));
        return;
      }
      this.dispatch(cmd,accepted);
    });
  }
  private dispatch(cmd: Command, accepted?:()=>void) {
    // An automatic shutter acknowledgement must not cancel a pending return.
    if (cmd.kind!=="capture") this.returnRequest=undefined;
    if (this.replay) return;
    if (this.offline) {
      this.notice(this.say("请重新打开场景","Reopen the scene"));
      return;
    }
    if (this.lost && !(cmd.kind === "pause" && cmd.value)) return;
    if (!this.s.crash && this.latencyMs>500 && cmd.kind!=="pause" && cmd.kind!=="capture") {
      // The simulation worker may be healthy while WebGL stalls. Wait for
      // one fresh pose in the same sortie. Never replay manual stick input.
      if(cmd.kind==="home" && this.s.armed && !this.awaiting && !document.hidden){
        this.clear();
        this.returnRequest={sequence:this.s.sequence,epoch:this.epoch,deadline:performance.now()+1200};
        this.notice(this.say("等待最新位置后返航","Waiting for a fresh position to return"));
        return;
      }
      this.notice(this.say("正在等待飞行数据，指令未发送","Waiting for telemetry. Command not sent."));
      return;
    }
    if(cmd.kind==="mode" && this.s.armed && cmd.mode!=="auto" && this.keys.size){
      this.notice(this.say("已松开旧输入，请重新按方向键","Controls centered · press a movement key again"));
    }
    if (
      cmd.kind === "pause" ||
      cmd.kind === "mode" ||
      cmd.kind === "go" ||
      cmd.kind === "detour" ||
      cmd.kind === "insert" ||
      cmd.kind === "scout" ||
      cmd.kind === "cancel" ||
      cmd.kind === "cancelReturn" ||
      cmd.kind === "turn" ||
      cmd.kind === "land" ||
      cmd.kind === "home" ||
      cmd.kind === "hold" ||
      cmd.kind === "reset"
    ) {
      this.clear();
      this.held = new Set(["locked"]);
    }
    if (cmd.kind === "repair") this.lastCommand = undefined;
    if (cmd.kind==="pause" && !cmd.value) this.lastFrame=performance.now();
    if (cmd.kind === "reset" || cmd.kind === "repair") {
      this.summary = undefined;
      this.pending.clear();
      if (this.rec && this.rec.state !== "inactive") this.rec.stop();
      this.encoding = false;
      this.rec = undefined;
      this.capture = 0;
      this.track = [];
      this.nextShot = 0;
    }
    const repeatable=cmd.kind==="race" || cmd.kind==="go" || cmd.kind==="launch" || cmd.kind==="scout";
    if (repeatable || accepted) {
      const ticket=++this.ticket;
      this.pending.set(ticket,()=>{
        if (repeatable) {
          this.lastCommand=structuredClone(cmd);
          this.summary=undefined;
        }
        accepted?.();
      });
      const history=cmd.kind==="scout" && !cmd.blind?this.prefs.surveys[this.w.map]?.stations.map(a=>a.p):undefined;
      this.worker.postMessage(history?{...cmd,ticket,history}:{...cmd,ticket});
    } else this.worker.postMessage(cmd);
  }
  race(gates:Point[]) {
    const points=gates.map(({x,y,z})=>({x,y,z}));
    this.send({kind:"race",gates:points},()=>{
      const p=this.prefs;
      if(JSON.stringify(p.circuits[p.map]?.gates)!==JSON.stringify(points))
        p.circuits[p.map]={gates:points};
      this.persist();
    });
  }
  switch(mode: Mode) {
    if(mode===this.s.mode) return;
    this.send({ kind: "mode", mode });
  }
  importTour?:Itinerary;
  idea?:{words:string;concept:Concept};
  design?:()=>void;
  local:{model?:import("../../desktop/bridge").FlightModel;expand?:string}={};
  private nextExpansion=0;
  private retries=0;
  private coolDown=0;
  get generated(){return this.view.surfaces?.generated()??0;}
  allowExpansion(enabled:boolean){
    this.local.expand=enabled?this.w.map:undefined;
    const maps=this.prefs.expanding.filter(id=>id!==this.w.map);
    if(enabled)maps.push(this.w.map);
    this.prefs.expanding=maps;
    this.persist();
    this.nextExpansion=this.retries=0;
    if(!enabled) this.view.surfaces?.cancel();
  }
  private extendWorld(s:State){
    const bank=this.view.surfaces;
    if(!bank || this.local.expand!==this.w.map) return;
    // Return follows an already explored route. Stop sampling unseen terrain
    // past home, and leave the local generator free for the next flight.
    if(this.replay || this.aborted || !s.armed || s.returning || s.phase==="landing" ||
       s.paused || s.crash || this.offline || this.lost || isVisual(s.target) || isVisual(s.stops[0]?.identify)){
      bank.cancel();
      return;
    }
    const now=performance.now();
    if(now<this.coolDown || s.capture || (this.fps && this.fps<Math.min(45,(this.prefs.lens.fps||60)*.8)))return;
    if(now<this.nextExpansion){bank.steer(s);return;}
    this.nextExpansion=Infinity;
    void bank.advance(s).then(added=>{
      if(added&&!this.aborted)void this.checkpoint(true);
      this.retries=0;
      this.nextExpansion=performance.now()+(added?300:1200);
    }).catch(error=>{
      if(this.aborted || this.local.expand!==this.w.map || error?.message==="cancelled"){
        this.nextExpansion=0;
        return;
      }
      const storage=error?.message==="storage" || error?.name==="QuotaExceededError";
      if(!storage && error?.message!=="translation" && ++this.retries<=3){
        this.nextExpansion=performance.now()+2000*2**this.retries;
        return;
      }
      this.allowExpansion(false);
      this.notice(storage?
        this.say("本地存储不可用或空间不足，已暂停生成","Generation paused. Check local storage and free space."):
        this.say("本地生成暂停，已保留已生成场景","Generation paused. Existing scenery remains available."));
    });
  }
  get inference() {
    const m=this.local.model;
    return m ? async(prompt:string,world=false)=>{
      const {flightSuggestion}=await import("../../desktop/bridge");
      if(this.aborted || this.s.armed || this.replay || this.local.model!==m) throw Error("Draft cancelled");
      return flightSuggestion(m,prompt,world);
    } : undefined;
  }
  changeWorld?:(id:string,raw?:string)=>void;
  private subject?:Point;
  private person?:number;
  create(words:string,concept?:Concept) {
    concept??=outline(words);
    const spec=concept.spec;
    if(!spec || !this.changeWorld) return false;
    if(this.s.armed || this.rec || this.replay || this.pending.size || this.s.paused) {
      this.notice(this.say("请先落地并结束录像或回放，再生成世界","Land and stop recording or replay before creating a world"));
      return false;
    }
    const sky={weather:concept.weather,hour:concept.hour};
    const id=address(spec);
    if(!recipe(id)) {
      this.notice(this.say("这个构想无法保存，请简化后重试","This draft cannot be saved. Try a simpler design."));
      return false;
    }
    // Keep the user's preview colours and water level. Only transient effects
    // need to be seeded outside the design itself.
    const effects=spec.design?revise(words,spec.design):undefined;
    const art=effects && {aurora:effects.aurora,flock:effects.flock,reverse:effects.reverse,glow:effects.glow};
    this.prefs.climates[id]={cycle:false,...sky,art,regions:[]};
    this.changeWorld(id);
    return true;
  }
  order(text: string, challenge = -1) {
    if (this.replay || this.s.paused || this.s.crash || this.lost || this.offline) return;
    if (this.latencyMs>500) {
      this.notice(this.say("等待飞行数据更新，已保留输入","Waiting for telemetry. Your command is still in the box."));
      return;
    }
    if (this.s.armed && this.s.phase === "landing" && challenge>=0) return;
    const p = this.prefs;
    const started = performance.now();
    const scene=this.w.field.atlas?.design,bank=this.view.surfaces;
    const words = scene && bank && challenge<0 ? localSubject(text.trim(),scene,bank.subject) : text.trim();
    if(challenge<0){
      const fresh=/^(?:直接创建世界|立即生成世界|create world now)[ ：:，,]+(.{2,600})$/i.exec(words);
      if(fresh)return this.create(fresh[1]);
      if(/^(?:取消天气计划|clear weather schedule)$/i.test(words)){
        delete p.cues[p.map];this.persist();this.notice(this.say("已取消天气计划","Weather schedule cleared"));return true;
      }
      const event=cue(quantities(words),scene?.earth);
      if(event){
        const queue=p.cues[p.map]??=[];
        if(queue.length>=12){this.notice(this.say("最多安排 12 次变化","Up to 12 changes per world"));return;}
        queue.push({at:(p.airtime[p.map]??0)+(this.s.armed?this.s.flight:0)+event.seconds,update:event.update});
        queue.sort((a,b)=>a.at-b.at);
        this.persist();this.notice(this.say("按飞行时间安排场景变化","Scene change scheduled in flight time"));
        return true;
      }
      if(/^(?:再过|飞行)?\d+秒后|^in \d+ seconds?/i.test(quantities(words))){
        this.notice(this.say("定时只支持 1 到 600 秒内的光照和天气","Schedule light or weather 1–600 seconds ahead"));return;
      }
    }
    if(challenge<0 && /衣服.*(?:什么颜色|啥颜色)|(?:what|which) colou?r.*(?:shirt|coat)/i.test(words)) {
      const person=this.s.vision?.person;
      if(person) this.person=person.index;
      this.notice(person ? this.say("根据机载画面，可能是","Optical estimate · ")+colorName(person.color,p.config.zh):
        this.say("机载画面里没有看清衣服颜色","No clear view of a shirt in the optical camera"));
      return true;
    }
    if(challenge<0 && (/^(?:你)?(?:看到什么了?|看到了什么|前面有什么|what (?:do you see|is ahead))[？?。]?$/i.test(words) ||
        (!this.pin && this.s.vision?.landmark && /^(?:这是什么|这是什么楼|前面是什么|what is (?:this|that)|which building)[？?。]?$/i.test(words)))){
      const v=this.s.vision;
      this.notice(v && (v.landmark || v.label!=="unknown") ? this.say("当前画面候选 · ","Likely subject · ")+visionName(v,p.config.zh):
        this.say("暂时没有清晰的机载观察结果","No clear optical observation yet"));
      return true;
    }
    if (challenge<0 && words.length<=256 && !Object.values(fieldCommands).some(pattern=>pattern.test(words)) && !/不要|别|取消|never|don.t|(?:不|没)要/i.test(words)) {
      const climateUpdate=climate(words,scene?.earth);
      const samePerson=this.person!==undefined && /^(?:再|把他|把她|给他|给她|那个人|改成|换成|now |change it)/i.test(words);
      const newColor=shirt(samePerson?"衣服"+words:words);
      const named=this.w.places.some(q=>[q.en,q.name].some(n=>n && words.toLowerCase().includes(n.toLowerCase())));
      const movement=/自动|辅助|任务|转向|前进|移动|后退|低一点|高一点|返航|降落|悬停|起飞|回来|手动|接管|拍照|继续|环绕|探索|向[前后左右]|\b(?:return|land|take off|hold|orbit)\b/i.test(words);
      if(!movement && !newColor && this.design && describeScene(words)){
        if(this.s.armed || this.rec || this.pending.size) {
          this.notice(this.say("请先落地并结束录制，再生成世界","Land and finish recording before creating a world"));
          return;
        }
        this.idea={words,concept:outline(words)};
        this.design();
        return true;
      }
      if(this.s.armed && !movement && !named && /^(?:想|请|帮我)?(?:换|生成|创建|打开)(?:一?个|一?张)?(?:新)?(?:世界|地图|场景)[吧。！!]?$/i.test(words)){
        this.notice(this.say("先降落再换世界。飞行中可以调整光线、天气和颜色","Land to change worlds. Light, weather and colours can change in flight."));
        return;
      }
      const subject=this.w.field.atlas?.design;
      if(subject && !movement && !newColor && !/生成.*世界|想象|创造.*世界|去|前往|飞到|飞进|看一看|看看|visit|go to|fly to|imagine|create.*world/i.test(words) &&
         (this.s.armed || /改|换|让|恢复|还原|变成|加|移除|出现|打开|关闭|设为|paint|change|add|remove|reset/i.test(words))) {
        const {x,y}=this.s.p;
        const art=revise(words,subject,p.config.art,[x,y,this.s.yaw,this.s.t]);
        if(art) {
          this.config({...climateUpdate,art});
          this.notice(this.say("已更新世界，保留当前航线","Updated scene · route preserved"));
          return true;
        }
      }
      if(!movement && !named && !newColor && canvasIntent(words)) {
        const scene=imagine(words,0);
        if(!this.s.armed && !this.rec && this.design && (inspiration(words) || scene ||
            /世界|场景|地图|生成|想象|飞进|带我去|world|imagine|create|take me to/i.test(words) ||
            (Object.keys(climateUpdate).length && words.length>6 && /的|中的|[a-z]+ [a-z]+ [a-z]+/i.test(words)))) {
          this.idea={words,concept:outline(words)};
          this.design();
          return true;
        }
        if(scene && !(this.s.armed && Object.keys(climateUpdate).length)) return this.create(words);
      }
      if(!movement && !named && !/照片|低点|高点|上次|调参|视角|录像|复拍|last |compare|video|photo/i.test(words) && (newColor || Object.keys(climateUpdate).length)) {
        const update:Partial<Config>={...climateUpdate};
        if(newColor) {
          const a=this.s;
          const people=this.w.actors.map((body,i)=>({i,body,q:a.actors[i]}))
            .filter(v=>v.q && v.body.kind<=2 && flat(v.q,a.p)<a.sight && visible(this.w.field,
              {...a.p,z:a.p.z+.17},{...v.q,z:1.2}))
            .sort((u,v)=>flat(a.p,u.q)-flat(a.p,v.q));
          const target=samePerson?people.find(v=>v.i===this.person):
            people.find(v=>Math.abs(angle(towards(a.p,v.q)-a.yaw))<1.2) ??
              (/前面|眼前|正前|ahead|in front/i.test(words)?undefined:people[0]);
          if(!target) { this.notice(this.say("附近没有可见的行人","No pedestrian in sight"));return; }
          this.person=target.i;
          update.shirts={...p.config.shirts,[target.i]:newColor};
          p.outfits[p.map]=update.shirts;
        }
        this.config(update);
        this.notice(this.say(this.w.indoor && update.weather?"室内保持干燥，已更新室外天气":"已更新场景",
          this.w.indoor && update.weather?"Weather outside changed · indoors stays dry":"Scene updated"));
        return true;
      }
    }
    if (challenge<0 && !this.s.armed && this.track.length && this.teach &&
        /调参|刚才|转弯|降落.*慢|悬停.*晃|tune|landing.*slow|turn.*sharp/i.test(words) &&
        preference(words) && !/去|起飞|返航|launch|return/i.test(words)) {
      this.lesson=words;
      this.teach();
      return true;
    }
    if (challenge<0 && !/别|不|取消|never|don.t/i.test(words) &&
        /上次.*(拍|夕阳|日落|照片|建筑.*变化)|last (?:sunset|photo)|compare.*last building/i.test(words)) {
      const sunset = /日落|夕阳|sunset/i.test(words);
      const compare=/变化|对比|compare/i.test(words);
      const photo = this.album.find(e=>e.map===p.map && e.kind==="photo" &&
        (!compare || (e.place && e.look && e.config.kit===p.config.kit)) &&
        (!sunset || (e.config.hour>=16 && e.config.hour<=19)));
      if (!photo) {
        this.notice(this.say("本地图还没有对应照片","No matching photo on this map"));
        return;
      }
      const stop = {...photo.p,z:Math.max(3,photo.p.z),heading:photo.yaw,look:photo.look,
        name:photoLabel(photo),place:photo.place,shot:compare || /再拍|重拍|reshoot/i.test(words),
        compareWith:compare ? photo.key : undefined};
      this.send(this.s.armed ? {kind:"detour",stop} : {kind:"go",stops:[stop],home:compare || /回来|返航|return/i.test(words)});
      return true;
    }
    const index = bookmarkIndex(words);
    if (index!==undefined && !p.stars[p.map][index]) {
      this.notice(this.say("本地图没有这个收藏点","No such bookmark on this map"));
      return;
    }
    const bookmark = text.trim().match(/^(?:回到|去|飞到|visit |go to )(.+?)(?:拍照|看看)?$/i);
    const saved = index!==undefined ? p.stars[p.map][index] : bookmark && p.stars[p.map].find(q => q.name && q.name === bookmark[1]);
    if (saved && challenge < 0) {
      const stop = {...saved,z:Math.max(saved.z,4),shot:/拍照/.test(text)};
      this.send(this.s.armed ? {kind:"detour",stop} : {kind:"go",stops:[stop],home:false});
      return true;
    }
    const refer=/它|那里|那栋|刚才那|背面|that one|behind it/i.test(words);
    const current=measured(this.s);
    const pointAt=/那栋|这栋|前面|那座|什么楼|which building|that building/i.test(words);
    const target=this.pin ?? (pointAt?current:undefined) ?? (refer ? this.s.stops[0]?.look ?? this.subject:undefined);
    if(target && /叫什么|什么楼|which building|what building/i.test(words)) this.subject={...target};
    const lake=this.w.places.find(q=>q.en==="Lake");
    const explicit=/^(?:go |take me )?home[.!]?$/i.test(words)?"return home":lake && /沿着湖边飞一圈/.test(words)
      ? words.replace(/^后面的任务取消[，, ]*(?:带我)?/,"").replace(/沿着湖边飞一圈/,"环绕"+lake.name):words;
    let job = request(this.w, this.s, p.config, explicit, challenge, target,
      fieldCommands.search.test(words)?p.observed[p.map]:p.visited[p.map]);
    if(challenge<0 && job.notice && !/什么|哪|为何|为什么|\?|？|what|why|which|去|前往|飞往|visit|go to/i.test(words) &&
        !this.w.places.some(q=>words.includes(q.name) || words.toLowerCase().includes(q.en.toLowerCase()))) {
      const suggestion=offlineIntent(words);
      if(suggestion) job=request(this.w,this.s,p.config,suggestion,-1,target,p.visited[p.map]);
    }
    this.latency = performance.now()-started;
    if (job.notice) {
      // An unfamiliar noun phrase can start a draft. Never replace a failed
      // mission, a safety message or an airborne instruction with a map change.
      if(job.unrecognized && this.design && !this.s.armed && !this.rec && challenge<0 &&
          words.length>=2 && words.length<=600 && canvasIntent(words) &&
          !/低|高点|慢点|快点|返回|停止|暂停|导航|快进|镜头|调参|语音|速度|[?？]|\b(?:move|pause|start|turn|speed|help|status|faster|slower)\b/i.test(words) &&
          !this.w.places.some(q=>[q.en,q.name].some(n=>n && words.toLowerCase().includes(n.toLowerCase())))) {
        this.idea={words,concept:outline(words)};
        this.design();
        return true;
      }
      this.notice(job.notice);
      return;
    }
    const cmd=job.cmd;
    // Preferences, focus, speed and recording belong to the accepted job.
    // Do not apply them to the previous route if the pilot refuses an edit.
    const apply = () => {
      if (job.remember && cmd?.kind==="speed") {
        const tune=p.config.style==="Custom" ? p.config.tuning : presets[p.config.style];
        p.undo={style:p.config.style,tuning:p.config.tuning,lessons:p.config.lessons,descent:p.config.descent};
        this.config({style:"Custom",tuning:[cmd.value,...tune.slice(1)]});
      }
      if (cmd?.kind==="go" || cmd?.kind==="insert" || cmd?.kind==="detour") {
        const stops=cmd.kind==="detour"?[cmd.stop]:cmd.stops;
        this.subject=stops.find(q=>q.look)?.look ?? this.subject;
        this.pin=undefined;
      }
      if(job.sunset){
        const earth=this.w.field.atlas?.design.earth;
        this.config({hour:twilight(earth,17.5,earth && phase(earth,p.config.art?.season,this.s.armed?this.s.flight:0)),cycle:false});
      }
      if (job.photo) this.shoot=true;
      if (job.video && !this.rec) {
        this.camera({view:2,shot:0,director:!!job.director});
        this.film();
      }
      if (job.speed && cmd?.kind!=="go" && cmd?.kind!=="speed")
        this.send({kind:"speed",value:job.speed});
    };
    if (!cmd) apply();
    else if (cmd.kind==="go") this.send({...cmd,limit:job.speed ?? cmd.limit},apply);
    else if (cmd.kind==="scout") this.send({...cmd,seek:!!cmd.target || /建筑|楼|facade|building/i.test(words)},apply);
    else this.send(cmd,apply);
    return true;
  }
  sameFlight(key?:string) { return key === this.sortie; }
  get eta() {
    const s = this.s;
    const speed = Math.min(s.speedLimit, this.prefs.config.style === "Custom"
      ? this.prefs.config.tuning[0] : presets[this.prefs.config.style][0]);
    let point = s.p, eta = 0;
    for (const q of s.route) {
      eta += Math.max(flat(point,q)/speed, Math.abs(q.z-point.z)/3);
      point = q;
    }
    // A route is only the current leg. Estimate the rest without invoking
    // the full obstacle planner on every UI render.
    if (!s.returning && !s.survey) {
      for (const [i,q] of s.stops.entries()) {
        if (i>0) eta+=Math.max(flat(point,q)/speed,Math.abs(q.z-point.z)/3);
        if (!q.pass || q.dwell) eta+=Math.max(0,Math.max(.75,q.dwell??0)-(i===0?s.settled:0));
        point=q;
      }
      if (s.goHome) eta+=Math.max(flat(point,s.origin)/speed,Math.abs(point.z-4)/3);
    }
    if (s.returning || s.goHome || s.phase==="landing")
      eta+=(s.phase==="landing" ? s.p.z : 4)/Math.max(.5,this.prefs.config.descent);
    return s.survey ? 0 : Math.ceil(eta);
  }
  archive(kind: "save" | "track", s: State, auto = false) {
    // A rolling resume file is independent from explicit saves. Only the last
    // few seconds of track are needed to continue a mission from full state.
    const e = record(this.w.map, s, this.prefs.config, this.prefs.lens, kind,
      auto ? this.track.slice(-160) : this.track.slice());
    // Keep a shared settings snapshot until the pilot actually changes a setting.
    // The first checkpoint in a trimmed resume window always has its own settings.
    if (e.track) e.track = this.compact(e.track);
    e.session = this.sortie;
    if (auto) e.key = "resume/" + e.map;
    e.size = new Blob([JSON.stringify(e)]).size;
    void write(e)
      .then(() => {
        if (this.aborted) return;
        this.refresh();
        if (kind === "save" && !auto) this.notice(this.say("已存档", "Saved"));
      })
      .catch(() => {
        if (auto) this.full = true;
        if (this.summary?.key === e.key) this.summary.saved = false;
        this.notice(this.say("未保存，请检查相册空间", "Not saved · check Gallery storage"));
      });
    return e;
  }
  get canRewind() {
    return !!(this.replay?.track ?? this.track).some(q => q.checkpoint?.armed);
  }
  rewind(seconds: number) {
    const track = this.replay?.track ?? this.track;
    if (!track.length || this.lost || this.rec) return;
    const t = (this.replay ? this.cursor+track[0].t : this.s.t) - seconds;
    const snapshots = track.filter(q => q.checkpoint?.armed);
    const pick = [...snapshots].reverse().find(q => q.t <= t) ?? (seconds > 0 ? snapshots[0] : undefined);
    const settings = pick?.settings;
    if (!pick?.checkpoint || !settings || settings.kit !== this.prefs.config.kit) {
      this.notice(this.say("请选有存档的时间点，并使用原机型", "Select a saved point and the original aircraft"));
      return;
    }
    const state = restore(this.w.home,structuredClone(pick.checkpoint));
    if (!this.replay && this.s.armed) this.archive("save",this.s);
    if (this.replay) {
      this.resumePaused=true;
      this.end();
    }
    this.epoch++; this.pending.clear();
    this.clear();
    this.held.add("locked");
    this.summary = undefined;
    this.poses = [];
    this.track = this.expand(track.slice(0,track.indexOf(pick)+1));
    this.shoot = false;
    this.capture = 0;
    this.sortie = crypto.randomUUID();
    this.lastShot = undefined;
    this.nextShot = state.t + 6;
    this.nextSave = state.t + 15;
    this.nextPoint = state.t + 1;
    this.lastCommand = undefined;
    state.sequence = this.s.sequence + 1;
    state.paused = true;
    state.wait = 0;
    state.capture = 0;
    this.prefs.config = { ...defaults, ...this.prefs.config, ...settings, zh: this.prefs.config.zh };
    this.frame = {s:state,seconds:0,wall:0,gaps:0,epoch:this.epoch};
    this.sync(this.frame);
    this.lastFrame=performance.now();
    this.awaiting=true;
    this.worker.postMessage({kind:"init",world:this.w,config:this.prefs.config,state,epoch:this.epoch,paused:true});
    this.notice(this.say("已回到存档点，空格继续", "Restored · Space to continue"));
  }
  editFrames(clear = false, remove?:number) {
    this.customFrame=false;
    const e = this.replay;
    if (!e || this.rec) return;
    const previous=e.frames;
    const rest = (previous ?? []).filter(k => remove!==undefined ? k.t!==remove : Math.abs(k.t-this.cursor)>.15);
    if (rest.length >= 64 && !clear) {
      this.notice(this.say("最多 64 个镜头点", "64 keyframes maximum"));
      return;
    }
    e.frames = clear ? [] : remove!==undefined ? rest : [...rest,keyframe(this.prefs.lens,this.cursor)].sort((a,b) => a.t-b.t);
    const saved = {...e,track:e.track && this.compact(e.track)};
    saved.size = new Blob([JSON.stringify(saved)]).size;
    void write(saved).then(this.refresh).catch(()=>{
      if (e.frames===saved.frames) e.frames=previous;
      this.notice(this.say("镜头点保存失败","Could not save keyframes"));
    });
  }
  highlight(seconds: number) {
    if (!this.replay?.track?.length || this.rec) return;
    const plan=cuts(this.replay.track,seconds,this.clipRate,this.heroFirst);
    if (!plan.duration) {
      this.notice(this.say("航迹太短，无法剪辑","Track too short to edit"));
      return;
    }
    this.customFrame=false;
    this.clip = {plan, elapsed:0};
    this.cursor=plan.source(0);
    this.playback = 1;
    this.film();
    if (!this.rec) this.clip = undefined;
  }
  async play(key: string) {
    if (this.rec || this.replay || this.offline || this.pending.size || this.s.armed) return;
    const attempt=++this.playing;
    const e = await item(key).catch(() => undefined);
    if (this.aborted || this.s.armed || this.pending.size || this.rec || attempt!==this.playing) return;
    if (!e?.track?.length || e.map !== this.w.map || e.config.kit !== this.prefs.config.kit) {
      this.notice(this.say("请在原地图和原机型打开有效航迹","Open a saved track on its original map and aircraft"));
      return;
    }
    this.summary = undefined;
    this.resumePaused = this.s.paused;
    if (!this.s.paused) this.send({ kind: "pause", value: true });
    e.track = this.expand(e.track);
    this.customFrame=false;
    this.view.surfaces?.cancel();
    this.genie.stop();
    this.replay = e;
    this.cursor = 0;
    this.playback = this.prefs.lens.shot === 7 ? 8 : 1;
  }
  seek(cursor:number) {
    if (!this.replay?.track?.length || this.rec) return;
    this.customFrame=false;
    this.cursor=clamp(cursor,0,this.replay.track.at(-1)!.t-this.replay.track[0].t);
  }
  end() {
    if (this.rec) this.film();
    this.replay = undefined;
    this.music=undefined;
    this.clip = undefined;
    this.playback = 0;
    if (!this.resumePaused) this.send({ kind: "pause", value: false });
  }
  film() {
    if (this.rec) {
      this.clip = undefined;
      if (this.rec.state !== "inactive") this.rec.stop();
      this.encoding = false;
      this.rec = undefined;
      return;
    }
    try {
      if (!this.clip && this.prefs.lens.shot === 7) {
        if (!this.replay) {
          this.notice(this.say("请在三维回放中导出 8 倍延时视频", "Export 8× time-lapse from a 3D replay"));
          return;
        }
        this.playback = 8;
      }
      // Wait for the first encoded frame before advancing a short replay.
      // Hardware encoders can take longer to start than an 8× clip lasts.
      if (!this.clip && this.replay?.track) {
        if (
          this.prefs.lens.shot === 7 ||
          this.cursor >= this.replay.track.at(-1)!.t - this.replay.track[0].t - 0.3
        )
          this.cursor = 0;
        this.playback ||= 1;
      }
      const movie = (this.rec = video(this.canvas, () =>
        this.notice(this.say("无法导出，检查素材或移除配乐后重试", "Check recording and soundtrack, then retry.")),
        this.prefs.lens.aspect, this.replay ? this.music??(this.clip && this.prefs.scoreMusic?this.clip.plan.duration:undefined) : undefined,
      ));
      this.encoding = !!this.replay;
      movie.addEventListener(
        "start",
        () => {
          if (this.rec === movie) this.encoding = false;
        },
        { once: true },
      );
      setTimeout(() => {
        if (this.rec === movie && this.encoding) this.film();
      }, 8000);
      movie.addEventListener(
        "stop",
        () => {
          if (this.rec === movie) {
            this.rec = undefined;
            this.clip = undefined;
            this.encoding = false;
          }
        },
        { once: true },
      );
    } catch {
      this.notice(this.say("当前设备无法录制", "Recording unavailable"));
    }
  }
  receive(f: Frame) {
    if ((f.epoch ?? 0) !== this.epoch || this.aborted) return;
    const old = this.s,
      s = f.s,
      p = this.prefs;
    if(f.reuseScans) s.scans=old.scans;
    const change=s.outfit;
    if(change?.changed!==undefined && change.changed!==old.outfit?.changed && change.stable &&
       s.sequence===old.sequence && !s.reason && !s.returning && !this.awaiting && !this.replay) {
      this.person=change.index;
      this.notice(this.say("画面中，衣服变成了","Shirt appears to have changed to ")+colorName(change.stable,this.prefs.config.zh));
    }
    this.lastFrame=performance.now();
    if (this.awaiting && this.recovering)
      this.notice(this.say("已恢复到暂停位置，核对后按空格继续","Restored and paused. Check the position, then press Space."));
    this.awaiting=false;
    this.recovering=false;
    this.frame = f;
    const pending=this.returnRequest;
    if(pending){
      const now=performance.now();
      if(pending.epoch!==this.epoch || pending.sequence!==s.sequence || !s.armed || s.crash ||
        s.paused || this.lost || this.replay || this.offline || document.hidden || this.keys.size){
        this.returnRequest=undefined;
      }else if(now>pending.deadline){
        this.returnRequest=undefined;
        this.notice(this.say("定位等待超时，请重新返航","Position timed out. Request return again."));
      }else if(f.stamp && performance.timeOrigin+now-f.stamp<350) {
        this.returnRequest=undefined;
        this.send({kind:"home"});
      }
    }
    if (f.receipt) {
      const accepted=this.pending.get(f.receipt.id);
      this.pending.delete(f.receipt.id);
      if (f.receipt.ok && !this.lost && !this.replay && !s.crash) accepted?.();
    }
    if (
      s.paused ||
      s.crash ||
      s.armed !== old.armed ||
      old.paused ||
      s.sequence !== old.sequence ||
      s.t < old.t ||
      s.t - old.t > 0.15
    )
      this.poses = [];
    if (this.poses.at(-1)?.t === s.t) this.poses.pop();
    this.poses.push(s);
    if (this.poses.length > 5) this.poses.shift();
    if (this.lost) this.sync(f);
    if (!s.armed && !old.armed && s.message !== old.message && s.message && !s.result)
      this.notice(s.message);
    if (s.armed !== old.armed) this.garage = false;
    if(this.w.field.atlas) this.extendWorld(s);
    if(s.armed && !s.paused && !this.replay && this.w.map===p.map && !this.lost){
      const queue=p.cues[p.map];
      const now=(p.airtime[p.map]??0)+s.flight;
      if(queue?.length && queue[0].at<=now) {
        const update:Partial<Config>={};
        while(queue.length && queue[0].at<=now)Object.assign(update,queue.shift()!.update);
        this.config(update);
        this.notice(this.say("场景按计划变化","Scheduled scene change"));
      }
      if(s.done.length>old.done.length && this.w.field.atlas){
        const seen=p.discoveries[p.map]??=[];
        const observed=s.done.slice(old.done.length).filter(q=>documented(q) && q.place);
        if(observed.length){
          const unlock=(key:string,title:string)=>{
            if(seen.includes(key))return;
            seen.push(key);
            this.notice(this.say("发现隐藏景观 · ","Secret unlocked · ")+title);
          };
          const prior=seen.length;
          if(this.w.field.atlas.design.next && observed.some(q=>q.y>=144))
            unlock("crossing",this.say("云海彼岸","Across the mist"));
          if(s.snow>.25)unlock("snow",this.say("初雪","First snow"));
          if(Math.abs(s.day-6)<1 || Math.abs(s.day-18)<1)unlock("twilight",this.say("暮光","Twilight"));
          if(seen.length!==prior)this.persist();
        }
      }
    }
    if (!this.replay && p.config.vibration && !document.hidden && document.hasFocus() &&
        (s.armed !== old.armed || (s.reason && s.reason !== old.reason)) &&
        performance.now() > this.rumbleAt) {
      this.rumbleAt = performance.now() + 900;
      const actuator = this.gamepad()?.vibrationActuator;
      if (actuator?.playEffect) void actuator.playEffect("dual-rumble", {
        duration: 130, weakMagnitude: .24, strongMagnitude: s.crash ? .6 : .12,
      }).catch(() => undefined);
    }
    if (s.armed && !old.armed) {
      this.track = [];
      this.capture = 0;
      this.lastShot = undefined;
      this.nextShot = s.t + 6;
      this.nextSave = s.t + 15;
      this.nextPoint = s.t;
      this.sortie = crypto.randomUUID();
      this.summary = undefined;
      p.welcome = false;

      unique(p.badges, 0);
    }
    if (s.armed || old.armed) {
      if (!this.track.length || s.t - this.track[this.track.length - 1].t >= 0.097 || !s.armed) {
        const row = sample(s);
        if (this.lastRecorded!==p.config || !this.track.length) row.settings=p.config;
        this.lastRecorded=p.config;
        row.weather=p.config.weather;
        row.shirts=p.config.shirts;
        const last=s.done.at(-1);
        if (last?.takenAt!==undefined && s.t-last.takenAt<.15) row.photoScore=last.quality;
        if (s.armed && !s.capture && s.t >= this.nextPoint) {
          row.checkpoint = s;
          row.settings = p.config;
          this.nextPoint = s.t + 1;
        }
        this.track.push(row);
        if (this.track.length > 12000) this.track.splice(0, 1000);
      }
      if (p.autosave && !this.full && s.armed && !s.paused && !s.capture && s.t >= this.nextSave) {
        this.nextSave = s.t + 20;
        this.archive("save",s,true);
      }
      unique(p.tiles[p.map], Math.floor(s.p.x / 30) + "," + Math.floor(s.p.y / 30));
      for (const x of this.w.places) if (flat(x, s.p) < x.distance + 5) unique(p.visited[p.map], x.en);
      if (s.done.length>old.done.length) {
        for (const goal of s.done.slice(old.done.length)) {
          if (goal.place && documented(goal))
            unique(p.observed[p.map],goal.place);
        }
        if (this.w.places.length && this.w.places.every(a=>p.observed[p.map].includes(a.en))) unique(p.badges,4);
        this.persist();
      }
    }
    if (old.armed && !s.armed && s.result) {
      if (this.rec) this.film();
      if(p.config.art?.season!==undefined && this.w.field.atlas){
        this.config({art:{...p.config.art,season:(p.config.art.season+s.flight/180)%4}});
      }
      p.time += s.flight;
      p.airtime[p.map]=(p.airtime[p.map] ?? 0)+s.flight;
      p.fleet[p.config.kit]=(p.fleet[p.config.kit] ?? 0)+1;
      p.distance += s.length;
      p.furthest = Math.max(s.furthest, p.furthest);
      p.sorties++;
      // Even if no photo established the subject, safely acquired range
      // samples remain useful. Never promote the mission on that basis.
      if(!s.crash && !s.blind && s.phase==="landed" && s.scans?.length && p.map===this.w.map){
        p.surveys[p.map]=remember(p.surveys[p.map],s.scans);
      }
      if (s.result === "complete") {
        const course=p.circuits[p.map];
        if(course && s.race?.time && JSON.stringify(course.gates)===JSON.stringify(s.race.gates)){
          course.best=Math.min(course.best??Infinity,s.race.time);
        }
        p.success++;
        unique(p.badges, 1);
        if (s.autonomous) {
          unique(p.badges, 6);
          p.automatic++;
        }
        if (s.peakAcceleration < 3.1) unique(p.badges, 5);
        if (s.day >= 16 && s.day < 18) unique(p.badges, 7);
        if (s.mission >= 0) {
          unique(p.missions,s.mission);
          const key = p.map+"/"+s.mission;
          p.best[key] = Math.max(p.best[key] ?? 0,score(s));
        }
      }
      if (s.reviews>0) unique(p.badges, 3);
      this.persist();
      const e = this.archive("track", s);
      const {key,label,score:rating,session,reviews,error}=e;
      this.summary = {key,label,score:rating,session,reviews,error,saved:true};
      if (p.autosave && !this.full && !s.crash) this.archive("save",s,true);
    }
    if (!this.replay && s.message && s.message !== this.lastSpoken && p.voice && window.speechSynthesis) {
      const line = new SpeechSynthesisUtterance(s.message);
      const voice = speechSynthesis
        .getVoices()
        .find((v) => v.localService && v.lang.startsWith(p.config.zh ? "zh" : "en"));
      if (voice) {
        line.volume = p.config.voiceVolume;
        line.voice = voice;
        speechSynthesis.speak(line);
      }
      this.lastSpoken = s.message;
    }
    if (s.paused && !this.replay && this.rec?.state === "recording") this.rec.pause();
    if (!s.paused && !this.replay && this.rec?.state === "paused") this.rec.resume();
  }
  stick() {
    if (this.replay || this.s.crash || this.offline || this.awaiting || this.latencyMs>350 ||
        document.hidden || !document.hasFocus() || this.garage || this.s.paused) {
      this.joystick?.release();
      return;
    }
    if (document.activeElement?.matches("input:not([type=range]),textarea,select,[contenteditable]")) {
      if (!this.held.has("locked")) this.clear();
      this.held.add("locked");
      return;
    }
    const g = this.gamepad();
    const axis = (i: number) => stickValue(this.controls, g, i);
    if (this.padIndex !== (g?.index ?? -1)) {
      this.clear();
      this.padIndex = g?.index ?? -1;
      this.pad.clear();
      if (g) this.held.add("locked");
    }
    if (this.held.size) {
      if (g && ([0,1,2,3].some(i=>axis(i)!==0) || this.controls.buttons.some(i=>g.buttons[i]?.pressed))) return;
      this.held.clear();
      this.pad.clear();
    }
    if (g) {
      const pressed = new Set(this.controls.buttons.filter(i=>g.buttons[i]?.pressed));
      const actions = this.controls.buttons.map((i,a)=>pressed.has(i) && !this.pad.has(i) ? a : -1);
      this.pad = pressed;
      if (actions[4]===4) {
        this.send({kind:"pause",value:!this.s.paused});
        return;
      }
      if (!this.s.paused && pressed.size===1) {
        if (actions[0]===0) this.send({kind:this.s.armed ? "home":"launch"});
        else if (actions[1]===1) this.switch("manual");
        else if (actions[2]===2) this.switch("assist");
        else if (actions[3]===3) this.switch("auto");
      }
    }
    if (this.s.paused) return;
    const axes=inputs(this.controls,this.keys,g,this.mouse);
    if (this.joystick) {
      // Keep keyboard climb and yaw available. Lift clear of the pad before translating.
      const moving=this.s.armed && this.s.phase!=="launch" && this.s.mode!=="auto";
      axes[0]=moving ? this.joystick.axes[0] : 0;
      axes[1]=moving ? this.joystick.axes[1] : 0;
    }
    this.worker.postMessage({kind:"input",axes});
  }
  take(s: State, automatic: boolean, frame?:Promise<HTMLCanvasElement>) {
    const p = this.prefs,
      token = s.capture;
    this.shoot = false;
    this.capture = token;
    this.nextShot = s.t + 12;
    const e = record(p.map, s, p.config, p.lens, "photo");
    const epoch = this.epoch;
    e.session = this.sortie;
    e.viewpoint=this.view.viewpoint();
    if(token && frame && e.place && !s.stops[0]?.reshoot) e.rendered=this.view.framed(e.place);
    if (token && !s.stops[0]?.reshoot) {
      e.lens = { ...lens, view: 1 };
    }
    e.lens={...e.lens,aspect:frame?16/9:(token && s.stops[0]?.crop) || e.lens.aspect || this.canvas.width/Math.max(1,this.canvas.height)};
    const generated=!!this.w.field.atlas && !this.w.indoor;
    const save=(canvas:HTMLCanvasElement)=>picture(canvas,e,s,token?minimumPhoto(s.stops[0]):automatic?50:0,generated);
    void (frame?frame.then(save):save(this.canvas))
      .then((created) => {
        if (this.aborted || this.epoch !== epoch) return;
        this.lastShot = s.p;
        this.flash = performance.now();
        if (created) p.photos++;
        if (e.compareWith) this.notice(this.say("复拍已保存，可在相册对照","Open Gallery to compare the shots"));
        if (s.day >= 16 && s.day <= 19) unique(p.badges, 2);
        this.persist();
        this.refresh();
        if (token && this.s.sequence === s.sequence)
          this.send({ kind: "capture", id: token, ok: true, quality: e.quality, subject:e.subject });
      })
      .catch(() => {
        if (token && !this.aborted && this.epoch === epoch && this.s.sequence === s.sequence)
          this.send({ kind: "capture", id: token, ok: false, quality: e.blob ? undefined : e.quality });
        if (!automatic || (token && e.blob))
          this.notice(this.say("画面质量或可用空间不足", "Check frame quality or storage"));
      });
  }
  start() {
    let last = 0,
      next = 0,
      frames = 0,
      stamp = 0,
      input = 0,
      hud = 0;
    const loop = (now: number, headset=false) => {
      if (this.aborted) return;
      if(!headset) {
        this.raf = requestAnimationFrame(loop);
        if(this.view.immersive())return;
      }
      if (this.lost) return;
      if(!last && this.view.warming(this.s.armed || headset || !!this.replay))return;
      if (document.hidden || (last && now-last>1000)) this.lastFrame=now;
      else if (!this.offline && (this.awaiting || (!this.s.paused && !this.s.crash && !this.replay))
          && now-this.lastFrame>(this.awaiting?10000:3500)) {
        this.recover?.();
      }
      const p = this.prefs,
        l = p.lens,
        track = this.replay?.track;
      if (now - input > 24) {
        this.stick();
        input = now;
      }
      if (now + 1 < next) return;
      const delta = last ? now - last : 0;
      last = now;
      const period = l.fps ? 1000 / l.fps : 0;
      next = now > next + period ? now + period : next + period;
      // Compiling the scene on the first draw is startup work. Start
      // counting intervals at the next visible presentation. Subsequent
      // stalls, even a multi-second one during flight, stay in the sample.
      if(document.hidden || !delta){
        stamp=frames=this.fps=0;
      }else if(!stamp)stamp=now;
      else frames++;
      if (stamp && now - stamp >= 1000) {
        this.fps = (frames * 1000) / (now - stamp);
        const busy=document.hidden || (!document.hasFocus() && frames<=2) || !!this.rec || !!this.s.capture;
        this.quality.measure(l,this.fps,busy);
        this.quality.update(l,this.fps,busy,this.s.armed);
        if(this.local.expand===this.w.map && !busy){
          const rate=l.fps||60;
          if(this.fps<Math.min(42,rate*.75)){
            this.coolDown=now+6000;
            this.view.surfaces?.cancel();
          }
        }
        frames = 0;
        stamp = now;
      }
      let s = this.s;
      let recorded: Config | undefined;
      let finished = false;
      if (track) {
        const advance = this.encoding ? 0 : this.playback * delta / 1000;
        if (this.clip) {
          if (!this.encoding && this.playback) this.clip.elapsed+=delta/1000;
          this.cursor=this.clip.plan.source(this.clip.elapsed);
        } else this.cursor = Math.min(track.at(-1)!.t - track[0].t,this.cursor + advance);
        const t = track[0].t + this.cursor;
        let lo = 0,
          hi = track.length - 1;
        while (lo < hi) {
          const mid = (lo + hi) >>> 1;
          if (track[mid].t < t) lo = mid + 1;
          else hi = mid;
        }
        const i = lo;
        const b = track[i],
          a = track[Math.max(0, i - 1)];
        for (let j=i;j>=0;j--) {
          if (track[j].t<=t && track[j].settings) {recorded=track[j].settings;break;}
        }
        const frac = clamp((t - a.t) / Math.max(0.001, b.t - a.t), 0, 1);
        s = {
          ...s,
          ...(t >= track.at(-1)!.t ? track.at(-1)! : a),
          result: "",
          crash: false,
          capture: 0,
          t,
          p: trace(a,b,frac),
          yaw: a.yaw + angle(b.yaw - a.yaw) * frac,
          paused: !this.playback,
        };
        finished = this.clip ? this.clip.elapsed >= this.clip.plan.duration :
          this.cursor >= track.at(-1)!.t - track[0].t;
      }
      const cfg = this.replay ? { ...defaults, ...(recorded ?? this.replay.config) } : p.config;
      // Render one short interval behind the worker. Capture and control always
      // use the exact confirmed state, including while display frames are dropped.
      let pose = s;
      if (!track && this.frame.stamp && !s.paused && !s.crash && !s.capture && !this.shoot) {
        const t = s.t + (performance.timeOrigin + now - this.frame.stamp - 36) / 1000;
        const i = this.poses.findIndex((p) => p.t >= t);
        if (i >= 0) {
          const b = this.poses[i];
          pose = i ? interpolate(this.poses[i - 1], b, t) : b;
        }
      }
      const director=this.clip && !this.replay?.frames?.length ? {...l,director:true}:l;
      let view = this.replay && this.customFrame && !this.rec ? l : compose(director,pose,this.replay?.frames ?? [],this.cursor);
      if(view.director && (!track || (this.clip && !this.replay?.frames?.length)) && pose.armed && !l.comfort) {
        const prev=this.directed;
        if(prev && pose.phase===prev.phase && pose.t>=prev.t && pose.t-prev.t<2.6) {
          // A passing tree should not cause back-to-back cuts.
          view={...view,view:prev.view.view,shot:prev.view.shot,pan:prev.view.pan};
        } else this.directed={view,t:pose.t,phase:pose.phase};
      } else this.directed=undefined;
      const display = { ...view, quality:this.quality.current(l), hide:!!track && l.hide };
      this.view.draw(pose, cfg, display, this.garage && !s.armed, false, !!track,
        this.quality.economy && !this.rec);
      if(this.genie.running) this.genie.update(s,this.canvas,
        !!this.w.field.atlas && !this.replay && !this.offline && !this.lost && !this.garage);
      this.rec?.frame(now,finished);
      if(!track && s.armed && !this.observing && !s.paused && !s.capture && !s.dropoutUntil &&
        !this.lost && !this.opticsFailed && !document.hidden && now>=this.nextVision) {
        this.nextVision=now+(display.quality<2 || this.fps<32 ? 480:280);
        const epoch=this.epoch;
        const capture={source:{...(s.fix?.p??s.p)},t:s.t,sequence:s.sequence,yaw:s.yaw};
        this.observing=true;
        void this.view.observe(s,cfg).then(reading=>{
          if(this.aborted || epoch!==this.epoch || this.lost || this.replay || cfg!==p.config) return;
          this.opticalErrors=0;
          this.worker.postMessage({kind:"vision",reading,...capture});
        }).catch(()=>{
          if(this.aborted || epoch!==this.epoch || this.lost) return;
          if(++this.opticalErrors<3) {this.nextVision=performance.now()+1000;return;}
          this.opticalErrors=0;
          this.opticsFailed=true;
          this.notice(this.say("机载画面不可用，保留测距保护","Optics unavailable. Range protection remains active."));
        }).finally(()=>{this.observing=false;});
      }
      if (finished) {
        this.playback = 0;
        if (this.rec) this.film();
      }
      this.audio?.update(s, cfg, this.view.eye, this.w);
      if (this.replay && this.rec) {
        if (this.playback === 0 && this.rec.state === "recording") this.rec.pause();
        if (this.playback > 0 && this.rec.state === "paused") this.rec.resume();
      }
      if (!track && !s.paused && (!this.garage || s.armed)) {
        const auto =
          p.autoshot && s.armed && !s.reason && Math.abs(s.rate)<.45 && s.t >= this.nextShot &&
          (!s.vision || (s.t-s.vision.t<.65 && s.vision.detail>.015 && Math.abs(s.vision.balance)<.75)) && (!this.lastShot || flat(this.lastShot, s.p) > 15);
        if (s.capture && s.capture !== this.capture) {
          // A mission receipt always comes from the optical camera. An
          // explicit album reshoot can instead reproduce the viewer's lens.
          const goal=s.stops[0];
          const separate=!goal?.reshoot || !!goal.viewpoint;
          const frame=separate?this.view.draw(s,cfg,{...lens,quality:display.quality},false,true):undefined;
          this.take(s,true,frame);
          if (separate) this.view.draw(s,cfg,display);
        } else if (!s.capture && (auto || this.shoot)) this.take(s, !this.shoot);
      }
      if (now - hud >= 95) {
        this.sync({ ...this.frame, s });
        hud = now;
      }
    };
    // Some browsers stop window rAF while a headset is presenting.
    // Both clocks drive the same consumer, never an additional pilot.
    this.view.onHeadsetFrame(time=>loop(time,true));
    this.raf = requestAnimationFrame(loop);
  }
  close() {
    if (this.prefs.autosave && !this.full && this.s.armed && !this.replay)
      this.archive("save",this.s,true);
    this.aborted = true;
    this.joystick?.release();
    this.allowExpansion(false);
    this.pending.clear();
    this.recover=undefined;
    this.canvas.removeEventListener("webglcontextlost", this.contextLost);
    this.canvas.removeEventListener("webglcontextrestored", this.contextRestored);
    cancelAnimationFrame(this.raf);
    this.worker.terminate();
    this.genie.stop();
    this.view.dispose();
    this.audio?.close();
    if (this.rec && this.rec.state !== "inactive") this.rec.stop();
    this.persist();
  }
}
