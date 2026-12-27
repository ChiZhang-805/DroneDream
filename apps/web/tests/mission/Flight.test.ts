import { describe, expect, it, vi } from "vitest";
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {network,codebook,dense} from "../../src/features/flight/models/infer";
import {Bundled,Habitat} from "../../src/features/flight/Resources";
import {FlightDetails} from "../../src/features/flight/Panels";
import { Clock, defaults, Pilot, queueKey, equipment, interpolate, type World } from "../../src/features/flight/control/pilot";
import {skeleton,quadruped} from "../../src/features/flight/view/herd";
import { moving, pasture, dist, flat, point, height, path, visible, raster, opening, laneHeading, occluded, framing, nearPlace, surface, runner, sidestep } from "../../src/features/flight/world/space";
import type { Lens } from "../../src/features/flight/view/camera";
import { bind, bindPad, mapped, standard, stickValue, inputs, pilotAxes, deflection } from "../../src/features/flight/control/controls";
import { photoSubject, changes, palette, sample, photoLabel, record, occupied } from "../../src/features/flight/library";
import { compose, keyframe, Quality, reel, score, cuts } from "../../src/features/flight/view/replay";
import { challengeReason, draft, planLocally, drawRoute, itinerary, phrasing, readTrip, request, shareTrip, type Itinerary } from "../../src/features/flight/control/missions";
import { survey, preference, train, course, demonstrations } from "../../src/features/flight/control/academy";

import {address, canvasIntent, describeScene, localSubject, outline, climate, imagine, recipe, shirt, suggest} from "../../src/features/flight/world/mind";
import {appearance, visualMatch, identify, imageDepth, fabricColor, recognize, proximity, retina} from "../../src/features/flight/view/vision";
import {build} from "../../src/features/flight/world/dream";
import {mapLabels} from "../../src/features/flight/world/load";
import {parcel, passage, design, elevation, habitatAt, limit, localCover, resident, sector, span, tile, windowGrid, type Atlas} from "../../src/features/flight/world/atlas";
import {PerspectiveCamera, Vector3,type SkinnedMesh} from "three";
import {horizon} from "../../src/features/flight/view/horizon";
import {distribution, ecology, landUse, neighbourhood as landFeatures, rootSite, sampleGrid, snowFlux, valley, width} from "../../src/features/flight/world/terrain";
import {geography,exposure,sunlight,habitat,twilight,type Earth} from "../../src/features/flight/world/geography";
import {assembleSubject,support} from "../../src/features/flight/world/parts";
import {canopy, foliage, fork, gable, ridge, solar} from "../../src/features/flight/world/landscape";
import {paint} from "../../src/features/flight/view/ground";
import {decode,prefill,sculpt} from "../../src/features/flight/world/solid";
import {contour, radius, shell, sweep, textile, weave} from "../../src/features/flight/world/appearance";
import {describeShape} from "../../src/features/flight/world/atlas";
import {Genie, direction, describeWorld, swatch} from "../../src/features/flight/world/genie";
import {remodel, revise, sketch} from "../../src/features/flight/world/art";
import {Blob as NodeBlob} from "node:buffer";
import {prepare} from "../../src/features/flight/world/mesh";
import {packWorld, unpackWorld, ahead, broadside, completeScene, decodeSurface, fit, footprint, regionAsset, reviseSubject, surfaceData, surfaces, variation, withSurface} from "../../src/features/flight/world/neural";
import {Approach, Frontier, impactRisk, localize, odometry, navigate, register, Revisits, remember, similarity} from "../../src/features/flight/control/scout";
import {schedule,cue} from "../../src/features/flight/world/mind";
import {soundtrackBuffer} from "../../src/features/flight/library";
import {crossedGate,documented,lidar, optics} from "../../src/features/flight/control/pilot";
import {buildingDistance,vantage} from "../../src/features/flight/world/space";

function world(): World {
  return {
    map: "local",
    home: point(),
    actors: [],
    places: [{ x: 0, y: 50, z: 7, distance: 14, en: "Hall", name: "礼堂" }],
    field: { x: -80, y: -80, w: 160, h: 160, cells: new Float32Array(160 * 160) },
  };
}
const run = (p: Pilot, seconds: number) => {
  for (let i = 0; i < seconds * 120; i++) p.step();
};
const fly = (p: Pilot) => {
  const job = request(p.w, p.s, p.c, "去礼堂看看，换个角度再回来");
  expect(job.cmd?.kind).toBe("go");
  p.command(job.cmd!);
};
describe("living scenery",()=>{
  it("keeps measured crowns in their navigation hull across all three viewing distances",()=>{
    const prompt="欧洲赤松、云杉、白桦、山毛榉、橡树、枫树的森林";
    const spec=outline(prompt,54).spec;
    const a=recipe(address(spec)) as Atlas;
    expect(a.design.trees).toEqual(["pine","spruce","birch","beech","oak","maple"]);
    const trees=tile(a,0,0).blocks.filter(b=>b.tree && b.sapling);
    expect(new Set(trees.map(t=>t.tree)).size).toBeGreaterThan(2);
    for(const tree of a.design.trees!)for(let lod=0;lod<3;lod++){
      const geom=foliage(tree,331,lod>0,lod===2),v=geom.attributes.position;
      let radius=0;
      for(let i=0;i<v.count;i++)radius=Math.max(radius,Math.hypot(v.getX(i),v.getZ(i)));
      geom.computeBoundingBox();
      expect(radius).toBeLessThan(.481);
      expect(geom.boundingBox!.min.y).toBe(-.5);
      expect(geom.boundingBox!.max.y).toBe(.5);
      geom.dispose();
    }
    expect(outline("不要树木的山谷",32).spec.design?.trees).toBeUndefined();
    expect(design({...a.design,trees:["unknown"]})).toBeUndefined();
  });
  it("distinguishes figures from living herds and replays the same path without entering water",()=>{
    const a=outline("云杉林和白桦林，草原上有一匹马在小跑，一头奶牛低头吃草",54).spec as Atlas;
    expect(a.design.herd).toEqual([{species:"horse",action:"trot"},{species:"cow",action:"graze"}]);
    expect(outline("木马雕像和石马",2).spec.design?.herd).toBeUndefined();
    expect(outline("没有奶牛的草原",2).spec.design?.herd).toBeUndefined();
    expect(design({...a.design,herd:[{species:"horse",action:"teleport"}]})).toBeUndefined();
    const [horse,cow]=pasture(a);
    expect(pasture(recipe(address(a)) as Atlas)).toEqual([horse,cow]);
    const patch=tile(a,0,0).terrain!;
    for(let t=0;t<23;t+=.17){
      const p=moving(horse,t),q=moving(cow,t);
      expect(flat(p,q)).toBeGreaterThan(horse.radius+cow.radius);
      expect(Math.abs(sampleGrid(patch.channel,p.x+48,p.y+48))).toBeGreaterThan(4);
      expect(Math.abs(p.z-sampleGrid(patch.height,p.x+48,p.y+48))).toBeLessThan(.08);
    }
    expect(flat(moving(horse,1),moving(horse,2))).toBeGreaterThan(2);
    expect(moving(cow,1)).toEqual(moving(cow,2));
    expect(skeleton(cow,1).joint("nostril")[1]).toBeLessThan(.12);
    expect(skeleton(cow,9).joint("nostril")[1]).toBeGreaterThan(.45);
    expect(skeleton(cow,13).joint("nostril")[1]).toBeLessThan(.12);
    const steps=horse.path!.map((p,i,list)=>flat(p,list[(i+1)%list.length]));
    expect(Math.max(...steps)/Math.min(...steps)).toBeLessThan(1.03);
    expect(a.design.roam).toBe(true);
    const old=pasture({...a,design:{...a.design,roam:undefined}})[0];
    expect(old.path).not.toEqual(horse.path);
    expect(moving(old,0)).toEqual(old.from);
    const pose=skeleton(horse,0);
    expect(pose.joint("Fhoof",1)[0]).toBeGreaterThan(pose.joint("Fhoof",-1)[0]);
    expect(pose.joint("Hhoof",1)[0]).toBeLessThan(pose.joint("Hhoof",-1)[0]);
    for(const body of [horse,cow]){
      const model=quadruped(body,a,0);
      const mesh=model.group.children[0] as SkinnedMesh;
      expect(mesh.isSkinnedMesh).toBe(true);
      const sample=(t:number)=>{
        const p=moving(body,t),b=moving(body,t-.12),q=moving(body,t+.12);
        model.group.position.set(p.x,p.z,-p.y);
        model.group.rotation.y=Math.atan2(q.x-b.x,b.y-q.y);
        model.animate(t);model.group.updateMatrixWorld(true);
        const points=[];
        for(let i=0;i<mesh.geometry.attributes.position.count;i+=29){
          const v=mesh.getVertexPosition(i,new Vector3());
          expect(Number.isFinite(v.length())).toBe(true);
          v.applyMatrix4(mesh.matrixWorld);
          expect(v.y-sampleGrid(patch.height,v.x+48,48-v.z)).toBeGreaterThan(-.011);
          expect(v.y-p.z).toBeLessThan(body.size);
          points.push(v.toArray());
        }
        return points;
      };
      const current=sample(1.9);
      expect(sample(2.3)).not.toEqual(current);
      expect(sample(1.9)).toEqual(current);
      mesh.geometry.dispose();
    }
  });
  it("keeps the herd on the river banks without adding a giant flower to natural grassland",()=>{
    const bank=outline("生成一片河边的草原，旁边的云杉林和白桦林里有两匹马在小跑，一头奶牛低头吃草",2646853559).spec as Atlas;
    expect(bank.design.wilderness).toBe(true);
    expect(bank.design.motifs.map(m=>m.name)).not.toContain("花冠");
    expect(pasture(bank).map(a=>a.animal?.species)).toEqual(["horse","horse","cow"]);
  });
  it("separates simultaneous animal actions and respects excluded lists",()=>{
    const scene=(s:string)=>outline(s,54).spec.design?.herd;
    expect(scene("3匹马在奔跑与一头奶牛在吃草的草原")).toEqual([
      ...Array(3).fill({species:"horse",action:"trot"}),{species:"cow",action:"graze"}
    ]);
    expect(scene("a meadow with three grazing cows while a horse trots")).toEqual([
      ...Array(3).fill({species:"cow",action:"graze"}),{species:"horse",action:"trot"}
    ]);
    expect(scene("a meadow without cows or horses")).toBeUndefined();
    expect(scene("草原上没有奶牛和马群，但是一匹马在休息")).toEqual([{species:"horse",action:"stand"}]);
    expect(scene("草原上的小马路")).toBeUndefined();
  });
});

