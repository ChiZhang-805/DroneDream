import * as T from "three";
import {isDesktopRuntime,worldStore} from "../../../desktop/bridge";
import type { Art } from "./art";
import { design, motifsOf, withMotifs, limit, sector, seedFor, span, tile, type Atlas, type Block } from "./atlas";
import { recipe, type Concept } from "./mind";

// One binary surface = dimensions, a directional decoder and an indexed
// triangle mesh. No model-authored shader, file path or external URL.
const header=12+51*4, stride=14;
const validId=(s:string)=>/^[a-f0-9]{64}$/.test(s);
export function surfaceData(bytes:ArrayBuffer) {
  if(bytes.byteLength<header || bytes.byteLength>3200000) throw Error("invalid");
  const meta=new DataView(bytes);
  const count=meta.getUint32(4,true),n=meta.getUint32(8,true);
  if(meta.getUint32(0)!==0x44444e52 || count<4 || count>48000 || n<12 || n>288000 ||
     n%3 || header+count*stride*4+n*2!==bytes.byteLength) throw Error("invalid");
  const model=new Float32Array(bytes,12,51);
  const size=model.slice(0,3);
  const vertices=new Float32Array(bytes,header,count*stride);
  const indices=new Uint16Array(bytes,header+vertices.byteLength,n);
  if(!size.every(v=>v>=.002 && v<=3) || !model.every(v=>Math.abs(v)<64) ||
      !vertices.every((v,i)=>Math.abs(v)<=(i%stride<3?.50001:64)) ||
      !indices.every(i=>i<count)) throw Error("invalid");
  // Normalized coordinates must span the envelope on all three axes.
  // Ignore unused vertices when checking for empty or collapsed assets.
  const bounds=[0,0,0],lo=[1,1,1],hi=[-1,-1,-1];
  let faces=0;
  for(let i=0;i<indices.length;i+=3){
    const a=indices[i],b=indices[i+1],c=indices[i+2];
    if(a===b || b===c || a===c) continue;
    faces++;
    for(let j=0;j<3;j++){
      const x=vertices[a*stride+j],y=vertices[b*stride+j],z=vertices[c*stride+j];
      lo[j]=Math.min(lo[j],x,y,z);
      hi[j]=Math.max(hi[j],x,y,z);
      bounds[j]=hi[j]-lo[j];
    }
  }
  if(faces<4 || bounds.some(span=>span<.98)) throw Error("invalid");
  return {size,model,vertices,indices};
}

function finishOf(subject:string) {
  return /没有|不要|哑光|\b(?:without|no|matte)\b/i.test(subject)?0:
    /水晶|玻璃|琉璃|宝石|\b(?:crystal|glass|gemstone)\b/i.test(subject)?1:
    /铜制|黄铜|青铜|铬金属|银制|镀金|\b(?:copper|brass|bronze|chrome|gilded)\b/i.test(subject)?2:0;
}
export function decodeSurface(bytes:ArrayBuffer, climate=new T.Vector3(),subject="") {
  const {model,vertices,indices,size}=surfaceData(bytes);
  const data=new T.InterleavedBuffer(vertices,stride);
  const geometry=new T.BufferGeometry();
  geometry.setIndex(new T.BufferAttribute(indices,1));
  geometry.setAttribute("position",new T.InterleavedBufferAttribute(data,3,0));
  geometry.setAttribute("baseLogit",new T.InterleavedBufferAttribute(data,3,3));
  geometry.setAttribute("featureA",new T.InterleavedBufferAttribute(data,4,6));
  geometry.setAttribute("featureB",new T.InterleavedBufferAttribute(data,4,10));
  geometry.computeVertexNormals();
  geometry.computeBoundingSphere();
  const finish=finishOf(subject);
  const material=new T.MeshStandardMaterial({side:T.DoubleSide,roughness:.49,metalness:finish===2?.38:0});
  material.customProgramCacheKey=()=>"neural-surface";
  material.onBeforeCompile=shader=>{
    shader.uniforms.surfaceClimate={value:climate};
    shader.uniforms.polish={value:finish};
    shader.uniforms.directionWeights={value:model.slice(3,27)};
    shader.uniforms.radianceWeights={value:model.slice(27,51)};
    // The network operates in object space. Undo yaw and retain the camera
    // ray's metric proportions even when the stored vertices are normalized.
    shader.vertexShader=`
      attribute vec3 baseLogit;
      attribute vec4 featureA,featureB;
      varying vec3 surfaceLogit,localRay;
      varying vec4 codeA,codeB;
    `+shader.vertexShader.replace("#include <begin_vertex>",`
      #include <begin_vertex>
      mat4 frame=modelMatrix*instanceMatrix;
      vec3 ray=(frame*vec4(position,1.)).xyz-cameraPosition;
      localRay=vec3(dot(ray,normalize(frame[0].xyz)),dot(ray,normalize(frame[1].xyz)),
        dot(ray,normalize(frame[2].xyz)));
      surfaceLogit=baseLogit;
      codeA=featureA; codeB=featureB;
    `);
    shader.fragmentShader=`
      uniform vec3 directionWeights[8],radianceWeights[8],surfaceClimate;
      uniform float polish;
      varying vec3 surfaceLogit,localRay;
      varying vec4 codeA,codeB;
    `+shader.fragmentShader.replace("#include <color_fragment>",`
      #include <color_fragment>
      vec3 dir=normalize(localRay);
      vec3 residual=vec3(0.);
      ${Array.from({length:8},(_,i)=>
        "residual+=radianceWeights["+i+"]*tanh(code"+(i<4?"A":"B")+"."+"xyzw"[i%4]+
        "+dot(directionWeights["+i+"],dir));").join("\n")}
      vec3 rgb=1./(1.+exp(-surfaceLogit-clamp(residual,vec3(-1.4),vec3(1.4))));
      // The stored albedo is already linear. Three performs the display
      // conversion after lighting. A second gamma curve muddies pale surfaces.
      float luma=dot(rgb,vec3(.2126,.7152,.0722));
      diffuseColor.rgb*=clamp(mix(vec3(luma),rgb,1.18)*1.16,0.,1.);
      diffuseColor.rgb*=1.-.19*surfaceClimate.x;
    `).replace("#include <roughnessmap_fragment>",`
      #include <roughnessmap_fragment>
      roughnessFactor=mix(.76-.38*surfaceClimate.z,.22,surfaceClimate.x);
      if(polish>.5) roughnessFactor=min(roughnessFactor,polish<1.5?.18:.29);
    `).replace("#include <normal_fragment_maps>",`
      #include <normal_fragment_maps>
      float upward=clamp(inverseTransformDirection(normal,viewMatrix).y,0.,1.);
      diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.84,.89,.98),
        surfaceClimate.y*smoothstep(.27,.96,upward)*.9);
      if(polish>.5){
        vec3 viewDir=normalize(vViewPosition);
        float rim=pow(1.-clamp(dot(normal,viewDir),0.,1.),3.);
        float sky=inverseTransformDirection(reflect(-viewDir,normal),viewMatrix).y;
        float glint=smoothstep(.12,.33,sky)*(1.-smoothstep(.33,.68,sky));
        vec3 reflection=polish<1.5?vec3(.39,.75,1.):vec3(1.,.72,.36);
        diffuseColor.rgb=mix(diffuseColor.rgb,reflection,
          (.09*glint+rim*.49)*(1.-surfaceClimate.y)*smoothstep(-.7,.18,sky));
      }
    `);
  };
  return {geometry,material,size};
}

