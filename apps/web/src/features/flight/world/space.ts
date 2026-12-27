import {elevation, limit, roof, tile, type Atlas} from "./atlas";
import {sampleGrid} from "./terrain";
import type {Herd} from "./nature";

// Local metres, east / north / up. The renderer alone converts to Three axes.
export type Point = { x: number; y: number; z: number };
export type Place = Point & { name: string; en: string; distance: number; overview?:boolean; facing?:number };
// Generated sites keep their stable English keys in saved trips and
// photos, even when the only meaningful name is in the user's language.
export function placeName(place:Pick<Place,"name"|"en">,zh:boolean) {
  return (zh || /^Landmark [0-9]+$/.test(place.en)) && place.name ? place.name : place.en;
}
export type Field = { atlas?:Atlas; ceiling?:number; x: number; y: number; w: number; h: number; cells: Float32Array };
export const point = (x = 0, y = 0, z = 0): Point => ({ x, y, z });
export const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n));
export const angle = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));
export const flat = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y);
export const dist = (a: Point, b: Point) => Math.hypot(flat(a, b), a.z - b.z);
export const mix = (a: Point, b: Point, t: number) =>
  point(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t);
export const offset = (a: Point, yaw: number, d: number, z = a.z) =>
  point(a.x + Math.sin(yaw) * d, a.y + Math.cos(yaw) * d, z);
export const towards = (a: Point, b: Point) => Math.atan2(b.x - a.x, b.y - a.y);
export function height(f: Field, x: number, y: number, r = 0.4, z = Infinity) {
  if(f.atlas) return elevation(f.atlas,x,y,r,z);
  let top = 0;
  const i = Math.floor(x - r) - f.x,
    j = Math.floor(y - r) - f.y,
    m = Math.floor(x + r) - f.x,
    n = Math.floor(y + r) - f.y;
  if (i < 0 || j < 0 || m >= f.w || n >= f.h) return Infinity;
  for (let row = j; row <= n; row++) for (let k = i; k <= m; k++) top = Math.max(top, f.cells[row * f.w + k]);
  return top;
}
// Rasterize the actual mesh including narrow walls. Clip triangle edges to
// each one-metre row, retaining the highest surface (no underpass shortcuts).
export function raster(f: Field, a: Point, b: Point, c: Point) {
  const high = Math.max(a.z, b.z, c.z);
  if (high < 0.24) return;
  const first = Math.max(f.y, Math.floor(Math.min(a.y, b.y, c.y)));
  const last = Math.min(f.y + f.h - 1, Math.floor(Math.max(a.y, b.y, c.y)));
  for (let y = first; y <= last; y++) {
    let left = Infinity,
      right = -Infinity;
    function edge(p: Point, q: Point) {
      if (Math.max(p.y, q.y) < y || Math.min(p.y, q.y) > y + 1) return;
      const dy = q.y - p.y;
      const u = dy ? p.x + (q.x - p.x) * clamp((y - p.y) / dy, 0, 1) : p.x;
      const v = dy ? p.x + (q.x - p.x) * clamp((y + 1 - p.y) / dy, 0, 1) : q.x;
      left = Math.min(left, u, v);
      right = Math.max(right, u, v);
    }
    edge(a, b);
    edge(b, c);
    edge(c, a);
    for (let x = Math.max(f.x, Math.floor(left)); x <= Math.min(f.x + f.w - 1, Math.floor(right)); x++) {
      const i = (y - f.y) * f.w + x - f.x;
      f.cells[i] = Math.max(f.cells[i], high);
    }
  }
}
export function open(f: Field, p: Point, clear = 1, range = 35, forward = 0) {
  for (let r = 0; r <= range; r++) {
    for (let i = 0; i <= r * 7; i++) {
      const q = offset(p, i * 2.4, r);
      if (height(f, q.x, q.y, clear) > 0.25) continue;
      if (forward && peak(f, offset(q, 0, -4), offset(q, 0, forward), 1.2) > 1) continue;
      return q;
    }
  }
}
export function peak(f: Field, a: Point, b: Point, r = 0.85, local=false) {
  if(f.atlas && (!Number.isFinite(flat(a,b)) || flat(a,b)>limit*2)) return Infinity;
  const count = Math.ceil(flat(a, b) * 2) + 1;
  let h = 0;
  for (let i = 0; i <= count; i++) {
    const t = i / count;
    h = Math.max(h, height(f, a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, r, local?a.z+(b.z-a.z)*t+.32:Infinity));
  }
  return h;
}
export function visible(f: Field, a: Point, b: Point) {
  const n = Math.ceil((f.atlas ? dist(a,b) : flat(a, b)) * 2);
  if(!Number.isFinite(n) || n>limit*6) return false;
  for (let i = 1; i < n; i++) {
    const p = mix(a, b, i / n);
    if (height(f, p.x, p.y, 0,p.z) > p.z) return false;
  }
  return true;
}
export type Lane={from:Point;to:Point};
export function laneHeading(p:Point,yaw:number,lanes:Lane[]) {
  let chosen:number|undefined, best=Infinity;
  for (const {from,to} of lanes) {
    const x=to.x-from.x,y=to.y-from.y,len=x*x+y*y;
    if (len<16) continue;
    const t=((p.x-from.x)*x+(p.y-from.y)*y)/len;
    if (t<0 || t>1) continue;
    const d=flat(p,mix(from,to,t));
    if (d>6) continue;
    const base=towards(from,to);
    const heading=base+(Math.cos(base-yaw)<0 ? Math.PI:0);
    const turn=Math.abs(angle(heading-yaw));
    if (turn>.92 || d+turn*5>=best) continue;
    best=d+turn*5;
    chosen=angle(heading);
  }
  return chosen;
}
// Prefer a contiguous opening over a single long ray through a narrow gap.
export function opening(range:number[],goal:number,previous=0) {
  if (range.length!==25 || !range.every(n=>Number.isFinite(n)&&n>=0)) return 0;
  if (Math.min(...range.slice(11,14))>=goal) return 0;
  let best=0, score=0;
  for (let i=5;i<=19;i++) {
    const offset=i-12;
    const width=Math.min(...range.slice(i-2,i+3));
    const merit=Math.min(width,goal+3)-.24*Math.abs(offset)-.18*Math.abs(previous-offset);
    if (width>=goal && merit>score) {
      best=offset;
      score=merit;
    }
  }
  return best;
}

