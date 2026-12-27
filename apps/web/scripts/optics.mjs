// Generate local RGB statistics and synchronized ranges for guidance.py --optics.
// npm run sample:optics -- OUTPUT [stations per scene] [shard]. Haining is opt-in.
import {open,readFile} from 'node:fs/promises';
import {chromium} from 'playwright';
import {createServer} from 'vite';

const [output, count='90', shard='0', option]=process.argv.slice(2);
const landmarks=option==='--landmarks',mode=landmarks?undefined:option;
if(mode&&mode!=='--resume')throw new Error('Expected --resume or no flag');
const series=Number(shard);
if(!Number.isInteger(series)||series<0||series>40000) throw new Error('Expected shard from 0 to 40000');
const stations=Number(count);
if(!output || !Number.isInteger(stations) || stations<1 || stations>2000)
  throw new Error('Expected output path and 1 to 2000 stations');
const campus=process.env.DRONEDREAM_HAINING==='1' && !series;
// Keep validation subjects disjoint from training even when capturing several shards.
const themes=[
  ['pine village with a bell tower','violet city with a clock tower','wetland forest','windmills by a canal','lakeside town with red roofs',
   'valley of cherry trees and stone gates','lanterns along the harbor at night','an orchard with a greenhouse'],
  ['rustic farmland with a silo','dense forest with hanging bridges','skyscrapers along a river','ancient village with stone streets','white city under snow',
   'waterfalls by a cliffside temple','blue mushroom forest with starry arches'],
];
const contexts=['in the mountains','by the sea','with winding paths','under a golden sky','with green courtyards','on floating islands'];

const scenes=[
  ['alpine mountain village with a waterfall',12,'rain'],
  ['city of stained glass spires',8,'clear'],
  ['forest full of old lanterns',10,'cloud'],
  ['bamboo forest village',17,'snow'],
  ['coast with a tower and harbor',14,'clear'],
  ['forest village with windmills',13,'cloud'],
  ['crystal city and waterfalls',15,'rain'],
];
const landscapes=[
  ['university courtyard with trees',16],
  ['alpine village with flowering trees',12],
  ['misty modern glass city',10],
  ['bamboo forest by a river',17],
  ['sunset on medieval stone towers',14],
  [campus?'haining':'old town shaded by trees',9],
  ['coastal town with a stone bridge',15],
  ['forest and a windmill',12],
];
// Run the real camera in isolation. Never send source imagery, flight history
// or labels to a service, and never expose the development server off-host.
const server=await createServer({server:{host:'127.0.0.1',port:5173,strictPort:true,watch:null,hmr:false},logLevel:'error'});
let browser,file;
try{
  await server.listen();
  browser=await chromium.launch({channel:process.env.PLAYWRIGHT_CHANNEL||'chromium',headless:true});
  const page=await browser.newPage();
  await page.route('**/*',route=>route.request().url().startsWith('http://127.0.0.1:5173/')?route.continue():route.abort());
  // A blank same-origin document keeps routing and app reloads out of a capture.
  const url='http://127.0.0.1:5173/optics';
  await page.route(url,route=>route.fulfill({contentType:'text/html',body:'<!doctype html><body></body>'}));
  await page.goto(url);
  const ready=new Map();
  if(mode){
    const input=await readFile(output,'utf8');
    if(input&&!input.endsWith('\n'))throw new Error('Incomplete frame at end of capture');
    for(const line of input.split('\n').filter(Boolean)){
      const [index,station,cells,target,seasonal,scene]=JSON.parse(line);
      const set=seasonal?scenes:landscapes;
      if(!set[index] || !Number.isInteger(station)||station<0||station>=stations||
          cells.length!==192||target.length!==3||!target.every(v=>Number.isFinite(v)&&v>0))
        throw new Error('Invalid capture row');
      const words=series?themes[Number(seasonal)][index]+' '+contexts[(series+index)%contexts.length]:set[index][0];
      const id=series*100000+(seasonal?index*593+8849:index*779+14970);
      if(scene!==(words==='haining'?words:words+'|'+id))throw new Error('Different scene or shard');
      if(!ready.has(scene))ready.set(scene,new Map());
      const group=ready.get(scene);
      group.set(station,(group.get(station)??0)+1);
    }
    for(const group of ready.values())if([...group.values()].some(n=>n!==10))
      throw new Error('Expected ten views per recorded station');
  }
  file=await open(output,mode?'a':'wx');
  if(landmarks)await collectSites(page,file);
  else for(const set of [landscapes,scenes]) for(const [index,[prompt,noon,weather='clear']] of set.entries()){
    const words=series?themes[Number(set===scenes)][index]+' '+contexts[(series+index)%contexts.length]:prompt;
    const hour=series?[7,18,11,16,9,14,17,13][(series+index)%8]:noon;
    const id=series*100000+(set===scenes?index*593+8849:index*779+14970);
    const scene=words==='haining'?words:words+'|'+id;
    const completed=[...(ready.get(scene)?.keys()??[])];
    const records=await page.evaluate(async ({index,words,hour,weather,stations,seasonal,series,id,scene,completed})=>{
      const mod=key=>import('/src/features/flight/'+key+'.ts');
      const [{Pilot,defaults},{loadWorld},{camera,lens},{height},{outline,address}]=
        await Promise.all(['control/pilot','world/load','view/camera','world/space','world/mind'].map(mod));
      const signal=new AbortController().signal;
      const data=await loadWorld(words==='haining'?words:address(outline(words,id).spec),signal);
      const w=data.world,el=document.createElement('canvas');
      el.style.cssText='position:fixed;left:-300px;width:160px;height:90px';
      document.body.append(el);
      const view=await camera(el,data,'depth',signal);
      try{
        let seed=(seasonal?3240:871)+index+series*109673;
        const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
        const cfg={...defaults,hour,weather},pilot=new Pilot(w,cfg),s=pilot.s;
        const rows=[],done=new Set(completed);
        for(let i=0;i<stations;i++){
          const x=w.home.x+(rand()-.5)*135,y=w.home.y+(rand()-.5)*135;
          const z=seasonal?2+rand()*7:1.8+rand()*9;
          if(height(w.field,x,y,.6)>=z-.7)continue;
          const start=rand()*Math.PI*2;
          if(done.delete(i)){s.t+=2;s.yaw=start+9*Math.PI/5;continue;}
          s.p={x,y,z};s.t+=1;pilot.sense();view.draw(s,cfg,{...lens,quality:1});
          for(let j=0;j<10;j++){
            s.yaw=start+j*Math.PI/5;s.t+=.1;pilot.sense();
            const target=[8,11,14].map(k=>Math.min(...s.range.slice(k,k+3)));
            await view.observe(s,cfg,cells=>rows.push([index,i,cells,target,seasonal,scene]));
          }
        }
        if(done.size)throw new Error('Recorded station no longer fits the world');
        return rows;
      }finally{view.dispose();el.remove();}
    },{index,words,hour,weather,stations,seasonal:set===scenes,series,id,scene,completed});
    for(const row of records)if(row[2].length!==192)throw new Error('Optical frame missing');
    if(records.length)await file.writeFile(records.map(row=>JSON.stringify(row)).join('\n')+'\n');
    console.log(index<5?'train':'evaluate',words,records.length);
  }
}finally{
  await file?.close();
  await browser?.close();
  await server.close();
}