type Packet={subject:string;bytes:ArrayBuffer;seconds?:number};
export type Region={base:string;asset:string;from:number};
let storage:Promise<IDBDatabase>|undefined;
function database(){
  return storage??=new Promise<IDBDatabase>((resolve,reject)=>{
    let blocked=false;
    const req=indexedDB.open("DroneDream Surfaces",3);
    req.onupgradeneeded=()=>{
      const db=req.result;
      for(const name of ["shapes","sites","silhouettes","worlds"])
        if(!db.objectStoreNames.contains(name)) db.createObjectStore(name);
    };
    req.onblocked=()=>{blocked=true;reject(Error("blocked"));};
    req.onerror=()=>reject(req.error);
    req.onsuccess=()=>{
      const db=req.result;
      if(blocked){db.close();return;}
      db.onversionchange=()=>{db.close();storage=undefined;};
      db.onclose=()=>{storage=undefined;};
      resolve(db);
    };
  }).catch(error=>{storage=undefined;throw error;});
}
async function fingerprint(bytes:ArrayBuffer){
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  return [...new Uint8Array(hash)].map(x=>x.toString(16).padStart(2,"0")).join("");
}
async function read(id:string){
  if(!validId(id)) throw Error("invalid");
  const db=await database();
  const packet=await new Promise<Packet>((resolve,reject)=>{
    const req=db.transaction("shapes").objectStore("shapes").get(id);
    req.onerror=()=>reject(req.error);
    req.onsuccess=()=>resolve(req.result);
  });
  if(!packet || !(packet.bytes instanceof ArrayBuffer) || packet.bytes.byteLength>3200000 ||
     await fingerprint(packet.bytes)!==id) throw Error("missing");
  return packet;
}

// Probing the loopback helper must not load weights, initiate a generation
// or transmit the current draft. Older helpers may lack the status endpoint.
export function sculptorStatus() {
  return new Promise<{device:"cuda"|"cpu";busy:boolean;translator:boolean;surface:boolean;detail?:boolean}|undefined>(resolve=>{
    let socket:WebSocket;
    try {socket=new WebSocket("ws://127.0.0.1:17487/status");} catch {resolve(undefined);return;}
    const stop=()=>{
      clearTimeout(timeout);
      socket.onmessage=socket.onclose=socket.onerror=null;
      socket.close();resolve(undefined);
    };
    const timeout=setTimeout(stop,2200);
    socket.onclose=socket.onerror=stop;
    socket.onmessage=event=>{
      try {
        if(typeof event.data!=="string" || event.data.length>512)return;
        const data=JSON.parse(event.data);
        if((data?.device==="cuda" || data?.device==="cpu") &&
          (data.detail===undefined || data.detail===false || (data.detail===true && data.surface===true)) &&
          [data.busy,data.translator,data.surface].every(value=>typeof value==="boolean"))resolve(data);
      } catch { /* A non-conforming process is not a local model. */ }
      finally {stop();}
    };
  });
}

function infer(subject:string,seed:number,signal:AbortSignal) {
  return new Promise<ArrayBuffer>((resolve,reject)=>{
    if(signal.aborted || subject.length>240 || !subject.trim()) return reject(Error("cancelled"));
    const socket=new WebSocket("ws://127.0.0.1:17487/surface");
    socket.binaryType="arraybuffer";
    const end=(error:string,result?:ArrayBuffer)=>{
      window.clearTimeout(timer);
      signal.removeEventListener("abort",stop);
      socket.onclose=socket.onerror=socket.onmessage=socket.onopen=null;
      socket.close();
      if(result) resolve(result); else reject(Error(error));
    };
    const stop=()=>end("cancelled");
    // Local CPU diffusion can take several minutes. Cancellation still closes
    // the connection immediately and the helper checks it at each step.
    const timer=window.setTimeout(()=>end("timeout"),420000);
    signal.addEventListener("abort",stop,{once:true});
    socket.onopen=()=>socket.send(JSON.stringify({subject,seed}));
    socket.onerror=socket.onclose=()=>end("unavailable");
    socket.onmessage=e=>e.data instanceof ArrayBuffer?end("",e.data):
      end(["translation","fragmented","busy"].includes(e.data)?e.data:e.data==="failed"?"unavailable":"invalid");
  });
}