describe("flight activities",()=>{
  it("centers the flight stick and preserves direction outside its circular travel",()=>{
    expect(deflection(2,1,32)).toEqual([0,0]);
    expect(deflection(NaN,1,32)).toEqual([0,0]);
    expect(deflection(0,-55,100)[1]).toBeCloseTo(.5);
    expect(deflection(-300,400,32)).toEqual([-.6,-.8]);
    expect(deflection(0,250,32)).toEqual([0,-1]);
  });
  it("checks all five local families, including the auxiliary weights",()=>{
    const html=renderToStaticMarkup(createElement(Bundled,{zh:false}));
    expect(html).toContain("Ready · 5/5");
    for(const name of ["3D world · 21/21","Occluded land cover","Land probabilities","Land connectivity","Land cover context","Regional land cover","Relative snow depth","Tree cover and persistent ice","Building footprint","Surface detail","Solid geometry","Text to contour","Contour decoder","Surface decoder","District context","Instructions · 1/1","Vision · 9/9","Landmark recognition",
        "Localization · 3/3","Flight control · 5/5","Neighbour infill","Block geometry",
        "Instruction pacing","Alignment confidence","Proximity · weather","Turning approaches"])
      expect(html).toContain(name);
    expect(html).not.toContain("Check failed");
  });
  it("aligns live and saved pixels and abstains on uniform or invalid frames",()=>{
    const pixels=Uint8Array.from({length:96*54*4},(_,i)=>(i*37)%251);
    const bottomUp=new Uint8Array(pixels.length);
    for(let j=0;j<54;j++)bottomUp.set(pixels.subarray(j*384,(j+1)*384),(53-j)*384);
    expect(appearance(bottomUp,true)).toEqual(appearance(pixels));
    expect(identify(appearance(pixels.fill(128)))).toBeUndefined();
    expect(identify(Array(540).fill(NaN))).toBeUndefined();
    expect(identify([])).toBeUndefined();
  });
  it("searches for a user noun without giving the pilot a catalogue answer",()=>{
    const {world:w,view}=horizon("base",outline("黄昏海岸，白色灯塔和木质风车",1).spec);
    try{
      const p=new Pilot(w,defaults);
      for(const line of ["不用GPS，寻找玻璃蝠鲼，然后返航","without GPS, find a glass manta ray, then return"]){
        const job=request(w,p.s,p.c,line);
        expect(job.cmd).toMatchObject({kind:"scout",blind:true,seek:true,
          target:line.startsWith("不用")?"visual:玻璃蝠鲼":"visual:glass manta ray"});
      }
      for(const line of ["不用GPS，不要寻找章鱼","不用GPS，寻找章鱼和乌贼","不用GPS，寻找../mesh"])
        expect(request(w,p.s,p.c,line).cmd).toBeUndefined();
      expect(request(w,p.s,p.c,"寻找纸风筝，然后返航").cmd)
        .toMatchObject({kind:"scout",target:"visual:纸风筝",blind:true});
      expect(request(w,p.s,p.c,"去风车识别纸风筝，然后回来").cmd)
        .toMatchObject({kind:"go",stops:[{identify:"visual:纸风筝"}]});
      const match={similarity:.25,margin:.04,agreement:2};
      for(const problem of [{agreement:1},{margin:-.1},{similarity:.19},{margin:NaN},{similarity:Infinity}])
        expect(visualMatch("visual:章鱼",{...match,...problem})).toBeUndefined();
      expect(visualMatch("visual:章鱼",match)).toMatchObject({source:"clip",name:"visual:章鱼"});
    }finally{view.stream.dispose();}
  });
  it("bounds visual retries and separates rejected views from requested confirmations",()=>{
    const {world:w,view}=horizon("base",outline("黄昏海岸，白色灯塔和木质风车",1).spec);
    try{
      for(const present of [true,false]){
        const p=new Pilot(w,defaults);
        const {cmd}=request(w,p.s,p.c,"去风车识别纸风筝，换个角度再拍一张，然后回来");
        expect(cmd).toMatchObject({kind:"go",stops:[{identify:"visual:纸风筝"},{review:true,identify:"visual:纸风筝"}]});
        p.command(cmd!);
        const poses=[];
        for(let i=0;i<120*160;i++){
          p.step();
          if(p.s.capture){
            const image=recognize(new Uint8Array(96*54*4),96,54,[]);
            poses.push({...p.s.p});
            if(present && poses.length>1)image.landmark=visualMatch("visual:纸风筝",{similarity:.28,margin:.05,agreement:3});
            p.command({kind:"capture",id:p.s.capture,ok:true,quality:91,subject:image});
          }
          if(!p.s.armed)break;
        }
        expect(poses.length).toBeGreaterThan(1);
        expect(poses.length).toBeLessThanOrEqual(4);
        expect(flat(poses[0],poses[1])).toBeGreaterThan(2);
        if(present)expect(flat(poses[1],poses[2])).toBeGreaterThan(2);
        expect(p.s).toMatchObject({phase:"landed",result:present?"complete":"incomplete",photos:present?2:0,reviews:present?1:0});
      }
    }finally{view.stream.dispose();}
  });
  it("requires a fresh identification when a confirmed subject disappears on review",()=>{
    const {world:w,view}=horizon("base",outline("黄昏海岸，白色灯塔和木质风车",1).spec);
    try{
      const p=new Pilot(w,defaults);
      const {cmd}=request(w,p.s,p.c,"去识别风车，换个角度再观察，然后回来");
      expect(cmd).toMatchObject({kind:"go",stops:[{identify:"Windmill"},{review:true,identify:"Windmill"}]});
      p.command(cmd!);
      const frames=[];
      for(let i=0;i<120*120;i++){
        p.step();
        if(p.s.capture){
          const image=recognize(new Uint8Array(96*54*4),96,54,[]);
          frames.push({...p.s.p});
          p.command({kind:"capture",id:p.s.capture,ok:true,quality:90,
            subject:frames.length===2?image:{...image,landmark:{name:"Windmill",score:.96}}});
        }
        if(!p.s.armed)break;
      }
      expect(frames).toHaveLength(3);
      expect(flat(frames[0],frames[2])).toBeGreaterThan(2);
      expect(flat(frames[1],frames[2])).toBeGreaterThan(2);
      expect(p.s).toMatchObject({result:"complete",reviews:1,photos:2});
    }finally{view.stream.dispose();}
  });
  it("keeps a clear but unrecognised named subject open for a second view",()=>{
    const spec=outline("生成一个清晨的山谷小镇，红砖钟楼和白色石桥",1).spec;
    const {world:w,view}=horizon("base",spec);
    try{
      for(const confirm of [false,true]) {
        const p=new Pilot(w,defaults);
        const {cmd}=request(w,p.s,p.c,"去识别钟楼，然后回来");
        expect(cmd).toMatchObject({kind:"go",stops:[{identify:"Clock tower"}]});
        expect(request(w,p.s,p.c,"Identify the clock tower and return home").cmd).toMatchObject(cmd!);
        expect(request(w,p.s,p.c,"别去识别钟楼，回来").cmd).toEqual({kind:"home"});
        expect(request(w,p.s,p.c,"不要去钟楼，identify the clock tower").cmd).toBeUndefined();
        p.command(cmd!);
        let attempts=0;
        for(let i=0;i<120*80;i++){
          p.step();
          if(p.s.capture){
            const image=recognize(new Uint8Array(96*54*4),96,54,[]);
            const name=confirm && attempts===1?"Clock tower" as const:"Windmill" as const;
            p.command({kind:"capture",id:p.s.capture,ok:true,quality:95,
              subject:{...image,landmark:{name,score:.98}}});
            attempts++;
          }
          if(!p.s.armed)break;
        }
        expect(attempts).toBe(2);
        expect(p.s.result).toBe(confirm?"complete":"incomplete");
        expect(p.s.photos).toBe(confirm?1:0);
      }
    }finally{view.stream.dispose();}
  });
  it("rejects broken layers, missing codes and non-quantised weights",()=>{
    const inspect=(layers:number[][][],codes=[[1,2]])=>
      network(["测试","Test"],layers,1,1,()=>codebook(codes,2)).inspect();
    expect(inspect([[[5,3]]])).toMatchObject({ok:true,count:2});
    for(const layers of [[],[[]],[[[4]]],[[[5,3],[4,2]]],[[[NaN,0]]],[[[0.5,3]]]])
      expect(inspect(layers).ok).toBe(false);
    for(const codes of [[],[[1]],[[1,Infinity]]])
      expect(inspect([[[5,3]]],codes).ok).toBe(false);
  });
  it("uses the same activation and bias in terrain buffers and flight inference",()=>{
    const weights=[[[4096,-2048,1024]],[[8192,-1024]]];
    const input=new Float32Array([1,.5,NaN]),hidden=new Float32Array(64);
    hidden.fill(NaN);
    dense(weights[0],input,2,hidden,false);
    dense(weights[1],hidden,1,input,true);
    const [expected]=network(["测试","Test"],weights,2,1).predict([1,.5]);
    expect(expected).toBeCloseTo(2*Math.tanh(1)-.25,10);
    expect(input[0]).toBeCloseTo(expected,6);
  });
  it("preserves a clock tower and footbridge instead of substituting similar silhouettes",()=>{
    const spec=outline("生成一个清晨的山谷小镇，红砖钟楼、松林、小河和白色石桥",451).spec;
    const scene=recipe(address(spec))?.design;
    expect(scene?.title).toBe("钟楼");
    expect(scene?.motifs[0].dial).toBe(true);
    expect(scene?.motifs.map(m=>m.name)).toEqual(expect.arrayContaining(["步行桥","灯笼客栈","落光树"]));
    expect(scene?.motifs.some(m=>/灯塔|拱门|意象/.test(m.name))).toBe(false);
    expect(scene?.motifs[0].parts.some(p=>p[9]==="brick" && p[7]==="#af5141")).toBe(true);
    expect(outline("a clock tower with a stone bridge").spec.design?.motifs.map(m=>m.name))
      .toEqual(expect.arrayContaining(["Clock tower","Footbridge"]));
  });
  it("distinguishes similar worlds while preserving old addresses and custom names",()=>{
    const ids=[1,2,3,4].map(seed=>address(outline("生成清晨的钟楼和白色石桥",seed).spec));
    const older=mapLabels(ids.slice(0,3).reverse(),{},false);
    const names=mapLabels([...ids].reverse(),{},false);
    expect(new Set(ids.map(id=>names.get(id))).size).toBe(4);
    for(const id of ids.slice(0,3))expect(names.get(id)).toBe(older.get(id));
    expect(names.get(ids[1])).toContain("步行桥");
    const custom=mapLabels(ids,{[ids[1]]:"Favourite"},true);
    expect(custom.get(ids[1])).toBe("Favourite");
    expect(custom.get("kumpula-campus")).toBe("昆普拉校区");
  });
  it("checks the shutter against the rendered landmark and rejects a reversed camera",()=>{
    const spec=outline("生成一个清晨的山谷小镇，红砖钟楼、松林、小河和白色石桥",1).spec;
    if(!spec.design) throw new Error("missing town");
    const local=tile(spec,0,0);
    expect(local.blocks.filter(b=>b.hand)).toHaveLength(4);
    const deck=local.blocks.find(b=>b.crossing);
    const bridge=local.sites.find(site=>site.name==="步行桥");
    expect(deck?.site).toEqual({x:bridge?.x,y:bridge?.y});
    expect(Math.abs(Math.cos(bridge!.facing!+deck!.yaw))).toBeGreaterThan(.8);
    const {world:w,view}=horizon("base",spec);
    try{
      const p=new Pilot(w,defaults);
      const {cmd}=request(w,p.s,p.c,"去钟楼看看，换个角度再去步行桥看看，最后回来");
      expect(cmd).toMatchObject({kind:"go",stops:[
        {place:"Landmark 1",name:"钟楼"},{place:"Landmark 1",name:"钟楼",review:true},
        {place:"Landmark 2",name:"步行桥"}
      ]});
      const saved:Itinerary={steps:[{place:"Landmark 1",action:"review"}],home:true,
        speed:6,view:0,weather:"clear",hour:14};
      expect(itinerary(w,p.s,{...p.c,zh:false},saved).cmd).toMatchObject({
        kind:"go",stops:[{name:"钟楼"},{name:"钟楼",review:true}]});
      if(!cmd)throw new Error("no flight");
      p.command(cmd);
      for(let i=0;i<5000 && !p.s.capture;i++) p.step();
      expect(p.s.capture).toBeTruthy();
      const s=p.s,q=s.stops[0],cam=new PerspectiveCamera(51,16/9,.065,1200);
      cam.position.set(s.p.x,s.p.z+.17,-s.p.y);
      cam.lookAt(q.look!.x,q.look!.z,-q.look!.y);
      cam.updateMatrixWorld();
      view.stream.update(s,defaults);
      view.scene.updateMatrixWorld(true);
      const photo=view.stream.framed(cam,q.place!,[]);
      expect(photo?.hits).toBeGreaterThan(0);
      expect(photo?.depth).toHaveLength(7);
      expect(photo?.depth[3]).toBeGreaterThan(0);
      cam.rotateY(Math.PI);
      cam.updateMatrixWorld();
      expect(view.stream.framed(cam,q.place!,[])?.hits).toBe(0);
    }finally{view.stream.dispose();}
  });
  it("only simplifies the spectator after sustained stalls and recovers without oscillation",()=>{
    const q=new Quality(),l={quality:2,fps:60,adaptive:true} as Lens;
    q.update(l,1,true);q.update(l,2,false);
    expect(q.economy).toBe(false);
    q.update(l,3,false);
    expect(q.economy).toBe(true);
    for(let i=0;i<15;i++)q.update(l,52,false);
    expect(q.economy).toBe(false);
  });
  it("recreates the same district after crossing the origin and revisiting a block",()=>{
    const lots=Array.from({length:64},(_,i)=>parcel(170,-32*i-.1,-513,true));
    expect(new Set(lots.map(l=>l.height)).size).toBeGreaterThan(40);
    for(const [i,l] of lots.entries()){
      expect(l).toEqual(parcel(170,-32*i-31,-540,true));
      expect(Object.values(l).every(Number.isFinite)).toBe(true);
      expect(l.coverage).toBeGreaterThan(0);
      expect(l.coverage).toBeLessThanOrEqual(1);
    }
  });
  it("fills new parcels from the same four neighbours regardless of the order of flight",()=>{
    const points=[-1025,-1024,-513,-512,-1,0,511,512,513,1024,1025];
    const visit=(x:number)=>parcel(818,x,x+27,true,true);
    const outbound=points.map(visit);
    expect([...points].reverse().map(visit).reverse()).toEqual(outbound);
    expect(outbound.some((lot,i)=>lot.height!==parcel(818,points[i],points[i]+27,true).height)).toBe(true);
    for(const item of outbound) expect(Object.values(item).every(Number.isFinite)).toBe(true);
  });
  it("retains a bounded learned shape across a save, mesh change and revisit",()=>{
    const a=outline("金色陶碗和蓝色花瓶",405).spec;
    expect(a.design?.learned).toBe(true);
    expect(recipe(address(a))?.design).toEqual(a.design);
    expect(a.design?.motifs.some(m=>m.name==="花冠")).toBe(false);
    expect(climate("晨光")).toMatchObject({hour:6.5});
    const vase=a.design!.motifs.find(m=>m.contour==="vessel")!;
    expect(vase.hint).toHaveLength(24);
    expect(describeShape("细长 尖顶")).toEqual(describeShape("slender pointed"));
    expect(describeShape("平原")).toBeUndefined();
    const other=describeShape("wide bowl");
    const p=contour("sculpture",21,other);
    expect(contour("sculpture",21,describeShape("tall pointed"))).not.toEqual(p);
    expect(contour("sculpture",21,other)).toEqual(p);
    expect(radius(p,Math.PI,.64)).toBeCloseTo(radius(p,-Math.PI,.64),10);
    const broken={...vase,hint:Array(24).fill(-128)};
    expect(design({...a.design,motifs:[broken]})!.motifs[0].hint).toBeUndefined();
    const legacy={...a.design!,learned:undefined};
    expect(design(legacy)?.learned).toBeUndefined();
    for(const style of ["vessel","bowl","tree","pine","shrub","sculpture"] as const){
      const profile=contour(style,740);
      for(const compact of [false,true]){
        const g=shell(profile,style==="vessel"||style==="bowl",compact);
        const positions=g.getAttribute("position"),idx=g.getIndex()!;
        const edges=new Map<string,number>();
        for(let i=0;i<idx.count;i++){
          const from=idx.getX(i),to=idx.getX(i-i%3+(i+1)%3);
          const edge=[Math.min(from,to),Math.max(from,to)].join(":");
          edges.set(edge,1+(edges.get(edge)??0));
        }
        expect([...edges.values()].every(count=>count===2)).toBe(true);
        const points=Array.from({length:positions.count},(_,k)=>[
          Math.abs(positions.getY(k)),Math.hypot(positions.getX(k),positions.getZ(k))]);
        expect(points.every(([y,r])=>y<=.5 && r<=.5)).toBe(true);
        expect(g.getAttribute("normal").array.every(Number.isFinite)).toBe(true);
        g.dispose();
      }
    }
  });
  it("round-trips a local description only after canonicalizing its learned coefficients",async()=>{
    const draft=await suggest("梦境",new AbortController().signal,async()=>JSON.stringify({
      title:"Dream",motifs:[{name:"Vase",contour:"vessel",subject:"tall ceramic vase",parts:[["box",0,0,0,4,4,5,"#fdae33"]]}]
    }));
    expect(draft.local).toBe(true);
    expect(draft.spec.design?.motifs[0].hint).toHaveLength(24);
    expect(recipe(address(draft.spec))).toEqual(draft.spec);
  });
  it("preserves the cup handle without puncturing bowl walls or leaking past the collider",()=>{
    for(const kind of ["mug","bowl"] as const) {
      const g=sculpt(kind,2),index=g.getIndex()!.array;
      const {position,normal}=g.attributes;
      expect(position.array.every(x=>Number.isFinite(x) && Math.abs(x)<=.50001)).toBe(true);
      expect(normal.array.every(Number.isFinite)).toBe(true);
      const edges=new Set<number>();
      for(let i=0;i<index.length;i++){
        const a=index[i],b=index[i%3===2?i-2:i+1];
        edges.add(a*position.count+b);
      }
      expect(edges.size).toBe(index.length);
      expect([...edges].every(key=>edges.has((key%position.count)*position.count+
        Math.floor(key/position.count)))).toBe(true);
      expect(position.count-edges.size/2+index.length/3).toBe(kind==="bowl"?2:0);
      const preview=sculpt(kind,2,undefined,true);
      expect(preview.userData.coarse).toBe(true);
      const reduced=preview.getIndex()!.count;
      expect(reduced).toBeLessThan(index.length*.6);
      // Same Euler characteristic: in particular, the handle still has its hole.
      expect(preview.attributes.position.count-reduced/6).toBe(kind==="bowl"?2:0);
      expect(preview.attributes.position.array.every(x=>Number.isFinite(x)&&Math.abs(x)<=.50001)).toBe(true);
      preview.dispose();
      const copy=sculpt(kind,2);
      expect(copy.attributes.position.array.every((x,i)=>x===position.array[i])).toBe(true);
      expect(copy.attributes.position.array).not.toBe(position.array);
      const conditioned=sculpt(kind,2,contour("sculpture",2,describeShape("wide rounded base")));
      expect(conditioned.getIndex()!.count).toBe(index.length);
      const changed=conditioned.attributes.position.array;
      expect(changed.some((x,i)=>Math.abs(x-position.array[i])>.001)).toBe(true);
      expect(changed.every(x=>Number.isFinite(x) && Math.abs(x)<=.50001)).toBe(true);
      conditioned.dispose();g.dispose();copy.dispose();
    }
  });
  it("retains glaze and predicted building details after a world roundtrip",()=>{
    const a=outline("青瓷马克杯、木马和红砖建筑",128).spec;
    const b=recipe(address(a))!.design!;
    expect(b.detail).toBe(true);
    expect(b.motifs.find(m=>m.solid==="mug")?.parts[0][9]).toBe("glaze");
    expect(b.motifs.find(m=>m.solid==="horse")?.parts[0][9]).toBe("wood");
    expect(b).toEqual(a.design);
    const points=Array.from({length:48},(_,i)=>32*i-545);
    const visit=(x:number)=>parcel(818,x,x+21,true,true,true,true);
    const a1=points.map(visit);
    expect([...points].reverse().map(visit).reverse()).toEqual(a1);
    expect(points.some((x,i)=>a1[i].offset!==undefined &&
      parcel(818,x,x+21,true,true,true).height!==a1[i].height)).toBe(true);
  });
  it.each([textile,weave])("synthesizes repeatable, nonuniform albedo and roughness with %s",(synthesize)=>{
    const make=(seed:number)=>{
      const t=synthesize("sparse_grass","brown_mud_leaves_01",seed);
      const bytes=t.image.data as Uint8Array;
      expect(t.generateMipmaps).toBe(true);
      t.dispose();
      return bytes;
    };
    const a=make(728),makeOnce=make(728);
    expect(a.every((v,i)=>v===makeOnce[i])).toBe(true);
    const b=make(812);
    expect(a.some((v,i)=>v!==b[i])).toBe(true);
    for(const channel of [0,1,2])expect(new Set(a.filter((_,i)=>i%4===channel)).size).toBeGreaterThan(32);
    // Dry turf has a narrow high roughness distribution, unlike albedo.
    const roughness=a.filter((_,i)=>i%4===3);
    expect(Math.max(...roughness)-Math.min(...roughness)).toBeGreaterThan(6);
    expect(Math.min(...roughness)).toBeGreaterThan(170);
  });
  it("keeps the wider predictor off legacy parcels and independent of flight order",()=>{
    const points=Array.from({length:64},(_,i)=>32*i-545);
    const visit=(x:number)=>parcel(818,x,x+21,true,true,true);
    const outbound=points.map(visit);
    expect([...points].reverse().map(visit).reverse()).toEqual(outbound);
    expect(points.some((x,i)=>parcel(818,x,x+21,true,true).height!==outbound[i].height)).toBe(true);
  });
  it("uses ordered language for multi-stop pacing only when no speed was specified",()=>{
    const w=world(),p=new Pilot(w,defaults);
    w.places.push({x:40,y:20,z:7,distance:14,en:"Library",name:"图书馆"});
    const text="去礼堂看看，然后再去图书馆看看，最后回来";
    const change=request(w,p.s,p.c,"去礼堂看看，换个角度再去图书馆看看，最后回来");
    expect(change.cmd).toMatchObject({kind:"go",home:true,stops:[
      {place:"Hall",review:false},{place:"Hall",review:true},{place:"Library",review:false},
    ]});
    expect(phrasing("xyz")).toBeUndefined();
    expect(phrasing(text)).toHaveLength(8);
    for(const limit of ["","，限速3米每秒"]){
      const {cmd}=request(w,p.s,p.c,text+limit);
      if(cmd?.kind!=="go")throw Error("No mission");
      expect(cmd.stops).toHaveLength(2);
      expect(cmd.home).toBe(true);
      for(const q of cmd.stops){
        if(limit)expect(q.pace).toBeUndefined();
        else expect(q.pace).toBeGreaterThanOrEqual(.85);
      }
    }
  });
  it("counts a directional ring crossing once, never a near miss or an autonomous shortcut",()=>{
    const a=point(),b=point(0,9,7),v=point(0,3,0);
    expect(crossedGate(a,b,point(0,9.01,7),v,1/120)).toBe(true);
    expect(crossedGate(a,b,point(0,9.04,7),v,1/120)).toBe(false);
    expect(crossedGate(a,b,point(2,9.01,7),v,1/120)).toBe(false);
    expect(crossedGate(a,b,point(0,9.01,7),point(0,-3),1/120)).toBe(false);
    const p=new Pilot(world(),defaults);
    expect(p.command({kind:"race",gates:[b,b]})).toBeUndefined();
    expect(p.s.armed).toBe(false);
    expect(p.command({kind:"race",gates:[b,point(0,30,7)]})).toBe(true);
    expect(p.s.mode).toBe("assist");
    p.command({kind:"home"});run(p,.2);
    expect(p.s.race?.time).toBeUndefined();
    run(p,10);
    expect(p.s.result).toBe("incomplete");
  });
  it("uses paired range only for a continuous approach on one heading",()=>{
    const model=new Approach(),beam=Array(25).fill(36);
    beam.fill(7,11,14);
    const baseline=impactRisk(beam,6);
    for(let i=0;i<4;i++){
      const prev=beam.map(d=>d<10?d+1.5:36);
      expect(model.sample(prev,6,i*.05,0,1)).toBe(impactRisk(prev,6));
    }
    expect(model.sample(beam,6,.2,0,1)).not.toBeCloseTo(baseline,5);
    expect(model.sample(beam,6,.2,0,1)).toBe(baseline);
    expect(model.sample(beam,6,.4,0,1)).toBe(baseline);
    for(let i=1;i<4;i++)model.sample(beam,6,.4+i*.05,0,1);
    expect(model.sample(beam,6,.6,.12,1)).toBe(baseline);
    for(let i=1;i<4;i++)model.sample(beam,6,.6+i*.05,.12,1);
    expect(model.sample(beam,6,.8,.12,2)).toBe(baseline);
    expect(model.sample([],6,.85,.12,2)).toBe(0);
  });
  it.each(["assist","manual"] as const)("warns %s only on fresh forward motion",(mode)=>{
    const wall=Array(25).fill(5);
    expect(impactRisk(wall,6)).toBeGreaterThan(.8);
    expect(impactRisk(Array(25).fill(36),6)).toBeLessThan(.1);
    expect(impactRisk([],6)).toBe(0);
    const w=world();
    for(let y=85;y<90;y++)w.field.cells.fill(12,160*y,160*y+160);
    const p=new Pilot(w,defaults);
    p.command({kind:"mode",mode});
    p.command({kind:"launch"});
    p.s.p.z=4;p.s.v.y=p.s.speed=6;p.s.yaw=0;p.sense();
    expect(p.s.caution).toBeGreaterThan(.65);
    if(mode==="manual") {
      expect(p.s.v.y).toBe(6);
      p.command({kind:"pause",value:true});
      expect(p.s.caution).toBe(0);
      p.command({kind:"pause",value:false});
    }
    p.s.dropoutUntil=p.s.t+1;
    p.sense();
    expect(p.s.caution).toBe(0);
  });
  it("reserves braking distance in short-range visibility and returns on actual odometry",()=>{
    const p=new Pilot(world(),{...defaults,weather:"fog"});
    p.command({kind:"scout",blind:true});
    for(let i=0;i<120*150 && p.s.armed;i++){
      p.step();
      if(p.s.capture)p.command({kind:"capture",id:p.s.capture,ok:true,quality:35});
    }
    expect(p.s.scans.length).toBeGreaterThan(3);
    expect(p.s.furthest).toBeGreaterThan(5);
    expect(p.s.result).toBe("complete");
  });
  it("keeps cargo on board if an actor enters the drop zone after the shutter",()=>{
    const w=world(),p=new Pilot(w,defaults);
    const job=request(w,p.s,defaults,"",11);
    expect(job.cmd?.kind).toBe("go");
    p.command(job.cmd!);
    for(let i=0;i<120*50 && !p.s.capture;i++)p.step();
    expect(p.s.capture).toBeGreaterThan(0);
    const at={...p.s.p,z:0};
    w.actors.push({kind:0,from:at,to:at,speed:0,radius:.35,size:1.7});
    p.s.actors=[at];
    p.command({kind:"capture",id:p.s.capture,ok:true,quality:58});
    expect(p.s.load).toBe(.32);
    expect(p.s.failed).toBe(true);
    expect(p.s.returning).toBe(true);
  });
  it("tracks one moving body and reacquires only after an occlusion clears",()=>{
    const w=world();
    w.actors.push({kind:0,speed:1.5,from:point(0,8),to:point(0,20),size:1.8,radius:.35});
    const p=new Pilot(w,{...defaults,assist:"focus"});
    p.command({kind:"focus",point:point(0,8),actor:0});
    p.s.p.z=3;
    p.sense();
    const first=p.s.lock!.y;
    p.s.t=3;p.sense();
    expect(p.s.lock!.y).toBeGreaterThan(first);
    w.actors.push({kind:0,speed:0,from:point(0,5),to:point(0,5),size:5,radius:1});
    p.sense();expect(p.s.lock).toBeUndefined();
    w.actors.pop();p.sense();
    expect(p.s.subject).toBe(0);
    expect(p.s.lock!.y).toBeGreaterThan(first);
  });
  it("chooses a visible shot and excludes previously photographed survey targets",()=>{
    const w=world(),p=new Pilot(w,defaults);
    const job=request(w,p.s,defaults,"最佳机位拍照",-1,point(0,23,5));
    expect(job.cmd).toMatchObject({kind:"go",home:false,stops:[{shot:true}]});
    expect(request(w,p.s,defaults,"巡检未拍地标",-1,undefined,["Hall"]).cmd).toBeUndefined();
    w.places.push({...w.places[0],x:28,name:"湖",en:"Lake"});
    const next=request(w,p.s,defaults,"巡检未拍地标",-1,undefined,["Hall"]);
    expect(next.cmd).toMatchObject({kind:"go",home:true,stops:[{place:"Lake",shot:true}]});
  });
  it("retains reference silhouettes and plans a crossing both ways without teleporting",()=>{
    const data=new Uint8ClampedArray(16*12*4).fill(255);
    for(let y=2;y<12;y++) for(let x=0;x<8;x++)data[(16*y+x)*4]=0;
    const prior=palette([data],16,12);
    expect(prior.skyline[0]).toBeGreaterThan(prior.skyline[7]);
    const spec=outline("竹林，穿过云海进入水晶之城",22).spec;
    const d=design({...spec.design,...prior})!;
    const id=address({...spec,design:d});
    expect(recipe(id)?.design?.skyline).toEqual(prior.skyline);
    const w=build(recipe(id)!).world;
    const p=new Pilot(w,defaults);
    for(const y of [0,192]){
      p.s.p=point(0,y,7);
      const cmd=request(w,p.s,defaults,"穿越云海").cmd;
      expect(cmd?.kind).toBe("go");
      if(cmd?.kind==="go")expect(cmd.stops[0].y>=144).toBe(y===0);
      expect(p.s.p.y).toBe(y);
    }
  });
  it("keeps scheduled effects bounded and never schedules a flight instruction",()=>{
    expect(cue("30秒后下雪")).toMatchObject({seconds:30,update:{weather:"snow"}});
    expect(cue("in 5 seconds dusk")?.update.hour).toBe(17.8);
    for(const q of ["0秒后下雨","999秒后天黑","3秒后下雨并返航","2秒后不要下雪",
      "in 3 seconds take off in rain","30秒后下雪并拍照"])expect(cue(q)).toBeUndefined();
    expect(schedule([null,{at:4,update:{motor:1.7}},{at:Infinity,update:{hour:1}},
      {at:3,update:{weather:"clear",motor:7}},{at:2,update:{hour:6,cycle:true}}]))
      .toEqual([{at:2,update:{hour:6,cycle:false}},{at:3,update:{weather:"clear"}}]);
  });
  it("synthesizes an audible local score with a smooth ending",()=>{
    const data=new Float32Array(16000);
    const ctx={sampleRate:8000,createBuffer:()=>({getChannelData:()=>data})};
    soundtrackBuffer(ctx as unknown as AudioContext,2);
    const peak=data.reduce((v,n)=>Math.max(v,Math.abs(n)),0);
    expect(peak).toBeGreaterThan(.05);
    expect(peak).toBeLessThan(1);
    expect(Math.abs(data.at(-1)!)).toBeLessThan(.001);
  });
  it("brings both members of a line abreast back to their own pads",()=>{
    const run=survey(world(),defaults,true)!;
    expect(run.formationError).toBeLessThan(2.5);
    expect(run.separation).toBeGreaterThanOrEqual(3);
    for(const path of run.tracks)expect(dist(path[0],path.at(-1)!)).toBeLessThan(.6);
  });
});

describe("portable worlds",()=>{
  it("rejects a tipping moment when the same overhang changes from wood to metal",()=>{
    const weight=(finish:"wood"|"metal")=>support([
      ["box",0,0,0,2,1,1,"#112233",0,"wood"],
      ["box",1.4,0,1,1,1,1,"#112233",0,finish]]);
    expect(weight("wood").x).toBeCloseTo(1.4/3);
    expect(weight("wood").stable).toBe(true);
    expect(weight("metal").stable).toBe(false);
    expect(support([]).stable).toBe(false);
  });
  it("grounds an unbalanced rigid assembly without changing intentionally floating subjects",()=>{
    const pieces=[
      {part:"base",shape:"box",on:"base",size:[.5,.7,6],material:"wood"},
      {part:"load",shape:"box",on:"base",side:"right",size:[6,2,2],material:"metal"}];
    const base=outline("an unbalanced crane",12).spec.design!;
    const create=(words:string)=>assembleSubject({pieces,title:"Crane"},words,base)!.design.motifs[0];
    const air=create("a floating crane");
    expect(air.lift).toBeGreaterThan(0);
    expect(support(air.parts).stable).toBe(false);
    const ground=create("a crane");
    expect(ground.parts).toHaveLength(3);
    expect(support(ground.parts).stable).toBe(true);
    const balanced=assembleSubject({title:"Crane",pieces:[pieces[0],{...pieces[1],side:"both"}]},"a crane",base)!;
    expect(balanced.design.motifs[0].parts).toHaveLength(3);
    expect(support(balanced.design.motifs[0].parts).stable).toBe(true);
    expect(assembleSubject({title:"Crane",pieces:[pieces[0],pieces[0]]},"a crane",base)).toBeUndefined();
  });
  it("selects a leading novel object for sculpting and keeps later landmarks",async()=>{
    const scene=outline("生成一个晨光下的河谷世界，a red vintage biplane,银杏树",305);
    expect(scene.subjects?.[0]).toBe("a red vintage biplane");
    expect(outline("银杏树，a red vintage biplane",305).spec.design!.motifs[0].family).toBe("grove");
    const words="a red vintage biplane, a lighthouse";
    const built=await suggest(words,new AbortController().signal,async()=>JSON.stringify({
      title:"Biplane",subject:"red vintage biplane",pieces:[
        {part:"body",shape:"pod",size:[1,2,.7],on:"base",side:"top",color:"#cf3434",material:"metal"},
        {part:"wing",shape:"box",size:[3,.7,.2],on:"body",side:"top",color:"#dd2233",material:"metal"},
      ],
    }));
    expect(built.spec.design!.motifs.map(m=>m.name)).toEqual(["Biplane","Beacon"]);
    expect(built.subjects).toEqual(["red vintage biplane","a lighthouse"]);
    expect(outline("生成漂浮的蓝色玻璃海马，它有金色螺旋尾巴",305).subjects).toHaveLength(1);
  });
  it("joins a local model's parts without storing its prompt or accepting invalid links",async()=>{
    const text="生成漂浮的蓝色玻璃海马，它有金色螺旋尾巴";
    const pieces=[
      {part:"身体",shape:"pod",size:[.3,.3,.3],on:"base",side:"top",color:"#00ff00",material:"glass"},
      {part:"头部",shape:"orb",size:[.19,.19,.25],on:"身体",side:"top",color:"#00ff00",material:"glass"},
      {part:"眼睛",shape:"orb",size:[.05,.05,.05],on:"头部",side:"both",color:"#ed6b32",material:"light"},
      {part:"尾巴",shape:"coil",size:[.5,.14,.72],on:"身体",side:"both",color:"#123456",material:"brass"}];
    const draft=(parts:typeof pieces)=>suggest(text,new AbortController().signal,async(prompt,world)=>{
      expect(prompt).toContain("pieces");expect(world).toBe(true);
      return JSON.stringify({title:"海马",subject:"a rounded glass figure",pieces:parts});
    });
    const {spec,local}=await draft(pieces);
    expect(local).toBe(true);
    const body=spec.design!.motifs[0];
    expect(body.parts.filter(p=>p[0]==="curl")).toHaveLength(1);
    expect(body.parts[0][7]).toBe("#5d9ee4");
    expect(body.parts[2][1]).toBeCloseTo(-body.parts[3][1]);
    expect(body.parts[4].slice(7,10)).toEqual(["#efbd63",0,"metal"]);
    expect(body.lift).toBeGreaterThan(0);
    expect(address(spec)).not.toContain("glass figure");
    expect(recipe(address(spec))?.design).toEqual(spec.design);
    expect((await draft([pieces[0],pieces[2]])).local).toBe(false);
    expect((await draft([pieces[0],{...pieces[1],shape:"url"}])).local).toBe(false);
    expect((await draft([pieces[0],{...pieces[1],size:[2000,1,3]}])).local).toBe(false);
  });
  it("binds counts, materials and attachments to a single saved landmark",()=>{
    for(const [phrase,form,count] of [
      ["生成一个有六条机械触手的陌生生物","arm",6],
      ["a brass octopus","arm",8],["a four-legged automaton","arch",4],
      ["有十二条腿的机械蜘蛛","arch",12],["发光的螺旋贝壳","coil",3],
      ["鲸鱼形状的图书馆","roof",1],["萨克斯管","flare",1]
    ] as const){
      const a=outline(phrase,308).spec;
      const parts=a.design.motifs[0].parts;
      expect(parts.filter(p=>p[0]===form),phrase).toHaveLength(count);
      const copy=recipe(address(a)) as Atlas;
      expect(copy.design.motifs).toEqual(a.design.motifs);
      expect(tile(copy,0,0).blocks).toEqual(tile(a,0,0).blocks);
    }
  });
  it("turns the teapot spout and keeps its handle in the same collision envelope",()=>{
    const [left,right]=["左","右"].map(side=>{
      const spec=outline("生成青瓷茶壶，壶嘴朝"+side+"，壶把在另一侧",308).spec;
      expect(spec.design.motifs).toHaveLength(1);
      return tile(spec,0,0).blocks.find(b=>b.solid==="teapot")!;
    });
    expect(Math.abs(left.yaw-right.yaw)).toBeCloseTo(Math.PI);
    expect(left.w).toBeCloseTo(right.w);
  });
  it("caps swept parts, keeps them inside the clearance box and preserves their silhouette",()=>{
    for(const form of ["arch","coil","curl","arm","pod","flare"] as const){
      for(const distant of [true,false]){
        const g=sweep(form,distant,form==="pod"?contour("sculpture",391):undefined);
        const edges=new Map<number,number>(),index=g.index!.array,n=g.attributes.position.count;
        for(let k=0;k<index.length;k++){
          const a=index[k],b=index[k%3===2?k-2:k+1];
          const key=Math.min(a,b)*n+Math.max(a,b);
          edges.set(key,(edges.get(key)??0)+1);
        }
        expect([...edges.values()].every(count=>count===2)).toBe(true);
        expect(g.attributes.position.array.every(x=>Math.abs(x)<=.5)).toBe(true);
        expect(g.attributes.normal.array.every(Number.isFinite)).toBe(true);
        g.computeBoundingBox();
        expect(g.boundingBox!.getSize(new Vector3()).toArray().every(x=>x>.99)).toBe(true);
        g.dispose();
      }
    }
  });
  it("preserves both learned meshes across worker buffer transfers",()=>{
    const source=decode("mug",981);
    const arrays=[source.preview,source.fine].flatMap(m=>[m.position,m.normal,m.index]);
    const copy=structuredClone(source,{transfer:arrays.map(a=>a.buffer)});
    expect(source.fine.position.length).toBe(0);
    prefill(copy);
    const preview=sculpt("mug",981,undefined,true);
    expect(Array.from(sculpt("mug",981).attributes.position.array)).toEqual(Array.from(copy.fine.position));
    expect(preview.userData.coarse).toBe(true);
    expect(Array.from(preview.attributes.position.array)).toEqual(Array.from(copy.preview.position));
    expect(Array.from(sculpt("mug",981).index!.array)).toEqual(Array.from(copy.fine.index));
  });
  it("maintains pixel-identical near roads, banks and shading on diagonal crossings",()=>{
    const spec={x:0,y:0,ray:{x:.55,y:.36,z:.71},south:.05,north:.9};
    const atlas=outline("水晶城堡和白色风车，河谷中的小木屋与步行桥",308).spec;
    const a=paint(atlas,spec);
    const b=paint(atlas,{...spec,x:1,y:1});
    let diff=0,coverage=0;
    for(let i=span*2;i<span*4;i++)for(let j=span*2;j<span*4;j++){
      const k=(i*span*5+j)*4;
      for(let c=0;c<4;c++)if(a[k+c]!==b[k+c-4*span*(span*5+1)])diff++;
      if(a[k] || a[k+2] || a[k+3])coverage++;
    }
    expect(coverage).toBeGreaterThan(100);
    expect(diff).toBe(0);
  });
  it("can veto a contradictory framed tag but never invents one from a map label",()=>{
    const subject=recognize(new Uint8Array(96*54*4),96,54,[]);
    const bridge={...subject,landmark:{name:"Footbridge",score:.964}};
    const frame={name:"步行桥",hits:4};
    expect(photoSubject(bridge,{...frame,name:"章鱼"}).landmark).toBeUndefined();
    expect(photoSubject(bridge,frame)).toEqual(bridge);
    expect(photoSubject(subject,frame).landmark).toBeUndefined();
    expect(photoSubject(bridge)).toEqual(bridge);
  });
  it("derives a scene from local frames and aligns repeat shots before comparing features",()=>{
    const w=96,h=54;
    const a=new Uint8ClampedArray(w*h*4),b=a.slice();
    for(let i=0;i<w*h;i++){
      a.set(i<w*18?[42,104,204,255]:[35,80+i%13*9,42,255],i*4);
    }
    expect(palette([a],w,h).sky).toBe("#2a68cc");
    expect(palette([a],w,h).cover).toBeGreaterThan(.6);
    expect(changes(a,b,w,h)).toBeUndefined();
    b.set(a.slice(0,-8),8);
    for(let i=0;i<b.length;i++) if(i%4!==3) b[i]+=10;
    expect(changes(a,b,w,h)).toBe(0);
    for(let i=26;i<35;i++) b.fill(90,i*w*4,(i+1)*w*4);
    expect(changes(a,b,w,h)).toBeGreaterThan(0);
  });

  it("edits a draft without mutating existing districts or their collision field",()=>{
    const spec=outline("a tranquil valley",451).spec as Atlas;
    const before=address(spec);
    const plan=remodel(spec.design,"增加树林和高楼，拓宽街道，开一条小河")!;
    expect(plan.cover).toBe(.97);
    expect(plan.street).toBe(1);
    expect(plan.water).toBe(.46);
    expect(plan.motifs.some(m=>m.family==="city")).toBe(true);
    expect(recipe(address({...spec,design:plan}))?.design).toEqual(plan);
    expect(address(spec)).toBe(before);
    expect(remodel(plan,"不要增加树木")).toBeUndefined();
  });

  it("traverses a second district without replacing the first one or its collision map",()=>{
    const world=outline("竹林，穿过云海进入水晶之城",211);
    const id=address(world.spec);
    const a=recipe(id) as Atlas;
    expect(a.design.next).toBeDefined();
    const edit=remodel(a.design,"降低山势，增加树林，云海彼岸拓宽街道，减少森林")!;
    expect(edit.relief).toBe(.02);
    expect(edit.cover).toBe(.97);
    expect(edit.next).toMatchObject({street:1,cover:.06});
    const other={...a.design.motifs[0],name:"意象 A",asset:"f".repeat(64)};
    const test={...a.design,motifs:[{...other,asset:undefined}],next:{...a.design.next!,motifs:[other]}};
    expect(localSubject("去蓝色玻璃灯笼看看",test,()=>"蓝色玻璃灯笼")).toBe("去云海彼岸 意象 A看看");
    const home=tile(a,0,0);
    const far=tile(a,0,2);
    expect(far.sites[0].name).toBe(a.design.next!.motifs[0].name);
    expect(passage(a.design,0)).toBe(a.design);
    expect(passage(a.design,span*2)).toBe(a.design.next);
    expect(passage(a.design,span*1.5).water).toBeCloseTo((a.design.water+a.design.next!.water)*.5);
    for(let i=4;i<100;i++) tile(a,i,3);
    expect(tile(a,0,0).cells).toEqual(home.cells);
    expect(tile(a,0,2).blocks).toEqual(far.blocks);
    expect(design({...a.design,next:a.design})).toBeUndefined();
    expect(design({...a.design,next:{...a.design.next,motifs:[{...a.design.next!.motifs[0],asset:"invalid"}]}})).toBeUndefined();
    const asset="f".repeat(64),idx=a.design.motifs.length;
    const generated=withSurface(world,idx,asset,new Float32Array([1,1,.5]));
    expect(generated.spec.design?.motifs).toEqual(a.design.motifs);
    const saved=recipe(address(generated.spec)) as Atlas;
    expect(tile(saved,0,2).blocks.some(b=>b.group===8 && b.asset===asset)).toBe(true);
    expect(reviseSubject(generated,idx,["forest","change"]).spec.design?.next?.motifs[0].asset).toBeUndefined();
  });
  it("round trips local settings, rejects malformed art, truncation and appended data",async()=>{
    vi.stubGlobal("Blob",NodeBlob);
    try{
      const map=address(outline("a glass village in a forest",343).spec);
      const art={sky:"#ee9977",aurora:true};
      const file=await packWorld(map,8,"snow",{art,cycle:true});
      expect(await unpackWorld(file)).toEqual({map,hour:8,weather:"snow",art,regions:[],cycle:true});
      await expect(unpackWorld(file.slice(0,-1))).rejects.toThrow();
      await expect(unpackWorld(new Blob([file,"oops"]))).rejects.toThrow();
      await expect(unpackWorld(await packWorld(map,2,"snow",{art:{ink:32}}))).rejects.toThrow();
      await expect(packWorld("campus",8,"clear")).rejects.toThrow();
    }finally {vi.unstubAllGlobals();}
  });

  it("matches depth in a corner but rejects an unconstrained wall and gaps without GPS",()=>{
    const fan=(x:number,y:number,both:boolean)=>Array.from({length:25},(_,i)=>{
      const a=(i-12)*.105;
      return Math.min((5-y)/Math.cos(a),both?(4-Math.sign(a)*x)/Math.abs(Math.sin(a)):36);
    });
    const sweep=(x:number,y:number,both=true)=>({p:point(),yaw:0,range:36,ranges:fan(x,y,both)});
    const d=register(sweep(0,0),sweep(.12,-.14))!;
    const fog={...sweep(0,0),range:9};
    const empty=(range:number)=>({...sweep(0,0),ranges:Array(25).fill(range),range});
    expect(similarity(fog,empty(36))).toBe(similarity(fog,empty(55)));
    expect(similarity(fog,sweep(0,0))).toBeGreaterThan(similarity(fog,empty(36)));
    expect(d.x).toBeCloseTo(.12,1);
    expect(d.y).toBeCloseTo(-.14,1);
    expect(register(sweep(0,0,false),sweep(0,.04,false))).toBeUndefined();
    const revisits=new Revisits();
    revisits.sample(sweep(0,0),0,false);
    for(const stamp of [.05,.05,.05])expect(revisits.sample(sweep(.12,-.14),stamp,true)).toBeUndefined();
    expect(revisits.sample({...sweep(.12,-.14),p:point(9,9)},.1,true)).toBeUndefined();
    expect(revisits.sample(sweep(.12,-.14),1,true)).toBeUndefined();
    expect(revisits.sample(sweep(.12,-.14),1.05,true)).toBeUndefined();
    const closure=revisits.sample(sweep(.12,-.14),1.1,true)!;
    expect(closure.x).toBeGreaterThan(0);
    expect(closure.y).toBeLessThan(0);
    expect(Math.hypot(closure.x,closure.y)).toBeLessThanOrEqual(.080001);
    for(const stamp of [2,2.05,2.1])expect(revisits.sample(sweep(.12,-.14),stamp,true)).toBeUndefined();
    const prev=localize(undefined,0,point(1,2),point(),point(),true);
    expect(localize(prev,1,point(40,30),point(),point(),false).p).toEqual(prev.p);
  });

  it("simulates separate aircraft, fuses measured coverage and rejects unsafe launch pads",()=>{
    const w=world();
    const result=survey(w,defaults)!;
    expect(result.cells).toBeGreaterThan(0);
    expect(result.separation).toBeGreaterThanOrEqual(3);
    expect(result.tracks[0].length).toBe(result.tracks[1].length);
    for(const route of result.tracks) expect(dist(route[0],route.at(-1)!)).toBeLessThan(.6);
    w.field.cells.fill(36);
    expect(survey(w,defaults)).toBeUndefined();
  });

  it("uses visual balance and closing rate without turning on a clear straight route",()=>{
    const open=Array(25).fill(36);
    const scan=open.map((v,i)=>Math.abs(i-12)<3?6:v);
    const frame={confidence:1,detail:.4,balance:.48};
    const right=navigate(scan,0,5,frame)!;
    const left=navigate(scan,0,5,{...frame,balance:-.48})!;
    expect(right.turn).toBeCloseTo(-left.turn,6);
    expect(Math.abs(right.turn)).toBeGreaterThan(.001);
    expect(navigate(scan,0,5,{...frame,confidence:0})!.turn).toBe(0);
    expect(navigate(scan,0,5,{closing:8})!.throttle).toBeLessThan(navigate(scan,0,5)!.throttle);
    expect(navigate(open,0,5,frame)).toEqual({turn:0,throttle:1});
    expect(navigate(scan,0,5,{detail:NaN})).toBeUndefined();
  });
});

