import { compareFrame, imageDepth, recognize, type Vision } from "./view/vision";
import {score} from "./view/replay";
import type { Lens } from "./view/camera";
import type { Config, State } from "./control/pilot";
import {isVisual,identifySite,type Point,type Viewpoint} from "./world/space";

export type Sample = Pick<
  State,
  | "p"
  | "v"
  | "a"
  | "t"
  | "yaw"
  | "speed"
  | "phase"
  | "route"
  | "stops"
  | "mode"
  | "energy"
  | "range"
  | "actors"
  | "day"
  | "light"
  | "sight"
  | "reason"
  | "armed"
  | "message"
  | "length"
  | "flight"
> & { wet?:number; snow?:number; vision?:State["vision"]; fix?:State["fix"]; policy?:State["policy"]; weather?:string; shirts?:Config["shirts"]; checkpoint?: State; settings?: Config; photoScore?:number };
// Keep a small, immutable summary in the gallery index. Older replays
// have no counters. Do not infer participation from an installed model.
function activity(s:State) {
  const {flight,length,visionUpdates,visualControl,alignments,corrections,
    riskSamples,riskAdjustments,languageAdjustments,clockGaps}=s;
  return {flight,length,visionUpdates,visualControl,alignments,corrections,
    riskSamples,riskAdjustments,languageAdjustments,clockGaps};
}
export type Entry = {
  key: string;
  asset?:string;
  note?:string;
  viewpoint?:Viewpoint;
  compareWith?:string;
  map: string;
  stamp: number;
  size: number;
  config: Config;
  lens: Lens;
  p: Point;
  label: string;
  height: number;
  kind: "photo" | "track" | "save";
  quality?: number;
  yaw?: number;
  look?: Point;
  coverage?:number;
  rendered?:{name:string;hits:number;depth?:number[]};
  metrics?: ReturnType<typeof analyze>;
  subject?:Vision;
  score?: number;
  frames?: CameraKey[];
  session?: string;
  airborne?: boolean;
  place?: string;
  time?: number;
  outcome?: string;
  reviews?: number;
  activity?: ReturnType<typeof activity>;
  error?: number;
  events?: State["events"];
};
export function photoLabel(e:Entry) {
  // Earlier photos used the internal site key as their title. Only a
  // verified in-frame label can replace that placeholder in the gallery.
  return e.kind==="photo" && e.rendered?.hits && /^Landmark [0-9]+$/.test(e.label)
    ? e.rendered.name : e.label;
}
export type CameraKey = { fov?:number; t: number; view: number; pan: number; pitch: number; zoom: number; distance: number; lift: number };
export type RecordData = Entry & { blob?: Blob; track?: Sample[]; state?: State };
export function sample(s: State): Sample {
  const {
    p,
    v,
    a,
    t,
    yaw,
    speed,
    phase,
    route,
    stops,
    mode,
    energy,
    range,
    actors,
    day,
    light,
    sight,
    reason,
    armed,
    message,
    length,
    flight,
  } = s;
  return {
    p,v,a,t,yaw,speed,phase,route,stops,mode,energy,range,actors,day,light,
    sight,reason,armed,message,length,flight,wet:s.wet,snow:s.snow,vision:s.vision,fix:s.fix,policy:s.policy,
  };
}
export const budgets=[192,512,1024,2048];
export function allowance() {
  try {
    const value=Number(localStorage.getItem("DroneDream.gallery"));
    if (budgets.includes(value)) return value*1048576;
  } catch { /* Storage may be disabled. Keep the conservative default. */ }
  return budgets[0]*1048576;
}
export function setBudget(mib:number) {
  if (!budgets.includes(mib)) return false;
  try {
    localStorage.setItem("DroneDream.gallery",String(mib));
    return true;
  } catch { return false; }
}
let store: Promise<IDBDatabase> | undefined;
function database() {
  return (store ??= new Promise((resolve, reject) => {
    const req = indexedDB.open("DroneDream Flight");
    req.onupgradeneeded = () => {
      req.result.createObjectStore("index", { keyPath: "key" });
      req.result.createObjectStore("items", { keyPath: "key" });
    };
    req.onerror = () => {store=undefined;reject(req.error);};
    req.onsuccess = () => {
      const db=req.result;
      db.onversionchange=()=>{db.close();store=undefined;};
      db.onclose=()=>{store=undefined;};
      resolve(db);
    };
  }));
}
function read<T>(req: IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
export async function entries(): Promise<Entry[]> {
  const db = await database();
  return (await read<Entry[]>(db.transaction("index").objectStore("index").getAll())).sort(
    (a, b) => b.stamp - a.stamp,
  );
}
// Legacy photos have the digest as their key. New shots keep a separate
// receipt per sortie and share the bytes via the same content address.
export function occupied(entries:Entry[]) {
  const seen=new Set<string>();
  let bytes=0;
  for (const e of entries) {
    const key=e.asset??e.key;
    if (!seen.has(key)) bytes+=e.size;
    seen.add(key);
  }
  return bytes;
}
export async function item(key: string) {
  const db = await database();
  const items=db.transaction("items").objectStore("items");
  const row=await read<RecordData | undefined>(items.get(key));
  if (row?.asset) {
    const image=await read<{blob:Blob}|undefined>(items.get(row.asset));
    if (image) row.blob=image.blob;
  }
  return row;
}
export async function annotate(key:string,note:string) {
  const db=await database();
  return new Promise<void>((resolve,reject)=>{
    const tx=db.transaction(["items","index"],"readwrite");
    tx.oncomplete=()=>resolve();
    tx.onabort=()=>reject(tx.error??new Error("Photo unavailable"));
    for (const name of ["index","items"]) {
      const table=tx.objectStore(name);
      const prior=table.get(key);
      prior.onsuccess=()=>{
        if (prior.result?.kind!=="photo") {tx.abort();return;}
        table.put({...prior.result,note:note.trim().slice(0,120)});
      };
    }
  });
}
export async function write(data: RecordData | string) {
  const db = await database();
  return new Promise<void>((resolve, reject) => {
    const tx = db.transaction(["items", "index"], "readwrite"),
      idx = tx.objectStore("index"),
      items = tx.objectStore("items");
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error ?? Error("Storage full"));
    const query = idx.getAll();
    query.onsuccess = () => {
      const key=typeof data==="string" ? data : data.key;
      const rows:Entry[]=query.result;
      const rest=rows.filter(e=>e.key!==key);
      if (typeof data==="string") {
        const entry=rows.find(e=>e.key===key);
        if (!entry) return;
        const digest=entry.asset??key;
        idx.delete(key);
        if (digest!==key) items.delete(key);
        if (!rest.some(e=>(e.asset??e.key)===digest)) items.delete(digest);
        else if (digest===key) {
          // The last legacy receipt is gone but another shot still needs its pixels.
          const prior=items.get(key);
          prior.onsuccess=()=>{if (prior.result?.blob) items.put({key,blob:prior.result.blob});};
        }
        return;
      }
      if (occupied([...rest,data])>allowance()) {
        tx.abort();
        return;
      }
      const content={...data};
      if (content.asset && content.blob) {
        if (!rest.some(e=>(e.asset??e.key)===content.asset)) items.put({key:content.asset,blob:content.blob});
        delete content.blob;
      }
      const info:RecordData={...content,config:{...data.config,lessons:[]}};
      delete info.track;
      delete info.blob;
      delete info.state;
      items.put(content);
      idx.put(info);
    };
  });
}
export function record(
  map: string,
  s: State,
  c: Config,
  l: Lens,
  kind: Entry["kind"],
  track: Sample[] = [],
): RecordData {
  return {
    key: crypto.randomUUID(),
    airborne: s.armed,
    time: s.t,
    compareWith: s.capture ? s.stops[0]?.compareWith : undefined,
    coverage: s.capture && s.coverage>=0 ? s.coverage : undefined,
    place: s.capture ? s.stops[0]?.place : undefined,
    ...(kind === "track" ? {
      score:score(s),
      outcome:s.result,
      reviews:s.reviews,
      activity:activity(s),
      error:s.returning && s.phase==="landed" && !s.crash?
        Math.hypot(s.p.x-s.origin.x,s.p.y-s.origin.y):undefined
    } : {}),
    yaw: s.yaw,
    look: s.capture ? s.stops[0]?.look : undefined,
    map,
    stamp: Date.now(),
    size: 0,
    config: { ...c, lessons:[], hour: s.day },
    lens: l,
    p: s.p,
    height: s.p.z,
    label: (kind==="track"?s.message:s.stops[0]?.name) || s.message || c.name,
    kind,
    ...(kind === "photo" ? {} : { track, events: s.events, ...(kind === "save" ? { state: s, config: c } : {}) }),
  };
}
// Score the captured pixels, not the current HUD or the distance to a pin.

