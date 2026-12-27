// Generate reproducible scene briefs, neighbourhood probes and collision profiles.
// Run from apps/web. Only synthetic worlds are sampled, never saved user worlds.
import {open} from "node:fs/promises";
import {createServer} from "vite";

const [, , output, size="50000",mode="classic"]=process.argv;
if(!["classic","varied"].includes(mode)) throw Error("Choose classic or varied briefs");
const count=Number(size);
if(!output || !Number.isSafeInteger(count) || count<100 || count>50000)
  throw Error("Expected output file and 100–50000 layouts");
const locations=["村庄","小镇","田野","森林","城市","天空之城","山谷","港口"];
const marks=["红砖钟楼","水晶灯塔","木屋","风车","瀑布","拱桥","玻璃大厦","观星塔",
  "巨型蘑菇","漂浮的花园","山顶寺庙","帆船"];
const plants=["枫树","松林","樱花树","竹林","向日葵","棕榈树","银杏树","柳树"];
const sky=["黄昏","清晨","中午","雨中","大雪中","薄雾里","夜晚"];
const settings=["湖畔","山脚","河边","海岸","丘陵","草原","云海上方","沙丘旁","峡谷中","海岛上"];
const forms=[
  (t,l,p,m,v)=>`想在${l}看${p}，${t}的${m}周围长着${v}`,
  (t,l,p,m,v)=>`${v}围绕着${m}。远处是${l}的${p}。时间设在${t}`,
  (t,l,p,m,v)=>`给我一片${v}和一座${m}，背景是${p}，${t}，${l}`,
  (t,l,p,m,v)=>`从${l}的${p}起飞，穿过云层进入${t}的${m}与${v}之间`,
  (t,l,p,m,v)=>`在${l}建造${p}，保留${v}，让${m}在${t}亮起来`,
  (t,l,p,m,v)=>`${t} · ${p} · ${m} · ${v} · ${l}`,
];
if(mode==="varied") {
  marks.splice(0,12,"山间车站","滨海灯塔","花园温室","运河水车","悬崖瀑布","石桥","冰晶宫殿","木制风车",
    "漂浮观景台","发光蘑菇林","星空天文台","空中帆船");
  settings.push("冰川脚下","红树林里","火山口","岩石海湾","云层下方","盐湖岸边");
}
const service=await createServer({server:{middlewareMode:true,watch:null,hmr:false,ws:false},appType:"custom",logLevel:"error"});
let file;
try {
  const {outline}=await service.ssrLoadModule("/src/features/flight/world/mind.ts");
  const {tile,span}=await service.ssrLoadModule("/src/features/flight/world/atlas.ts");
  file=await open(output,"wx");
  const splits={fit:0,validation:0,test:0};
  const phrases=new Set();
  let chunk="",checks=0;
  for(let i=0;i<count;i++) {
    // A full cycle through the Cartesian product, with separate landmark families.
    const idx=i*997+271;
    let code=idx;
    function pick(values) {
      const value=values[code%values.length];
      code=Math.floor(code/values.length);
      return value;
    }
    const mark=pick(marks),place=pick(locations),plant=pick(plants),time=pick(sky),land=pick(settings);
    const prompt=mode==="varied"?forms[(i*7+Math.floor(i/12))%forms.length](time,land,place,mark,plant):
      `${time}，${land}的${place}，${mark}旁有${plant}`;
    if(phrases.has(prompt))throw Error("Repeated brief");
    phrases.add(prompt);
    const split=marks.indexOf(mark)<8?"fit":marks.indexOf(mark)<10?"validation":"test";
    const seed=(Math.imul(i+1+(mode==="varied"?50000:0),2654435761)+1397)>>>0;
    const {spec}=outline(prompt,seed);
    if(!spec.design)throw Error("Expected an outdoor layout");
    const atlas={design:spec.design,seed,density:spec.density};
    const u=(seed%11)-5,v=(seed>>>16)%11-5;
    const region=tile(atlas,u,v);
    const profile=new Array(64).fill(0);
    for(let k=0;k<region.cells.length;k++){
      const bin=Math.floor(k%span/12)+8*Math.floor(k/(12*span));
      profile[bin]=Math.max(profile[bin],Math.round(region.cells[k]*10));
    }
    if(!profile.every(Number.isFinite))throw Error("Invalid geometry");
    if(i%40===0) {
      const other={...atlas};
      tile(other,u+1,v);
      const repeat=tile(other,u,v);
      if(repeat.cells.some((z,i)=>z!==region.cells[i]) ||
         JSON.stringify(repeat.blocks)!==JSON.stringify(region.blocks))throw Error("Layout changed on revisit");
      checks++;
    }
    const {cover,relief,water,street=.35,motifs}=atlas.design;
    const families=motifs.map((m,k)=>[m.reach??(k+.5)/motifs.length,m.neighbours??m.family??"other"]);
    chunk+=JSON.stringify({prompt,seed,split,u,v,cover,relief,water,street,families,profile})+"\n";
    splits[split]++;
    if((i+1)%250===0 || i+1===count){
      await file.writeFile(chunk);
      chunk="";
      if((i+1)%5000===0)console.log(i+1,checks);
    }
  }
  console.log("Scene families",splits,"consistent revisits",checks);
}finally{
  await file?.close();
  await service.close();
}
