// Generate local RGB statistics and synchronized ranges for guidance.py --optics.
// npm run sample:optics -- OUTPUT [stations per scene]. Haining is opt-in.
import {open} from 'node:fs/promises';
import {chromium} from 'playwright';
import {createServer} from 'vite';

const [output, count='90']=process.argv.slice(2);
const stations=Number(count);
if(!output || !Number.isInteger(stations) || stations<1 || stations>2000)
  throw new Error('Expected output path and 1 to 2000 stations');
const campus=process.env.DRONEDREAM_HAINING==='1';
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
  [campus?'haining':'university courtyard with trees',16],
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
  browser=await chromium.launch({channel:'chromium',headless:true});
  const page=await browser.newPage();
  await page.route('**/*',route=>route.request().url().startsWith('http://127.0.0.1:5173/')?route.continue():route.abort());
  await page.goto('http://127.0.0.1:5173/fly',{waitUntil:'domcontentloaded'});
  file=await open(output,'wx');
  for(const set of [landscapes,scenes]) for(const [index,[words,hour,weather='clear']] of set.entries()){
    const records=await page.evaluate(async ({index,words,hour,weather,stations,seasonal})=>{
      const mod=key=>import('/src/features/flight/'+key+'.ts');
      const [{Pilot,defaults},{loadWorld},{camera,lens},{height},{outline,address}]=
        await Promise.all(['control/pilot','world/load','view/camera','world/space','world/mind'].map(mod));
      const signal=new AbortController().signal;
      const id=seasonal?index*593+742:index*779+483;
      const data=await loadWorld(words==='haining'?words:address(outline(words,id).spec),signal);
      const w=data.world,el=document.createElement('canvas');
      el.style.cssText='position:fixed;left:-300px;width:160px;height:90px';
      document.body.append(el);
      const view=await camera(el,data,'depth',signal);
      try{
        let seed=(seasonal?3240:871)+index;
        const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
        const cfg={...defaults,hour,weather},pilot=new Pilot(w,cfg),s=pilot.s;
        const rows=[];
        for(let i=0;i<stations;i++){
          const x=w.home.x+(rand()-.5)*135,y=w.home.y+(rand()-.5)*135;
          const z=seasonal?2+rand()*7:1.8+rand()*9;
          if(height(w.field,x,y,.6)>=z-.7)continue;
          s.p={x,y,z};s.t+=1;pilot.sense();view.draw(s,cfg,{...lens,quality:1});
          const start=rand()*Math.PI*2;
          for(let j=0;j<10;j++){
            s.yaw=start+j*Math.PI/5;s.t+=.1;pilot.sense();
            const target=[8,11,14].map(k=>Math.min(...s.range.slice(k,k+3)));
            await view.observe(s,cfg,cells=>rows.push([index,i,cells,target,seasonal]));
          }
        }
        return rows;
      }finally{view.dispose();el.remove();}
    },{index,words,hour,weather,stations,seasonal:set===scenes});
    for(const row of records)if(row[2].length!==192)throw new Error('Optical frame missing');
    if(records.length)await file.writeFile(records.map(row=>JSON.stringify(row)).join('\n')+'\n');
    console.log(index<5?'train':'evaluate',words,records.length);
  }
}finally{
  await file?.close();
  await browser?.close();
  await server.close();
}
