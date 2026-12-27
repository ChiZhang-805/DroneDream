import type { Lens } from "./camera";
import type { CameraKey, Sample } from "../library";
import type { State } from "../control/pilot";
import { angle, clamp } from "../world/space";

export function score(s: State) {
  if (s.result !== "complete") return 0;
  const stability = 35 * clamp(1 - Math.max(0,s.peakAcceleration - 2) / 8, 0, 1);
  const reserve = 20 * clamp(s.energy / 35, 0, 1);
  const framing = s.photos ? 20 * clamp(s.lastQuality / 50, 0, 1) : 20;
  return Math.round(25 + stability + reserve + framing);
}

export function keyframe(l: Lens, t: number): CameraKey {
  const { view, pan, pitch, zoom, distance, lift, fov } = l;
  return { t, view, pan, pitch, zoom, distance, lift, fov };
}
export function compose(l: Lens, pose: State, frames: CameraKey[], cursor: number): Lens {
  if (frames.length) {
    const b = frames.find(k => k.t > cursor) ?? frames.at(-1)!;
    const a = frames[frames.indexOf(b) - 1] ?? b;
    const f = a === b ? 0 : clamp((cursor-a.t)/(b.t-a.t),0,1);
    const unit = Math.PI / 180;
    return { ...l, view: f === 1 ? b.view : a.view, shot: 0,
      fov:(a.fov??l.fov)*(1-f)+(b.fov??l.fov)*f,
      pan: a.pan + angle((b.pan - a.pan) * unit) / unit * f,
      pitch: a.pitch + (b.pitch-a.pitch)*f, zoom: a.zoom + (b.zoom-a.zoom)*f,
      lift: a.lift + (b.lift-a.lift)*f, distance: a.distance + (b.distance-a.distance)*f };
  }
  if (!l.director || !pose.armed || l.comfort) return l;
  const { phase } = pose;
  const vision=pose.vision && pose.t>=pose.vision.t && pose.t-pose.vision.t<.65?pose.vision:undefined;
  if(phase==="observe" && pose.stops[0]?.look && vision?.label==="facade"){
    const clarity=clamp(vision.confidence,0,1)*(1-clamp(Math.abs(vision.balance)*2,0,1));
    return {...l,view:1,shot:0,pan:0,zoom:1+.16*clarity};
  }
  if(phase==="cruise" && pose.range.length===25 && pose.flight>4) {
    const left=Math.min(...pose.range.slice(0,8)),right=Math.min(...pose.range.slice(-8));
    if(Math.min(left,right)<7 || vision?.label==="canopy")
      return {...l,view:2,shot:0,pan:0,lift:2.4,distance:2.2};
    if(vision?.label==="water" || pose.p.z>30) return {...l,view:4,shot:0,pan:0,distance:5};
  }
  const [view, shot] = phase === "landing" ? [2,0] : phase === "observe" ? [3,1]
    : phase === "return" ? [4,0] : pose.flight < 4 ? [2,2] : [0,0];
  return { ...l, view, shot, pan: 0 };
}

