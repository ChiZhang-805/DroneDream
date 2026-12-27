import {network} from "../models/infer";
import revisit from "../models/revisit.json";
import corners from "../models/corners.json";
import braking from "../models/braking.json";
import clearance from "../models/clearance.json";
import motion from "../models/motion.json";
import alignmentWeights from "../models/alignment.json";
import bends from "../models/bends.json";
import weights from "../models/guidance.json";
import {angle, clamp, flat, offset, point, towards, type Point} from "../world/space";

export const driving={
  steering:network(["转向","Steering"],weights,10,2),
  braking:network(["制动预警","Braking risk"],braking,6,1),
  obstacles:network(["复杂障碍","Mixed obstacles"],clearance,6,1),
  approach:network(["连续测距","Approach motion"],motion,12,1),
  turns:network(["弯道接近","Turning approaches"],bends,12,1)
};
export const location={
  revisit:network(["重定位","Relocalization"],revisit,7,1),
  corners:network(["遮挡地标","Occluded landmarks"],corners,16,1),
  alignment:network(["匹配置信度","Alignment confidence"],alignmentWeights.layers,10,1)
};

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
  return {x,y,count,conditioning:det/(xx+yy)**2};
}

// A correction that improves the local fix must also agree with the
// inertial displacement. No ground-truth pose or scene IDs enter the model.
export function alignment(a:Sweep,b:Sweep,m:NonNullable<ReturnType<typeof register>>){
  const dx=b.p.x-a.p.x,dy=b.p.y-a.p.y;
  let pairs=0,clipped=0,jump=0,change=0;
  for(let i=0;i<25;i++){
    const before=a.ranges[i],after=b.ranges[i];
    if(before>=a.range-.1 || after>=b.range-.1){clipped++;continue;}
    const dir=b.yaw+(i-12)*.105;
    const residual=before-after-dx*Math.sin(dir)-dy*Math.cos(dir);
    pairs++;
    change+=Math.min(1,Math.abs(residual));
    if(Math.abs(residual)>.6)jump++;
  }
  const scale=Math.max(.02,Math.hypot(dx,dy));
  return [m.count/25,m.conditioning*4,Math.hypot(m.x,m.y)/.32,
    Math.abs(angle(b.yaw-a.yaw))/.22,scale/2.6,Math.abs(m.x*dx+m.y*dy)/(.32*scale),
    clipped/25,jump/(pairs||1),change/(pairs||1),Math.abs(b.p.z-a.p.z)/.28];
}

export function trustMatch(a:Sweep,b:Sweep,m:NonNullable<ReturnType<typeof register>>){
  const values=alignment(a,b,m);
  if(!values.every(Number.isFinite))return 0;
  return 1/(1+Math.exp(-location.alignment.predict(values)[0]));
}