// Translate only local pixels into scene parameters. No filenames, EXIF,
// original pixels or frames are placed in the world recipe.
export function palette(frames:Uint8ClampedArray[],w:number,h:number) {
  if(!frames.length || w<8 || h<8 || frames.some(a=>a.length!==4*w*h)) throw Error("input");
  const bands=Array.from({length:3},()=>[0,0,0,0]);
  let green=0,water=0,rise=0,edges=0;
  const skyline=Array(8).fill(0) as number[];
  // A coarse silhouette prior, not metric depth. Average the first strong
  // edge under the sky across columns and video frames to reject thin wires.
  for(const rgb of frames) for(let x=0;x<w;x++) {
    const bin=Math.floor(x*8/w);
    let y=1;
    for(;y<h*.8;y++){
      const i=(y*w+x)*4;
      if(rgb[i+3]>=128 && Math.abs(rgb[i]-rgb[x*4])+Math.abs(rgb[i+1]-rgb[x*4+1])+
        Math.abs(rgb[i+2]-rgb[x*4+2])>112)break;
    }
    skyline[bin]+=1-y/h;
  }
  for(let i=0;i<8;i++)skyline[i]=Math.round(100*skyline[i]/
    ((Math.ceil((i+1)*w/8)-Math.ceil(i*w/8))*frames.length))/100;
  for(const rgb of frames) for(let y=0;y<h;y++) for(let x=0;x<w;x++){
    const i=4*(y*w+x),band=bands[y<h*.33?0:y<h*.66?1:2];
    const [r,g,b]=[rgb[i],rgb[i+1],rgb[i+2]];
    if(rgb[i+3]<128) continue;
    band[0]+=r;band[1]+=g;band[2]+=b;band[3]++;
    if(g>r*1.11 && g>b*1.07) green++;
    if(y>h*.56 && b>r*1.31 && b>g*1.03) water++;
    if(y>0 && Math.abs(rgb[i+1]-rgb[i+1-w*4])>30) edges++;
    if(y<h*.5 && g*1.15>b && (r+g+b)<400) rise++;
  }
  if(bands.some(v=>!v[3])) throw Error("input");
  const colors=bands.map(avg=>"#"+avg.slice(0,3).map(c=>Math.round(c/avg[3]).toString(16).padStart(2,"0")).join(""));
  const total=w*h*frames.length;
  return {skyline,sky:colors[0],horizon:colors[1],ground:colors[2],cover:Math.min(.95,green*2/total),
    water:Math.min(.78,water*2/total),relief:Math.min(.95,(rise*1.4+edges)/total)};
}

