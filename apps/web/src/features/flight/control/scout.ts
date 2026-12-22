import weights from "../models/guidance.json";
import {angle, clamp, flat, offset, point, towards, type Point} from "../world/space";

export type Scan = {p:Point; hits:Point[]; shots:number; beams?:Point[]; yaw?:number; reach?:number};
export type Fix = {p:Point; t:number; error:number; confidence:number; matches?:number};

// Compact, map-local memories. Positive half-metres are static returns,
// negative values mean clear to that distance. Zero means occluded or unknown.
type Station={p:Point;yaw:number;profile:number[]};
export type SurveyMemory={stations:Station[];compared:number;changes:number};
export function remember(prior:SurveyMemory|undefined,scans:Scan[]):SurveyMemory {
  const old=prior?.stations??[], stations=old.slice();
  let compared=0,changes=0;
  const nearby=(a:Station,b:Station)=>flat(a.p,b.p)<.45 &&
    Math.abs(a.p.z-b.p.z)<.25 && Math.abs(angle(a.yaw-b.yaw))<.04;
  for(const scan of scans){
    if(scan.yaw===undefined || !scan.reach || scan.beams?.length!==73)continue;
    const profile=scan.beams.map(q=>{
      const d=flat(scan.p,q);
      if(d>=scan.reach!-.02)return -Math.round(d*2);
      return scan.hits.some(p=>flat(p,q)<.01)?Math.round(d*2):0;
    });
    const current={p:scan.p,yaw:scan.yaw,profile};
    const match=old.find(a=>nearby(current,a));
    if(match){
      const shift=Math.round(angle(current.yaw-match.yaw)/.035);
      let consecutive=0,valid=0,changed=false;
      for(let i=0;i<profile.length;i++){
        const a=profile[i],b=match.profile[i+shift];
        if(!a || !b){consecutive=0;continue;}
        valid++;
        // A shorter clear beam (e.g. fog) cannot prove a wall disappeared.
        const delta=a>0 && a+4<Math.abs(b)?1:b>0 && b+4<Math.abs(a)?-1:0;
        consecutive=delta===0?0:Math.sign(consecutive)===delta?consecutive+delta:delta;
        if(Math.abs(consecutive)>=4)changed=true;
      }
      if(valid>=24){compared++;if(changed)changes++;}
    }
    if(profile.filter(Boolean).length<24)continue;
    const i=stations.findIndex(a=>nearby(current,a));
    if(i>=0)stations.splice(i,1);
    stations.push(current);
  }
  return {stations:stations.slice(-64),compared,changes};
}

// Match consecutive range fans in the horizontal plane. Heading comes from
// the inertial estimate. Solve only if two independent wall normals agree,
// so a long blank corridor cannot invent a sideways or forward correction.
type Sweep={p:Point; yaw:number; ranges:number[]; range:number};
export function register(a:Sweep,b:Sweep){
  if(a.ranges.length!==25 || b.ranges.length!==25 || Math.abs(a.p.z-b.p.z)>.28 ||
      Math.abs(angle(a.yaw-b.yaw))>.22 || flat(a.p,b.p)>2.6) return;
  const ends=(s:Sweep)=>s.ranges.map((r,i)=>r>.25 && r<s.range-.1?
    offset(s.p,s.yaw+(i-12)*.105,r):undefined);
  const prev=ends(a),now=ends(b);
  let xx=0,xy=0,yy=0,mx=0,my=0,count=0;
  for(const p of now) {
    if(!p)continue;
    let best=.6,nx=0,ny=0,d=0;
    for(let i=1;i<24;i++){
      const l=prev[i-1],m=prev[i],r=prev[i+1];
      if(!l || !m || !r || flat(p,m)>Math.max(.7,a.ranges[i]*.105) ||
          Math.abs(a.ranges[i-1]-a.ranges[i+1])>2.1) continue;
      const len=flat(l,r);
      if(len<.18 || len>4.8)continue;
      const u=(r.y-l.y)/len,v=(l.x-r.x)/len;
      if(Math.abs((l.x-m.x)*u+(l.y-m.y)*v)>.29)continue;
      const residual=(m.x-p.x)*u+(m.y-p.y)*v;
      if(Math.abs(residual)>=best)continue;
      best=Math.abs(residual);nx=u;ny=v;d=residual;
    }
    if(!nx && !ny)continue;
    const w=1/(1+16*d*d);
    xx+=w*nx*nx;xy+=w*nx*ny;yy+=w*ny*ny;
    mx+=w*nx*d;my+=w*ny*d;count++;
  }
  const det=xx*yy-xy*xy;
  if(count<8 || det<.09*(xx+yy)**2 || det<3) return;
  const x=(mx*yy-my*xy)/det,y=(my*xx-mx*xy)/det;
  if(!Number.isFinite(x+y) || Math.hypot(x,y)>.32) return;
  return {x,y,count};
}


