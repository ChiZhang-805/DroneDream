// Record short approach trajectories from the actual local simulator.
// Include unsafe stick inputs for counterexamples, never for imitation.
// Usage from apps/web: node scripts/flights.mjs OUTPUT FIRST_SEED COUNT
import {open} from "node:fs/promises";
import {createServer} from "vite";

const [output,first,count,mode="street",matches]=process.argv.slice(2);
if(!["street","crossings","grove","pass","bend"].includes(mode))throw Error("Unknown approach geometry");
const begin=Number(first),size=Number(count);
if(!output||![begin,size].every(Number.isSafeInteger)||begin<0||size<1||size>50000||begin+size>4294967296)
  throw Error("Expected output, first seed and number of flights");
const service=await createServer({server:{middlewareMode:true,watch:null,hmr:false,ws:false},appType:"custom",logLevel:"error"});
let file,pairs;
try{
  const {Pilot,defaults}=await service.ssrLoadModule("/src/features/flight/control/pilot.ts");
  const {point}=await service.ssrLoadModule("/src/features/flight/world/space.ts");
  const {register,alignment}=await service.ssrLoadModule("/src/features/flight/control/scout.ts");
  file=await open(output,"wx");
  if(matches)pairs=await open(matches,"wx");
  const totals={impact:0,brake:0,clear:0,frames:0};
  for(let seed=begin;seed<begin+size;seed++){
    let state=Math.imul(seed+987,2654435761)>>>0;
    const rand=()=>((state=Math.imul(state,1664525)+1013904223>>>0)/4294967296);
    const manual=seed%2===0;
    const field={x:-60,y:-30,w:120,h:160,cells:new Float32Array(120*160)};
    const wall=(x,y,width,depth,h)=>{
      for(let i=0;i<depth;i++)
        field.cells.fill(h,(y+i+30)*120+x+60,(y+i+30)*120+x+60+width);
    };
    const range=Math.floor(8+rand()*28),width=3+Math.floor(rand()*15);
    if(mode==="bend"){
      // Blind bend with a broken inner edge, overgrown verges and a low
      // obstacle at the exit. Vary the approach bearing independently.
      const side=rand()<.5?1:-1, radius=9+rand()*29, lane=3+rand()*5;
      const shift=rand()*8-4;
      for(let j=0;j<29;j++){
        const mid=shift+side*radius*(1-Math.cos(j/radius));
        for(const sign of [-1,1]){
          if(sign===side && rand()<.25)continue;
          const edge=Math.round(mid+sign*lane);
          wall(edge-(sign<0?2:0),range+j,3,1,4+rand()*12);
        }
      }
      if(rand()<.6)wall(Math.round(shift+side*3),range+12,2,3,1+rand()*7);
    }else if(mode==="grove"){
      // Thin isolated posts can fall between rays. Include a second,
      // staggered row and unseen space behind it.
      for(let j=0;j<18;j++){
        wall(Math.round((rand()-.5)*26),range+Math.floor(rand()*23),
          1+Number(rand()<.18),1+Number(rand()<.18),5+rand()*12);
      }
    }else if(mode==="pass"){
      // A narrowing pass then an offset exit. No obstacles at spawn.
      const offset=(rand()-.5)*10, drift=(rand()-.5)*.8;
      for(let j=0;j<28;j++){
        const mid=Math.round(offset+j*drift),gap=Math.round(1+Math.abs(j-13)*.45);
        wall(mid-gap-4,range+j,4,1,12);
        wall(mid+gap,range+j,4,1,12);
      }
    }else if(mode==="crossings"){
      // Withheld geometries use one stick throughout, just like the deployed
      // short-horizon warning target. Keep the gate and lane off the launch pad.
      const offset=Math.round((rand()-.5)*14),gap=1+Math.floor(rand()*6);
      const phase=Math.floor(rand()*4);
      if(phase===0){
        wall(-32,range,32+offset-gap,4,12);
        wall(offset+gap,range,32-offset-gap,4,12);
      }else if(phase===1){
        for(let k=-3;k<=3;k++) wall(offset+k*5,range,1,1,7);
      }else if(phase===2){
        const slope=rand()>.5?1:-1;
        for(let k=-10;k<=10;k++) wall(k,range+11+slope*k,1,2,9);
      }else{
        wall(offset-4,range,8,6,1+rand()*5);
        wall(offset-7,range+9,14,3,8);
      }
      for(const side of [-1,1])wall(side*(4+Math.floor(rand()*8)),6,2,range,9);
    }else{
      wall(Math.floor((rand()-.5)*(seed%5===0?27:3)-width/2),range,width,2+Math.floor(rand()*6),6+rand()*16);
      for(const side of [-1,1])wall(side*(6+Math.floor(rand()*12)),6+Math.floor(rand()*32),3,10,3+rand()*8);
    }
    const cfg={...defaults,wind:rand()*2,weather:["clear","fog","rain","cloud"][Math.floor(rand()*4)],
      assist:rand()>.5?"bypass":"course"};
    const sim=new Pilot({field,home:point(),actors:[],places:[],map:"approach"},cfg);
    sim.command({kind:"mode",mode:manual?"manual":"assist"});
    if(!sim.command({kind:"launch"}))throw Error("Launch rejected");
    const s=sim.s,frames=[],samples=[];
    let prior;
    let braking=false;
    const speed=.52+.48*rand(),lateral=(rand()-.5)*.18;
    for(let step=0;step<1440&&s.armed;step++){
      if(step===288)sim.command({kind:"input",axes:[lateral,speed,0,0]});
      const origin=pairs && (step+1)%24===0 ? {...s.p}:undefined;
      const yaw=s.yaw;
      sim.step();
      if(step<288||!s.armed)continue;
      if(pairs ? !origin : step%24!==0)continue;
      if(pairs){
        if(Math.abs(s.t-s.scan)>1e-6)throw Error("Unsynchronised training scan");
        const sweep={p:origin,ranges:s.range,yaw,range:Math.min(36,s.sight)};
        if(prior && s.speed>.25){
          // Perturb only the estimated pose. Labels compare the corrected
          // estimate with the synchronized simulator pose, never an input.
          for(const magnitude of [.012,.06,.16,.29]){
            const bearing=rand()*Math.PI*2;
            const x=magnitude*Math.sin(bearing),y=magnitude*Math.cos(bearing);
            const observed={...sweep,p:point(origin.x+x,origin.y+y,origin.z)};
            const m=register(prior,observed);
            if(!m)continue;
            const improves=Math.hypot(x+.1*m.x,y+.1*m.y)<magnitude;
            samples.push([...alignment(prior,observed,m).map(a=>Math.round(a*10000)/10000),Number(improves)]);
          }
        }
        prior=sweep;
      }
      const beams=[0,5,10,15,20].map(i=>Math.round(100*Math.min(...s.range.slice(i,i+5))));
      const brake=s.reason==="clearance";
      frames.push([...beams,Math.round(s.speed*100),Math.round(s.rate*100),Number(brake)]);
      if(brake)braking=true;
    }
    const outcome=s.crash?"impact":braking?"brake":"clear";
    totals[outcome]++;totals.frames+=frames.length;
    await file.writeFile(JSON.stringify([seed,manual,outcome,frames])+"\n");
    if(samples.length)await pairs.writeFile(JSON.stringify([seed,samples])+"\n");
  }
  console.log(begin,totals);
}finally{
  await pairs?.close();
  await file?.close();
  await service.close();
}