type Site={ids:string[];locked:boolean};
type Address=[string,number,number];
type Change={slot:number;id:string;packet:Packet;outline:string;profile?:string;signal:AbortSignal};
const vacant=():Site=>({ids:[],locked:false});

// Lock all slots together at first sight. A late completion cannot overwrite a
// seen tile, even across windows. Never commit a shape without its address.
async function site(key:Address,edit?:"lock"|Change) {
  const db=await database();
  return new Promise<Site>((resolve,reject)=>{
    const write=edit && edit!=="lock";
    const tx=db.transaction(write?["sites","shapes","silhouettes"]:["sites"],edit?"readwrite":"readonly");
    const sites=tx.objectStore("sites"),get=sites.get(key);
    let value=vacant(),error="storage";
    const cancel=()=>{error="cancelled";try{tx.abort();}catch{/* already complete */}};
    const signal=write?edit.signal:undefined;
    signal?.addEventListener("abort",cancel,{once:true});
    tx.oncomplete=()=>{signal?.removeEventListener("abort",cancel);resolve(value);};
    tx.onabort=()=>{signal?.removeEventListener("abort",cancel);reject(Error(error));};
    get.onsuccess=()=>{
      const row=get.result;
      if(row && (!Array.isArray(row.ids) || row.ids.length>8 ||
          row.ids.some((v:unknown)=>typeof v!=="string" || !validId(v)))){tx.abort();return;}
      value=row??vacant();
      if(!edit || value.locked) return;
      if(edit==="lock"){
        value.locked=true;
        sites.put(value,key);
      }else if(!value.ids[edit.slot]){
        if(edit.signal.aborted){cancel();return;}
        // The same geometry can have different decoder weights and byte IDs.
        for(const code of new Set([edit.outline,edit.profile])){
          if(!code) continue;
          const unique=tx.objectStore("silhouettes").add(true,[key[0],code]);
          unique.onerror=()=>{if(unique.error?.name==="ConstraintError") error="duplicate";};
        }
        value.ids[edit.slot]=edit.id;
        tx.objectStore("shapes").put(edit.packet,edit.id);
        sites.put(value,key);
      }
    };
  });
}

type Candidate=Omit<Change,"slot"|"signal">&{size:Float32Array;facing?:number};
async function candidate(subject:string,seed:number,signal:AbortSignal):Promise<Candidate> {
  const start=performance.now();
  if(import.meta.env.DEV && !signal.aborted) {
    // A helper may already be running independently or on another dev setup.
    await fetch("/local/sculptor",{method:"POST",headers:{"X-DroneDream":"sculpt"},signal}).catch(()=>undefined);
  }
  const bytes=await infer(subject,seed,signal);
  const seconds=(performance.now()-start)/1000;
  const {size,vertices}=surfaceData(bytes);
  const id=await fingerprint(bytes);
  const [outline,profile]=await Promise.all([silhouette(vertices),fingerprint(footprint(vertices))]);
  return {size,id,outline,profile,facing:broadside(vertices,size),packet:{bytes,subject,seconds}};
}

// Surface occupancy is independent of vertex order, shading and radiance.
// Keep the original exact key too, so older flight records still participate.
export function footprint(vertices:Float32Array){
  const grid=new Uint8Array(32*32*32/8);
  const cell=(v:number)=>Math.max(0,Math.min(31,Math.floor((v+.5)*32)));
  for(let k=0;k<vertices.length;k+=stride){
    const i=cell(vertices[k])+32*cell(vertices[k+1])+1024*cell(vertices[k+2]);
    grid[i>>3]|=1<<(i&7);
  }
  return grid.buffer;
}

function silhouette(vertices:Float32Array){
  // Quantize positions alone, ignoring material and learned view coefficients.
  const xyz=new Int16Array(vertices.length/stride*3);
  for(let k=0;k<xyz.length;k++) xyz[k]=Math.round(vertices[Math.floor(k/3)*stride+k%3]*1024);
  return fingerprint(xyz.buffer);
}

// Fit up = a*east + b*north + c in metres. A strongly planar subject
// presents its broad side towards (-a,-b,1). Round objects have no preference.
export function broadside(vertices:Float32Array,size:Float32Array) {
  let x=0,y=0,z=0,xx=0,xy=0,yy=0,xz=0,yz=0,zz=0;
  const n=vertices.length/stride;
  for(let i=0;i<vertices.length;i+=stride){
    const e=vertices[i]*size[0],u=vertices[i+1]*size[2],v=-vertices[i+2]*size[1];
    x+=e;y+=v;z+=u;
    xx+=e*e;xy+=e*v;yy+=v*v;xz+=e*u;yz+=v*u;zz+=u*u;
  }
  xx-=x*x/n;xy-=x*y/n;yy-=y*y/n;xz-=x*z/n;yz-=y*z/n;zz-=z*z/n;
  const det=xx*yy-xy*xy;
  if(det<=1e-8 || zz<=1e-8) return;
  const a=(xz*yy-yz*xy)/det,b=(yz*xx-xz*xy)/det;
  if((xz*a+yz*b)/zz<.82 || Math.hypot(a,b)<.27) return;
  return Math.atan2(-a,-b);
}

