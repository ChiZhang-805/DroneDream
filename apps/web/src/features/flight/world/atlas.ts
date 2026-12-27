import {context as landContext,envelope,landUse,rootSite,sampleGrid,surface,type Relief,type Surface} from "./terrain";
import {anatomy,animals,conifer,vegetation,type Tree,type Herd} from "./nature";
import {canopyPotential} from "./geography";
import {codebook,network,packed} from "../models/infer";
import parcels from "../models/parcels.json";
import layout from "../models/layout.json";
import districts from "../models/districts.json";
import infill from "../models/infill.json";
import context from "../models/context.json";
import captions from "../models/captions.json";

const parcelWidth=12;
export const planning={
  saved:network(["存档布局","Saved layouts"],layout.original,8,1),
  layout:network(["区域布局","District layout"],layout.spatial,8,1),
  footprint:packed(["建筑体量","Building footprint"],parcels.layers,108,192),
  blocks:network(["街区结构","Block geometry"],districts.layers,parcelWidth,3*64,()=>
    districts.grids?.length===64 && districts.grids.every(grid=>
      grid?.length===16*16 && codebook(grid,parcelWidth))),
  fill:network(["相邻地块补全","Neighbour infill"],infill.layers,4*parcelWidth,parcelWidth),
  context:network(["街区关联","District context"],context.layers,8*parcelWidth,parcelWidth),
  caption:network(["描述到轮廓","Text to contour"],captions.layers,captions.terms.length,24)
};

// Consume the longest alias first so a compound is not counted twice.
const aliases=captions.terms.flatMap(([, ...names],i)=>names.map(term=>({term,i})))
  .sort((a,b)=>b.term.length-a.term.length);
// Store a compact shape code in the recipe, never a prompt or a raw scan.
export function describeShape(phrase:string) {
  const words=new Set(phrase.toLowerCase().match(/[a-z]+/g));
  const features=captions.terms.map(([word])=>Number(words.has(word)));
  for(const {term,i} of aliases)if(phrase.includes(term)){
    features[i]=1;
    phrase=phrase.replaceAll(term," ");
  }
  const length=Math.sqrt(features.reduce((sum,x)=>sum+x,0));
  if(!length)return;
  return planning.caption.predict(features.map(x=>x/length)).map(x=>Math.min(127,Math.max(-127,Math.round(x*32)))||0);
}

// Shared by the simulator worker and the renderer. All geometry is expressed
// in east/north/up metres. No closures, Three objects or random state on the wire.
export const forms=["box","orb","drum","taper","cone","gem","roof","hoop","arm","arch","coil","pod","flare","curl"] as const;
export type Form=typeof forms[number];
export const finishes=["matte","glass","light","metal","water","leaf","brick","wood","glaze"] as const;
export type Finish=typeof finishes[number];
export type Part=[Form,number,number,number,number,number,number,string,number?,Finish?,number?,number?,number?,number?,number?,number?,number?];
type Family="village"|"city"|"grove";
export type Contour="vessel"|"bowl"|"sculpture";
export const solids=["mug","jug","teapot","bowl","pot","hat","horse","elephant","dog","boot","bell","hammer","basket"] as const;
export type Solid=typeof solids[number];
export type Motif={name:string;contour?:Contour; solid?:Solid; hint?:number[];family?:Family;neighbours?:Family;parts:Part[];asset?:string;spaced?:boolean;facing?:number;lift?:number;float?:number;rare?:boolean;anchor?:number;reach?:number;inverted?:boolean;island?:boolean;cascade?:1|-1;dial?:boolean};
// The minute hand carries the dial's twelve ticks. Count the rendered pieces
// against the scene budget without serializing 24 individual coordinates.
const dialTicks=(m:Motif,p:Part)=>m.dial && p[0]==="box" && p[9]==="metal" &&
  p[3]===15.24 && p[6]===1.74 && Math.abs(p[2])===3.94 &&
  !m.parts.some(q=>q?.[0]==="orb" && Math.abs(q[2])===3.865);
export type Design=Relief & {
  trees?:Tree[];herd?:Herd[];roam?:true;
  title:string; sky:string; horizon:string; ground:string; accent:string;
  ink:number; gloss:number; haze:number; water:number; cover:number; relief:number;
  districts?:boolean;spatial?:boolean;basins?:boolean;skyline?:number[];watershed?:boolean;habitat?:boolean;slope?:number;motifs:Motif[];foliage?:string;broadleaf?:boolean;
  parcels?:boolean;infill?:boolean;promenade?:boolean;learned?:boolean;detail?:boolean;street?:number;snowpack?:number;cloudSea?:boolean;orbital?:boolean;aurora?:boolean;flock?:boolean;next?:Design;
};
export type Atlas={seed:number;design:Design;density:number};
export type Block={
  tree?:Tree;strain?:number;
  form:Form; asset?:string; contour?:Contour; solid?:Solid; hint?:number[]; fork?:boolean; sapling?:boolean; door?:"village"|"city"; x:number;y:number;z:number; w:number;d:number;h:number;
  yaw:number; color:string; finish:Finish; wave:number; phase:number; group:number;
  inverted?:boolean;
  flow?:1|-1;
  leaded?:boolean;
  crag?:boolean;
  arc?:number;
  site?:{x:number;y:number};
  crossing?:boolean;
  hand?:number;
};
export const span=96;
export const sector=(x:number)=>Math.floor((x+span/2)/span);
export const limit=32768;
export const roof=91;
const bounded=(n:unknown,min:number,max:number):n is number=>
  typeof n==="number" && Number.isFinite(n) && n>=min && n<=max;
