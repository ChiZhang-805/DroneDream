import { useEffect, useRef, useState } from "react";
import { download } from "./library";
import {placeName} from "./world/space";
import { recipe, title } from "./world/mind";
import { presets } from "./control/pilot";
import { actions, planLocally, itinerary, readTrip, shareTrip, type Itinerary } from "./control/missions";
import type { Session } from "./session";
import { skies, viewNames, views, weather } from "./view/camera";

export function Trips({ r, close }: {r: Session; close: () => void}) {
  const { w, prefs:p } = r;
  const { zh } = p.config;
  const t = (a:string,b:string) => zh ? a : b;
  const [trip,set] = useState<Itinerary>(() => r.importTour ?? ({steps:[], home:true, speed:5, hour:r.s.day,
    weather:p.config.weather,view:Math.min(7,p.lens.view)}));
  const [place,choose] = useState(w.places[0]?.en ?? "");
  const [action,select] = useState(0);
  const [words,write] = useState("");
  const task=useRef<AbortController>();
  const [busy,wait]=useState(false);
  useEffect(()=>()=>{task.current?.abort();task.current=undefined;},[]);
  const [note,tell] = useState("");
  const [preview,show] = useState(false);
  const [foreign,change]=useState<{id:string;raw:string}>();
  const saved = p.templates[w.map];
  const names = zh ? ["拍照","环绕","换角度重拍","途经","只观察"] : ["Photo","Orbit","Second angle","Pass by","Look only"];
  const label = (id:string) => {
    const place=w.places.find(q=>q.en===id);
    return place?placeName(place,zh):id;
  };
  const cancelDraft=()=>{
    task.current?.abort();task.current=undefined;wait(false);change(undefined);show(false);tell("");
  };
  const patch = (v:Partial<Itinerary>) => {
    cancelDraft();
    set({...trip,...v,...(v.steps ? {route:undefined}:{})});
  };
  const reorder = (at:number,to:number) => {
    if (!Number.isInteger(at) || !trip.steps[at] || to>=trip.steps.length) return;
    const steps = [...trip.steps];
    const [step] = steps.splice(at,1);
    if (to >= 0) steps.splice(to,0,step);
    patch({steps});
  };
  const start = () => {
    const job = itinerary(w,r.s,p.config,trip);
    if (job.cmd?.kind !== "go") {
      tell(job.notice ?? t("路线不可用","Route unavailable"));
      show(false);
      return;
    }
    if (!preview) {
      tell(job.cmd.stops.length + t(" 个航点 · ", " stops · ") +
        job.cmd.stops.filter(q => q.shot).length + t(" 次拍摄", " photos"));
      show(true);
      return;
    }
    r.send(job.cmd,()=>{
      if (trip.tuning) p.undo={style:p.config.style,tuning:p.config.tuning,lessons:p.config.lessons,descent:p.config.descent};
      r.config({...trip.gear,hour:trip.hour,cycle:false,weather:trip.weather,
        ...(trip.tuning ? {style:"Custom" as const,tuning:trip.tuning,lessons:[]} : {})});
      r.camera({...trip.lens,view:trip.view,shot:0});
      close();
    });
  };
  const count=trip.route?.length??trip.steps.length;
  return <details open={r.importTour ? true:undefined}>
    <summary>{t("编排航线","Build a tour")}</summary>
    {w.map!=="haining" && <>
      <button disabled={!r.drawn.length && !r.s.done.length && !r.s.stops.length} onClick={()=>{
        const route=r.drawn.length?r.drawn:[...r.s.done,...r.s.stops];
        if (route.length>128 || route.some(q=>q.action || q.reshoot)) {
          tell(t("特殊任务或超长航线无法导出","Special actions or more than 128 stops cannot be shared"));return;
        }
        cancelDraft();set({...trip,steps:[],route,home:r.drawn.length?true:r.s.goHome});
      }}>{t("采用手绘或本次航线","Use drawn or current route")}</button>
      {trip.route && <p>{trip.route.length} {t("个空间航点","spatial stops")} · {trip.route.filter(q=>q.shot).length} {t("次拍照","photos")}
        <button onClick={()=>patch({route:undefined})}>{t("移除","Remove")}</button></p>}
    </>}
    <div className="dd-row">
      <input maxLength={1000} aria-label={t("任务描述","Describe your tour")} value={words}
        placeholder={t("输入地点、动作和返航要求","Places, actions and return")}
        onChange={e=>{cancelDraft();write(e.target.value);}}/>
      <button disabled={busy || !words.trim() || r.s.armed || !!r.replay} onClick={async()=>{
        cancelDraft();
        const cancel=task.current=new AbortController();
        const timeout=window.setTimeout(()=>cancel.abort(),8000);
        wait(true);show(false);
        try {
          const result=await planLocally(w,r.s,p.config,words,trip,cancel.signal,r.inference);
          if(task.current!==cancel || r.s.armed || r.replay) return;
          if(result && !cancel.signal.aborted) {
            patch(result);tell(t("本地草稿，请核对地标、动作和返航要求","Local draft. Check landmarks, actions and return."));
          } else tell(t("无法完整转换，请按地标逐项添加","Could not convert every action. Add stops individually."));
        } finally {
          clearTimeout(timeout);
          if(task.current===cancel) wait(false);
        }
      }}>{busy?t("编排中","Planning"):t("生成草稿","Draft")}</button>
    </div>
    <div className="dd-row">
      <select aria-label={t("目的地","Place")} value={place} onChange={e=>choose(e.target.value)}>
        {w.places.map(q => <option key={q.en} value={q.en}>{label(q.en)}</option>)}
      </select>
      <select aria-label={t("动作","Action")} value={action} onChange={e=>select(+e.target.value)}>
        {names.map((name,i)=><option key={name} value={i}>{name}</option>)}
      </select>
      <button disabled={!place || trip.steps.length>=10}
        onClick={()=>patch({steps:[...trip.steps,{place,action:actions[action]}]})}>{t("添加","Add")}</button>
    </div>
    {trip.steps.map((step,i)=><div className="dd-row" key={i}
      draggable onDragStart={e=>e.dataTransfer.setData("application/x-dronedream-stop",String(i))}
      onDragOver={e=>e.preventDefault()} onDrop={e=>{
        e.preventDefault();
        const src=e.dataTransfer.getData("application/x-dronedream-stop");
        if (/^[0-9]$/.test(src)) reorder(Number(src),i);
      }}>
      <span>{i+1}. {label(step.place)} · {names[actions.indexOf(step.action)]}
        {!!step.count && " ×"+step.count}{step.side && t(" · 侧面"," · side")}
        {step.action!=="orbit" && <label>{t("停留秒数","Dwell (s)")}
          <input type="number" min={0} max={90} value={step.dwell??0} onChange={e=>{
            const dwell=Math.min(90,Math.max(0,Number(e.target.value)||0));
            patch({steps:trip.steps.map((x,k)=>k===i?{...x,dwell}:x)});
          }}/></label>}
      </span>
      <button aria-label={t("上移","Move up")} disabled={!i} onClick={()=>reorder(i,i-1)}>↑</button>
      <button aria-label={t("下移","Move down")} disabled={i===trip.steps.length-1} onClick={()=>reorder(i,i+1)}>↓</button>
      <button aria-label={t("移除","Remove")} onClick={()=>reorder(i,-1)}>×</button>
    </div>)}
    <label>{t("包含机型、驾驶参数与镜头","Include aircraft, tuning and lens")}
      <input type="checkbox" checked={!!trip.kit} onChange={e=>{
        const {fov,zoom,pitch,pan}=p.lens;
        const tuning=p.config.style==="Custom"?p.config.tuning:presets[p.config.style];
        patch(e.target.checked?{kit:p.config.kit,gear:{optic:p.config.optic,mount:p.config.mount,sensor:p.config.sensor},tuning:[...tuning],lens:{fov,zoom,pitch,pan:((pan%360+540)%360)-180}}
          :{kit:undefined,gear:undefined,tuning:undefined,lens:undefined});
      }}/>
    </label>
    {(trip.kit || trip.tuning || trip.lens) && <small>
      {trip.kit} {trip.tuning?.join(" / ")} {trip.lens && trip.lens.fov+"° · "+trip.lens.zoom+"×"}
      {trip.tuning && t(" · 确认后应用，可在飞行学校撤销"," · Applies on launch. Undo in Flight School.")}
    </small>}
    <label>{t("返航降落","Return and land")}<input type="checkbox" checked={trip.home}
      onChange={e=>patch({home:e.target.checked})}/></label>
    <label>{trip.speed} m/s<input type="range" min="1" max="14" step=".5" value={trip.speed}
      onChange={e=>patch({speed:+e.target.value})}/></label>
    <label>{trip.hour.toFixed(1)} h<input type="range" min="0" max="23.9" step=".1" value={trip.hour}
      onChange={e=>patch({hour:+e.target.value})}/></label>
    <div className="dd-row">
      <select aria-label={t("镜头","Camera")} value={trip.view} onChange={e=>patch({view:+e.target.value})}>
        {(zh ? viewNames : views).slice(0,8).map((name,i)=><option key={name} value={i}>{name}</option>)}
      </select>
      <select aria-label={t("天气","Weather")} value={trip.weather} onChange={e=>patch({weather:e.target.value})}>
        {weather.map((name,i)=><option key={name} value={name}>{zh ? skies[i] : name}</option>)}
      </select>
    </div>
    <div className="dd-row">
      <button className="dd-primary" disabled={busy || !count || r.s.paused || r.s.armed || r.s.crash || !!r.replay}
        onClick={start}>{preview ? t("确认起飞","Confirm launch") : t("预检","Preview")}</button>
      <button disabled={!count || saved.length>=24} onClick={()=>{
        saved.push(trip); r.persist(); tell(t("已存为模板","Template saved"));
      }}>{t("保存模板","Save tour")}</button>
    </div>
    {w.map !== "haining" && <>
      <button disabled={!count} onClick={()=>{
        const text = shareTrip(trip,w);
        if (text) download(new Blob([text],{type:"application/json"}),"DroneDream.json");
        else tell(t("检查航点、机型和镜头设置","Check stops, aircraft and lens settings"));
      }}>{t("导出公开地图航线","Export public tour")}</button>
      <label>{t("导入预览","Import for preview")}<input type="file" accept=".json,application/json" onChange={async e=>{
        const file = e.currentTarget.files?.[0];
        e.currentTarget.value="";
        if (!file) return;
        cancelDraft();
        const token=task.current=new AbortController();
        wait(true);
        const raw=file.size<=65536 ? await file.text().catch(()=>"") : "";
        if(task.current!==token || token.signal.aborted) return;
        wait(false);
        const data=readTrip(raw,w);
        change(undefined);
        if(!data) {
          try {
            const payload=JSON.parse(raw);
            if(payload?.format==="DroneDream.tour" && typeof payload.map==="string" &&
              payload.map!==w.map && recipe(payload.map)) {
              change({id:payload.map,raw});tell("");show(false);return;
            }
          } catch { /* Show the format hint below. */ }
        }
        show(false);
        if (data) {set(data);tell("");}
        else tell(t("请使用本地图的小型航线文件","Expected a small tour for this map"));
      }}/></label>
    </>}
    {foreign && <button disabled={r.s.armed || !!r.rec || !!r.replay} onClick={()=>{
      r.changeWorld?.(foreign.id,foreign.raw);
    }}>{t("打开生成场景并预检","Open generated world for preview")} · {title(foreign.id)?.[zh?2:1]}</button>}
    {note && <p role="status">{note}</p>}
    {saved.map((x,i)=><div className="dd-row" key={i}>
      <button onClick={()=>{cancelDraft();set(x);}}>{x.route?x.route.length+t(" 个航点"," stops"):x.steps.map(q=>label(q.place)).join(" → ")}</button>
      <button aria-label={t("移除模板","Remove template")} onClick={()=>{saved.splice(i,1); r.persist();}}>×</button>
    </div>)}
  </details>;
}
