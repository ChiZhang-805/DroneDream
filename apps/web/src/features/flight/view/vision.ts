import {network} from "../models/infer";
import opticalWeights from "../models/proximity.json";
import outdoorWeights from "../models/outdoors.json";
import climateWeights from "../models/climate.json";
import sight from "../models/sight.json";
import sites from "../models/sites.json";
import {landmarks,isVisual,type Landmark,type VisualTarget} from "../world/space";
import {swatches} from "../world/mind";

// A clipped ray reports the sensor limit. It does not measure a surface.
export function imageDepth(s:{range:number[];rangeLimit:number;sight:number;scan:number;t:number;dropoutUntil:number}){
  return !s.dropoutUntil && s.t>=s.scan && s.t-s.scan<.14 && s.range.length===25 &&
    s.range[12]>0 && s.range[12]<Math.min(s.rangeLimit,s.sight) ? s.range:[];
}

// Centre crop, nine rows of six pixels. Training photos are top-down,
// while the live GL sensor reads bottom-up. No pose, range or map inputs.
export function appearance(pixels:ArrayLike<number>,bottomUp=false) {
  if(pixels.length!==96*54*4)return [];
  const cells:number[]=[];
  for(let y=0;y<54;y+=6)for(let x=12;x<84;x+=6){
    let light=0,red=0,blue=0,dx=0,dy=0;
    for(let j=0;j<6;j++)for(let i=0;i<6;i++){
      const k=4*((bottomUp?53-y-j:y+j)*96+x+i);
      const r=pixels[k],g=pixels[k+1],b=pixels[k+2];
      light+=g;red+=r-g;blue+=b-g;
      dx+=Math.abs(g-pixels[k-3]);
      if(y+j)dy+=Math.abs(g-pixels[k+(bottomUp?384:-384)+1]);
    }
    cells.push(Math.round(light/36),Math.round(red/36),Math.round(blue/36),
      Math.round(dx/36),Math.round(dy/36));
  }
  return cells;
}