describe("open worlds",()=>{
  // A structure and a material combination absent from the built-in drafts.
  const score={
    title:"潮汐钟",sky:"#45678a",horizon:"#ebc691",ground:"#496377",accent:"#ffa258",
    water:.29,relief:.31,cover:.24,
    motifs:[
      {name:"钟摆",lift:12,float:1,rare:true,parts:[["box",0,0,0,9,6,3,"#ee7341",0,"metal"]]},
      {name:"波纹",anchor:4,parts:[["drum",0,0,0,3,3,2,"#26e2ac",0,"light",12,2,0,.4,30,30,.4]]},
    ],
  };
  const atlas=():Atlas=>({seed:314,density:2,design:design(score)!});
  it("preserves several named objects, their own colours and the surrounding habitat",()=>{
    const plan=outline("夕阳下的海边小镇，有一座白色红顶灯塔、蓝色风车和松林",85);
    const scene=plan.spec.design!;
    expect(scene.motifs.map(m=>m.name)).toEqual(["灯塔","风车","灯笼客栈","落光树"]);
    for(const m of scene.motifs.slice(0,2)){
      const [shaft]=m.parts.filter(part=>part[0]==="taper");
      expect(shaft[3]).toBe(0);
      expect(shaft[6]).toBeGreaterThanOrEqual(17.56);
      expect(shaft[10]).toBeUndefined();
    }
    expect(scene.motifs[0].parts[0][7]).toBe("#fff9ec");
    expect(scene.motifs[0].parts[3][7]).toBe("#ec5953");
    expect(scene.motifs[1].parts[0][7]).toBe("#5d9ee4");
    expect(plan.subjects?.slice(0,2)).toEqual(["一座白色红顶灯塔","蓝色风车"]);
    expect(scene.water).toBeGreaterThan(.5);
    expect(scene.cover).toBeGreaterThan(.8);
    expect(plan.hour).toBe(17.8);
    expect(outline("a red lighthouse").spec.design?.motifs.map(m=>m.name)).toEqual(["Beacon"]);
  });
  it("keeps the first landmark ahead of later props and applies masonry to the district",()=>{
    const coast=outline("生成一座午后的海边城市，有白色灯塔、红砖建筑、街边树木和宽底陶碗",245);
    const motifs=coast.spec.design!.motifs;
    expect(motifs.map(m=>m.name)).toEqual(["灯塔","陶碗","云端街区","落光树"]);
    expect(coast.subjects?.slice(0,3)).toEqual(["白色灯塔","宽底陶碗","红砖建筑"]);
    expect(motifs[2].parts[0][9]).toBe("brick");
    expect(outline("red brick buildings",245).spec.design?.motifs[0].family).toBe("city");
    expect(outline("蓝色花瓶和白色灯塔",245).spec.design?.motifs[0].contour).toBe("vessel");
    expect(outline("木屋",245).spec.design?.motifs[0].parts[0][9]).toBe("wood");
    expect(outline("red brick houses",245).spec.design?.motifs).toHaveLength(1);
    expect(recipe(address(coast.spec))?.design).toEqual(coast.spec.design);
  });
  it("hands unrelated unfamiliar objects to the local generator without embedding prompts in links",()=>{
    const plan=outline("琥珀色的机械蜻蜓、玻璃沙漏和一台铜制留声机",413);
    expect(plan.subjects).toEqual(["琥珀色的机械蜻蜓","玻璃沙漏","一台铜制留声机"]);
    expect(address(plan.spec)).not.toContain("机械蜻蜓");
    expect(recipe(address(plan.spec))?.design).toEqual(plan.spec.design);
  });
  it("restores only the edited subject's shape and clearance until regenerated",()=>{
    const a=outline("生成一片漂浮在云海中的沙漠浮岛，有蓝色水晶海马和一个星环拱门",306);
    const i=a.subjects!.indexOf("蓝色水晶海马");
    expect(i).toBeGreaterThanOrEqual(0);
    const j=i===0?1:0, size=new Float32Array([1,1,1]);
    const built=withSurface(withSurface(a,i,"a".repeat(64),size),j,"b".repeat(64),size);
    const edited=reviseSubject(built,i,built.subjects!.map((s,k)=>k===i?"银色小鲸":s));
    expect(edited.spec.design!.motifs[i].parts).toEqual(a.spec.design!.motifs[i].parts);
    expect(edited.spec.design!.motifs[i].asset).toBeUndefined();
    expect(edited.spec.design!.motifs[j].asset).toBe("b".repeat(64));
  });
  it("keeps broadleaf stands and their collision field on revisiting a blossom valley",()=>{
    const a=outline("春日樱花森林与村庄",279).spec as Atlas;
    const b=recipe(address(a)) as Atlas;
    expect(b.design.broadleaf).toBe(true);
    let forks=0;
    for(let x=-2;x<=2;x++){
      const t=tile(b,x,0);
      expect(t.cells).toEqual(tile(a,x,0).cells);
      expect(t.blocks.length).toBeLessThanOrEqual(512);
      const trees=t.blocks.filter(v=>v.group===-1);
      expect(trees.some(v=>v.finish==="leaf" && v.form==="cone")).toBe(false);
      forks+=trees.filter(v=>v.fork).length;
    }
    expect(forks).toBeGreaterThan(0);
  });
  it("includes an initial local landmark before two named visits or asks for clarification",()=>{
    const a=outline("极光下的音乐世界，琴键长阶、金色热气球与一台铜制留声机",661);
    const i=a.subjects!.indexOf("一台铜制留声机");
    const spec=withSurface(a,i,"b".repeat(64),new Float32Array([1,1,1])).spec;
    const w=build(spec).world,p=new Pilot(w,{...defaults,zh:true});
    const prompt="先去铜制留声机，再去琴键长阶和热气球看看，最后回来";
    const words=localSubject(prompt,spec.design!,()=>a.subjects![i]);
    const job=request(w,p.s,p.c,words);
    expect(job.cmd?.kind==="go" && job.cmd.stops.map(q=>q.name)).toEqual(
      [spec.design!.motifs[i].name,"琴键长阶","热气球"]);
    expect(request(w,p.s,p.c,prompt).cmd).toBeUndefined();
  });
  it("keeps unfamiliar nouns separate from a setting and resolves consecutive visits",()=>{
    let draft=outline("樱花村庄里有蓝色玻璃沙漏和一只银色千纸鹤",306);
    const labels=new Map<string,string>();
    const names=["蓝色玻璃沙漏","一只银色千纸鹤"].map((name,k)=>{
      const i=draft.subjects!.indexOf(name);
      expect(i).toBeGreaterThanOrEqual(0);
      const id=String(k).repeat(64);
      draft=withSurface(draft,i,id,new Float32Array([1,1,1]));
      labels.set(id,name);
      return draft.spec.design!.motifs[i].name;
    });
    const scene=draft.spec.design!;
    expect(scene.foliage).toBe("#ffb6ce");
    expect(recipe(address(draft.spec))?.design?.foliage).toBe(scene.foliage);
    expect(address(draft.spec)).not.toContain("沙漏");
    expect(localSubject("去蓝色玻璃沙漏和银色千纸鹤看看，再回来",scene,id=>labels.get(id)))
      .toBe("去"+names.join("和")+"看看，再回来");
    expect(localSubject("去蓝色玻璃沙漏店",scene,id=>labels.get(id))).toBe("去蓝色玻璃沙漏店");
    expect(outline("秋天的枫林",306).spec.design?.foliage).toBe("#ed6826");
    expect(outline("紫色的森林",306).spec.design?.foliage).toBe("#b099fa");
  });
  it("preserves a new subject alongside a familiar silhouette without creating a second ocean",()=>{
    const draft=outline("暮色下的浮岛，倒悬的宫殿、琥珀机械蜻蜓和木风车",113);
    const i=draft.subjects!.indexOf("琥珀机械蜻蜓");
    expect(i).toBeGreaterThan(0);
    expect(draft.spec.design!.motifs[i]).toMatchObject({island:true});
    expect(draft.spec.design!.motifs[i].inverted).toBeUndefined();
    expect(address(draft.spec)).not.toContain("蜻蜓");
    const plan=withSurface(draft,i,"a".repeat(64),new Float32Array([1,1,1])).spec.design!;
    expect(localSubject("去琥珀机械蜻蜓看看，再回来",plan,()=>draft.subjects![i]))
      .toBe("去"+plan.motifs[i].name+"看看，再回来");
    expect(localSubject("去返航",plan,()=>"返航")).toBe("去返航");
    expect(localSubject("go to goldfinch",plan,()=>"gold")).toBe("go to goldfinch");
    expect(sketch("floating islands in a sea of clouds",113)).toMatchObject({cloudSea:true,water:0});
  });
  it("ties moving water to its source across district changes and saved addresses",()=>{
    const w=outline("mountain village through the clouds into a floating city of stained glass spires and waterfalls",644);
    const a=recipe(address(w.spec)) as Atlas;
    expect(a.design.next?.motifs).toHaveLength(1);
    expect(a.design.next?.motifs[0]).toMatchObject({family:"city",island:true,cascade:1});
    expect(tile(a,0,0).blocks.some(b=>b.flow)).toBe(false);
    const far=tile(a,0,2);
    const flows=far.blocks.filter(b=>b.flow);
    expect(flows.length).toBeGreaterThanOrEqual(5);
    expect(far.blocks.some(b=>b.form==="cone" && b.finish==="glass")).toBe(true);
    expect(flows.every(b=>b.z===0 && b.flow===1 && b.wave>0)).toBe(true);
    expect(tile(recipe(address(w.spec)) as Atlas,0,2).blocks).toEqual(far.blocks);
    for(const text of ["飘浮的水晶城市和倒流的瀑布","森林深处的逆流瀑布"]){
      const id=address(outline(text,821).spec);
      const waters=tile(recipe(id) as Atlas,0,0).blocks.filter(b=>b.flow);
      expect(waters.length).toBeGreaterThan(0);
      expect(waters.every(b=>b.flow===-1)).toBe(true);
    }
  });
  it("retains completed subjects after interruption and resumes only missing ones",async()=>{
    const plan={spec:atlas(),weather:"clear",hour:12,local:true,subjects:["pendulum","rings"]};
    const calls:string[]=[];
    let saved:Parameters<typeof completeScene>[0]=plan;
    const cancel=new AbortController();
    const build:NonNullable<Parameters<typeof completeScene>[3]>=async(draft,i,words)=>{
      calls.push(words);
      if(i===1 && calls.length===2) cancel.abort();
      return withSurface(draft,i,(i?"b":"a").repeat(64),new Float32Array([2,1,1]));
    };
    await expect(completeScene(plan,cancel.signal,draft=>{saved=draft;},build)).rejects.toThrow("cancelled");
    expect(saved.spec.design!.motifs.map(m=>!!m.asset)).toEqual([true,false]);
    const done=await completeScene(saved,new AbortController().signal,()=>{},build);
    expect(done.spec.design!.motifs.every(m=>m.asset)).toBe(true);
    expect(calls).toEqual(["pendulum","rings","rings"]);
  });
  it("keeps the village, both window elevations and afternoon sun in a forest prompt",()=>{
    const concept=outline("A riverside village in an alpine forest in the afternoon",284);
    expect(concept.hour).toBe(16.5);
    expect(climate("noon").hour).toBe(12);
    const a=concept.spec as Atlas;
    expect(a.design.title).toBe("Lantern inn");
    expect(a.design.motifs.some(m=>m.name==="Canopy")).toBe(true);
    const windows=tile(a,0,0).blocks.filter(b=>b.group===0 && b.finish==="glass");
    expect(windows.some(b=>b.y>35)).toBe(true);
    expect(windows.some(b=>b.y<27)).toBe(true);
    for(const side of [-1,1]) expect(windows.some(b=>b.x*side>7)).toBe(true);
    expect(recipe(address(a))?.design).toEqual(a.design);
  });
  it("drains the last burst of cloud video before closing without reconnecting",async()=>{
    vi.useFakeTimers();
    const g=new Genie(), drawImage=vi.fn(),close=vi.fn();
    const ctx={clearRect:vi.fn(),drawImage};
    const canvas={width:640,height:360,getContext:()=>ctx,toDataURL:()=>"data:,demo"} as unknown as HTMLCanvasElement;
    const packet=new Blob(["frame"]);
    const client={readyState:1,send:vi.fn(),close:vi.fn(),
      onmessage:vi.fn<({data}:{data:Blob})=>void>(),onclose:vi.fn<({code}:{code:number})=>void>()};
    const sockets=vi.fn(function(){return client;});
    try{
      vi.stubGlobal("document",{hidden:false,addEventListener:vi.fn(),removeEventListener:vi.fn(),createElement:()=>canvas});
      vi.stubGlobal("window",globalThis);
      vi.stubGlobal("WebSocket",sockets);
      vi.stubGlobal("createImageBitmap",async()=>({width:640,height:360,close}));
      g.screen=canvas;
      const p=new Pilot(world(),defaults);
      p.s.armed=true;
      g.start("quiet lake");
      g.update(p.s,canvas,true);
      expect(drawImage).toHaveBeenCalledTimes(1); // Captured the reference.
      drawImage.mockClear();
      for(let i=0;i<6;i++) client.onmessage({data:packet});
      client.readyState=3;
      client.onclose({code:1000});
      await vi.advanceTimersByTimeAsync(650);
      expect(g.state).toBe("ended");
      expect(close).toHaveBeenCalledTimes(6);
      expect(drawImage).toHaveBeenCalledTimes(6);
      g.update(p.s,canvas,true);
      expect(sockets).toHaveBeenCalledTimes(1);
      expect(vi.getTimerCount()).toBe(0);
    }finally{g.stop();vi.unstubAllGlobals();vi.useRealTimers();}
  });

  it("keeps the ground projection of each ridge triangle facing up at both detail levels",()=>{
    for(const far of [false,true]) for(const spatial of [false,true,"basins"] as const) for(let i=0;i<10;i++){
      const variant=spatial?96+i:i;
      const rock=ridge(far,variant,false,false,spatial),p=rock.getAttribute("position"),index=rock.getIndex()!.array;
      let min=Infinity;
      for(let i=0;i<index.length;i+=3){
        const a=index[i],b=index[i+1],c=index[i+2];
        const area=(p.getZ(b)-p.getZ(a))*(p.getX(c)-p.getX(a))-
          (p.getX(b)-p.getX(a))*(p.getZ(c)-p.getZ(a));
        min=Math.min(min,area);
      }
      expect(min).toBeGreaterThan(0);
      expect(p.array.every(Number.isFinite)).toBe(true);
      rock.dispose();
    }
  });

  it("adds riparian cover without planting across the corridor or resampling saved worlds",()=>{
    const plan=sketch("forest by the river and a village",195);
    const atlas={design:plan,seed:195,density:2};
    const prior={...atlas,design:design({...plan,habitat:undefined})!};
    expect(recipe(address(prior))?.design?.habitat).toBeUndefined();
    let added=0,old=0;
    for(let i=-2;i<=2;i++) for(let j=-1;j<=1;j++){
      const t=tile(atlas,i,j);
      old+=tile(prior,i,j).blocks.filter(b=>b.sapling).length;
      for(const b of t.blocks) if(b.sapling){
        added++;
        expect(Math.abs(b.x-t.x)).toBeGreaterThanOrEqual(9);
        expect(elevation(atlas,b.x,b.y,.15)).toBeGreaterThanOrEqual(b.z+b.h-.001);
      }
    }
    expect(added).toBeGreaterThan(1.35*old);
  });

  it("carries the identical land, ice and forest boundaries through a save and a sector seam",()=>{
    const a=outline("晚霞下的雪山",164).spec as Atlas;
    const b=recipe(address(a)) as Atlas;
    expect(b.design.wilderness).toBe(true);
    const west=tile(a,-1,-1).terrain!,east=tile(b,0,-1).terrain!,north=tile(a,-1,0).terrain!;
    for(const channel of ["height","channel","canopy","snow","ice","normal"] as const){
      const stride=channel==="normal"?3:1;
      for(let n=0;n<width;n++)for(let k=0;k<stride;k++){
        expect(west[channel][((n+1)*width-1)*stride+k]).toBe(east[channel][n*width*stride+k]);
        expect(west[channel][((width-1)*width+n)*stride+k]).toBe(north[channel][n*stride+k]);
      }
    }
    expect(tile(a,0,0).terrain!.height).toEqual(tile(b,0,0).terrain!.height);
    expect(elevation(a,0,0,1)).toBe(0);
    expect(tile({...a,design:{...a.design,landform:undefined}},0,0).terrain).toBeUndefined();
    expect(outline("雪山中的紫色潜水艇",164).spec.design?.wilderness).toBeUndefined();
    const flatter=remodel(a.design,"降低山势，移除河流")!;
    expect(flatter.landform).toBeLessThan(a.design.landform!);
    expect(tile({...a,design:flatter},0,0).terrain!.channel.every(x=>x>3)).toBe(true);
    const village=remodel(a.design,"添加房屋")!;
    expect(village.wilderness).toBeUndefined();
    expect(village.motifs.map(m=>m.family)).toEqual(["village"]);
  });
  it("obstructs below-ground rays and keeps rooted groves off the channel in independent biomes",()=>{
    for(const prompt of ["夏日的绿色丘陵","红岩峡谷","原始森林里的山谷","雪山"]){
      const a=outline(prompt,711).spec as Atlas;
      let trees=0;
      for(let j=-1;j<=1;j++){
        const t=tile(a,1,j),h=t.terrain!;
        expect(Math.max(...h.height)).toBeGreaterThan(10);
        expect(t.blocks.length).toBeLessThanOrEqual(512);
        for(let k=0;k<95;k+=7){
          const u=k+.23,v=95-k+.17;
          const level=sampleGrid(h.height,u,v);
          expect(elevation(a,t.x-48+u,t.y-48+v,0,.1)+1e-5).toBeGreaterThanOrEqual(level);
        }
        for(const b of t.blocks)if(b.finish==="wood"){
          trees++;
          const x=b.x-t.x+48,y=b.y-t.y+48;
          expect(Math.abs(sampleGrid(h.channel,x,y))).toBeGreaterThanOrEqual(2.5);
          expect(b.z).toBeLessThanOrEqual(sampleGrid(h.height,x,y)+1e-5);
        }
      }
      expect(trees>0).toBe(prompt!=="红岩峡谷");
    }
  });
  it("uses neighbouring cover at several distances, without requiring the missing site",()=>{
    for(let i=0;i<7;i++){
      // Remove the inner 3 by 3. The network still sees the two outer rings.
      const signal=Array(21).fill(0);
      signal[3*i+1]=signal[3*i+2]=1;
      for(const model of [ecology.land,ecology.regional]){
        const scores=model.predict(signal);
        expect(scores.indexOf(Math.max(...scores))).toBe(i);
      }
      const connected=ecology.topology.predict([...signal,...Array(28).fill(0)]);
      expect(connected.indexOf(Math.max(...connected))).toBe(i);
    }
  });
  it("distinguishes a continuing line of trees from disconnected corners at identical density",()=>{
    const grid=new Uint8Array(48*48).fill(1),p=24*48+24;
    grid.fill(0,24*48,25*48);
    const line=landFeatures(grid,24,24,true);
    grid[p]=6;
    expect(landFeatures(grid,24,24,true)).toEqual(line);
    grid[p-1]=grid[p+1]=1;
    grid[p-49]=grid[p+47]=0;
    const corners=landFeatures(grid,24,24,true);
    expect(line.slice(0,21)).toEqual(corners.slice(0,21));
    expect(line[28]).toBe(.25);
    expect(corners[28]).toBe(0);
    const through=ecology.topology.predict(line),apart=ecology.topology.predict(corners);
    expect(through[0]).toBeGreaterThan(through[1]);
    expect(apart[0]).toBeLessThan(apart[1]);
  });
  it("matches quantized land probabilities for full and masked neighbourhoods",()=>{
    const grid=Uint8Array.from({length:48*48},(_,k)=>{
      const i=Math.floor(k/48),j=k%48;
      return (i*11+j*3+Math.floor(i*j/7))%7;
    });
    const probs=distribution(grid,24,24);
    expect(probs.reduce((a,b)=>a+b)).toBeCloseTo(1,10);
    expect(probs[5]).toBeCloseTo(.75369531,5);
    grid[24*48+24]=255;
    expect(distribution(grid,24,24)).toEqual(probs);
    const missing=grid.slice();
    for(let i=23;i<=25;i++)missing.fill(255,i*48+21,i*48+33);
    const before=missing.slice();
    expect(distribution(missing,24,24)[6]).toBeCloseTo(.351816,5);
    expect(missing).toEqual(before);
    expect(distribution(missing.fill(255),24,24)).toEqual(Array(7).fill(1/7));
    grid.fill(255,24*48+24,24*48+35);
    expect(distribution(grid,24,24)[5]).toBeCloseTo(.75736177,5);
  });
  it("reports the actual launch veto even in a wet forest",()=>{
    const a=outline("赤道的热带雨林",555).spec as Atlas;
    const sample=habitatAt(a,0,0)!;
    expect(sample.site).toMatchObject({veto:"launch",chance:0});
    const html=renderToStaticMarkup(createElement(Habitat,{zh:true,sample}));
    expect(html).toContain("起降通道需要留空");
    expect(html).toContain("邻近地表推测");
    expect(habitatAt({...a,design:{...a.design,ecotone:undefined}},0,0)).toBeUndefined();
  });
  it("blends both land distributions across a crossing, including the sector edge",()=>{
    const a=outline("森林穿过云海进入城市",786).spec as Atlas;
    expect(a.design.ecotone && a.design.next?.ecotone).toBe(true);
    const saved=recipe(address(a)) as Atlas;
    for(const y of [span,span*1.5,span*2]){
      const north=localCover(a,14,y+.001)!,south=localCover(saved,14,y-.001)!;
      expect(Object.values(north).reduce((s,v)=>s+v)).toBeCloseTo(1,7);
      for(const k of Object.keys(north) as (keyof typeof north)[]){
        expect(Math.abs(north[k]-south[k])).toBeLessThan(.0003);
      }
    }
  });
  it("rejects unsupported roots behind a flat approach and transports snow downhill",()=>{
    const area=tile(outline("赤道的森林",314).spec as Atlas,0,0).terrain!;
    const heights=new Float32Array(width*width),channel=heights.slice().fill(10);
    const ground={...area,height:heights,channel,fields:heights.slice()};
    expect(rootSite(ground,48,48).veto).toBeUndefined();
    heights[24*width+23]=3;
    expect(rootSite(ground,48,48).veto).toBe("slope");
    heights.fill(0);
    channel.fill(-1);
    expect(rootSite(ground,48,48).veto).toBe("water");
    expect(snowFlux(0,1,2)).toBeCloseTo(0);
    expect(snowFlux(6,1,2)).toBeGreaterThan(0);
    expect(snowFlux(6,1,2)+snowFlux(-6,2,1)).toBe(0);
    expect(4*snowFlux(20,1,2)).toBeLessThanOrEqual(1);
  });
  it("keeps old layouts separate from connectivity predictions across visits and saves",()=>{
    const a=outline("赤道的森林",212).spec as Atlas;
    expect(a.design.topology).toBe(true);
    expect(a.design.ecotone).toBe(true);
    const legacy={...a,design:{...a.design,ecotone:undefined}};
    expect(recipe(address(legacy))?.design?.ecotone).toBeUndefined();
    expect(tile(recipe(address(legacy)) as Atlas,0,1).cells).toEqual(tile(legacy,0,1).cells);
    const old={...a,design:{...a.design,topology:undefined}};
    expect(recipe(address(old))?.design?.topology).toBeUndefined();
    const weights=a.design.region!,lat=a.design.earth![0];
    const before=landUse(a.seed,weights,-120,96,lat);
    const connected=landUse(a.seed,weights,-120,96,lat,true);
    expect(connected).not.toEqual(before);
    expect(landUse(a.seed,weights,-120,96,lat)).toEqual(before);
    const saved=recipe(address(a)) as Atlas;
    expect(saved.design.topology).toBe(true);
    expect(tile(saved,-1,1).blocks).toEqual(tile(a,-1,1).blocks);
  });

  it("keeps connected sea offshore, trees on land and cultivated rows outside the channel",()=>{
    const coast=outline("清晨的海岸",442).spec as Atlas;
    const farms=outline("沿着河流穿过农田",112).spec as Atlas;
    expect(coast.design.coast).toBe("shore");
    expect(farms.design.crops).toBe(true);
    const saved=recipe(address(farms)) as Atlas;
    let trees=0,crops=0;
    for(const j of [-5,-2,0,1,4,11]){
      const sea=tile(coast,-2,j);
      expect(sea.blocks).toHaveLength(0);
      expect(Math.max(...sea.terrain!.height)).toBe(0);
      const shore=tile(coast,0,j);
      for(const b of shore.blocks) {
        expect(sampleGrid(shore.terrain!.channel,b.x-shore.x+48,b.y-shore.y+48)).toBeGreaterThanOrEqual(6);
        trees++;
      }
      const field=tile(farms,0,j);
      const h=field.terrain!;
      crops+=h.fields.filter(v=>v>.65).length;
      expect(tile(saved,0,j).blocks).toEqual(field.blocks);
      expect(tile(saved,0,j).terrain!.fields).toEqual(h.fields);
      for(const b of field.blocks){
        expect(sampleGrid(h.fields,b.x-field.x+48,b.y-field.y+48)).toBeLessThanOrEqual(.46);
      }
      for(let k=0;k<h.channel.length;k++){
        if(Math.abs(h.channel[k])<3)expect(h.fields[k]).toBe(0);
      }
    }
    expect(trees).toBeGreaterThan(0);
    expect(crops).toBeGreaterThan(0);
  });
  it("retains the intended habitat under qualifiers without suppressing real subjects",()=>{
    for(const p of ["一片茂密的森林","我想飞到云雾缭绕的连绵群山深处","a winding river through a deep glacial valley"]){
      const a=outline(p,12).spec as Atlas;
      expect(a.design.wilderness).toBe(true);
      expect(tile(a,0,0).terrain).toBeDefined();
      expect(tile(a,0,8).terrain).toBeDefined();
    }
    const house=outline("秋天的山谷里有小木屋",12).spec as Atlas;
    expect(tile(house,0,0).sites.length).toBeGreaterThan(0);
    expect(tile(house,0,2).terrain).toBeDefined();
    const desert=outline("火星峡谷",12).spec as Atlas;
    expect(tile(desert,-2,4).blocks).toHaveLength(0);
    const school=outline("灯光温暖的教室",13).spec;
    expect(school.design).toBeUndefined();
    expect(build(school).world.indoor).toBe(true);
    const room=outline("晴朗的卧室",12).spec;
    expect(recipe(address(room))).toEqual(room);
    expect(build(room).world.places.some(p=>p.name==="床")).toBe(true);
    expect(outline("森林里的漂浮教室",13).spec.design).toBeDefined();
  });
  it("keeps human-scale classrooms usable and separates occupancy from furnishings",()=>{
    const interior=(words:string)=>{
      const spec=outline(words,387).spec;
      expect(recipe(address(spec))).toEqual(spec);
      const w=build(spec).world;
      expect(w.indoor).toBe(true);
      return w;
    };
    const school=interior("一间没有人的教室");
    expect(school.actors).toHaveLength(0);
    expect(height(school.field,3.6,-8.4,.1)).toBeCloseTo(.76,1);
    for(let y=-12;y<=15;y++)expect(height(school.field,0,y,1.2)).toBe(0);
    const bare=interior("教室里没有桌椅");
    expect(height(bare.field,3.6,-8.4,.1)).toBe(0);
    expect(bare.actors).toHaveLength(1);
    expect(interior("a vacant bedroom").places.some(p=>p.en==="Bed")).toBe(true);
    expect(interior("empty room").actors).toHaveLength(0);
    expect(recipe("dream.class.natural.125.2.empty.desks")).toBeUndefined();
    expect(recipe("dream.fields.natural.125.2.vacant")).toBeUndefined();
  });
  it("applies negative lists before interpreting the remaining scenery",()=>{
    expect(describeScene("生成一片湿润的山谷，不要出现建筑")).toBe(true);
    expect(describeScene("不要生成一片湿润的山谷")).toBe(false);
    expect(describeScene("生成一片山谷，不要起飞")).toBe(false);
    for(const prompt of ["山谷里不要建筑，不要树木，不要有河流","雪山，不要出现树木和河流",
      "a valley with no trees or rivers","a meadow without houses, trees or streams"]){
      const a=outline(prompt,22).spec as Atlas;
      expect(a.design).toMatchObject({water:0,cover:0,wilderness:true});
      expect(a.design.motifs.some(m=>m.family==="village" || m.family==="city")).toBe(false);
      for(const j of [-2,0,4]){
        const area=tile(a,0,j);
        expect(area.blocks.some(b=>b.sapling)).toBe(false);
        expect(area.terrain!.channel.every(v=>v>3)).toBe(true);
      }
    }
    const clear=outline("雪山，不要下雪",22);
    expect(clear.weather).toBe("clear");
    expect(clear.spec.design).toMatchObject({wilderness:true,snowpack:.98});
    const wet=outline("雨林，不要建筑",12).spec as Atlas;
    expect(wet.design.wilderness).toBe(true);
    expect(tile(wet,0,1).blocks.some(b=>b.sapling)).toBe(true);
    const house=outline("没有树木的村庄",12).spec as Atlas;
    expect(house.design.motifs.some(m=>m.family==="village")).toBe(true);
  });
  it("does not infer missing trees or snow from a request to exclude them",()=>{
    for(const words of ["没有树的山谷","a treeless mountain valley without snow","a quiet valley without trees"]){
      const world=outline(words,261).spec as Atlas;
      expect(world.design.wilderness).toBe(true);
      expect(world.design.snowpack).toBeUndefined();
      expect(world.design.cover).toBe(0);
      const saved=recipe(address(world)) as Atlas;
      for(const j of [0,5,-8]){
        const area=tile(saved,0,j);
        expect(area.blocks).toHaveLength(0);
        expect(area.terrain!.canopy.some(Boolean)).toBe(false);
      }
    }
  });

  it("keeps the meandering river descending across sectors, including the launch area",()=>{
    for(const seed of [164,711,1919]){
      const a=outline("雪山",seed).spec as Atlas;
      let previous=Infinity;
      for(let y=-250;y<=250;y++){
        const x=valley(seed,y)-5*Math.sin(y*.042)-14;
        const ground=(u:number)=>{
          const t=tile(a,Math.round(u/96),Math.round(y/96));
          return sampleGrid(t.terrain!.height,u-t.x+48,y-t.y+48);
        };
        const level=ground(x);
        expect(level).toBeLessThan(previous);
        expect(Math.min(ground(x-6),ground(x+6))).toBeGreaterThan(level);
        previous=level;
      }
    }
  });
  it("shares one solar direction across hemispheres, lighting and airborne visibility",()=>{
    const northern=outline("北纬60度的冬季山谷",611);
    const southern=outline("南纬60度的冬季山谷",611);
    for(const [spec,latitude] of [[northern.spec,60],[southern.spec,-60]] as const){
      expect(spec.design?.earth).toEqual([latitude,3,.56]);
      const a=recipe(address(spec)) as Atlas;
      const e=a.design.earth!;
      const sun=solar(12,new Vector3(),e);
      expect(sun.z*latitude).toBeGreaterThan(0);
      expect(sun.y).toBeCloseTo(Math.sin(6.56*Math.PI/180),4);
      const pilot=new Pilot(build(spec).world,{...defaults,hour:12,cycle:false});
      pilot.sense();
      expect(pilot.s.light).toBeCloseTo(sunlight(e,12).light);
      expect(twilight(e,18)).toBeLessThan(16);
      expect(sunlight(e,twilight(e,18)).up).toBeCloseTo(0);
      expect(design({...a.design,earth:[94,3,.5]})).toBeUndefined();
      expect(design({...a.design,earth:[latitude,2,-1]})).toBeUndefined();
    }
    expect(sunlight(geography("76°N summer hills").earth,0).up).toBeGreaterThan(0);
    expect(sunlight(geography("南极的冬天").earth,12).up).toBeLessThan(0);
    expect(sunlight([0,0,.5],12).up).toBeCloseTo(1);
    expect(outline("一片漂浮的童话岛屿",42).spec.design?.earth).toBeUndefined();
  });
  it("reverses sunny slopes, differentiates wet banks and discourages exposed snow",()=>{
    for(const latitude of [46,-46]){
      const earth:Earth=[latitude,0,.55],energy=exposure(earth);
      const sun=energy(0,-Math.sign(latitude)*.6,.8);
      const shade=energy(0,Math.sign(latitude)*.6,.8);
      expect(sun).toBeGreaterThan(shade);
      const slope=(light:number,wind:number,water:number)=>habitat(earth,light,.3,wind,0,water);
      expect(slope(shade,0,80).retention).toBeGreaterThan(slope(sun,0,80).retention);
      expect(slope(.5,-1,80).retention).toBeGreaterThan(slope(.5,1,80).retention);
      expect(slope(.5,0,6).wet).toBeGreaterThan(slope(.5,0,80).wet);
    }
    const trees=(lat:number,wet:number)=>habitat([lat,0,wet],.6,.2,0,0,50).trees;
    expect(trees(76,.94)).toBeLessThan(trees(15,.94));
    expect(trees(30,.09)).toBeLessThan(trees(30,.94));
  });
  it("keeps humid forests out of polar terrain, desert interiors and the return corridor",()=>{
    const draft=(text:string)=>outline(text,305).spec as Atlas;
    for(const words of ["赤道的热带雨林","a tropical rainforest","森林"]){
      const a=draft(words);
      if(words!=="森林")expect(a.design.broadleaf).toBe(true);
      const trees=tile(a,0,0).blocks.filter(b=>b.sapling);
      expect(trees.length).toBeGreaterThan(0);
      expect(trees.every(({x,y,w})=>Math.hypot(x,y)>=9+w/2 &&
        Math.hypot(Math.max(0,Math.abs(x)-3),Math.max(0,Math.abs(y)-24))>=w/2)).toBe(true);
    }
    expect(tile(draft("北极的冬天"),0,0).blocks.some(b=>b.sapling)).toBe(false);
    for(const words of ["干旱的山谷","没有河流的山谷","a valley without a river"])
      expect(draft(words).design.water).toBe(0);
    const {canopy,channel}=tile(draft("沙漠中的一条河流"),0,0).terrain!;
    expect(channel.some(c=>Math.abs(c)<2)).toBe(true);
    expect(canopy.some((v,i)=>v>.1 && Math.abs(channel[i])<14)).toBe(true);
    expect(canopy.every((v,i)=>Math.abs(channel[i])<=22 || !v)).toBe(true);
  });
  it("fills gaps at several heights in humid stands without intersecting crowns",()=>{
    const area=(text:string)=>{
      const a=outline(text,119).spec as Atlas;
      const blocks=tile(a,0,1).blocks;
      const crowns=blocks.filter(b=>b.sapling);
      expect(blocks.length).toBeLessThanOrEqual(512);
      expect(crowns.every((b,i)=>crowns.slice(i+1).every(c=>
        Math.hypot(b.x-c.x,b.y-c.y)>(b.w+c.w)*.5))).toBe(true);
      return {area:crowns.reduce((s,b)=>s+Math.PI*b.w*b.w/4,0),heights:crowns.map(b=>b.h)};
    };
    const wet=area("赤道的湿润森林"),dry=area("赤道的干旱森林");
    expect(wet.area).toBeGreaterThan(dry.area*2);
    expect(Math.max(...wet.heights)).toBeGreaterThan(Math.max(...dry.heights));
    expect(Math.min(...wet.heights)).toBeLessThan(Math.max(...wet.heights)*.4);
  });
  it("predicts greater relative depth in hollows and less forest above the tree line",()=>{
    const drift=(c:number)=>ecology.deposition.predict([.07,0,.07,c,c])[0];
    expect(drift(.35)).toBeGreaterThan(drift(-.35));
    const cover=(z:number)=>ecology.forest.predict([.1,.2,.23,.01,.03,z,.07]);
    expect(cover(-.2)[0]).toBeGreaterThan(cover(1.2)[0]);
    expect(cover(-.2)[1]).toBeLessThan(cover(1.2)[1]);
  });
  it("regenerates distinct buildings and groves from an address without changing old assemblies",()=>{
    for(const name of ["village","city","forest"]){
      const a={design:sketch(name,195),seed:195,density:3};
      const copy=recipe(address(a)) as Atlas;
      const sizes=new Set<number>();
      for(let x=-2;x<=2;x++){
        const t=tile(a,x,1),counts=new Map<number,number>();
        const again=tile(copy,x,1);
        expect(again.cells).toEqual(t.cells);
        expect(again.blocks).toEqual(t.blocks);
        for(const b of t.blocks) if(b.group===0) counts.set(b.phase,(counts.get(b.phase)??0)+1);
        for(const n of counts.values()) sizes.add(n);
        expect(t.blocks.length).toBeLessThanOrEqual(512);
      }
      expect(sizes.size).toBeGreaterThan(3);
    }
    const old=design({...score,motifs:[{name:"House",parts:[["box",0,0,0,8,7,6,"#987641"]]}]})!;
    const a={design:old,seed:195,density:3};
    const lot=tile(recipe(address(a)) as Atlas,-1,1);
    expect(lot.sites.length).toBeGreaterThan(0);
    expect(lot.blocks.filter(b=>b.group===0)).toHaveLength(lot.sites.length);
    const neural=design({...old,motifs:[{...old.motifs[0],asset:"a".repeat(64),family:"village"}]});
    expect(neural?.motifs[0].asset).toBe("a".repeat(64));
    expect(neural?.motifs[0].family).toBeUndefined();
  });
  it("keeps sunlight continuous across noon and below the horizon at night",()=>{
    const ray=(hour:number)=>solar(hour,new Vector3());
    expect(ray(6.5).x).toBeGreaterThan(0);
    expect(ray(17.5).x).toBeLessThan(0);
    expect(ray(climate("golden hour").hour!).y).toBeGreaterThan(0);
    expect(ray(22).y).toBeLessThan(0);
    expect(ray(11.999).distanceTo(ray(12.001))).toBeLessThan(.001);
    expect(ray(0).distanceTo(ray(24))).toBeLessThan(.00001);
    expect(ray(16.5).length()).toBeCloseTo(1);
  });
  it("keeps near and far vegetation and hills within the same flight bounds",()=>{
    for(const far of [false,true]){
      for(const g of [canopy(true,far),canopy(false,far),canopy(true,far,true),canopy(false,far,true),
        ridge(far,2,true),fork(far),...Array.from({length:10},(_,k)=>ridge(far,k))]){
        const v=g.getAttribute("position"),n=g.getAttribute("normal");
        let width=0,top=-1,bottom=1;
        for(let i=0;i<v.count;i++){
          width=Math.max(width,Math.hypot(v.getX(i),v.getZ(i)));
          top=Math.max(top,v.getY(i));bottom=Math.min(bottom,v.getY(i));
        }
        expect(width).toBeLessThanOrEqual(.50001);
        expect(top).toBeLessThanOrEqual(.50001);
        expect(bottom).toBeGreaterThanOrEqual(-.50001);
        expect(n.array.every(Number.isFinite)).toBe(true);
        g.dispose();
      }
    }
    const roof=gable();
    const p=roof.getAttribute("position"),edges=new Map<string,number>();
    const at=(i:number)=>[p.getX(i),p.getY(i),p.getZ(i)].join(",");
    for(let i=0;i<p.count;i+=3) for(let j=0;j<3;j++){
      const key=[at(i+j),at(i+(j+1)%3)].sort().join("/");
      edges.set(key,(edges.get(key)??0)+1);
    }
    expect(new Set(edges.values())).toEqual(new Set([2]));
    roof.dispose();
  });
  it("steers a reference from body-relative velocity and discards clipped colour samples",()=>{
    expect(direction({yaw:Math.PI/2,v:point(4,-2,0)},-.4)).toEqual(["key_w","key_d","arrow_left"]);
    expect(direction({yaw:Math.PI,v:point(.23,0,4)},.01)).toEqual([]);
    expect(swatch(new Uint8ClampedArray([0,0,0,255,20,112,164,255,255,255,255,255]))).toBe("#1470a4");
    expect(swatch(new Uint8ClampedArray(4))).toBeUndefined();
    const pixels=new Uint8ClampedArray([129,84,44,255,31,96,51,255,144,143,144,255]);
    expect(swatch(pixels,"leaf")).toBe("#1f6033");
    expect(swatch(pixels,"wood")).toBe("#81542c");
    expect(swatch(new Uint8ClampedArray([158,157,154,255]),"leaf")).toBeUndefined();
    expect(describeWorld(atlas().design)).toContain("钟摆");
  });
  function packet(){
    const bytes=new ArrayBuffer(216+4*56+24);
    new Uint8Array(bytes).set([68,68,78,82]);
    new Uint32Array(bytes,4,2).set([4,12]);
    new Float32Array(bytes,12,51).set([2,1,1,.34,.1,.25]);
    const vertices=new Float32Array(bytes,216,4*14);
    for(const [i,v] of [[-.5,-.5,-.5],[.5,-.5,-.5],[0,.5,0],[0,-.5,.5]].entries())
      vertices.set([...v,.3,.25,.4,.6,.2],i*14);
    new Uint16Array(bytes,216+4*56).set([0,1,2,0,3,1,0,2,3,1,3,2]);
    return bytes;
  }
  function neighbourhood(){
    const a=atlas(),base="c".repeat(64);
    a.design.motifs[1]={name:"lighthouse",asset:base,parts:[["box",0,0,0,18,9,9,"#123456"]]};
    const rows=new Map<string,{ids:string[];locked:boolean}>(),seeds:number[]=[];
    const calls:string[]=[],writes:{i:number;j:number;slot:number;id:string}[]=[];
    const subject="a porcelain lighthouse";
    const io:NonNullable<Parameters<typeof surfaces>[1]>={
      world:async()=>"world",
      read:async()=>({subject,bytes:packet()}),
      async candidate(prompt,seed){
        seeds.push(seed);calls.push(prompt);
        const id=seeds.length.toString(16).padStart(64,"0");
        return {id,size:new Float32Array([2,1,1]),outline:id,packet:{bytes:packet(),subject:prompt,seconds:2}};
      },
      async site([,i,j],edit){
        const key=i+","+j;
        const row=rows.get(key)??{ids:[],locked:false};
        if(edit && !row.locked){
          if(edit==="lock") row.locked=true;
          else if(!edit.signal.aborted && !row.ids[edit.slot]){
            row.ids[edit.slot]=edit.id;
            writes.push({i,j,slot:edit.slot,id:edit.id});
          }
          rows.set(key,row);
        }
        return {ids:row.ids.slice(),locked:row.locked};
      },
    };
    return {a,base,io,calls,seeds,rows,writes};
  }
  it("spaces new landmarks across seams without reinterpreting existing maps",()=>{
    const {a,base}=neighbourhood();
    a.design=design(a.design)!;
    const concept={spec:a,weather:"clear",hour:12,local:true};
    const varied=withSurface(concept,1,base,new Float32Array([2,1,1])).spec as Atlas;
    const legacy=recipe(address(a)) as Atlas;
    expect(legacy.design.motifs[1].spaced).toBeUndefined();
    const loaded=recipe(address(varied)) as Atlas;
    expect(loaded.design.motifs[1].spaced).toBe(true);
    const locations:{x:number;y:number}[]=[];
    let copies=0;
    for(let i=-6;i<=6;i++) for(let j=-6;j<=6;j++){
      copies+=tile(legacy,i,j).blocks.filter(b=>b.asset).length;
      const local=tile(loaded,i,j).blocks.filter(b=>b.asset);
      expect(local.length).toBeLessThanOrEqual(1);
      locations.push(...local);
    }
    expect(locations.length).toBeGreaterThan(12);
    expect(locations.length).toBeLessThan(copies/3);
    for(const [n,b] of locations.entries()) for(const other of locations.slice(0,n))
      expect(Math.hypot(b.x-other.x,b.y-other.y)).toBeGreaterThan(119);
    const reversed=recipe(address(varied)) as Atlas;
    const back=[];
    for(let i=6;i>=-6;i--) for(let j=6;j>=-6;j--)
      back.push(...tile(reversed,i,j).blocks.filter(b=>b.asset));
    expect(back.reverse()).toEqual(locations);
  });
  it("uses velocity and spatial seeds across opposite directions and sector seams",()=>{
    const s={p:point(),v:point(-4,0),yaw:0};
    expect(ahead(s,5)[0].i).toBeLessThan(-2);
    expect(ahead({...s,v:point()},5)[0].j).toBeGreaterThan(2);
    expect(ahead(s,80)[0].i).toBeLessThan(ahead(s,1)[0].i);
    const a=atlas(),label="a glass lighthouse";
    const east=variation(a,7,3,0,label,0);
    expect(east).toEqual(variation(a,7,3,0,label,0));
    expect(east.seed).not.toBe(variation(a,-7,3,0,label,0).seed);
    expect(east.seed).not.toBe(variation(a,7,3,1,label,0).seed);
    expect(east.subject).toContain(label);
    expect(variation(a,0,0,1,"x".repeat(240),0).subject.length).toBeLessThanOrEqual(240);
  });
  it("streams beyond sixteen assets, evicts the horizon and restores the exact local slot",async()=>{
    const {a,base,io,writes,calls,seeds}=neighbourhood();
    const bank=surfaces(a,io);
    await bank.ready;
    for(let n=0;n<45;n++){
      const p=point(n*span,0);
      await bank.prime(p,[],[]);
      bank.sweep();
      expect(await bank.advance({p,v:point(5,0),yaw:0})).toBe(true);
    }
    expect(bank.generated()).toBe(45);
    expect(new Set(seeds).size).toBe(45);
    expect(new Set(calls).size).toBeGreaterThan(4);
    expect(bank.resident()).toBeLessThan(16);
    const {i,j,slot,id}=writes[0];
    expect(bank.get(id)).toBeUndefined();
    expect(bank.get(base)).toBeDefined();
    const p=point(i*span,j*span);
    const block=tile(a,i,j).blocks.filter(b=>b.asset===base)[slot];
    const before=tile(a,i,j).cells.slice();
    await bank.prime(p,[],[]);
    expect(bank.resolve(block,i,j)).toBe(id);
    expect(bank.get(id)).toBeDefined();
    bank.dispose();
    const restored=surfaces(a,io);
    await restored.ready;
    await restored.prime(p,[],[]);
    expect(restored.resolve(block,i,j)).toBe(id);
    expect(restored.get(id)).toBeDefined();
    expect(seeds.length).toBe(45);
    expect(tile(a,i,j).cells.every((v,k)=>v===before[k])).toBe(true);
    await restored.prime(point(),[],[]);
    expect(await restored.advance({p:point(),v:point(-5,0),yaw:0})).toBe(true);
    expect(writes.at(-1)!.i).toBeLessThan(-2);
    restored.dispose();
  });
  it("rejects repeated and undersized variants and fits a rotated surface in the same bounds",async()=>{
    const {a,io,base,writes}=neighbourhood();
    a.design.motifs[1].parts[0]=["box",0,0,0,24,6,6,"#123456"];
    const bank=surfaces(a,io);
    await bank.ready;
    const pose={p:point(),v:point(5,0),yaw:0};
    await bank.prime(pose.p,[],[]);
    const block=tile(a,0,0).blocks.find(b=>b.asset===base)!;
    const turned=fit(block,new Float32Array([1,4,1]));
    expect(turned.yaw).toBeCloseTo(block.yaw+Math.PI/2);
    expect(turned.coverage).toBeCloseTo(1);
    const make=io.candidate;
    io.candidate=async(...args)=>({...await make(...args),id:base});
    expect(await bank.advance(pose)).toBe(false);
    io.candidate=async(...args)=>({...await make(...args),size:new Float32Array([.01,.01,1])});
    expect(await bank.advance(pose)).toBe(false);
    io.candidate=make;
    expect(await bank.advance(pose)).toBe(true);
    expect(writes.length).toBe(1);
    bank.dispose();
  });
  it("prefetches beyond the visible ring using a measured slow generator on first launch",async()=>{
    const {a,io,writes}=neighbourhood();
    const read=io.read;
    io.read=async id=>({...await read(id),seconds:135});
    const bank=surfaces(a,io);
    await bank.ready;
    const pose={p:point(),v:point(9,0),yaw:0};
    await bank.prime(pose.p,[],[]);
    expect(await bank.advance(pose)).toBe(true);
    expect(writes[0].i*span).toBeGreaterThan(9*135+span*2);
    expect(ahead(pose,Infinity)).toEqual(ahead(pose,10));
    bank.dispose();
  });
  it("looks farther ahead after a miss and stops work after a U-turn",async()=>{
    const {a,io,writes}=neighbourhood();
    const bank=surfaces(a,io);
    await bank.ready;
    const pose={p:point(),v:point(12,0),yaw:0};
    await bank.prime(pose.p,[],[]);
    const make=io.candidate;
    let delayed=true;
    io.candidate=async(...args)=>{
      if(delayed) bank.focus(3,0,[]);
      else bank.steer({...pose,v:point(-8,0)});
      expect(args[2].aborted).toBe(true);
      return make(...args);
    };
    expect(await bank.advance(pose)).toBe(false);
    delayed=false;
    await bank.prime(pose.p,[],[]);
    expect(await bank.advance(pose)).toBe(false);
    expect(writes).toHaveLength(0);
    io.candidate=make;
    expect(await bank.advance(pose)).toBe(true);
    expect(writes[0].i).toBeGreaterThan(5);
    bank.dispose();
  });
  it("cancels a turn during a storage read before starting the GPU",async()=>{
    const {a,io,calls,writes}=neighbourhood();
    const bank=surfaces(a,io);
    await bank.ready;
    const pose={p:point(),v:point(9,0),yaw:0};
    await bank.prime(pose.p,[],[]);
    const read=io.site;
    io.site=async(key,edit)=>{
      if(!edit) bank.steer({...pose,v:point(-9,0)});
      return read(key,edit);
    };
    expect(await bank.advance(pose)).toBe(false);
    expect(calls).toEqual([]);
    io.site=read;
    expect(await bank.advance({...pose,v:point(-9,0)})).toBe(true);
    expect(writes[0].i).toBeLessThan(-2);
    bank.dispose();
  });
  it("continues on other lots after a bad fit without changing occupied addresses",async()=>{
    const {a,io,writes,base}=neighbourhood();
    const pose={p:point(),v:point(6,0),yaw:0};
    const district=ahead(pose,10).find(({i,j})=>
      tile(a,i,j).blocks.filter(b=>b.asset===base).length>=2);
    expect(district).toBeDefined();
    const read=io.site,make=io.candidate;
    io.site=(key,edit)=>!edit && (key[1]!==district!.i || key[2]!==district!.j)
      ?Promise.resolve({ids:[],locked:true}):read(key,edit);
    const bank=surfaces(a,io);
    await bank.ready;
    await bank.prime(pose.p,[],[]);
    io.candidate=async(...args)=>({...await make(...args),id:base});
    expect(await bank.advance(pose)).toBe(false);
    io.candidate=make;
    expect(await bank.advance(pose)).toBe(true);
    expect(writes[0]).toMatchObject({slot:1,i:district!.i,j:district!.j});
    bank.dispose();
  });
  it("cancels late arrivals, serializes requests and keeps replays read only",async()=>{
    const {a,io,rows,writes,calls}=neighbourhood();
    const original=io.candidate;
    let begin!:()=>void,finish!:()=>void;
    const started=new Promise<void>(r=>{begin=r;});
    const gate=new Promise<void>(r=>{finish=r;});
    io.candidate=async(...args)=>{begin();await gate;return original(...args);};
    const bank=surfaces(a,io);
    await bank.ready;
    await bank.prime(point(),[],[]);
    const pose={p:point(),v:point(5,0),yaw:0};
    const job=bank.advance(pose);
    await started;
    expect(await bank.advance(pose)).toBe(false);
    const count=rows.size;
    bank.focus(40,40,[],true);
    finish();
    expect(await job).toBe(false);
    expect(await bank.advance(pose)).toBe(false);
    expect(rows.size).toBe(count);
    expect(writes.length).toBe(0);
    expect(calls.length).toBe(1);
    bank.dispose();
  });
  it("checks every buffer boundary before creating a neural mesh",async()=>{
    const bytes=packet();
    const shape=decodeSurface(bytes);
    expect(shape.geometry.getAttribute("position").count).toBe(4);
    expect(shape.geometry.getAttribute("featureA").itemSize).toBe(4);
    expect(shape.geometry.getAttribute("featureB").count).toBe(4);
    const prepared=await prepare(bytes,true);
    expect(prepared.surface.vertices.buffer).toBe(bytes);
    expect(prepared.surface.indices.buffer).toBe(bytes);
    const expected=shape.geometry.getAttribute("normal");
    expect(prepared.normal).toHaveLength(expected.array.length);
    prepared.normal?.forEach((x,i)=>expect(x).toBeCloseTo(expected.array[i],5));
    await expect(prepare(bytes.slice(0,-1),true)).rejects.toThrow();
    expect(shape.geometry.getIndex()?.count).toBe(12);
    shape.geometry.dispose();shape.material.dispose();
    const invalid=(b:ArrayBuffer)=>{try{surfaceData(b);return false;}catch{return true;}};
    expect(invalid(bytes.slice(0,-1))).toBe(true);
    const collapsed=bytes.slice(0);
    new Float32Array(collapsed,216,56).fill(0);
    expect(invalid(collapsed)).toBe(true);
    const bad=bytes.slice(0);
    new Uint16Array(bad,216+4*56)[0]=4;
    expect(invalid(bad)).toBe(true);
    new Float32Array(bytes,216)[0]=.51;
    expect(invalid(bytes)).toBe(true);
    new Float32Array(bytes,216)[0]=NaN;
    expect(invalid(bytes)).toBe(true);
  });
  it("recognises a recoloured mesh after its vertices are reordered",()=>{
    const {vertices}=surfaceData(packet());
    const other=vertices.slice();
    other.set(vertices.subarray(14,28),0);
    other.set(vertices.subarray(0,14),14);
    other[4]=.95;
    expect(new Uint8Array(footprint(other))).toEqual(new Uint8Array(footprint(vertices)));
    other[1]=.25;
    expect(new Uint8Array(footprint(other))).not.toEqual(new Uint8Array(footprint(vertices)));
  });
  it("keeps cached shapes local and does not accept a model-supplied asset ID",async()=>{
    const id="c".repeat(64);
    const subject="a porcelain observatory shaped like a teapot";
    const answer={...score,motifs:[{...score.motifs[0],subject}]};
    const draft=await suggest("茶壶天文台",new AbortController().signal,async()=>JSON.stringify(answer));
    expect(draft.subjects).toEqual([subject]);
    const plan=withSurface(draft,0,id,surfaceData(packet()).size);
    const url=address(plan.spec);
    expect(url).not.toContain(subject);
    expect(recipe(url)?.design?.motifs[0].asset).toBe(id);
    const untrusted=await suggest("茶壶天文台",new AbortController().signal,async()=>JSON.stringify(plan.spec.design));
    expect(untrusted.local).toBe(false);
    const a={seed:1,design:plan.spec.design!,density:2};
    const part=tile(a,0,0).blocks.find(b=>b.asset)!;
    const list=[{base:id,asset:"f".repeat(64),from:5}];
    expect(regionAsset(part,4,0,list)).toBe(id);
    expect(regionAsset(part,-5,2,list)).toBe(list[0].asset);
    expect(regionAsset(part,-5,2,[])).toBe(id);
    expect(part.w).toBe(18);
    expect(part.h).toBe(9);
    expect(elevation(a,part.x,part.y,.25)).toBe(22);
  });
  it("suspends only the inverted palace and synchronizes its deck, ceiling and saved world",()=>{
    const words="暮色下的梦境，漂浮的岛屿上有倒悬的宫殿、发光的星环拱门，云海中有鲸鱼游过";
    const draft=outline(words,71);
    expect(draft.hour).toBe(17.8);
    const a=recipe(address(draft.spec)) as Atlas;
    expect(a.design).toMatchObject({orbital:true,flock:true,cloudSea:true,cover:0});
    const [castle]=a.design.motifs;
    const gate=a.design.motifs.find(m=>m.name==="星环拱门")!;
    expect(castle).toMatchObject({name:"云顶宫",inverted:true,island:true});
    expect(gate.inverted).toBeUndefined();
    const blocks=tile(a,0,0).blocks.filter(b=>b.group===0);
    const deck=blocks.find(b=>!b.inverted && b.form==="drum")!;
    const wall=blocks.find(b=>b.inverted && b.form==="box")!;
    const tower=blocks.find(b=>b.inverted && b.form==="cone")!;
    expect(wall.z+wall.h).toBeCloseTo(deck.z);
    expect(tower.z).toBeLessThan(wall.z);
    expect(elevation(a,0,31,.2,2)).toBe(0);
    expect(elevation(a,0,31,.2,2,true)).toBeGreaterThan(6);
    expect(elevation(a,0,31,.2)).toBeCloseTo(deck.z+3.2+deck.wave);
    const {world:w,view}=build(a);
    expect(w.actors).toEqual([]);
    if("stream" in view) view.stream.dispose();
    expect(blocks.every(b=>b.wave===deck.wave && b.phase===deck.phase)).toBe(true);
    expect(tile(a,0,0).blocks).toEqual(tile(recipe(address(a)) as Atlas,0,0).blocks);
    const replacement=withSurface(draft,0,"a".repeat(64),new Float32Array([1,1,2])).spec as Atlas;
    expect(tile(replacement,0,0).blocks.find(b=>b.asset)).toMatchObject({inverted:true});
  });
  it("keeps surrounding homes when a village landmark uses a neural surface",()=>{
    const draft=outline("a coastal village",314);
    const plan=withSurface(draft,0,"b".repeat(64),new Float32Array([2,1,1]));
    const a=recipe(address(plan.spec)) as Atlas;
    expect(a.design.motifs[0].neighbours).toBe("village");
    const parcels=Array.from({length:20},(_,i)=>tile(a,i,0).blocks).flat();
    expect(parcels.some(b=>b.asset)).toBe(true);
    expect(parcels.some(b=>b.door==="village")).toBe(true);
  });
  it("disambiguates existing landmark names and never treats island as a landing command",()=>{
    expect(describeScene("带我去极光下的河谷，有蓝色茶壶和金色热气球")).toBe(true);
    expect(describeScene("生成一个有热气球的浮岛")).toBe(true);
    expect(describeScene("带我去热气球看看")).toBe(false);
    expect(describeScene("take me to the balloon")).toBe(false);
    expect(describeScene("imagine an island")).toBe(true);
    const w=world(),p=new Pilot(w,defaults);
    expect(request(w,p.s,p.c,"island").cmd?.kind).not.toBe("land");
    expect(request(w,p.s,p.c,"land").cmd?.kind).toBe("land");
  });
  it("isolates colour, material and neural prompts across a list of subjects",()=>{
    const draft=outline("带我去极光下的河谷，有一只蓝色水晶茶壶、巨大的粉色蘑菇和金色热气球",83);
    const [pot,balloon,cap]=draft.spec.design!.motifs;
    expect(pot.solid).toBe("teapot");
    expect(pot.parts[0]).toMatchObject({7:"#5d9ee4",9:"glass"});
    expect(balloon.parts[1]).toMatchObject({7:"#efbd63",9:"matte"});
    expect(cap.parts[0]).toMatchObject({7:"#f693ae",9:"matte"});
    expect(draft.subjects?.[1]).toBe("金色热气球");
    expect(draft.spec.design!.aurora).toBe(true);
    expect(draft.hour).toBe(20);
    const sky=outline("生成一个极光下的河谷梦境，有钟楼、漂浮的青瓷茶壶、樱花林和热气球",83);
    const [tower,cup]=sky.spec.design!.motifs;
    expect(tower).toMatchObject({name:"钟楼",lift:0,float:0});
    expect(cup).toMatchObject({solid:"teapot",lift:10});
    expect(outline("午后极光下的钟楼和悬浮的青瓷茶壶",83).hour).toBe(16.5);
    const {world:w,view}=build(draft.spec);
    if(!("stream" in view)) throw Error("Missing scene stream");
    const p=new Pilot(w,defaults);
    view.stream.update(p.s,p.c);
    expect(view.obstacles.some(b=>b.geometry.userData.learned===true)).toBe(true);
    view.stream.dispose();
  });
  it("builds recognizable compound silhouettes offline and keeps them portable",()=>{
    for(const words of ["水晶茶壶与热气球","水母围着帆船","黄铜风车和一片蘑菇林"]){
      const design=sketch(words,87);
      expect(design.motifs.length).toBeGreaterThan(1);
      expect(design.motifs.some(m=>m.name==="光影雕塑")).toBe(false);
      const spec={design,seed:87,density:2};
      expect(recipe(address(spec))).toEqual(spec);
    }
  });
  it("turns a novel local model reply into a portable world, respecting user weather",async()=>{
    let worldRequest=false;
    const plan=await suggest("雪中的潮汐钟",new AbortController().signal,async(_,world)=>{
      worldRequest=!!world;
      return JSON.stringify({...score,cover:.72,weather:"clear"});
    });
    expect(worldRequest).toBe(true);
    expect(plan.local).toBe(true);
    expect(plan.weather).toBe("snow");
    expect(plan.spec.design?.habitat).toBe(true);
    const id=address(plan.spec);
    expect(recipe(id)).toEqual(plan.spec);
    expect(recipe(id+" ")).toBeUndefined();
    const a=tile(atlas(),0,0);
    expect(a.sites.map(p=>p.name)).toEqual(["钟摆","波纹"]);
    expect(a.sites[1].x).toBeGreaterThan(0);
    const curve=a.blocks.filter(b=>b.group===1);
    expect(curve).toHaveLength(12);
    expect(curve[5].y).not.toBe(curve[0].y);
    expect(curve[11].w/curve[0].w).toBeCloseTo(.4);
  });
  it("discards coincident surfaces and rejects unbounded or external model geometry",()=>{
    const part=score.motifs[0].parts[0];
    const input=(parts:unknown[])=>({...score,motifs:[{name:"A",parts}]});
    expect(design(input([part,part]))?.motifs[0].parts).toHaveLength(1);
    expect(design(input([[...part,24]]))?.motifs[0].parts[0][10]).toBe(1);
    expect(design(input([[...part,200,2]]))).toBeUndefined();
    expect(design(input([[...part,null]]))).toBeUndefined();
    expect(design(input([["url",...part.slice(1)]]))).toBeUndefined();
    expect(design(input([[...part,2,1,0,0,0,NaN]]))).toBeUndefined();
    expect(design(input([["hoop",...part.slice(1),23,1]]))).toBeUndefined();
    expect(design(input([[...part,3,0,0,-4]]))).toBeUndefined();
  });
  it("removes identical walls after a generated rotation without losing a perpendicular wall or trim",()=>{
    const plan=design({...score,promenade:true,motifs:[{name:"Arch",parts:[
      ["box",0,0,0,8,1,5,"#998877",0,"brick",4,0,0,0,90],
      ["box",0,0,0,1,8,5,"#987654",-90,"metal"],
      ["box",0,0,4.8,9,1.2,.35,"#ffffff"],
    ]}]})!;
    const a=tile({seed:7,density:1,design:plan},0,0);
    const walls=a.blocks.filter(b=>b.site);
    expect(walls).toHaveLength(3);
    expect(walls.filter(b=>b.finish==="brick")).toHaveLength(2);
    expect(walls.some(b=>b.color==="#ffffff")).toBe(true);
  });
  it("keeps model-provided names from overriding direct flight controls",()=>{
    const a=atlas();
    a.design.motifs[0].name="Home";
    a.design.motifs[1].name="降落";
    const w=build(a).world,p=new Pilot(w,defaults);
    expect(request(w,p.s,p.c,"return home").cmd?.kind).toBe("home");
    for(const words of ["return home and land","please return home, then land","现在返航并降落","回到起点，然后落地"])
      expect(request(w,p.s,p.c,words).cmd?.kind).toBe("home");
    for(const words of ["don't return home and land","return home and land near the gate","不要返航并降落"])
      expect(request(w,p.s,p.c,words).cmd?.kind).not.toBe("home");
    expect(request(w,p.s,p.c,"降落").cmd?.kind).toBe("land");
    expect(climate("让雨往上飞")).toMatchObject({weather:"rain"});
    expect(canvasIntent("我应该去哪儿？")).toBe(true);
  });
  it("keeps a passable volume beneath a moving landmark and its swept bounds solid",()=>{
    const a=atlas();
    expect(elevation(a,0,0,1)).toBe(0);
    expect(elevation(a,0,31,.3,6)).toBe(0);
    expect(elevation(a,0,31,.3,6,true)).toBe(11);
    expect(elevation(a,0,31,.3,11)).toBe(16);
    expect(elevation(a,0,31,.3)).toBe(16);
    expect(elevation(a,limit,0,1)).toBe(Infinity);
    expect(sector(-span/2)).toBe(0);
    expect(sector(-span/2-.01)).toBe(-1);
  });
  it("regenerates identical geometry and navigation fields after eviction and transfer",()=>{
    const a=atlas(),b=structuredClone(a);
    const origin=tile(a,-7,5);
    expect(origin.blocks.length).toBeGreaterThan(0);
    for(let i=0;i<80;i++) tile(a,i,-3);
    expect(resident(a)).toBeLessThanOrEqual(64);
    expect(tile(a,-7,5)).not.toBe(origin);
    expect(tile(a,-7,5).blocks).toEqual(origin.blocks);
    expect(tile(b,-7,5).blocks).toEqual(origin.blocks);
    expect(tile(b,-7,5).blocks.some(m=>m.group===0)).toBe(false);
    const local=windowGrid(a,origin.x,origin.y);
    for(const item of origin.blocks.slice(0,12)){
      const x=Math.floor(item.x),y=Math.floor(item.y);
      expect(local.cells[(y-local.y)*local.w+x-local.x]).toBe(elevation(b,x,y,0));
    }
  });
  it("refines the same neural landmark on approach and restores it after eviction",()=>{
    const spec=outline("生成一个金色夕阳下的河谷小镇，有巨大的青绿色陶瓷马克杯、白色红顶风车、木屋和银杏树",308).spec;
    const {world:w,view}=horizon("base",spec);
    try{
      const pilot=new Pilot(w,defaults),s=pilot.s;
      const surface=()=>view.obstacles.find(o=>o.geometry.userData.learned)!.geometry;
      const visit=(y:number,vy=0)=>{
        s.p.y=y;s.v.y=vy;
        for(let n=0;n<18;n++)view.stream.update(s,pilot.c,false,2);
      };
      visit(0);
      const home=surface().attributes.position.array.slice();
      const bounds=tile(spec,0,0).cells.slice();
      visit(193);
      expect(surface().userData.coarse).toBe(true);
      visit(179,-10);
      expect(surface().userData.coarse).toBe(false);
      visit(600);
      expect(view.stream.count()).toBe(25);
      visit(0);
      expect(surface().attributes.position.array.every((v,i)=>v===home[i])).toBe(true);
      expect(tile(spec,0,0).cells).toEqual(bounds);
    }finally{view.stream.dispose();}
  },20000);
  it("reduces distant triangle counts under load without touching collision or swapping on hover",()=>{
    const a={design:sketch("coastal village in pine forest",314),seed:314,density:2};
    const {world:w,view}=build(a);
    if(!("stream" in view)) throw Error("Missing scene stream");
    const p=new Pilot(w,defaults);
    const before=tile(a,1,1).cells.slice();
    const cost=()=>view.obstacles.reduce((n,m)=>n+(m.geometry.index?.count??0)*
      ("count" in m?Number(m.count):1),0);
    for(let n=0;n<18;n++) view.stream.update(p.s,p.c,false,3);
    const high=cost();
    view.stream.update(p.s,p.c,false,0);
    expect(cost()).toBeLessThan(high*.65);
    expect(tile(a,1,1).cells).toEqual(before);
    p.s.p.x=47.8;
    view.stream.update(p.s,p.c,false,0);
    const original=new Set(view.obstacles.map(m=>m.geometry));
    p.s.p.x=48.2;
    view.stream.update(p.s,p.c,false,0);
    expect(view.obstacles.some(m=>original.has(m.geometry))).toBe(true);
    view.stream.dispose();
  });
  it("streams on seeks, bounds resident draws and releases the visual cache",()=>{
    const {world:w,view}=build(atlas());
    const stream="stream" in view?view.stream:undefined;
    if(!stream) throw Error("Missing scene stream");
    const p=new Pilot(w,defaults);
    for(const x of [0,49,1500,-910,0]){
      p.s.p.x=x;
      for(let frame=0;frame<18;frame++) stream.update(p.s,p.c);
      expect(stream.count()).toBe(25);
      expect(view.obstacles.length).toBeGreaterThan(0);
      expect(Number.isFinite(height(w.field,x,0))).toBe(true);
    }
    stream.dispose();
    expect(stream.count()).toBe(0);
    expect(view.obstacles).toHaveLength(0);
  });
  it.each([[3,.35],[5,.7]])("clears trees on descent after photographing an inn and hourglass (seed %i)",(seed,width)=>{
    const draft=outline("春日樱花村庄，蓝色玻璃沙漏和一只银色千纸鹤",seed);
    const i=draft.subjects!.indexOf("蓝色玻璃沙漏"),id="a".repeat(64);
    const a=withSurface(draft,i,id,new Float32Array([width,width,1])).spec;
    const w=build(a).world,p=new Pilot(w,defaults);
    const words=localSubject("去灯笼客栈和蓝色玻璃沙漏看看再回来",a.design!,()=>draft.subjects![i]);
    const job=request(w,p.s,p.c,words);
    expect(job.cmd?.kind).toBe("go");
    p.command(job.cmd!);
    for(let k=0;k<120*60 && p.s.armed;k++){
      if(p.s.capture) p.command({kind:"capture",id:p.s.capture,ok:true,quality:93});
      p.step();
    }
    expect(p.s.photos).toBe(2);
    expect(p.s.result).toBe("complete");
    expect(p.s.phase).toBe("landed");
    expect(dist(p.s.p,w.home)).toBeLessThan(.2);
  });
  it("exits a suspended obstacle before climbing and can return underneath it",()=>{
    const {field}=build(atlas()).world;
    const start=point(0,31,6),above=point(0,31,25);
    const climb=path(field,start,above,4)!;
    expect(climb.length).toBeGreaterThan(2);
    expect(climb[0].z).toBe(start.z);
    expect(height(field,climb[0].x,climb[0].y,1)).toBeLessThan(start.z);
    expect(visible(field,start,above)).toBe(false);
    expect(path(field,start,point(0,0,4),4)).toEqual([point(0,0,4)]);
    expect(path(field,start,point(0,31,13),4)).toBeUndefined();
  });
  it("backs away from a tower after assisted strafe without allowing close arrivals",()=>{
    const text="golden hour in a mountain village with pine forests and a winding river through the clouds into a floating city of stained glass spires and waterfalls";
    const district=outline(text,1741922531).spec;
    // Keep the measured swept envelope regardless of later facade styling.
    district.design!.next!.motifs[0].parts=[["box",0,0,0,14.45,15.44,22,"#445470"]];
    const w=build(district).world,p=new Pilot(w,defaults);
    const start=point(7.7274,213.8023,37.73676);
    const end=point(0,0,4),margin=p.tuning[3];
    expect(height(w.field,start.x,start.y,margin)).toBeGreaterThan(start.z);
    expect(path(w.field,end,start,9,4,margin)).toBeUndefined();
    expect(path(w.field,{...start,y:start.y+.9},end,9,4,margin)).toBeUndefined();
    Object.assign(p.s,{armed:true,p:{...start}});
    p.command({kind:"home"});
    expect(p.s.route[0].z).toBe(start.z);
    for(let i=0;i<90*120 && p.s.armed;i++)p.step();
    expect(p.s.phase).toBe("landed");
    expect(dist(w.home,p.s.p)).toBeLessThan(.25);
  });
  it("finds new destinations by the aircraft and bounds the cost of a distant return",()=>{
    const w=build(atlas()).world,p=new Pilot(w,defaults);
    p.s.p=point(1250,0,60);
    const job=request(w,p.s,p.c,"带我逛逛");
    if(job.cmd?.kind!=="go") throw Error("Missing local tour");
    expect(job.cmd.stops.length).toBeGreaterThan(0);
    expect(job.cmd.stops.every(s=>Math.abs(s.x-1250)<165)).toBe(true);
    const a=atlas(),field={...w.field,atlas:a};
    const route=path(field,point(-13040,0,97),point(0,0,4),7);
    expect(route).toBeDefined();
    expect(resident(a)).toBeLessThan(8);
  });
  it("prevents overexposed and underexposed optics from counting as sightings",()=>{
    for(const v of [0,255]){
      const image=recognize(new Uint8Array(96*54*4).fill(v),96,54,[]);
      expect(image.label).toBe("unknown");
      expect(v===0?image.exposure!>1:image.exposure!<1).toBe(true);
    }
  });
  it("continues manual flight beyond the original world and across negative seams",()=>{
    const w=build(atlas()).world,p=new Pilot(w,defaults);
    p.command({kind:"mode",mode:"manual"});
    Object.assign(p.s,{armed:true,phase:"cruise",p:point(-432.01,384,76),v:point(5,0,0)});
    run(p,.25);
    expect(p.s.p.x).toBeGreaterThan(-432);
    expect(p.s.crash).toBe(false);
    expect(p.s.armed).toBe(true);
  });
  it("finds the broad side of tilted shapes in map axes but leaves solids alone",()=>{
    const data=new Float32Array(8*14),size=new Float32Array([1,.6,.43]);
    for(let i=0;i<8;i++) data.set([i&1?.5:-.5,i&2?.5:-.5,i&4?.5:-.5],i*14);
    expect(broadside(data,size)).toBeUndefined();
    for(let i=0;i<8;i++) data[14*i+1]=-data[14*i+2];
    const facing=broadside(data,size)!;
    expect(Math.abs(facing)).toBeCloseTo(Math.PI);
    const draft=outline("琥珀机械蜻蜓",413);
    const spec=withSurface(draft,0,"b".repeat(64),size,facing).spec;
    expect(recipe(address(spec))?.design?.motifs[0].facing).toEqual(facing);
    const w=build(spec).world,p=new Pilot(w,defaults),t=w.places[0];
    expect(t.facing).toBe(facing);
    p.s.p=point(t.x+30,t.y,10);
    const cmd=request(w,p.s,p.c,"去"+t.name+"看看再回来").cmd;
    if(cmd?.kind!=="go") throw Error("Missing observation waypoint");
    expect(cmd.stops[0].y).toBeLessThan(t.y-5);
  });
  it("looks down on thin, wide generated surfaces without raising the target",()=>{
    const draft=outline("琥珀机械蜻蜓",413);
    const spec=withSurface(draft,0,"b".repeat(64),new Float32Array([1,.85,.14])).spec;
    const w=build(spec).world,p=new Pilot(w,defaults),t=w.places[0];
    expect(t.overview).toBe(true);
    const cmd=request(w,p.s,p.c,"去"+t.name+"看看再回来").cmd;
    if(cmd?.kind!=="go") throw Error("Missing observation waypoint");
    expect(cmd.stops[0].z).toBeGreaterThan(t.z+7);
    expect(cmd.stops[0].look?.z).toBeLessThan(cmd.stops[0].z);
  });
  it("keeps the direction of long dream flights distinct from the return clause",()=>{
    const w=build(atlas()).world,p=new Pilot(w,defaults);
    for(const words of ["向前飞行350米再回来","向前飞三百五十米后返航","fly forward 350 metres then return home"]){
      const cmd=request(w,p.s,p.c,words).cmd;
      expect(cmd).toMatchObject({kind:"go",home:true,stops:[{x:0,y:350}]});
    }
    for(const words of ["向前飞9999米再回来","向前飞350米再往左飞30米再回来","飞高350米","向前飞350米取消任务再回来"]){
      expect(request(w,p.s,p.c,words).cmd?.kind).not.toBe("go");
    }
    const ordinary=new Pilot(world(),defaults);
    expect(request(ordinary.w,ordinary.s,ordinary.c,"向前飞350米再回来").cmd).toBeUndefined();
  });
  it("flies out across both axes and lands back at launch in a generated world",()=>{
    const a={seed:48,design:sketch("天空漂浮鲸群，极光下的小镇",48),density:2};
    const w=build(a).world,p=new Pilot(w,defaults);
    p.command({kind:"go",stops:[point(-190,146,9)],home:true});
    let range=0;
    for(let tick=0;tick<120*160 && p.s.armed;tick++) {
      p.step();
      range=Math.max(range,Math.hypot(p.s.p.x,p.s.p.y));
    }
    expect(range).toBeGreaterThan(238);
    expect(p.s.result).toBe("complete");
    expect(p.s.phase).toBe("landed");
    expect(dist(p.s.p,w.home)).toBeLessThan(.2);
  });
  it("edits appearance independently of geometry and preserves an earlier replay state",()=>{
    const a=atlas(),id=address(a);
    const color=revise("把钟摆改成蓝色",a.design)!;
    const effects=revise("加极光、鲸群和一条发光的小河",a.design,color,[123,-78,1,5]);
    expect(effects).toMatchObject({aurora:true,flock:true,glow:true,origin:[123,-78,1,5],colors:{0:"#5d9ee4"}});
    expect(color.flock).toBeUndefined();
    expect(revise("不要让雨往上飞",a.design)).toBeUndefined();
    expect(revise("恢复原世界",a.design,effects)).toEqual({});
    expect(address(a)).toBe(id);
  });
  it("derives unfamiliar silhouettes from the phrase and round trips the procedural draft",()=>{
    const a=sketch("回声编织的沙漏",21),b=sketch("月蚀的余音",21);
    expect(a.motifs[0].parts[0].slice(4,7)).not.toEqual(b.motifs[0].parts[0].slice(4,7));
    const spec={seed:21,design:a,density:1};
    expect(recipe(address(spec))).toEqual(spec);
  });
});