// Keep the outbound range profiles in this sortie's local frame. A revisit
// must agree with independent walls and with successive sensor timestamps.
// This is intentionally local: a similar building across a street cannot
// pull the craft across an unmeasured gap or recover a completely lost fix.
export function similarity(a:Sweep,b:Sweep){
  const x=[0,0,0,0,0,Math.abs(angle(a.yaw-b.yaw))/.12,0];
  const joint=Array<number>(15).fill(0),limit=Math.min(a.range,b.range)-.1;
  for(let i=0;i<25;i++){
    const sector=Math.floor(i/5),delta=Math.min(1,Math.abs(a.ranges[i]-b.ranges[i])/3)/5;
    x[sector]+=delta;
    if(a.ranges[i]<a.range-.1 && b.ranges[i]<b.range-.1)x[6]+=1/25;
    const first=a.ranges[i]<limit,second=b.ranges[i]<limit;
    if(first && second){
      joint[sector]+=delta;
      joint[sector+5]+=.2;
    }else if(first!==second)joint[sector+10]+=.2;
  }
  // The open-room model lacks a missing-return channel. Do not let it
  // interpret the fog boundary of a shorter sweep as a new wall.
  const clutter=1/(1+Math.exp(-location.corners.predict([...joint,x[5]])[0]));
  if(Math.abs(a.range-b.range)>.1)return clutter;
  return (clutter+1/(1+Math.exp(-location.revisit.predict(x)[0])))/2;
}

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
    if(returning && ranges.filter(d=>d<range-.1).length<14){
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
    const candidates=this.frames.filter(a=>!this.used.has(a) && flat(a.p,p)<.72 &&
      Math.abs(a.p.z-p.z)<.2 && Math.abs(angle(a.yaw-yaw))<.12)
      .map(anchor=>({anchor,score:similarity(anchor,current)}))
      .sort((a,b)=>b.score-a.score);
    const last=this.previous;
    this.previous=undefined;
    // A learned score can reduce correction authority. Never accept a
    // geometrically ambiguous match, even with high model confidence.
    const candidate=candidates[0];
    if(!candidate)return;
    const {anchor,score}=candidate;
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
    const k=Math.min(.55,.08/Math.hypot(x,y))*(.55+.45*score);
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

// Counterfactual risk of holding forward stick for another 1.2 seconds.
// Never use a low score as evidence that a route is clear.
function features(depth:number[],speed:number){
  if(depth.length!==25 || !depth.every(d=>Number.isFinite(d)&&d>0) ||
    !Number.isFinite(speed) || speed<0)return;
  const bands=[0,5,10,15,20].map(i=>Math.min(1,...depth.slice(i,i+5).map(d=>d/20)));
  return [...bands,Math.min(1,speed/10)];
}

function warning(x:number[]){
  const straight=1/(1+Math.exp(-driving.braking.predict(x)[0]));
  const mixed=1/(1+Math.exp(-driving.obstacles.predict(x)[0]));
  // Keep the wider model's warning on thin posts and diagonal openings.
  // Where it is less certain, also use the straight corridor specialist.
  return Math.max(mixed,(straight+mixed)/2);
}

export function impactRisk(depth:number[],speed:number){
  const x=features(depth,speed);
  return x?warning(x):0;
}

// Two measured sweeps 24 physics ticks apart. Drop the entire window on a
// sensor gap or a turn so a disappearing obstacle cannot look like an exit.
export class Approach {
  private history:{t:number;yaw:number;sequence:number;x:number[]}[]=[];
  clear(){this.history.length=0;}
  sample(depth:number[],speed:number,t:number,yaw:number,sequence:number){
    const x=features(depth,speed);
    if(!x || !Number.isFinite(t+yaw+sequence)){this.clear();return 0;}
    const last=this.history.at(-1);
    if(last && (last.sequence!==sequence || t<=last.t || t-last.t>.075 ||
        this.history.some(p=>Math.abs(angle(p.yaw-yaw))>.07)))this.clear();
    while(this.history.length && t-this.history[0].t>.218)this.history.shift();
    const prior=this.history[0];
    this.history.push({t,yaw,sequence,x});
    if(this.history.length>6)this.history.shift();
    const single=warning(x);
    if(!prior || t-prior.t<.182)return single;
    const mirror=(v:number[])=>[v[4],v[3],v[2],v[1],v[0],v[5]];
    const timed=(net:typeof driving.approach)=>{
      const forward=net.predict([...x,...prior.x])[0];
      const reflected=net.predict([...mirror(x),...mirror(prior.x)])[0];
      return 1/(1+Math.exp(-.5*(forward+reflected)));
    };
    const established=timed(driving.approach);
    // Blend both temporal estimates. Taking their maximum biases clear paths toward braking.
    const combined=.7*(.35*established+.65*timed(driving.turns))+.3*single;
    // Conservative log-odds correction selected on held-out approaches.
    const gain=Math.exp(.4);
    return gain*combined/(1+(gain-1)*combined);
  }
}

type Evidence={near?:number[];closing?:number; detail?:number; balance?:number; confidence?:number};

// Distilled in core/training/control/guidance.py. Run once per fresh range
// sample, never on the actuator clock. Symmetry removes left/right bias.
const infer=driving.steering.predict;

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
  const b=infer([...ranges.slice().reverse(),-yaw,v,closing,support,-balance]);
  const clear=bands[2]>=Math.max(10,5+speed*1.8) && closing<.05 && Math.abs(error)<.12;
  // A new observation can precede the first closing-rate estimate. A
  // measured one-sided opening must still win over a contradictory yaw
  // suggestion, including after optical adjustment. A band covers five rays.
  const leftGap=Math.max(ranges[0],ranges[1]), rightGap=Math.max(ranges[3],ranges[4]);
  const gap=rightGap-leftGap;
  const opening=clamp((Math.max(leftGap,rightGap)-.8)*5,0,1)*
    clamp((Math.abs(gap)-.08)*2,0,1)*clamp((.94-ranges[2])*2,0,1)*
    clamp((.35-Math.abs(yaw))*5,0,1);
  // Fade in the constraint as a marginal gap becomes observable. A hard
  // switch here causes a yaw step when range or heading straddles the limit.
  const side=Math.sign(gap);
  const constrain=(value:number)=>value+side*clamp(opening*2,0,1)*
    Math.max(0,.10*opening-side*value);
  const rawTurn=clamp((a[0]-b[0])*.16,-.32,.32);
  const turn=constrain(rawTurn);
  const throttle=clamp((a[1]+b[1])/2,.2,1);
  // RGB is advisory. Require measured support on the same bearings, with
  // smooth authority around the classifier threshold. Never relax braking.
  const risk=evidence.near;
  if(!clear && risk?.length===3 && risk.every(x=>Number.isFinite(x)&&x>=0&&x<=1)){
    const [left,front,right]=risk.map((x,i)=>{
      const d=Math.min(...depth.slice(8+i*3,11+i*3));
      return clamp((x-.55)/.35,0,1)*clamp((14-d)/5,0,1);
    });
    const adjusted=constrain(clamp(rawTurn+.075*(left-right),-.32,.32));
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
  private level?:number;
  private sameLevel(p:Point){return this.level!==undefined && Math.abs(p.z-this.level)<.4;}
  private cell(p:Point) { return Math.floor(p.x)*131072+Math.floor(p.y); }
  integrate(scan:Scan) {
    // Range sweeps only certify the horizontal slice they were taken in.
    if(!Number.isFinite(scan.p.z))return;
    if(!this.sameLevel(scan.p)){
      this.level=scan.p.z;
      this.free.clear();
      this.solid.clear();
    }
    for (const q of scan.beams??[]) {
      const yaw=towards(scan.p,q), end=flat(scan.p,q);
      if(!this.sameLevel(q) || !Number.isFinite(end) || end>64)continue;
      for (let d=0;d<end-.45;d+=.55) {
        const key=this.cell(offset(scan.p,yaw,d));
        if(!this.solid.has(key)) this.free.add(key);
      }
    }
    for (const q of scan.hits) {
      if(!this.sameLevel(q) || !(flat(scan.p,q)<=64))continue;
      const key=this.cell(q);
      this.free.delete(key); this.solid.set(key,q);
    }
  }
  get count() { return this.free.size; }

  // Group adjacent static returns into surfaces, from this measured fan only.
  // The caller must still validate the approach, shoulders and return margin.
  subjects(scan:Scan,prior:Point[],hint?:Point){
    const beams=scan.beams??[];
    if(beams.length!==73 || !this.sameLevel(scan.p))return [];
    const hits=new Set(scan.hits.map(q=>this.cell(q)));
    const targets:{look:Point;score:number}[]=[];
    let start=0;
    while(start<beams.length){
      const q=beams[start];
      if(!this.sameLevel(q) || !hits.has(this.cell(q))){start++; continue;}
      let end=start;
      while(end+1<beams.length && this.sameLevel(beams[end+1]) && hits.has(this.cell(beams[end+1])) &&
        flat(beams[end+1],beams[end])<2)end++;
      const mid=Math.round((start+end)/2), centre=beams[mid], d=flat(scan.p,centre);
      const width=flat(q,beams[end]);
      if(end-start>=2 && d>=6 && d<=34 && width>=1.3 &&
          !prior.some(p=>flat(centre,p)<6)){
        const look=offset(centre,towards(centre,scan.p),1.35);
        const score=Math.min(6,width)-Math.abs(12-d)*.08-Math.abs(mid-36)*.09+
          (hint && flat(centre,hint)<4?10:0);
        targets.push({look,score});
      }
      start=end+1;
    }
    return targets.sort((a,b)=>b.score-a.score);
  }
  // A ray that grazes an unmeasured cell must not erase a whole subject.
  // Probe nearby measured lines of approach, always certifying both legs.
  approach(p:Point,look:Point,reach:number,permitted:(q:Point)=>boolean) {
    const distance=flat(p,look),heading=towards(p,look);
    const advance=clamp(distance-13,0,15);
    for(let d=advance;d>=Math.max(0,distance-reach);d-=.5){
      for(const delta of d<1?[0]:[0,.045,-.045,.09,-.09,.135,-.135,.18,-.18]){
        const q=offset(p,heading+delta,d);
        if(flat(q,look)<=reach && this.corridor(p,q) && permitted(q) && this.corridor(q,p))return q;
      }
    }
  }
  corridor(a:Point,b:Point) {
    if(!this.sameLevel(a) || !this.sameLevel(b))return false;
    const dir=towards(a,b);
    const length=flat(a,b),steps=Math.max(1,Math.ceil(length/.35));
    if(!Number.isFinite(length) || length>64)return false;
    // Include the exact end cell and both shoulders, including on oblique legs.
    for(let i=0;i<=steps;i++) {
      const q=offset(a,dir,i*length/steps);
      if(![0,-.45,.45,-.9,.9].every(k=>{
        const cell=this.cell(offset(q,dir+Math.PI/2,k));
        return this.free.has(cell) && !this.solid.has(cell);
      })) return false;
    }
    return true;
  }
  choose(p:Point,yaw:number,visited:Point[],sight:number,objects:{p:Point;label:string}[]=[],
      permitted?:(q:Point)=>boolean,history:Point[]=[],seek=false) {
    if(!this.sameLevel(p))return;
    const hits=[...this.solid.values()].filter(q=>flat(q,p)<32);
    let best:{q:Point;score:number;look?:Point}|undefined;
    for(let i=-18;i<18;i++) {
      const heading=yaw+i*Math.PI/18;
      let end=0;
      for(let d=.4;d<=15;d+=.4) {
        const q=offset(p,heading,d);
        const margin=d<1.8?.9:1.15;
        if (![0,-.55,.55,-margin,margin].every(side=>{
          const key=this.cell(offset(q,heading+Math.PI/2,side));
          return this.free.has(key) && !this.solid.has(key);
        })) break;
        end=Math.round(d*10)/10;
      }
      // Integer occupancy can miss a corner on the opposite traversal.
      // Keep continuous clearance from measured surfaces, allowing for
      // the depth step, rotor footprint and drift in the estimated pose.
      const east=Math.sin(heading),north=Math.cos(heading);
      for(const hit of hits){
        // This entry represents an entire occupied metre. The last ray
        // to update it need not be the one closest to the proposed leg.
        const dx=Math.floor(hit.x)+.5-p.x,dy=Math.floor(hit.y)+.5-p.y;
        const along=dx*east+dy*north,side=Math.abs(dx*north-dy*east);
        const margin=Math.SQRT1_2+Math.SQRT2*.58+.55;
        if(along<=0 || side>=margin)continue;
        end=Math.min(end,along-Math.sqrt(margin**2-side**2));
      }
      // The last measured cell is rarely a safe stopping point in fog.
      // Retreat along the measured strip until the braking envelope fits.
      // Keep the same minimum progress and clearance requirements.
      while(end>=4 && permitted && !permitted(offset(p,heading,end)))end-=.5;
      if(end<4) continue;
      const q=offset(p,heading,end);
      const novelty=Math.min(16,...visited.map(v=>flat(q,v)));
      if(novelty<4) continue;
      let gain=0;
      // Reward observable space, never the unseen side of a measured wall.
      for(let j=-5;j<=5;j++) for(let d=.5;d<=Math.min(sight,24);d+=.5) {
        const key=this.cell(offset(q,heading+j*.22,d));
        if(this.solid.has(key))break;
        if((d===4 || d===10 || d===18 || d===24) && !this.free.has(key))gain++;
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
        const target=this.cell(hit);
        let occluded=false;
        for(let t=.5;t<d;t+=.5){
          const key=this.cell(offset(q,direction+Math.PI,t));
          if(key===target)break;
          if(this.solid.has(key)){occluded=true;break;}
        }
        if(occluded)continue;
        const known=objects.find(o=>flat(o.p,hit)<3);
        const value=2*support-Math.abs(d-11)*.3+(known?.label==="facade"?5:known?.label==="canopy"?-5:0)
          +(seek && support>=3 && known?.label!=="canopy"?9:0);
        if(value>interest) {interest=value;look=offset(hit,direction,1.1);}
      }
      // Previous flights break ties only. They cannot prove safe passage.
      const fresh=Math.min(12,...history.filter(h=>Math.abs(h.z-q.z)<1).map(h=>flat(q,h)));
      const score=novelty+.65*gain+interest-2*Math.abs(angle(heading-yaw))+.65*fresh;
      if(!best || score>best.score) best={q,score,look};
    }
    return best;
  }
}