async function generate(subject:string,seed:number,signal:AbortSignal) {
  const {size,id,packet,facing}=await candidate(subject,seed,signal);
  const db=await database();
  if(signal.aborted) throw Error("cancelled");
  await new Promise<void>((resolve,reject)=>{
    const tx=db.transaction("shapes","readwrite");
    tx.oncomplete=()=>resolve();
    tx.onabort=()=>reject(Error("storage"));
    tx.objectStore("shapes").put(packet,id);
  });
  return {size,id,facing};
}

export function withSurface(plan:Concept,index:number,id:string,size:Float32Array,facing?:number):Concept {
  const old=plan.spec.design;
  if(!old || !motifsOf(old)[index] || !validId(id) || size.length!==3 || !size.every(v=>v>=.002 && v<=3)) throw Error("invalid");
  const scale=18/Math.max(...size);
  const [w,d,h]=Array.from(size,v=>Math.max(.15,Math.round(v*scale*100)/100));
  const zone=index<old.motifs.length?old:old.next!;
  const motifs:typeof old.motifs=motifsOf(old).map((m,i)=>i===index?{...m,asset:id,spaced:true,facing,
    neighbours:m.neighbours??m.family,
    parts:[["box",0,0,0,w,d,h,m.family || m.neighbours?m.parts[0][7]:zone.accent]]}:m);
  const updated=design(withMotifs(old,motifs));
  if(!updated) throw Error("invalid");
  return {...plan,sketches:plan.sketches??motifsOf(old),spec:{...plan.spec,design:updated}};
}

// Keep the procedural draft in memory only. Editing a generated subject
// invalidates its old mesh and collision bounds, not its neighbours.
export function reviseSubject(plan:Concept,index:number,subjects:string[]):Concept {
  const scene=plan.spec.design, initial=plan.sketches?.[index];
  if(!scene || !initial || !motifsOf(scene)[index]?.asset ||
      subjects[index]?.trim()===plan.subjects?.[index]?.trim()) return {...plan,subjects};
  const motifs=motifsOf(scene).map((m,i)=>i===index?{...initial,rare:m.rare}:m);
  return {...plan,subjects,spec:{...plan.spec,design:withMotifs(scene,motifs)}};
}

export async function sculpt(plan:Concept,index:number,words:string,signal:AbortSignal) {
  const subject=words.trim().slice(0,240);
  const previous=motifsOf(plan.spec.design)[index]?.asset;
  const seed=seedFor(plan.spec.seed,index,previous?parseInt(previous.slice(0,8),16)||1:0);
  const {size,id,facing}=await generate(subject,seed,signal);
  if(signal.aborted) throw Error("cancelled");
  return withSurface(plan,index,id,size,facing);
}

// Each completed subject is usable immediately. A cancelled or failed batch
// can resume from the draft without repeating expensive diffusion passes.
export async function completeScene(plan:Concept,signal:AbortSignal,
  progress:(draft:Concept,index:number,step:number,total:number)=>void,build=sculpt){
  const motifs=motifsOf(plan.spec.design);
  const pending=motifs.flatMap((m,i)=>m.asset?[]:[i]);
  let draft=plan;
  for(const [n,index] of pending.entries()){
    if(signal.aborted) throw Error("cancelled");
    progress(draft,index,n+1,pending.length);
    const words=plan.subjects?.[index]?.trim() || motifs[index].name;
    draft=await build(draft,index,words,signal);
    if(signal.aborted) throw Error("cancelled");
  }
  return draft;
}

export function regionAsset(b:Block,i:number,j:number,regions:Region[]){
  const distance=Math.max(Math.abs(i),Math.abs(j));
  if(!b.asset || !regions.length) return b.asset;
  const available=regions.filter(r=>r.base===b.asset && distance>=r.from);
  if(!available.length) return b.asset;
  const newest=available[available.length-1];
  // Give a new form a clear first appearance. Further out, mix discovered
  // siblings by district rather than covering the horizon with one clone.
  if(distance===newest.from) return newest.asset;
  const index=seedFor(parseInt(b.asset.slice(0,8),16),Math.floor(i/2),Math.floor(j/2))%(available.length+1);
  return index?available[index-1].asset:b.asset;
}

// Preserve proportions. A quarter turn can fill a long, narrow lot without
// moving its centre or exceeding its oriented collision bounds.
export function fit(b:Block,size:Float32Array){
  const [w,d,h]=size;
  const straight=Math.min(b.w/w,b.d/d,b.h/h);
  const turned=Math.min(b.d/w,b.w/d,b.h/h);
  const rotate=turned>straight*1.02;
  const scale=rotate?turned:straight;
  return {scale,yaw:b.yaw+(rotate?Math.PI/2:0),
    coverage:Math.max(w,d,h)*scale/Math.max(b.w,b.d,b.h)};
}

type Pose={p:{x:number;y:number};v:{x:number;y:number};yaw:number};
type Target={i:number;j:number;rank:number};
const radius=2;
const repeatable=(a:Atlas,b:Block)=>b.asset && !(b.group>=8?a.design.next:a.design)?.motifs[b.group%8]?.rare;