const paint=(x:unknown):x is string=>typeof x==="string" && /^#[a-f0-9]{6}$/i.test(x);
const title=(x:unknown):x is string=>typeof x==="string" && x.length<=40 &&
  /^[\p{L}\p{N}][\p{L}\p{N} ·'’-]*$/u.test(x);
const number=(v:unknown,defaultValue:number)=>bounded(v,0,1)?v:defaultValue;

// Both imported tours and device suggestions pass through this parser. Never
// accept URLs, executable tools, shader source or an unbounded repetition loop.
export function design(input:unknown):Design|undefined {
  if(!input || typeof input!=="object") return;
  const a=input as Design;
  if(a.trees!==undefined && !vegetation(a.trees) || a.herd!==undefined && !animals(a.herd))return;
  if(a.earth!==undefined && (!Array.isArray(a.earth) || a.earth.length!==3 ||
    !bounded(a.earth[0],-90,90) || !Number.isInteger(a.earth[1]) ||
    !bounded(a.earth[1],0,3) || !bounded(a.earth[2],0,1)))return;
  if(!title(a.title)|| !Array.isArray(a.motifs)||a.motifs.length<1||a.motifs.length>8) return;
  const motifs:Motif[]=[];
  let budget=0;
  for(const m of a.motifs) {
    if(!m || !title(m.name) || motifs.some(o=>o.name.toLowerCase()===m.name.toLowerCase()) ||
       !Array.isArray(m.parts) || !m.parts.length || m.parts.length>48) return;
    if(!bounded(m.lift??0,0,48)||!bounded(m.float??0,0,4)) return;
    const parts:Part[]=[];
    const seen=new Set<string>();
    for(const p of m.parts) {
      if(!Array.isArray(p) || p.length<8 || p.length>17 || p.some(v=>v===null) || !forms.includes(p[0]) ||
         !bounded(p[1],-40,40)||!bounded(p[2],-40,40)||!bounded(p[3],0,64)||
         ![p[4],p[5],p[6]].every(n=>bounded(n,.02,64)) || !paint(p[7]) ||
         !bounded(p[8]??0,-720,720)||!finishes.includes(p[9]??"matte")||
         !Number.isInteger(p[10]??1)||!bounded(p[10]??1,1,24)||
         !p.slice(11,14).every(n=>bounded(n,-30,30))||!bounded(p[14]??0,-360,360)||
         !bounded(p[15]??0,-360,360)||!bounded(p[16]??1,.1,3)) return;
      // Coincident copies cause flicker. Keep the first surface and avoid
      // spending either the GPU or the column budget on zero-length arrays.
      const part=p.slice() as Part;
      if((part[10]??1)>1 && !part.slice(11,15).some(Boolean)) part[10]=1;
      const identity=JSON.stringify([...part.slice(0,7),part[8]??0,...((part[10]??1)>1?part.slice(10):[])]);
      if(seen.has(identity)) continue;
      seen.add(identity);
      const repeat=part[10]??1;
      if(p[3]+(repeat-1)*(p[13]??0)<0) return;
      budget+=repeat*(p[0]==="hoop"?24:dialTicks(m,part)?13:1);
      if(budget>384) return;
      parts.push(part);
    }
    // A local neural surface has a single immutable, conservative envelope.
    // Rendering or losing a cached asset can never change a collision column.
    if(m.asset!==undefined && (typeof m.asset!=="string" || !/^[a-f0-9]{64}$/.test(m.asset) ||
      parts.length!==1 || parts[0][0]!=="box" || parts[0].length!==8)) return;
    motifs.push({name:m.name,parts,...(m.asset?{asset:m.asset}:{}),
      ...(!m.asset && !m.family && parts.length===1 && parts[0][0]==="box" &&
        (m.contour==="vessel" || m.contour==="bowl" || m.contour==="sculpture")?{
          contour:m.contour,
          ...(m.solid && solids.includes(m.solid) && (parts[0][10]??1)===1?{solid:m.solid}:{}),
        }:{}),
      ...(!m.asset && !m.family && (parts.some(p=>p[0]==="pod") ||
          parts.length===1 && parts[0][0]==="box" && ["bowl","sculpture","vessel"].includes(m.contour??"")) &&
          Array.isArray(m.hint) && m.hint.length===24 && m.hint.every(n=>Number.isInteger(n) && Math.abs(n)<=127)
          ?{hint:m.hint.slice()}:{}),
      ...(m.dial===true && !m.asset?{dial:true}:{}),
      ...(m.asset && bounded(m.facing,-Math.PI,Math.PI)?{facing:m.facing}:{}),
      ...(m.cascade===1 || m.cascade===-1?{cascade:m.cascade}:{}),
      ...(m.inverted===true?{inverted:true}:{}),...(m.island===true?{island:true}:{}),
      ...(!m.asset && (m.family==="village" || m.family==="city" || m.family==="grove")?{family:m.family}:{}),
      ...(m.asset && m.spaced && (m.neighbours==="village" || m.neighbours==="city" ||
        m.neighbours==="grove")?{neighbours:m.neighbours}:{}),
      ...(m.spaced===true?{spaced:true}:{}),lift:m.lift??0,float:m.float??0,rare:m.rare===true,
      ...(bounded(m.anchor,0,7) && Number.isInteger(m.anchor)?{anchor:m.anchor}:{}),
      ...(bounded(m.reach,0,1)?{reach:m.reach}:{})});
  }
  // Only one crossing. Both sides use the same geometry and mesh ID validation.
  if(a.next!==undefined && (!a.next || a.next.next!==undefined)) return;
  const next=a.next && design(a.next);
  if(a.next && !next) return;
  const result={title:a.title,sky:paint(a.sky)?a.sky:"#609dd4",horizon:paint(a.horizon)?a.horizon:"#ffe2b8",
    ground:paint(a.ground)?a.ground:"#80a276",accent:paint(a.accent)?a.accent:"#ffd481",
    ...(bounded(a.street,.15,1)?{street:a.street}:{}),
    ...(a.earth?{earth:[...a.earth] as typeof a.earth}:{}),
    ...(a.earth && a.topology===true?{topology:true}:{}),
    ...(a.earth && a.topology===true && a.ecotone===true?{ecotone:true}:{}),
    ...(Array.isArray(a.region) && a.region.length===7 && a.region.every(n=>Number.isInteger(n) && bounded(n,0,32)) &&
      a.region.some(Boolean)?{region:a.region.slice()}:{}),
    ...(bounded(a.landform,.05,1) && !a.next?{landform:a.landform,
      ...(a.dry?{dry:true}:{}),...(a.wilderness?{wilderness:true,
        ...(a.coast==="shore" || a.coast==="ocean"?{coast:a.coast}:{}),...(a.crops?{crops:true}:{})}:{})}:{}),
    ...(bounded(a.snowpack,.01,1)?{snowpack:a.snowpack}:{}),
    ...(a.cloudSea===true?{cloudSea:true}:{}),...(a.orbital===true?{orbital:true}:{}),
    ...(a.aurora===true?{aurora:true}:{}),...(a.flock===true?{flock:true}:{}),
    ink:number(a.ink,0),gloss:number(a.gloss,.25),haze:number(a.haze,.32),
    water:number(a.water,0),cover:number(a.cover,.36),relief:number(a.relief,.42),
    ...(paint(a.foliage)?{foliage:a.foliage}:{}),
    ...(a.districts===true?{districts:true}:{}),
    ...(a.districts===true&&a.spatial===true?{spatial:true}:{}),
    ...(a.districts===true&&a.spatial===true&&a.basins===true?{basins:true}:{}),
    ...(a.parcels===true?{parcels:true}:{}),
    ...(a.parcels===true && a.infill===true?{infill:true}:{}),
    ...(a.promenade===true?{promenade:true}:{}),
    ...(a.learned===true?{learned:true}:{}),
    ...(a.learned===true && a.detail===true?{detail:true}:{}),
    ...(Array.isArray(a.skyline) && a.skyline.length===8 && a.skyline.every(v=>bounded(v,0,1))?
      {skyline:a.skyline.slice()}:{}),
    ...(a.trees?{trees:a.trees.slice()}:{}),
    ...(a.herd?{herd:a.herd.map(({species,action})=>({species,action})),...(a.roam===true?{roam:true as const}:{})}:{}),
    ...(a.broadleaf===true?{broadleaf:true}:{}),
    ...(a.watershed===true?{watershed:true}:{}),
    ...(a.habitat===true?{habitat:true}:{}),...(bounded(a.slope,.15,1.7)?{slope:a.slope}:{}),motifs,...(next?{next}:{})};
  const limit=next?14440:7200;
  if(JSON.stringify(result).length<=limit)return result;
  // Do not lose a requested subject or disable local inference just to
  // serialize redundant defaults. Keep older address formats unchanged.
  if(result.region && !next){
    for(const m of motifs){
      if(!m.rare)delete m.rare;
      if(m.dial)continue;
      if(!m.lift)delete m.lift;
      if(!m.float)delete m.float;
    }
    if(JSON.stringify(result).length<=limit)return result;
  }
}

export const across=(scene:Design,name:string)=>
  scene.motifs.some(m=>m.name===name)?"云海彼岸 "+name:name;

export const motifsOf=(scene?:Design)=>scene?.next?
  [...scene.motifs,...scene.next.motifs]:scene?.motifs??[];

// UI indices are dense. Physics uses two separate groups of eight so
// adding a motif in the first district cannot relabel an existing block.
export function withMotifs(scene:Design,motifs:Motif[]) {
  const n=scene.motifs.length;
  return scene.next?{...scene,motifs:motifs.slice(0,n),next:{...scene.next,motifs:motifs.slice(n)}}:
    {...scene,motifs};
}

export function seedFor(seed:number,x:number,y:number) {
  let v=(seed^Math.imul(x,0x9e3779b1))>>>0;
  v=Math.imul(v^(v>>>16),0x85ebca6b)^Math.imul(y,0xc2b2ae35);
  v=Math.imul(v^(v>>>16),0x7feb352d);
  v=Math.imul(v^(v>>>15),0x846ca68b);
  return (v^(v>>>16))>>>0;
}
export function randomAt(seed:number,x:number,y:number) {
  let v=seedFor(seed,x,y);
  return ()=>((v=Math.imul(v,1664525)+1013904223>>>0)/4294967296);
}
export type Site={x:number;y:number;z:number;name:string;distance:number;overview?:boolean;facing?:number};
type Band={base:number;top:number};
export type Tile={x:number;y:number;blocks:Block[];sites:Site[];cells:Float32Array;ground?:Float32Array;terrain?:Surface;bands:Map<number,Band[]>};
const cache=new WeakMap<Atlas,Map<number,Tile>>();
const key=(x:number,y:number)=>x*65536+y;
const side=(b:Block)=> {
  const co=Math.abs(Math.cos(b.yaw)),si=Math.abs(Math.sin(b.yaw));
  return [(b.w*co+b.d*si)/2,(b.w*si+b.d*co)/2];
};
function mark(t:Tile,b:Block) {
  const [east,north]=side(b),to=b.z+b.h+b.wave;
  if(to<.22) return;
  const bottom=Math.max(0,b.z-b.wave);
  // Each solid stays inside its owner tile. Test cell centres against
  // the inflated oriented footprint so even thin beams stop a scan.
  const x=b.x-t.x+span/2,y=b.y-t.y+span/2;
  const co=Math.cos(b.yaw),si=Math.sin(b.yaw),padding=(Math.abs(co)+Math.abs(si))*.5;
  for(let j=Math.max(0,Math.floor(y-north));j<Math.min(span,Math.ceil(y+north));j++) {
    for(let i=Math.max(0,Math.floor(x-east));i<Math.min(span,Math.ceil(x+east));i++){
      const dx=i+.5-x,dy=j+.5-y;
      const u=Math.max(0,Math.abs(dx*co+dy*si)-padding)*2/b.w;
      const v=Math.max(0,Math.abs(dy*co-dx*si)-padding)*2/b.d;
      if(u>1 || v>1 || (["orb","cone","drum","taper","gem"].includes(b.form) && u*u+v*v>1)) continue;
      const k=j*span+i;
      t.cells[k]=Math.max(t.cells[k],to);
      const column=t.bands.get(k)??[];
      const prior=column.find(s=>s.top+.01>=bottom && s.base<=to+.01);
      if(prior) {prior.base=Math.min(prior.base,bottom);prior.top=Math.max(prior.top,to);}
      else column.push({base:bottom,top:to});
      t.bands.set(k,column);
    }
  }
}

function assemble(m:Motif,group:number,unique=false) {
  const out:Block[]=[];
  for(const part of m.parts) {
    const [form,x,y,z,w,d,h,color,yaw=0,finish="matte",count=1,dx=0,dy=0,dz=0,spin=0,bend=0,taper=1]=part;
    let east=x,north=y;
    for(let i=0;i<count;i++){
      const a=(yaw+i*spin)*Math.PI/180;
      const f=1+(taper-1)*i/Math.max(1,count-1),angle=i*bend*Math.PI/180;
      const base={form,...(form==="pod"?{hint:m.hint}:{}),...(m.contour?{contour:m.contour,solid:m.solid,hint:m.hint}:{}),...(m.family==="grove" && form==="drum" && z>0?{fork:true}:{}),...(m.asset?{asset:m.asset}:{}),x:east,y:north,z:z+i*dz,w:w*f,d:d*f,h:h*f,yaw:a,color,finish,wave:0,phase:0,group};
      east+=dx*Math.cos(angle)-dy*Math.sin(angle);
      north+=dx*Math.sin(angle)+dy*Math.cos(angle);
      if(m.dial && form==="box" && finish==="metal" && z===15.24 && (h===1.74 || h===1.28)){
        out.push({...base,hand:Math.sign(y)*(h===1.74?1:12)});
        if(dialTicks(m,part)) for(let hour=0;hour<12;hour++){
          const theta=hour*Math.PI/6,size=hour%3===0?.22:.125;
          out.push({...base,form:"orb",x:base.x+1.94*Math.sin(theta),y:Math.sign(y)*3.865,
            z:base.z+1.94*Math.cos(theta)-size/2,w:size,d:.10,h:size});
        }
      } else if(form!=="hoop") out.push(base);
      else for(let j=0;j<24;j++) {
        const theta=j*Math.PI/12,along=Math.cos(theta)*base.w*.5;
        const thick=Math.max(base.d,Math.max(base.w,base.h)*.14);
        out.push({...base,form:"orb",arc:j,x:base.x+along*Math.cos(a),y:base.y+along*Math.sin(a),
          z:base.z+(1+Math.sin(theta))*base.h*.5-thick*.5,w:thick,d:base.d,h:thick});
      }
    }
  }
  // A device can give the same solid twice via different paths, e.g. a
  // rotated copy in a fan and an explicit wall. Compare expanded solids,
  // preserving joints and nested parts whose volumes differ.
  if(!unique || out.length<2 || m.dial)return out;
  const seen=new Set<string>();
  return out.filter(a=>{
    const box=a.form==="box",round=a.form==="orb" || a.form==="drum" || a.form==="taper" || a.form==="cone";
    const swap=(box || round) && a.w<a.d;
    const period=box && a.w===a.d?90:box || round?180:360;
    const degrees=round && a.w===a.d?0:a.yaw*180/Math.PI+(swap?90:0);
    const turn=(Math.round(degrees*1000)%(period*1000)+period*1000)%(period*1000);
    const size=[a.x,a.y,a.z,swap?a.d:a.w,swap?a.w:a.d,a.h].map(n=>Math.round(n*100000));
    const key=[a.form,turn,...size].join(",");
    if(seen.has(key))return false;
    seen.add(key);
    return true;
  });
}
function grove(m:Motif,x:number,y:number,phase:number):Part[]{
  const rand=randomAt(Math.floor(phase*1e5),Math.floor(x),Math.floor(y));
  const p:Part[]=[];
  const trees=1+Math.floor(rand()*3);
  for(let k=0;k<trees;k++){
    const a=k*2.4+phase;
    const r=trees===1?0:3.8+rand()*1.6;
    const east=r*Math.cos(a),north=r*Math.sin(a);
    const scale=(k?.44:.76)+rand()*.39;
    const w=scale*(2.7+rand()*2.4);
    const height=scale*(2.1+rand()*2.3);
    const trunk=m.parts[0][7];
    p.push(["drum",east,north,0,w*.16,w*.16,height,trunk,0,"wood"],
      ["drum",east,north,height,w,w,scale*4.3,trunk,0,"wood"]);
    const count=4+Math.floor(rand()*4);
    for(let n=0;n<count;n++){
      const t=a+n*2.4,d=w*(.9+rand()*.52);
      const branch=n===count-1?0:w*.39;
      p.push(["orb",east+branch*Math.cos(t),north+branch*Math.sin(t),height+scale*(1.37+n*.45),
        d,d,scale*(3.4+rand()*2.5),m.parts.at(-1)![7],0,"leaf"]);
    }
    // Young growth below the canopy breaks up exposed trunks along banks.
    const bushes=Math.floor(rand()*5);
    for(let b=0;b<bushes;b++){
      const t=a+b*2.03,d=1.3+rand()*2;
      p.push(["orb",east+w*.67*Math.cos(t),north+w*.67*Math.sin(t),0,d,d,d*.62,"#637e37",0,"leaf"]);
    }
  }
  return p;
}

// A cluster of lanterns shares a plinth. Change the silhouette, tiers and
// offsets together; the leaded glass is shaded in the same local frame.
export function spires(height:number,seed:number):Part[]{
  const rand=randomAt(seed,13,37),parts:Part[]=[];
  const gold="#f9b85a",ivory="#fff4cd";
  const palette=["#26ced5","#7172ed","#f85d98","#43b6f5","#aa69ed"];
  const base=Math.floor(rand()*palette.length);
  const colour=(i:number)=>palette[(i+base)%palette.length];
  const broad=height>28;
  const wings=broad?5:3;
  parts.push(["drum",0,0,0,14,15,1.1,ivory,0,"matte"],
    ["drum",0,0,1.1,14.2,15.2,.22,gold,0,"metal"]);
  const lantern=(x:number,y:number,d:number,h:number,i:number)=>{
    const cap=d*(.94+rand()*.82),tone=colour(i);
    const sill=1.32+(h-1.32)*(.34+rand()*.26);
    parts.push(["drum",x,y,1.32,d,d,sill-1.32,blend(tone,"#142d57",.58),0,"glass"],
      ["drum",x,y,sill,d*1.12,d*1.12,.38,ivory,0,"matte"],
      ["drum",x,y,sill+.38,d*.86,d*.86,h-sill-.38,tone,0,"glass"],
      ["drum",x,y,h,d*1.04,d*1.04,.4,gold,0,"metal"],
      ["cone",x,y,h+.4,d*1.04,d*1.04,cap,colour(i+1),0,"glass"],
      ["orb",x,y,h+cap+.28,.44,.44,.65,gold,0,"light"]);
  };
  lantern(0,0,broad?6.4:5.6,height,0);
  for(let i=1;i<=wings;i++){
    const a=i*Math.PI*2/wings+seed*.01;
    const h=height*(.29+.49*rand());
    lantern(Math.cos(a)*4.7,Math.sin(a)*4.7,2.2+rand()*1.5,h,i);
  }
  return parts;
}

// One code covers 32 metres, one neighbourhood covers 512. Generated
// codes carry the street pattern. Coordinate noise varies each individual
// parcel without depending on tile cache order, frame rate or camera pose.
function neighbourhood(seed:number,east:number,north:number,urban:boolean){
  const i=Math.floor(east/16),j=Math.floor(north/16);
  const roll=seedFor(seed^0x29321,i,j);
  const grid=districts.grids[(urban?32:0)+roll%32];
  // Reflect both axes together with the parcel addresses. Keep the
  // meaning of the facade width and depth intact under reflection.
  const u=east-i*16,v=north-j*16;
  return grid[(roll&32?15-v:v)*16+(roll&64?15-u:u)];
}
export function parcel(seed:number,x:number,y:number,urban:boolean,complete=false,learned=false,detail=false) {
  const east=Math.floor(x/32),north=Math.floor(y/32);
  const code=neighbourhood(seed,east,north,urban);
  // Share a low-frequency component across edges, including the four
  // corners. Never use the order in which the renderer requested tiles.
  const neighbours=[[-1,0],[1,0],[0,1],[0,-1]].map(([dx,dy])=>
    neighbourhood(seed,east+dx,north+dy,urban));
  const jitter=randomAt(seed^0xd3fb,east,north);
  const empty=code.every(c=>c===0);
  // Infer from immutable source codes only. The network saw north-up
  // rasters in training, so row +1 corresponds to south in ENU.
  const [west,right,up,south]=neighbours;
  const fill=complete && neighbours.some(row=>row.some(Boolean)) ?
    planning.fill.predict([...west,...right,...south,...up].map(v=>v/32)):undefined;
  let local:number[]|undefined;
  if(learned && fill){
    const corners=[[-1,-1],[1,-1],[-1,1],[1,1]].map(([dx,dy])=>
      neighbourhood(seed,east+dx,north+dy,urban));
    local=[west,right,south,up,...corners].flat().map(v=>v/32);
    const delta=planning.context.predict(local);
    for(let k=0;k<parcelWidth;k++)fill[k]+=delta[k];
  }
  const latent=code.map((c,k)=>{
    const noise=jitter()+jitter()+jitter()-1.5;
    if(fill) return (empty?fill[k]:.76*c/32+.24*fill[k])+noise*(empty?.88:.4);
    return (.8*c+.05*neighbours.reduce((n,a)=>n+a[k],0))/32+noise*(empty?1.5:.4);
  });
  const field=planning.blocks.predict(latent);
  // Add the measured footprint residual at the unperturbed centre. Only
  // occupied lots have support in the training distribution.
  const resolved=detail && !empty && local!==undefined;
  if(resolved && local){
    const residual=planning.footprint.predict([...code.map(v=>v/32),...local]);
    for(let n=0;n<field.length;n++)field[n]+=residual[n];
  }
  let h=0,pitch=0,area=0,wide=0,deep=0,lean=0,peak=0;
  for(let n=0;n<64;n++){
    const w=Math.max(0,Math.min(1,(field[n]+1)*.5));
    area+=w;
    const elevation=101**Math.max(0,Math.min(1,(field[64+n]+1)*.5));
    h+=w*elevation;
    if(resolved){
      lean+=(n%8-3.5)*w;
      if(w>.42) peak=Math.max(peak,elevation);
    }
    pitch+=w*Math.max(0,Math.min(1,(field[128+n]+1)*.5));
    wide+=w*((n%8)-3.5)**2;
    deep+=w*(Math.floor(n/8)-3.5)**2;
  }
  const mean=h/Math.max(.01,area);
  return {height:Math.max(3,mean-1),slope:pitch/Math.max(.01,area),
    ...(resolved?{offset:Math.max(-1,Math.min(1,lean/Math.max(.1,area)/2)),step:Math.min(4,Math.max(0,Math.round((peak-mean)/3.35)))}:{}),
    coverage:(empty?.25:1)*area/64,aspect:Math.max(.78,Math.min(1.27,Math.sqrt((1+wide)/(1+deep))))};
}
type Parcel=ReturnType<typeof parcel>;

// Give each parcel its own random stream so the number of windows cannot
// move neighbours or landing corridors. All trim goes through mark().
function residence(m:Motif,x:number,y:number,phase:number,habitat=false,lot?:Parcel,learned=false):Part[]{
  const rand=randomAt(Math.floor(phase*1e6),Math.floor(x),Math.floor(y));
  const pick=(colors:string[])=>colors[Math.floor(rand()*colors.length)];
  const urban=m.family==="city";
  if(urban && m.parts[0][0]==="drum" && m.parts.some(a=>a[0]==="cone" && a[9]==="glass"))
    return spires(10+rand()*27,Math.floor(rand()*1e5));
  const plaster=pick(urban?["#bbc6cd","#e2d2b4","#9cabae","#e6e1d7"]:
    ["#faebce","#f4cf9f","#e2b383","#e4e6cf","#d69065","#ffefd6"]);
  const finish=learned?m.parts[0][9]:undefined;
  const facing=finish==="brick" || finish==="wood"?finish:undefined;
  const walls=blend(plaster,m.parts[0][7],facing?.88:.21);
  const trim=pick(["#694032","#48322d","#415957","#835432"]);
  const tiles=pick(["#35404a","#753e36","#ab5530","#395e61","#55616b"]);
  const pane=pick(["#284955","#365968","#456477","#325452"]);
  const p:Part[]=[];
  const box=(a:number,b:number,z:number,w:number,d:number,h:number,color:string,finish:Finish="matte")=>
    p.push(["box",a,b,z,w,d,h,color,0,finish]);
  const wing=(a:number,b:number,z:number,w:number,d:number,floors:number,entrance:boolean)=>{
    const height=3.35*floors+(entrance || urban?0:-.26),top=z+height;
    const cladding=rand()<.3?"brick":"matte";
    box(a,b,z,w,d,height,walls,facing??cladding);
    box(a,b,z,w+.16,d+.16,entrance?.42:.36,"#968673","brick");
    const bays=w>10?5:3,step=w/bays;
    const facade=b-d/2;
    for(let k=0;k<floors;k++){
      const sill=z+k*3.35+.82;
      for(const side of [-1,1]){
        const face=b+side*(d/2+.055);
        const door=side<0 && !k && entrance;
        if(urban){
          box(a,face,sill,w-.85,.13,1.99,pane,"glass");
          box(a,face,sill-.15,w+.06,.39,.15,trim,"metal");
        } else {
          const count=door?(bays-1)/2:bays;
          for(let n=0;n<(door?2:1);n++){
            const first=a-w/2+step*(.5+n*(count+1));
            p.push(["box",first,face,sill,step*.57,.13,1.72,pane,0,"glass",count,step],
              ["box",first,face,sill-.12,step*.69,.34,.12,"#ede2c9",0,"matte",count,step]);
          }
        }
      }
      for(const side of [-1,1])
        p.push(["box",a+side*(w/2+.055),b-d*.23,sill,.14,d*.23,1.77,pane,0,"glass",2,0,d*.46]);
    }
    if(entrance){
      box(a,facade-.12,z,1.54,.22,2.61,trim,"wood");
      box(a,facade-.3,z,2.3,.7,.18,"#b1a48c");
      const porch=rand()<.45?w*.84:3.16;
      box(a,facade-.77,z+2.67,porch,1.67,.19,tiles,urban?"metal":"wood");
      for(const s of [-1,1])
        box(a+s*(porch/2-.25),facade-1.32,z,.17,.17,2.67,trim,"wood");
      if(habitat){
        const life=randomAt(947,Math.floor(x*7),Math.floor(y*9));
        const side=life()<.5?1:-1;
        const bench=a+side*step*(bays-1)*.5;
        const rail=urban?"metal":"wood";
        const paint=life()<.5?"#a34025":"#316763";
        // Porches share the building frame. Keep steps and the doorway clear.
        box(a,facade-.26,z+2.29,1.23,.09,.18,"#ffc777","light");
        box(bench,facade-.71,z+.44,1.62,.52,.11,trim,rail);
        box(bench,facade-.48,z+.49,1.62,.09,.44,trim,rail);
        for(const offset of [-.64,.64]) box(bench+offset,facade-.71,z,.12,.43,.44,trim,rail);
        const pots=a-side*step*(bays-1)*.5;
        const petals=life()<.35?"#e8aace":life()<.6?"#ed6c52":"#ffd374";
        box(pots,facade-.59,z,1.62,.6,.46,paint,"brick");
        p.push(["orb",pots-.57,facade-.59,z+.35,.57,.51,.52,"#568234",0,"matte",3,.57],
          ["orb",pots-.59,facade-.59,z+.77,.2,.21,.17,petals,0,"matte",5,.29]);
        if(!urban && floors>1 && life()>.3){
          box(a,facade-.55,z+3.32,w*.67,1.14,.15,trim,"wood");
          box(a,facade-1.04,z+4.27,w*.67,.09,.1,paint,"wood");
          p.push(["box",a-w*.32,facade-1.04,z+3.46,.07,.08,.82,trim,0,"wood",9,w*.08]);
          for(const sign of [-1,1]) box(a+sign*w*.32,facade-.56,z+3.46,.09,1,.81,paint,"wood");
        }else{
          const stripe=urban?.36:.29;
          for(let j=0;j<7;j++) box(pots+(j-3)*stripe,facade-.52,z+2.68,stripe,1.12,.16,
            j%2?paint:"#fff2cd");
        }
      }
    }
    if(urban){
      box(a,b,top,w+.54,d+.54,.32,"#737b81","metal");
      const fins=2+Math.floor(rand()*4);
      p.push(["box",a-w/2+.27,facade-.18,z,.19,.4,height,"#e2ded6",0,"metal",fins,(w-.54)/(fins-1)]);
      return top+.32;
    }
    const pitch=lot?Math.max(.72,Math.min(3.35,(d+1.14)*.5*lot.slope*1.65)) : 1.35+rand()*1.46;
    box(a,b,top,w+.86,d+.89,.23,trim,"wood");
    p.push(["roof",a,b,top+.23,w+1.05,d+1.14,pitch,tiles]);
    if(rand()<.62){
      const cx=a+w*(rand()<.5?-.31:.31),cy=b+d*.19;
      box(cx,cy,top,.72,.72,pitch+.67,"#9c6952","brick");
      box(cx,cy,top+pitch+.67,.9,.9,.15,"#654c45");
    }
    return top+pitch+.23;
  };
  const width=(lot?.offset!==undefined?7.2+7.8*lot.coverage:8+rand()*6)*(lot?.aspect??1);
  const depth=(lot?.offset!==undefined?5.8+5.6*lot.coverage:6.4+rand()*4.2)/(lot?.aspect??1);
  const floors=lot?Math.max(urban?2:1,Math.min(urban?7:3,Math.round(lot.height/3.35))):
    urban?2+Math.floor(rand()*5):1+Math.floor(rand()*2.3);
  const high=wing(0,0,0,width,depth,floors,true);
  if(urban){
    const rise=lot?.step??(rand()<.7?2+Math.floor(rand()*5):0);
    const setback=rise?wing(width*(lot?.offset!==undefined?lot.offset*.11:.08),0,high,width*.73,depth*.76,rise,false):high;
    box(0,0,setback,width*.39,depth*.42,1.61,trim,"metal");
  }else if(lot?.offset!==undefined?Math.abs(lot.offset)>.19:rand()<.65){
    const side=(lot?.offset??(rand()-.5))<0?-1:1;
    wing(side*(width/2+3.15),depth*(rand()-.46),0,6.3,depth*.83,Math.max(1,floors-1),false);
  }
  return p;
}

// Reserve disjoint plots in the common ENU frame. Leave room across tile
// seams, for the walking lane and for full roofs, pendants and island rims.
// Fit the whole assembly before stamping the collision grid, never its parts.
function plot(east:number,north:number){
  return {
    left:(east<0?-48:east>0?15:-15)+.45,
    right:(east>0?48:east<0?-15:15)-.45,
    south:(east===0?(north>0?19:-48):north>0?6:north===-9?-22.5:-48)+.45,
    north:(east===0?(north>0?48:-16):north>0?48:north===-9?6:-22.5)-.45,
  };
}
function settle(t:Tile,base:number,x:number,y:number,bounds:ReturnType<typeof plot>,site?:Site){
  if(t.blocks.length===base)return;
  let left=Infinity,right=-Infinity,south=Infinity,north=-Infinity;
  for(let k=base;k<t.blocks.length;k++){
    const a=t.blocks[k],[w,d]=side(a);
    left=Math.min(left,a.x-w);right=Math.max(right,a.x+w);
    south=Math.min(south,a.y-d);north=Math.max(north,a.y+d);
  }
  const fit=Math.min(1,(bounds.right-bounds.left)/(right-left),(bounds.north-bounds.south)/(north-south));
  const cx=Math.max(t.x+bounds.left+(x-left)*fit,Math.min(x,t.x+bounds.right-(right-x)*fit));
  const cy=Math.max(t.y+bounds.south+(y-south)*fit,Math.min(y,t.y+bounds.north-(north-y)*fit));
  if(site){site.x=cx;site.y=cy;}
  for(let k=base;k<t.blocks.length;k++){
    const a=t.blocks[k];
    a.x=cx+(a.x-x)*fit;a.y=cy+(a.y-y)*fit;
    a.w*=fit;a.d*=fit;
    if(a.site)a.site={x:cx,y:cy};
    mark(t,a);
  }
}

function place(t:Tile,m:Motif,index:number,x:number,y:number,scale:number,turn:number,phase:number,landmark:boolean,vary:boolean,habitat=false,lot?:Parcel,bounds?:ReturnType<typeof plot>,learned=false){
  const base=t.blocks.length;
  const build=!landmark && m.family && !m.asset;
  if(build && m.family!=="grove") {
    const lane=.12*Math.sin(x/147+y/95);
    turn=Math.round(turn/(Math.PI/2))*Math.PI/2+lane;
  }
  const layout=m.family==="grove"?grove:residence;
  const parts=assemble(build?{...m,parts:layout(m,x,y,phase,habitat,lot,learned)}:m,index,!!bounds && !build);
  // Vary the proportions of a whole residence, including its window bays,
  // instead of moving windows independently of their supports.
  if(!build && !landmark && !m.asset && vary && parts.some(b=>b.form==="roof") && parts.every(b=>!b.yaw)) {
    const width=.93+.21*Math.sin(phase);
    const height=.97+.14*Math.cos(phase);
    for(const b of parts){
      b.x*=width;b.w*=width;
      b.z*=height;b.h*=height;
      if(b.finish==="glass") b.color=blend(b.color,phase>3?"#102e46":"#3b5142",.35);
    }
  }
  if(!landmark && t.blocks.length+parts.length+(m.island?21+(m.cascade?6:0):0)>512) return;
  if(!m.lift && !m.float && !m.island && !m.inverted && (m.family==="village" || m.family==="city")){
    const door=parts.find(b=>b.finish==="wood" && b.z===0 && b.w>1 && b.h>b.w);
    if(door) door.door=m.family;
  }
  let l=Infinity,r=-Infinity,b=Infinity,f=-Infinity,z=Infinity,top=-Infinity;
  for(const a of parts) {
    a.yaw+=turn;
    const [w,d]=side(a),east=a.x*Math.cos(turn)-a.y*Math.sin(turn);
    a.y=a.x*Math.sin(turn)+a.y*Math.cos(turn);a.x=east;
    l=Math.min(l,east-w);r=Math.max(r,east+w);
    b=Math.min(b,a.y-d);f=Math.max(f,a.y+d);
    z=Math.min(z,a.z);top=Math.max(top,a.z+a.h);
  }
  const wave=m.float??0;
  const variation=m.island && !landmark?8+10*Math.sin(phase*5)+7*Math.cos(x*.042-y*.016):0;
  const lift=Math.max((m.lift??0)+variation,wave+(m.inverted?5:m.island?14:0));
  if(m.island && m.inverted && landmark) scale=Math.min(scale,16/(top-z));
  scale=Math.min(scale,24/(r-l),24/(f-b),(roof-lift-wave-(m.island && m.inverted?4:0))/(top-z));
  const deck=parts[0];
  const bridge=!lift && !m.asset && deck.form==="box" && deck.w===26 && deck.d===5 &&
    deck.h===.62 && /^(步行桥|Footbridge)$/.test(m.name);
  if(bridge) deck.crossing=true;
  for(const a of parts) {
    a.x=x+(a.x-(l+r)/2)*scale;a.y=y+(a.y-(b+f)/2)*scale;
    a.z=lift+(m.inverted?top-a.z-a.h:a.z-z)*scale;
    if(m.inverted) a.inverted=true;
    a.w*=scale;a.d*=scale;a.h*=scale;
    if(!build && !landmark && !m.asset && a.form==="roof")
      a.color=blend(a.color,phase>3?"#913f2a":"#225b53",.18+.45*Math.abs(Math.sin(phase)));
    if(!landmark && a.finish==="wood")
      a.color=blend(a.color,phase>3?"#4d2f20":"#965837",.33);
    if(m.family==="city" && a.finish==="glass" && m.parts[0][0]==="drum")a.leaded=true;
    if(a.finish==="water" && a.h>2*Math.max(a.w,a.d) && m.cascade) a.flow=m.cascade;
    a.wave=wave;a.phase=phase;
    if(landmark) a.site={x,y};
    t.blocks.push(a);if(!bounds)mark(t,a);
  }
  // Grow the support from the envelope after fitting the building. The rim
  // moves with its payload and occupies the same swept volume in every LOD.
  if(m.island){
    const deck=lift+(m.inverted?(top-z)*scale:0);
    const radius=Math.min(11.5,Math.max(4.7,Math.max(r-l,f-b)*scale*(.61+.09*Math.cos(phase))));
    const stone=(form:Form,e:number,n:number,base:number,width:number,h:number,color:string,finish:Finish)=>{
      const item:Block={form,x:x+e,y:y+n,z:deck+base,w:width,d:width,h,color,finish,
        yaw:0,wave,phase,group:index};
      if(form==="gem" && finish==="matte"){item.crag=true;item.inverted=!m.inverted;}
      t.blocks.push(item);if(!bounds)mark(t,item);
    };
    const seam=m.inverted?0:-.82;
    const moss=blend("#4ac5bd","#ffa5cf",.48+.45*Math.sin(phase*4));
    stone("drum",0,0,seam,radius*1.86,.64,"#67577d","matte");
    stone("drum",0,0,seam+.64,radius*1.87,.18,moss,"matte");
    if(m.cascade && !m.inverted && (landmark || Math.cos(phase*13)<.05)){
      const arc=landmark?-Math.PI/2:phase;
      // Share the island's actual heave and phase, including in the sweep
      // used by the range sensor. No water above the deck or below the floor.
      t.blocks.push({form:"orb",x:x+radius*.9*Math.cos(arc),y:y+radius*.9*Math.sin(arc),z:0,
        w:3,d:5.4,h:.18,yaw:arc,wave:0,phase,group:index,finish:"water",color:"#52c8d2"});
      for(let j=-2;j<=2;j++){
        const angle=arc+j*.87/radius;
        const drop=deck;
        const item:Block={form:"drum",x:x+radius*.933*Math.cos(angle),y:y+radius*.933*Math.sin(angle),
          z:deck-drop,w:.66,d:1.02,h:drop,yaw:angle,wave,phase,group:index,
          finish:"water",flow:m.cascade,color:blend("#52addc","#b0fff7",.5+.46*Math.sin(j+phase))};
        t.blocks.push(item);if(!bounds)mark(t,item);
      }
    }
    const core=m.inverted?3.2:4+radius*.43;
    stone("gem",0,0,m.inverted?0:-core,radius*2,core,"#72558f","matte");
    for(let i=0;i<9;i++){
      const a=i*2.39996+phase,reach=(.43+.41*Math.abs(Math.cos(phase+i*3.53)))*radius;
      const e=Math.cos(a)*reach,n=Math.sin(a)*reach;
      const h=(1.7+.48*(radius-reach))*(1+.24*Math.cos(phase+i*8));
      const base=m.inverted?.45:-h;
      stone("gem",e,n,base,Math.min(2*(11.8-reach),radius*.85),m.inverted?2.4:h,
        blend("#534486","#ec9db5",.32+.26*Math.sin(a*6)),"matte");
      if(!m.inverted && i%2===0)
        stone("gem",e,n,base-.83,.23+.3*Math.abs(Math.sin(a)),2,"#81f7ff","light");
      else if(!m.inverted && m.family==="grove")
        stone("orb",e,n,-.39,1.3,1.1,moss,"leaf");
    }
  }
  t.sites.push({x,y,z:Math.max(.5,lift+(top-z)*scale*.54),name:m.name,
    ...((m.asset && m.facing!==undefined) || (m.asset || m.spaced) && top-z<.55*Math.max(r-l,f-b)
      ?{overview:true}:{}),
    ...(m.asset && landmark && !m.inverted && m.facing!==undefined?{facing:m.facing}:{}),
    ...(bridge && landmark?{facing:Math.PI-.35}:{}),
    distance:Math.max(10,Math.max(r-l,f-b)*scale*.64+7)});
  if(bounds)settle(t,base,x,y,bounds,t.sites.at(-1));
}

const slots=[[0,31],[-30,21],[30,21],[-30,-9],[30,-9],[0,-31],[-30,-36],[30,-36]];
// One proposal per sector. Compete by distance across sector boundaries,
// without relying on which neighbour was visited or rendered first.
function landmark(a:Atlas,i:number,j:number){
  const pick=(x:number,y:number)=>{
    const rank=seedFor(a.seed^0x68bc21eb,x,y);
    const slot=[1,2,3,4,6,7][rank%6];
    return {slot,rank,x:x*span+slots[slot][0],y:y*span+slots[slot][1]};
  };
  const p=pick(i,j),gap=160-20*a.density;
  // The launch tile reserves all eight user-selected anchors.
  if(Math.hypot(p.x,p.y)<gap+48) return;
  for(let y=j-2;y<=j+2;y++) for(let x=i-2;x<=i+2;x++){
    if((x===i && y===j) || (!x && !y)) continue;
    const q=pick(x,y);
    if(q.rank<p.rank || (q.rank===p.rank && (x<i || (x===i && y<j)))) continue;
    if(Math.hypot(p.x-q.x,p.y-q.y)<gap+7) return;
  }
  return p.slot;
}

// A crossing occupies the corridor between the first and second
// northern tiles. Atmosphere follows the observer, collision never does.
export function passage(d:Design,y:number) {
  const n=d.next;
  if(!n || y<=span) return d;
  if(y>=span*2) return n;
  const t=y/span-1,w=t*t*(3-2*t);
  const mix=(a:number,b:number)=>a+(b-a)*w;
  return {...d,sky:blend(d.sky,n.sky,w),horizon:blend(d.horizon,n.horizon,w),
    ground:blend(d.ground,n.ground,w),foliage:blend(d.foliage??"#53894d",n.foliage??"#53894d",w),
    snowpack:mix(d.snowpack??0,n.snowpack??0),street:mix(d.street??0,n.street??0),water:mix(d.water,n.water),ink:mix(d.ink,n.ink),cover:mix(d.cover,n.cover),
    haze:mix(d.haze,n.haze),gloss:mix(d.gloss,n.gloss)};
}

// Atmospheric and land-cover changes use the same distance. Both underlying
// surveys keep their original seed, including southbound return trips.
export function localCover(world:Atlas,x:number,y:number) {
  const {design:d,seed}=world,n=d.next;
  const read=(zone:Design,key:number)=>zone.region?
    landUse(key,zone.region,x,y,zone.earth?.[0],landContext(zone)):undefined;
  if(!n || y<=span)return read(d,seed);
  if(!d.ecotone || !n.ecotone)return y<1.5*span?read(d,seed):read(n,seedFor(seed,0,2));
  const arrival=read(n,seedFor(seed,0,2));
  if(y>=2*span || !arrival)return arrival;
  const start=read(d,seed);
  if(!start)return arrival;
  const t=y/span-1,w=t*t*(3-2*t);
  for(const key of Object.keys(start) as (keyof typeof start)[]){
    start[key]+=(arrival[key]-start[key])*w;
  }
  return start;
}

function growth(d:Design,ground:Surface,p:number,q:number,x:number,y:number){
  const suitability=sampleGrid(ground.canopy,p,q);
  const roots=rootSite(ground,p,q,!!d.coast);
  const veto=d.cover<=.02?"cover":Math.hypot(x,y)<9 || (Math.abs(x)<3 && Math.abs(y)<24)?"launch":
    roots.veto ?? (suitability<=.10?"habitat":undefined);
  const chance=veto?0:Math.min(1,(suitability-.10)*1.65*(1-roots.grade**2*1.4));
  return {veto,chance,suitability,grade:roots.grade} as const;
}

// Inspect only on request, off the frame path. A site's prior is distinct
// from a placement decision: the local terrain and reserved airspace win.
export function habitatAt(world:Atlas,x:number,y:number){
  if(!world.design.ecotone || !world.design.region)return;
  const prior=localCover(world,x,y);
  if(!prior)return;
  const area=tile(world,sector(x),sector(y));
  const p=x-area.x+span/2,q=y-area.y+span/2;
  const site=area.terrain?growth(world.design,area.terrain,p,q,x,y):undefined;
  return {prior,site};
}

function create(a:Atlas,i:number,j:number):Tile {
  const world=a;
  const crossing=j>=2 && a.design.next;
  if(crossing) a={...a,design:crossing,seed:seedFor(a.seed,0,2)};
  const x=i*span,y=j*span,rng=randomAt(a.seed,i,j);
  const t:Tile={x,y,blocks:[],sites:[],cells:new Float32Array(span*span),bands:new Map()};
  const {motifs,cover,relief,accent}=a.design;
  const common=motifs.map((m,k)=>m.rare || (m.spaced && !m.neighbours)?-1:k).filter(k=>k>=0);
  // Existing saves omit spaced and retain their exact geometry and RNG order.
  const spaced=motifs.map((m,k)=>!m.rare && m.spaced?k:-1).filter(k=>k>=0);
  const featured=spaced.length && (i || j)?landmark(a,i,j):undefined;
  const centre=!i && j===(crossing?2:0);
  const anchors=new Map<number,number>();
  if(centre) {
    const free=new Set(slots.keys());
    for(const [k,m] of motifs.entries()){
      const slot=m.anchor!==undefined && free.has(m.anchor)?m.anchor:free.values().next().value!;
      anchors.set(slot,k);free.delete(slot);
    }
  }
  const district=seedFor(a.seed,Math.floor(i/3),Math.floor(j/3));
  const broad=a.design.broadleaf;
  const trees=a.design.trees;
  // Draw a small number of meshes for each stand. The same sample sets the
  // crown, forks and occupied volume. No mutable RNG state crosses a tile.
  const stand=trees?.map(tree=>{
    const strain=seedFor(a.seed,i,j);
    return {tree,strain,...anatomy(tree,strain)};
  });
  const variety=(east:number,north:number)=>stand?.[seedFor(a.seed,Math.floor(east/16),Math.floor(north/16))%stand.length];
  let cluster=false;
  const add=(form:Form,x:number,y:number,z:number,w:number,d:number,h:number,color:string,finish:Finish,sapling=false,botany?:ReturnType<typeof variety>)=>{
    const fork=(botany?!conifer(botany.tree):broad) && form==="drum" && finish==="wood" && (z>0 || !!(a.design.earth && a.design.landform));
    const item={form,x,y,z,w,d,h,yaw:0,...(botany?{tree:botany.tree,strain:botany.strain}:{}),...(sapling?{sapling}:{}),...(fork?{fork}:{}),color,finish,wave:0,phase:0,group:-1};
    t.blocks.push(item);if(!cluster)mark(t,item);
  };
  if(a.design.landform && (a.design.wilderness || i || j)){
    const ground=surface(a.seed,a.design,x,y);
    t.terrain=ground;
    t.ground=envelope(ground.height);
    t.cells.set(t.ground);
    // Cluster trees on fertile benches below the local tree line. Both the
    // optical trunk and the navigation obstacle start at the same surface.
    if(cover>.02 && (!a.design.dry || (a.design.earth && a.design.water>0))){
      const group=a.design.region?motifs.findIndex(m=>m.family==="grove"):-1;
      const forest=canopyPotential(a.design.earth,cover);
      const budget=1650+Math.round(1300*forest);
      const crowns:{u:number;v:number;r:number}[]=[];
      // Rejection sampling avoids rows even on flat ground. Test the entire
      // crown against its neighbours and the region boundary before placing.
      for(let attempt=0;attempt<budget && crowns.length<256;attempt++){
        const p=rng()*span,q=rng()*span;
        if(p<1 || q<1 || p>span-1 || q>span-1)continue;
        const ex=x+p-48,ny=y+q-48;
        if(Math.hypot(ex,ny)<9 || (Math.abs(ex)<3 && Math.abs(ny)<24))continue;
        // Leave a small clearing for a requested herd. Do not flatten
        // the terrain, reroute water or manufacture a path through rock.
        if(a.design.herd && Math.hypot(Math.abs(ex)-6.9,ny-11.7)<12.2)continue;
        // Keep a second grazing patch on each bank when a herd needs to
        // share a wooded riverside. Leave the water and terrain untouched.
        if(a.design.roam && a.design.water && (a.design.herd?.length??0)>1 &&
           Math.hypot(Math.abs(ex)-18,ny-17)<9.6)continue;
        const z=sampleGrid(ground.height,p,q);
        const roots=a.design.ecotone?growth(a.design,ground,p,q,ex,ny):undefined;
        const g=roots?.suitability??sampleGrid(ground.canopy,p,q);
        const slope=roots?.grade??Math.hypot(sampleGrid(ground.height,p+1,q)-z,sampleGrid(ground.height,p,q+1)-z);
        const water=Math.abs(sampleGrid(ground.channel,p,q));
        if(roots){
          if(roots.veto || rng()>=roots.chance)continue;
        }else if((a.design.coast && sampleGrid(ground.channel,p,q)<6) || water<2.5 || slope>.85 ||
          rng()>(g-.10)*1.65*(1-slope*slope*1.4))continue;
        let h=(2.2+8.4*rng())*(.52+.98*g)*(1-.41*slope);
        const kind=variety(ex,ny),evergreen=kind?conifer(kind.tree):!broad;
        let w=Math.min(5.5,h*(evergreen?.57:.77)),trunk=evergreen?.105:.39;
        // Establish the upper canopy before filling the remaining gaps
        // with understory. Keep the shared geometry/obstacle budget fixed.
        if(forest>0){
          const vigour=forest*Math.min(1,g*2.3)*(1-.7*slope);
          const storey=attempt/budget;
          const stature=storey<.038?1.24:storey<.53?1:storey<.82?.56:.33;
          const breadth=(8.2+3.4*rng())*stature;
          w+=(breadth-w)*vigour;
          h+=((14+7*rng()+3*g)*stature-h)*vigour;
          if(!evergreen)trunk+=vigour*.12;
          // In a crowded stand, restrict lateral growth to the available
          // light gap. Avoid both interpenetration and unnaturally thin trees.
          if(kind)w=Math.min(w,w*.22+h*kind.width*.78);
          const minimum=w*(1-.34*vigour);
          let room=Math.min(p,q,span-p,span-q,water-1.4)-.081;
          for(const c of crowns){
            const squared=(c.u-p)**2+(c.v-q)**2;
            if(squared<(w/2+c.r+.081)**2)room=Math.min(room,Math.sqrt(squared)-c.r-.081);
            if(room<minimum*.5)break;
          }
          if(room<minimum*.5)continue;
          w=Math.min(w,room*2);
        }
        if(kind){
          if(!forest)w=Math.min(w,w*.22+h*kind.width*.78);
          trunk=kind.stem;
        }
        const radius=w/2+.08;
        // Reserve the entire crown, including the shoulders of the launch
        // corridor. A clear trunk centre alone can leave the return blocked.
        if(a.design.earth && (Math.hypot(ex,ny)<9+radius ||
          Math.hypot(Math.max(0,Math.abs(ex)-3),Math.max(0,Math.abs(ny)-24))<radius))continue;
        if(a.design.crops && sampleGrid(ground.fields,p,q)>.46)continue;
        if(!forest && (Math.min(p,q,span-p,span-q,water-1.4)<radius ||
          crowns.some(c=>(c.u-p)**2+(c.v-q)**2<(radius+c.r)**2)))continue;
        crowns.push({u:p,v:q,r:radius});
        const shade=blend("#092e2b",!evergreen?"#88a546":"#49753a",rng()*.76+.19*g);
        const low=Math.max(0,z-.32);
        // A fork's mesh includes lateral branches. Its stem spans 16%
        // of this diameter. Carry the upper limbs into the crown at either LOD.
        const branched=!evergreen && a.design.earth;
        const stem=w*(branched?.36:.09);
        add("drum",ex,ny,low,stem,stem,z-low+h*(kind?trunk+(1-trunk)*.48:branched?.74:.55),kind?.tree==="birch"?"#c7c5b6":"#503825","wood",false,kind);
        add(evergreen?"cone":"orb",ex,ny,z+h*trunk,w,w,h*(1-trunk),shade,"leaf",true,kind);
        if(group>=0){
          // Stand membership follows world coordinates, not tile-local
          // insertion order. A repaint applies to foliage, not the bark.
          const phase=seedFor(a.seed,Math.floor(ex/23),Math.floor(ny/23))*Math.PI/2147483648;
          const leaf=t.blocks[t.blocks.length-1];
          leaf.phase=phase;
          leaf.group=group;
        }
      }
    }
    return t;
  }
  for(const [k,[east,north]] of slots.entries()) {
    const hero=anchors.has(k);
    const bounds=a.design.promenade?plot(east,north):undefined;
    // Smooth, correlated districts span the seams. A motif's reach describes
    // where along this gradient it thrives. Never use flight order as entropy.
    const siteX=x+east+(hero?0:rng()*5-2.5);
    const siteY=y+north+(hero||north===-36?0:rng()*2-1);
    const use=localCover(world,siteX,siteY);
    const gradient=.5+.27*Math.sin(siteX/147+a.seed%991)+.23*Math.cos(siteY/116+siteX/218);
    const belt=use ? .6*gradient+.4*use.built:gradient;
    // Sample continuous neighbourhoods in world coordinates. Feature order
    // matches district() in guidance.py. Never re-roll a saved legacy tile.
    const wet=a.design.water*(.55+.45*Math.cos(siteY/73+a.seed%91));
    const grade=relief*(.5+.5*Math.sin(siteX/68+siteY/52));
    const road=(a.design.street??.35)*(.6+.4*Math.cos(siteX/32));
    let n=anchors.get(k),score=-Infinity;
    if(!hero) for(const id of k===featured?spaced:common) {
      const bias=motifs[id].reach??(id+.5)/motifs.length;
      const family=motifs[id].neighbours??motifs[id].family;
      // Layout decisions affect collisions. Existing recipes retain the exact
      // weights with which they were created, including the second district.
      const preference=a.design.districts?(a.design.spatial?planning.layout:planning.saved).predict([belt,bias,wet,grade,road,cover,
        Number(family==="grove"),Number(family==="city")])[0]:-Math.abs(bias-belt);
      // Re-rank ordinary infill. Never replace a requested landmark or a
      // spaced asset. Empty space is an option, particularly along a river.
      const fit=!use || k===featured?0:family==="grove"?use.trees-.5*use.built:
        family==="city" || family==="village"?use.built-.5*use.trees-.6*use.water:0;
      const weight=rng()*.68+preference+.51*fit;
      if(weight>score){score=weight;n=id;}
    }
    const family=n===undefined?undefined:motifs[n].neighbours??motifs[n].family;
    const lot=a.design.parcels && !hero && !centre && (family==="city" || family==="village")?
      parcel(a.seed,siteX,siteY,family==="city",a.design.infill,a.design.learned,a.design.detail):undefined;
    const onWater=use && !hero && k!==featured && a.design.water>0 &&
      Math.abs(Math.sin(siteX*.014-Math.sin(siteY*.025-(a.seed%8191)/115)*.38-.13*Math.sin(siteY*.06)))<a.design.water*.93;
    const support=use && family==="grove" ? .39+1.32*use.trees+.23*use.open:
      use && lot ? .5+1.52*use.built+.31*use.crop:1;
    const density=(lot ? .068+.065*belt+.31*lot.coverage : .085+.14*belt)*support;
    if(n!==undefined && (hero || k===featured || (!onWater && !centre && rng()<density*a.density && (east!==0 || rng()<.3)))) {
      // Far districts grow related smaller structures, never another copy
      // of a unique landmark. Local changes do not advance another tile's RNG.
      // A generated inn remains a landmark. Ordinary parcels still produce
      // homes, paths and gardens, independently of the local model service.
      const source=motifs[n];
      const motif=source.neighbours && !hero && k!==featured ?
        {...source,asset:undefined,family:source.neighbours} : source;
      const profile=a.design.skyline;
      const band=Math.min(7,Math.max(0,Math.floor((siteX-x+48)/12)));
      const scale=hero?1:.46+belt*.42+rng()*.43;
      const silhouette=profile ? Math.min(1.3,scale*(.68+.57*profile[band])) : scale;
      place(t,motif,n,siteX,siteY,silhouette,hero?0:rng()*Math.PI*2,rng()*6.28,hero,a.design.slope!==undefined,a.design.habitat,lot,bounds,a.design.learned);
    } else if(!onWater && !centre && !common.length && !spaced.length && east && rng()<.16*a.density) {
      // A world made entirely of unique monuments still has a hinterland.
      // Carry a material and a silhouette outwards without cloning the subject.
      const m=motifs[district%motifs.length],p=m.parts[k%m.parts.length];
      const start=t.blocks.length;
      cluster=!!bounds;
      const count=3+Math.floor(rng()*6),angle=rng()*Math.PI*2;
      for(let k=0;k<count;k++) {
        const phi=angle+k*2.4,rad=2+Math.sqrt(k)*1.9;
        const h=(2+9*belt)*(1-k/(count+1));
        add(p[0]==="hoop"?"drum":p[0],siteX+Math.sin(phi)*rad,siteY+Math.cos(phi)*rad,
          0,2.6,2.6,h,blend(p[7],a.design.ground,.28),p[9]??"matte");
      }
      t.sites.push({x:siteX,y:siteY,z:1+4*belt,name:a.design.title,distance:16});
      if(bounds)settle(t,start,siteX,siteY,bounds,t.sites.at(-1));
      cluster=false;
    } else if(!onWater && !(use && a.design.landform) && relief>.04 && rng()<relief*(a.design.slope && cover>.25?.7:1) && east) {
      const start=t.blocks.length;
      cluster=!!bounds;
      const base=relief*(3+rng()*16+15*belt);
      const width=16+rng()*6,depth=13+rng()*6;
      // Only new drafts have an explicit slope. Existing addresses retain
      // their exact cell heights and PRNG sequence, including satellite hills.
      const slope=a.design.slope,h=slope?Math.min(base,Math.min(width,depth)*slope):base;
      // A long shoulder with overlapping spurs, instead of one conical
      // mound and five identical rocks. Keep the same parcel and RNG stream
      // on revisits. Old addresses retain their measured clearances.
      if(a.design.watershed && !a.design.landform){
        const geo=randomAt(a.seed^0x197a,Math.floor(siteX),Math.floor(siteY));
        const ridgeX=geo()<.52;
        const radiusX=Math.min(47.85-Math.abs(siteX-x),Math.abs(siteX-x)-9,14);
        const radiusY=Math.min(47.85-Math.abs(siteY-y),north===-36?11:13);
        const shoulder=geo()*1.6-1.14;
        const rock=blend(a.design.ground,a.design.horizon,.25);
        const peak=Math.min(h,Math.min(radiusX,radiusY)*(slope??.8)*1.8);
        for(let part=0;part<6;part++){
          const u=[0,-.47,.41,-.71,.68,.12][part];
          const v=part===0?0:.2*Math.sin(u*4+shoulder)+.3*(geo()-.5);
          const dx=ridgeX?u:v,dy=ridgeX?v:u;
          const r=part===0?.86:part<3?.57:.38;
          const wide=2*radiusX*Math.min(1-Math.abs(dx),r*(ridgeX?1:.72));
          const deep=2*radiusY*Math.min(1-Math.abs(dy),r*(ridgeX?.72:1));
          const rise=part===0?peak:peak*(.77-.54*Math.abs(u))*(.72+.49*geo());
          add("gem",siteX+dx*radiusX,siteY+dy*radiusY,0,wide,deep,
            Math.min(rise,Math.min(wide,deep)*(slope??.8)),rock,"matte");
        }
        if(bounds)settle(t,start,siteX,siteY,bounds);
        cluster=false;
        for(let n=0;n<15;n++) rng();
        continue;
      }
      add("gem",siteX,siteY,0,width,depth,h,blend(a.design.ground,a.design.horizon,.25),"matte");
      for(let k=0;k<5;k++) {
        const ex=siteX+rng()*12-6,ny=siteY+rng()*12-6;
        const peak=h*(.25+rng()*.4);
        add("gem",ex,ny,0,7,7,slope?Math.min(peak,7*slope):peak,a.design.ground,"matte");
      }
      if(bounds)settle(t,start,siteX,siteY,bounds);
      cluster=false;
    } else {
      // Patches instead of a uniform forest. Reserve a continuous flight
      // corridor through the centre, plus the pedestrian lane near launch.
      const trees=cover*(6+5*a.density)*rng()*(1.35-.7*belt)*(use ? .32+1.28*use.trees+.31*use.open:1);
      for(let u=0;u<Math.floor(trees) && t.blocks.length<=(broad?507:508);u++){
        const ex=siteX+rng()*18-9,ny=siteY+rng()*18-9;
        if(Math.abs(ex-x)<6) continue;
        if(use && a.design.water && Math.abs(Math.sin(ex*.014-Math.sin(ny*.025-(a.seed%8191)/115)*.38-.13*Math.sin(ny*.06)))<a.design.water*.93+.058)continue;
        const h=3+rng()*7;
        if(t.cells[Math.floor(ny-y+48)*span+Math.floor(ex-x+48)]>0) continue;
        if(bounds){
          // Check crown radius, branch offset and sway, not only trunk centre.
          const radius=broad?2.8:2.55;
          if(ex-x-radius<bounds.left || ex-x+radius>bounds.right ||
             ny-y-radius<bounds.south || ny-y+radius>bounds.north)continue;
          if(t.blocks.some(block=>block.z===0 && block.finish==="wood" &&
             Math.hypot(block.x-ex,block.y-ny)<3.5))continue;
        }
        add("drum",ex,ny,0,.38,.38,h*(broad?.23:.64),"#684b44","wood");
        if(broad) add("drum",ex,ny,h*.22,2.5,2.5,h*.42,"#684b44","wood");
        const color=blend(a.design.ground,accent,rng()*.46);
        const variety=a.design.slope!==undefined;
        const species=seedFor(a.seed,Math.floor(ex*.39),Math.floor(ny*.39));
        const pine=!broad && (variety ? species%5<(district%2?4:2) : district%2);
        const spread=variety ? Math.min(1.04,(pine?.67:.79)+(species%17)*.017) : 1;
        for(let p=0;p<3;p++){
          const angle=p*2.4+(variety?species%31:0);
          const width=(3.4-p*.39)*spread*(broad?1.17:1);
          const offset=variety && pine?.39:.65;
          add(pine?"cone":"orb",ex+offset*Math.sin(angle),ny+offset*Math.cos(angle),
            h*(broad?.35+p*.079:.33+p*.11),width,width,h*(broad?.37:variety && pine?.62:.53),color,"leaf");
        }
      }
    }
  }
  // A second, independent seed scatters younger stands around clearings.
  // Respect the original flight lane, banks, houses and existing crowns.
  // Only new forest drafts opt in, preserving legacy collision fields.
  if(cover>.25 && (a.design.habitat || motifs.some(m=>m.family==="grove"))){
    const wild=randomAt(a.seed^0x41c6ce57,i,j);
    const phase=(a.seed%8191)/115;
    const patches=a.design.habitat?Math.floor(24*cover+31*cover**2+(a.design.watershed?32*cover:0)):Math.floor(17*cover);
    for(let patch=0;patch<patches;patch++){
      const cx=x+wild()*88-44,cy=y+wild()*88-44;
      const pine=wild()<.44+.26*Math.sin((cx+cy)*.033) && !broad;
      const rich=.5+.24*Math.sin(cx*.069+phase)+.26*Math.cos(cy*.084);
      const base=3+6*wild();
      for(let n=0;n<3+6*rich && t.blocks.length<=509;n++){
        const t0=n*2.4+wild(),radius=2.4*Math.sqrt(n)+wild()*3;
        const east=cx+radius*Math.cos(t0),north=cy+radius*Math.sin(t0);
        if(Math.abs(east-x)<9 || Math.abs(east-x)>44 || Math.abs(north-y)>44) continue;
        const channel=Math.abs(Math.sin(east*.014-Math.sin(north*.025-phase)*.38-.13*Math.sin(north*.06)));
        if(a.design.water && channel<a.design.water*.93+.058) continue;
        const riparian=a.design.habitat && a.design.water && channel<a.design.water+.13;
        const bush=wild()<(riparian?.46:.27);
        const w=bush?1.6+wild()*1.8:2.5+wild()*2.6;
        const r=Math.ceil(w*.5),u=Math.floor(east-x+48),v=Math.floor(north-y+48);
        let clear=true;
        for(let row=v-r;row<=v+r && clear;row++)
          for(let col=u-r;col<=u+r;col++) if(t.cells[row*span+col]){clear=false;break;}
        if(!clear) continue;
        const growth=bush?w*.68:base*(.65+wild()*.74)*(a.design.habitat?1.12+.22*rich:1);
        const height=broad?Math.min(growth,w*1.45):a.design.promenade?Math.min(growth,w*(pine?2.12:1.55)):growth;
        const kind=bush?undefined:variety(east,north);
        const cone=kind?conifer(kind.tree):pine;
        const width=kind?Math.min(w,.22*w+.78*height*kind.width):w;
        const trunk=bush?0:height*(kind?.stem??(pine?.21:.35));
        const shade=blend("#184b3c","#b4bc45",.18+.56*wild());
        if(!bush) add("drum",east,north,0,width*.087,width*.087,trunk+height*.24,kind?.tree==="birch"?"#c7c5b6":"#634334","wood");
        add(cone && !bush?"cone":"orb",east,north,trunk,width,width,height-trunk,shade,"leaf",true,kind);
      }
    }
  }
  if(crossing) for(const b of t.blocks) if(b.group>=0) b.group+=8;
  if(centre) t.sites.sort((a,b)=>motifs.findIndex(m=>m.name===a.name)-motifs.findIndex(m=>m.name===b.name));
  return t;
}

export function blend(a:string,b:string,k:number) {
  return "#"+[1,3,5].map(i=>Math.round(parseInt(a.slice(i,i+2),16)*(1-k)+
    parseInt(b.slice(i,i+2),16)*k).toString(16).padStart(2,"0")).join("");
}
export function tile(a:Atlas,x:number,y:number) {
  let list=cache.get(a);
  if(!list) {list=new Map();cache.set(a,list);}
  const id=key(x,y);
  let t=list.get(id);
  if(!t) {
    t=create(a,x,y);
    if(list.size>=64) list.delete(list.keys().next().value!);
    list.set(id,t);
  }
  return t;
}
export function resident(a:Atlas) {return cache.get(a)?.size??0;}

// A column can hold several disjoint vertical bands. The global route planner
// uses the upper envelope. Rays and local driving can pass below a suspended part.
export function elevation(a:Atlas,x:number,y:number,r:number,z=Infinity,above=false) {
  if(!Number.isFinite(x+y+r)||r<0||r>span || Math.max(Math.abs(x),Math.abs(y))+r>=limit) return Infinity;
  const left=Math.floor(x-r),right=Math.floor(x+r),bottom=Math.floor(y-r),top=Math.floor(y+r);
  let high=above?Infinity:0;
  for(let cy=sector(bottom);cy<=sector(top);cy++) for(let cx=sector(left);cx<=sector(right);cx++){
    const t=tile(a,cx,cy),ox=t.x-span/2,oy=t.y-span/2;
    for(let j=Math.max(bottom-oy,0);j<=Math.min(top-oy,span-1);j++)
      for(let i=Math.max(left-ox,0);i<=Math.min(right-ox,span-1);i++){
        const k=j*span+i;
        if(z===Infinity || !t.cells[k]) {
          if(!above) high=Math.max(high,t.cells[k]);
          continue;
        }
        if(t.ground && !above)high=Math.max(high,t.ground[k]);
        for(const band of t.bands.get(k)??[]){
          if(above && band.base>z) high=Math.min(high,band.base);
          if(!above && band.base<=z) high=Math.max(high,band.top);
        }
      }
  }
  return high;
}
// The launch catalogue remains stable for saves, tours and model indices.
// Nearby suggestions instead query the same cells that the pilot can reach.
export function nearby(a:Atlas,x:number,y:number) {
  const i=sector(x),j=sector(y),sites:Site[]=[];
  for(let dy=-1;dy<=1;dy++) for(let dx=-1;dx<=1;dx++)
    for(const site of tile(a,i+dx,j+dy).sites) {
      if(Math.max(Math.abs(site.x),Math.abs(site.y))+site.distance<limit &&
          Math.hypot(site.x-x,site.y-y)<130) sites.push(site);
    }
  return sites;
}
export function windowGrid(a:Atlas,x:number,y:number) {
  const w=span*3,cells=new Float32Array(w*w);
  const i=sector(x),j=sector(y);
  for(let dy=-1;dy<=1;dy++) for(let dx=-1;dx<=1;dx++){
    const local=tile(a,i+dx,j+dy);
    for(let row=0;row<span;row++)
      cells.set(local.cells.subarray(row*span,(row+1)*span),((dy+1)*span+row)*w+(dx+1)*span);
  }
  return {x:i*span-w/2,y:j*span-w/2,w,h:w,cells};
}