// Keep the outbound range profiles in this sortie's local frame. A revisit
// must agree with independent walls and with successive sensor timestamps.
// This is intentionally local: a similar building across a street cannot
// pull the craft across an unmeasured gap or recover a completely lost fix.
export class Revisits {
  private frames:Sweep[]=[];
  private previous?:{anchor:Sweep; x:number; y:number; t:number; count:number};
  private used=new Set<Sweep>();
  sample(current:Sweep,t:number,returning:boolean){
    const {p,yaw,range,ranges}=current;
    if(!Number.isFinite(t+yaw+p.x+p.y+p.z+range) || ranges.length!==25 ||
        !ranges.every(d=>Number.isFinite(d) && d>0) || range<6) {
      this.previous=undefined;
      return;
    }
    if(!returning){
      this.previous=undefined;
      if(ranges.filter(d=>d<range-.1).length<14 ||
         this.frames.some(a=>flat(a.p,p)<1.6 && Math.abs(a.p.z-p.z)<.28 && Math.abs(angle(a.yaw-yaw))<.25))return;
      if(this.frames.length<160) this.frames.push({p:{...p},yaw,range,ranges:ranges.slice()});
      return;
    }
    const anchor=this.frames.filter(a=>!this.used.has(a) && flat(a.p,p)<.72 &&
      Math.abs(a.p.z-p.z)<.2 && Math.abs(angle(a.yaw-yaw))<.12)
      .sort((a,b)=>flat(a.p,p)-flat(b.p,p))[0];
    const last=this.previous;
    this.previous=undefined;
    if(!anchor)return;
    const match=register(anchor,current);
    if(!match || match.count<14)return;
    // Demand reciprocal agreement, excluding a partial occlusion or a moving foreground.
    const reverse=register(current,anchor);
    if(!reverse || reverse.count<14 || Math.hypot(match.x+reverse.x,match.y+reverse.y)>.08)return;
    const x=(match.x-reverse.x)/2,y=(match.y-reverse.y)/2;
    const same=last && last.anchor===anchor && t>last.t && t-last.t<.16 && Math.hypot(last.x-x,last.y-y)<.08;
    const count=same?last.count+1:1;
    this.previous={anchor,x,y,t,count};
    if(count<3 || Math.hypot(x,y)<.025)return;
    this.used.add(anchor);
    const k=Math.min(.55,.08/Math.hypot(x,y));
    return {x:x*k,y:y*k};
  }
}

// Velocity log in launch coordinates. Simulate a finite-resolution local
// velocity sensor, independent of the satellite receiver and scene geometry.
// Sampling after each physics step avoids aliasing during acceleration.
export function odometry(last:Fix,t:number,v:Point):Fix {
  const dt=t-last.t;
  if(dt===0)return last;
  if(!(dt>0 && dt<=.1 && [v.x,v.y,v.z].every(Number.isFinite)))
    return {...last,t,error:5,confidence:0};
  const sample=(value:number)=>Math.round(value*100)*.01*dt;
  const p=point(last.p.x+sample(v.x),last.p.y+sample(v.y),last.p.z+sample(v.z));
  const error=Math.min(5,last.error+.0006*dt+.00032*flat(last.p,p));
  return {p,t,error,confidence:clamp(1-error,0,1),matches:last.matches};
}

