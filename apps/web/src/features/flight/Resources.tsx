import { sculptorStatus } from "./world/neural";
import { useState } from "react";
import {Link} from "react-router-dom";
import {flightModels,type FlightModel,getEnginePackStatus,isDesktopRuntime,probeRuntimeStatus,probeSystemPrerequisites,
  type RuntimeStatusReport,type SystemPrerequisiteReport} from "../../desktop/bridge";
import {occupied,type Entry} from "./library";
import {maps,offline,offlineSupported} from "./world/load";
import type {Session} from "./session";

const size=(n?:number)=>n===undefined?"—":n>=1073741824?(n/1073741824).toFixed(2)+" GiB":
  n>=1048576?(n/1048576).toFixed(1)+" MiB":Math.ceil(n/1024)+" KiB";
export function Resources({r,entries}:{r:Session;entries:Entry[]}) {
  const [runtime,report]=useState<RuntimeStatusReport>();
  const [system,device]=useState<SystemPrerequisiteReport>();
  const [engine,status]=useState<string>();
  const [packs,cache]=useState<number[]>();
  const [models,list]=useState<FlightModel[]>();
  const [checking,check]=useState(false);
  const [probing,probe]=useState(false);
  const [sculptor,show]=useState<Awaited<ReturnType<typeof sculptorStatus>>|null>();
  const [busy,setBusy]=useState(false);
  const [error,fail]=useState(false);
  const [free,remaining]=useState<number>();
  const zh=r.prefs.config.zh;
  const t=(a:string,b:string)=>zh?a:b;
  const desktop=isDesktopRuntime();
  const scan=async()=>{
    setBusy(true);fail(false);
    try {
      const estimate=await navigator.storage?.estimate?.().catch(()=>undefined);
      remaining(estimate?.quota===undefined?undefined:estimate.quota-(estimate.usage??0));
      if(offlineSupported()) {
        const totals=[0,0];
        for(const [key] of maps) totals[0]+=await offline(key,"read");
        for(const key of ["lidar","depth","gimbal"]) totals[1]+=await offline(key,"read");
        cache(totals);
      }
      if(!desktop || r.s.armed || r.replay) return;
      const [a,b,c]=await Promise.allSettled([probeSystemPrerequisites(),probeRuntimeStatus(),getEnginePackStatus()]);
      device(a.status==="fulfilled"?a.value:undefined);
      report(b.status==="fulfilled"?b.value:undefined);
      status(c.status==="fulfilled" ? !c.value.supported?t("需升级 Runtime","Upgrade Runtime"):
        c.value.updateRequired || c.value.startupRequired?t("待安装或更新","Install or update"):t("已就绪","Ready"):undefined);
      fail([a,b,c].some(x=>x.status==="rejected"));
    } catch {fail(true);}
    finally {setBusy(false);}
  };
  const {s}=r;
  const drive=runtime?.dataRoot?.replace(/^\\\\\?\\/,"").slice(0,2).toUpperCase();
  const disk=system?.disks.find(d=>d.drive.slice(0,2).toUpperCase()===drive);
  return <details>
    <summary>{t("资源与恢复","Resources & recovery")}</summary>
    <p>{t("照片","Photos")} · {size(occupied(entries.filter(e=>e.kind==="photo")))}<br/>
      {t("飞行记录","Flights")} · {size(occupied(entries.filter(e=>e.kind!=="photo")))}<br/>
      {t("地图碰撞网格（内存）","Collision grid in memory")} · {size(r.w.field.cells.byteLength)}<br/>
      {t("本地驾驶样本","Local policy samples")} · {size(new Blob([JSON.stringify(r.prefs.config.lessons)]).size)} · $0<br/>
      {t("画质建议","Recommended tier")} · {r.quality.recommended===undefined?"—":r.quality.recommended+1}
      {r.quality.recommended!==undefined && <button onClick={()=>r.camera({adaptive:true,quality:r.quality.recommended!})}>{t("采用","Apply")}</button>}
    </p>
    <button disabled={probing || s.armed || !!r.replay} onClick={async()=>{
      probe(true);
      try {show(await sculptorStatus()??null);}finally{probe(false);}
    }}>{probing?t("检测中","Checking"):t("检测本机三维生成","Check local 3D generation")}</button>
    {sculptor===null && <small>{t("未检测到可报告状态的生成器。内置地形和驾驶模型可离线使用。","No generator reported its status. Built-in terrain and flight models work offline.")}</small>}
    {sculptor && <small>Shap-E · {sculptor.device.toUpperCase()} · {sculptor.busy?t("生成中","Busy"):t("可用","Available")}
      {sculptor.translator && t(" · 中文翻译"," · Chinese translation")}{sculptor.surface && t(" · 表面修复"," · Surface refinement")}</small>}
    {desktop && <div>
      <p>{t("世界与任务草稿","World & mission drafts")} · {r.local.model?.name??t("设备端自动选择","On-device default")} · $0</p>
      <small>{t("只列出已载入的本地模型。选择后，草稿文字与可用地标会交给本机 Ollama。关闭飞行页后恢复默认。","Only resident models. Selecting one sends draft text and place names to local Ollama until you leave Flight.")}</small>
      <div className="dd-row">
        <button disabled={checking || s.armed || !!r.replay} onClick={async()=>{
          check(true);
          try {
            const rows=await flightModels();
            list(rows);
            if(!rows.some(m=>m.digest===r.local.model?.digest && m.name===r.local.model.name)) r.local.model=undefined;
          } catch {list([]);}
          finally {check(false);}
        }}>{checking?t("查询中","Checking"):t("查看本机模型","List loaded models")}</button>
        {r.local.model && <button onClick={()=>{r.local.model=undefined;list(models?.slice());}}>{t("恢复默认","Use default")}</button>}
      </div>
      {models?.length===0 && <small>{t("未发现可用模型，可继续使用内置离线驾驶。","No local model found. Built-in offline driving is available.")}</small>}
      {models?.map(m=><button key={m.name} disabled={s.armed || !!r.replay} aria-pressed={r.local.model?.name===m.name}
        onClick={()=>{r.local.model=m;list(models.slice());}}>{m.name} · {size(m.size)} · VRAM {size(m.vram)}</button>)}
    </div>}
    <button onClick={scan} disabled={busy || s.armed || !!r.replay}>{busy?t("读取中","Checking"):t("检查环境和存储","Inspect environment & storage")}</button>
    {packs && <p>{t("地图缓存","Map cache")} · {size(packs[0])}<br/>{t("机型缓存","Aircraft cache")} · {size(packs[1])}
      <br/>{t("可在探索中逐项移除离线包。","Manage offline copies in Explore.")}</p>}
    {free!==undefined && <p>{t("本地存储额度剩余","Local quota remaining")} · {size(free)}
      {free<64*1048576 && t(" · 请在相册导出并移除不需要的作品"," · Export and review old gallery items")}</p>}
    {r.disconnected && <button onClick={()=>r.reconnect()}>{t("恢复飞行线程","Reconnect worker")}</button>}
    {s.dropoutUntil>0 && <p>{t("等待连续测距恢复","Waiting for depth recovery")} · {s.freshScans}/3</p>}
    {r.opticsFailed && <button onClick={()=>{r.opticsFailed=false;}}>{t("重试机载视觉","Retry optics")}</button>}
    {!navigator.onLine && <p>{t("已离线，使用本地地图、生成场景与本机模型","Offline. Use stored or generated worlds and local models.")}</p>}
    {system && <>
      <p>{system.windows?.caption} · {t("可用内存","Free memory")} {size(system.memory?.availableBytes)}
        {system.gpus.map((g,i)=><span key={i}><br/>{g.name} · {size(g.adapterRamBytes??undefined)}</span>)}</p>
      {(!system.gpus.length || system.gpus.every(g=>g.adapterRamBytes!=null && g.adapterRamBytes<2147483648)) &&
        <button onClick={()=>r.camera({adaptive:true,quality:0,fps:30})}>{t("显存有限或未知，切换轻量画质","Limited or unknown VRAM. Use low graphics")}</button>}
      {!system.wsl.executableAvailable && <p>{t("工程模式需要 Windows 的 WSL 组件","Enable WSL for engineering mode")}</p>}
    </>}
    {engine && <p>{t("引擎包","Engine pack")} · {engine}</p>}
    {runtime && <>
      <p>Runtime · {runtime.ready?t("可用","Ready"):runtime.installed?t("需检查","Check setup"):t("未安装","Not installed")}
        <br/>{t("虚拟磁盘文件长度","Virtual disk file length")} · {size(runtime.imageBytes)}
        {drive && <><br/>{drive} · {disk?size(disk.freeBytes)+t(" 可用"," free"):t("检查所在盘是否挂载","Check drive mount")}</>}
      </p>
      {runtime.components.filter(c=>c.status!=="ready").map(c=><p key={c.id}>{c.label} · {c.status}</p>)}
      {runtime.diagnostics.some(d=>/plugin|mount|mismatch|missing/i.test(d)) &&
        <p>{t("检查插件、挂载和引擎版本后再启动工程任务。","Check plugins, mounts and engine compatibility before an engineering mission.")}</p>}
    </>}
    {error && <p>{t("部分信息不可用，稍后重试或打开运行环境管理器。","Some checks failed. Retry or open setup.")}</p>}
    {desktop && !s.armed && !r.replay && <Link to="/desktop/setup">{t("管理或修复工程环境","Manage or repair Runtime")}</Link>}
  </details>;
}