export async function reference(file:File,signal:AbortSignal) {
  if(!file.size || file.size>256*1024*1024) throw Error("size");
  const canvas=document.createElement("canvas"),w=96,h=54;
  canvas.width=w;canvas.height=h;
  const g=canvas.getContext("2d",{willReadFrequently:true})!;
  const frames:Uint8ClampedArray[]=[];
  function sample(source:CanvasImageSource) {
    signal.throwIfAborted();
    g.clearRect(0,0,w,h);
    g.drawImage(source,0,0,w,h);
    frames.push(g.getImageData(0,0,w,h).data);
  }
  if(/^image\/(jpeg|png|webp)$/.test(file.type)) {
    const img=await createImageBitmap(file,{resizeWidth:w,resizeHeight:h});
    try{sample(img);} finally{img.close();}
  }else if(/^video\/(webm|mp4|quicktime)$/.test(file.type)){
    const el=document.createElement("video");
    el.muted=true;el.playsInline=true;
    const url=URL.createObjectURL(file);
    const wait=(event:string)=>new Promise<void>((resolve,reject)=>{
      const end=(ok:boolean)=>{
        clearTimeout(timer);signal.removeEventListener("abort",fail);
        el.removeEventListener("error",fail);el.removeEventListener(event,done);
        if(ok) resolve();else reject(Error("decode"));
      };
      const done=()=>end(true),fail=()=>end(false);
      const timer=setTimeout(fail,9000);
      el.addEventListener(event,done);el.addEventListener("error",fail);
      signal.addEventListener("abort",fail,{once:true});
      if(signal.aborted) fail();
    });
    try {
      const ready=wait("loadeddata");el.src=url;await ready;
      if(!Number.isFinite(el.duration) || el.duration<=0) throw Error("duration");
      sample(el);
      for(const f of [.25,.5,.75]) {
        const seek=wait("seeked");el.currentTime=f*el.duration;await seek;
        sample(el);
      }
    }finally {
      el.removeAttribute("src");el.load();URL.revokeObjectURL(url);
    }
  }else throw Error("type");
  return palette(frames,w,h);
}

