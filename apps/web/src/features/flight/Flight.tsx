import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";
import { Link } from "react-router-dom";
import {
  ArrowUp,
  ArrowLeft,
  BatteryMedium,
  ArrowUpFromLine,
  Gauge,
  MapPin,
  Plus,
  Camera,
  ChevronRight,
  CircleHelp,
  Compass,
  Eye,
  Film,
  Flag,
  Focus,
  Maximize,
  GraduationCap,
  House,
  Images,
  Mic,
  Navigation,
  Pause,
  Plane,
  Play,
  RotateCcw,
  Send,
  Settings2,
  Volume2,
  VolumeX,
  Warehouse,
  X,
} from "lucide-react";
import { useI18n } from "../../i18n/I18nProvider";
import { deflection, mapped } from "./control/controls";
import { profile, Session } from "./session";
import { camera, views, cn, panels, skies, weather } from "./view/camera";
import { listen, sound } from "./view/audio";
import { area, drawRoute, readTrip } from "./control/missions";
import { entries, item, type Entry, type RecordData } from "./library";
import { modes, restore } from "./control/pilot";
import { visionName } from "./view/vision";
import { loadWorld, mapName } from "./world/load";
import { Panels, Photo } from "./Panels";
import { flat, nearPlace, placeName, isVisual, siteNames } from "./world/space";
import type { Frame } from "./control/runtime";
import "./flight.css";

const icons = [Navigation, Compass, Flag, Warehouse, GraduationCap, Images];
const two = (n: number) => String(Math.floor(n)).padStart(2, "0");
const time = (v: number) => two(v / 60) + ":" + two(v % 60);
const actions: Record<string, string[]> = {
  ready: ["Ready", "就绪"],
  launch: ["Lifting off", "起飞"],
  manual: ["Manual control", "手动操控"],
  hold: ["Holding", "悬停"],
  cruise: ["En route", "前往目标"],
  observe: ["Observing", "观察中"],
  return: ["Returning", "返航"],
  landing: ["Landing", "降落"],
  landed: ["Landed", "已降落"],
  crash: ["Impact", "碰撞"],
};
function Caption({message,activity,eta}:{message:string;activity:string;eta:number}) {
  const text=message || activity;
  const [shown,setShown]=useState(text);
  const changing=shown!==text;
  // Let the old line leave first. ETA ticks never restart the transition.
  useEffect(()=>{
    if (!changing) return;
    const delay=shown && !window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 150 : 0;
    const timer=setTimeout(()=>setShown(text),delay);
    return ()=>clearTimeout(timer);
  },[changing,shown,text]);
  return shown ? (
    <span key={shown} className={"dd-caption"+(changing?" leaving":"")}
      data-testid={message && !changing ? "note" : undefined} role="status">
      {shown}{!message && shown===activity && !!eta && " · ≈"+eta+" s"}
    </span>
  ) : null;
}

function ModeBar({r,zh,mode,disabled}:{r:Session;zh:boolean;mode:typeof modes[number];disabled:boolean}){
  const gesture=useRef<{id:number;start:number;index:number;sliding:boolean}>();
  const swallow=useRef(false);
  const end=(e:PointerEvent<HTMLDivElement>)=>{
    const g=gesture.current;
    if(!g || g.id!==e.pointerId)return;
    gesture.current=undefined;
    const bar=e.currentTarget;
    bar.removeAttribute("data-sliding");
    bar.style.removeProperty("--pull");
    if(g.sliding && e.type==="pointerup"){
      swallow.current=true;
      if(!disabled && modes[g.index]!==mode)r.switch(modes[g.index]);
    }
  };
  return <div className="dd-modes" role="group" data-mode={mode} aria-label={zh?"驾驶模式":"Pilot mode"}
    onPointerDown={e=>{
      if(disabled || e.button || !e.isPrimary)return;
      swallow.current=false;
      gesture.current={id:e.pointerId,start:e.clientX,index:modes.indexOf(mode),sliding:false};
    }}
    onPointerMove={e=>{
      const g=gesture.current,bar=e.currentTarget;
      if(!g || g.id!==e.pointerId || !e.buttons || (!g.sliding && Math.abs(e.clientX-g.start)<6))return;
      if(!g.sliding){bar.setPointerCapture(e.pointerId);g.sliding=true;bar.dataset.sliding="";}
      const first=bar.children[0].getBoundingClientRect(),last=bar.children[2].getBoundingClientRect();
      const step=(last.left-first.left)/2;
      if(!step)return;
      const at=Math.max(0,Math.min(2,(e.clientX-first.left-first.width/2)/step));
      g.index=Math.round(at);
      bar.style.setProperty("--pull",at*step+"px");
    }}
    onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end}
    onPointerLeave={e=>{if(!gesture.current?.sliding)gesture.current=undefined;else if(!e.buttons)end(e);}}>
    {modes.map((m,i)=><button key={m} data-mode={m} aria-keyshortcuts={String(i+1)}
      aria-pressed={mode===m} disabled={disabled}
      onClick={e=>{if(!swallow.current || e.detail===0)r.switch(m);swallow.current=false;}}>
      <kbd aria-hidden="true">{i+1}</kbd>
      {(zh?["手动","辅助","自主"]:["Manual","Assisted","Auto"])[i]}
    </button>)}
  </div>;
}

