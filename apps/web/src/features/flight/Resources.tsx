import {driving,location} from "./control/scout";
import {language} from "./control/missions";
import {cameras} from "./view/vision";
import {ecology} from "./world/terrain";
import geology from "./models/geology.json";
import habitat from "./models/habitat.json";
import nature from "./models/nature.json";
import {habitatAt,planning} from "./world/atlas";
import {appearance} from "./world/appearance";
import {relief} from "./world/landscape";
import { sculptorStatus } from "./world/neural";
import { useEffect,useState,useRef } from "react";
import {Link} from "react-router-dom";
import {flightModels,flightSuggestion,modelLibrary,localSculptor,type ModelPack,type ModelAction,type FlightModel,getEnginePackStatus,isDesktopRuntime,probeRuntimeStatus,probeSystemPrerequisites,
  type RuntimeStatusReport,type SystemPrerequisiteReport} from "../../desktop/bridge";
import {occupied,type Entry} from "./library";
import {maps,offline,offlineSupported} from "./world/load";
import type {Session} from "./session";

// Only the model library imports every family. The worker and renderer
// independently import the models they execute.
function checkBundled(){
  return [
    {zh:"三维世界",en:"3D world",nets:Object.values({...planning,...relief,...appearance,...ecology})},
    {zh:"任务语言",en:"Instructions",nets:Object.values(language)},
    {zh:"视觉感知",en:"Vision",nets:Object.values(cameras).flat()},
    {zh:"定位",en:"Localization",nets:Object.values(location)},
    {zh:"飞行控制",en:"Flight control",nets:Object.values(driving)}
  ].map(({zh,en,nets})=>{
    const results=nets.map(net=>net.inspect());
    return {zh,en,results,ok:results.length>0 && results.every(m=>m.ok)};
  });
}

export function Habitat({zh,sample}:{zh:boolean;sample:NonNullable<ReturnType<typeof habitatAt>>}){
  const t=(a:string,b:string)=>zh?a:b;
  const {prior,site}=sample;
  const names={trees:t("林地","Trees"),open:t("开阔地","Open ground"),crop:t("农田","Crops"),
    rock:t("裸地","Bare ground"),ice:t("冰雪","Snow and ice"),built:t("建筑","Buildings"),water:t("水域","Water")};
  const reasons={
    cover:t("这个世界未启用林木生长","Tree growth is disabled for this world"),
    launch:t("起降通道需要留空","The launch corridor needs clearance"),
    edge:t("地块边缘没有足够的树冠空间","No crown clearance at the tile edge"),
    slope:t("周围坡面过陡，树根难以支撑","Surrounding slopes are too steep for roots"),
    crop:t("保留耕地","Reserved for crops"),water:t("保留水面与河岸","Water and banks stay clear"),
    habitat:t("当地植被适宜度过低","Local growing conditions are poor")
  };
  const rank=(Object.keys(prior) as (keyof typeof prior)[]).sort((a,b)=>prior[b]-prior[a]);
  const estimated=(p:number)=>p>=.995?">99%":Math.round(p*100)+"%";
  return <>
    <p>{t("邻近地表推测","Neighbourhood estimate")} · {rank.slice(0,2).filter(k=>prior[k]>=.005)
      .map(k=>names[k]+" "+estimated(prior[k])).join(" · ")}</p>
    {site && <p>{site.veto?reasons[site.veto]:
      t("树木候选通过初筛的概率","Tree candidate screening probability")+" "+Math.round(100*site.chance)+"%"}</p>}
    <small>{t("这是生成时的估计。树木还要避让航道与其他树冠。","Generation estimates only. Trees also need clearance from flight paths and other crowns.")}</small>
  </>;
}

export function Bundled({zh}:{zh:boolean}){
  const [groups]=useState(checkBundled);
  return <>
    <p>{zh?"就绪":"Ready"} · {groups.filter(group=>group.ok).length}/{groups.length}</p>
    {groups.map(group=><details key={group.en}>
      <summary>{zh?group.zh:group.en} · {group.results.filter(m=>m.ok).length}/{group.results.length}
        {!group.ok && (zh?" · 请修复安装":" · Repair installation")}</summary>
      {group.results.map(m=><p key={m.label[1]}>{m.label[zh?0:1]} · {m.ok?
        m.count.toLocaleString()+(zh?" 个网络参数":" network parameters"):(zh?"检查失败":"Check failed")}</p>)}
      {group.en==="3D world" && <>
        <small>{geology.credit} · {habitat.source}</small>
        <small>{zh?"树冠和步态统计来源":"Crown and gait statistics"} · {nature.sources.join(" · ")}</small>
      </>}
    </details>)}
    <small>{zh?"已检查网络维度、配套数据和试算结果。实际参与情况见回放记录。":
      "Checked shapes, supporting data and test inference. See each replay for flight activity."}</small>
  </>;
}

const size=(n?:number)=>n===undefined?"—":n>=1073741824?(n/1073741824).toFixed(2)+" GiB":
  n>=1048576?(n/1048576).toFixed(1)+" MiB":Math.ceil(n/1024)+" KiB";