// Work in source seconds. A slow-motion clip uses less of the original.
export function cuts(track: Sample[], seconds:number, rate=1, heroFirst=false) {
  if (track.length<2 || !(seconds>0) || !(rate>0) || ![seconds,rate].every(Number.isFinite))
    return {duration:0,source:()=>0};
  const start=track[0].t, duration=track.at(-1)!.t-start;
  const length=Math.min(duration,seconds*rate), edge=length/4;
  // Prefer sustained, well-observed moments. Do not build the highlight
  // around an isolated sharp frame in a rapid turn or braking manoeuvre.
  let best:Sample|undefined,bestScore=-Infinity;
  for(let i=1;i<track.length-1;i++){
    const s=track[i],last=track[i-1],next=track[i+1];
    const dt=next.t-last.t;
    if(s.t<=start+edge || s.t>=start+duration-edge || s.reason || !(dt>0) ||
       (s.phase!=="observe" && s.photoScore===undefined && !s.vision))continue;
    const v=s.vision;
    const optical=v && v.label!=="unknown" && Math.abs(s.t-v.t)<.65?
      21*v.confidence*(1-Math.min(.85,Math.abs(v.balance)))+10*Math.min(1,v.detail*6):0;
    const motion=Math.min(36,Math.abs(angle(next.yaw-last.yaw))*15/dt+
      .4*Math.hypot(next.a.x-last.a.x,next.a.y-last.a.y,next.a.z-last.a.z)/dt);
    const rank=(s.photoScore??0)+optical-motion-s.speed*.75+(s.phase==="observe"?6:0);
    if(Number.isFinite(rank) && rank>bestScore){best=s;bestScore=rank;}
  }
  const middle=best ? best.t-start : duration/2;
  const opening={from:0,span:edge};
  const hero={from:clamp(middle-edge,edge,duration-3*edge),span:2*edge};
  const landing={from:duration-edge,span:edge};
  const parts=heroFirst?[hero,opening,landing]:[opening,hero,landing];
  return {
    duration:length/rate,
    source(elapsed:number) {
      if (elapsed>=length/rate) return duration;
      let t=Math.max(0,elapsed*rate);
      for (const part of parts) {
        if (t<part.span) return part.from+t;
        t-=part.span;
      }
      return duration;
    },
  };
}
export function reel(track: Sample[],elapsed:number,length:number) {
  return cuts(track,length).source(elapsed);
}

// Keep the user's setting as the ceiling. Sustained poor frames reduce
// rendering cost. A single slow frame or tab switch cannot cause a change.
export class Quality {
  private stalls=0;
  private smooth=0;
  economy=false;
  private samples:number[]=[];
  recommended?:number;
  measure(l:Lens,fps:number,busy:boolean) {
    if(busy || this.recommended!==undefined || !l.adaptive || l.quality===4 || !(fps>0)) return;
    this.samples.push(fps/Math.min(60,l.fps||60));
    if(this.samples.length<3) return;
    const steady=this.samples.sort((a,b)=>a-b)[1];
    this.recommended=clamp(l.quality+(steady<.48?-2:steady<.78?-1:steady>.98?1:0),0,3);
    if(this.tier>this.recommended){
      // The same three samples also feed update(). Don't downgrade twice.
      this.tier=this.recommended;
      this.pressure=this.recovery=0;
    }
  }
  private pressure = 0;
  private recovery = 0;
  tier = 3;
  update(l: Lens, fps: number, busy: boolean, airborne=false) {
    // A saturated graphics queue can take longer than a normal sampling
    // window. Only adapt the spectator pass, never observation photos.
    if(!l.adaptive || l.quality===4){
      this.stalls=this.smooth=0;
      this.economy=false;
    }else if(!busy && fps>0){
      this.stalls=fps<10?this.stalls+1:0;
      this.smooth=fps>Math.min(36,(l.fps||60)*.85)?this.smooth+1:0;
      if(this.stalls>=2){this.economy=true;this.tier=0;}
      if(this.smooth>=15)this.economy=false;
    }
    if (!l.adaptive || l.quality === 4 || busy) {
      this.pressure = this.recovery = 0;
      if (!l.adaptive || l.quality === 4) this.tier = 3;
      return;
    }
    this.tier = Math.min(l.quality, this.tier);
    const target = Math.min(60,l.fps || 60);
    this.pressure = fps < target*.74 ? this.pressure+1 : 0;
    this.recovery = fps > target*.93 ? this.recovery+1 : 0;
    // A reduced resolution reaching 60 fps is not evidence the original
    // resolution can sustain it. Probe above the benchmark only on the ground.
    const ceiling=airborne?Math.min(l.quality,this.recommended??l.quality):l.quality;
    if (this.pressure >= 3 || (this.recovery >= 10 && this.tier<ceiling)) {
      this.tier = clamp(this.tier + (this.pressure ? -1 : 1),0,l.quality);
      this.pressure = this.recovery = 0;
    }
  }
  current(l: Lens) {
    return l.adaptive && l.quality !== 4 ? Math.min(l.quality,this.tier) : l.quality;
  }
}