function Joystick({session:r,zh}:{session:Session;zh:boolean}) {
  const stick=useRef<HTMLDivElement>(null);
  const drag=useRef<{id:number; x:number; y:number; radius:number; active:boolean}>();
  const release=useCallback(()=>{
    const el=stick.current, pointer=drag.current;
    drag.current=undefined;
    if (r.joystick?.release===release) r.joystick=undefined;
    if (!el || !pointer) return;
    delete el.dataset.dragging;
    el.style.removeProperty("--dx");
    el.style.removeProperty("--dy");
    if (el.hasPointerCapture(pointer.id)) el.releasePointerCapture(pointer.id);
  },[r]);
  useEffect(()=>release,[release]);
  const end=(e:PointerEvent)=>{if (e.pointerId===drag.current?.id) release();};
  const start=(e:PointerEvent<HTMLDivElement>)=>{
    if (!e.isPrimary || e.button!==0 || drag.current) return;
    e.preventDefault();
    const el=e.currentTarget;
    el.focus({preventScroll:true});
    el.setPointerCapture(e.pointerId);
    const bounds=el.getBoundingClientRect();
    drag.current={id:e.pointerId,x:e.clientX,y:e.clientY,radius:bounds.width*.305,active:false};
  };
  const move=(e:PointerEvent<HTMLDivElement>)=>{
    const pointer=drag.current;
    if (!pointer || pointer.id!==e.pointerId) return;
    if (!(e.buttons&1) || r.disconnected || r.latencyMs>350 || r.s.paused ||
        r.s.crash || r.s.returning || r.s.phase==="landing") return release();
    const {x,y,radius}=pointer;
    const axes=deflection(e.clientX-x,e.clientY-y,radius);
    if (!pointer.active) {
      if (!axes[0] && !axes[1]) return;
      if (r.s.mode==="auto") r.switch("assist");
      if (!r.s.armed) r.send({kind:"launch"});
      pointer.active=true;
      e.currentTarget.dataset.dragging="true";
    }
    r.joystick={axes,release};
    e.currentTarget.style.setProperty("--dx",axes[0]*radius+"px");
    e.currentTarget.style.setProperty("--dy",-axes[1]*radius+"px");
  };
  const label=zh?"拖动起飞和移动，松开回中 · 自主时切至辅助":"Drag to lift off and steer · release to center · takes over in Assisted mode";
  return (
    <div className="dd-stick" role="group" aria-label={label} title={label} tabIndex={-1}
      ref={stick} onPointerDown={start} onPointerMove={move} onPointerUp={end}
      onPointerCancel={end} onLostPointerCapture={end} onBlur={release}>
      <svg viewBox="0 0 120 120" fill="none" stroke="currentColor" strokeLinecap="round" aria-hidden="true">
        <circle cx="60" cy="60" r="44" pathLength="48" strokeDasharray=".12 1.88" strokeWidth="2" opacity=".55"/>
        {[0,90,180,270].map(deg=><path key={deg} d="m55 14 5-5 5 5" transform={"rotate("+deg+" 60 60)"}
          strokeWidth="2.3" strokeLinejoin="round"/>)}
      </svg>
      <i aria-hidden="true"/>
    </div>
  );
}