// Rank a corridor outside the visible square. A slower GPU needs a longer lead.
// Velocity wins over yaw during a sideways pass or a backwards camera shot.
export function ahead(s:Pose,seconds:number){
  const x=sector(s.p.x),y=sector(s.p.y),speed=Math.hypot(s.v.x,s.v.y);
  const angle=speed>1?Math.atan2(s.v.x,s.v.y):s.yaw;
  const dx=Math.sin(angle),dy=Math.cos(angle);
  // Account for the measured cost of the original mesh even on the first
  // flight. A slow CPU can require more than eight districts of lead.
  const latency=Number.isFinite(seconds)?Math.min(420,Math.max(0,seconds)):10;
  const pace=speed>1?speed:Math.min(6,Math.max(0,(latency-12)*.5));
  const travel=Math.min(36*span,pace*latency*1.1);
  const lead=3.4+travel/span;
  const reach=Math.ceil(lead+3);
  const ex=sector(s.p.x+dx*travel),ey=sector(s.p.y+dy*travel);
  const targets:Target[]=[];
  for(let i=x-reach;i<=x+reach;i++) for(let j=y-reach;j<=y+reach;j++){
    if(Math.max(Math.abs(i-x),Math.abs(j-y))<=radius ||
       Math.max(Math.abs(i-ex),Math.abs(j-ey))<=radius ||
       Math.max(Math.abs(i),Math.abs(j))*span>=limit) continue;
    const u=i-s.p.x/span,v=j-s.p.y/span;
    const forward=u*dx+v*dy,lateral=Math.abs(u*dy-v*dx);
    if(forward<2 || forward>lead+3 || lateral>2.5) continue;
    const rank=Math.abs(forward-lead)+lateral*1.35;
    targets.push({i,j,rank});
  }
  return targets.sort((a,b)=>a.rank-b.rank);
}

export function variation(a:Atlas,i:number,j:number,slot:number,subject:string,attempt:number){
  const district=seedFor(a.seed,Math.floor(i/3),Math.floor(j/3));
  const seed=seedFor(seedFor(a.seed,i,j),slot,attempt);
  // Keep the noun and its materials. Neighbours share a design language
  // while individual details and the diffusion noise vary by address.
  const family=["flowing","faceted","sculpted","slender","rounded","layered"][district%6];
  const detail=["fine inlays","sweeping curves","ribbed edges","offset tiers","fluted sides",
    "intricate tracery","tapered ends","delicate arches","scalloped rims","carved grooves"][seed%10];
  const suffix=", "+family+" form with "+detail;
  return {subject:subject.slice(0,240-suffix.length).trimEnd()+suffix,seed};
}

type Area={i:number;j:number;slots:Block[];site:Site;load:number;loaded:Promise<void>;visible:boolean};
const local={site,read,candidate,world:(a:Atlas)=>
  fingerprint(new TextEncoder().encode(JSON.stringify([a.seed,a.density,a.design])).buffer)};

// A single portable world contains geometry and scene parameters only.
// No paths, task history, photos, model prompts or code cross this boundary.
type District=[number,number,boolean,(string|null)[]];
type SceneSettings={art?:Art;regions?:Region[];cycle?:boolean};
type Bundle=SceneSettings & {map:string;hour:number;weather:string;sites:District[];shapes:[string,number,number][]};
const maxBytes=256*1024*1024;
const magic=0x44445731;

function validArt(art:Art,count:number){
  const paint=(v:unknown)=>typeof v==="string" && /^#[a-f0-9]{6}$/i.test(v);
  if(!art || typeof art!=="object" || Array.isArray(art)) return false;
  return Object.entries(art).every(([key,value])=>{
    if(key==="season") return typeof value==="number" && value>=0 && value<4;
    if(["ink","water"].includes(key)) return typeof value==="number" && Number.isFinite(value) && value>=0 && value<=1;
    if(["aurora","reverse","glow","flock"].includes(key)) return typeof value==="boolean";
    if(["sky","land","foliage","timber"].includes(key)) return paint(value);
    if(key==="origin") return Array.isArray(value) && value.length===4 &&
        value.every(n=>Number.isFinite(n)&&Math.abs(n)<=limit);
    return key==="colors" && !!value && typeof value==="object" && !Array.isArray(value) &&
      Object.entries(value).every(([id,c])=>/^[0-7]$/.test(id) && Number(id)<count && paint(c));
  });
}

async function snapshot(map:string,hour:number,weather:string,{art,regions=[],cycle=false}:SceneSettings={},archive=false) {
  const spec=recipe(map);
  if(!spec) throw Error("invalid");
  const sites:District[]=[],shapes:Bundle["shapes"]=[],payload:ArrayBuffer[]=[];
  const assets=new Set(motifsOf(spec.design).flatMap(m=>m.asset?[m.asset]:[]));
  for(const region of regions) assets.add(region.asset);
  if(spec.design && assets.size) {
    const key=await local.world(spec as Atlas);
    const db=await database();
    await new Promise<void>((resolve,reject)=>{
      const range=IDBKeyRange.bound([key],[key,[]]);
      const request=db.transaction("sites").objectStore("sites").openCursor(range);
      request.onerror=()=>reject(request.error);
      request.onsuccess=()=>{
        const cursor=request.result;
        if(!cursor) return resolve();
        if(sites.length>=20000) return reject(Error("large"));
        const [,x,y]=cursor.key as Address;
        const row=cursor.value as Site;
        sites.push([x,y,row.locked,row.ids]);
        for(const id of row.ids) if(id) assets.add(id);
        cursor.continue();
      };
    });
  }
  let total=0;
  for(const id of assets){
    let info=archive?known.get(id):undefined;
    if(!info){
      const {bytes,subject}=await read(id);
      info=[id,bytes.byteLength,finishOf(subject)];
      if(archive)known.set(id,info);
      else payload.push(bytes);
    }
    if((total+=info[1])>maxBytes&&!archive) throw Error("large");
    shapes.push(info);
  }
  if(shapes.length>8192)throw Error("large");
  const text=JSON.stringify({map,hour,weather,sites,shapes,art,regions,cycle});
  const length=new TextEncoder().encode(text).length;
  if(length>4194304 || (!archive&&total+length+8>maxBytes)) throw Error("large");
  return {text,payload};
}
function bundle(text:string,payload:ArrayBuffer[]){
  const json=new TextEncoder().encode(text);
  const header=new DataView(new ArrayBuffer(8));
  header.setUint32(0,magic);
  header.setUint32(4,json.length);
  return new Blob([header.buffer,json,...payload],{type:"application/octet-stream"});
}