export function fabricColor(rgb:number[]) {
  const scale=Math.max(...rgb);
  if(scale<32) return;
  if(Math.min(...rgb)/scale>.83) return scale>145?swatches[4]:scale<68?swatches[5]:undefined;
  let best=.12, match:string|undefined;
  for(const hex of swatches) {
    const reference=[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
    const max=Math.max(...reference);
    const error=reference.reduce((d,c,i)=>d+(c/max-rgb[i]/scale)**2,0);
    if(error<best) {best=error;match=hex;}
  }
  return match;
}

// A lightweight visual vocabulary in feature space. Relative green/blue
// coverage, vertical & horizontal edge support, texture and depth continuity.
// Predictions describe appearance, never a specific building identity.
const visual=[
  ["canopy",.68,.04,.1,.12,.18,.25],["canopy",.37,.08,.23,.24,.31,.42],
  ["facade",.02,.08,.27,.19,.16,.95],["facade",.04,.08,.13,.14,.1,.77],
  ["sky",.01,.85,.01,.01,.01,0],["open",.14,.13,.02,.04,.03,0],
  ["open",.02,.04,.04,.1,.05,.09],["water",.02,.55,.05,.15,.07,.07],
] as const;
// Four horizon strips per bearing. WebGL readback starts at the lower left.
// Keep the training representation independent of HUD, crop and scene labels.
export function retina(pixels:ArrayLike<number>,width:number,height:number) {
  const cells:number[]=[];
  if(width!==96 || height!==54 || pixels.length!==width*height*4) return cells;
  for(let col=0;col<12;col++) for(let row=0;row<4;row++) {
    let r=0,g=0,b=0,square=0;
    for(let x=col*8;x<col*8+8;x++) for(let y=7+row*10;y<17+row*10;y++) {
      const i=4*(y*width+x);
      r+=pixels[i];g+=pixels[i+1];b+=pixels[i+2];square+=pixels[i+1]**2;
    }
    cells.push(Math.round(r/80),Math.round(g/80),Math.round(b/80),
      Math.round(Math.sqrt(Math.max(0,square/80-(g/80)**2))));
  }
  return cells;
}

// Calibrated for the standard forward optics. Compare reflected views so
// handedness of the scene cannot introduce a persistent yaw bias.
function pair(zh:string,en:string,weights:number[][][][]) {
  const complete=()=>weights.length===2;
  return [
    network([zh+" · 日间",en+" · daylight"],weights[0],96,1,complete),
    network([zh+" · 天气",en+" · weather"],weights[1],96,1,complete)
  ];
}
export const cameras={
  landmarks:[network(["地标识别","Landmark recognition"],sites,540,landmarks.length+1)],
  base:pair("基础","Base",opticalWeights),
  outdoor:pair("室外","Outdoor",outdoorWeights),
  climate:pair("多气候","Climate",climateWeights),
  sight:pair("近障感知","Proximity",sight)
};

export function proximity(cells:number[],generated=false) {
  // The additional encoders have only seen procedural exteriors. Keep the
  // original calibration for the campus, indoor worlds and unknown sources.
  if(cells.length!==192 || !cells.every(v=>Number.isFinite(v)&&v>=0&&v<=255)) return;
  const run=(model:typeof cameras.base[number],start:number,step:number)=>{
    const x=Array.from({length:96},(_,i)=>cells[(start+step*Math.floor(i/16))*16+i%16]/128-1);
    return model.predict(x)[0];
  };
  return [0,3,6].map(i=>{
    const score=(models:typeof cameras.base)=>models.reduce((sum,layers)=>
      sum+1/(1+Math.exp(-.5*(run(layers,i,1)+run(layers,i+5,-1)))),0)/models.length;
    const original=score(cameras.base);
    if(!generated) return original;
    // First log-odds offset on the held-out station grid that recovers
    // the previous close-range recall. Never changes a measured range.
    const p=score(cameras.climate);
    const calibrated=p/(p+(1-p)*Math.exp(-.35));
    const previous=(original+score(cameras.outdoor)+calibrated)/3;
    const v=score(cameras.sight);
    return (previous+v+v/(v+(1-v)*Math.exp(-.35)))/3;
  });
}

type Reading={name:Landmark;score:number;source?:"clip"};
export function identify(cells:number[]):Reading|undefined {
  if(cells.length!==540 || !cells.every(Number.isFinite))return;
  let mean=0,edges=0;
  for(let i=0;i<cells.length;i+=5){mean+=cells[i];edges+=cells[i+3]+cells[i+4];}
  mean/=108;
  if(mean<25 || mean>240 || edges<108)return;
  const input=cells.map((value,i)=>Math.max(-3,Math.min(3,
    i%5===0?(value-mean)/64:value/(i%5<3?48:24))));
  const posterior=(x:number[])=>{
    const logits=cameras.landmarks[0].predict(x),max=Math.max(...logits);
    const scores=logits.map(z=>Math.exp(z-max)),sum=scores.reduce((a,b)=>a+b,0);
    return scores.map(p=>p/sum);
  };
  const a=posterior(input);
  const b=posterior(input.map((_,i)=>input[i+5*(11-2*(Math.floor(i/5)%12))]));
  for(const [i,[,name]] of landmarks.entries()){
    const score=Math.min(a[i+1],b[i+1]);
    if(score>=.88)return {name,score};
  }
}

export type Vision=ReturnType<typeof recognize>;
export function recognize(pixels:ArrayLike<number>,width:number,height:number,depth:number[],generated=false,bottomUp=false) {
  let green=0,blue=0,dx=0,dy=0,edges=0,sum=0,cx=0,n=0,light=0;
  let centralGreen=0,centralCount=0;
  for(let y=Math.floor(height*.2);y<height*.8;y++) for(let x=Math.floor(width*.19);x<width*.81;x++) {
    const i=4*(x+y*width),r=pixels[i],g=pixels[i+1],b=pixels[i+2];
    const leaf=g>r*1.09 && g>b*1.08;
    if(leaf) green++;
    if(Math.abs(x-width*.5)<width*.09 && Math.abs(y-height*.5)<height*.15){
      centralCount++;
      if(leaf) centralGreen++;
    }
    if(b>r*1.15 && b>g*1.02) blue++;
    const horizontal=Math.abs(g-pixels[i-3])>24, vertical=Math.abs(g-pixels[i-4*width+1])>24;
    if(horizontal) dx++;
    if(vertical) dy++;
    if(horizontal||vertical) {edges++;cx+=x;}
    light+=.2126*r+.7152*g+.0722*b;
    sum+=g;n++;
  }
  const centre=depth.length===7?depth:depth.slice(9,16);
  const d=centre[3]??0;
  const continuity=d>0 && d<29 ? centre.filter(v=>Math.abs(v-d)<Math.max(.65,d*.16)).length/7:0;
  const x=[green/n,blue/n,dx/n,dy/n,edges/n,continuity];
  const result=visual.map(([label,...row])=>{
    const distance=row.reduce<number>((v,value,i)=>v+(x[i]-value)**2,0);
    return {label,distance};
  }).sort((a,b)=>a.distance-b.distance)[0];
  const confidence=Math.max(0,1-Math.sqrt(result.distance));
  // A textured wall or a bridge can be the nearest prototype to foliage
  // without having its colour. Do not invent a subject in ambiguous frames.
  const unsupported=(result.label==="canopy" && (green/n<.22 || centralGreen<.34*centralCount)) ||
    (result.label==="water" && blue/n<.28) || (result.label==="facade" && !continuity);
  const label=confidence<.53 || sum/n<24 || sum/n>243 || unsupported ? "unknown":result.label;
  const brightness=n?light/n:128;
  const exposure=brightness<88?Math.min(1.45,88/Math.max(1,brightness)):brightness>181?
    Math.max(.74,181/brightness):1;
  const landmark=generated && width===96 && height===54 ? identify(appearance(pixels,bottomUp)) : undefined;
  return {label,confidence,...(landmark?{landmark}:{}),...(brightness>30 && brightness<237 && edges/n>.005 && width===96 && height===54
    ?{near:proximity(retina(pixels,width,height),generated)}:{}),...(Number.isFinite(exposure)?{exposure}:{}),person:undefined as {index:number;color:string}|undefined,detail:edges/n,balance:edges?cx/(edges*width)-.5:0,range:d};
}
// The relative margin is a ranking signal, not a calibrated probability.
export function visualMatch(name:VisualTarget,data:{similarity:number;margin:number;agreement:number}):Reading|undefined{
  if(!isVisual(name) || !data)return;
  const {similarity,margin,agreement}=data;
  if(!Number.isFinite(similarity) || similarity<.21 || similarity>1 || !Number.isFinite(margin) ||
    margin<.01 || margin>2 || (agreement!==2 && agreement!==3))return;
  return {name,source:"clip",score:Math.min(1,.88+margin)};
}

export async function compareFrame(v:Vision,query:Landmark|undefined,pixels:Uint8Array|Uint8ClampedArray,bottomUp=false){
  if(!isVisual(query))return v;
  delete v.landmark;
  if(pixels.length!==96*54*4)return v;
  const rgba=new Uint8Array(pixels.length);
  for(let i=0;i<54;i++)rgba.set(pixels.subarray(i*384,i*384+384),384*(bottomUp?53-i:i));
  return new Promise<Vision>(resolve=>{
    let ws:WebSocket;
    try{ws=new WebSocket("ws://127.0.0.1:17487/recognize");}catch{resolve(v);return;}
    const end=()=>{
      clearTimeout(timer);
      ws.onclose=ws.onerror=ws.onopen=ws.onmessage=null;
      ws.close();
      resolve(v);
    };
    const timer=setTimeout(end,bottomUp?320:3500);
    ws.onclose=ws.onerror=end;
    ws.onopen=()=>ws.send(new Blob([query.slice(7)+"\n",rgba]));
    ws.onmessage=event=>{
      try{
        if(typeof event.data!=="string" || event.data.length>256)return;
        const result=visualMatch(query,JSON.parse(event.data));
        if(result)v.landmark=result;
      }catch{ /* Busy, missing or invalid inference leaves this view unconfirmed. */ }
      finally{end();}
    };
  });
}

export function visionName(v:Vision,zh:boolean) {
  if(isVisual(v.landmark?.name))return v.landmark.name.slice(7)+" · CLIP";
  if(v.landmark)return (zh?landmarks.find(([,en])=>en===v.landmark?.name)?.[0]:v.landmark.name)
    +" · "+Math.round(v.landmark.score*100)+"%";
  return zh ? {sky:"天空",canopy:"植被",facade:"建筑立面",water:"水面",open:"开阔区域",unknown:"待确认"}[v.label] : v.label;
}