export function Flight() {
  const { interfaceLocale } = useI18n();
  const [prefs] = useState(() => profile(interfaceLocale === "zh-CN"));
  const [source, setSource] = useState<{ map: string; kit: string; save?: RecordData }>({
    map: prefs.map,
    kit: prefs.config.kit,
  });
  const [r, session] = useState<Session>();
  const [frame, sync] = useState<Frame>();
  const [files, store] = useState<Entry[]>([]);
  const resume = files.find(e=>e.kind==="save" && e.airborne !== false && mapName(e.map));
  const [stroke,setStroke] = useState<number[][]>([]);
  const trail = useRef<number[][]>([]);
  const [panel, open] = useState(0);
  const [quick, options] = useState(false);
  const [error, fail] = useState("");
  const [text, setText] = useState("");
  const [message, tell] = useState("");
  const [hud, show] = useState(0);
  const [mic, setMic] = useState(false);
  const [selected, select] = useState(false);
  const [box, setBox] = useState<number[]>();
  const [confirm, ask] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const imported=useRef<string>();
  const local=useRef<Session["local"]>({});
  const command = useRef<HTMLInputElement>(null);
  const speech = useRef<ReturnType<typeof listen>>();
  const down = useRef<number[]>();
  const c = prefs.config,
    l = prefs.lens,
    zh = c.zh;
  const t = (a: string, b: string) => (zh ? a : b);
  const names = zh ? cn : panels;
  const map = mapName(source.map)!;
  const s = frame?.s;
  const arrival=r?.w.field.atlas?.design.next;
  const mapLabel=arrival && s && s.p.y>=192?arrival.title:r?.mapLabel(source.map) || prefs.labels[source.map] || map[zh ? 2 : 1];
  const replay = r?.replay;
  const ready = r && s && frame && !error;
  const pick = selected && r?.pin ? nearPlace(r.w.places,r.pin) : undefined;
  const photoCount = r?.summary ? files.filter(e=>e.kind==="photo" && r.sameFlight(e.session)).length : 0;
  const reviewCount = r?.summary?.reviews ?? 0;
  const best = r?.summary ? files.filter(e=>e.kind==="photo" && e.session===r.summary?.session)
    .sort((a,b)=>{
      const rank=(e:Entry)=>(e.quality??0)+(e.subject?.label==="facade" && e.subject.confidence>=.65 && s?.tracking?(s.seek?110:24):0);
      return rank(b)-rank(a);
    })[0] : undefined;
  const switchSource = useCallback((map:string,kit:string,save?:RecordData)=>{
    session(undefined);
    sync(undefined);
    open(0);
    select(false);
    fail("");
    setStroke([]);
    setSource({map,kit,save});
  },[]);
  useEffect(() => {
    // Changing language must not restart the renderer or the flight worker.
    const t=(a:string,b:string)=>prefs.config.zh?a:b;
    const abort = new AbortController(),
      signal = abort.signal;
    const el = canvas.current!;
    let runtime: Session | undefined;
    const update = () => {
      void entries()
        .then((items) => {
          if (!signal.aborted) store(items);
        })
        .catch(() => tell("Storage unavailable"));
    };
    update();
    void (async () => {
      const data = await loadWorld(source.map, signal);
      const view = await camera(el, data, source.kit, signal);
      if (signal.aborted) {
        view.dispose();
        return;
      }
      prefs.map = source.map;
      const climate=prefs.climates[source.map];
      prefs.config = { ...prefs.config, ...climate, art:climate?.art, regions:climate?.regions??[], shirts:prefs.outfits[source.map]??{}, ...source.save?.config, kit: source.kit };
      if(view.surfaces){
        await view.surfaces.prime(source.save?.state?.p??data.world.home,
          Array.isArray(prefs.config.regions)?prefs.config.regions:[],prefs.tiles[source.map]??[]);
        if(signal.aborted){view.dispose();return;}
      }
      if (source.save) prefs.lens = { ...prefs.lens, ...source.save.lens };
      try {
        const initial=restore(data.world.home,source.save?.state);
        await view.prepare(initial,prefs.config,prefs.lens);
        if(signal.aborted){view.dispose();return;}
        runtime = new Session(el, data, view, prefs, sync, tell, update, source.save, initial);
      } catch (error) {
        view.dispose();
        throw error;
      }
      if(view.surfaces?.missing()) tell(t("本机缺少部分神经素材，暂用同尺寸轮廓","Some local surfaces are missing. Using their original bounds."));
      else if(view.simplified) tell(t("机型外观资源不可用，暂用简化外观","Aircraft mesh unavailable. Using a simplified model."));
      runtime.local=local.current;
      runtime.local.expand=prefs.expanding?.includes(source.map)?source.map:undefined;
      runtime.changeWorld=(id,raw)=>{
        if(signal.aborted || !runtime || runtime.s.armed || runtime.rec || runtime.replay) return;
        imported.current=raw;
        switchSource(id,prefs.config.kit);
      };
      if(imported.current) {
        runtime.importTour=readTrip(imported.current,data.world);
        imported.current=undefined;
        if(runtime.importTour) open(2);
        else tell(t("航线与场景不匹配","Route does not fit this scene"));
      }
      runtime.design=()=>{options(false);open(1);};
      runtime.teach=()=>{options(false);open(4);};
      session(runtime);
    })().catch((e) => {
      if (signal.aborted) return;
      const reason=String(e);
      fail(/webgl|context|shader|gpu/i.test(reason) ? t("图形设备初始化失败，请尝试低画质","Graphics unavailable. Try low graphics.")
        : /worker|module/i.test(reason) ? t("飞行线程未启动，请重试","Flight worker did not start. Retry.")
        : /launch site/i.test(reason) ? t("找不到空旷起飞点，请切换地图","No clear launch site. Switch maps.")
        : t("地图或机型资源加载失败，请重试或切换地图","Could not load the map or aircraft. Retry or switch maps."));
    });
    return () => {
      abort.abort();
      runtime?.close();
      speech.current?.abort();
    };
  }, [source, prefs, switchSource]);
  useEffect(() => {
    if (r) r.album=files;
  },[files,r]);
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => tell(""), 3400);
    return () => clearTimeout(timer);
  }, [message]);
  useEffect(() => {
    if (!r) return;
    r.garage = panel === 3 && !r.s.armed && !r.replay;
    const pause = () => {
      r.clear();
      down.current = undefined;
      r.drawn=[];
      setStroke([]);
      setBox(undefined);
      if (r.replay) r.playback = 0;
      else if (!r.s.paused) r.send({ kind: "pause", value: true });
    };
    const hidden = () => {
      if (document.hidden) pause();
    };
    const key = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.code === "Escape") {
        open(0);
        options(false);
        select(false);
        r.drawn=[];
        setStroke([]);
        show(0);
        ask(false);
        (document.activeElement as HTMLElement)?.blur();
        return;
      }
      if (e.target instanceof HTMLElement && e.target.matches("input,textarea,select,[contenteditable]")) return;
      if (e.code === "Space" && e.target instanceof HTMLButtonElement && e.target.matches(":focus-visible"))
        return;
      if (e.code === "Space") e.preventDefault();
      if (e.isComposing) return;
      if (e.repeat) return;
      if (e.code === "KeyH") show((v) => (v + 1) % 3);
      if (e.code === "KeyV") r.camera({ view: (r.prefs.lens.view + 1) % views.length, shot: 0 });
      if (e.code === "KeyP" && !r.replay && !r.garage && !r.s.paused) r.shoot = true;
      if (e.code === "Space") {
        if (r.replay) r.playback = r.playback ? 0 : 1;
        else r.send({ kind: "pause", value: !r.s.paused });
      }
      if (r.replay || r.s.paused || r.s.crash || r.garage) return;
      if (e.code === "KeyT" && !r.s.armed) r.send({ kind: "launch" });
      if (e.code === "KeyR") r.send({ kind: "home" });
      if (/^Digit[123]$/.test(e.code)) r.switch(modes[Number(e.code[5]) - 1]);
      const axis = mapped(r.controls, e.code);
      if (axis) r.keys.add(axis);
    };
    const up = (e: KeyboardEvent) => r.keys.delete(mapped(r.controls, e.code));
    window.addEventListener("keydown", key);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", pause);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", pause);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [r, panel]);
  const load = (map: string, kit: string, save?: RecordData) => {
    if (!r?.s.armed && !r?.replay) switchSource(map,kit,save);
  };
  const toggle = (i: number) => {
    options(false);
    open((v) => (v === i ? 0 : i));
  };
  const micClick = () => {
    if (!r) return;
    if (mic) {
      speech.current?.abort();
      setMic(false);
      return;
    }
    setMic(true);
    speech.current = listen(
      zh,
      (words) => {
        setMic(false);
        setText(words);
        r.order(words);
      },
      () => {
        setMic(false);
        tell(t("本机语音识别不可用，请打字。不发送录音。", "Local speech unavailable. Type a command instead."));
      },
    );
  };
  const pointer = (e: PointerEvent<HTMLCanvasElement>) => {
    if (
      r &&
      (e.type === "pointercancel" ||
        (e.type === "pointerup" && (r.replay || r.garage || s?.paused || l.view === 8)))
    ) {
      r.mouse = [0, 0];
      r.drawn=[];
      setStroke([]);
      down.current = undefined;
      setBox(undefined);
      return;
    }
    if (!r || replay || r.garage || s?.paused || l.view === 8) return;
    const a = down.current;
    if (e.type === "pointerdown") {
      if (quick) {
        options(false);
        return;
      }
      const drawing = (e.ctrlKey || e.metaKey) && e.button===0;
      down.current = [e.clientX, e.clientY, e.button, drawing ? 2 : Number(e.shiftKey)];
      trail.current = [[e.clientX,e.clientY]];
      select(false);
      r.drawn=[];
      setStroke([]);
      e.currentTarget.setPointerCapture(e.pointerId);
    } else if (a) {
      const dx = e.clientX - a[0],
        dy = e.clientY - a[1];
      if (e.type === "pointermove") {
        if (a[2] === 2) r.mouse = [dx / 120, -dy / 120];
        else if (a[3]===2) {
          const [x,y] = trail.current.at(-1)!;
          if (trail.current.length<31 && Math.hypot(e.clientX-x,e.clientY-y)>24) {
            trail.current.push([e.clientX,e.clientY]);
            setStroke([...trail.current]);
          }
        }
        else if (a[3]) setBox([Math.min(a[0], e.clientX), Math.min(a[1], e.clientY), Math.abs(dx), Math.abs(dy)]);
        return;
      }
      r.mouse = [0, 0];
      down.current = undefined;
      setBox(undefined);
      if (a[2] !== 0 || e.type !== "pointerup") return;
      const rect = e.currentTarget.getBoundingClientRect();
      const hit = (x: number, y: number) =>
        r.view.pointOnScreen((x - rect.left) / rect.width, (y - rect.top) / rect.height);
      if (a[3]===2) {
        const samples = [...trail.current,[e.clientX,e.clientY]];
        const points = samples.map(([x,y])=>hit(x,y));
        r.drawn=points.every(q=>!!q) ? drawRoute(r.w,r.s.p,points.map(q=>q!)) : [];
        if (r.drawn.length<2) {
          r.drawn=[];
          setStroke([]);
          tell(t("请在可飞区域画一条更长的路线","Draw a longer path inside the flight area"));
        } else setStroke(samples);
        return;
      }
      const actor=a[3]?undefined:r.view.pickActor((a[0]-rect.left)/rect.width,(a[1]-rect.top)/rect.height);
      r.pickedActor=actor?.index;
      const from = actor?.point??hit(a[0], a[1]),
        to = a[3] ? hit(e.clientX, e.clientY) : undefined;
      if (!from || (a[3] && !to)) {
        tell(t("请点击地面或建筑", "Select terrain or a building"));
        return;
      }
      if (to) {
        r.drawn = area(r.w,from,to);
        if (!r.drawn.length) tell(t("区域超出边界","Outside flight area"));
      } else {
        r.pin = from;
        select(true);
      }
    }
  };
  const restart = () => {
    if (!r) return;
    if (s?.armed && !confirm) {
      ask(true);
      return;
    }
    ask(false);
    const last = r.lastCommand;
    r.send({ kind: "reset" });
    if (last) r.send(structuredClone(last));
  };
  const hide = hud === 2 && !s?.paused && !s?.crash;
  return (
    <div className={"dd-flight hud-" + (s?.paused || s?.crash ? 0 : hud)} data-map={source.map}>
      <canvas
        className="dd-world" data-ready={!!ready}
        key={source.map + source.kit}
        ref={canvas}
        aria-label={mapLabel}
        onContextMenu={(e) => e.preventDefault()}
        onPointerDown={pointer}
        onPointerUp={pointer}
        onPointerMove={pointer}
        onPointerCancel={pointer}
        style={{ filter: "brightness(" + l.exposure + ")" }}
      />
      {r && r.genie.state!=="off" && <section className="dd-genie" aria-label="Genie 4">
        <header>Genie 4 · {r.genie.state==="opening"?t("正在连接","Connecting"):
          r.genie.state==="interrupted"?t("预览中断 · 最后一帧","Interrupted · last frame"):
          r.genie.delayed?t("画面延迟 · 不用于导航","Delayed · not for navigation"):
          r.genie.state==="live"?t("实时参考 · 不用于导航","Live reference · not for navigation"):
          r.genie.state==="ended"?t("预览结束","Preview ended"):t("连接中断","Unavailable")}
          <button aria-label={t("关闭参考画面","Close reference")} onClick={()=>r.genie.stop()}><X/></button>
        </header>
        <canvas width={640} height={360} hidden={r.genie.state==="error" || r.genie.state==="opening"}
          ref={el=>{r.genie.screen=el;}}/>
        {r.genie.state==="interrupted" && <small>{t("请在 Google 核对本次用量。不会自动重试。","Check this session’s usage in Google AI Studio. No automatic retry.")}</small>}
        {r.genie.state==="error"?<small>{t("请检查本机 Genie 服务、Google 权限和计费状态。不会自动重试。","Check the local Genie helper, Google access and billing. No automatic retry.")}</small>:
          r.genie.state!=="opening" && <button onClick={()=>{
            const palette=r.genie.palette();
            if(!palette || replay){tell(t("暂时无法提取配色","No palette available"));return;}
            r.config({art:{...c.art,...palette}});
            r.genie.stop();
          }}>{t("将画面配色用于本地世界","Apply scene colors locally")}</button>}
      </section>}
      {!!stroke.length && <svg aria-hidden="true" className="dd-stroke">
        <polyline fill="none" stroke="#9ff5cf" strokeWidth="3" points={stroke.map(q=>q.join(",")).join(" ")}/>
      </svg>}
      {box && <div className="dd-box" style={{ left: box[0], top: box[1], width: box[2], height: box[3] }} />}
      {!ready && (
        <section className="dd-loading">
          <div>
            <Plane />
            <h1>DroneDream</h1>
            <p>
              {error || t("正在加载场景和飞行模型", "Loading terrain and aircraft")} · {mapLabel}
            </p>
            {!error ? (
              <progress />
            ) : (
              <>
                <button onClick={() => load(source.map, source.kit)}>{t("重试", "Retry")}</button>
                <button onClick={()=>{
                  prefs.lens = {...prefs.lens,quality:0,adaptive:false,fps:30,view:0,shot:0};
                  load(source.map,"depth");
                }}>{t("低画质恢复","Low graphics recovery")}</button>
                {!navigator.onLine && <p>{t("已离线，未缓存的地图需联网加载。","Reconnect for uncached assets.")}</p>}
                <button onClick={() => load("kumpula-campus", "depth")}>Kumpula</button>
                <button onClick={()=>load("dream.forest.natural.42.1","depth")}>{t("本地林湖场景","Local forest")}</button>
              </>
            )}
            <Link viewTransition to="/autonomy">{t("返回", "Back")}</Link>
          </div>
        </section>
      )}
      {ready && !hide && (
        <>
          <div className="dd-shade" />
          {l.guides && <div className="dd-thirds" />}
          <div className="dd-header">
            <div className="dd-brand">
              <Link viewTransition to="/autonomy" aria-label={t("返回工程模式", "Engineering mode")}>
                <ArrowLeft />
              </Link>
              <div className="dd-place">
                <MapPin />
                <span>{mapLabel}</span>
                <i />
                {time((!s.armed && !s.t ? c.hour : s.day) * 60)}
                <i />
                {zh ? skies[weather.indexOf((replay?.config ?? c).weather)] : (replay?.config ?? c).weather}
              </div>
              {replay && <b>{t("历史回放", "REPLAY")}</b>}
            </div>
            {!replay && (
              <ModeBar r={r} mode={s.mode} zh={zh} disabled={!!(s.crash || s.paused)} />
            )}
            <div className="dd-tools">
              <button
                aria-label={t("声音", "Sound")}
                onClick={() => {
                  if (r.audio) {
                    r.audio.close();
                    r.audio = undefined;
                  } else r.audio = sound();
                }}
              >
                {r.audio ? <Volume2 /> : <VolumeX />}
              </button>
              <button aria-label={names[8]} onClick={() => toggle(8)}>
                <CircleHelp />
              </button>
              <button
                aria-label={t("全屏", "Fullscreen")}
                onClick={() =>
                  void (
                    document.fullscreenElement
                      ? document.exitFullscreen()
                      : document.documentElement.requestFullscreen()
                  ).catch(() => tell(t("全屏不可用", "Fullscreen unavailable")))
                }
              >
                <Maximize />
              </button>
              <button aria-label={names[6]} onClick={() => toggle(6)}>
                <Settings2 />
              </button>
              {!replay && (
                <button
                  data-control="pause"
                  aria-label={t("暂停或继续", "Pause or resume")}
                  disabled={s.crash}
                  onClick={() => r.send({ kind: "pause", value: !s.paused })}
                >
                  {s.paused ? <Play /> : <Pause />}
                </button>
              )}
            </div>
          </div>
          <nav className="dd-dock">
            {icons.map((Icon, i) => (
              <button
                key={i}
                title={names[i]}
                aria-label={names[i]}
                aria-pressed={panel === i}
                onClick={() => toggle(i)}
              >
                <Icon />
                <span>{names[i]}</span>
              </button>
            ))}
          </nav>
          {<Panels key={r.idea?.concept.spec.seed} panel={panel} r={r} entries={files} load={load} close={() => {r.idea=undefined;open(0);}} />}
          <div className="dd-center">
            {r.disconnected && <button onClick={()=>r.reconnect()}>{t("从暂停位置恢复","Restore paused flight")}</button>}
            {!r.disconnected && ((s.paused && !replay) || s.crash) && (
              <strong>{s.crash ? t("发生碰撞", "Impact") : t("已暂停", "Paused")}</strong>
            )}
            {!panel && !quick && !selected && !r.drawn.length && !replay && !s.armed && !s.paused && !s.crash &&
              prefs.welcome && !prefs.sorties && !s.result && (
              <div className="dd-card dd-welcome">
                <div className="dd-row">
                  <button className="dd-primary" onClick={()=>{
                    prefs.welcome=false; r.persist();
                  }}>{t("自由飞行","Free flight")}</button>
                  <button onClick={()=>{
                    prefs.welcome=false;
                    r.persist();
                    if(!text && r.w.field.atlas && r.w.places.some(q=>siteNames(q.name)?.[1]==="Clock tower"))
                      setText(t("不用GPS，寻找钟楼，换个角度确认后返航","Find the clock tower without GPS, check another angle and return"));
                    command.current?.focus();
                    tell(t("输入或修改任务，发送后起飞","Edit the mission and send to take off."));
                  }}>{t("智能任务","Smart mission")}</button>
                  {resume && <button onClick={async()=>{
                    if (!resume) return;
                    const data = await item(resume.key).catch(()=>undefined);
                    if (data?.state) load(resume.map,resume.config.kit,data);
                    else tell(t("存档不可用","Save unavailable"));
                  }}>{t("继续上次","Continue")}</button>}
                  <button aria-label={t("关闭","Close")} onClick={()=>{prefs.welcome=false;r.persist();}}><X/></button>
                </div>
              </div>
            )}
            {r.flash>0 && performance.now()-r.flash<720 && !panel && !replay &&
              <span className="dd-shutter" key={r.flash}><Camera/>{t("已拍摄","Captured")}</span>}
            {r.summary && !panel && !quick && !replay && !s.armed && !selected && !r.drawn.length && (
              <div className="dd-card">
                <div className="dd-row">
                  <strong>{r.summary.label}</strong>
                  <span>{r.summary.score}/100</span>
                  <button aria-label={t("关闭","Close")} onClick={()=>{r.summary=undefined;}}><X/></button>
                </div>
                {s.seek && !s.target && s.failed && <small>{t("探索中断，请在回放中检查航迹","Survey interrupted. Review the flight path.")}</small>}
                {s.target && <small>{isVisual(s.target)?s.target.slice(7):zh?siteNames(s.target)?.[0]:s.target} · {s.found?
                  t("已从两个机位确认","Confirmed from two positions"):
                  s.sightings?t("识别到候选，未能从第二个机位确认","Candidate seen, second view unconfirmed"):
                  t("本次搜索未能识别目标","No matching sighting on this flight")}</small>}
                {s.seek && !s.target && <small>{s.found?t("已拍到疑似建筑立面","Photographed a possible facade"):
                  t("探索结束，尚无清晰建筑证据","Survey ended without clear building evidence")}</small>}
                {best && <div className="dd-best"><Photo e={best}/></div>}
                <small>{time(Math.round(s.flight))} · {s.length.toFixed()} m · {Math.max(0,s.lastEnergy-s.energy).toFixed(1)}% ·
                  {" "}{photoCount} {s.target?t("张搜索照片",photoCount===1?"search photo":"search photos"):
                    t("张照片",photoCount===1?"photo":"photos")}</small>
                <small>{reviewCount} {t("次有效重观",reviewCount===1?"accepted second look":"accepted second looks")}
                  {r.summary.error!==undefined && " · "+t("落点误差 ","Touchdown error ")+r.summary.error.toFixed(2)+" m"}</small>
                <div className="dd-row">
                  <button disabled={!r.summary.saved || !files.some(e=>e.key===r.summary?.key)}
                    onClick={()=>{if(r.summary) void r.play(r.summary.key);}}>{t("三维回放","Replay")}</button>
                  <button onClick={()=>toggle(5)}>{t("查看与导出","Gallery & export")}</button>
                  {r.lastCommand && <button onClick={restart}>{t("再飞一次","Fly again")}</button>}
                </div>
              </div>
            )}
            {r.drawn.length>0 && !replay && !s.paused && <div className="dd-row">
              <span>{r.drawn.length} {t("个航点","stops")}</span>
              <button onClick={()=>{
                r.send({kind:"go",stops:r.drawn,home:true}); r.drawn=[];setStroke([]);
              }}>{t("沿线飞行并返航","Fly & return")}</button>
              {!s.armed && <button disabled={r.drawn.length<2} onClick={()=>{
                r.race(r.drawn);r.drawn=[];setStroke([]);
              }}>{t("开始竞速","Race")}</button>}
              <button onClick={()=>{r.drawn=[];setStroke([]);}}>{t("取消","Cancel")}</button>
            </div>}
            {!replay && !panel && !message && s.race && (s.armed || s.result==="complete") &&
              <span>{t("赛门","Gates")} {s.race.next}/{s.race.gates.length} · {(s.race.time??s.flight).toFixed(1)} s
                {s.race.time && s.armed?t(" · R 返航保存"," · R to return & save"):""}</span>}
            {!replay && s.subject!==undefined && s.mode==="assist" && prefs.config.assist==="focus" &&
              <button onClick={()=>r.send({kind:"focus"})}>{s.lock?t("目标跟踪中","Tracking"):t("目标遮挡，等待重现","Occluded · waiting")} ×</button>}
            {message && <span role="status">{message}</span>}
            {selected && !s.paused && !s.crash && !replay && (
              <div>
                {pick && <small>{t("地图标注","Map label")} · {placeName(pick,zh)}</small>}
                <button onClick={()=>{if(r.order("寻找最佳机位"))select(false);}}>{t("最佳机位拍照","Best shot")}</button>
                {[t("飞到这里", "Go here"), t("环绕这里", "Orbit here"), t("这栋楼的背面", "Behind here")].map(
                  (a) => (
                    <button
                      key={a}
                      onClick={() => {
                        r.order(a);
                        select(false);
                      }}
                    >
                      {a}
                    </button>
                  ),
                )}
                <button onClick={()=>{
                  r.send({kind:"focus",point:r.pin,actor:r.pickedActor});
                  r.config({assist:"focus"});
                  r.switch("assist");
                  select(false);
                }}>{t("辅助锁定","Lock subject")}</button>
                <button aria-label={t("关闭","Close")} onClick={() => select(false)}>
                  <X />
                </button>
              </div>
            )}
          </div>
          <div
            className="dd-status"
            data-testid="phase"
            data-timing={r.timing}
            data-phase={s.phase}
            data-result={replay ? "" : s.result}
            data-shots={s.photos}
            data-flight={s.flight}
            data-gaps={s.clockGaps}
            data-quality={s.lastQuality}
            data-advice={s.recommendations}
            data-vision={s.visionUpdates}
            data-fusion={s.visualControl}
            data-alignments={s.alignments}
            data-risk={s.riskSamples}
            data-slowdowns={s.riskAdjustments}
            data-pace={s.languageAdjustments}
            data-blind={s.blind}
            data-target={s.target}
            data-sightings={s.sightings}
            data-confirmed={s.found}
            data-matches={s.corrections}
            data-revisits={s.revisits}
            data-area={s.mapped}
            data-drift={s.fix && Math.hypot(s.fix.p.x-s.p.x,s.fix.p.y-s.p.y).toFixed(3)}
            data-limited={s.limited}
            data-pose={[s.p.x, s.p.y, s.p.z].join(",")}
          >
            <div className="dd-stats">
              <span title={t("电量","Battery")}><BatteryMedium />{s.energy.toFixed()}%</span>
              <span title={t("高度","Altitude")}><ArrowUpFromLine />{s.p.z.toFixed(1)} m</span>
              <span title={t("速度","Speed")}><Gauge />{s.speed.toFixed(1)} m/s</span>
              <span title={t("距起点","Distance from launch")}><House />{flat(s.p,s.origin).toFixed()} m</span>
            </div>
            {l.view === 7 && (
              <small>
                {t("模拟深度", "Depth")} {s.range.length? Math.min(...s.range).toFixed(1)+" m":"—"} · {t("能见度", "Visibility")}{" "}
                {s.sight.toFixed()} m
                {!replay && s.vision && <> · {t("画面推测","Appearance")} {visionName(s.vision,zh)}</>}
                {!replay && s.fix && <> · {s.blind?t("无 GPS · 估计误差","GPS-free · estimated error"):t("定位估计","Pose estimate")} ±{s.fix.error.toFixed(2)} m</>}
                {!replay && s.fix?.matches && <> · {t("测距匹配","Matched rays")} {s.fix.matches}</>}
                {!replay && s.mode==="auto" && s.caution>.32 && <> · {t("前方风险","Approach risk")} {Math.round(s.caution*100)}%</>}
                {!replay && s.policy && <> · {t("航向建议","Yaw advice")} {(s.policy.turn*180/Math.PI).toFixed()}° · {Math.round(s.policy.throttle*100)}%</>}
                {!replay && <br/>}
                {!replay && (s.reason==="traffic"?t("避让移动物体","Yielding to moving traffic"):
                  s.reason==="clearance"?t("前方净空不足，正在制动","Braking for clearance"):
                  s.reason==="range"?t("测距中断，等待恢复","Waiting for fresh range data"):
                  s.returning?t("正在返航","Flying home"):s.stops[0]?.review?t("正在换位重观","Rechecking from another angle"):
                  s.survey?t("测绘未知边界","Mapping the frontier"):s.stops[0]?.name??s.message)}
                {Number.isFinite(s.learned) && !replay && <> · {t("模型建议","Model")} {s.learned.toFixed(1)} m/s</>}
              </small>
            )}
          </div>
          <div className="dd-command">
            {r.latencyMs>500 && !s.crash ? <span>{t("等待飞行数据，已暂停输入","Waiting for telemetry · controls suspended")}</span> : s.reason ? (
              <span>{s.reason === "range" ? t("等待连续测距，正在保持位置","Holding for fresh depth samples") : s.reason === "traffic" ? t("避让动态物体", "Yielding") : s.mode==="assist" && s.speed<.18 ? t("前方受阻，侧移或后退","Blocked · strafe or reverse") : t("净空制动", "Braking")}</span>
            ) : !replay && s.mode==="manual" && s.armed && !s.paused && !s.dropoutUntil &&
                s.t-s.scan>=0 && s.t-s.scan<.14 && s.caution>=.65 ? (
              <span role="status">{t("前方碰撞风险 · 减速或转向","Obstacle ahead · slow down or turn")}</span>
            ) : (
              <Caption
                message={replay || s.t - (s.events.at(-1)?.t ?? 0) < 3.4 ? s.message : ""}
                activity={s.armed && s.mode === "auto" && s.phase !== "hold" && !replay
                  ? [actions[s.phase]?.[zh ? 1 : 0], s.stops[0]?.name].filter(Boolean).join(" ") : ""}
                eta={r.eta}
              />
            )}
            {replay ? (
              <div className="dd-replay">
                <button
                  aria-label={r.playback?t("暂停回放","Pause replay"):t("播放","Play")}
                  onClick={() => {
                    if (r.cursor >= replay.track!.at(-1)!.t - replay.track![0].t) r.cursor = 0;
                    r.playback = r.playback ? 0 : 1;
                  }}
                >
                  {r.playback ? <Pause /> : <Play />}
                </button>
                <input
                  aria-label={t("回放进度","Timeline")} disabled={!!r.rec}
                  type="range"
                  min={0}
                  max={replay.track!.at(-1)!.t - replay.track![0].t}
                  step={0.01}
                  value={r.cursor}
                  onChange={(e) => {
                    r.seek(+e.target.value);
                  }}
                />
                {[0.25, 1, 3].map((k) => (
                  <button
                    key={k} disabled={r.cutting}
                    onClick={() => {
                      r.playback = k;
                    }}
                  >
                    {k}×
                  </button>
                ))}
                <select
                  aria-label={t("精彩片段","Highlights")} disabled={!!r.rec}
                  value=""
                  onChange={(e) => {
                    r.seek(+e.target.value - replay.track![0].t);
                  }}
                >
                  <option value="">{t("精彩片段", "Highlights")}</option>
                  {replay.events?.map((a, i) => (
                    <option key={i} value={a.t}>
                      {a.label}
                    </option>
                  ))}
                </select>
                <button onClick={()=>toggle(7)}>{t("剪辑","Edit")}</button>
                <button aria-label={t("退出回放","Exit replay")} onClick={() => r.end()}>
                  <X />
                </button>
              </div>
            ) : (
              <>
                {quick && !s.armed && !s.paused && !s.crash && (
                  <div className="dd-start">
                    {resume && <button onClick={async()=>{
                      const data = await item(resume.key).catch(()=>undefined);
                      if(data?.state) {options(false);load(resume.map,resume.config.kit,data);}
                      else tell(t("存档不可用","Save unavailable"));
                    }}>{t("续飞","Continue")}</button>}
                    <button
                      className="dd-primary"
                      data-control="launch"
                      onClick={() => {
                        options(false);
                        r.send({ kind: "launch" });
                        open(0);
                      }}
                    >
                      <ArrowUp />
                      {t("起飞", "Take off")}
                    </button>
                    <button
                      onClick={() => {
                        r.order("tour");
                        options(false);
                        open(0);
                      }}
                    >
                      {t("带我逛逛", "Take me around")}
                      <ChevronRight />
                    </button>
                  </div>
                )}
                {quick && s.armed && !s.paused && (
                  <div className="dd-start">
                    <button
                      onClick={() => {
                        r.send({ kind: "hold" });
                        options(false);
                      }}
                    >
                      {t("悬停", "Hold")}
                    </button>
                    <button
                      onClick={() => {
                        r.send({ kind: "land" });
                        options(false);
                      }}
                    >
                      {t("降落", "Land")}
                    </button>
                    <button
                      data-control="return"
                      onClick={() => {
                        r.send({ kind: "home" });
                        options(false);
                      }}
                    >
                      <House />
                      {t("返航", "Return")}
                    </button>
                  </div>
                )}
                {(s.crash || s.paused || (quick && s.result)) && (
                  <div className="dd-start">
                    {s.paused && !s.crash && (
                      <button className="dd-primary" onClick={() => r.send({ kind: "pause", value: false })}>
                        <Play />
                        {t("继续", "Resume")}
                      </button>
                    )}
                    {r.canRewind && !r.rec && <button onClick={()=>r.rewind(10)}>{t("回退 10 秒","Rewind 10 s")}</button>}
                    <button onClick={restart}>
                      <RotateCcw />
                      {confirm ? t("确定重开", "Confirm restart") : t("重开", "Restart")}
                    </button>
                    {s.crash && <button onClick={() => r.send({ kind: "repair" })}>{t("重生", "Respawn")}</button>}
                    <button onClick={() => toggle(5)}>{names[5]}</button>
                  </div>
                )}
                {!s.paused && !s.crash && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (text.trim()) {
                        open(0);
                        if (!r.order(text)) return;
                        setText("");
                        options(false);
                        (document.activeElement as HTMLElement)?.blur();
                      }
                    }}
                  >
                    <button
                      type="button"
                      aria-expanded={quick}
                      aria-label={t("飞行操作", "Flight actions")}
                      onClick={() => {
                        options(!quick);
                        open(0);
                      }}
                    >
                      {quick ? <X /> : <Plus />}
                    </button>
                    <button type="button" aria-label={t("语音","Voice")} aria-pressed={mic} onClick={micClick}>
                      <Mic />
                    </button>
                    <input
                      ref={command}
                      aria-label={t("指令","Command")}
                      placeholder={t("想飞去哪？试试「雨中的童话小镇」", "Try a village in the rain")}
                      value={text}
                      onChange={(e) => setText(e.target.value)}
                      onFocus={() => {
                        r.clear();
                        options(false);
                      }}
                    />
                    <button type="submit" aria-label={t("发送","Send")}>
                      <Send />
                    </button>
                  </form>
                )}
              </>
            )}
          </div>
          {!hud && !replay && !panel && !quick && !s.paused && !s.crash && !r.garage &&
            !s.returning && s.phase !== "landing" && !r.summary && !(prefs.welcome && !prefs.sorties && !s.armed && !s.result) &&
            <Joystick key={source.map} session={r} zh={zh} />}
          <div className="dd-lenses">
            <button title={names[7]} aria-label={names[7]} aria-pressed={panel === 7} onClick={() => toggle(7)}>
              <Focus />
            </button>
            <button
              title={t("拍照", "Photo")}
              aria-label={t("拍照", "Photo")}
              onClick={() => {
                r.shoot = true;
              }}
              disabled={!!replay || s.paused || r.garage}
            >
              <Camera />
            </button>
            <button
              title={t("录制", "Record")}
              aria-label={t("录制", "Record")}
              aria-pressed={!!r.rec}
              onClick={() => r.film()}
            >
              <Film />
            </button>
            <button
              title={t("精简显示", "Hide HUD")}
              aria-label={t("精简显示", "Hide HUD")}
              onClick={() => {
                open(0);
                show(1);
              }}
            >
              <Eye />
            </button>
          </div>
        </>
      )}
      {hud > 0 && (
        <button className="dd-restore" onClick={() => show(0)}>
          <Eye /> H
        </button>
      )}
    </div>
  );
}