export async function packWorld(map:string,hour:number,weather:string,settings:SceneSettings={}) {
  const {text,payload}=await snapshot(map,hour,weather,settings);
  return bundle(text,payload);
}

const known=new Map<string,Bundle["shapes"][number]>();
const worldKey=(map:string)=>fingerprint(new TextEncoder().encode(map).buffer);
function encode(bytes:ArrayBuffer){
  const a=new Uint8Array(bytes);
  let raw="";
  for(let i=0;i<a.length;i+=8192)raw+=String.fromCharCode(...a.subarray(i,i+8192));
  return btoa(raw);
}
async function index(action:"save"|"list"|"open",map="",text=""){
  const db=await database();
  return new Promise<string[]>((resolve,reject)=>{
    const tx=db.transaction("worlds",action==="save"?"readwrite":"readonly");
    const table=tx.objectStore("worlds");
    const req=action==="list"?table.getAllKeys():action==="save"?table.put(text,map):table.get(map);
    tx.oncomplete=()=>resolve(action==="list"?req.result as string[]:[String(req.result)]);
    tx.onabort=()=>reject(tx.error??Error("storage"));
  });
}
export async function savedWorlds(){
  return (await (isDesktopRuntime()?worldStore("list"):index("list"))).filter(map=>!!recipe(map));
}
export async function keepWorld(map:string,hour:number,weather:string,settings:SceneSettings={}){
  const {text}=await snapshot(map,hour,weather,settings,true);
  if(!isDesktopRuntime()){await index("save",map,text);return;}
  const key=await worldKey(map);
  const missing=await worldStore("save",key,text);
  for(const id of missing)await worldStore("put",id,encode((await read(id)).bytes));
  if(missing.length&&(await worldStore("save",key,text)).length)throw Error("storage");
}
export async function restoreWorld(map:string){
  const desktop=isDesktopRuntime();
  const [text]=await (desktop?worldStore("open",await worldKey(map)):index("open",map));
  if(JSON.parse(text).map!==map)throw Error("invalid");
  return unpack(bundle(text,[]),true);
}
export function unpackWorld(file:Blob){return unpack(file,false);}
async function unpack(file:Blob,localCopy:boolean) {
  if(file.size>maxBytes || file.size<9) throw Error("invalid");
  const head=new DataView(await file.slice(0,8).arrayBuffer());
  let offset=8+head.getUint32(4);
  if(head.getUint32(0)!==magic || offset>Math.min(file.size,4194312)) throw Error("invalid");
  const {map,hour,weather,sites,shapes,art,regions=[],cycle=false}=JSON.parse(await file.slice(8,offset).text()) as Bundle;
  const spec=recipe(map);
  if(!spec || typeof cycle!=="boolean" || (art!==undefined && !validArt(art,spec.design?.motifs.length??0)) ||
     !Array.isArray(regions) || regions.length>512 || !Number.isFinite(hour) || hour<0 || hour>=24 ||
     !["clear","cloud","overcast","rain","storm","fog","snow"].includes(weather) ||
     !Array.isArray(sites) || sites.length>20000 || !Array.isArray(shapes) || shapes.length>8192)
    throw Error("invalid");
  const names=new Map(motifsOf(spec.design).flatMap(m=>m.asset?[[m.asset,m.name] as const]:[]));
  for(const {base,asset,from} of regions) {
    if(!motifsOf(spec.design).some(m=>m.asset===base) || !names.has(base) ||
       typeof asset!=="string" || !validId(asset) || !Number.isFinite(from) || from<0 || from>limit*2)
      throw Error("invalid");
    names.set(asset,names.get(base)!);
  }
  const cells=new Set<string>();
  for(const [x,y,locked,ids] of sites){
    if(!spec.design || !names.size || ![x,y].every(n=>Number.isInteger(n)&&Math.abs(n)<=345) ||
      typeof locked!=="boolean" || cells.has(x+","+y) || !Array.isArray(ids) || ids.length>8)
      throw Error("invalid");
    cells.add(x+","+y);
    const slots=ids.length?tile(spec as Atlas,x,y).blocks.filter(b=>!!repeatable(spec as Atlas,b)):[];
    for(const [i,id] of ids.entries()){
      if(id===null) continue;
      if(!slots[i] || typeof id!=="string" || !validId(id)) throw Error("invalid");
      names.set(id,names.get(slots[i].asset!)!);
    }
  }
  if(names.size!==shapes.length) throw Error("missing");
  const packets=new Map<string,Packet>(),profiles=new Set<string>();
  for(const [id,size,finish] of shapes){
    if(!names.has(id) || packets.has(id) || !Number.isInteger(size) || size<=0 || size>3200000 ||
        (!localCopy && offset+size>file.size) || ![0,1,2].includes(finish)) throw Error("invalid");
    const bytes=localCopy ? (isDesktopRuntime() ?
      Uint8Array.from(atob((await worldStore("read",id))[0]),c=>c.charCodeAt(0)).buffer:(await read(id)).bytes)
      :await file.slice(offset,offset+size).arrayBuffer();
    if(!localCopy)offset+=size;
    if(bytes.byteLength!==size) throw Error("invalid");
    if(await fingerprint(bytes)!==id) throw Error("invalid");
    const {vertices}=surfaceData(bytes);
    profiles.add(await silhouette(vertices));
    profiles.add(await fingerprint(footprint(vertices)));
    packets.set(id,{bytes,subject:["matte ","glass ","brass "][finish]+names.get(id)});
  }
  if(offset!==file.size) throw Error("invalid");
  if(spec.design && packets.size) {
    const key=await local.world(spec as Atlas),db=await database();
    await new Promise<void>((resolve,reject)=>{
      const tx=db.transaction(["shapes","sites","silhouettes"],"readwrite");
      tx.oncomplete=()=>resolve();
      tx.onabort=()=>reject(tx.error??Error("conflict"));
      const store=tx.objectStore("shapes"),areas=tx.objectStore("sites");
      for(const [id,packet] of packets){
        const req=store.getKey(id);
        req.onsuccess=()=>{if(!req.result) store.add(packet,id);};
      }
      for(const hash of profiles) tx.objectStore("silhouettes").put(true,[key,hash]);
      for(const [x,y,locked,ids] of sites){
        const addr=[key,x,y],req=areas.get(addr);
        req.onsuccess=()=>{
          const prior=req.result as Site|undefined;
          // Never silently rewrite an already visited district.
          if(prior && JSON.stringify(prior.ids)!==JSON.stringify(ids)) {tx.abort();return;}
          const slots:string[]=[];
          ids.forEach((id,i)=>{if(id) slots[i]=id;});
          areas.put({locked:!!prior?.locked || locked,ids:slots},addr);
        };
      }
    });
  }
  return {map,hour,weather,art,regions,cycle};
}

