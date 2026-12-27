import { useEffect, useLayoutEffect, useState, useRef, useMemo, type PointerEvent } from "react";
import { Link } from "react-router-dom";
import { BUILD_HAS_SIM_WORKSPACE } from "../../edition";
import { isDesktopRuntime } from "../../desktop/bridge";
import { Check, Download, Heart, Play, Trash2, X } from "lucide-react";
import { badges, challenges, defaults, equipment, presets, queueKey, type Config } from "./control/pilot";
import { shots, views, cn, panels, skies, weather, viewNames, type Lens } from "./view/camera";
import {design,motifsOf,withMotifs,tile,sector,span,windowGrid,type Atlas} from "./world/atlas";
import { campusDigest, maps, mapName, offline, offlineSupported } from "./world/load";
import { compare, reference, download, photoLabel, item, write, occupied, annotate, allowance, budgets, setBudget, type Entry, type RecordData } from "./library";
import { suggest, outline, type Concept } from "./world/mind";
import {visionName} from "./view/vision";
import { describeWorld } from "./world/genie";
import { packWorld, unpackWorld, completeScene, reviseSubject, sculpt, savedWorlds, restoreWorld } from "./world/neural";
import { Resources } from "./Resources";
import { remodel } from "./world/art";
import { Trips } from "./Trips";
import { standard, bind, available, bindPad, padKeys } from "./control/controls";
import { challengeReason } from "./control/missions";
import { course, preference, type train, type survey } from "./control/academy";
import type { Session } from "./session";
import { height, sidestep, placeName, type Point } from "./world/space";

export function Range({
  label,
  value,
  min,
  max,
  step = 1,
  set,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  set: (v: number) => void;
}) {
  return (
    <label>
      {label} <output>{value}</output>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => set(e.currentTarget.valueAsNumber)}
      />
    </label>
  );
}
function Choice({
  label,
  value,
  items,
  set,
  disabled,
}: {
  label: string;
  value: number;
  items: string[];
  set: (i: number) => void;
  disabled?: boolean;
}) {
  return (
    <label>
      {label}
      <select aria-label={label} disabled={disabled} value={value} onChange={(e) => set(Number(e.target.value))}>
        {items.map((a, i) => (
          <option key={i} value={i}>
            {a}
          </option>
        ))}
      </select>
    </label>
  );
}
function Asset({ id, name, zh }: { id: string; name: string; zh: boolean }) {
  const [bytes, set] = useState(0),
    [busy, pending] = useState(true),
    [failed, error] = useState(false);
  useEffect(() => {
    let active=true;
    pending(true);
    void offline(id,"read")
      .then(n=>{if (active) set(n);})
      .catch(()=>{if (active) error(true);})
      .finally(()=>{if (active) pending(false);});
    return ()=>{active=false;};
  }, [id]);
  return (
    <button
      className="wide"
      disabled={busy}
      onClick={() => {
        pending(true);
        error(false);
        void offline(id, bytes ? "remove" : "store")
          .then(set)
          .catch(() => error(true))
          .finally(() => pending(false));
      }}
    >
      {bytes ? <Trash2 /> : <Download />}
      {name} ·{" "}
      {failed
        ? zh
          ? "失败"
          : "Failed"
        : busy
          ? "…"
          : bytes
            ? (bytes / 1048576).toFixed(1) + " MiB"
            : zh
              ? "缓存"
              : "Cache"}
    </button>
  );
}
function fieldNote(id:string,zh:boolean) {
  const notes:Record<string,string[]>={
    "Clock tower":["竖向轮廓是识别重点。远离塔基，保留塔尖上方的天空。","Its vertical silhouette reads best with sky above the spire."],
    Library:["观察立面开间和窗格。侧光能让墙面层次更清楚。","Look for the rhythm of the windows in side light."],
    Lake:["水岸线能引导视线。清晨低空可观察薄雾，傍晚可对比暖色天空。","Follow the shoreline. Compare low dawn haze with the evening sky."],
    Bridge:["从斜侧方观察桥面和两端岸线的连接。","An oblique view shows both approaches to the bridge."],
    Chalkboard:["讲台前的主墙面。正对板面，避开课桌遮挡。","Look along the aisle towards the board."],
    Palace:["主殿和四座角塔构成天际线，试试在日落前沿外圈观察。","Frame the central hall and its corner turrets against the sunset."],
    Gym:["观察体育馆的大跨度屋面和周围开放空间。","Take in the roof span and the open spaces around the gym."],
  };
  return notes[id]?.[zh?0:1]??(zh?"对照此处的照片和拍摄条件，换一个时间或角度再来观察。":"Compare your photos here at different times and viewing angles.");
}
function ComparePhotos({before,after,zh}:{before:Entry;after:Entry;zh:boolean}) {
  const [split,move]=useState(50);
  const [difference,report]=useState<number|null>();
  useEffect(()=>{
    let active=true;
    report(undefined);
    void compare(before.key,after.key).then(n=>{if(active) report(n??null);},()=>{if(active)report(null);});
    return ()=>{active=false;};
  },[before.key,after.key]);
  return <details>
    <summary>{zh?"原图与复拍":"Before and after"}</summary>
    <div className="dd-compare">
      <Photo e={after}/>
      <div style={{clipPath:"inset(0 "+(100-split)+"% 0 0)"}}><Photo e={before}/></div>
      <i style={{left:split+"%"}}/>
    </div>
    <label>{zh?"原图":"Before"}<input type="range" value={split} min={0} max={100}
      aria-label={zh?"前后对照":"Compare shots"} onChange={e=>move(+e.target.value)}/>{zh?"复拍":"After"}</label>
    {difference!==undefined && <p>{difference===null ?
      (zh?"可对齐的细节不足，暂无法比较":"Insufficient matching detail to compare"):
      (zh?"对齐后边缘变化约 "+difference+"%":"About "+difference+"% of aligned edges changed")}</p>}
    <small>{zh?"光照、天气与位置差异都可能改变画面。":"Lighting, weather and pose can all change the view."}</small>
  </details>;
}
export function FlightDetails({entry,zh}:{entry:Entry;zh:boolean}){
  const a=entry.activity;
  if(entry.kind!=="track" || !a)return null;
  const t=(cn:string,en:string)=>zh?cn:en;
  const outcome=entry.outcome==="complete"?t("任务完成","Completed"):
    entry.outcome==="impact"?t("碰撞","Impact"):t("任务未完成","Incomplete");
  return <details className="dd-stats">
    <summary>{t("飞行详情","Flight details")} · {outcome}</summary>
    <dl>
      <dt>{t("空中时间与航程","Air time and distance")}</dt>
      <dd>{a.flight.toFixed(1)} s · {a.length.toFixed(0)} m</dd>
      {entry.error!==undefined && <><dt>{t("返航落点误差","Home error")}</dt><dd>{entry.error.toFixed(2)} m</dd></>}
      <dt>{t("有效重观","Accepted second looks")}</dt><dd>{entry.reviews}</dd>
      <dt>{t("视觉更新","Vision updates")}</dt><dd>{a.visionUpdates}</dd>
      <dt>{t("视觉参与调向或调速","Visual steering or speed changes")}</dt><dd>{a.visualControl}</dd>
      <dt>{t("定位匹配评估","Alignment checks")}</dt><dd>{a.alignments}</dd>
      {a.corrections>0 && <><dt>{t("无卫星定位修正","GPS-free corrections")}</dt><dd>{a.corrections}</dd></>}
      <dt>{t("指令调速","Instruction pacing")}</dt><dd>{a.languageAdjustments}</dd>
      <dt>{t("风险评估","Risk checks")}</dt><dd>{a.riskSamples}</dd>
      <dt>{t("风险降速","Risk slowdowns")}</dt><dd>{a.riskAdjustments}</dd>
      <dt>{t("空中时钟中断","Clock gaps in flight")}</dt><dd>{a.clockGaps}</dd>
    </dl>
    <small>{t("调整按控制采样计数，一次转弯或减速可能包含多次调整。",
      "Changes count control samples. One turn or slowdown can span several samples.")}</small>
  </details>;
}

export function Photo({ e }: { e: Entry }) {
  const [url, set] = useState("");
  useEffect(() => {
    let active = true,
      src = "";
    void item(e.key).catch(()=>undefined).then((data) => {
      if (active && data?.blob) {
        src = URL.createObjectURL(data.blob);
        set(src);
      }
    });
    return () => {
      active = false;
      if (src) URL.revokeObjectURL(src);
    };
  }, [e.key]);
  return url ? (
    <a href={url} download="DroneDream.jpg">
      <img src={url} alt={photoLabel(e)} />
    </a>
  ) : null;
}
// A registered photo station has its own camera path. It cannot provide
// evidence for live observation or affect the terrain and collision grid.
function StationViewer({zh}:{zh:boolean}) {
  const [index,select] = useState(0);
  const [pan,move] = useState(0);
  const [status,report] = useState("");
  const canvas = useRef<HTMLCanvasElement>(null);
  const draw = useRef<(offset:number)=>void>();
  const station = (["belfry","qier","shore"] as const)[index-1];
  useEffect(()=>{
    const el=canvas.current;
    if (!station || !el) return;
    const controller = new AbortController();
    const signal = controller.signal;
    let dispose:(()=>void)|undefined;
    move(0);
    report(zh ? "载入局部实景…" : "Loading station…");
    void (async()=>{
      const [T, {loadStation}] = await Promise.all([import("three"),import("../autonomy/splats")]);
      if (signal.aborted) return;
      const scene = await loadStation(station,campusDigest,signal);
      if (signal.aborted) {scene.dispose();return;}
      dispose=()=>scene.dispose();
      const renderer=new T.WebGLRenderer({canvas:el,alpha:false});
      dispose=()=>{scene.dispose();renderer.dispose();};
      renderer.setSize(800,450,false);
      const origin = new T.Vector3();
      draw.current=offset=>scene.draw(renderer,origin,origin,offset);
      draw.current(0);
      report(zh ? "局部实景 · 仅沿采集基线浏览" : "Local 3DGS · captured baseline only");
    })().catch(()=>{
      if (!signal.aborted) report(zh ? "无法加载已配准的实景，请使用常规视角" : "Registered station unavailable");
    });
    return ()=>{controller.abort();draw.current=undefined;dispose?.();};
  },[station,zh]);
  return <>
    <Choice label={zh ? "实景观察" : "3DGS stations"} value={index} set={select}
      items={zh ? ["关闭","钟楼","启尔桥","湖岸"] : ["Off","Belfry","Bridge","Shore"]}/>
    {station && <><canvas ref={canvas} style={{width:"100%",aspectRatio:"16/9"}}/>
      <small role="status">{status}</small>
      <Range label={zh ? "移动视点" : "Move viewpoint"} value={pan} min={-.42} max={.42} step={.01}
        set={value=>{move(value);draw.current?.(value);}}/></>}
  </>;
}

// A true plan view of the launch sector without starting a second WebGL
// renderer. Marker numbers follow the editable motif list, not draw order.
function LaunchPlan({spec,label}:{spec:Atlas;label:string}){
  const ref=useRef<HTMLCanvasElement>(null);
  useEffect(()=>{
    const ctx=ref.current?.getContext("2d");
    if(!ctx) return;
    const origin=tile(spec,0,0);
    ctx.setTransform(5,0,0,5,240,240);
    ctx.fillStyle=spec.design.ground;
    ctx.fillRect(-48,-48,96,96);
    const blocks=[...origin.blocks].sort((a,b)=>a.z+a.h-b.z-b.h);
    for(const b of blocks){
      ctx.save();
      ctx.translate(b.x,-b.y);
      ctx.rotate(-b.yaw);
      ctx.fillStyle=b.color;
      ctx.lineWidth=.19;ctx.strokeStyle="rgba(17,27,42,.22)";
      ctx.beginPath();
      if(b.form==="box" || b.form==="roof") ctx.rect(-b.w/2,-b.d/2,b.w,b.d);
      else ctx.ellipse(0,0,b.w/2,b.d/2,0,0,Math.PI*2);
      ctx.fill();ctx.stroke();ctx.restore();
    }
    ctx.fillStyle="#182631";
    ctx.beginPath();ctx.moveTo(0,-3);ctx.lineTo(-2.6,3);ctx.lineTo(0,1.6);ctx.lineTo(2.6,3);
    ctx.closePath();ctx.fill();ctx.strokeStyle="#fff";ctx.lineWidth=.45;ctx.stroke();
    ctx.font="bold 5px sans-serif";ctx.textAlign="center";ctx.textBaseline="middle";
    origin.sites.forEach(({x,y},i)=>{
      ctx.fillStyle="#112332";ctx.beginPath();ctx.arc(x,-y,4.4,0,Math.PI*2);ctx.fill();ctx.stroke();
      ctx.fillStyle="#fff";ctx.fillText(String(i+1),x,-y+.17);
    });
  },[spec]);
  return <canvas width={480} height={480} ref={ref} aria-label={label}
    style={{width:"100%",maxWidth:220,height:"auto",borderRadius:10,display:"block",margin:"8px auto"}}/>;
}