// All positions in ENU metres. Inertial prediction and a simulated, quantised
// position fix. Only the physics integrator has authority over the true pose.
export function localize(last:Fix | undefined, t:number, position:Point, v:Point, a:Point, valid:boolean) {
  const dt=last ? t-last.t : 0;
  const predict=(x:number, speed:number, accel:number, prior?:number)=>{
    const fix=Math.round(x*20)/20;
    // A missing receiver must never borrow the simulator pose on a gap.
    if (prior===undefined || dt<=0 || dt>.35) return valid?fix:prior??0;
    const estimate=prior+speed*dt-.5*accel*dt*dt;
    return valid ? estimate*.65+fix*.35 : estimate;
  };
  const p=point(predict(position.x,v.x,a.x,last?.p.x),predict(position.y,v.y,a.y,last?.p.y),
    predict(position.z,v.z,a.z,last?.p.z));
  const error=valid ? Math.max(.05,flat(p,position)) : Math.min(5,(last?.error??.05)+Math.max(0,dt));
  return {p,t,error,confidence:valid ? clamp(1-error,0,1):0};
}

type Evidence={near?:number[];closing?:number; detail?:number; balance?:number; confidence?:number};

// Distilled in core/training/control/guidance.py. Run once per fresh range
// sample, never on the actuator clock. Symmetry removes left/right bias.
function infer(x:number[]) {
  for(const layer of weights) {
    x=layer.map(row=>{
      let v=row[x.length];
      for(let j=0;j<x.length;j++) v+=row[j]*x[j];
      return layer.length===2?v/4096:Math.tanh(v/4096);
    });
  }
  return x;
}

export function navigate(depth:number[], error:number, speed:number, evidence:Evidence={}) {
  if (depth.length!==25 || !depth.every(v=>Number.isFinite(v)&&v>0) ||
      !Number.isFinite(error) || !Number.isFinite(speed) || speed<0) return;
  const bands=[0,5,10,15,20].map(i=>Math.min(...depth.slice(i,i+5)));
  const ranges=bands.map(d=>Math.min(1,d/Math.max(8,4+speed*1.6)));
  const yaw=clamp(error,-1,1),v=clamp(speed/10,0,1);
  const closing=clamp((evidence.closing??0)/10,0,1);
  const support=clamp((evidence.detail??0)*4,0,1)*clamp(evidence.confidence??0,0,1);
  const balance=clamp((evidence.balance??0)*2,-1,1)*support;
  if(![closing,support,balance].every(Number.isFinite)) return;
  const a=infer([...ranges,yaw,v,closing,support,balance]);
  const b=infer([...ranges.reverse(),-yaw,v,closing,support,-balance]);
  const clear=bands[2]>=Math.max(10,5+speed*1.8) && closing<.05 && Math.abs(error)<.12;
  const turn=clamp((a[0]-b[0])*.16,-.32,.32);
  const throttle=clamp((a[1]+b[1])/2,.2,1);
  // RGB is advisory. Require measured support on the same bearings, with
  // smooth authority around the classifier threshold. Never relax braking.
  const risk=evidence.near;
  if(!clear && risk?.length===3 && risk.every(x=>Number.isFinite(x)&&x>=0&&x<=1)){
    const [left,front,right]=risk.map((x,i)=>{
      const d=Math.min(...depth.slice(8+i*3,11+i*3));
      return clamp((x-.55)/.35,0,1)*clamp((14-d)/5,0,1);
    });
    const adjusted=clamp(turn+.075*(left-right),-.32,.32);
    const limit=throttle*(1-.16*front-.045*Math.max(left,right));
    if(adjusted!==turn || limit!==throttle)
      return {turn:adjusted,throttle:limit,visual:{turn,throttle}};
  }
  return {turn:clear?0:turn,throttle:clear?1:throttle};
}