export type Actor = { animal?:Herd; path?:Point[]; variant?:"bus"|"parked"; lane?:number; from: Point; to: Point; kind: number; speed: number; radius: number; size: number };
// Intersect the optical segment with the same moving cylinders used for depth.
// Test the vertical interval too, including a nadir shot with no horizontal span.
export function occluded(a:Point,b:Point,actors:Actor[],poses:Point[]) {
  const dz=b.z-a.z, dx=b.x-a.x, dy=b.y-a.y;
  return poses.some((p,i)=>{
    const body=actors[i];
    if (!body || Math.max(a.z,b.z)<p.z || Math.min(a.z,b.z)>p.z+body.size) return false;
    const lo=dz ? clamp(((dz>0 ? p.z : p.z+body.size)-a.z)/dz,0,1) : 0;
    const hi=dz ? clamp(((dz>0 ? p.z+body.size : p.z)-a.z)/dz,0,1) : 1;
    const t=clamp(((p.x-a.x)*dx+(p.y-a.y)*dy)/(dx*dx+dy*dy || 1),lo,hi);
    return Math.hypot(a.x+dx*t-p.x,a.y+dy*t-p.y)<=body.radius;
  });
}
// Estimate unobstructed rays in a small patch centred on the aim point.
// This is a geometric visibility estimate, not a semantic classifier.
export function framing(f:Field, eye:Point, subject:Point, actors:Actor[], poses:Point[]) {
  const yaw=towards(eye,subject)+Math.PI/2;
  const size=clamp(dist(eye,subject)*.09,.25,2.4);
  let clear=0;
  for (const i of [-1,0,1]) for (const j of [-1,0,1]) {
    const p=offset(subject,yaw,size*i);
    if (flat(eye,subject)<size*2) {
      p.x+=Math.cos(yaw)*size*j;
      p.y-=Math.sin(yaw)*size*j;
    } else p.z=Math.max(.05,p.z+size*j);
    if (visible(f,eye,p) && !occluded(eye,p,actors,poses)) clear++;
  }
  return Math.round(100*clear/9);
}