function Chart({ r, entries }: { r: Session; entries: Entry[] }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [picked, pick] = useState<Entry>();
  const [active, select] = useState<{index:number; key:string}>();
  const s=r.s;
  const editable=!r.replay && s.armed && !s.paused && !s.crash && s.mode==="auto" &&
    !s.capture && !s.returning && s.phase!=="landing" && !s.survey && s.mission<0 &&
    s.stops.length>1 && !s.stops.some(q=>q.ring || q.action || q.review);
  const key=editable ? queueKey(s) : "";
  const index=active && active.key===key ? active.index : 0;
  const move=(to:number)=>{
    r.send({kind:"reorder",from:index,to,key});
    select(undefined);
  };
  const w = r.w;
  const x=sector(r.s.p.x),y=sector(r.s.p.y);
  const f=useMemo(()=>w.field.atlas?windowGrid(w.field.atlas,x*span,y*span):w.field,[w,x,y]);
  useEffect(() => {
    const ctx = ref.current!.getContext("2d")!;
    const bitmap = ctx.createImageData(f.w, f.h);
    for (let i = 0; i < f.cells.length; i++) {
      const h = f.cells[i],
        k = ((f.h - 1 - Math.floor(i / f.w)) * f.w + (i % f.w)) * 4;
      bitmap.data.set(h > 0.25 ? [69, 82 + Math.min(h, 55), 104, 255] : [26, 46, 53, 255], k);
    }
    ctx.putImageData(bitmap, 0, 0);
  }, [f]);
  const dot = (p: Point) => ({ cx: p.x - f.x, cy: f.y + f.h - p.y });
  return (
    <><div className="dd-chart">
      <canvas ref={ref} width={f.w} height={f.h} />
      <svg viewBox={["0 0", f.w, f.h].join(" ")} aria-label={r.say("飞行地图", "Flight map")}>
        {r.prefs.tiles[w.map].map((k) => {
          const [x, y] = k.split(",").map(Number);
          return (
            <rect
              key={k}
              x={x * 30 - f.x}
              y={f.y + f.h - y * 30 - 30}
              width={30}
              height={30}
              fill="#92efcb"
              opacity=".35"
            />
          );
        })}
        {s.discoveries?.map((o,i)=><circle key={"vision"+i} {...dot(o.p)} r={f.w*.006}
          fill={o.label==="facade"?"#adbcff":"#8ef0bd"} pointerEvents="none"/>)}
        {s.scans?.map((scan,i)=><g key={i} pointerEvents="none">
          <circle {...dot(scan.p)} r={f.w*.008} fill="#95caff"/>
          {scan.hits.map((p,j)=><circle key={j} {...dot(p)} r={f.w*.004} fill="#ff986e"/>)}
        </g>)}
        {w.places.map((p, i) => (
          <circle
            key={i}
            {...dot(p)}
            r={f.w * 0.012}
            fill={r.prefs.visited[w.map].includes(p.en) ? "#9dface" : "#a9b2b7"}
          />
        ))}
        {r.prefs.stars[w.map].map((p, i) => (
          <circle key={i} {...dot(p)} r={12} fill="#ffb091" />
        ))}
        {entries
          .filter((e) => e.map === w.map && e.kind === "photo")
          .map((e) => (
            <circle key={e.key} {...dot(e.p)} r={Math.max(8,f.w*.018)}
              role="button" tabIndex={0} aria-label={photoLabel(e)}
              onClick={()=>pick(e)}
              onKeyDown={ev=>{if(ev.key==="Enter" || ev.key===" ") {ev.preventDefault();ev.stopPropagation();pick(e);}}}
              fill={picked?.key===e.key ? "#ffb091" : "white"}/>
          ))}
        <polyline
          points={[r.s.p, ...r.s.route].map((p) => p.x - f.x + "," + (f.y + f.h - p.y)).join(" ")}
          fill="none"
          stroke="#aaffd5"
          strokeWidth={4}
          pointerEvents="none"
          strokeDasharray="9 7"
        />
        {editable && s.stops.map((q,i)=><g key={i} role="button" tabIndex={0}
          aria-label={String(i+1)+" "+(q.name??"")} style={{cursor:"pointer"}}
          onClick={()=>select({index:i,key})}
          onKeyDown={ev=>{if(ev.key==="Enter" || ev.key===" "){ev.preventDefault();ev.stopPropagation();select({index:i,key});}}}>
          <circle {...dot(q)} r={f.w*.032} fill={i===index?"#ffcb57":"#86e8c1"}/>
          <text x={dot(q).cx} y={dot(q).cy} textAnchor="middle" dominantBaseline="central"
            fill="#0e252a" fontSize={f.w*.039}>{i+1}</text>
        </g>)}
        <circle pointerEvents="none" {...dot(w.home)} r={f.w * 0.021} stroke="white" strokeWidth={4} fill="none" />
        <circle {...dot(r.s.p)} r={f.w * 0.012} fill="#ffcb57" pointerEvents="none" />
      </svg>
    </div>
      {editable && <div className="dd-row">
        <select value={index} aria-label={r.say("剩余航点","Remaining stops")}
          onChange={e=>select({index:+e.target.value,key})}>
          {s.stops.map((q,i)=><option value={i} key={i}>
            {i+1}. {q.name || r.say("航点","Stop")}
          </option>)}
        </select>
        <button disabled={index===0} onClick={()=>move(index-1)}>{r.say("提前","Earlier")}</button>
        <button disabled={index===s.stops.length-1} onClick={()=>move(index+1)}>{r.say("延后","Later")}</button>
      </div>}
      {picked && picked.map===w.map && <article>
        <button onClick={()=>pick(undefined)}>{picked.label} · {picked.height.toFixed(1)} m ×</button>
        <Photo e={picked}/>
      </article>}
    </>
  );
}
type Props = {
  r: Session;
  panel: number;
  close: () => void;
  load: (map: string, kit: string, save?: RecordData) => void;
  entries: Entry[];
};
function Team({run,zh}:{run:NonNullable<ReturnType<typeof survey>>;zh:boolean}){
  const [cursor,seek]=useState(0);
  const last=run.tracks[0].length-1;
  const all=run.tracks.flat();
  const x=Math.min(...all.map(p=>p.x)),y=Math.max(...all.map(p=>p.y));
  const w=Math.max(...all.map(p=>p.x))-x,h=y-Math.min(...all.map(p=>p.y));
  return <>
    <svg className="dd-trial" viewBox={[-2,-2,w+4,h+4].join(" ")} aria-label={zh?"双机分区测绘":"Paired survey"}>
      {run.tracks.map((path,i)=>{
        const q=path[cursor]??path[0];
        return <g key={i} stroke={i?"#ffac67":"#61dab5"}>
          <polyline points={path.map(p=>[p.x-x,y-p.y].join(",")).join(" ")} fill="none" strokeWidth=".32"/>
          <circle cx={q.x-x} cy={y-q.y} r=".85" fill="currentColor" strokeWidth=".6"/>
        </g>;
      })}
    </svg>
    <label>{zh?"同步航迹":"Both tracks"} · {Math.min(run.seconds,cursor/5).toFixed(1)} s
      <input type="range" min={0} max={last} value={cursor} onChange={e=>seek(e.target.valueAsNumber)}/>
    </label>
    <small>{zh?"双机已返航 · 最小机间距":"Both home · closest separation"} {run.separation.toFixed(1)} m
      <br/>{zh?"合并测距投影":"Combined scan footprint"} {run.cells} m²
      <br/>{run.distance.map((d,k)=>d.toFixed()+" m · "+run.charge[k].toFixed()+"%").join(" / ")}</small>
  </>;
}

function Comparison({duel,zh}:{duel:ReturnType<typeof train>;zh:boolean}) {
  const [cursor,seek]=useState(0);
  const [playing,play]=useState(false);
  const runs=[duel.baseline,duel.best];
  const span=Math.max(...runs.map(run=>run.path.length),2)-1;
  const height=Math.max(10,...runs.flatMap(run=>run.path.map(q=>q.z)));
  useEffect(()=>{
    if (!playing) return;
    const timer=window.setInterval(()=>seek(k=>Math.min(span,k+1)),100);
    return ()=>window.clearInterval(timer);
  },[playing,span]);
  useEffect(()=>{if(cursor>=span) play(false);},[cursor,span]);
  return <>
    {duel.route && <small>
      {zh?"取自本次单机航迹的试飞点":"Waypoints from this flight"} · {duel.route.points.length}
      <br/>{zh?"原记录峰值转速":"Logged peak yaw"} {duel.route.maxYaw.toFixed(2)} rad/s ·
      {zh?"保护制动":"Brake"} {duel.route.braking.toFixed(1)} s
      {duel.route.drift!==undefined && " · Δ "+duel.route.drift.toFixed(2)+" m"}
    </small>}
    {!duel.route && <small>{zh?"缺少完整起飞段或可用航点，使用标准试飞路线":"No suitable flight segment. Using the standard circuit."}</small>}
    <svg className="dd-trial" viewBox="-4 -4 168 64" aria-label={zh?"同一时间轴的高度对比":"Altitude on a shared timeline"}>
      {runs.map((run,i)=>{
        const color=i?"#9dface":"#ffac6c";
        const k=Math.min(cursor,run.path.length-1);
        return k>=0 && <g key={i}>
          <polyline fill="none" strokeWidth={1.4} stroke={color}
            points={run.path.map((q,j)=>j*160/span+","+(54-q.z*50/height)).join(" ")}/>
          <circle fill={color} r={2.6} cx={k*160/span} cy={54-run.path[k].z*50/height}/>
        </g>;
      })}
    </svg>
    <div className="dd-row">
      <button onClick={()=>{if(cursor>=span) seek(0);play(!playing);}}>
        {playing ? (zh?"暂停":"Pause") : (zh?"同步播放":"Compare")}</button>
      <output>{(cursor/10).toFixed(1)} s</output>
    </div>
    <input type="range" aria-label={zh?"对照时间":"Trial time"} min={0} max={span} value={cursor}
      onChange={e=>seek(+e.target.value)}/>
  </>;
}

// Keep the interactive sheet mounted only until its exit has finished. A new
// selection cancels that exit, preserving the live session and form state.
export function Panels(props:Props) {
  const [visible,show]=useState(props.panel);
  const panel=props.panel || visible;
  const closing=!props.panel;
  useLayoutEffect(()=>{
    if(props.panel){show(props.panel);return;}
    if(!visible)return;
    if(matchMedia("(prefers-reduced-motion: reduce)").matches){show(0);return;}
    const timer=setTimeout(()=>show(0),190);
    return ()=>clearTimeout(timer);
  },[props.panel,visible]);
  return panel?<PanelBody {...props} panel={panel} closing={closing}/>:null;
}