export function surfaces(a:Atlas,io=local){
  const climate=new T.Vector3(0,0,a.design.gloss);
  const shapes=new Map<string,ReturnType<typeof decodeSurface>>();
  const pending=new Map<string,Promise<void>>(),failed=new Set<string>();
  const roots=new Set(motifsOf(a.design).flatMap(m=>m.asset?[m.asset]:[]));
  const active=new Map<string,Area>(),subjects=new Map<string,string>();
  const world=roots.size?io.world(a).catch(()=>""):Promise.resolve("");
  const blocked=new Set<string>(),originals=new Set<string>();
  let closed=false,revision=0,readOnly=false,done=0,seconds=10,busy=false;
  let x=Infinity,y=Infinity,legacy:Region[]=[];
  let nextAbort:AbortController|undefined;
  const address=async(i:number,j:number):Promise<Address>=>{
    const id=await world;
    if(!id) throw Error("storage");
    return [id,i,j];
  };
  const slotsAt=(i:number,j:number)=>tile(a,i,j).blocks.filter(b=>!!repeatable(a,b));
  function ensure(id:string){
    if(pending.has(id)) return pending.get(id);
    if(closed || shapes.has(id) || failed.has(id) || !validId(id)) return;
    const task=io.read(id).then(async({bytes,subject,seconds:elapsed}:Packet)=>{
      if(closed) return;
      const shape=decodeSurface(bytes,climate,subject);
      shapes.set(id,shape);revision++;
      if(roots.has(id)){
        if(typeof elapsed==="number" && Number.isFinite(elapsed))
          seconds=Math.max(seconds,Math.min(420,elapsed));
        const positions=shape.geometry.getAttribute("position") as T.InterleavedBufferAttribute;
        const vertices=positions.data.array as Float32Array;
        const [hash,profile]=await Promise.all([silhouette(vertices),fingerprint(footprint(vertices))]);
        if(!closed){originals.add(hash);originals.add(profile);subjects.set(id,subject);}
      }
    }).catch(()=>{if(!closed){failed.add(id);revision++;}}).finally(()=>{pending.delete(id);});
    pending.set(id,task);
    return task;
  }
  const ready=Promise.all([...roots].map(ensure));
  function resolve(b:Block,i:number,j:number){
    if(!b.asset) return;
    const area=active.get(i+","+j);
    const slot=area?.slots.findIndex(s=>s.x===b.x && s.y===b.y && s.group===b.group)??-1;
    return area?.site.ids[slot]??regionAsset(b,i,j,legacy);
  }
  function loadArea(area:Area,lock:boolean){
    const {i,j}=area;
    const load=++area.load;
    const current=()=>!closed && load===area.load && active.get(i+","+j)===area;
    return address(i,j).then(key=>io.site(key,lock?"lock":undefined)).then(async row=>{
      if(!current()) return;
      area.site=row;
      await Promise.all(row.ids.map(ensure));
      if(current()) revision++;
    }).catch(()=>{if(current()) area.site.locked=true;});
  }
  // Read one extra ring from disk. Only the visible ring is sealed, never
  // speculative terrain. Replay reads the same records without writing.
  function focus(cx:number,cy:number,regions:Region[],replay=false){
    if(closed || !roots.size) return;
    if(!Number.isSafeInteger(cx) || !Number.isSafeInteger(cy) ||
       Math.max(Math.abs(cx),Math.abs(cy))>sector(limit)) return;
    const change=legacy!==regions && JSON.stringify(legacy)!==JSON.stringify(regions);
    if(x===cx && y===cy && readOnly===replay && !change) return;
    x=cx;y=cy;readOnly=replay;
    legacy=regions;
    if(change) revision++;
    if(replay) cancel();
    else if(target && !nextAbort?.signal.aborted && Math.max(Math.abs(target.i-x),Math.abs(target.j-y))<=radius){
      // A miss is also a timing sample. Otherwise a slow device can keep
      // cancelling at the same distance and never complete a single asset.
      seconds=Math.min(420,Math.max(seconds*1.5,(performance.now()-started)/800));
      cancel();
    }
    for(const [id,row] of active)
      if(Math.max(Math.abs(row.i-x),Math.abs(row.j-y))>radius+1) active.delete(id);
    for(let i=x-radius-1;i<=x+radius+1;i++) for(let j=y-radius-1;j<=y+radius+1;j++){
      const id=i+","+j;
      const visible=Math.max(Math.abs(i-x),Math.abs(j-y))<=radius && !replay;
      let row=active.get(id);
      if(!row){
        const slots=slotsAt(i,j);
        if(!slots.length) continue;
        row={i,j,slots,site:vacant(),load:0,loaded:Promise.resolve(),visible:false};
        active.set(id,row);
        if(!visible) row.loaded=loadArea(row,false);
      }
      if(visible && !row.visible) row.loaded=loadArea(row,true);
      row.visible=visible;
      if(legacy.length) for(const b of row.slots) void ensure(regionAsset(b,i,j,legacy)!);
    }
    revision++;
  }
  async function prime(p:Pose["p"],regions:Region[],visited:string[]){
    if(!roots.size) return;
    // Old saves only recorded 30 m survey cells. Preserve their old skyline.
    for(const key of visited){
      const [u,v]=key.split(",").map(Number);
      if(!Number.isFinite(u+v) || Math.max(Math.abs(u),Math.abs(v))*30>limit+30) continue;
      for(let i=sector(u*30);i<=sector((u+1)*30);i++)
        for(let j=sector(v*30);j<=sector((v+1)*30);j++) blocked.add(i+","+j);
    }
    focus(sector(p.x),sector(p.y),regions);
    await Promise.all([...active.values()].map(r=>r.loaded));
    await Promise.all(pending.values());
  }
  // Called only after the renderer has detached every mesh no longer needed.
  function sweep(){
    const keep=new Set(roots);
    for(const row of active.values()) for(const b of row.slots){
      const id=resolve(b,row.i,row.j);
      if(id) keep.add(id);
    }
    for(const id of failed) if(!keep.has(id)) failed.delete(id);
    for(const [id,shape] of shapes) if(!keep.has(id)){
      shape.geometry.dispose();shape.material.dispose();shapes.delete(id);
    }
  }
  const exhausted=new Set<string>(),attempts=new Map<string,number[]>();
  let target:Target|undefined,started=0;
  const cancel=()=>nextAbort?.abort();
  function steer(s:Pose){
    if(!target || Math.hypot(s.v.x,s.v.y)<2) return;
    const east=target.i*span-s.p.x,north=target.j*span-s.p.y;
    if(east*s.v.x+north*s.v.y<0) cancel();
  }
  async function advance(s:Pose){
    if(closed || readOnly || busy || !subjects.size || !Number.isFinite(x+y)) return false;
    const controller=nextAbort=new AbortController(),signal=controller.signal;
    busy=true;
    try{
      const options=ahead(s,seconds);
      const keys=new Set(options.map(t=>t.i+","+t.j));
      for(const key of exhausted.keys()) if(!keys.has(key)) exhausted.delete(key);
      for(const key of attempts.keys()) if(!keys.has(key)) attempts.delete(key);
      for(const option of options){
        const {i,j}=option,key=i+","+j;
        if(exhausted.has(key) || blocked.has(key)) continue;
        const slots=slotsAt(i,j);
        if(!slots.length){exhausted.add(key);continue;}
        // A turn can happen while IndexedDB is still opening. Track the
        // tentative destination before the first asynchronous read.
        target=option;
        started=performance.now();
        const coord=await address(i,j);
        const seen=()=>signal.aborted || closed || readOnly ||
          Math.max(Math.abs(i-x),Math.abs(j-y))<=radius;
        if(seen()) return false;
        const row=await io.site(coord);
        if(seen()) return false;
        // A poor fit for one lot must not starve the rest of a district.
        // Prefer untried lots, then retry each with its own deterministic seed.
        const tried=attempts.get(key)??[];
        let slot=-1,attempt=3;
        for(const [index,b] of slots.entries()){
          const tries=tried[index]??0;
          if(!row.ids[index] && subjects.has(b.asset!) && tries<attempt){
            slot=index;attempt=tries;
          }
        }
        if(row.locked || slot<0){exhausted.add(key);continue;}
        const base=slots[slot].asset!;
        const {subject,seed}=variation(a,i,j,slot,subjects.get(base)!,attempt);
        const space=await globalThis.navigator?.storage?.estimate?.();
        if(space?.quota && space.quota-(space.usage??0)<12*1024*1024) throw Error("storage");
        if(seen()) return false;
        started=performance.now();
        try{
          const next=await io.candidate(subject,seed,signal);
          if(seen()) return false;
          seconds=.65*seconds+.35*(performance.now()-started)/1000;
          if(roots.has(next.id) || originals.has(next.outline) ||
            (next.profile && originals.has(next.profile))) throw Error("duplicate");
          if(fit(slots[slot],next.size).coverage<.42) throw Error("invalid");
          const saved=await io.site(coord,{slot,signal,...next});
          if(saved.ids[slot]!==next.id) continue;
          done++;
          delete tried[slot];
          const area=active.get(key);
          if(area && !area.visible && !closed) area.loaded=loadArea(area,false);
          return true;
        }catch(error){
          if(signal.aborted) return false;
          if(!(error instanceof Error) || !["duplicate","invalid","fragmented"].includes(error.message)) throw error;
          tried[slot]=attempt+1;
          attempts.set(key,tried);
          return false;
        }
      }
      return false;
    }finally{
      nextAbort=undefined;target=undefined;busy=false;
    }
  }
  return {
    ready,prime,focus,resolve,sweep,advance,steer,cancel,climate,
    subject:(id:string)=>subjects.get(id),
    get:(id:string)=>shapes.get(id),revision:()=>revision,missing:()=>failed.size,
    generated:()=>done,resident:()=>shapes.size,
    dispose(){
      closed=true;cancel();active.clear();subjects.clear();blocked.clear();
      for(const shape of shapes.values()){shape.geometry.dispose();shape.material.dispose();}
      shapes.clear();
    },
  };
}