// Only generated, local worlds. Split by whole world before any pose or
// weather augmentation. Instance hits provide labels, never input features.
async function collectSites(page,file){
  for(let index=0;index<stations;index++){
    const id=index+series*2000;
    const rows=await page.evaluate(async id=>{
      const mod=key=>import('/src/features/flight/'+key+'.ts');
      const [{Pilot,defaults},{loadWorld},{camera,lens},{vantage},{outline,address},{appearance}]=
        await Promise.all(['control/pilot','world/load','view/camera','world/space','world/mind','view/vision'].map(mod));
      const kinds=['钟楼','步行桥','灯塔','风车'];
      const themes=['山谷小镇','海边','森林村落','云端城市','田野','雪山边','梦幻岛屿','小河畔'];
      const materials=['红砖','金色','白色','蓝色','木制','黑色','银色'];
      const series=Math.floor(id/2000);
      const riverside=series%3===2;
      const pair=(riverside?
        [['城堡','热气球'],['塔楼','飞艇'],['风车','钟楼'],['红砖房','石桥'],
          ['松林','码头'],['灯塔','城堡'],['山坡','磨坊'],['飞艇','星环拱门']]:
        [['钟楼','石桥'],['风车','灯塔'],['木桥','风车'],['灯塔','钟楼'],
          ['城堡','热气球'],['石桥','灯塔'],['风车','钟楼'],['飞艇','星环拱门']])[id%8];
      // A second waypoint sees the subject from a different bearing.
      // Swap foreground and background, retaining whole-world holdouts.
      const oblique=series%2 || riverside;
      if(oblique)pair.reverse();
      const words='生成'+(riverside?'小河畔':themes[(id*5+Math.floor(id/8))%8])+'，'+
        pair.map((name,i)=>materials[(id*3+i)%7]+name).join('和');
      const signal=new AbortController().signal;
      const data=await loadWorld(address(outline(words,3053+id*773).spec),signal);
      const w=data.world,canvas=document.createElement('canvas');
      canvas.style.cssText='position:fixed;left:-300px;width:160px;height:90px';
      document.body.append(canvas);
      const view=await camera(canvas,data,'depth',signal);
      const small=document.createElement('canvas');
      small.width=96;small.height=54;
      const ctx=small.getContext('2d',{willReadFrequently:true});
      try{
        const rows=[],s=new Pilot(w,defaults).s;
        for(const p of w.places.slice(0,3)){
          const label=kinds.indexOf(p.name)+1;
          for(let i=0;i<(label?12:6);i++){
            const pos=vantage(w.field,w.home,p,oblique?[p.distance,12,.9*p.distance,1.16*p.distance][i%4]:
              p.distance*(i<4?1:[.87,1.1,1.25][i%3]),
              oblique?[0,.55,-.55,.7,-.7,1,-1,.3,-.3,1.5,-1.5,Math.PI][i]:
              i===0?0:i===1?.75:i===2?-.75:i*.71);
            if(!pos?.look)continue;
            const cfg={...defaults,hour:(oblique?[6.5,17.8,18.2,7,15,12]:[16.5,11,8,13,17,10])[(i+id)%6],
              weather:['clear','clear','cloud','rain','snow'][(id+i)%5]};
            s.t+=.3;s.day=cfg.hour;s.p={x:pos.x,y:pos.y,z:pos.z};s.capture=1;
            s.stops=[{...pos,place:p.en}];
            view.draw(s,cfg,{...lens,quality:1});
            const frame=await view.draw(s,cfg,{...lens,quality:1},false,true);
            const hit=view.framed(p.en);
            if(!hit?.hits)continue;
            ctx.drawImage(frame,0,0,96,54);
            rows.push([id,label,appearance(ctx.getImageData(0,0,96,54).data)]);
          }
        }
        return rows;
      }finally{view.dispose();canvas.remove();}
    },id);
    if(!rows.length)throw new Error('No visible subject in world '+id);
    await file.writeFile(rows.map(row=>JSON.stringify(row)).join('\n')+'\n');
    console.log('world',id,'labels',rows.map(r=>r[1]).join(''));
  }
}