// Same centre, rotation and straights as the registered Haining oval.
export function runner(lane:number,t:number) {
  const r=34.05+lane*1.22,arc=Math.PI*r;
  const length=166+2*arc;
  const s=(t*(2.65+.18*lane)+lane*23)%length;
  let x=r,y=s-41.5;
  if (s>=166+arc) {
    const theta=(s-166-arc)/r;
    x=-r*Math.cos(theta); y=-41.5-r*Math.sin(theta);
  } else if (s>=83+arc) {
    x=-r; y=41.5-(s-83-arc);
  } else if (s>=83) {
    const theta=(s-83)/r;
    x=r*Math.cos(theta);y=41.5+r*Math.sin(theta);
  }
  return point(49.26+x+.0049*y,298.3+y-.0049*x);
}
// Compare near lateral moves while facing the subject. Keep the candidate
// at flight altitude and require an unobstructed path and a clear centre ray.
export function sidestep(field:Field,actors:Actor[],poses:Point[],p:Point,look:Point,sight:number) {
  const yaw=towards(p,look);
  const eye=point(p.x,p.y,p.z+.17);
  const baseline=framing(field,eye,look,actors,poses);
  const blocked=occluded(eye,look,actors,poses) || !visible(field,eye,look);
  if (!blocked && baseline>=85) return;
  if (flat(p,look)<3 || p.z<2 || dist(eye,look)>sight+3) return;
  let best:{p:Point;side:number;coverage:number;baseline:number}|undefined;
  for (const side of [3,-3,5,-5]) {
    const q=offset(p,yaw+Math.PI/2,side);
    const camera=point(q.x,q.y,q.z+.17);
    if (dist(camera,look)>sight || peak(field,p,q,1.2)>p.z-1 ||
        actors.some((a,i)=>{
          const b=poses[i];
          if (!b || b.z>p.z+.7 || b.z+a.size<p.z-.7) return false;
          return [0,.25,.5,.75,1].some(k=>flat(mix(p,q,k),b)<a.radius+1);
        }) ||
        occluded(camera,look,actors,poses) || !visible(field,camera,look)) continue;
    const coverage=framing(field,camera,look,actors,poses);
    if (coverage<67 || (!blocked && coverage<=baseline) || (best && best.coverage>=coverage)) continue;
    best={p:q,side,coverage,baseline};
  }
  return best;
}
export function traffic(f: Field, home: Point, campus=false) {
  const movers: Actor[] = [];
  for (let i = 0; i < 210 && movers.length < 24; i++) {
    const kind = movers.length % 5;
    const from = offset(home, i * 2.4, 9 + i * 1.3, kind === 4 ? 16 : 0);
    const to = offset(from, i % 2 ? 0 : Math.PI / 2, [16, 25, 22, 42, 58][kind]);
    const radius = [0.32, 0.55, 0.34, 1.65, 0.45][kind];
    if (peak(f, from, to, radius + 0.15) > from.z + 0.25) continue;
    // Keep the launch pad and its vertical return corridor clear.
    if (
      kind !== 4 &&
      Array.from({ length: 45 }, (_, k) => flat(home, mix(from, to, k / 44))).some((d) => d < radius + 3)
    )
      continue;
    movers.push({
      from,
      to,
      kind,
      radius,
      speed: [1.1, 3, 2.3, 4.5, 6][kind],
      size: [1.75, 1.7, 1.75, 1.55, 0.5][kind],
    });
  }
  let bus=false;
  for (const car of movers.filter(a=>a.kind===3)) {
    // Only use a wider vehicle if its swept volume stays clear, including
    // the launch corridor. A parked vehicle uses the same collision body.
    if (!bus && peak(f,car.from,car.to,3.8)<.25 &&
        Array.from({length:43},(_,i)=>flat(home,mix(car.from,car.to,i/42))).every(d=>d>7)) {
      car.variant="bus";car.radius=3.65;car.size=2.86;car.speed=3.4;
      bus=true;
    } else if (bus && !movers.some(a=>a.variant==="parked")) {
      car.variant="parked";
      car.speed=0;
    }
  }
  if (campus) for (const lane of [0,2,4]) {
    const from=runner(lane,0);
    let clear=true;
    for (let t=0;t<155;t+=.2) {
      const p=runner(lane,t);
      if (height(f,p.x,p.y,.8)>.25 || flat(home,p)<4) {clear=false;break;}
    }
    if (clear) movers.push({from,to:runner(lane,1),lane,kind:2,radius:.35,size:1.8,speed:2.65+.18*lane});
  }
  return movers;
}
// Fit a varying trail inside the reserved clearing, then space samples by
// distance. Equal angular steps on an ellipse would make the hooves slide.
function trail(seed:number,index:number,sign:number,r:number) {
  const turn=seed*.073+index*2.4,orientation=turn*.77;
  const sn=Math.sin(orientation),cs=Math.cos(orientation);
  const width=.76+.11*Math.sin(turn);
  const curve:Point[]=[],distance=[0];
  for(let k=0;k<=128;k++){
    const u=sign*k*Math.PI/64+turn;
    const scale=r*(.91+.055*Math.sin(u*3+turn)+.035*Math.cos(2*u-turn));
    const east=scale*Math.cos(u),north=width*scale*Math.sin(u);
    curve.push(point(cs*east-sn*north,sn*east+cs*north));
    if(k)distance.push(distance[k-1]+flat(curve[k-1],curve[k]));
  }
  let j=1;
  return Array.from({length:64},(_,k)=>{
    const d=distance[128]*k/64;
    while(distance[j]<d)j++;
    return mix(curve[j-1],curve[j],(d-distance[j-1])/(distance[j]-distance[j-1]));
  });
}