describe("local flight", () => {
  it("restricts local suggestions to available landmarks and leaves the pilot grounded", async()=>{
    const w=world(),p=new Pilot(w,defaults);
    const base:Itinerary={steps:[],hour:16,view:0,speed:4,home:false,weather:"clear"};
    const plan=(index:number,action:string)=>planLocally(w,p.s,p.c,"showcase the venue",base,
      new AbortController().signal, async()=>JSON.stringify({steps:[{index,action}],home:true}));
    expect((await plan(0,"visit"))?.steps).toEqual([{place:"Hall",action:"visit"}]);
    expect(await plan(1,"visit")).toBeUndefined();
    expect(await plan(0,"launch")).toBeUndefined();
    expect(p.s.armed).toBe(false);
    expect(p.s.stops).toHaveLength(0);
  });
  it("honours explicit weather, rejects unknown worlds and releases a stalled model",async()=>{
    const description="雨中的动漫田野";
    const spec={kind:"fields",style:"anime",density:2,hour:10,weather:"clear"};
    const signal=new AbortController().signal;
    const plan=await suggest(description,signal,async()=>JSON.stringify(spec));
    expect(plan.local).toBe(true);
    expect(plan.weather).toBe("rain");
    const invalid=await suggest(description,signal,async()=>JSON.stringify({...spec,kind:"http://external"}));
    expect(invalid.local).toBe(false);
    expect(invalid.spec.kind).toBe("fields");
    const cancel=new AbortController();
    const pending=suggest(description,cancel.signal,()=>new Promise(()=>{}));
    cancel.abort();
    expect((await pending).local).toBe(false);
  });
  it("keeps a 1× clock at irregular render rates starting at timestamp zero", () => {
    const p = new Pilot(world(), defaults);
    const clock = new Clock();
    clock.tick(0, p);
    for (let base = 0; base < 5000; base += 100) {
      for (const offset of [8, 19, 53, 61, 100]) clock.tick(base + offset, p);
    }
    expect(clock.steps).toBe(600);
    expect(clock.elapsed).toBeCloseTo(5, 8);
    expect(p.s.t).toBeCloseTo(5, 8);
    expect(clock.gaps).toBe(0);
  });
  it("draws between confirmed poses over the yaw wrap and skips resets and freezes", () => {
    const a = new Pilot(world(), defaults).s;
    a.yaw = Math.PI - 0.1;
    const b = { ...a, t: 0.02, p: point(0.1, 0, 0), yaw: -Math.PI + 0.1 };
    const mid = interpolate(a, b, 0.01);
    expect(mid.p.x).toBeCloseTo(0.05);
    expect(mid.yaw).toBeCloseTo(Math.PI);
    expect(a.p.x).toBe(0);
    expect(b.p.x).toBe(0.1);
    expect(interpolate(a, b, 1)).toBe(b);
    for (const s of [
      { ...b, paused: true },
      { ...b, sequence: 1 },
      { ...b, t: 1 },
      { ...b, armed: true },
    ])
      expect(interpolate(a, s, 0.01)).toBe(s);
  });
  it("smooths acceleration between confirmed samples without adding altitude or overshooting",()=>{
    const start=new Pilot(world(),defaults).s;
    const a={...start,armed:true,t:0,p:point(0,0,4),v:point(0,8,-1)};
    const b={...a,t:.1,p:point(.02,-.01,4),v:point(.4,-3,1)};
    expect(interpolate(a,b,.05).p.x).toBeCloseTo(.005,7);
    for(let i=0;i<=100;i++){
      const {p}=interpolate(a,b,i/1000);
      expect(p.y).toBeGreaterThanOrEqual(-.01);
      expect(p.y).toBeLessThanOrEqual(0);
      expect(p.z).toBe(4);
    }
  });
  it("resumes both landing commands near ground without a new climb", () => {
    for (const returning of [true, false]) {
      const p = new Pilot(world(), defaults);
      Object.assign(p.s, {
        mode: "auto",
        armed: true,
        phase: "landing",
        p: point(0, 0, 1.5),
        returning,
        landHere: !returning,
      });
      p.command({ kind: "mode", mode: "manual" });
      p.command({ kind: "mode", mode: "assist" });
      p.command({ kind: "mode", mode: "auto" });
      expect(p.s.phase).toBe("landing");
      run(p, 6);
      expect(p.s.armed).toBe(false);
      expect(p.s.crash).toBe(false);
    }
  });
  it("keeps a blocked handover in assisted flight and preserves the pending objective", () => {
    const p = new Pilot(world(), defaults);
    fly(p);
    run(p, 2);
    p.command({ kind: "mode", mode: "manual" });
    p.s.stops[0].x = 999;
    p.command({ kind: "mode", mode: "auto" });
    expect(p.s.mode).toBe("assist");
    expect(p.s.message).toMatch(/No clear route/);
    expect(p.s.stops.length).toBeGreaterThan(0);
  });
  it("uses fixed steps independent of render time and freezes on a long gap", () => {
    const a = new Pilot(world(), defaults),
      clock = new Clock();
    clock.tick(1000, a);
    for (let i = 1; i <= 501; i++) clock.tick(1000 + i * 19, a);
    expect(clock.steps / 120).toBeCloseTo(9.519, 1);
    clock.tick(15000, a);
    expect(a.s.paused).toBe(true);
    expect(clock.gaps).toBe(1);
    const frozen = structuredClone(a.s);
    clock.tick(15100, a);
    expect(a.s).toEqual(frozen);
  });
  it("preserves state, releases sticks and replans from the takeover position", () => {
    const p = new Pilot(world(), defaults);
    fly(p);
    run(p, 5);
    const before = structuredClone(p.s);
    p.command({ kind: "mode", mode: "manual" });
    expect(p.s.route).toEqual([]);
    expect(p.s.p).toEqual(before.p);
    expect(p.s.v).toEqual(before.v);
    p.command({ kind: "input", axes: [1, 0, 0, 0] });
    run(p, 1);
    p.command({ kind: "mode", mode: "assist" });
    expect(p.axes).toEqual([0, 0, 0, 0]);
    run(p, 3);
    expect(p.s.speed).toBeLessThan(0.05);
    p.command({ kind: "mode", mode: "auto" });
    expect(p.s.route.length).toBeGreaterThan(0);
    p.command({ kind: "speed", value: 2 });
    run(p, 3);
    expect(p.s.speed).toBeLessThan(2.1);
    const snap = structuredClone(p.s);
    p.command({ kind: "pause", value: true });
    run(p, 6);
    expect(p.s.t).toEqual(snap.t);
    p.command({ kind: "pause", value: false });
    const b = new Pilot(p.w, p.c, snap);
    run(p, 1);
    run(b, 1);
    expect(dist(b.s.p, p.s.p)).toBeLessThan(0.001);
  });
  it("keeps the mission and its evidence across spoken handovers and a temporary detour", () => {
    const p = new Pilot(world(), defaults);
    const order = (text: string) => {
      const job = request(p.w, p.s, p.c, text);
      expect(job.cmd).toBeDefined();
      p.command(job.cmd!);
    };
    fly(p);
    run(p, 4);
    p.s.photos = 1;
    p.s.mission = 11;
    p.s.load = 0.32;
    const original = structuredClone(p.s.stops);
    order("我来接管");
    expect(p.s.mode).toBe("manual");
    order("切到辅助");
    expect(p.s.mode).toBe("assist");
    order("保持每秒 3 米，其他任务照旧。");
    expect(p.s.speedLimit).toBe(3);
    order("继续原任务");
    expect(p.s.mode).toBe("auto");
    order("往左一点");
    expect(p.s.stops.slice(1)).toEqual(original);
    expect(p.s.mission).toBe(11);
    expect(p.s.photos).toBe(1);
    expect(p.s.load).toBe(0.32);
    expect(p.s.goHome).toBe(true);
    expect(request(p.w, p.s, p.c, "每秒 0.5 米").cmd).toBeUndefined();
    expect(request(p.w, p.s, p.c, "距离 3 米").cmd).toBeUndefined();
    expect(request(p.w, p.s, p.c, "去礼堂看看，每秒 2.5 米").speed).toBe(2.5);
  });
  it("applies the same queue and acknowledgement rules to single and multi-stop edits",()=>{
    for(const kind of ["detour","insert"] as const) {
      const p=new Pilot(world(),defaults);
      fly(p);
      run(p,4);
      const stop=point(3,10,7);
      const edit=kind==="detour"?{kind,stop}:{kind,stops:[stop]};
      const pending=structuredClone(p.s.stops);
      p.s.stops=Array.from({length:256},()=>point(12,18,8));
      const before=queueKey(p.s);
      expect(p.command(edit)).toBeUndefined();
      expect(queueKey(p.s)).toBe(before);
      p.s.stops=structuredClone(pending);
      expect(p.command(edit)).toBe(true);
      expect(p.s.stops).toEqual([stop,...pending]);
      p.s.dropoutUntil=p.s.t+1;
      expect(p.command(edit)).toBeUndefined();
      expect(p.s.stops).toEqual([stop,...pending]);
    }
  });
  it("acknowledges only accepted control changes and rejects invalid speed",()=>{
    const p=new Pilot(world(),defaults);
    expect(p.command({kind:"home"})).toBeUndefined();
    fly(p);
    run(p,4);
    for(const mode of ["manual","assist","auto"] as const)
      expect(p.command({kind:"mode",mode})).toBe(true);
    expect(p.command({kind:"speed",value:5})).toBe(true);
    expect(p.command({kind:"speed",value:NaN})).toBeUndefined();
    expect(p.s.speedLimit).toBe(5);
    expect(p.command({kind:"home"})).toBe(true);
    run(p,30);
    expect(p.s.armed).toBe(false);
    expect(p.s.result).toBe("incomplete");
  });
  it("resumes return after a detour without crediting an interrupted inspection", () => {
    const p = new Pilot(world(), defaults);
    fly(p);
    run(p, 4);
    p.command({ kind: "home" });
    const job = request(p.w, p.s, p.c, "往右一点");
    p.command(job.cmd!);
    run(p, 50);
    expect(p.s.armed).toBe(false);
    expect(p.s.result).toBe("incomplete");
    expect(dist(p.s.p, p.w.home)).toBeLessThan(0.6);
  });
  it("waits for distinct captures and requires home touchdown", () => {
    const p = new Pilot(world(), defaults);
    fly(p);
    const spots = [];
    for (let i = 0; i < 120 * 100 && p.s.armed; i++) {
      p.step();
      if (p.s.capture) {
        const id = p.s.capture;
        p.command({ kind: "capture", id: id + 1, ok: true, quality:72 });
        expect(p.s.capture).toBe(id);
        spots.push({ ...p.s.p });
        p.command({ kind: "capture", id, ok: true, quality:72 });
      }
    }
    expect(spots).toHaveLength(2);
    expect(dist(spots[0], spots[1])).toBeGreaterThan(2);
    expect(p.s.result).toBe("complete");
    expect(dist(p.s.p, p.w.home)).toBeLessThan(0.5);
  });
  it("keeps a second look across new orders and saves, without reusing it as mission credit",()=>{
    const p=new Pilot(world(),defaults);
    fly(p);
    for(let i=0;i<120*80 && !p.s.reviews;i++){
      p.step();
      if(!p.s.capture)continue;
      const id=p.s.capture;
      p.command({kind:"capture",id,ok:true,quality:78});
      p.command({kind:"capture",id,ok:true,quality:78});
    }
    expect(p.s.reviews).toBe(1);
    const legacy=structuredClone(p.s);
    Reflect.deleteProperty(legacy,"reviews");
    expect(new Pilot(p.w,p.c,legacy).s.reviews).toBe(1);
    expect(p.command({kind:"go",stops:[{...point(16,18,6),shot:true}],home:true})).toBe(true);
    expect(p.s.done).toEqual([]);
    expect(p.s.photos).toBe(0);
    const save=record(p.w.map,p.s,p.c,{} as Lens,"save");
    expect(save.activity).toBeUndefined();
    const q=new Pilot(p.w,p.c,structuredClone(save.state));
    for(let i=0;i<120*80 && q.s.armed;i++){
      q.step();
      if(q.s.capture)q.command({kind:"capture",id:q.s.capture,ok:false});
    }
    expect(q.s.result).toBe("incomplete");
    const track=record(q.w.map,q.s,q.c,{} as Lens,"track");
    expect(track.reviews).toBe(1);
    expect(track.score).toBe(0);
    expect(track.error).toBeLessThan(.6);
    expect(track.activity?.flight).toBeGreaterThan(0);
    const html=renderToStaticMarkup(createElement(FlightDetails,{entry:track,zh:false}));
    expect(html).toContain("Flight details · Incomplete");
    expect(html).toContain("Accepted second looks</dt><dd>1");
    expect(renderToStaticMarkup(createElement(FlightDetails,{entry:{...track,activity:undefined},zh:true}))).toBe("");
    fly(q);
    expect(q.s.reviews).toBe(0);
    expect(track.reviews).toBe(1);
  });
  it("counts only airborne interruptions and separates control changes from observations",()=>{
    const p=new Pilot(world(),defaults),clock=new Clock();
    clock.tick(0,p);
    clock.tick(1050,p);
    expect(p.s.clockGaps).toBe(0);
    p.command({kind:"pause",value:false});
    fly(p);
    clock.tick(1090,p);
    clock.tick(2090,p);
    expect(p.s.clockGaps).toBe(1);
    clock.tick(3900,p);
    expect(p.s.clockGaps).toBe(1);
    const q=new Pilot(p.w,p.c,structuredClone(p.s));
    q.s.visionUpdates=3;
    const track=record(q.w.map,q.s,q.c,{} as Lens,"track");
    expect(track.error).toBeUndefined();
    q.s.visualControl=1;
    expect(track.activity).toMatchObject({visionUpdates:3,visualControl:0,clockGaps:1});
    const photo=record(q.w.map,q.s,q.c,{} as Lens,"photo");
    expect(photo.activity).toBeUndefined();
    photo.label="Landmark 2";
    expect(photoLabel(photo)).toBe("Landmark 2");
    photo.rendered={name:"步行桥",hits:4};
    expect(photoLabel(photo)).toBe("步行桥");
    expect(photo.label).toBe("Landmark 2");
  });
  it("does not award success when the camera failed or there was no acknowledgement", () => {
    for (const failed of [true, false]) {
      const p = new Pilot(world(), defaults);
      fly(p);
      for (let i = 0; i < 120 * 90 && p.s.armed; i++) {
        p.step();
        if (failed && p.s.capture) p.command({ kind: "capture", id: p.s.capture, ok: false });
      }
      expect(p.s.result).toBe("incomplete");
      expect(p.s.photos).toBe(0);
    }
  });
  it("sees the outside wall of a wide landmark without accepting a foreground building",()=>{
    const field=world().field;
    const target=point(0,0,10), start=point(0,57,0);
    raster(field,point(-36,35),point(36,35),point(0,35,17));
    const r=buildingDistance(35);
    const frame=vantage(field,start,target,r)!;
    expect(frame.z).toBeLessThan(17);
    expect(frame.look!.y).toBeGreaterThanOrEqual(35);
    raster(field,point(-30,45),point(30,45),point(0,45,20));
    expect(surface(field,point(0,r,12),target,r)).toBeUndefined();
  });
  it("does not unlock a named landmark with a weak photo even after a successful write",()=>{
    const p=new Pilot(world(),defaults);
    fly(p);
    while (!p.s.capture && p.s.flight < 60) p.step();
    const target=p.s.stops[0];
    target.place="Library";
    expect(documented({...target,shot:true,takenAt:1,quality:23})).toBe(false);
    expect(documented({...target,shot:true,takenAt:1,quality:65})).toBe(true);
    p.command({kind:"capture",id:p.s.capture,ok:true,quality:23});
    expect(p.s.photos).toBe(0);
    expect(p.s.stops[0].review).toBe(true);
  });
  it("uses a real quality rejection to request one new angle, never a stale acknowledgement", () => {
    const p = new Pilot(world(), defaults);
    fly(p);
    while (!p.s.capture && p.s.flight < 60) p.step();
    expect(p.s.capture).toBeGreaterThan(0);
    const rejected = p.s.capture,
      spot = { ...p.s.p };
    p.command({ kind: "capture", id: rejected, ok: false, quality: 2 });
    expect(p.s.photos).toBe(0);
    expect(p.s.stops[0].review).toBe(true);
    while (p.s.armed && !p.s.capture && p.s.flight < 85) p.step();
    expect(p.s.capture).toBeGreaterThan(rejected);
    expect(dist(spot, p.s.p)).toBeGreaterThan(2);
    p.command({ kind: "capture", id: rejected, ok: true });
    expect(p.s.photos).toBe(0);
    p.command({ kind: "capture", id: p.s.capture, ok: false, quality: 2 });
    expect(p.s.failed).toBe(true);
    expect(p.s.returning).toBe(true);
  });
  it("captures thin walls, plans over or around them, and clips the map boundary", () => {
    const f = world().field;
    raster(f, point(-60, 3), point(60, 3), point(0, 3, 18));
    expect(height(f, 2, 3)).toBe(18);
    expect(visible(f, point(0, 0, 4), point(0, 9, 4))).toBe(false);
    expect(path(f, point(), point(0, 20, 6), 5)?.[0].z).toBeGreaterThan(18);
    expect(path(f, point(), point(0, 200, 10), 4)).toBeUndefined();
  });
  it("brakes in assisted flight and registers impact in manual flight", () => {
    for (const mode of ["assist", "manual"] as const) {
      const w = world();
      raster(w.field, point(-60, 22), point(60, 22), point(0, 22, 16));
      const p = new Pilot(w, defaults);
      p.command({ kind: "mode", mode });
      p.command({ kind: "launch" });
      run(p, 3);
      p.command({ kind: "input", axes: [0, 1, 0, 0] });
      run(p, 6);
      expect(p.s.crash).toBe(mode === "manual");
    }
  });
  it("settles before a facade under held forward input and permits retreat",()=>{
    const w=world();
    raster(w.field,point(-35,25),point(35,25),point(0,25,20));
    const p=new Pilot(w,defaults);
    p.command({kind:"launch"});
    run(p,3);
    p.command({kind:"input",axes:[0,1,0,0]});
    run(p,10);
    const y=p.s.p.y;
    expect(y).toBeGreaterThan(19);
    expect(y).toBeLessThan(22.5);
    run(p,3);
    expect(Math.abs(p.s.p.y-y)).toBeLessThan(.03);
    p.command({kind:"input",axes:[0,-1,0,0]});
    run(p,2);
    expect(p.s.p.y).toBeLessThan(y-2);
  });
  it("uses the available thrust reserve when taking over next to a wall", () => {
    const w = world();
    raster(w.field, point(-12, 10), point(12, 10), point(0, 10, 12));
    const p = new Pilot(w, defaults);
    Object.assign(p.s, { armed: true, p: point(0, 5.3, 4), v: point(0, 7, 0), a: point(0, 3, 0), mode: "manual" });
    p.command({ kind: "mode", mode: "assist" });
    run(p, 3);
    expect(p.s.crash).toBe(false);
    expect(p.s.p.y).toBeLessThan(9.6);
    expect(p.s.speed).toBeLessThan(0.05);
  });
  it("reacts to traffic, weather and payload changes", () => {
    const w = world();
    w.actors = [{ from: point(-1, 3, 3), to: point(1, 3, 3), radius: 0.5, size: 2, kind: 4, speed: 1 }];
    const p = new Pilot(w, defaults);
    p.command({ kind: "launch" });
    run(p, 1.5);
    expect(Math.min(...p.s.range)).toBeLessThan(4);
    expect(p.s.reason).toBe("traffic");
    run(p, 1.5);
    expect(p.s.p.z).toBeGreaterThan(5);
    expect(Math.min(...p.s.range)).toBeGreaterThan(4);
    const v = p.s.sight;
    p.command({ kind: "config", settings: { ...defaults, weather: "fog" } });
    expect(p.s.sight).toBeLessThan(v);
    const heavy = equipment({ ...defaults, battery: 2 });
    expect(heavy.mass).toBeGreaterThan(equipment(defaults).mass);
    expect(heavy.power).toBeGreaterThan(equipment(defaults).power);
  });
  it("rejects unsupported goals and compares the same simulated task", () => {
    const p = new Pilot(world(), defaults);
    expect(request(p.w, p.s, p.c, "统计路口的人数").cmd).toBeUndefined();
    const duel = train(p.w, p.c, p.tuning);
    expect(duel.best.score).toBeLessThan(Infinity);
    expect(duel.best.score).toBeLessThanOrEqual(duel.baseline.score);
    const learned = new Pilot(p.w, {
      ...p.c,
      style: "Custom",
      tuning: duel.best.params,
      lessons: duel.best.lessons,
    });
    fly(learned);
    run(learned, 10);
    expect(learned.s.recommendations).toBeGreaterThan(1);
    expect(learned.s.limited).toBeGreaterThan(0);
  });
  it("keeps negation, unknown places and cancellations from launching the wrong mission", () => {
    const p = new Pilot(world(), defaults);
    for (const text of ["不要返航","不要起飞","先不去礼堂","不要降落","别转向","去礼堂，再去未知广场","do not return home"]) {
      const job = request(p.w,p.s,p.c,text);
      expect(job.cmd).toBeUndefined();
      expect(job.notice).toBeTruthy();
    }
    fly(p);
    expect(request(p.w,p.s,p.c,"取消返航").cmd?.kind).toBe("cancelReturn");
    p.command({kind:"cancelReturn"});
    expect(p.s.goHome).toBe(false);
    expect(p.s.stops).toHaveLength(2);
    p.command({kind:"cancel"});
    expect(p.s.stops).toHaveLength(0);
    expect(p.s.phase).toBe("hold");
  });
  it("keeps orbit, timing and photo count local to each clause", () => {
    const p = new Pilot(world(),{...defaults, zh:true});
    p.w.places.push({...point(45,10,8),name:"图书馆",en:"Library",distance:15});
    const job = request(p.w,p.s,p.c,"绕礼堂一圈，再去图书馆停留三秒拍两张，然后回来");
    if (job.cmd?.kind !== "go") throw Error("missing tour");
    expect(job.cmd.home).toBe(true);
    expect(job.cmd.stops.filter(q=>q.name==="礼堂")).toHaveLength(17);
    const photos = job.cmd.stops.filter(q=>q.name==="图书馆");
    expect(photos).toHaveLength(2);
    expect(photos.every(q=>q.shot && q.dwell===3)).toBe(true);
    expect(dist(photos[0],photos[1])).toBeGreaterThan(2);
    const pass = request(p.w,p.s,p.c,"经过礼堂，不拍照，不返航");
    expect(pass.cmd).toMatchObject({kind:"go",home:false,stops:[{shot:false}]});
  });
  it("recognizes measured translations, turns, and a temporary landmark detour", () => {
    const p = new Pilot(world(),defaults);
    fly(p);
    const before = structuredClone(p.s.stops);
    expect(request(p.w,p.s,p.c,"左转九十度").cmd).toEqual({kind:"turn",degrees:-90});
    const move = request(p.w,p.s,p.c,"往右三点五米");
    expect(move.cmd).toMatchObject({kind:"detour",stop:{x:3.5}});
    const job = request(p.w,p.s,p.c,"临时去礼堂换个角度");
    expect(job.cmd?.kind).toBe("insert");
    p.command(job.cmd!);
    expect(p.s.stops.slice(2)).toEqual(before);
    expect(p.s.goHome).toBe(true);
  });
  it("rejects an unreachable insertion atomically, even if its first leg is clear", () => {
    const p = new Pilot(world(),defaults);
    fly(p);
    const stops = structuredClone(p.s.stops);
    p.command({kind:"insert",stops:[point(10,10,8),point(300,500,10)]});
    expect(p.s.stops).toEqual(stops);
    expect(p.s.mode).toBe("auto");
    p.command({kind:"go",stops:[point(5,NaN,4)],home:false});
    expect(p.s.stops).toEqual(stops);
    p.command({kind:"mode",mode:"manual"});
    p.s.stops[1].x = 500;
    p.command({kind:"mode",mode:"auto"});
    expect(p.s.mode).toBe("assist");
    expect(p.s.stops).toHaveLength(2);
  });
  it("uses only permitted fields from a shared route and never exports the local campus",()=>{
    const w = world();
    const trip: Itinerary = {steps:[{place:"Hall",action:"review"}],hour:17,view:3,
      speed:4,home:true,weather:"cloud"};
    const raw = shareTrip(Object.assign({},trip,{token:"private",events:["hidden"]}),w)!;
    expect(raw).not.toContain("private");
    expect(raw).not.toContain("hidden");
    expect(readTrip(raw,w)).toEqual(trip);
    expect(readTrip(raw.replace("Hall","Unknown"),w)).toBeUndefined();
    expect(readTrip(raw.replace("review","launch"),w)).toBeUndefined();
    expect(readTrip(raw,{...w,map:"other"})).toBeUndefined();
    expect(readTrip("{",w)).toBeUndefined();
    expect(shareTrip(trip,{...w,map:"haining"})).toBeUndefined();
    expect(shareTrip({...trip,speed:99},w)).toBeUndefined();
    const p = new Pilot(w,defaults);
    const job=itinerary(w,p.s,p.c,trip);
    expect(job.cmd).toMatchObject({kind:"go",home:true});
    if (job.cmd?.kind==="go") expect(job.cmd.stops).toHaveLength(2);
  });
  it("rejects out-of-field strokes and explains unavailable challenges",()=>{
    const p = new Pilot(world(),defaults);
    expect(drawRoute(p.w,p.s.p,[point(1,1),point(1,2),point(4,5)])).toHaveLength(2);
    expect(drawRoute(p.w,p.s.p,[point(1,1),point(-900,2)])).toHaveLength(0);
    expect(challengeReason(p.w,p.s,p.c,1)).toBeTruthy();
    expect(challengeReason(p.w,p.s,p.c,6)).toBeTruthy();
    expect(challengeReason(p.w,p.s,{...p.c,weather:"fog"},6)).toBe("");
  });
  it("swaps duplicate bindings and normalizes an off-center controller",()=>{
    const c = standard();
    c.keys = bind(c.keys,0,"S");
    expect(mapped(c,"KeyS")).toBe("KeyW");
    expect(mapped(c,"KeyW")).toBe("KeyS");
    expect(mapped(c,"KeyR")).toBe("");
    const pad = {axes:[0,.18,0,1]} as unknown as Gamepad;
    c.center[1]=.16;
    expect(stickValue(c,pad,1)).toBe(0);
    c.swap=c.invert=true;
    expect(stickValue(c,pad,1)).toBe(-1);
    expect(stickValue(c,undefined,1)).toBe(0);
  });
  it("uses sustained pressure to lower detail and slower recovery to raise it",()=>{
    const q = new Quality(), l = {adaptive:true,quality:2,fps:60} as Lens;
    for (let i=0;i<2;i++) q.update(l,25,false);
    expect(q.current(l)).toBe(2);
    q.update(l,25,false);
    expect(q.current(l)).toBe(1);
    for (let i=0;i<9;i++) q.update(l,60,false);
    expect(q.current(l)).toBe(1);
    q.update(l,60,false);
    expect(q.current(l)).toBe(2);
    for(let i=0;i<6;i++) q.update(l,12,true);
    expect(q.current(l)).toBe(2);
  });
  it("preserves launch, observation and landing in highlights and pans across north",()=>{
    const p=new Pilot(world(),defaults);
    const track=[0,60,120].map((t,i)=>sample({...p.s,t,phase:i===1?"observe":"cruise"}));
    expect(reel(track,0,30)).toBe(0);
    expect(reel(track,15,30)).toBe(60);
    expect(reel(track,30,30)).toBe(120);
    const l={view:0,pan:175,pitch:0,zoom:1,distance:4,lift:1} as Lens;
    const keys=[keyframe(l,0),keyframe({...l,pan:-175,zoom:2},2)];
    expect(compose(l,p.s,keys,1).pan).toBeCloseTo(180);
    expect(compose(l,p.s,keys,1).zoom).toBe(1.5);
    expect(score({...p.s,result:"impact"})).toBe(0);
  });
  it("keeps explicit save slots distinct and tuning requests reversible",()=>{
    const p=new Pilot(world(),defaults);
    const save=()=>record(p.w.map,p.s,p.c,{} as Lens,"save");
    expect(save().key).not.toBe(save().key);
    expect(preference("转弯太急")).toBe("turn");
    expect(preference("降落慢些")).toBe("landing");
    expect(preference("希望省电")).toBe("energy");
    expect(preference("不要改降落速度")).toBeUndefined();
  });
  it("keeps a side shot, a pass and return through the tour editor",()=>{
    const w=world(),p=new Pilot(w,{...defaults,zh:true});
    w.places.push({...point(45,10,8),name:"图书馆",en:"Library",distance:15});
    const base:Itinerary={steps:[],hour:16,view:0,speed:4,home:false,weather:"clear"};
    const trip=draft(w,p.s,p.c,"先去图书馆拍两张照片，第二张从侧面拍。回来时经过礼堂，但不要在那里停留。",base)!;
    expect(trip.home).toBe(true);
    expect(trip.steps).toMatchObject([{action:"review",count:2,side:true},{action:"pass"}]);
    const job=itinerary(w,p.s,p.c,readTrip(shareTrip(trip,w)!,w)!);
    if (job.cmd?.kind!=="go") throw Error("missing draft");
    expect(job.cmd.stops).toMatchObject([{shot:true},{shot:true,review:true},{pass:true,shot:false}]);
    expect(draft(w,p.s,p.c,"去未知广场拍一张",base)).toBeUndefined();
  });
  it("keeps a no-photo clause local to the last landmark and preserves its dwell",()=>{
    const w=world(),p=new Pilot(w,defaults);
    w.places.push({...point(45,10,8),name:"图书馆",en:"Library",distance:15});
    const job=request(w,p.s,p.c,"去礼堂拍一张，再去图书馆停留5秒，不要拍照，返航");
    expect(job.cmd).toMatchObject({kind:"go",home:true,stops:[{shot:true},{shot:false,dwell:5}]});
  });
  it("never imports an incompatible aircraft, hidden lens data or unsafe tuning",()=>{
    const w=world(),p=new Pilot(w,defaults);
    const trip:Itinerary={steps:[{place:"Hall",action:"visit",dwell:1}],hour:17,view:0,speed:4,
      home:true,weather:"cloud",kit:"gimbal",tuning:[5,2,1,1.3],lens:{zoom:1,pan:5,pitch:-10,fov:50}};
    const saved=shareTrip({...trip,lens:Object.assign({secret:"do-not-copy"},trip.lens)},w)!;
    expect(saved).not.toContain("do-not-copy");
    expect(itinerary(w,p.s,p.c,readTrip(saved,w)!).cmd).toBeUndefined();
    expect(shareTrip({...trip,tuning:[5,2,1,0]},w)).toBeUndefined();
    expect(shareTrip({...trip,lens:{zoom:1,pan:5,pitch:80,fov:40}},w)).toBeUndefined();
    expect(shareTrip({...trip,steps:[{place:"Hall",action:"visit",dwell:-1}]},w)).toBeUndefined();
  });
  it("applies a reorder only to the exact remaining route that was displayed",()=>{
    const p=new Pilot(world(),defaults);
    const first=point(0,15,8),second=point(8,25,8);
    expect(p.command({kind:"go",home:true,stops:[first,second],limit:4})).toBe(true);
    p.s.done.push(point(0,0,8));
    const edit={kind:"reorder" as const,from:0,to:1,key:queueKey(p.s)};
    expect(p.command(edit)).toBe(true);
    expect(p.s.stops).toEqual([second,first]);
    expect(p.s.done).toHaveLength(1);
    expect(p.s.speedLimit).toBe(4);
    expect(p.command(edit)).toBeUndefined();
    expect(p.s.stops).toEqual([second,first]);
    p.s.capture=1;
    expect(p.command({...edit,key:queueKey(p.s)})).toBeUndefined();
    expect(p.s.capture).toBe(1);
  });
  it("does not acknowledge rejected starts, deplete the pending queue or lower safety margins",()=>{
    const p=new Pilot(world(),defaults);
    expect(p.command({kind:"go",home:true,stops:[point(90,0,7)]})).toBeUndefined();
    expect(p.s.armed).toBe(false);
    p.s.energy=3;
    expect(p.command({kind:"launch"})).toBeUndefined();
    expect(p.command({kind:"scout"})).toBeUndefined();
  });
  it("tests actor height and vertical rays rather than horizontal proximity alone",()=>{
    const w=world(),at=point(0,4,0);
    const bodies=[{from:at,to:at,kind:0,radius:.5,size:2,speed:0}];
    expect(occluded(point(0,0,1),point(0,8,1),bodies,[at])).toBe(true);
    expect(occluded(point(0,0,4),point(0,8,4),bodies,[at])).toBe(false);
    expect(occluded(point(0,4,7),at,bodies,[at])).toBe(true);
    expect(framing(w.field,point(0,0,4),point(0,8,4),bodies,[at])).toBe(100);
    expect(framing(w.field,point(0,0,1),point(0,8,1),bodies,[at])).toBeLessThan(45);
  });
  it("rejects a foreground wall and overlapping map labels",()=>{
    const w=world();
    w.field.cells[85*160+80]=20;
    expect(surface(w.field,point(0,0,8),point(0,30,8),10)).toBeUndefined();
    const b={...w.places[0],en:"Other",x:2};
    expect(nearPlace([...w.places,b],point(1,50))).toBeUndefined();
  });
  it("does not steer through a single gap or snap to a remote road",()=>{
    const range=Array(25).fill(2);
    range[18]=22;
    expect(opening(range,10)).toBe(0);
    range.fill(22,15,23);
    expect(opening(range,10)).toBeGreaterThan(0);
    const lanes=[{from:point(),to:point(0,25)}];
    expect(laneHeading(point(0,6),.2,lanes)).toBeCloseTo(0);
    expect(laneHeading(point(10,6),.2,lanes)).toBeUndefined();
    expect(laneHeading(point(0,6),Math.PI/2,lanes)).toBeUndefined();
  });
  it("binds by action and converts calibrated sticks into engineering axes",()=>{
    const c=standard();
    expect(bindPad(c.buttons,0,3)).toEqual([3,1,2,0,9]);
    expect(bindPad(c.buttons,0,100)).toEqual(c.buttons);
    const pad={axes:[0,0,.57,0]} as unknown as Gamepad;
    c.curve=2;
    expect(inputs(c,new Set(),pad)[0]).toBeCloseTo(.25);
    expect(pilotAxes([1,0,1,1],0)).toEqual([0,1,-.5,18]);
    expect(pilotAxes([0,1,0,0],90)[1]).toBeCloseTo(1);
    expect(pilotAxes([1,0,0,0])).toEqual([0,0,0,0]);
  });
  it("selects the stronger shot at the chosen rate, with a complete landing",()=>{
    const p=new Pilot(world(),defaults);
    const track=[10,35,90,130].map((t,i)=>({...sample({...p.s,t}),photoScore:[undefined,40,95,undefined][i]}));
    const plan=cuts(track,15,2,true);
    expect(plan.duration).toBe(15);
    expect(plan.source(3.75)).toBe(80);
    expect(plan.source(15)).toBe(120);
    expect(cuts(track,30).source(15)).toBe(80);
  });
  it("uses only the current launch track and keeps its conditions in a comparison",()=>{
    const p=new Pilot(world(),defaults);
    const track=[0,1,2].map(i=>sample({...p.s,t:i/10,p:point(i*12,0,6),day:17}));
    expect(course(p.w,track)).toBeUndefined();
    track[0].checkpoint=p.s;
    track[0].settings={...p.c,weather:"rain",wind:3};
    expect(course(p.w,track)).toMatchObject({hour:17,weather:"rain",wind:3,points:[point(12,0,6),point(24,0,6)]});
  });
  it("counts shared pixels once, including photos from a legacy album",()=>{
    const p=new Pilot(world(),defaults);
    const photo={...record(p.w.map,p.s,p.c,{} as Lens,"photo"),size:120};
    const alias={...photo,key:"other-shot",asset:photo.key};
    expect(occupied([photo,alias])).toBe(120);
    expect(occupied([alias])).toBe(120);
    expect(occupied([alias,{...photo,key:"other"}])).toBe(240);
  });
  it("holds on a depth outage until three fresh scans and does not invent landmarks",()=>{
    const p=new Pilot(world(),defaults);
    expect(request(p.w,p.s,p.c,"帮我探索一下这个地方，找到最适合拍照的建筑").cmd).toEqual({kind:"scout"});
    const mission=request(p.w,p.s,p.c,"",17);
    expect(mission.cmd?.kind).toBe("go");
    p.command(mission.cmd!);
    for (let i=0;i<120*35 && !p.s.dropoutUntil;i++) p.step();
    expect(p.s.dropoutUntil).toBeGreaterThan(p.s.t);
    run(p,.5);
    expect(p.s.range).toHaveLength(0);
    expect(p.s.reason).toBe("range");
    expect(p.s.learned).toBe(Infinity);
    run(p,2);
    expect(p.s.freshScans).toBe(3);
    expect(p.s.range).toHaveLength(25);
    expect(p.s.dropoutUntil).toBe(0);
  });
  it("excludes handovers, stale clocks and braking from human training examples",()=>{
    const p=new Pilot(world(),defaults);
    const track=Array.from({length:11},(_,i)=>sample({...p.s,armed:true,t:i/10,
      mode:"manual",p:point(0,i*.3,5),v:point(0,3,0)}));
    expect(demonstrations(track)).toHaveLength(1);
    expect(demonstrations(track)[0][4]).toBe(3);
    track[3].mode="auto";
    expect(demonstrations(track)).toHaveLength(0);
    track[3].mode="manual";
    track[3].reason="clearance";
    expect(demonstrations(track)).toHaveLength(0);
    track[3].reason="";
    track[3].t=track[2].t;
    expect(demonstrations(track)).toHaveLength(0);
  });
  it("counts unique depth timestamps, not repeated reads at one instant",()=>{
    const p=new Pilot(world(),defaults);
    p.s.dropoutUntil=2;
    p.s.t=2.01;
    p.sense();
    p.sense();
    p.sense();
    expect(p.s.freshScans).toBe(1);
    expect(p.s.dropoutUntil).toBe(2);
    p.s.t+=.05;
    p.sense();
    p.s.t+=.05;
    p.sense();
    expect(p.s.dropoutUntil).toBe(0);
  });
  it("cannot accept a front view in place of a rear inspection or film the wrong campus",()=>{
    const p=new Pilot(world(),defaults);
    expect(request(p.w,p.s,p.c,"帮我拍一段浙大海宁校区的宣传片").cmd).toBeUndefined();
    const rear=request(p.w,p.s,p.c,"去礼堂背面拍照，最后返航");
    if (rear.cmd?.kind!=="go") throw Error("missing rear inspection");
    expect(rear.cmd.stops[0].y).toBeGreaterThan(p.w.places[0].y);
  });
  it("keeps runners continuous at both joins of the measured oval",()=>{
    const r=34.05,v=2.65;
    for (const d of [83,83+Math.PI*r,166+Math.PI*r,166+2*Math.PI*r]) {
      expect(dist(runner(0,(d-.01)/v),runner(0,(d+.01)/v))).toBeLessThan(.021);
    }
  });
  it("interpolates field of view and refuses a zero-duration reel",()=>{
    const p=new Pilot(world(),defaults);
    const l={fov:40,view:0,pan:0,pitch:0,zoom:1,distance:3,lift:1} as Lens;
    const keys=[keyframe(l,0),keyframe({...l,fov:70},3)];
    expect(compose(l,p.s,keys,2).fov).toBeCloseTo(60);
    expect(cuts([],15).duration).toBe(0);
    const track=[8,21.1].map(t=>sample({...p.s,t}));
    const plan=cuts(track,30,.5);
    expect(plan.source(plan.duration)).toBeCloseTo(13.1);
  });
  it("suggests a lateral inspection only for a clearer view with space to move",()=>{
    const w=world(),p=point(0,0,5),target=point(0,15,5),b=point(0,6,4);
    const actors=[{size:3,radius:1,from:b,to:b,kind:4,speed:0}];
    expect(sidestep(w.field,[],[],p,target,30)).toBeUndefined();
    const q=sidestep(w.field,actors,[b],p,target,30)!;
    expect(Math.abs(q.side)).toBe(3);
    expect(q.coverage).toBeGreaterThan(q.baseline);
    expect(sidestep(w.field,actors,[b],p,target,7)).toBeUndefined();
    for (const x of [78,82]) w.field.cells[80*160+x]=12;
    expect(sidestep(w.field,actors,[b],p,target,30)).toBeUndefined();
  });
});
describe("Local worlds, perception and discovery",()=>{
  it("keeps a world stable across visits and rejects untrusted scene parameters",()=>{
    const scene=imagine("雨中的童话小镇",46)!;
    expect(scene).toMatchObject({kind:"village",style:"pastel"});
    expect(recipe(address(scene))).toEqual(scene);
    expect(recipe("dream.__proto__.anime.32.3")).toBeUndefined();
    expect(recipe("dream.city.neon.1.400")).toBeUndefined();
    expect(recipe(address(scene)+".more")).toBeUndefined();
    expect(canvasIntent("不要生成城市")).toBe(false);
    expect(canvasIntent("return home")).toBe(false);
    expect(canvasIntent("请问这里是教室吗？")).toBe(false);
    expect(canvasIntent("我不知道去哪，想找个安静的地方散心")).toBe(true);
    expect(outline("我不知道去哪，想找个安静的地方散心",0).spec.kind).toBe("forest");
    expect(outline("不知道去哪里，给我一个惊喜",0).spec.kind).not.toBe(outline("不知道去哪里，给我一个惊喜",1).spec.kind);
    expect(climate("童话世界，飘点雪")).toEqual({weather:"snow"});
    const alpine=outline("生成一个晚霞下的雪山世界，a purple submarine",8886553);
    expect(alpine).toMatchObject({hour:17.8,weather:"clear"});
    expect(recipe(address(alpine.spec))?.design?.snowpack).toBeGreaterThan(.9);
    expect(outline("snow-capped mountains at sunset",12).weather).toBe("clear");
    expect(outline("snow-free mountains",12).spec.design?.snowpack).toBeUndefined();
    expect(climate("snow falling over snow-capped peaks")).toEqual({weather:"snow"});
    expect(climate("training")).toEqual({});
    expect(climate("下点雨")).toEqual({weather:"rain"});
    expect(fabricColor([187,48,44])).toBe("#dc3634");
    expect(fabricColor([0,0,0])).toBeUndefined();
    expect(imagine("教室里",9)?.kind).toBe("class");
    expect(imagine("动漫田野",9)?.style).toBe("anime");
    expect(imagine("a quiet forest",9)?.kind).toBe("forest");
    expect(climate("下点雪")).toEqual({weather:"snow"});
    expect(climate("停雨")).toEqual({weather:"clear"});
    expect(shirt("把他的衣服从红色换成蓝色")).toBe("#346cdc");
  });
  it("keeps actors and launch areas clear in generated exteriors and interiors",()=>{
    for(const kind of ["city","fields","forest","fairy","village","room","class"] as const) {
      const {world:w}=build({seed:23,style:"natural",kind,density:3});
      expect(height(w.field,w.home.x,w.home.y,1.2)).toBeLessThan(.2);
      for(const actor of w.actors) {
        for(let j=0;j<=8;j++) {
          const t=j/8;
          expect(height(w.field,actor.from.x,actor.from.y*(1-t)+actor.to.y*t,.37)).toBeLessThan(.25);
        }
      }
      if(w.indoor) expect(path(w.field,w.home,point(0,0,15),4)).toBeUndefined();
      const pilot=new Pilot(w,defaults);
      expect(pilot.command({kind:"scout"})).toBe(true);
    }
  });
  it("generates the same layers from a portable scene recipe",()=>{
    const map=imagine("动漫田野里有池塘、城堡和花海",824)!;
    const a=build(map).world,b=build(recipe(address(map))!).world;
    expect(a.places).toEqual(b.places);
    expect(a.places.some(p=>p.en==="Pond")).toBe(true);
    expect(a.places.some(p=>p.en==="Citadel")).toBe(true);
    expect(a.places.some(p=>p.en==="Flowers")).toBe(true);
    expect(a.field.cells.every((v,i)=>b.field.cells[i]===v)).toBe(true);
  });
  it("uses fresh optical observations from the same flight and heading",()=>{
    const p=new Pilot(world(),defaults);
    p.command({kind:"launch"});
    const reading=recognize(new Uint8Array(96*54*4),96,54,p.s.range);
    expect(reading.label).toBe("unknown");
    const frame={kind:"vision" as const,t:p.s.t,sequence:p.s.sequence,reading,yaw:p.s.yaw};
    p.command({...frame,sequence:-1});
    p.command({...frame,yaw:Math.PI});
    p.command({...frame,t:-1});
    p.command({...frame,yaw:NaN});
    p.command({...frame,reading:{...reading,near:[.4,NaN,0]}});
    p.command({...frame,reading:{...reading,near:[.2,.3]}});
    p.command({...frame,source:{...p.s.p,x:p.s.p.x+2.5}});
    p.command({...frame,source:{...p.s.p,z:p.s.p.z+1}});
    expect(p.s.vision).toBeUndefined();
    p.command(frame);
    expect(p.s.vision?.label).toBe("unknown");
    run(p,.05);
    p.command({kind:"mode",mode:"manual"});
    p.command(frame);
    expect(p.s.vision).toBeUndefined();
    expect(p.s.caution).toBe(0);
    p.command({...frame,t:p.s.t});
    expect(p.s.vision?.label).toBe("unknown");
    run(p,1);
    expect(p.s.vision).toBeUndefined();
  });
  it("projects delayed camera detections from the shutter position",()=>{
    const p=new Pilot(world(),defaults);
    p.command({kind:"launch"});
    const source={...p.s.p,x:p.s.p.x-.8};
    const img=recognize(new Uint8Array(96*54*4),96,54,p.s.range);
    const reading={...img,label:"facade" as const,confidence:.9,range:9};
    p.command({kind:"vision",reading,t:p.s.t,sequence:p.s.sequence,yaw:0,source});
    expect(p.s.discoveries[0].p.x).toBeCloseTo(source.x);
    p.s.p.x+=1.8;
    p.s.fix=undefined;
    p.sense();
    expect(p.s.vision).toBeUndefined();
  });
  it("reports a shirt change only after repeated optical evidence on the same person",()=>{
    const w=world();
    w.actors.push({kind:0,from:point(0,6),to:point(1,6),size:1.8,radius:.38,speed:.7});
    const p=new Pilot(w,defaults);
    p.command({kind:"launch"});
    const reading=recognize(new Uint8Array(96*54*4),96,54,p.s.range);
    const see=(color:string)=>{
      p.s.t+=.28;
      p.command({kind:"vision",t:p.s.t,sequence:p.s.sequence,yaw:0,reading:{...reading,person:{index:0,color}}});
    };
    see("#346cdc");see("#346cdc");
    p.command({kind:"config",settings:{...defaults,shirts:{0:"#dc3634"}}});
    expect(p.s.outfit?.stable).toBe("#346cdc");
    see("#dc3634");
    expect(p.s.outfit?.changed).toBeUndefined();
    see("#dc3634");
    expect(p.s.outfit?.changed).toBe(p.s.t);
    expect(p.s.outfit?.stable).toBe("#dc3634");
  });
  it("limits turn and throttle authority and loses confidence during a dropout",()=>{
    const fix=localize(undefined,0,point(1,2),point(),point(),true);
    expect(fix.confidence).toBeGreaterThan(.8);
    expect(localize(fix,.1,point(),point(),point(),false).confidence).toBe(0);
    const wall=Array(25).fill(3);
    wall.fill(22,16,25);
    const advice=navigate(wall,0,6)!;
    expect(advice.turn).toBeGreaterThan(0);
    expect(advice.throttle).toBeLessThan(1);
    expect(navigate([Number.NaN],0,0)).toBeUndefined();
  });
  it("blends through the opening threshold without a yaw step or double correction",()=>{
    const wall=Array(25).fill(6).fill(22,20);
    const advice=(yaw:number)=>navigate(wall,yaw,0,{near:[0,0,1]})!.turn;
    expect(advice(-.34999)).toBeCloseTo(advice(-.35001),4);
    const raw=navigate(wall,-.26,0)!;
    expect(navigate(wall,-.26,0,{near:[0,0,0]})).toEqual(raw);
  });
  it("never biases an approach towards the closed side of a measured opening",()=>{
    for(const opening of [16,20])for(const speed of [0,2,6,8,10])for(const closing of [0,5,10]){
      const wall=Array(25).fill(3);
      wall.fill(22,opening);
      const a=navigate(wall,0,speed,{closing,near:[0,0,1]})!;
      const b=navigate(wall.reverse(),0,speed,{closing,near:[1,0,0]})!;
      expect(a.turn).toBeGreaterThan(0);
      expect(b.turn).toBeCloseTo(-a.turn,7);
      expect(b.throttle).toBeCloseTo(a.throttle,7);
    }
  });
  it("accumulates snow on the simulation clock and carries thaw water through launch",()=>{
    const p=new Pilot(world(),{...defaults,weather:"snow"});
    for(let i=0;i<1200;i++)p.step();
    const depth=p.s.snow;
    expect(depth).toBeCloseTo(10/26);
    p.s.paused=true;
    for(let i=0;i<120;i++)p.step();
    expect(p.s.snow).toBe(depth);
    p.s.paused=false;p.c.weather="rain";
    p.command({kind:"launch"});
    expect(p.s.snow).toBe(depth);
    for(let i=0;i<120;i++)p.step();
    expect(p.s.wet).toBeGreaterThan(0);
    expect(p.s.snow).toBeLessThan(depth);
    const room=new Pilot({...world(),indoor:true},{...defaults,weather:"storm"});
    for(let i=0;i<120;i++)room.step();
    expect(room.s.wet).toBe(0);
  });
  it("compares repeated scans without treating fog, people or old routes as current walls",()=>{
    const p=point(0,0,9);
    const scan=(distance:number,reach=24,wall=true)=>{
      const beams=Array.from({length:73},(_,i)=>point(distance*Math.sin(i*.035),distance*Math.cos(i*.035),9));
      return {p,beams,hits:wall?beams:[],shots:0,yaw:1.26,reach};
    };
    const old=remember(undefined,[scan(12)]);
    expect(remember(old,[scan(15)])).toMatchObject({compared:1,changes:1});
    expect(remember(old,[scan(8,8,false)]).changes).toBe(0);
    expect(remember(old,[scan(9,24,false)])).toEqual(old);
    expect(remember(old,[scan(24,24,false)]).changes).toBe(1);
    expect(remember(old,[{...scan(17),yaw:2}]).compared).toBe(0);
    expect(new Frontier().choose(p,0,[],30,[],undefined,old.stations.map(a=>a.p))).toBeUndefined();
  });
  it("does not propose a frontier through unmeasured space",()=>{
    const map=new Frontier(),p=point(0,0,9);
    expect(map.choose(p,0,[p],30)).toBeUndefined();
    const beams=Array.from({length:73},(_,i)=>point((i-36)*.32,13,9));
    map.integrate({p,hits:beams,beams,shots:0});
    const next=map.choose(p,0,[p],30)!;
    const rear=beams.map(b=>point(b.x,-b.y,b.z));
    map.integrate({p,hits:rear,beams:rear,shots:0});
    const alternate=map.choose(p,0,[p],30,[],q=>dist(next.q,q)>2);
    expect(alternate).toBeDefined();
    expect(map.choose(p,0,[p],30,[],()=>false)).toBeUndefined();
    expect(next.q.y).toBeGreaterThan(4);
    expect(next.q.y).toBeLessThan(13);
    expect(map.count).toBeGreaterThan(100);
    const upper=point(0,0,14);
    expect(map.choose(upper,0,[],30)).toBeUndefined();
    expect(map.corridor(p,upper)).toBe(false);
    map.integrate({p:upper,hits:[],beams:[],shots:0});
    expect(map.count).toBe(0);
    expect(map.choose(p,0,[],30)).toBeUndefined();
  });
  it("stops at a newly blocked survey path and scans again without crediting a missed stop",()=>{
    const w=world(), p=new Pilot(w,defaults);
    w.field.cells[81*160+80]=20;
    const stop={...point(0,10,3),shot:true};
    Object.assign(p.s,{armed:true,mode:"auto",tracking:true,seek:true,survey:4,
      avoid:1.999,phase:"cruise",p:point(0,0,3),route:[stop],stops:[stop]});
    p.sense();
    p.step();
    expect(p.s.blocked).toHaveLength(1);
    expect(p.s.route).toHaveLength(0);
    expect(p.s.done).toHaveLength(0);
    expect(p.s.photos).toBe(0);
    expect(p.s.stops[0].heading).toBeDefined();
    expect(p.s.failed).toBe(false);
  });
  it("uses a fresh side view when a sharp survey picture shows the wrong subject",()=>{
    const w=world(), pilot=new Pilot(w,defaults);
    const p=point(0,0,3);
    const beams=Array.from({length:360},(_,i)=>point(15*Math.sin(i*Math.PI/180),15*Math.cos(i*Math.PI/180),3));
    const scan={p,beams,hits:[],shots:0};
    const stop={...p,look:point(0,10,3),shot:true,name:"Possible facade"};
    const flight=new Pilot(w,defaults,{...pilot.s,p,armed:true,mode:"auto",capture:1,
      stops:[stop],tracking:true,seek:true,goHome:true,scans:[scan]});
    const image=recognize(new Uint8Array(32*32*4),32,32,Array(25).fill(10));
    flight.command({kind:"capture",id:1,quality:92,ok:true,subject:{...image,label:"canopy",confidence:.92}});
    expect(flight.s.found).toBe(false);
    expect(flight.s.photos).toBe(1);
    expect(flight.s.stops[0]).toMatchObject({review:true,takenAt:undefined,quality:undefined});
    expect(dist(flight.s.route[0],p)).toBeGreaterThanOrEqual(2);
    flight.command({kind:"capture",id:1,quality:92,ok:true,subject:{...image,label:"facade",confidence:.92}});
    expect(flight.s.found).toBe(false);
    expect(flight.s.photos).toBe(1);
  });
  it("takes one actual panorama when an optional survey view stays blocked",()=>{
    const p=new Pilot(world(),defaults),s=p.s;
    const blocked={...point(0,0,9),look:point(2,2,9),shot:true,review:true};
    Object.assign(s,{armed:true,tracking:true,survey:1,stops:[blocked],scan:0,t:0,
      p:point(0,0,9),range:Array(25).fill(24)});
    expect(p.retry()).toBe(true);
    expect(s.stops[0]).toMatchObject({shot:true,name:"Survey panorama"});
    expect(s.stops[0].look).toBeUndefined();
    expect(s.photos).toBe(0);
    expect(s.done).toHaveLength(0);
    s.survey=0;
    expect(p.retry()).toBe(false);
    s.stops=[blocked];s.seek=true;
    expect(p.retry()).toBe(false);
    s.seek=false;s.t=1;
    expect(p.retry()).toBe(false);
  });
  it("requires fresh matching depth before optical risk affects guidance",()=>{
    const rgba=new Uint8Array(96*54*4);
    for(let i=0;i<rgba.length;i++)rgba[i]=(i*37+Math.floor(i/384)*7)%256;
    const cells=retina(rgba,96,54);
    const scores=proximity(cells)!;
    const reverse=Array.from({length:12},(_,i)=>cells.slice((11-i)*16,(12-i)*16));
    expect(scores).toHaveLength(3);
    expect(proximity(reverse.flat())).toEqual(scores.slice().reverse());
    const generated=proximity(cells,true)!;
    expect(generated).not.toEqual(scores);
    expect(proximity(cells,false)).toEqual(scores);
    expect(proximity(reverse.flat(),true)).toEqual(generated.slice().reverse());
    expect(proximity([NaN])).toBeUndefined();
    const wall=Array(25).fill(7),clear=Array(25).fill(35);
    const prior=navigate(wall,0,5)!;
    const adjusted=navigate(wall,0,5,{near:[1,1,0]})!;
    expect(adjusted.turn).toBeGreaterThan(prior.turn);
    expect(adjusted.throttle).toBeLessThan(prior.throttle);
    expect(navigate(clear,0,5,{near:[1,1,0]})).toEqual(navigate(clear,0,5));
    expect(navigate(wall,0,5,{near:[NaN,.2,.9]})).toEqual(prior);
  });

  it("keeps generated assemblies inside their plots and off both pedestrian tracks",()=>{
    for(const words of [
      "生成一座水晶森林，里面有青铜色机械蝴蝶和悬浮的琉璃水母",
      "红砖钟楼、步行桥和樱花河谷小镇",
      "漂浮群岛、倒悬城市和瀑布，穿过云海进入森林村庄",
    ]){
      const spec=outline(words,305).spec;
      const atlas={seed:spec.seed,design:spec.design!,density:3};
      expect(recipe(address(spec))?.design?.promenade).toBe(true);
      let clearance=Infinity,margin=Infinity;
      for(let i=-1;i<=1;i++)for(let j=-1;j<=2;j++){
        const t=tile(atlas,i,j);
        for(const b of t.blocks){
          // Project the rotated box, including the roof, not just its anchor.
          const c=Math.abs(Math.cos(b.yaw)),s=Math.abs(Math.sin(b.yaw));
          const dx=(c*b.w+s*b.d)/2,dy=(s*b.w+c*b.d)/2;
          margin=Math.min(margin,span/2-Math.abs(b.x-t.x)-dx,span/2-Math.abs(b.y-t.y)-dy);
          if(b.y+dy>-2 && b.y-dy<18.8)clearance=Math.min(clearance,Math.abs(b.x)-dx);
        }
      }
      expect(margin).toBeGreaterThan(0);
      expect(clearance).toBeGreaterThan(2.45);
      for(let y=0;y<=18;y+=.25)expect(elevation(atlas,0,y,2.2)).toBe(0);
      const clone={...atlas,design:recipe(address(spec))!.design!,density:3};
      tile(clone,1,1);
      expect(tile(clone,0,0).blocks).toEqual(tile(atlas,0,0).blocks);
    }
  });

  it("does not treat a sensor limit, outage or stale beam as a photographed wall",()=>{
    const scan={range:Array(25).fill(36),rangeLimit:36,sight:160,dropoutUntil:0,t:5,scan:4.98};
    expect(imageDepth(scan)).toEqual([]);
    scan.range[12]=20;
    expect(imageDepth(scan)).toBe(scan.range);
    for(const other of [{scan:4},{scan:6},{rangeLimit:20},{sight:20},{dropoutUntil:6}]){
      expect(imageDepth({...scan,...other})).toEqual([]);
    }
  });

  it("only completes a blind search after two matching views from separate measured positions",()=>{
    const {world:w,view}=horizon("base",outline("红砖钟楼、步行桥和樱花河谷小镇",305).spec);
    const frame=recognize(new Uint8Array(96*54*4),96,54,[]);
    try{
      const words="不用GPS，寻找钟楼，换个角度确认后返航";
      for(const success of [true,false]){
        const p=new Pilot({...w,places:[]},defaults);
        const job=request(p.w,p.s,p.c,words);
        expect(job.cmd).toMatchObject({kind:"scout",blind:true,target:"Clock tower"});
        expect(request(p.w,p.s,p.c,"不用GPS，寻找钟楼和风车").cmd).toBeUndefined();
        expect(request(p.w,p.s,p.c,"不用GPS，不要寻找钟楼").cmd).toBeUndefined();
        expect(p.command(job.cmd!)).toBe(true);
        const frames=[];
        for(let i=0;i<120*165 && p.s.armed;i++){
          p.step();
          const s=p.s;
          if(!s.capture)continue;
          frames.push({...s.p});
          const id=s.capture;
          const ok=success || frames.length===1;
          p.command({kind:"capture",id,ok:true,quality:90,subject:ok?
            {...frame,landmark:{name:"Clock tower",score:.96}}:frame});
          // A late duplicate must not count as the second photograph.
          p.command({kind:"capture",id,ok:true,quality:90,subject:{...frame,landmark:{name:"Clock tower",score:.99}}});
          if(frames.length===1)expect(s.found).toBe(false);
        }
        expect(frames.length).toBeGreaterThanOrEqual(2);
        expect(flat(frames[0],frames[1])).toBeGreaterThan(1.7);
        expect(p.s.phase).toBe("landed");
        expect(p.s.crash).toBe(false);
        expect(p.s.sightings).toBe(success?2:1);
        expect(p.s.reviews).toBe(success?1:0);
        expect(p.s.result==="complete").toBe(success);
        expect(p.s.languageAdjustments).toBeGreaterThan(0);
      }
    }finally{view.stream!.dispose();}
  },15000);

  it("finishes mapping the return approach before abandoning an oblique range contact",()=>{
    const {world:w,view}=horizon("base",outline("生成一个金色夕阳下的河谷小镇，有巨大的青绿色陶瓷马克杯、白色红顶风车、木屋和银杏树",308).spec);
    try{
      const p=new Pilot({...w,places:[]},defaults);
      p.command({kind:"scout",blind:true,seek:true,target:"Windmill"});
      for(let i=0;i<120*35 && p.s.armed && !p.s.capture;i++)p.step();
      const goal=p.s.stops[0];
      expect(p.s.capture).toBeGreaterThan(0);
      expect(p.s.scans.length).toBeGreaterThanOrEqual(3);
      expect(goal.look!.x).toBeLessThan(-20);
      expect(goal.look!.y).toBeGreaterThan(12);
      expect(p.s.found).toBe(false);
      expect(p.s.photos).toBe(0);
    }finally{view.stream!.dispose();}
  });

  it("does not borrow a satellite position during a GPS-free survey",()=>{
    const w=world(),p=new Pilot(w,defaults);
    const job=request(w,p.s,p.c,"不用GPS，探索未知环境并返航");
    expect(job.cmd).toEqual({kind:"scout",blind:true});
    expect(p.command({kind:"scout",blind:true,history:[point(30,20)]})).toBe(true);
    const fix=p.s.fix!;
    expect(odometry(fix,fix.t+.4,point(1,0)).confidence).toBe(0);
    p.s.p.x+=.35;
    for(let i=0;i<28;i++)p.step();
    expect(p.s.fix!.p.x).toBeCloseTo(fix.p.x,2);
    expect(p.s.history).toEqual([]);
    const stops=p.s.stops;
    expect(p.command({kind:"go",stops:[point(5,0,5)],home:true})).toBeUndefined();
    expect(p.s.stops).toBe(stops);
  });

  it("only slows the visual approach for a matching and range-supported live classification",()=>{
    const {world:w,view}=horizon("base",outline("红砖钟楼、步行桥和樱花河谷小镇",305).spec);
    try{
      const frame=recognize(new Uint8Array(96*54*4),96,54,[]);
      for(const scenario of ["matching","other","wrong depth","late"]){
        const p=new Pilot(w,defaults);
        p.command({kind:"scout",blind:true,target:"Clock tower"});
        const s=p.s;
        for(let i=0;i<120*15 && !s.capture;i++){
          if(i%24===0 && s.stops[0]?.look && s.range[12]<25){
            p.command({kind:"vision",source:{...s.fix!.p},sequence:s.sequence,yaw:s.yaw,
              t:scenario==="late"?s.t-.8:s.t,
              reading:{...frame,range:scenario==="wrong depth"?5:s.range[12],
                landmark:{name:scenario==="other"?"Windmill":"Clock tower",score:.96}}});
          }
          p.step();
        }
        expect(s.capture).toBeGreaterThan(0);
        expect(s.visualControl>0).toBe(scenario==="matching");
        expect(s.found).toBe(false);
        expect(s.sightings).toBe(0);
      }
    }finally{view.stream!.dispose();}
  });

  it("keeps a consistent turn when a return breadcrumb is directly behind the camera",()=>{
    const {world:w,view}=horizon("base",outline("森林",305).spec);
    try{
      for(const yaw of [-.001,0,.001]){
        const p=new Pilot(w,defaults);
        p.command({kind:"scout",blind:true});
        const s=p.s;
        s.p.y=s.fix!.p.y=12;
        s.p.z=s.fix!.p.z=9;
        s.yaw=yaw;
        s.trail=[point(0,0,9)];
        p.home();
        for(let i=0;i<120*14 && s.armed;i++){
          p.step();
          if(i===100)expect(s.p.y).toBeCloseTo(12,1);
          if(i===360)expect(s.p.y).toBeLessThan(10);
        }
        expect(s.phase).toBe("landed");
        expect(flat(s.p,w.home)).toBeLessThan(.2);
      }
    }finally{view.stream!.dispose();}
  });

  it("restarts a blind survey after a pilot flies outside the mapped strip",()=>{
    const p=new Pilot(world(),defaults),s=p.s;
    p.command({kind:"scout",blind:true});
    for(let i=0;i<250;i++)p.step();
    p.command({kind:"mode",mode:"manual"});
    p.command({kind:"input",axes:[1,0,0,0]});
    for(let i=0;i<200;i++)p.step();
    p.command({kind:"mode",mode:"assist"});
    for(let i=0;i<240;i++)p.step();
    expect(dist(s.origin,s.p)).toBeGreaterThan(3);
    const done=s.done.length,scans=s.scans.length;
    p.command({kind:"mode",mode:"auto"});
    expect(s.mode).toBe("auto");
    for(let i=0;i<400 && s.scans.length===scans;i++)p.step();
    expect(s.scans.length).toBeGreaterThan(scans);
    expect(s.done).toHaveLength(done);
    expect(s.photos).toBe(0);
    p.command({kind:"home"});
    for(let i=0;i<120*50 && s.armed;i++)p.step();
    expect(s.phase).toBe("landed");
    expect(dist(s.p,s.origin)).toBeLessThan(.25);
  });

  it("maps, takes over, resumes and lands using only launch-relative odometry",()=>{
    const w=world();w.places=[];
    const p=new Pilot(w,defaults);
    expect(p.command({kind:"scout",blind:true})).toBe(true);
    let takeover=false;
    for(let i=0;i<120*170 && p.s.armed;i++){
      p.step();
      if(!takeover && p.s.photos>=2 && p.s.speed<.3 && p.s.phase==="observe"){
        p.command({kind:"mode",mode:"assist"});
        p.command({kind:"mode",mode:"auto"});
        takeover=true;
      }
      if(p.s.capture) p.command({kind:"capture",id:p.s.capture,quality:75,ok:true});
    }
    expect(takeover).toBe(true);
    expect(p.s.mapped).toBeGreaterThan(0);
    expect(p.s.phase).toBe("landed");
    expect(p.s.result).toBe("complete");
    expect(dist(p.s.origin,p.s.p)).toBeLessThan(.25);
  });
  it("finds new stations without landmarks and retraces the measured corridor",()=>{
    const w=world();w.places=[];
    for(let x=0;x<160;x++) w.field.cells[100*160+x]=19;
    const p=new Pilot(w,defaults);
    p.command({kind:"scout",seek:true});
    expect(p.s.route).toHaveLength(1);
    expect(p.s.route[0].z).toBeLessThan(3.4);
    let retrace=false;
    for(let i=0;i<120*165 && p.s.armed;i++){
      p.step();
      if(p.s.capture) p.command({kind:"capture",id:p.s.capture,quality:65,ok:true});
      if(p.s.returning && p.s.route.length>2) retrace=true;
    }
    expect(p.s.photos).toBeGreaterThan(0);
    expect(p.s.mapped).toBeGreaterThan(0);
    expect(retrace).toBe(true);
    expect(p.s.phase).toBe("landed");
    expect(p.s.result).toBe("incomplete");
    expect(p.s.found).toBe(false);
  });
  it("rechecks route coordinates and never serializes private stop metadata",()=>{
    const w=world();
    const trip:Itinerary={steps:[],home:true,speed:4,hour:12,weather:"clear",view:2,
      route:[{...point(4,5,6),shot:true,name:"private name",look:point(10,16,2)}],
      gear:{optic:"wide",sensor:"laser",mount:"stabilized"}};
    const raw=shareTrip(trip,w)!;
    expect(raw).not.toContain("private name");
    const loaded=readTrip(raw,w)!;
    expect(itinerary(w,new Pilot(w,defaults).s,defaults,loaded).cmd?.kind).toBe("go");
    expect(shareTrip({...trip,route:[point(400,3,5)]},w)).toBeUndefined();
    expect(shareTrip({...trip,route:[point(0,2,9)]},{...w,map:"haining"})).toBeUndefined();
    w.field.ceiling=5;
    expect(readTrip(raw,w)).toBeUndefined();
    expect(path(w.field,point(),point(2,2,7),4)).toBeUndefined();
  });
  it("links independent sensors and optics to the flight configuration",()=>{
    const c={...defaults,optic:"wide",mount:"stabilized",sensor:"laser"};
    expect(optics(c)).toBeGreaterThan(optics(defaults));
    expect(lidar(c)).toBe(true);
    expect(equipment(c).mass).toBeGreaterThan(equipment(defaults).mass);
    expect(equipment(c).power).toBeGreaterThan(equipment(defaults).power);
  });
  it("uses the initial benchmark only once for the first automatic quality change",()=>{
    const l={quality:2,adaptive:true,fps:60} as Lens,q=new Quality();
    for(const fps of [35,34,36]){q.measure(l,fps,false);q.update(l,fps,false);}
    expect(q.current(l)).toBe(1);
    for(let i=0;i<21;i++)q.update(l,60,false,true);
    expect(q.current(l)).toBe(1);
    for(const fps of [31,32,31])q.update(l,fps,false,true);
    expect(q.current(l)).toBe(0);
    for(let i=0;i<21;i++)q.update(l,60,false,true);
    expect(q.current(l)).toBe(1);
    q.update(l,60,false,false);
    expect(q.current(l)).toBe(2);
  });
  it("profiles normal display frames and ignores hidden windows",()=>{
    const l={quality:2,adaptive:true,fps:60} as Lens;
    const q=new Quality();
    for(let i=0;i<5;i++) q.measure(l,5,true);
    expect(q.recommended).toBeUndefined();
    for(const fps of [23,25,59]) q.measure(l,fps,false);
    expect(q.recommended).toBe(0);
    expect(q.current(l)).toBe(0);
  });
});