// Register the pair before measuring structural changes. A featureless
// view, parallax or insufficient overlap yields no reliable comparison.
export function changes(a:Uint8ClampedArray,b:Uint8ClampedArray,w:number,h:number){
  if(w<20 || h<20 || a.length!==4*w*h || b.length!==a.length) return;
  const gradients=(img:Uint8ClampedArray)=>{
    const lum=Float32Array.from({length:w*h},(_,i)=>(img[i*4]+img[i*4+1]*2+img[i*4+2])/4);
    const dx=lum.map((_,i)=>lum[i+1]-lum[i-1]),dy=lum.map((_,i)=>lum[i+w]-lum[i-w]);
    return {dx,dy};
  };
  const u=gradients(a),v=gradients(b);
  let best=-1,offset=0;
  for(let j=-3;j<=3;j++)for(let k=-4;k<=4;k++){
    const d=j*w+k;
    let score=0,p=0,q=0;
    for(let y=5;y<h-5;y++)for(let x=6;x<w-6;x++){
      const i=y*w+x;
      score+=u.dx[i]*v.dx[i+d]+u.dy[i]*v.dy[i+d];
      p+=u.dx[i]**2+u.dy[i]**2;q+=v.dx[i+d]**2+v.dy[i+d]**2;
    }
    const similarity=score/Math.sqrt(p*q);
    if(similarity>best && Math.min(p,q)>12*w*h){best=similarity;offset=d;}
  }
  if(best<.55) return;
  let changed=0,count=0;
  for(let y=5;y<h-5;y++)for(let x=6;x<w-6;x++){
    const i=y*w+x,j=i+offset;
    const strength=Math.hypot(u.dx[i],u.dy[i])+Math.hypot(v.dx[j],v.dy[j]);
    if(strength<36) continue;
    count++;
    if(Math.hypot(u.dx[i]-v.dx[j],u.dy[i]-v.dy[j])>strength*.47)changed++;
  }
  if(count>30) return Math.round(100*changed/count);
}

export async function compare(a:string,b:string){
  const g=document.createElement("canvas").getContext("2d",{willReadFrequently:true})!;
  const load=async(key:string)=>{
    const data=await item(key);
    if(!data?.blob) throw Error("missing");
    const img=await createImageBitmap(data.blob,{resizeWidth:96,resizeHeight:54});
    try{
      g.drawImage(img,0,0);
      return g.getImageData(0,0,96,54).data;
    }finally{img.close();}
  };
  return changes(await load(a),await load(b),96,54);
}

export function analyze(canvas: HTMLCanvasElement, depth:number[]=[], generated=false, sample?:(pixels:Uint8ClampedArray)=>void) {
  const small = document.createElement("canvas");
  small.width = 96;
  small.height = 54;
  const g = small.getContext("2d")!;
  g.drawImage(canvas, 0, 0, 96, 54);
  const data = g.getImageData(0, 0, 96, 54).data;
  sample?.(data);
  let mean = 0,
    edges = 0,
    subject = 0,
    delta = 0;
  for (let i = 0; i < data.length; i += 4) {
    const y = (data[i] + 2 * data[i + 1] + data[i + 2]) / 4;
    mean += y;
    delta += y * y;
    const x = (i / 4) % 96, row = Math.floor(i / 384);
    const edge = (row ? Math.abs(data[i+1] - data[i-383]) : 0) +
      (x ? Math.abs(data[i+1] - data[i-3]) : 0);
    edges += edge / 2;
    if (x >= 24 && x < 72 && row >= 13 && row < 41) subject += edge / 2;
  }
  const n = data.length / 4;
  mean /= n;
  const contrast = Math.sqrt(Math.max(0, delta / n - mean * mean));
  const score = Math.round(
    100 * Math.min(1, contrast / 25) * Math.min(1, edges / n / 6) * Math.max(0, 1 - Math.abs(128 - mean) / 128),
  );
  return { subject:recognize(data,96,54,depth,generated),score, brightness: Math.round(mean), contrast: Math.round(contrast),
    detail: Math.round(edges/n), center: Math.round(100 * subject / Math.max(1,edges)) };
}
// A four-class classifier can confidently call a novel object a bridge.
// Only veto a contradictory tag on a framed photo. Never fill in the
// answer from scene metadata or give a blind search access to the map.
export function photoSubject(subject:Vision,frame?:Entry["rendered"]):Vision{
  if(subject.landmark?.source==="clip" && isVisual(subject.landmark.name))return subject;
  if(!frame || !subject.landmark || subject.landmark.name===identifySite(frame.name))return subject;
  const result={...subject};
  delete result.landmark;
  return result;
}