// An animal follows a closed path of measured ground contacts. Position,
// occlusion, collision and playback all use the flight clock and this path.
export function pasture(atlas:Atlas) {
  const origin=tile(atlas,0,0),terrain=origin.terrain;
  const actors:Actor[]=[],clearings:{x:number;y:number;r:number}[]=[];
  const ground=(x:number,y:number)=>terrain?sampleGrid(terrain.height,x+48,y+48):0;
  function available(x:number,y:number,r:number){
    if(Math.hypot(x,y)<r+4 || clearings.some(c=>Math.hypot(c.x-x,c.y-y)<c.r+r+.1))return false;
    for(let j=Math.floor(y-r);j<=Math.floor(y+r);j++)for(let i=Math.floor(x-r);i<=Math.floor(x+r);i++){
      if((i+.5-x)**2+(j+.5-y)**2>(r+.72)**2)continue;
      if(origin.bands.has((j+48)*96+i+48))return false;
      if(terrain){
        const bank=sampleGrid(terrain.channel,i+48.5,j+48.5);
        if((atlas.design.coast?bank:Math.abs(bank))<4.7 ||
           (atlas.design.snowpack && sampleGrid(terrain.snow,i+48.5,j+48.5)>.69))return false;
      }
    }
    return true;
  }
  for(const [index,animal] of (atlas.design.herd??[]).entries()){
    const horse=animal.species==="horse",radius=horse?2.08:1.92;
    const speed=animal.action==="walk"?(horse?1.48:1.14):animal.action==="trot"?(horse?3.66:2.61):0;
    let found=false;
    for(const orbit of speed?[4.3,3.1,2.45]:[0]){
      // Older recordings keep their original circular path and clock.
      const routes=atlas.design.roam && orbit?
        [trail(atlas.seed,index,-1,orbit),trail(atlas.seed,index,1,orbit)]:undefined;
      // Expand behind the launch corridor as well when a bank divides
      // the meadow. Keep the full swept circle inside the sampled tile.
      for(let k=0;k<(atlas.design.roam?550:150);k++){
        const sign=(k+index)%2?1:-1;
        const scale=k>=150?7+33*Math.sqrt((k-150)/400):k<2?13.6:9+Math.floor(k/12)*1.75;
        const angle=k>=150?k*2.399963:k<2?.53:k<84?((k%12)-5.5)*.21:k*2.4;
        const x=sign*Math.sin(angle)*scale,y=Math.cos(angle)*scale;
        if(!available(x,y,radius+orbit))continue;
        const path:Point[]=[];
        for(let m=0;m<(speed?64:1);m++){
          const u=sign*(m*Math.PI/32-Math.PI*.5);
          const offset=routes?.[sign<0?0:1][m];
          const ex=x+(offset?.x??orbit*Math.cos(u)),ny=y+(offset?.y??orbit*Math.sin(u)),z=ground(ex,ny);
          if(Math.hypot(ground(ex+.85,ny)-ground(ex-.85,ny),
                        ground(ex,ny+.85)-ground(ex,ny-.85))>.46)break;
          path.push(point(ex,ny,z));
        }
        if(path.length!==(speed?64:1))continue;
        const from=path[0],to=speed?path[1]:point(from.x-sign,from.y-.35,from.z);
        actors.push({kind:5,animal,from,to,speed,size:horse?2.92:1.99,radius,path});
        clearings.push({x,y,r:radius+orbit});
        found=true;break;
      }
      if(found)break;
    }
  }
  return actors;
}