// A local map at survey altitude. Integrate only measured segments, never
// read simulator terrain, object labels or an unexplored return shortcut.
export class Frontier {
  private free=new Set<number>();
  private solid=new Map<number,Point>();
  private cell(p:Point) { return Math.floor(p.x)*131072+Math.floor(p.y); }
  integrate(scan:Scan) {
    for (const q of scan.beams??[]) {
      const yaw=towards(scan.p,q), end=flat(scan.p,q);
      for (let d=0;d<end-.45;d+=.55) {
        const key=this.cell(offset(scan.p,yaw,d));
        if(!this.solid.has(key)) this.free.add(key);
      }
    }
    for (const q of scan.hits) {
      const key=this.cell(q);
      this.free.delete(key); this.solid.set(key,q);
    }
  }
  get count() { return this.free.size; }
  corridor(a:Point,b:Point) {
    const dir=towards(a,b);
    for(let d=0;d<=flat(a,b);d+=.4) {
      const q=offset(a,dir,d);
      if(![0,-.8,.8].every(k=>{
        const cell=this.cell(offset(q,dir+Math.PI/2,k));
        return this.free.has(cell) && !this.solid.has(cell);
      })) return false;
    }
    return true;
  }
  choose(p:Point,yaw:number,visited:Point[],sight:number,objects:{p:Point;label:string}[]=[],
      permitted?:(q:Point)=>boolean,history:Point[]=[],seek=false) {
    const hits=[...this.solid.values()].filter(q=>flat(q,p)<32);
    let best:{q:Point;score:number;look?:Point}|undefined;
    for(let i=-18;i<18;i++) {
      const heading=yaw+i*Math.PI/18;
      let end=0;
      for(let d=.5;d<=15;d+=.5) {
        const q=offset(p,heading,d);
        if (![0,-.9,.9].every(side=>{
          const key=this.cell(offset(q,heading+Math.PI/2,side));
          return this.free.has(key) && !this.solid.has(key);
        })) break;
        end=d;
      }
      if(end<4) continue;
      const q=offset(p,heading,end);
      const novelty=Math.min(16,...visited.map(v=>flat(q,v)));
      if(novelty<4) continue;
      let gain=0;
      for(let j=-5;j<=5;j++) for(const d of [4,10,18,24]) {
        const key=this.cell(offset(q,heading+j*.22,d));
        if(!this.free.has(key)&&!this.solid.has(key)) gain++;
      }
      let look:Point|undefined, interest=0;
      for (const hit of hits) {
        const d=flat(q,hit);
        if(d<5 || d>Math.min(20,sight-.5)) continue;
        const direction=towards(hit,q);
        // Prefer a continuous facade over an isolated depth return.
        let support=0;
        for(const side of [-2,-1,1,2]) {
          const test=offset(hit,direction+Math.PI/2,side);
          if(this.solid.has(this.cell(test))) support++;
        }
        if(support<2) continue;
        const known=objects.find(o=>flat(o.p,hit)<3);
        const value=2*support-Math.abs(d-11)*.3+(known?.label==="facade"?5:known?.label==="canopy"?-5:0)
          +(seek && support>=3 && known?.label!=="canopy"?9:0);
        if(value>interest) {interest=value;look=offset(hit,direction,1.1);}
      }
      // Previous flights break ties only. They cannot prove safe passage.
      const fresh=Math.min(12,...history.filter(h=>Math.abs(h.z-q.z)<1).map(h=>flat(q,h)));
      const score=novelty+.65*gain+interest-2*Math.abs(angle(heading-yaw))+.65*fresh;
      if((!best || score>best.score) && (!permitted || permitted(q))) best={q,score,look};
    }
    return best;
  }
}