function PanelBody({ r, panel, close, load, entries, closing }: Props & {closing:boolean}) {
  const sheet=useRef<HTMLElement>(null);
  const grab=useRef<{id:number;x:number;at:number}>();
  const previous=useRef(0);
  useLayoutEffect(()=>{
    const el=sheet.current;
    if(!el)return;
    el.inert=closing;
    const old=previous.current;
    previous.current=closing?0:panel;
    if(!closing)el.scrollTop=0;
    const from=el.style.translate;
    el.style.removeProperty("translate");
    if(matchMedia("(prefers-reduced-motion: reduce)").matches || !el.animate)return;
    const edge=panel>=6?1:-1;
    const inside={opacity:1,translate:"0px",scale:"1"};
    const outside={opacity:0,translate:edge*36+"px",scale:".91"};
    const start=old?{opacity:.32,translate:"0px "+(old<panel?12:-12)+"px",scale:".99"}:outside;
    const frames=closing?[{...inside,translate:from||"0px"},{...outside,translate:edge*(36+Math.abs(parseFloat(from)||0))+"px"}]:
      [start,inside];
    const animation=el.animate(frames,{duration:closing?178:old?228:345,fill:"both",
      easing:closing?"cubic-bezier(.28,0,.6,1)":"cubic-bezier(.19,.94,.24,1.045)"});
    if(!closing)animation.onfinish=()=>animation.cancel();
    return ()=>animation.cancel();
  },[panel,closing]);
  const release=(e:PointerEvent<HTMLElement>)=>{
    const start=grab.current,el=sheet.current;
    if(!start || start.id!==e.pointerId || !el)return;
    grab.current=undefined;
    delete el.dataset.pulling;
    const amount=(e.clientX-start.x)*(panel>=6?1:-1);
    if(e.type==="pointerup" && (amount>el.clientWidth*.28 || (amount>34 && amount/(e.timeStamp-start.at)>.48))){
      close();
    }else el.style.removeProperty("translate");
  };
  const p = r.prefs,
    c = p.config,
    l = p.lens,
    w = r.w,
    s = r.s,
    zh = c.zh;
  const t = (a: string, b: string) => (zh ? a : b);
  const [duel, setDuel] = useState<ReturnType<typeof train>>();
  const trial = useRef<Worker>();
  const [team,showTeam]=useState<ReturnType<typeof survey>>();
  const [testing,setTesting] = useState(false);
  const [bookmark, nameSpot] = useState("");
  const [goal, describe] = useState(r.lesson);
  const [prompt,writePrompt]=useState(r.idea?.words??"");
  const [concept,propose]=useState<Concept|undefined>(r.idea?.concept);
  const [thinking,think]=useState(false);
  const landscape=!!concept?.spec.design?.wilderness;
  const subjectsInDraft=motifsOf(concept?.spec.design);
  const [packing,pack]=useState(false);
  const [transfer,status]=useState("");
  const [edit,writeEdit]=useState("");
  const generation=useRef<AbortController>();
  const [neural,setNeural]=useState(false);
  const [sculpting,displayShape]=useState("");
  const [failure,showError]=useState("");
  const [part,pickPart]=useState(0);
  const [direction,direct]=useState(()=>w.field.atlas?describeWorld(w.field.atlas.design):"");
  const [extending,extend]=useState(r.local.expand===w.map);
  const [shelf,refreshWorlds]=useState<string[]>([]);
  const subjectFor=(plan:Concept,i:number,words:string)=>
    plan.subjects?.[i] ?? (i===0 && motifsOf(plan.spec.design).length===1?words:motifsOf(plan.spec.design)[i]?.name??words);
  const subjectName=(plan:Concept,i:number)=>{
    const m=motifsOf(plan.spec.design)[i];
    if(!/^(?:意象 |Form |光影雕塑|Light sculpture)/.test(m.name)) return m.name;
    const name=plan.subjects?.[i]?.trim();
    return name && name.length<=32?name:m.name;
  };
  const shape=async(plan:Concept,words:string,i:number,enter=false,all=false)=>{
    if(!plan.spec.design || r.s.armed || r.replay || r.rec) return;
    generation.current?.abort();
    const cancel=generation.current=new AbortController();
    showError("");think(true);displayShape(subjectName(plan,i));
    try {
      const next=all?await completeScene(plan,cancel.signal,(draft,index,step,total)=>{
        propose(draft);
        displayShape(step+"/"+total+" · "+subjectName(draft,index));
      }):await sculpt(plan,i,words,cancel.signal);
      if(generation.current!==cancel || cancel.signal.aborted) return;
      propose(next);
      if(enter) r.create(prompt,next);
    } catch(error){
      if(generation.current!==cancel || cancel.signal.aborted) return;
      const code=error instanceof Error?error.message:"";
      showError(code==="translation"?t("请给主体填英文描述，或启用本机中译英模型。","Use an English subject or enable local translation."):
        code==="fragmented"?t("生成的主体分散成了碎片，已保留原场景。可调整主体描述或使用本地构想。","The model broke into disconnected pieces. Edit the subject or keep the instant draft."):
        code==="busy"?t("本机生成器忙，请稍后再试。","Local generator busy. Try again later."):
        code==="unavailable"?t("未连接本机 Shap-E 服务。可保留当前构想，或启动服务后重试。","Local Shap-E service unavailable. Keep the draft or start the service and retry."):
        code==="timeout"?t("本机生成超过 7 分钟，已停止等待。可保留构想，或稍后使用 GPU 重试。","Local generation timed out after 7 minutes. Keep this draft or retry with a GPU."):
        code==="storage"?t("本机存储空间不足，构想已保留。","Local storage full. Draft retained."):
        t("没有取得完整的神经表面，构想已保留。","No usable neural surface. Draft retained."));
    } finally {
      if(generation.current===cancel){generation.current=undefined;think(false);displayShape("");}
    }
  };
  const editPrompt=(value:string)=>{
    generation.current?.abort();generation.current=undefined;think(false);propose(undefined);writePrompt(value);
    pickPart(0);displayShape("");showError("");
  };
  const proposeWorld=async(words:string,enter=false)=>{
    generation.current?.abort();
    pickPart(0);displayShape("");showError("");
    const cancel=new AbortController();
    generation.current=cancel;think(true);
    const timeout=window.setTimeout(()=>cancel.abort(),r.local.model?.pack?270000:24000);
    try {
      const plan=await suggest(words,cancel.signal,r.inference);
      if(generation.current!==cancel) return;
      propose(plan);
      if(enter && neural && !plan.spec.design)
        showError(t("封闭房间使用室内场地。请描述一个独立主体，或关闭神经生成。","The enclosed room uses its indoor field. Describe one subject or turn off neural generation."));
      else if(enter && neural && plan.spec.design && !plan.spec.design.wilderness) await shape(plan,subjectFor(plan,0,words),0,true);
      else if(enter) r.create(words,plan);
    } finally {
      window.clearTimeout(timeout);
      if(generation.current===cancel) {generation.current=undefined;think(false);}
    }
  };
  // Read the current input settings without cancelling a running model on
  // every telemetry update. Only changing panels or sessions ends the draft.
  const proposeRef=useRef(proposeWorld);
  useEffect(()=>{proposeRef.current=proposeWorld;});
  useEffect(()=>{
    think(false);
    const idea=r.idea;
    // Starting a draft from a sentence never launches a flight. Delay one
    // tick to coalesce a Strict Mode remount and cancel on edit or close.
    const timer=panel===1 && idea && !r.s.armed && !r.rec && !r.replay ?
      window.setTimeout(()=>{
        if(r.idea===idea && !generation.current) void proposeRef.current(idea.words);
      },0):undefined;
    return ()=>{window.clearTimeout(timer);generation.current?.abort();generation.current=undefined;};
  },[panel,r]);
  const choices=panel===1?[...new Set([...maps.map(m=>m[0]),p.map,...p.worlds])].filter(id=>r.mapLabel(id)):[];
  const [spot, inspect] = useState("");
  const [free, storage] = useState<number>();
  const [album, filter] = useState(0);
  const [hour, setHour] = useState(0);
  const [climate, setClimate] = useState(0);
  const helpers: Config["assist"][] = ["level","wall","course","focus","lane","bypass"];
  useEffect(() => {
    if (panel !== 5 && panel !== 8) return;
    let active = true;
    void navigator.storage?.estimate?.().then(info => {
      if (active && info.quota !== undefined) storage(Math.max(0,info.quota-(info.usage ?? 0)));
    }).catch(()=>undefined);
    return () => { active = false; };
  },[panel,entries]);
  const [remove, setRemove] = useState("");
  const [advice,advise]=useState<ReturnType<typeof sidestep>>();
  const findView=()=>{
    const look=r.s.lock??r.pin;
    if (!look) return;
    return sidestep(r.w.field,r.w.actors,r.s.actors,r.s.p,look,r.s.sight);
  };
  const [cacheOpen, openCache]=useState(false);
  const byKey=new Map(entries.map(e=>[e.key,e] as const));
  const [focus, setFocus] = useState(false);
  const locked = s.armed || !!r.replay || !!r.rec;
  const cfg = (v: Partial<Config>) => {
    r.config(v);
    if (panel === 3) {
      p.service.unshift(new Date().toLocaleDateString() + " · " + Object.keys(v).join(", "));
      p.service.length = Math.min(32, p.service.length);
      r.persist();
    }
  };
  const kit = ["depth", "lidar", "gimbal"];
  const tune = c.style === "Custom" ? c.tuning : presets[c.style];
  useEffect(()=>{
    setDuel(undefined);
    showTeam(undefined);
    setTesting(false);
    return ()=>{
      trial.current?.terminate();
      trial.current=undefined;
    };
  },[w,c,goal,locked,panel]);
  const compare = () => {
    if (locked || trial.current || !preference(goal)) return;
    setDuel(undefined);
    const done = (result?:ReturnType<typeof train>) => {
      trial.current?.terminate();
      trial.current=undefined;
      setTesting(false);
      if (!result) r.notice(t("比较中断，可重试","Comparison interrupted · try again"));
      else setDuel(result);
    };
    try {
      r.lesson = goal;
      const worker = trial.current = new Worker(new URL("./control/runtime.ts",import.meta.url),{type:"module"});
      setTesting(true);
      worker.onmessage = ({data})=>{if (worker===trial.current) done(data);};
      worker.onerror = ()=>{if (worker===trial.current) done();};
      worker.postMessage({kind:"trial",world:w,config:c,tuning:tune,goal:preference(goal),
        route:course(w,r.track)});
    } catch {
      done();
    }
  };
  const capture = (v: Partial<Lens>) => r.camera(v);
  const [quota,capacity]=useState(allowance);
  const used = occupied(entries);
  const visit = (q: Point & {heading?:number}, e?: Entry) => {
    if (s.paused || s.crash || r.replay) return;
    const z = Math.max(3, q.z, height(w.field, q.x, q.y, 1) + 2);
    if (z > 105) {
      r.notice(t("目标位置没有净空", "No clearance"));
      return;
    }
    r.send({kind:"go",home:false,stops:[{...q,z,heading:e?.yaw ?? q.heading,
      place:e?.place,compareWith:e?.key,shot:!!e,look:e?.look,viewpoint:e?.viewpoint,crop:e?.lens.aspect,reshoot:!!e && (!e.look || !!e.viewpoint)}]},()=>{
      if (e) {
        r.config({hour:hour ? [0,6,12,17.5,21][hour] : e.config.hour,
          weather:climate ? weather[climate-1] : e.config.weather,cycle:false});
        r.camera({...e.lens,aspect:[0,16/9,4/3,1,9/16].includes(e.lens.aspect)?e.lens.aspect:0,
          quality:l.quality,fps:l.fps,adaptive:l.adaptive,director:false});
      }
      close();
    });
  };
  const names = zh ? cn : panels;
  const favorite = (counts:Record<string,number>)=>Object.keys(counts).sort((a,b)=>counts[b]-counts[a])[0];
  const visitedArea = Object.values(p.tiles).reduce((sum,tiles)=>sum+tiles.length*900,0);
  const subject = w.places.find(q=>q.en===spot);
  const images = subject && panel===1 ? entries.filter(e=>e.kind==="photo" && e.map===w.map && e.place===spot) : [];
  return (
    <aside className="dd-panel" ref={sheet} data-panel={panel} aria-label={names[panel]} data-side={panel>=6?"right":"left"}>
      <header onPointerDown={e=>{
        if(e.button || !e.isPrimary || (e.target as Element).closest("button"))return;
        grab.current={id:e.pointerId,x:e.clientX,at:e.timeStamp};
        e.currentTarget.setPointerCapture(e.pointerId);
      }} onPointerMove={e=>{
        const el=sheet.current,g=grab.current;
        if(!el || !g || g.id!==e.pointerId)return;
        const dx=e.clientX-g.x;
        el.dataset.pulling="";
        const along=dx*(panel>=6?1:-1)>0;
        el.style.translate=(along?dx*.86:Math.sign(dx)*Math.sqrt(Math.abs(dx)))+"px";
      }} onPointerUp={release} onPointerCancel={release} onLostPointerCapture={release}>
        <h2>{names[panel]}</h2>
        <button aria-label={t("关闭", "Close")} onClick={close}>
          <X />
        </button>
      </header>
      {panel === 1 && (
        <>
          <Choice
            label={t("地图", "Map")}
            value={choices.indexOf(p.map)}
            items={choices.map(id=>r.mapLabel(id)!)}
            disabled={locked}
            set={(i) => load(choices[i], c.kit)}
          />
          <details onToggle={e=>{if(e.currentTarget.open)void savedWorlds().then(refreshWorlds).catch(()=>status(t("无法读取本机存档","Local saves unavailable")));}}>
            <summary>{t("保存与分享世界","Save & share a world")}</summary>
            {w.map.startsWith("dream.")&&<button disabled={locked||packing} onClick={async()=>{
              pack(true);
              try{
                if(!isDesktopRuntime())await navigator.storage?.persist?.().catch(()=>false);
                await r.checkpoint(true);
                if(!r.worldSaved)throw Error();
                refreshWorlds(await savedWorlds());
                status(isDesktopRuntime()?t("已保存到本机，所有版本共享","Saved on this PC across editions"):
                  t("已保存到浏览器，清理数据前请导出","Saved in browser. Export before clearing site data."));
              }catch{status(t("请检查存储空间和素材","Check storage and assets"));}
              finally{pack(false);}
            }}>{t("保存到本机","Save locally")}</button>}
            {shelf.map(map=><button key={map} disabled={locked||packing} onClick={async()=>{
              pack(true);
              try{
                const state=await restoreWorld(map);
                if(r.aborted||r.s.armed||r.rec||r.replay)return;
                p.climates[map]={hour:state.hour,weather:state.weather,cycle:state.cycle,regions:state.regions,art:state.art};
                r.changeWorld?.(map);
              }catch{status(t("存档损坏、空间不足或本机已有不同布局","Saved world is damaged, out of space or conflicts with local geometry"));}
              finally{pack(false);}
            }}>{t("打开","Open")} · {r.mapLabel(map)}</button>)}
            <small>{t("包含布局、地标、天气和本地神经形体。照片、对话和飞行记录不会导出。",
              "Includes the layout, landmarks, weather and local meshes. No photos, chat or flight history.")}</small>
            {w.map.startsWith("dream.") && <button disabled={locked||packing} onClick={async()=>{
              pack(true);status("");
              try{
                const blob=await packWorld(w.map,s.day,c.weather,c);
                download(blob,"DroneDream.world");
                status(t("已导出世界","World exported"));
              }catch{status(t("请检查素材是否完整，文件上限 256 MiB","Check for missing assets or a file over 256 MiB"));}
              finally {pack(false);}
            }}>{t("导出当前世界","Export current world")}</button>}
            <label>{t("打开世界文件","Open a world file")}
              <input type="file" accept=".world" disabled={locked||packing} onChange={async e=>{
                const file=e.target.files?.[0];e.target.value="";
                if(!file) return;
                pack(true);status("");
                try {
                  const imported=await unpackWorld(file);
                  if(r.aborted || r.s.armed || r.rec || r.replay) return;
                  p.climates[imported.map]??={hour:imported.hour,weather:imported.weather,cycle:imported.cycle,regions:imported.regions,art:imported.art};
                  r.persist();
                  r.changeWorld?.(imported.map);
                  status(t("已载入世界","World loaded"));
                } catch(error) {
                  status(error instanceof Error && error.message==="conflict"?
                    t("已探索区域与本机记录冲突，已保留本机世界","Existing district differs. Kept local world."):
                    t("世界文件不完整或存储空间不足","Invalid world or insufficient storage"));
                } finally {pack(false);}
              }}/>
            </label>
            <small role="status">{packing?t("正在处理…","Working…"):transfer}</small>
          </details>
          {w.map.startsWith("dream.") && <label>{t("世界名称","World name")}
            <input key={w.map} maxLength={32} defaultValue={p.labels[w.map]??""}
              placeholder={r.mapLabel(w.map)}
              onBlur={e=>r.renameWorld(e.target.value)}/>
          </label>}
          <details open={r.idea && panel===1?true:undefined}>
            <summary>{t("想象一个世界","Imagine a world")}</summary>
            <small>{t("本机生成，可在飞行中改天气、时间和行人衣服颜色。","Built locally. Change weather, time or a shirt colour in flight.")}</small>
            <div className="dd-row">
              <input aria-label={t("描述世界","Describe a world")} maxLength={600} placeholder={t("一座漂浮在云海中的图书馆","A library floating in a sea of clouds")}
                value={prompt} onChange={event=>editPrompt(event.target.value)}/>
              <button disabled={locked || thinking || !prompt.trim()} onClick={()=>{
                if(concept && neural && !concept.spec.design)
                  showError(t("请描述一个独立主体，或关闭神经生成。","Describe one subject or disable neural generation."));
                else if(concept && neural && !landscape && concept.spec.design && !subjectsInDraft[part].asset)
                  void shape(concept,subjectFor(concept,part,prompt).trim() || subjectsInDraft[part].name,part,true);
                else if(concept) r.create(prompt,concept);
                else void proposeWorld(prompt,true);
              }}>{t("生成","Create")}</button>
            </div>
            {w.field.atlas && <button disabled={locked || thinking} onClick={()=>{
              const atlas=w.field.atlas!;
              editPrompt(atlas.design.title);
              propose({spec:{seed:atlas.seed,density:atlas.density,design:atlas.design},weather:c.weather,hour:s.day,local:false});
            }}>{t("以当前世界为草稿","Start from this world")}</button>}
            <details>
              <summary>{t("从照片或视频取景","Use a photo or clip")}</summary>
              <small>{t("在本机提取天空、地面色彩与地貌特征，生成可编辑的灵感场景。不会上传或保存原片。","Create an editable interpretation from local colours and terrain cues. Original media stays private.")}</small>
              <input type="file" accept="image/jpeg,image/png,image/webp,video/mp4,video/webm,video/quicktime"
                aria-label={t("参考素材","Reference media")} disabled={locked||thinking}
                onChange={async e=>{
                  const file=e.target.files?.[0];e.target.value="";
                  if(!file) return;
                  generation.current?.abort();
                  const cancel=new AbortController();
                  generation.current=cancel;think(true);showError("");
                  try{
                    const scene=await reference(file,cancel.signal);
                    if(cancel.signal.aborted || r.aborted) return;
                    const words=prompt.trim()||t("我的山谷","My valley");
                    const base=concept?.spec.design?concept:outline(words);
                    const plan=design({...base.spec.design,...scene});
                    if(!plan) throw Error("draft");
                    writePrompt(words);propose({...base,spec:{...base.spec,design:plan}});
                  }catch{if(!cancel.signal.aborted)showError(t("请换用清晰的照片或 256 MiB 以内的短片","Try a clear photo or clip under 256 MiB"));}
                  finally{if(generation.current===cancel){generation.current=undefined;think(false);}}
                }}/>
            </details>
            <small>{t("输入「直接创建世界：」加描述可跳过预览。","Type ‘create world now:’ followed by a description to skip preview.")}</small>
            <small>{t("试试「竹林，穿过云海进入水晶之城」，向北飞越云带。","Try “forest through the clouds into a crystal city”, then fly north.")}</small>
            {!landscape && <label><input type="checkbox" checked={neural} disabled={locked || thinking}
              onChange={e=>{setNeural(e.target.checked);showError("");}}/>
              {t("用本机 Shap-E 生成主体","Generate the subject locally with Shap-E")}</label>}
            {!landscape && neural && <small>{t("仅连接本机生成器。CPU 模式生成较慢，可随时取消。先预览可编辑主体描述。生成物仅保存在这台设备。","Local service only. CPU mode takes longer. Cancel any time. Preview to edit the subject. Surfaces stay on this device.")}</small>}
            {failure && <p role="status">{failure}</p>}
            <button disabled={thinking || locked || !prompt.trim()} onClick={()=>void proposeWorld(prompt)}>
              {sculpting?t("正在生成 · ","Generating · ")+sculpting:thinking?t("正在构思","Thinking"):t("本机模型构思与预览","Suggest locally & preview")}</button>
            <button disabled={locked || !prompt.trim()} onClick={()=>{
              generation.current?.abort();generation.current=undefined;think(false);showError("");
              if(!sculpting){pickPart(0);propose(outline(prompt));}
              displayShape("");
            }}>
              {sculpting?t("取消等待","Cancel wait"):thinking?t("直接用本地构想","Use instant draft"):t("换个构想","Try another layout")}
            </button>
            {concept && !thinking && <>
              {concept.spec.design?.next && <p>{t("向北飞行 96–192 米，穿过云海进入","Fly north 96–192 m through the clouds to")} {concept.spec.design.next.title}</p>}
              <p>{landscape?t("地形重建 · 林地与积雪推断","Terrain reconstruction · forest and snow inference"):concept.local?t("设备语言模型","On-device language model"):t("本地程序化构想 · 部分意象会抽象呈现","Procedural interpretation · some forms may be abstract")} · $0</p>
              {concept.spec.design && <div>
                <strong>{concept.spec.design.title}</strong>
                <details>
                  <summary>{t("编辑地貌与配色","Edit landscape")}</summary>
                  <div className="dd-row">
                    <input aria-label={t("修改地貌","Landscape changes")} maxLength={220}
                      placeholder={t("增加树林，拓宽街道","Add trees and widen streets")} value={edit}
                      onChange={e=>writeEdit(e.target.value)}/>
                    <button disabled={locked || !edit.trim()} onClick={()=>{
                      const plan=remodel(concept.spec.design!,edit);
                      if(!plan){showError(t("未匹配到变化。可试试山地、河流、树林和建筑","No change. Try hills, rivers, trees or buildings."));return;}
                      const motifs=motifsOf(plan);
                      const indexes=motifs.map((m,i)=>{
                        const local=i<plan.motifs.length?i:i-plan.motifs.length+concept.spec.design!.motifs.length;
                        return subjectsInDraft[local]?.name===m.name?local:-1;
                      });
                      const subjects=motifs.map((m,i)=>concept.subjects?.[indexes[i]]??m.name);
                      const sketches=motifs.map((m,i)=>m.asset?concept.sketches?.[indexes[i]]??m:m);
                      pickPart(0);propose({...concept,subjects,sketches,spec:{...concept.spec,design:plan}});
                      showError("");writeEdit("");
                    }}>{t("应用到草稿","Edit draft")}</button>
                  </div>
                </details>
                <details>
                  <summary>{t("起飞区布局 · 96 米","Launch area · 96 m")}</summary>
                  <LaunchPlan spec={concept.spec as Atlas} label={t("起点在中央，箭头朝北","Launch at centre, facing north")}/>
                </details>
                {!landscape && <p>{subjectsInDraft.map((m,i)=>(i+1)+" "+subjectName(concept,i)+(m.asset?" ✓":"")).join(" · ")}</p>}
                {!landscape && neural && <>
                  <Choice label={t("主体","Subject")} items={subjectsInDraft.map((_,i)=>(i>=concept.spec.design!.motifs.length?"☁ · ":"")+subjectName(concept,i))}
                    value={part} set={i=>{pickPart(i);showError("");}}/>
                  <input aria-label={t("描述单个三维主体","Describe one 3D subject")} maxLength={240}
                    value={subjectFor(concept,part,prompt).slice(0,240)} onChange={e=>{
                      const subjects=subjectsInDraft.map((_,i)=>i===part?e.target.value:subjectFor(concept,i,prompt));
                      propose(reviseSubject(concept,part,subjects));
                    }}/>
                  <label><input type="checkbox" checked={!subjectsInDraft[part].rare}
                    onChange={e=>{
                      const design=concept.spec.design!;
                      const motifs=subjectsInDraft.map((m,i)=>i===part?{...m,rare:!e.target.checked}:m);
                      propose({...concept,spec:{...concept.spec,design:withMotifs(design,motifs)}});
                    }}/>
                    {t("在远处延续这一类物体","Continue this family in distant areas")}</label>
                  <button disabled={locked || !subjectFor(concept,part,prompt).trim()}
                    onClick={()=>void shape(concept,subjectFor(concept,part,prompt),part)}>
                    {subjectsInDraft[part].asset?t("换一种造型","Try another shape"):t("只生成这个主体","Generate this subject")}</button>
                  {subjectsInDraft.length>1 && subjectsInDraft.some(m=>!m.asset) &&
                    <button disabled={locked} onClick={()=>void shape(concept,"",part,false,true)}>
                      {t("生成剩余主体","Generate remaining subjects")}</button>}
                </>}
                <div className="dd-row">
                  {(["sky","horizon","ground","accent"] as const).map((key,i)=>
                    <label key={key}>{zh?["天空","天际","地表","点缀"][i]:key}
                      <input type="color" value={concept.spec.design![key]} onChange={e=>propose({...concept,
                        spec:{...concept.spec,design:{...concept.spec.design!,[key]:e.target.value}}})}/>
                    </label>)}
                </div>
                {landscape && <Range label={t("积雪","Snow cover")} min={0} max={1} step={.05}
                  value={concept.spec.design.snowpack??0} set={v=>propose({...concept,spec:{...concept.spec,
                    design:{...concept.spec.design!,snowpack:v}}})}/>}
                {(["cover","relief","water","haze","ink","gloss"] as const).map((key,i)=>
                  landscape && (i>=4 || (concept.spec.design?.dry && (i===0 || i===2)))?null:
                  <Range key={key} label={zh?["植被","山势","水域","雾气","笔触","光泽"][i]:key} min={0} max={1} step={.05}
                    value={concept.spec.design![key]} set={v=>propose({...concept,spec:{...concept.spec,
                      design:{...concept.spec.design!,[key]:v,...(key==="relief" && concept.spec.design?.landform?{landform:Math.max(.05,v)}:{})}}})}/>)}
              </div>}
              {!landscape && <Range label={t("密度","Density")} min={1} max={3} step={1} value={concept.spec.density}
                set={density=>propose({...concept,spec:{...concept.spec,density}})}/>}
              <Choice label={t("天气","Weather")} value={weather.indexOf(concept.weather)} items={zh?skies:weather}
                set={i=>propose({...concept,weather:weather[i]})}/>
              <Range label={t("时间","Time")} min={0} max={23.9} step={.1} value={concept.hour} set={hour=>propose({...concept,hour})}/>
            </>}
            <button disabled={thinking || locked} onClick={()=>{
              const words=t("没想好去哪，给我一个惊喜","Surprise me with a place to fly");
              editPrompt(words);
              void proposeWorld(words);
            }}>{t("给我一点灵感","Surprise me")}</button>
          </details>
          {motifsOf(w.field.atlas?.design).some(m=>m.asset && !m.rare) && <label>
            <input type="checkbox" disabled={!!r.replay}
              checked={extending && r.local.expand===w.map}
              onChange={e=>{extend(e.target.checked);r.allowExpansion(e.target.checked);}}/>
            {t("沿飞行方向持续生成新形体（本机）","Keep generating scenery ahead locally")}
            {r.generated>0 && <small> · {t("本次新增","Added this session")} {r.generated}</small>}
          </label>}
          {w.field.atlas && <details>
            <summary>{t("Genie 4 · 实时灵感视窗","Genie 4 · Live reference")}</summary>
            <small>{t("仅限飞行中。发送下方文字、一张当前合成画面和移动方向至 Google。约 10 秒，预计 1 美元，按实际生成计费。需启动本机 Genie 服务。","During flight only. Sends the text below, one rendered image and movement directions to Google. About 10 seconds, roughly USD 1 at usage rates. Requires the local Genie helper.")}</small>
            <textarea value={direction} maxLength={480} rows={4} aria-label="Genie 4"
              onChange={e=>direct(e.target.value)}/>
            <button disabled={!s.armed || s.paused || s.crash || !!r.replay || r.genie.running || !direction.trim()}
              onClick={()=>{r.genie.start(direction);close();}}>
              {t("同意发送并付费预览一次","Send & start one paid preview")}</button>
          </details>}
          <Chart r={r} entries={entries} />
          <button disabled={locked || s.paused || s.crash} onClick={()=>{
            if(r.order("探索未知环境")) close();
          }}>{t("自主探索并拍照返航","Scout, photograph and return")}</button>
          {!w.indoor && <details>
            <summary>{t("双机协同测绘","Paired survey")}</summary>
            <small>{t("在独立仿真中同时试飞，分区测距，合并覆盖范围。","Two simulated pilots scan separate sectors and merge their coverage.")}</small>
            {[false,true].map(formation=><button key={Number(formation)} disabled={locked || testing} onClick={()=>{
              if(trial.current)return;
              const worker=trial.current=new Worker(new URL("./control/runtime.ts",import.meta.url),{type:"module"});
              setTesting(true);showTeam(undefined);
              const finish=(value?:ReturnType<typeof survey>)=>{
                if(worker!==trial.current)return;
                worker.terminate();trial.current=undefined;setTesting(false);showTeam(value);
                if(!value)r.notice(t("未找到能安全分离并完成测绘的双机航线","No separated pair of complete routes found"));
              };
              worker.onmessage=e=>finish(e.data);
              worker.onerror=()=>finish();
              worker.postMessage({kind:"survey",world:w,config:c,formation});
            }}>{testing?t("正在试飞…","Flying…"):formation?t("并排编队","Line abreast"):t("分区测绘","Split survey")}</button>)}
            {team?.formationError!==undefined && <small>{t("编队最大偏差","Peak formation error")} {team.formationError.toFixed(2)} m</small>}
            {team && <Team run={team} zh={zh}/>}
          </details>}
          {s.blind && <small>{t("无 GPS · 相对定位","GPS-free · odometry")} · {s.corrections} {t("次测距修正","scan corrections")} · {s.revisits} {t("次重访校准","revisit corrections")}</small>}
          {s.visionUpdates>0 && <small>{t("视觉测距融合","Vision + range")} · {s.visionUpdates} {t("帧","frames")} · {s.visualControl} {t("次修正","adjustments")}</small>}
          {s.mapped>0 && <small>{t("已测自由空间","Surveyed free space")} · {s.mapped} m²
            {s.best && <> · {t("最佳机位","Best view")} {s.best.x.toFixed()} / {s.best.y.toFixed()} m · {s.best.quality}/100</>}</small>}
          {!!p.surveys[p.map]?.stations.length && <details>
            <summary>{t("跨任务测距记忆","Survey memory")} · {p.surveys[p.map].stations.length}</summary>
            <small>{t("同位置复测","Revisited")} {p.surveys[p.map].compared} · {t("疑似变化","Possible changes")} {p.surveys[p.map].changes}</small>
            <small>{t("优先探索新方向，通行判断始终使用当前测距。","Explore new directions first. Clearance always uses current measurements.")}</small>
            <button disabled={locked} onClick={()=>{delete p.surveys[p.map];r.persist();r.sync({...r.frame});}}>
              {t("清除此地图测距记忆","Forget this map’s range history")}
            </button>
          </details>}
          {import.meta.env.DEV && w.map==="haining" && !locked && !r.rec && <StationViewer zh={zh}/>}
          <small>
            {t("绿色为探索区域 · 白圈为起点 · 白点为照片", "Green coverage · launch ring · white photos")}
          </small>
          <label>{t("收藏名","Spot name")}<input value={bookmark} maxLength={24} onChange={e=>nameSpot(e.target.value)}/></label>
          <button
            className="wide"
            disabled={!!r.replay || (!!bookmark.trim() && p.stars[p.map].some(q=>q.name===bookmark.trim()))}
            onClick={() => {
              p.stars[p.map].push({ ...s.p, heading:s.yaw,name:bookmark.trim() || undefined });
              nameSpot("");
              r.persist();
            }}
          >
            <Heart />
            {t("收藏当前位置", "Bookmark position")}
          </button>
          {p.stars[p.map].map((q, i) => (
            <div className="dd-row" key={i}>
              <button onClick={() => visit(q)}>
                {q.name ?? (t("收藏","Spot")+" "+(i+1))} · {q.z.toFixed(1)} m
              </button>
              <button
                aria-label="Remove"
                onClick={() => {
                  p.stars[p.map].splice(i, 1);
                  r.persist();
                }}
              >
                <X />
              </button>
            </div>
          ))}
          <h3>
            {t("观察图鉴","Field guide")} · {p.observed[p.map].length}/{w.places.length}
          </h3>
          <small>{t("打勾代表已完成观察并保存照片，路过只计入探索。","A check requires a saved observation photo. Passing counts as exploration.")}</small>
          {w.places.map((q, i) => (
            <button
              key={i}
              className="wide"
              aria-pressed={spot===q.en}
              onClick={()=>inspect(q.en===spot ? "" : q.en)}
            >
              {p.observed[p.map].includes(q.en) && <Check />}
              {placeName(q,zh)} · {Math.round(Math.hypot(s.p.x-q.x,s.p.y-q.y))} m
              {p.visited[p.map].includes(q.en) && !p.observed[p.map].includes(q.en) && t(" · 路过"," · Passed")}
            </button>
          ))}
          {subject && <article>
            <strong>{placeName(subject,zh)}</strong>
            <small>{t("建议观察距离","Suggested distance")} {subject.distance.toFixed()} m
              {" · "}{t("水平位置","East / north")} {subject.x.toFixed()} / {subject.y.toFixed()} m</small>
            {p.observed[p.map].includes(subject.en) && <>
              <p>{fieldNote(subject.en,zh)}</p>
              <small>{t("拍摄记录","Field notes")} · {[...new Set(images.map(image=>
                (zh?skies[weather.indexOf(image.config.weather)]:image.config.weather)+" "+
                (image.config.hour<6 || image.config.hour>=19?t("夜间","night"):image.config.hour<9?t("晨间","morning"):
                  image.config.hour>=16?t("傍晚","evening"):t("白天","day"))))].join(" · ")}</small>
            </>}
            {images.slice(0,3).map(image=><div key={image.key}>
              <Photo e={image}/>
              <small>{image.config.hour.toFixed(1)} h · {image.config.weather} · {image.quality}/100</small>
            </div>)}
            <button disabled={!!r.replay || s.crash || s.paused} onClick={()=>{
              if (r.order((s.armed ? "临时去" : "")+subject.en)) close();
            }}>{s.armed ? t("临时前往","Add detour") : t("前往拍照","Visit & photograph")}</button>
          </article>}
          {offlineSupported() && (
            <details onToggle={event=>openCache(event.currentTarget.open)}>
              <summary>{t("本机地图与机型缓存", "Local maps & aircraft cache")}</summary>
              {cacheOpen && maps
                .filter((m) => m[0] !== "haining")
                .map((m) => (
                  <Asset key={m[0]} id={m[0]} zh={zh} name={m[zh ? 2 : 1]} />
                ))}
              {cacheOpen && kit.map((k) => (
                <Asset key={k} id={k} name={"X500 · " + k} zh={zh} />
              ))}
            </details>
          )}
          <small>{t("本机浏览器存储 · 私有校区不公开", "Local storage · private campus stays local")}</small>
        </>
      )}
      {panel === 2 && (
        <>
          <Trips r={r} close={close}/>
          <details>
            <summary>{t("探索与巡检","Discovery & inspection")}</summary>
            <button disabled={locked || s.paused || s.crash} onClick={()=>{if(r.order("搜寻未拍地标"))close();}}>
              {t("拍摄未记录地标并返航 · 最多四处","Photograph up to four new landmarks & return")}</button>
            {w.field.atlas?.design.next && <button disabled={locked||s.paused||s.crash} onClick={()=>{if(r.order("穿越云海"))close();}}>
              {t("穿越云海并悬停","Cross the clouds & hold")}</button>}
            {w.field.atlas && <small>{t("隐藏景观","Secrets")} · {p.discoveries[p.map]?.length??0}/{w.field.atlas.design.next?3:2}
              {t(" · 试试晨昏或积雪后拍摄地标"," · Photograph a landmark at twilight or after snowfall")}</small>}
            <small>{t("试试「30秒后下雪」。计时只在飞行时推进。","Try “in 30 seconds snow”. Only flying time counts.")}</small>
            {p.cues[p.map]?.map(({at,update},i)=><small key={i}>{Math.ceil(at-(p.airtime[p.map]??0)-(s.armed?s.flight:0))} s · {update.weather} {update.hour}</small>)}
            {!!p.cues[p.map]?.length && <button onClick={()=>{r.order("取消天气计划");r.sync({...r.frame});}}>{t("取消天气计划","Clear schedule")}</button>}
          </details>
          {!locked && <div className="dd-row">
            {challengeReason(w,s,c,4) && <button onClick={()=>cfg({hour:17.5,cycle:false})}>{t("切至黄昏","Set dusk")}</button>}
            {challengeReason(w,s,c,6) && <button onClick={()=>cfg({weather:"fog"})}>{t("切至雾天","Set fog")}</button>}
            {w.map!=="uutela-coastal-forest" && <button onClick={()=>load("uutela-coastal-forest",c.kit)}>{t("田块训练区","Field training")}</button>}
          </div>}
          <button className="wide" disabled={locked || s.paused || s.crash || s.energy<=20}
            onClick={()=>{r.send({kind:"scout"});close();}}>{t("按测距探索并返航","Range-guided survey & return")}</button>
          <button className="wide" disabled={locked || s.paused || s.crash || s.energy<=20}
            onClick={()=>{r.send({kind:"scout",blind:true});close();}}>{t("无 GPS · 从零探索并返航","Explore without GPS or prior map")}</button>
          <small>{t("本地指令 · 不调用云端","Local commands · no cloud calls")} · {r.latency.toFixed(1)} ms · $0</small>
          <details>
            <summary>{t("自定义竞速","Custom race")}</summary>
            <small>{t("按住 Ctrl 拖动画出赛道，依次穿过青色赛门，再按 R 返航。切到自主驾驶会中止计时。","Ctrl-drag a course, fly through the teal gates, then press R to return. Autopilot cancels the attempt.")}</small>
            {p.circuits[p.map] && <button disabled={locked || s.crash || s.paused} onClick={()=>{
              r.race(p.circuits[p.map].gates);close();
            }}>{t("重跑赛道","Race again")} · {p.circuits[p.map].gates.length}
              {p.circuits[p.map].best && " · "+p.circuits[p.map].best!.toFixed(2)+" s"}</button>}
          </details>
          <p>{t("选择挑战立即起飞。也可以在下方输入指令。", "Launch a challenge or type a command below.")}</p>
          <div className="dd-grid">
            {challenges.map((a,i)=>({a,i,reason:challengeReason(w,s,c,i)}))
              .sort((x,y)=>Number(!!x.reason)-Number(!!y.reason)).map(({a,i,reason}) => (
              <button
                key={a[0]}
                disabled={!!reason || s.armed || s.paused || s.crash || !!r.replay}
                onClick={() => {
                  if (r.order("", i)) close();
                }}
              >
                {p.missions.includes(i) && <Check />}
                {a[zh ? 1 : 0]} {reason ? <small>{reason}</small> :
                  p.best[p.map+"/"+i] !== undefined && <small>{t("最佳","Best")} {p.best[p.map+"/"+i]}/100</small>}
              </button>
            ))}
          </div>
          <details>
            <summary>{t("职业任务进度","Field assignments")}</summary>
            {[[8,9,16],[11],[13]].map((jobs,i)=><p key={i}>
              {[t("巡检","Inspection"),t("配送","Delivery"),t("搜救","Search & rescue")][i]} · {jobs.filter(id=>p.missions.includes(id)).length}/{jobs.length}
              {jobs.filter(id=>!p.missions.includes(id)).map(id=><button key={id}
                disabled={locked || s.paused || s.crash || !!challengeReason(w,s,c,id)}
                onClick={()=>{if(r.order("",id))close();}}>{challenges[id][zh?1:0]}</button>)}
            </p>)}
            <small>{t("记录合格照片后返航。投放区有人或照片不合格时会保留货物。","Return with usable photos. The aircraft keeps cargo if the drop zone is occupied or the photo fails.")}</small>
          </details>
          <h3>
            {t("飞行成就", "Achievements")} · {p.badges.length}/8
          </h3>
          {badges.map((a, i) => (
            <p key={a} className={p.badges.includes(i) ? "dd-award" : ""}>
              {p.badges.includes(i) ? "✓ " : "○ "}
              {a}
            </p>
          ))}
        </>
      )}
      {panel === 3 && (
        <>
          <p>
            {locked
              ? t("落地后可以改装", "Land to refit")
              : t("拖动绕机查看，滚轮缩放", "Drag to inspect · scroll to zoom")}
          </p>
          <fieldset disabled={locked}>
            <label>
              {t("机名", "Name")}
              <input maxLength={30} value={c.name} onChange={(e) => r.config({ name: e.target.value })} />
            </label>
            <label>
              {t("机身涂装", "Finish")}
              <input type="color" value={c.color} onChange={(e) => r.config({ color: e.target.value })} />
            </label>
            <Choice
              label={t("机载设备", "Payload")}
              items={["X500 · Depth", "X500 · LiDAR", "X500 · Gimbal"]}
              value={kit.indexOf(c.kit)}
              set={(i) => {
                cfg({ kit: kit[i] });
                load(p.map, kit[i]);
              }}
            />
            <Choice
              label={t("电池", "Battery")}
              items={["77 Wh", "116 Wh", "154 Wh"]}
              value={(c.battery - 1) * 2}
              set={(i) => cfg({ battery: 1 + i / 2 })}
            />
            <Choice
              label={t("螺旋桨", "Propeller")}
              items={["Standard", "Endurance +8%"]}
              value={Number(c.blades > 1)}
              set={(i) => cfg({ blades: 1 + 0.08 * i })}
            />
            <Choice
              label={t("动力响应", "Motor response")}
              items={["Comfort", "Standard", "Sport"]}
              value={[0.8, 1, 1.2].indexOf(c.motor)}
              set={(i) => cfg({ motor: [0.8, 1, 1.2][i] })}
            />
            <Choice label={t("机架","Airframe")} items={zh?["轻量","标准","防护架"]:["Light","Standard","Guarded"]}
              value={c.frameMass<0?0:c.frameMass===0?1:2} set={i=>cfg({frameMass:[-.15,0,.34][i]})}/>
            <Choice label={t("相机","Optics")} items={["51°","74°","35°"]} value={["standard","wide","tele"].indexOf(c.optic)}
              set={i=>cfg({optic:["standard","wide","tele"][i]})}/>
            <Choice label={t("云台","Mount")} items={zh?["机身固定","目标增稳"]:["Fixed","Stabilized"]}
              value={Number(c.mount==="stabilized")} set={i=>cfg({mount:i?"stabilized":"fixed"})}/>
            <Choice label={t("测距","Ranging")} items={zh?["随套件","深度相机","激光"]:["Kit","Depth","LiDAR"]}
              value={["kit","depth","laser"].indexOf(c.sensor)} set={i=>cfg({sensor:["kit","depth","laser"][i]})}/>
            <Range label={t("机架附加重量 kg","Frame additions kg")} value={c.frameMass} min={-.15} max={.5} step={.05}
              set={frameMass=>cfg({frameMass})}/>
            <Range label={t("额外载荷 kg","Payload kg")} value={c.payload} min={0} max={1} step={.05}
              set={payload=>cfg({payload})}/>
            <label>{t("惯性与风阻","Inertia & drag")}<input type="checkbox" checked={c.realism} onChange={e=>cfg({realism:e.target.checked})}/></label>
            <p>
              {equipment(c).mass.toFixed(2)} kg · {equipment(c).power.toFixed()} W ·{" "}
              {t("模拟悬停", "estimated hover")} {((60 * equipment(c).wh) / equipment(c).power).toFixed()} min
            </p>
            <small>{t("保留 20% 电量的悬停时间","Hover time with 20% reserve")} {Math.round(60*equipment(c).wh*Math.max(0,s.energy-20)/100/equipment(c).power)} min
              · {t("相对标准装配","vs stock")} {Math.round((equipment(c).power/equipment(defaults).power-1)*100)}% W</small>
            <div className="dd-row">
              <button onClick={()=>cfg({battery:1.5,blades:1.08,motor:1,frameMass:-.15,payload:0})}>{t("长航时","Endurance")}</button>
              <button onClick={()=>cfg({battery:1,blades:1,motor:1.2,frameMass:-.15,payload:0})}>{t("竞速装配","Race kit")}</button>
            </div>
            <button
              onClick={() => {
                p.service.unshift(t("已维护并充电", "Serviced & charged"));
                r.send({ kind: "repair" });
                r.persist();
                close();
              }}
            >
              {t("维护并充电", "Service & recharge")}
            </button>
          </fieldset>
          <button className="wide" disabled={locked || s.paused || s.crash} onClick={()=>{
            close(); r.send({kind:"launch"});
          }}>{t("用这套装配试飞","Test this setup")}</button>
          <h3>
            {p.sorties} {t("架次", "sorties")} · {(p.time / 60).toFixed(1)} min
          </h3>
          <p>
            {(p.distance / 1000).toFixed(2)} km · {t("最远", "Max")} {p.furthest.toFixed()} m · {p.photos}{" "}
            {t("张照片", "photos")}
          </p>
          <p>
            {t("探索网格面积约","Explored cells ≈")} {(visitedArea/1000000).toFixed(3)} km²
            <br/>{t("常飞地图","Most flown")} · {r.mapLabel(favorite(p.airtime)??"") ?? "—"}
            <br/>{t("常用机型","Top aircraft")} · {favorite(p.fleet) ?? "—"}
            <br/>{t("返航成功", "Home")} {p.success} · {t("全程自主", "Autonomous")} {p.automatic} ·{" "}
            {Object.keys(p.tiles).filter((k) => p.tiles[k].length).length} {t("地图", "maps")}
          </p>
          <details>
            <summary>{t("维护记录", "Service history")}</summary>
            {p.service.map((a, i) => (
              <p key={i}>{a}</p>
            ))}
          </details>
        </>
      )}
      {panel === 4 && (
        <>
          <Choice
            label={t("飞行偏好", "Pilot style")}
            value={Object.keys(presets).indexOf(c.style)}
            items={Object.keys(presets)}
            set={(i) => cfg({ style: Object.keys(presets)[i] as Config["style"] })}
          />
          {["m/s", "m/s²", "rad/s", "m"].map((unit, i) => (
            <Range
              key={unit}
              label={
                (zh ? ["巡航", "加速度", "转向", "净空"] : ["Cruise", "Acceleration", "Yaw", "Margin"])[i] +
                " · " +
                unit
              }
              value={tune[i]}
              min={[1, 1, 0.4, 0.8][i]}
              max={[14, 5, 2.4, 2][i]}
              step={0.1}
              set={(v) => cfg({ style: "Custom", tuning: tune.map((n, k) => (k === i ? v : n)) })}
            />
          ))}
          <Range label={t("降落限速 m/s","Descent limit m/s")} min={.5} max={3} step={.1} value={c.descent}
            set={descent=>cfg({descent})}/>
          <input value={goal} maxLength={100} aria-label={t("调优需求","Tuning request")}
            placeholder={t("转弯太急、降落慢些、省电","Smoother turns, softer landing, battery")}
            onChange={e=>{describe(e.target.value);setDuel(undefined);}}/>
          {!preference(goal) && <small>{t("请描述转弯、平稳性、速度、续航或降落偏好","Specify turns, smoothness, speed, energy or landing")}</small>}
          <button className="wide" disabled={locked || testing || !preference(goal)} onClick={compare}>
            {testing ? t("正在比较…","Comparing…") : t("同场试飞 · 优选参数", "Compare tuning on this map")}
          </button>
          <small>
            {t(
              "本地仿真比较时间、加速度变化、悬停偏移和耗电。",
              "Local trials compare time, acceleration changes, drift and energy.",
            )}
          </small>
          {duel && (
            <>
              {[duel.baseline, duel.best].map((a, i) => (
                <p key={i}>
                  {i ? t("优选", "Best") : t("当前", "Baseline")} ·{" "}
                  {Number.isFinite(a.score)
                    ? a.seconds.toFixed(1) + " s · Δa " + a.jerk.toFixed(1) + " · " + a.used.toFixed(2) + "% · " + a.yaw.toFixed(2) + " rad/s · ↓ " + a.descent.toFixed(2) + " m/s · Δ " + a.drift.toFixed(2) + " m · " + t("最长制动段 ","Longest brake ") + a.braking.toFixed(1)+" m"
                    : t("未完成", "Incomplete")}
                </p>
              ))}
              <Comparison duel={duel} zh={zh}/>
              {!!duel.route?.examples.length && <small>{t("手动与辅助驾驶示范","Pilot demonstrations")} · {duel.route.examples.length} {t("条，建议采用","available, recommended")} {duel.examples}</small>}
              {!duel.changed && <p>{t("没有找到得分更好的配置，保留现有设置。","No improvement. Keep current settings.")}</p>}
              <button
                disabled={locked || !duel.changed || !Number.isFinite(duel.best.score)}
                onClick={() => {
                  p.undo = {style:c.style,tuning:c.tuning,lessons:c.lessons,descent:c.descent};
                  cfg({style:"Custom",tuning:duel.best.params,lessons:duel.policy,descent:duel.best.limit});
                  setDuel(undefined);
                }}
              >
                {duel.policy.length ? t("应用参数与航速模型","Use tuning and speed model") : t("只应用优选参数","Apply tuning only")}
              </button>
            </>
          )}
          {p.undo && <button disabled={locked} onClick={()=>{
            const previous = p.undo;
            if (previous) {p.undo=undefined;cfg(previous);}
          }}>{t("撤销调优","Undo tuning")}</button>}
          {!!c.lessons?.length && (
            <>
              <small>
                {t("航速示范样本", "Speed samples")} {c.lessons.length} · {t("有效建议", "Predictions")}{" "}
                {s.recommendations} · {t("辅助减速", "Limited")} {s.limited.toFixed(1)} s
              </small>
              <button onClick={() => cfg({ lessons: [] })}>{t("清除航速模型", "Clear speed model")}</button>
            </>
          )}
          {BUILD_HAS_SIM_WORKSPACE && !locked && (preference(goal)
            ? <Link to="/assistant" state={{flightObjective:preference(goal)}}>
                {t("以此目标起草 PX4 仿真实验", "Draft a PX4 simulation with this goal")}
              </Link>
            : <Link to="/assistant">{t("打开工程调优", "Engineering workspace")}</Link>)}
        </>
      )}
      {panel === 5 && (
        <>
          <p>
            {(used / 1048576).toFixed(1)} / {quota / 1048576} MiB · {t("仅本机", "Local only")}
            <br/>{t("可保存","Available")} {Math.max(0,Math.min(quota-used,free ?? quota)/1048576).toFixed(1)} MiB
          </p>
          <details>
            <summary>{t("存储与容量","Storage and limits")}</summary>
            {(["photo","track","save"] as const).map((kind,i)=>{
              const list=entries.filter(e=>e.kind===kind);
              return <p key={kind}>{(zh?["照片","航迹","存档"]:["Photos","Tracks","Saves"])[i]} · {list.length}
                {" · "}{(occupied(list)/1048576).toFixed(2)} MiB</p>;
            })}
            <Choice label={t("保存上限","Gallery limit")} value={budgets.indexOf(quota/1048576)}
              items={budgets.map(n=>n+" MiB")} set={i=>{
                if (budgets[i]*1048576<used) r.notice(t("上限不能小于已有作品","Limit below existing items"));
                else if (setBudget(budgets[i])) {capacity(allowance());r.full=false;}
                else r.notice(t("设置未保存","Could not save this setting"));
              }}/>
            <small>{t("调整上限不会预占空间或删除作品。","Changing the limit never reserves space or removes work.")}</small>
          </details>
          <Choice label={t("筛选","Show")} value={album} set={filter}
            items={zh ? ["全部","本地图照片","航迹","存档","本次飞行"] : ["All","Local map photos","Tracks","Saves","This flight"]}/>
          <details>
            <summary>{t("原机位重拍","Reshoot from photo")}</summary>
            <Choice label={t("时间","Time")} value={hour} set={setHour}
              items={zh ? ["原时间","清晨","正午","黄昏","夜晚"] : ["Original","Dawn","Noon","Dusk","Night"]}/>
            <Choice label={t("天气","Weather")} value={climate} set={setClimate}
              items={[t("原天气","Original"),...(zh ? skies : weather)]}/>
          </details>
          {entries.length === 0 && (
            <p>{t("按 P 拍照，落地后保存航迹。", "Press P to take a photo. Tracks save on landing.")}</p>
          )}
          {entries.filter(e=>[true,e.kind==="photo" && e.map===w.map,e.kind==="track",
            e.kind==="save",r.sameFlight(e.session)][album]).map((e) => (
            <article key={e.key}>
              {e.kind === "photo" && <Photo e={e} />}
              <strong>
                {e.kind === "save" ? (e.key.startsWith("resume/") ? t("自动续飞","Autosave") : t("存档","Save")) : e.kind === "track" ? t("三维回放","3D replay") : photoLabel(e)}
                {e.score !== undefined && " · " + e.score + "/100"}{" "}
                · {r.mapLabel(e.map)}
              </strong>
              <small>
                {new Date(e.stamp).toLocaleString()} · {e.height.toFixed(1)} m · {e.config.name} · {e.config.kit} ·{" "}
                {e.config.weather} · {e.config.hour.toFixed(1)} h
              </small>
              <small>{(e.size/1048576).toFixed(2)} MiB
                {e.asset && byKey.has(e.asset) && t(" · 共享原图"," · shared image")}</small>
              <FlightDetails entry={e} zh={zh}/>
              {e.kind==="photo" && <input aria-label={t("照片备注","Photo note")} maxLength={120}
                defaultValue={e.note??""} placeholder={t("给这个机位留个备注","Add a note about this viewpoint")}
                onBlur={ev=>{
                  const note=ev.target.value.trim();
                  if (note!==(e.note??"")) void annotate(e.key,note).then(r.refresh)
                    .catch(()=>r.notice(t("备注未保存","Could not save note")));
                }}/>}
              {e.compareWith && byKey.has(e.compareWith) &&
                <ComparePhotos before={byKey.get(e.compareWith)!} after={e} zh={zh}/>}
              {(e.kind==="track" || e.kind==="photo") && (e.map!==w.map || e.config.kit!==c.kit) &&
                <button disabled={locked || !mapName(e.map)}
                  onClick={()=>load(e.map,e.config.kit)}>
                  {t("切换至原地图和机型","Load original map and aircraft")}
                </button>}
              {e.rendered && <small>{t("仿真取景","In frame (simulation)")} · {e.rendered.name}</small>}
              {e.subject && <small>{t("画面分类","Visual estimate")} · {visionName(e.subject,zh)}
                {Math.abs(e.subject.balance)>.12 && t(" · 主体纹理偏侧，建议调整构图"," · Detail is off centre. Try reframing.")}</small>}
              {e.metrics && <p>
                {t("画面","Image")} {e.metrics.score}/100 · {t("亮度","Light")} {e.metrics.brightness}
                {" · "}{t("对比度","Contrast")} {e.metrics.contrast} · {t("细节","Detail")} {e.metrics.detail}
                {e.coverage!==undefined && <><br/>{t("目标附近估算可见","Estimated visibility near target")} {e.coverage}%</>}
                <br/>{e.coverage!==undefined && e.coverage<75 ? t("目标周围有遮挡，换个角度重拍","Try a second angle to clear foreground objects") :
                  e.metrics.brightness < 55 ? t("试试提高曝光","Try more exposure") :
                  e.metrics.brightness > 205 ? t("降低曝光以保留高光","Lower exposure") :
                  e.metrics.contrast < 18 ? t("避开浓雾或逆光","Try clearer light") :
                  e.metrics.detail < 4 ? t("试试悬停或加快快门","Hold steady or shorten shutter time") :
                  e.metrics.center < 10 ? t("中央纹理较少，可调整构图","Little center detail · try reframing") :
                  t("细节清晰","Good detail")}
              </p>}
              <div className="dd-row">
                {e.kind === "photo" && (
                  <button
                    disabled={e.map !== w.map || e.config.kit!==c.kit || !!r.replay || s.paused || s.crash}
                    onClick={() => {
                      visit(e.p,e);
                    }}
                  >
                    {t("飞回重拍", "Fly back & reshoot")}
                  </button>
                )}
                {e.kind === "track" && (
                  <button
                    disabled={locked || e.map !== w.map || e.config.kit!==c.kit}
                    onClick={() => {
                      void r.play(e.key);
                      close();
                    }}
                  >
                    <Play />
                    {t("回放", "Replay")}
                  </button>
                )}
                {e.kind === "save" && (
                  <button disabled={locked || !mapName(e.map)} onClick={async () => {
                    const data = await item(e.key).catch(()=>undefined);
                    if (data?.state) load(e.map,e.config.kit,data);
                    else r.notice(t("存档不可用","Save unavailable"));
                  }}>
                    {t("读档", "Load")}
                  </button>
                )}
                {e.kind === "photo" && (
                  <button
                    aria-label="Download"
                    onClick={async () => {
                      const b = (await item(e.key).catch(()=>undefined))?.blob;
                      if (b) download(b, "DroneDream.jpg");
                      else r.notice(t("照片不可用","Photo unavailable"));
                    }}
                  >
                    <Download />
                  </button>
                )}
                <button
                  aria-label="Delete"
                  onClick={() => {
                    if (remove !== e.key) setRemove(e.key);
                    else void write(e.key).then(()=>{r.full=false;r.refresh();})
                      .catch(()=>r.notice(t("未能移除","Could not remove")));
                  }}
                >
                  {remove === e.key ? t("确认删除", "Confirm") : <Trash2 />}
                </button>
              </div>
            </article>
          ))}
        </>
      )}
      {panel === 6 && (
        <>
          <Resources r={r} entries={entries}/>
          <Range
            label={t("当地时间", "Local time")}
            value={c.hour}
            min={0}
            max={23.9}
            step={0.1}
            set={(hour) => cfg({ hour })}
          />
          <label>
            {t("时间自然流逝", "Day cycle")}
            <input
              type="checkbox"
              checked={c.cycle}
              onChange={(e) =>
                cfg({ cycle: e.target.checked, hour: (s.day - (e.target.checked ? s.t / 3600 : 0) + 24) % 24 })
              }
            />
          </label>
          {w.field.atlas && <label>{t("四季流转 · 每季飞行 3 分钟","Season cycle · 3 flight minutes per season")}
            <input type="checkbox" checked={c.art?.season!==undefined}
              onChange={e=>cfg({art:{...c.art,season:e.target.checked?0:undefined}})}/>
          </label>}
          <Choice
            label={t("天气", "Weather")}
            items={zh ? skies : weather}
            value={weather.indexOf(c.weather)}
            set={(i) => cfg({ weather: weather[i] })}
          />
          <Range label={t("风速 m/s", "Wind m/s")} value={c.wind} min={0} max={10} set={(wind) => cfg({ wind })} />
          <Choice
            label={t("画质", "Quality")}
            items={zh ? ["低", "中", "高", "极高", "自定义"] : ["Low", "Medium", "High", "Ultra", "Custom"]}
            value={l.quality}
            set={(quality) => capture({ quality })}
          />
          {l.quality === 4 && (
            <Range
              label={t("渲染倍率", "Resolution")}
              value={l.scale}
              min={0.5}
              max={2}
              step={0.1}
              set={(scale) => capture({ scale })}
            />
          )}
          <Choice
            label="FPS"
            items={["Auto", "30", "60", "90", "120"]}
            value={[0, 30, 60, 90, 120].indexOf(l.fps)}
            set={(i) => capture({ fps: [0, 30, 60, 90, 120][i] })}
          />
          <label>
            {t("语音反馈", "Local speech")}
            <input
              type="checkbox"
              checked={p.voice}
              onChange={(e) => {
                p.voice = e.target.checked;
                r.persist();
              }}
            />
          </label>
          <label>{t("自动调整画质","Adaptive detail")}
            <input type="checkbox" checked={l.adaptive} disabled={l.quality===4}
              onChange={e=>capture({adaptive:e.target.checked})}/>
          </label>
          <label>{t("自动续飞存档","Autosave in flight")}
            <input type="checkbox" checked={p.autosave}
              onChange={e=>{p.autosave=e.target.checked; r.persist();}}/>
          </label>
          <details>
            <summary>{t("驾驶与手柄","Controls & gamepad")}</summary>
            <Choice label={t("辅助驾驶","Assistance")} value={helpers.indexOf(c.assist)}
              items={zh ? ["高度保持","沿墙横移","保持航向","锁定目标","沿车道方向","避障绕行"] : ["Altitude","Wall strafe","Heading","Subject","Lane heading","Bypass"]}
              set={i=>cfg({assist:helpers[i]})}/>
            {c.assist==="lane" && <small>{s.lane!==undefined?t("已对准附近车道方向","Nearby lane heading available"):t("靠近模拟车道时辅助对齐","Aligns near a simulated lane")}</small>}
            {c.assist==="bypass" && <small>{t("持续推前时向有净空的一侧偏移，横移或转向立即接管。","Hold forward to bias toward clear space. Strafe or turn to override.")}</small>}
            {c.assist === "wall" && <Range label={t("墙距 m","Wall distance m")} min={2} max={10} step={.5}
              value={c.spacing} set={spacing=>cfg({spacing})}/>}
            {c.assist === "focus" && <small>{s.lock ? t("已锁定","Locked") : t("点击场景选择锁定目标","Select a subject in the scene")}</small>}
            {Array.from(r.controls.keys,(letter,i)=><Choice key={i}
              label={(zh ? ["前","左","后","右","下降","上升","左转","右转"] :
                ["Forward","Left","Back","Right","Descend","Climb","Yaw left","Yaw right"])[i]}
              items={[...available]} value={available.indexOf(letter)}
              set={j=>r.adjust({keys:bind(r.controls.keys,i,available[j])})}/>)}
            <Range label={t("摇杆死区","Deadzone")} min={.03} max={.4} step={.01}
              value={r.controls.dead} set={dead=>r.adjust({dead})}/>
            <Range label={t("摇杆灵敏度","Sensitivity")} min={.3} max={2} step={.1}
              value={r.controls.gain} set={gain=>r.adjust({gain})}/>
            <Range label={t("摇杆曲线","Stick curve")} min={1} max={3} step={.1}
              value={r.controls.curve} set={curve=>r.adjust({curve})}/>
            <details><summary>{t("手柄按键","Button mapping")}</summary>
              {r.controls.buttons.map((key,i)=><Choice key={i}
                label={(zh ? ["起飞 / 返航","手动","辅助","自主","暂停"] :
                  ["Launch / home","Manual","Assisted","Auto","Pause"])[i]}
                items={["A","B","X","Y","LB","RB","Back","Start","LS","RS","↑","↓","←","→"]}
                value={padKeys.indexOf(key)}
                set={j=>r.adjust({buttons:bindPad(r.controls.buttons,i,padKeys[j])})}/>)}
            </details>
            <label>{t("反转升降","Invert throttle")}<input type="checkbox" checked={r.controls.invert}
              onChange={e=>r.adjust({invert:e.target.checked})}/></label>
            <label>{t("交换摇杆","Swap sticks")}<input type="checkbox" checked={r.controls.swap}
              onChange={e=>r.adjust({swap:e.target.checked})}/></label>
            <label>{t("手柄震动","Rumble")}<input type="checkbox" checked={c.vibration}
              onChange={e=>cfg({vibration:e.target.checked})}/></label>
            <button onClick={()=>r.calibrate()}>{t("松开摇杆校准","Calibrate neutral")}</button>
            <button onClick={()=>r.adjust(standard())}>{t("重置按键和手柄","Reset controls")}</button>
          </details>
          <details>
            <summary>{t("空间音频","Spatial sound")}</summary>
            <Range label={t("电机","Motors")} min={0} max={1} step={.05} value={c.motorVolume} set={motorVolume=>cfg({motorVolume})}/>
            <Range label={t("环境","Ambient")} min={0} max={1} step={.05} value={c.ambience} set={ambience=>cfg({ambience})}/>
            <Range label={t("语音","Voice")} min={0} max={1} step={.05} value={c.voiceVolume} set={voiceVolume=>cfg({voiceVolume})}/>
          </details>
          <button onClick={() => cfg({ zh: !zh })}>{zh ? "English" : "中文"}</button>
          <button disabled={!!r.replay} onClick={() => r.archive("save", s)}>
            {t("保存进度", "Save game")}
          </button>
          <Link to="/autonomy">{t("返回工程模式", "Engineering mode")}</Link>
        </>
      )}
      {panel === 7 && (
        <>
          <Choice
            label={t("视角", "View")}
            items={zh ? viewNames : views}
            value={l.view}
            set={(view) => capture({ view, shot: 0 })}
          />
          <label>{t("自动运镜","Director")}<input type="checkbox" checked={l.director}
            onChange={e=>capture({director:e.target.checked,shot:0})}/></label>
          <details>
            <summary>{t("双目与副屏","Stereo & second screen")}</summary>
            <label>{t("左右双目画面","Side-by-side stereo")}
              <input type="checkbox" checked={l.stereo} disabled={!!r.rec}
                onChange={e=>capture({stereo:e.target.checked})}/>
            </label>
            <small>{t("适合左右分屏显示器。感知画面及机载照片保持单目。","For side-by-side displays. Perception and onboard photos stay mono.")}</small>
            {navigator.xr && <button onClick={()=>void r.view.headset()
              .catch(()=>r.notice(t("未能连接头显，仍可用双目分屏","Headset unavailable. Side-by-side stereo is still available.")))}>
              {r.view.wearing()?t("退出头显","Leave headset"):t("头显观看 · WebXR","View in headset · WebXR")}
            </button>}
            {document.pictureInPictureEnabled && <button onClick={()=>void r.view.secondScreen()
              .catch(()=>r.notice(t("无法打开画中画","Picture-in-picture unavailable")))}>
              {t("开关独立画面 · 可拖至副屏","Toggle a floating view for a second screen")}
            </button>}
          </details>
          {s.armed && (s.lock || r.pin) && !r.replay && <details>
            <summary>{t("检查目标遮挡","Check subject visibility")}</summary>
            <button onClick={()=>{
              const current=findView();
              advise(current);
              if (!current) r.notice(t("附近未找到视野更好的安全机位","No clearer nearby viewpoint found"));
            }}>{t("检查附近机位","Compare nearby positions")}</button>
            {advice && <>
              <p>{advice.side>0?t("面向目标向右","Right of subject heading"):t("面向目标向左","Left of subject heading")}
                {" "+Math.abs(advice.side)} m · {t("估算可见","Estimated visibility")} {advice.baseline}% → {advice.coverage}%</p>
              <button disabled={s.paused || s.crash || !!s.capture || s.phase==="landing"} onClick={()=>{
                const current=findView();
                const look=r.s.lock??r.pin;
                advise(current);
                if (!current || !look || current.side!==advice.side || Math.hypot(current.p.x-advice.p.x,
                    current.p.y-advice.p.y,current.p.z-advice.p.z)>.5) {
                  r.notice(t("视野已变化，请重新确认","View changed. Check again."));
                  return;
                }
                r.send({kind:"detour",stop:{...current.p,look,shot:true,review:true}});
                close();
              }}>{t("临时前往拍摄，再继续任务","Detour for a photo and resume")}</button>
            </>}
          </details>}
          <label>{t("舒适跟随","Reduced motion")}<input type="checkbox" checked={l.comfort}
            onChange={e=>capture({comfort:e.target.checked})}/></label>
          <label>{t("航线叠加","Route overlay")}<input type="checkbox" checked={l.trace}
            onChange={e=>capture({trace:e.target.checked})}/></label>
          <details>
            <summary>{t("跟随与云台","Chase & gimbal")}</summary>
            <Range label={t("距离 m","Distance m")} min={1.5} max={10} step={.1} value={l.distance} set={distance=>capture({distance})}/>
            <Range label={t("高度 m","Lift m")} min={.3} max={5} step={.1} value={l.lift} set={lift=>capture({lift})}/>
            <Range label={t("惯性 s","Damping s")} min={0} max={.5} step={.01} value={l.inertia} set={inertia=>capture({inertia})}/>
            <Range label={t("视野 °","Field of view °")} min={30} max={90} value={l.fov} set={fov=>capture({fov})}/>
            <Range label={t("水平角 °","Pan °")} min={-180} max={180} value={l.pan} set={pan=>capture({pan})}/>
          </details>
          {r.replay && <>
            <label>{t("隐藏机体","Hide drone")}<input type="checkbox" checked={l.hide} onChange={e=>capture({hide:e.target.checked})}/></label>
            <button disabled={!!r.rec} onClick={()=>r.editFrames()}>{t("添加镜头点","Set keyframe")} · {r.replay.frames?.length ?? 0}</button>
            {!!r.replay.frames?.length && <details>
              <summary>{t("编辑镜头点","Edit keyframes")}</summary>
              {r.replay.frames.map(key=><div className="dd-row" key={key.t}>
                <button disabled={!!r.rec} onClick={()=>{r.playback=0;r.seek(key.t);}}>
                  {key.t.toFixed(2)} s · {(zh?viewNames:views)[key.view]}
                </button>
                <button disabled={!!r.rec} aria-label={t("删除镜头点","Delete keyframe")+" "+key.t.toFixed(2)}
                  onClick={()=>r.editFrames(false,key.t)}><X/></button>
              </div>)}
            </details>}
            <button disabled={!!r.rec || !r.canRewind} onClick={()=>{r.rewind(0);close();}}>{t("从这里接管","Fly from here")}</button>
            <Choice label={t("短片顺序","Cut order")} disabled={!!r.rec} value={Number(r.heroFirst)}
              items={zh?["起飞开场","最佳观察开场"]:["Takeoff first","Best observation first"]}
              set={i=>{r.heroFirst=!!i;}}/>
            <Choice label={t("片段速度","Clip speed")} disabled={!!r.rec} value={[.5,1,2].indexOf(r.clipRate)}
              items={["0.5×","1×","2×"]} set={i=>{r.clipRate=[.5,1,2][i];}}/>
            <label>{t("自动配乐","Generate music")}<input type="checkbox" checked={p.scoreMusic}
              disabled={!!r.rec || !!r.music} onChange={e=>{p.scoreMusic=e.target.checked;r.persist();r.sync({...r.frame});}}/></label>
            <label>{t("本机配乐","Local soundtrack")}<input type="file" accept="audio/*" disabled={!!r.rec}
              onChange={e=>{r.music=e.target.files?.[0];e.target.value="";}}/></label>
            {r.music && <button disabled={!!r.rec} onClick={()=>{r.music=undefined;}}>{r.music.name} ×</button>}
            <p>{t("导出精彩片段 · 最长","Highlight reel · up to")}</p>
            {[15,30,60].map(k=><button disabled={!!r.rec} key={k} onClick={()=>{r.highlight(k);close();}}>{k} s</button>)}
          </>}
          <Choice
            label={t("运镜", "Shot")}
            items={zh ? ["标准", "环绕", "揭幕", "穿行", "拉远", "俯拍", "全景", "延时"] : shots}
            value={l.shot}
            set={(shot) => capture({ shot, view: 0 })}
          />
          <Range
            label={t("运镜速度", "Camera speed")}
            value={l.speed}
            min={0.2}
            max={2}
            step={0.1}
            set={(speed) => capture({ speed })}
          />
          <Range
            label={t("云台角度", "Gimbal pitch")}
            value={l.pitch}
            min={-90}
            max={45}
            set={(pitch) => capture({ pitch, view: 1 })}
          />
          <Range
            label={t("变焦", "Zoom")}
            value={l.zoom}
            min={0.65}
            max={4}
            step={0.05}
            set={(zoom) => capture({ zoom })}
          />
          <Range
            label={t("曝光", "Exposure")}
            value={l.exposure}
            min={0.3}
            max={2}
            step={0.1}
            set={(exposure) => capture({ exposure })}
          />
          <Range
            label={t("白平衡", "Warmth")}
            value={l.temperature}
            min={-80}
            max={80}
            set={(temperature) => capture({ temperature })}
          />
          <Range
            label={t("照片边缘虚化", "Photo edge blur")}
            value={l.aperture}
            min={0}
            max={8}
            set={(aperture) => capture({ aperture })}
          />
          <Range
            label={t("快门效果 1/s", "Shutter effect 1/s")}
            value={l.shutter}
            min={10}
            max={500}
            step={10}
            set={(shutter) => capture({ shutter })}
          />
          <Choice
            label={t("照片与视频比例", "Photo & video crop")} disabled={!!r.rec}
            items={["Full", "16:9", "4:3", "1:1", "9:16"]}
            value={[0, 16 / 9, 4 / 3, 1, 9 / 16].indexOf(l.aspect)}
            set={(i) => capture({ aspect: [0, 16 / 9, 4 / 3, 1, 9 / 16][i] })}
          />
          <label>
            {t("构图线", "Thirds")}
            <input type="checkbox" checked={l.guides} onChange={(e) => capture({ guides: e.target.checked })} />
          </label>
          <label>
            {t("自动精选", "Auto photos")}
            <input
              type="checkbox"
              checked={p.autoshot}
              onChange={(e) => {
                p.autoshot = e.target.checked;
                r.persist();
              }}
            />
          </label>
        </>
      )}
      {panel === 8 && (
        <>
          <p>
            {r.controls.keys.slice(0,4)} · {t("平移", "Move")} {r.controls.keys.slice(4,6)} · {t("下降 / 上升", "Down / up")}
          </p>
          <p>
            {r.controls.keys.slice(6)} · {t("旋转", "Yaw")} 1 2 3 · {t("驾驶模式", "Pilot mode")}
          </p>
          <p>
            V · {t("视角", "View")} P · {t("拍照", "Photo")} H · {t("隐藏界面", "Hide HUD")}
          </p>
          <p>
            {t("拖动右下摇杆起飞、平移，松开回中。自主飞行时拖动会切至辅助驾驶。",
              "Drag the stick to lift off and steer. Release to center. Dragging in Auto takes over in Assisted mode.")}
          </p>
          <p>
            Space · {t("暂停", "Pause")} R · {t("返航", "Home")} T · {t("起飞", "Launch")}
          </p>
          <p>
            {t(
              "单击选择目标，Shift 拖框探索，Ctrl 拖画航线，右键拖动驾驶。",
              "Click to select. Shift + drag to survey. Ctrl + drag a route. Right drag to steer.",
            )}
          </p>
          <p>
            {t("摇杆升降与转向 / 平移","Throttle and yaw / move")} · {r.controls.swap?t("右 / 左","Right / left"):t("左 / 右","Left / right")}
            <br/>{t("起飞或返航 / 手动 / 辅助 / 自主 / 暂停","Launch or return / Manual / Assisted / Auto / Pause")}
            <br/>{r.controls.buttons.map(i=>["A","B","X","Y","LB","RB","","","Back","Start","LS","RS","↑","↓","←","→"][i]).join(" / ")}
          </p>
          <button onClick={() => setFocus(!focus)}>{t("查看运行信息", "Diagnostics")}</button>
          {focus && (
            <p>
              <span data-testid="timing">{r.timing}</span><br/>
              120 Hz · {r.frame.seconds.toFixed(2)} s / {r.frame.wall.toFixed(2)} s · {r.frame.gaps} gaps ·{" "}
              {s.range.length} rays · {s.scan.toFixed(2)} s
              {!r.replay && <><br/>{t("数据帧延迟","Frame age")} {r.latencyMs.toFixed()} ms
              {" · "}{t("测距帧龄","Depth age")} {Math.max(0,s.t-s.scan).toFixed(2)} s</>}
              <br/>{t("本地策略样本","Local speed model")} {c.lessons.length}
              {" · "}{JSON.stringify(c.lessons).length} B · $0
              <br/>{navigator.onLine ? t("网络可用","Online") : t("离线，使用已缓存地图","Offline · cached maps only")}
              <br/>{typeof MediaRecorder === "undefined" ? t("不支持录制","Recording unavailable") : t("支持视频编码","Video encoder available")}
              <br/>{t("画质档位","Graphics tier")} {r.quality.current(l)+1}
              {free !== undefined && <> · {(free/1048576).toFixed()} MiB</>}
              <br/>{r.gamepad() ? t("已连接手柄","Controller ready") : t("未识别标准手柄","No standard controller")}
              <br/>{t("本地飞行独立于 PX4，工程任务请检查运行环境","Local flight runs independently of PX4. Check Runtime for engineering missions.")}
              {isDesktopRuntime() && !s.armed && !r.replay && <Link to="/desktop/setup">{t("检查工程运行环境","Check engineering setup")}</Link>}
              <button onClick={()=>capture({quality:0,adaptive:false,view:0,shot:0,fps:30})}>{t("切换省资源画质","Use low graphics")}</button>
            </p>
          )}
        </>
      )}
    </aside>
  );
}