export function moving(a: Actor, t: number) {
  if(a.animal && a.path && a.path.length>1){
    const n=a.path.length,u=(t*a.speed/flat(a.from,a.to)%n+n)%n;
    const i=Math.floor(u);
    return mix(a.path[i],a.path[(i+1)%n],u-i);
  }
  if (a.lane!==undefined) return runner(a.lane,t);
  const length = flat(a.from, a.to);
  if (length < .01) return {...a.from};
  const u = ((t * a.speed) / length) % 2;
  // Slow before reversing, using the same pose for rendering, range and collision.
  const x = 1 - Math.abs(u - 1);
  const ramp = Math.min(.18, a.speed*.6 / length);
  const edge = Math.min(x,1-x);
  const d = ramp > 0 && edge < ramp ? edge*edge*(2*ramp-edge)/(ramp*ramp) : edge;
  return mix(a.from, a.to, x <= .5 ? d : 1-d);
}
// Observer pose in Three.js coordinates. Kept apart from ENU flight points.
export type Viewpoint = {
  position:[number,number,number];
  orientation:[number,number,number,number];
  fov:number;
  body:boolean;
};
export const landmarks=[
  ["钟楼","Clock tower"],["步行桥","Footbridge"],["灯塔","Beacon"],["风车","Windmill"],
] as const;
export type VisualTarget=`visual:${string}`;
export type Landmark=typeof landmarks[number][1] | VisualTarget;
export function isVisual(name?:string): name is VisualTarget {
  return !!name && /^visual:[\p{L}\p{N}][\p{L}\p{N} '_-]{0,63}$/u.test(name);
}
export const siteNames=(name?:string)=>landmarks.find(([zh,en])=>name===zh || name===en);
export const identifySite=(name?:string)=>siteNames(name)?.[1];

export type Stop = Point & {
  identify?:Landmark;
  inspected?:Point[];
  observed?:Landmark;
  pace?:number;
  viewpoint?:Viewpoint;
  crop?:number;
  dwell?: number;
  ring?: boolean;
  side?: boolean;
  heading?: number;
  reshoot?: boolean;
  compareWith?:string;
  look?: Point;
  name?: string;
  place?: string;
  pass?: boolean;
  shot?: boolean;
  review?: boolean;
  action?: string;
  quality?: number;
  takenAt?: number;
};

// Project the nearest measured centre return into the local ENU frame.
// A range limit, stale fix or passing vehicle supplies no landmark evidence.
export function measured(s:{fix?:{p:Point;confidence:number};vision?:{label:string;range:number;t:number;yaw:number};
  p:Point;t:number;yaw:number;actors:Point[];sight:number;dropoutUntil:number}) {
  const v=s.vision;
  if(!v || v.label!=="facade" || !s.fix || s.fix.confidence<.7 || s.dropoutUntil ||
    s.t-v.t>.45 || s.t<v.t || Math.abs(angle(s.yaw-v.yaw))>.23 ||
    v.range<1 || v.range>=Math.min(29,s.sight)) return;
  const p=offset(s.fix.p,v.yaw,v.range);
  return s.p.z<4 && s.actors.some(q=>flat(q,p)<2.5) ? undefined:p;
}
// A map match is a suggestion, never a camera identification. Shared walls
// and neighbouring footprints can put two centres inside the same radius.
export function nearPlace(places: Place[], p: Point) {
  const candidates = places.map(place => ({
    place, score: flat(place,p)/Math.max(4,place.distance*.78)
  })).filter(x=>x.score<=1).sort((a,b)=>a.score-b.score);
  if (candidates.length>1 && candidates[1].score-candidates[0].score<.15) return;
  return candidates[0]?.place;
}
// Plan far enough back for the building's own outer wall to pass the
// same identity check as small buildings, including one grid cell of error.
const subjectFraction=.72;
export function buildingDistance(radius:number) {
  return Math.max(15,radius+7,Math.ceil((radius+1)/subjectFraction));
}
// Aim just outside the visible facade. An unrelated foreground wall
// cannot stand in for a distant landmark.
export function surface(f:Field, eye:Point, target:Point, radius:number) {
  const span=flat(eye,target);
  if (span<3) return;
  for (let d=.5;d<=span;d+=.5) {
    const p=mix(eye,target,d/span);
    if (height(f,p.x,p.y,0,p.z)>=p.z) {
      const look=mix(eye,target,(d-.5)/span);
      return flat(look,target)<=radius*subjectFraction && d>=3.5 ? look : undefined;
    }
  }
  return target;
}
// Choose a clear vantage on the visible side. The actual nearest occupied
// surface along the sight line becomes the aim point, not the building centre.
export function vantage(f: Field, start: Point, target: Point & Pick<Place,"overview"|"facing">, radius: number, rotation = 0) {
  const base = !rotation && target.facing!==undefined ? target.facing : towards(target, start) + rotation;
  let best: Stop | undefined,
    cost = Infinity;
  for (const delta of [0, 0.3, -0.3, 0.65, -0.65, 1, -1, 1.5, -1.5, 2, -2, Math.PI]) {
    const yaw = base + delta;
    for (const extra of [0, 5, 12, 22]) {
      // A low, wide surface can read as a line from the normal side view.
      // Prefer an elevated angle without changing the actual aim point.
      const rise=target.overview?Math.min((radius+extra)*.58,(f.ceiling??100)-target.z):2;
      const q = offset(target, yaw, radius + extra, Math.max(7, target.z + rise));
      q.z = Math.max(q.z, height(f, q.x, q.y, 1.3) + 3);
      if (q.z > Math.min(100,f.ceiling??100)) continue;
      const look = surface(f,q,target,radius);
      if (!look) continue;
      const score = q.z + Math.abs(delta) * 20 + extra + 0.12 * flat(q, start) + flat(look, target) * 0.15;
      if (score < cost) {
        // The optical centre is above the vehicle origin. A single visible
        // ray through railings is not enough to frame the requested subject.
        const eye=point(q.x,q.y,q.z+.17);
        if(!visible(f,eye,look))continue;
        const coverage=framing(f,eye,look,[],[]);
        if(coverage<45)continue;
        const adjusted=score+Math.max(0,67-coverage)*.5;
        if(adjusted>=cost)continue;
        best = { ...q, look };
        cost = adjusted;
      }
    }
  }
  return best;
}
// Horizontal and vertical speeds are controlled independently. During a
// descent the aircraft can be below a straight 3D interpolation long before
// it reaches a tree. Only combine the axes when the whole altitude band
// is clear. Otherwise plan a level crossing and a separate vertical leg.
function passage(f:Field,a:Point,b:Point,margin:number){
  const n=Math.max(1,Math.ceil(flat(a,b)*2));
  const low=Math.max(.25,Math.min(a.z,b.z)-1);
  const high=Math.max(a.z,b.z)+1;
  for(let i=0;i<n;i++){
    const q=mix(a,b,(i+.5)/n);
    if(height(f,q.x,q.y,margin+.25,high)>low) return false;
  }
  return true;
}
// A pilot can take over with less room than the nominal cruise buffer.
// Allow only a short level departure out of that buffer, never a tighter
// arrival. Each interval is enclosed by its midpoint plus half the step.
function depart(f:Field,p:Point,toward:Point,margin:number){
  if(p.z<1 || margin<=.75 || height(f,p.x,p.y,.85,p.z+1)>p.z-1)return;
  const heading=towards(p,toward);
  for(const k of [0,1,-1,2,-2,3,-3,4]){
    const bearing=heading+k*Math.PI/4;
    const q=offset(p,bearing,3);
    if(height(f,q.x,q.y,margin+.25)>p.z-1)continue;
    let free=true;
    for(let j=0;j<24;j++){
      const a=offset(p,bearing,(j+.5)/8);
      const radius=.75+(margin-.75)*Math.min(1,(j+1)/12);
      if(height(f,a.x,a.y,radius+.063,p.z+1)>p.z-1){free=false;break;}
    }
    if(free)return q;
  }
}
function exit(f:Field,p:Point,toward:Point,margin:number) {
  if(height(f,p.x,p.y,margin)<=Math.max(.25,p.z-.5)) return p;
  // Never slide an idle aircraft along the ground to escape an overhang.
  if(p.z<1) return;
  const heading=towards(p,toward);
  for(const d of [3,6,10,16,23,32])
    for(const k of [0,1,-1,2,-2,3,-3,4]){
      const q=offset(p,heading+k*Math.PI/4,d);
      if(height(f,q.x,q.y,margin)<=Math.max(.25,p.z-.5) && passage(f,p,q,margin)) return q;
    }
}

// Compare lateral bypasses and a climb with the same clearance test.
export function path(f: Field, a: Point, b: Point, speed: number, climb = 4, margin = 1.1):Point[]|undefined {
  if(f.atlas) {
    if(!Number.isFinite(a.x+a.y+a.z+b.x+b.y+b.z) ||
      Math.max(Math.abs(a.x),Math.abs(a.y),Math.abs(b.x),Math.abs(b.y))+margin>=limit ||
      Math.max(a.z,b.z)>(f.ceiling??110)) return;
    if(flat(a,b)<96 && Math.min(a.z,b.z)>=3 && passage(f,a,b,margin)) return [point(b.x,b.y,b.z)];
    const from=exit(f,a,b,margin)??depart(f,a,b,margin),to=exit(f,b,a,margin);
    if(!from || !to) return;
    if(from!==a || to!==b){
      const middle=path(f,from,to,speed,climb,margin);
      if(!middle) return;
      return [...(from===a?[]:[from]),...middle,...(to===b?[]:[point(b.x,b.y,b.z)])];
    }
    // Every generated solid, including its swept animation, is below the
    // atlas envelope. A long return must not materialize thousands of tiles.
    if(flat(a,b)>900) {
      const top=Math.max(a.z,b.z,roof+3);
      if(top>(f.ceiling??110)) return;
      return [point(a.x,a.y,top),point(b.x,b.y,top),point(b.x,b.y,b.z)];
    }
  }
  // A vertical lift above an empty pad needs no intermediate cruise altitude.
  if(a.x===b.x && a.y===b.y && b.z>a.z && b.z<=(f.ceiling??110) && height(f,a.x,a.y,margin)<=.25)
    return [point(b.x,b.y,b.z)];
  let best: Point[] | undefined,
    cost = Infinity;
  const bearing = towards(a, b);
  for (const k of [0, 6, -6, 14, -14, 28, -28, 55, -55]) {
    const mid = offset(mix(a, b, 0.5), bearing + Math.PI / 2, k);
    const top = Math.max(6, a.z, b.z, Math.max(peak(f, a, mid, margin), peak(f, mid, b, margin)) + 2.5);
    if (top > (f.ceiling??110)) continue;
    const score = (flat(a, mid) + flat(mid, b)) / speed + (2 * top - a.z - b.z) / climb + (k ? 2 : 0);
    if (score >= cost) continue;
    const p = [point(a.x, a.y, top)];
    if (k) p.push(point(mid.x, mid.y, top));
    p.push(point(b.x, b.y, top), point(b.x, b.y, b.z));
    best = p.filter((q, i) => dist(q, i ? p[i - 1] : a) > 0.08);
    cost = score;
    if (!k && top <= Math.max(a.z, b.z, 6)) break;
  }
  return best;
}