export function measure(canvas: HTMLCanvasElement) {
  return analyze(canvas).score;
}
export async function picture(canvas: HTMLCanvasElement, e: RecordData, s: State, minimum: number, generated=false) {
  const l = e.lens,
    out = document.createElement("canvas");
  const ratio = l.aspect || canvas.width / canvas.height;
  const w = (out.width = Math.min(canvas.width, Math.round(canvas.height * ratio)));
  const h = (out.height = Math.min(canvas.height, Math.round(canvas.width / ratio)));
  const ctx = out.getContext("2d")!;
  const x = (w - canvas.width) / 2,
    y = (h - canvas.height) / 2;
  const filter = "brightness(" + l.exposure + ") blur(" + Math.min(4, (s.speed * 9) / l.shutter) + "px)";
  ctx.filter = filter;
  ctx.drawImage(canvas, x, y);
  if (l.aperture) {
    ctx.save();
    ctx.filter = filter + " blur(" + l.aperture + "px)";
    ctx.beginPath();
    ctx.rect(0, 0, w, h);
    ctx.ellipse(w / 2, h / 2, w * 0.36, h * 0.39, 0, 0, Math.PI * 2);
    ctx.clip("evenodd");
    ctx.drawImage(canvas, x, y);
    ctx.restore();
  }
  ctx.filter = "none";
  ctx.globalAlpha = Math.abs(l.temperature) / 360;
  ctx.fillStyle = l.temperature > 0 ? "#ffb34d" : "#68b8ff";
  ctx.fillRect(0, 0, w, h);
  const query=s.stops[0]?.identify ?? s.target;
  let pixels:Uint8ClampedArray|undefined;
  e.metrics = analyze(out,e.rendered?.depth ??
    (s.capture && !s.stops[0]?.reshoot?imageDepth(s):[]),generated,data=>{pixels=data;});
  if(pixels && generated && isVisual(query))await compareFrame(e.metrics.subject,query,pixels);
  e.subject=e.metrics.subject=photoSubject(e.metrics.subject,s.blind?undefined:e.rendered);
  e.quality = e.metrics.score;
  if(e.rendered && !e.rendered.hits) throw new Error("Landmark out of frame");
  if (!Number.isFinite(e.quality) || e.quality < minimum) throw new Error("Low contrast");
  e.blob = await new Promise<Blob>((resolve, reject) =>
    out.toBlob((b) => (b ? resolve(b) : reject(Error("Capture failed"))), "image/jpeg", 0.94),
  );
  e.size = e.blob.size;
  e.asset = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", await e.blob.arrayBuffer())), (n) =>
    n.toString(16).padStart(2, "0"),
  ).join("");
  await write(e);
  return true;
}
export function download(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(blob);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
// A locally synthesised arpeggio. No downloads or microphone permission.
export function soundtrackBuffer(ctx:AudioContext, duration:number){
  const rate=ctx.sampleRate;
  const buffer=ctx.createBuffer(1,Math.ceil(rate*Math.min(60,duration)),rate);
  const data=buffer.getChannelData(0),beat=duration/Math.max(8,8*Math.round(duration/3.5));
  const chords=[[0,4,7,11],[-5,0,4,7],[-3,0,4,7],[-7,-3,0,5]];
  for(let n=0;n*beat<duration && n<256;n++){
    const chord=chords[Math.floor(n/8)%4];
    const note=chord[[0,2,1,3,2,1,2,3][n%8]];
    const hz=220*2**(note/12);
    const from=Math.floor(n*beat*rate);
    for(let j=0;j<2*rate && from+j<data.length;j++){
      const t=j/rate,phi=2*Math.PI*t*hz;
      const amp=.115*Math.min(1,t*16)*Math.exp(-2.5*t)*Math.min(1,(data.length-from-j)/(.6*rate));
      data[from+j]+=amp*(Math.sin(phi)+.19*Math.sin(2*phi)+(n%4===0?.6*Math.sin(.5*phi):0));
    }
  }
  return buffer;
}

export function video(canvas:HTMLCanvasElement, failed:()=>void, aspect=0, music?:File|number) {
  const output = document.createElement("canvas");
  const ratio = aspect || canvas.width/canvas.height;
  const even = (v:number)=>Math.max(2,Math.floor(v/2)*2);
  output.width=even(Math.min(canvas.width,canvas.height*ratio));
  output.height=even(Math.min(canvas.height,canvas.width/ratio));
  const ctx=output.getContext("2d",{alpha:false});
  if (!ctx) throw Error("Canvas unavailable");
  const stream=output.captureStream(30);
  let soundtrack:AudioContext|undefined, audio:HTMLAudioElement|undefined;
  const stop = () => {
    stream.getTracks().forEach(t=>t.stop());
    if (audio) {
      audio.pause();
      URL.revokeObjectURL(audio.src);
    }
    if (soundtrack && soundtrack.state!=="closed") void soundtrack.close();
  };
  let source:AudioBufferSourceNode|undefined;
  let rec:MediaRecorder;
  try {
    if (music) {
      soundtrack=new AudioContext();
      const mix=soundtrack.createMediaStreamDestination();
      if(typeof music==="number"){
        source=soundtrack.createBufferSource();
        source.buffer=soundtrackBuffer(soundtrack,music);
        source.connect(mix);
      }else{
        audio=new Audio(URL.createObjectURL(music));
        audio.loop=true;
        soundtrack.createMediaElementSource(audio).connect(mix);
      }
      stream.addTrack(mix.stream.getAudioTracks()[0]);
      void soundtrack.resume().catch(failed);
    }
    const codec = music ? "video/webm;codecs=vp8,opus" : "video/webm;codecs=vp8";
    rec = new MediaRecorder(stream, MediaRecorder.isTypeSupported(codec) ? {mimeType:codec} : undefined);
  } catch (error) {
    stop();
    throw error;
  }
  let broken = false;
  const play=()=>{
    void audio?.play().catch(()=>{
      if (rec.state!=="recording") return;
      broken=true;
      rec.stop();
    });
  };
  rec.onstart=()=>{source?.start();play();};
  rec.onpause=()=>{audio?.pause();void soundtrack?.suspend().catch(failed);};
  rec.onresume=()=>{void soundtrack?.resume().catch(failed);play();};
  rec.onerror = () => {
    broken = true;
  };
  const chunks: Blob[] = [];
  rec.ondataavailable = (e) => {
    if (e.data.size) chunks.push(e.data);
    if (rec.state !== "inactive" && chunks.reduce((sum, chunk) => sum + chunk.size, 0) >= 128 * 1024 * 1024)
      rec.stop();
  };
  rec.onstop = () => {
    stop();
    const blob = new Blob(chunks, { type: rec.mimeType });
    if (broken || blob.size < 128) {
      failed();
      return;
    }
    const check = document.createElement("video");
    const src = URL.createObjectURL(blob);
    let finished = false;
    const finish = (ok: boolean) => {
      if (finished) return;
      finished = true;
      clearTimeout(timeout);
      URL.revokeObjectURL(src);
      if (ok) download(blob, "DroneDream.webm");
      else failed();
    };
    const timeout = setTimeout(() => finish(false), 8000);
    check.onloadeddata = () => finish(check.videoWidth > 0 && check.videoHeight > 0);
    check.onerror = () => finish(false);
    check.muted = true;
    check.preload = "auto";
    check.src = src;
  };
  try {
    rec.start(1000);
  } catch (error) {
    stop();
    throw error;
  }
  let stamp = -Infinity;
  return Object.assign(rec,{
    frame(now:number,last=false) {
      if (rec.state!=="recording" || (!last && now-stamp<31)) return;
      stamp=now;
      const w=Math.min(canvas.width,canvas.height*ratio);
      const h=Math.min(canvas.height,canvas.width/ratio);
      ctx.drawImage(canvas,(canvas.width-w)/2,(canvas.height-h)/2,w,h,0,0,output.width,output.height);
      if (last) {
        const capture=stream.getVideoTracks()[0] as MediaStreamTrack & {requestFrame?:()=>void};
        capture?.requestFrame?.();
      }
    }
  });
}