export function Resources({r,entries}:{r:Session;entries:Entry[]}) {
  const [inspect,showHabitat]=useState(false);
  const atlas=r.w.field.atlas;
  const sample=inspect && atlas?habitatAt(atlas,r.s.p.x,r.s.p.y):undefined;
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
    {atlas?.design.ecotone && <details onToggle={event=>showHabitat(event.currentTarget.open)}>
      <summary>{t("为什么这里会这样生成？","What shaped this spot?")}</summary>
      {sample && <Habitat zh={zh} sample={sample}/>}
    </details>}
    <details>
      <summary>{t("随应用安装的本地模型","Bundled offline models")}</summary>
      <Bundled zh={zh}/>
      <small>{t("山体训练数据来自美国地质调查局，经 Terrain Tiles 提供。","Terrain data courtesy of the U.S. Geological Survey via Terrain Tiles.")}</small>
      <p>{t("本地生成世界","Local worlds")} · {r.prefs.worlds.length} · {t("测距记忆","Survey memories")} · {Object.keys(r.prefs.surveys).length}</p>
      <button disabled={s.armed||!!r.replay} onClick={()=>{r.allowExpansion(false);r.sync({...r.frame});}}>
        {t("停止后台生成，保留已有世界","Stop generation and keep worlds")}</button>
    </details>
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
      {sculptor.translator && t(" · 中文翻译"," · Chinese translation")}{sculptor.surface && t(" · 表面修复"," · Surface refinement")}
      {sculptor.vision && t(" · 看图识别"," · Visual search")}{sculptor.routed && " · MoE"}
      {sculptor.detail && !sculptor.routed && t(" · 薄壁细节增强"," · Thin surface detail")}</small>}
    {desktop && <div>
      <Library r={r} system={system}/>
      <p>{t("世界与任务草稿","World & mission drafts")} · {r.local.model?.name??t("设备端自动选择","On-device default")} · $0</p>
      <small>{t("也可以选用已载入的本机 Ollama 模型。仅在当前飞行页面使用。","You can also use a loaded local Ollama model for this flight page.")}</small>
      <div className="dd-row">
        <button disabled={checking || s.armed || !!r.replay} onClick={async()=>{
          check(true);
          try {
            const rows=await flightModels();
            list(rows);
            if(!r.local.model?.pack && !rows.some(m=>m.digest===r.local.model?.digest && m.name===r.local.model.name)) r.local.model=undefined;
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

// The desktop host owns transfers across page changes. Poll only while visible.
function Library({r,system}:{r:Session;system?:SystemPrerequisiteReport}){
  const [rows,show]=useState<ModelPack[]>([]);
  const [open,toggle]=useState(false);
  const [note,say]=useState("");
  const [pending,set]=useState("");
  const [confirm,ask]=useState("");
  const [cpu,prefer]=useState(false);
  const revision=useRef(0);
  const zh=r.prefs.config.zh;
  const t=(a:string,b:string)=>zh?a:b;
  const locked=r.s.armed||!!r.replay||r.aborted;
  const ready=(id:string)=>rows.some(m=>m.id===id&&m.installed);
  const hardware=system?.memory?.availableBytes;
  const low=hardware!==undefined && hardware<6*1024**3;
  const roles:Record<string,string>={
    language:t("任务和世界草稿","Mission & world drafts"),vision:t("看图和规划","Images & planning"),
    engine:t("本地语言引擎","Local inference engine"),shapes:t("三维生成","3D generation"),
    translator:t("中文描述翻译","Translate Chinese prompts"),clip:t("三维候选筛选","3D candidate scoring")
  };
  useEffect(()=>{
    if(!open)return;
    let alive=true,timer:number;
    const refresh=async()=>{
      const key=revision.current;
      try{
        const list=await modelLibrary();
        if(alive&&key===revision.current)show(list);
      }catch{if(alive)say(zh?"当前桌面版本无法读取模型库":"Model library unavailable in this desktop build");}
      if(alive)timer=window.setTimeout(refresh,1200);
    };
    void refresh();
    return ()=>{alive=false;clearTimeout(timer);};
  },[open,zh]);
  const act=async(m:ModelPack,action:ModelAction)=>{
    if(locked&&action!=="pause")return;
    if(action==="remove" && confirm!==m.id){ask(m.id);return;}
    ask("");say("");
    const key=++revision.current;
    if(action!=="pause")set(m.id);
    try{
      const list=await modelLibrary(m.id,action);
      if(key===revision.current){
        show(list);
        if(action==="remove" && (r.local.model?.pack===m.id||m.id==="engine"&&r.local.model?.pack))r.local.model=undefined;
        say(action==="pause"?t("已请求暂停","Pausing"):action==="remove"||action==="cancel"?t("已移除","Removed"):t("文件校验通过","Files verified"));
      }
    }catch(e){
      if(key===revision.current)say(String(e).includes("paused")?t("已暂停","Paused"):
        String(e).includes("in use")?t("模型正在使用，请先停止生成或等待任务结束","Model in use. Stop generation or wait for the task."):
        t("未完成，请检查文件、网络或可用空间。可继续下载。","Check files, network and free space. Downloads can resume."));
    }finally{if(action!=="pause")set("");}
  };
  const run=async(start:boolean)=>{
    set("sculpt");say(start?t("正在加载三维模型…","Loading 3D models…"):"");
    try{
      await localSculptor(start,cpu);
      say(start?t("本地三维生成已就绪","3D generator ready"):t("已释放本应用的生成器","Generator released"));
    }catch(e){
      say(String(e).includes("python")?t("需配置 DRONEDREAM_SCULPTOR，指向装有三维推理依赖的 Python。","Set DRONEDREAM_SCULPTOR to a Python environment with 3D dependencies."):
        t("无法启动，请检查环境或尝试 CPU","Check the environment or try CPU mode."));
    }finally{set("");}
  };
  const describe=async()=>{
    const model=r.local.model;
    if(locked||model?.pack!=="vision")return;
    set("picture");say(t("正在本机分析当前视角…","Analysing this view locally…"));
    try{
      const el=document.createElement("canvas");
      el.width=640;el.height=Math.round(640*r.canvas.height/r.canvas.width);
      r.view.draw(r.s,r.prefs.config,r.prefs.lens);
      el.getContext("2d")!.drawImage(r.canvas,0,0,el.width,el.height);
      const result=await flightSuggestion(model,
        'Return JSON with one field "caption". Describe only the visible scenery in one sentence in '+(zh?"Chinese":"English"),
        false,el.toDataURL("image/jpeg",.88));
      const caption=JSON.parse(result).caption;
      if(typeof caption!=="string"||!caption.trim())throw Error();
      if(!r.aborted && !r.s.armed && r.local.model===model)say(caption.slice(0,300));
    }catch{say(t("无法辨认这个画面","Could not describe this view"));}
    finally{set("");}
  };
  return <details onToggle={e=>toggle(e.currentTarget.open)}>
    <summary>{t("模型与资源","Model library")}</summary>
    <small>{t("下载到此电脑，所有版本共享。只有点击下载才会连接 Hugging Face 或 GitHub。导入时选择包含原始文件的文件夹。","Shared by desktop editions. Downloads contact Hugging Face or GitHub only on request. Import an original model folder.")}</small>
    {hardware!=null && <p>{low?t("可用内存偏低，推荐内置模型","Low free memory. Use the built-in models."):t("可尝试本地语言模型","Local language model recommended")}</p>}
    {rows.map(m=>{
      const draft=m.id==="language"||m.id==="vision";
      const busy=locked||!!pending||m.busy;
      return <details key={m.id}>
        <summary>{roles[m.id]} · {m.busy?t("下载中","Working"):m.installed?t("已安装","Installed"):m.update?t("可更新","Update"):size(m.total)}</summary>
        <small>{m.name} · {size(m.total)}{m.id==="translator"?" · CC BY 4.0":""}</small>
        {(m.received>0||m.busy)&&<p><progress value={m.received} max={m.total}/> {size(m.received)} / {size(m.total)}</p>}
        <div className="dd-row">
          {m.busy?<button onClick={()=>void act(m,"pause")}>{t("暂停","Pause")}</button>:<>
            <button disabled={busy} onClick={()=>void act(m,"download")}>{m.received?t("继续","Resume"):m.installed?t("修复","Repair"):t("下载","Download")}</button>
            {!m.installed&&<button disabled={busy} onClick={()=>void act(m,"import")}>{t("导入","Import")}</button>}
            {!!m.received&&<button disabled={busy} onClick={()=>void act(m,"cancel")}>{t("取消下载","Discard partial")}</button>}
            {m.installed&&<button disabled={busy} onClick={()=>void act(m,"verify")}>{t("校验","Verify")}</button>}
            {(m.installed||m.update)&&<button disabled={busy} onClick={()=>void act(m,"remove")}>{confirm===m.id?t("确认从所有版本移除","Remove across editions?"):t("移除","Remove")}</button>}
            {confirm===m.id&&<button onClick={()=>ask("")}>{t("保留","Keep")}</button>}
          </>}
        </div>
        {draft&&(!ready("engine")?<small>{t("还需要本地语言引擎","Requires local inference engine")}</small>:
          m.installed&&<button disabled={busy} aria-pressed={r.local.model?.pack===m.id} onClick={()=>{
            r.local.model={name:m.name,digest:m.digest,size:m.total,vram:0,pack:m.id};
            say(t("已选用本机模型","Local model selected"));show(rows.slice());
          }}>{t("用于本机草稿","Use for local drafts")}</button>)}
        {m.id==="vision"&&r.local.model?.pack==="vision"&&<button disabled={busy} onClick={describe}>{t("在本机描述当前画面","Describe this view locally")}</button>}
        {m.id==="shapes"&&m.installed&&<>
          <label><input type="checkbox" disabled={busy} checked={cpu} onChange={e=>prefer(e.target.checked)}/> CPU</label>
          <button disabled={busy} onClick={()=>void run(true)}>{t("启动生成器","Start generator")}</button>
          <button disabled={busy} onClick={()=>void run(false)}>{t("释放内存","Unload")}</button>
        </>}
      </details>;
    })}
    <p role="status">{note}</p>
  </details>;
}
