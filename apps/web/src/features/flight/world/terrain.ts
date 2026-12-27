import land from "../models/land.json";
import habitat from "../models/habitat.json";
import {dense,network} from "../models/infer";
import geology from "../models/geology.json";
import {exposure,habitat as suitability,type Earth} from "./geography";

// World coordinates stay absolute. A survey patch is a learned reconstruction of a
// coarse guide. Overlapping, reflected patches avoid stamping their edges into terrain.
const {side,fields,rolling}=geology;
const decoded:(Uint8Array|undefined)[]=[];
const masks:(Uint8Array|undefined)[]=[];
export const ecology={
  gap:network(["缺失地表推测","Occluded land cover"],land.gap.layers,24,1,
    ()=>land.gap.temperature>=.25 && land.gap.temperature<=4),
  ecotone:network(["地物分布","Land probabilities"],land.ecotone.layers,24,1,
    ()=>land.ecotone.temperatures.length===4 && land.ecotone.temperatures.every(t=>t>=.25 && t<=4)),
  topology:network(["地表连通性","Land connectivity"],land.topology.layers,49,7),
  regional:network(["跨区域地表补全","Regional land cover"],land.regional.layers,21,7,
    ()=>land.regional.atlas.length===7 && land.regional.atlas.every(group=>group.length===8 &&
      group.every(([code,mask])=>/^[NS]\d{2}[WE]\d{3}$/.test(code) && atob(mask).length===2304))),
  land:network(["地表邻域补全","Land cover context"],land.layers,21,7,
    ()=>land.atlas.length===7 && land.atlas.every(group=>group.length===8 &&
      group.every(sheet=>atob(sheet).length===2304))),
  forest:network(["林地与常年冰雪","Tree cover and persistent ice"],habitat.cover,7,2,
    ()=>habitat.stands.length>0 && habitat.stands.every(s=>atob(s).length===1600)),
  deposition:network(["相对积雪深度","Relative snow depth"],habitat.snow,5,1)
};
const ease=(t:number)=>t<=0?0:t>=1?1:t*t*(3-2*t);
const mix=(a:number,b:number,t:number)=>a+(b-a)*t;
function patch(seed:number,i:number,j:number,x:number,y:number,soft:boolean,channel:number) {
  let h=seed^Math.imul(i,0x68bc21eb)^Math.imul(j,0x2db3354b);
  h=Math.imul(h^(h>>>16),0x7feb352d);
  h=(h^(h>>>15))>>>0;
  if(channel===2){
    const i=h%habitat.stands.length;
    const mask=masks[i]??=Uint8Array.from(atob(habitat.stands[i]),c=>c.charCodeAt(0));
    const u=(h&256?1-x:x)*39,v=(h&512?1-y:y)*39;
    const col=Math.min(38,Math.floor(u)),row=Math.min(38,Math.floor(v)),k=row*40+col;
    return mix(mix(mask[k],mask[k+1],u-col),mix(mask[k+40],mask[k+41],u-col),v-row)/255;
  }
  const index=soft?h%rolling:rolling+h%(fields.length-rolling);
  const a=decoded[index]??=Uint8Array.from(atob(fields[index]),c=>c.charCodeAt(0));
  const u=(h&256?1-x:x)*(side-1),v=(h&512?1-y:y)*(side-1);
  const s=h&1024?v:u,t=h&1024?u:v;
  const col=Math.min(side-2,Math.floor(s)),row=Math.min(side-2,Math.floor(t));
  const k=(row*side+col)*2+channel,l=k+side*2;
  return mix(mix(a[k],a[k+2],s-col),mix(a[l],a[l+2],s-col),t-row)/255;
}

function layer(seed:number,x:number,y:number,soft=false,channel=0) {
  const i=Math.floor(x),j=Math.floor(y),u=x-i,v=y-j;
  const p=(a:number,b:number)=>patch(seed,i-a,j-b,(u+a)/1.5,(v+b)/1.5,soft,channel);
  const south=u<.5?mix(p(1,0),p(0,0),ease(u*2)):p(0,0);
  if(v>=.5)return south;
  const north=u<.5?mix(p(1,1),p(0,1),ease(u*2)):p(0,1);
  return mix(north,south,ease(v*2));
}

// Context is addressed by absolute metres, never by the order of requests.
// Fields align with the WorldCover training channels. Read only the rings
// around each missing pixel. Blend overlapping samples before placing props.
const table=new Map<string,number[]>();
const source:Uint8Array[]=[];
// Must match training.scaling.geometry. Each block counts paths rather than
// compass directions, so rotating or reflecting the atlas preserves the scores.
const offsets=[1,49,48,47,-1,-49,-48,-47];
function likelihood(rows:number[][],expert:typeof ecology.ecotone,temperature:number){
  const logits=rows.map(row=>expert.predict(row)[0]);
  const peak=Math.max(...logits);
  const p=logits.map(v=>Math.exp((v-peak)/temperature)),total=p.reduce((a,b)=>a+b);
  return p.map(v=>v/total);
}

// Match training.gaps.evidence. Only the first observed class on each
// bearing votes. Do not replace unknown atlas pixels with our own guesses.
function observed(data:Uint8Array,centre:number){
  const rows=Array.from({length:7},(_,c)=>{
    const row=new Array<number>(24).fill(0);
    row[17+c]=1;
    return row;
  });
  let visible=0;
  const distance=offsets.map(d=>{
    for(let r=1;r<=10;r++)if(data[centre+r*d]<7)return r;
    return 0;
  });
  for(let i=0;i<8;i++){
    const r=distance[i];
    if(!r)continue;
    visible++;
    const d=offsets[i],side=offsets[(i+2)%8],at=centre+r*d,c=data[at];
    const k=(i%2)*8,row=rows[c],power=.25/r;
    row[k]+=.25;
    row[k+1]+=power;
    if(r<10){
      if(data[at+d]===c)row[k+2]+=power;
      if(data[at+side]===c)row[k+3]+=power*.5;
      if(data[at-side]===c)row[k+3]+=power*.5;
    }
    row[k+4]+=power/r;
    for(let shift=1;shift<=2;shift++){
      const j=(i+2*shift)%8,other=distance[j];
      if(other && data[centre+other*offsets[j]]===c)row[k+4+shift]+=.5/(r+other);
    }
    for(const entry of rows)entry[k+7]+=power;
  }
  if(!visible)return rows.map(()=>1/7);
  for(const entry of rows)entry[16]=visible*.125;
  return likelihood(rows,ecology.gap,land.gap.temperature);
}

export function neighbourhood(data:Uint8Array,x:number,y:number,topology:boolean){
  const features=new Array<number>(topology?49:21).fill(0);
  for(let j=-10;j<=10;j++)for(let i=-10;i<=10;i++){
    const d=Math.max(Math.abs(i),Math.abs(j));
    if(!d)continue;
    const k=data[(y+j)*48+x+i]*3;
    if(k>=21)continue;
    features[k+(d<2?0:d<5?1:2)]+=1/(d<2?8:d<5?72:360);
  }
  if(topology){
    const centre=y*48+x;
    for(let i=0;i<8;i++){
      const delta=offsets[i],c=data[centre+delta];
      if(c>6)continue;
      if(i%2===0)features[21+c]+=.25;
      if(i<4 && data[centre-delta]===c)features[28+c]+=.25;
      if(data[centre+offsets[(i+1)%8]]===c)features[35+c]+=.125;
      if(data[centre+2*delta]===c)features[42+c]+=.125;
    }
  }
  return features;
}
// Same four oriented stencils as training.ecology.context. Each candidate
// competes using the same weights. Unknown cells support no category.
export function distribution(data:Uint8Array,x:number,y:number) {
  const centre=y*48+x;
  let missing=0;
  for(const d of offsets)if(data[centre+d]>=7 && ++missing>=3)return observed(data,centre);
  const f=neighbourhood(data,x,y,true);
  const rows=Array.from({length:7},(_,c)=>{
    const row=new Array<number>(24).fill(0);
    for(let k=0;k<3;k++)row[k]=f[c*3+k];
    for(let k=0;k<4;k++)row[k+3]=f[21+7*k+c];
    row[17+c]=1;
    return row;
  });
  for(let i=0;i<8;i+=2){
    const d=offsets[i],side=offsets[(i+2)%8],at=centre+d;
    const a=data[at],outer=data[at+d],left=data[at+side],right=data[at-side];
    if(outer<7)rows[outer][9]+=.25;
    if(left<7){
      if(left===right)rows[left][14]+=.25;
      if(left===data[centre+2*(d+side)])rows[left][16]+=.25;
    }
    if(a>=7)continue;
    const row=rows[a];
    if(a===data[centre-d])row[7]+=.25;
    if(a===outer){
      row[8]+=.25;
      if(a===data[at+2*d])row[10]+=.25;
    }
    if(a===left && a===right)row[11]+=.25;
    if(a===data[centre+side]){
      row[12]+=.25;
      if(a===left)row[13]+=.25;
    }
    if(a===data[at+d+side])row[15]+=.125;
    if(a===data[at+d-side])row[15]+=.125;
  }
  const votes=Math.max(...rows.map(row=>row[0]))*8;
  const temperature=land.ecotone.temperatures[Math.max(0,votes-5)];
  return likelihood(rows,ecology.ecotone,temperature);
}
type Context=boolean|"ecotone";
export function context(design:Relief):Context {
  return design.ecotone && design.topology?"ecotone":!!design.topology;
}
function inferLand(sheet:number,x:number,y:number,topology:Context){
  const id=(sheet+(topology==="ecotone"?224:topology?112:0))*2304+y*48+x;
  const known=landCells.get(id);
  if(known)return known;
  const regional=sheet>=56;
  const data=source[sheet]??=Uint8Array.from(atob(regional?
    land.regional.atlas[(sheet-56)>>3][sheet%8][1]:land.atlas[sheet>>3][sheet%8]),c=>c.charCodeAt(0));
  if(topology==="ecotone"){
    const result=distribution(data,x,y);
    landCells.set(id,result);
    return result;
  }
  const features=neighbourhood(data,x,y,topology);
  const logits=(topology?ecology.topology:regional?ecology.regional:ecology.land).predict(features);
  const p=logits.map(Math.exp),sum=p.reduce((a,b)=>a+b);
  const result=p.map(v=>v/sum);
  landCells.set(id,result);
  return result;
}
const landCells=new Map<number,number[]>();
// The atlas is tiny. Prefer a real neighbourhood at a similar absolute
// latitude without making it the only example the generator can use.
const latitudes=land.regional.atlas.map(group=>group.map(([code])=>
  Math.abs((code[0]==="S"?-1:1)*Number(code.slice(1,3))+1.5)));
function cell(seed:number,weights:number[],x:number,y:number,latitude:number|undefined,topology:Context) {
  const id=[seed,...weights,x,y,latitude,topology].join(",");
  const known=table.get(id);
  if(known)return known;
  const sum=weights.reduce((a,b)=>a+b);
  const left=Math.floor(x/18),bottom=Math.floor(y/18);
  const result=new Array<number>(7).fill(0);
  for(let i=left-1;i<=left;i++)for(let j=bottom-1;j<=bottom;j++){
    const u=x-i*18,v=y-j*18;
    if(u>=28 || v>=28)continue;
    const fade=(t:number)=>t<10?ease(t/10):t>=18?1-ease((t-18)/10):1;
    const f=fade(u)*fade(v);
    if(f===0)continue;
    let h=seed^Math.imul(i,0x9e3779b1)^Math.imul(j,0x85ebca6b);
    h=Math.imul(h^(h>>>16),0x7feb352d);
    h=Math.imul(h^(h>>>15),0x846ca68b);
    h=(h^(h>>>16))>>>0;
    let target=h/4294967296*sum,k=0;
    while(k<6 && target>=weights[k])target-=weights[k++];
    let slot=h&7;
    if(latitude!==undefined){
      const other=(h>>>8)&7;
      const diff=(i:number)=>Math.abs(latitudes[k][i]-Math.abs(latitude));
      if(diff(other)<diff(slot))slot=other;
    }
    const p=inferLand((latitude===undefined?0:56)+k*8+slot,10+(h&8?27-u:u),10+(h&16?27-v:v),topology);
    for(let c=0;c<7;c++)result[c]+=p[c]*f;
  }
  if(table.size>=8192)table.delete(table.keys().next().value!);
  table.set(id,result);
  return result;
}
export function landUse(seed:number,weights:number[],x:number,y:number,latitude?:number,topology:Context=false){
  const u=x/12,v=y/12,i=Math.floor(u),j=Math.floor(v);
  const a=cell(seed,weights,i,j,latitude,topology),b=cell(seed,weights,i+1,j,latitude,topology);
  const c=cell(seed,weights,i,j+1,latitude,topology),d=cell(seed,weights,i+1,j+1,latitude,topology);
  const at=(k:number)=>mix(mix(a[k],b[k],u-i),mix(c[k],d[k],u-i),v-j);
  return {trees:at(0),open:at(1),crop:at(2),built:at(3),rock:at(4),ice:at(5),water:at(6)};
}

export type Relief={earth?:Earth;region?:number[];topology?:boolean;ecotone?:boolean;coast?:"shore"|"ocean";crops?:boolean;landform?:number; wilderness?:boolean; dry?:boolean; water?:number; snowpack?:number;cover?:number};
export const step=2, width=49;
export type Surface={height:Float32Array;fields:Float32Array; canopy:Float32Array;normal:Float32Array;channel:Float32Array;snow:Float32Array;ice:Float32Array};
const index=(u:number,v:number)=>v*width+u;
// The river's lateral displacement is shared by both walls. Short tributaries,
// shoulders and vegetation come from the same fields at different wavelengths.
export function valley(seed:number,y:number){
  const a=(seed%3141)*.002;
  return 46*(Math.sin(y*.008+a)-Math.sin(a))+12*(Math.sin(y*.024-a)+Math.sin(a));
}

const surfaces=new WeakMap<Relief,Map<string,Surface>>();
export function surface(seed:number,design:Relief,cx:number,cy:number):Surface {
  let cache=surfaces.get(design);
  if(!cache){cache=new Map();surfaces.set(design,cache);}
  const key=[seed,cx,cy,design.earth,design.region,context(design),design.coast,design.crops,design.dry,design.water,design.wilderness,design.landform,design.snowpack,design.cover].join(",");
  const tile=cache.get(key);
  if(tile)return tile;
  const result=decode(seed,design,cx,cy);
  if(cache.size>=104)cache.delete(cache.keys().next().value!);
  cache.set(key,result);
  return result;
}
function decode(seed:number,design:Relief,cx:number,cy:number):Surface {
  const fields=new Float32Array(width*width),height=new Float32Array(width*width),canopy=new Float32Array(width*width);
  const strength=design.landform??0,soft=strength<.48;
  const river=(!design.dry || !!design.earth) && (design.water??0)>0;
  const a=(seed%3141)*.002;
  const halo=design.ecotone?2:0,pad=3+halo,n=width+2*pad;
  const padded=new Float32Array(n*n),normal=new Float32Array(width*width*3),channel=new Float32Array(width*width);
  for(let j=-pad;j<width+pad;j++){
    const y=cy-48+j*step;
    const centre=valley(seed,y);
    for(let i=-pad;i<width+pad;i++){
      const x=cx-48+i*step,k=index(i,j);
      const u=x/168,v=y/168;
      const h=layer(seed,u,v,soft);
      const flank=layer(seed^0x7641,(x+y*.41)/77,(y-x*.21)/80,soft);
      const detail=layer(seed^0x5e57,x/34,y/34);
      const g=layer(seed,u,v,soft,1);
      const dist=Math.abs(x-centre+9*(flank-.5));
      const bed=12+6*Math.cos(y*.048+a)+10*h;
      const foot=ease((dist-bed)/52);
      const side=ease((dist-7)/(soft?110:136));
      const spur=1-Math.abs(2.3*flank-1.15);
      const divide=ease((dist-156)/145);
      const wall=(.26+.61*h+.14*spur)*(.48*foot+.52*side);
      const high=mix(wall,.11+.69*h+.16*flank,divide);
      // Finer survey bands add spurs primarily where rock is exposed.
      const ribs=1-Math.abs(detail*2-1);
      const folds=layer(seed^0xdc54,(x+.18*y)/16,(y-.4*x)/22);
      const broken=(detail-.52)*(.012+.14*high)+(flank-.5)*.14*foot+
        strength*high*(.096*(ribs-.6)+.106*(folds-.5));
      const rise=design.wilderness?ease((Math.hypot(x,y)-6)/20):ease((Math.hypot(x,y)-69)/48);
      const bottom=1+4.5*h+1.4*flank;
      const course=x-centre+5*Math.sin(y*.042)+14;
      // A continuous, gently descending bed. Leave room for the entire
      // rendered channel, even where the channel crosses a grid diagonal.
      const bank=ease((Math.abs(course)-3.8)/5);
      const grade=1.25-.93*y/Math.hypot(400,y);
      const hill=Math.min(93,Math.max(.1,bottom+101*strength*(high+broken)));
      // A coast separates two connected half-spaces. Approach the sea in
      // the same direction at any distance. The pad stays above water.
      const shore=design.coast==="ocean"?18-Math.hypot(x,y):
        36+x+12*Math.sin(y*.021+a)+13*(flank-.5);
      // A flat launch zone may not pull the bank below the river. Blend the
      // levee back to grade before reaching the centre of the pad.
      const levee=design.earth?(grade+.55)*(1-ease((Math.abs(course)-7)/2))*ease((Math.hypot(x,y)-3)/3):0;
      const z=design.coast?rise*ease(shore/21)*hill:!river?rise*hill:design.wilderness?
        mix(grade,Math.max(levee,rise*Math.max(grade+.45,hill)),bank):rise*mix(grade,hill,bank);
      padded[(j+pad)*n+i+pad]=z;
      if(i>=0 && i<width && j>=0 && j<width) {
        height[k]=z;
        canopy[k]=.48*g+.30*flank+.22*detail;
        channel[k]=design.coast?shore:river?course:96;
      }
    }
  }
  // Two world metres correspond to one 10 m survey sample. Elevation is a
  // climate coordinate, separate from the vehicle's height above launch.
  const ice=new Float32Array(height.length),snow=new Float32Array(height.length);
  const scratch=new Float32Array(16),score=new Float32Array(2),features=new Float32Array(7);
  const frost=design.snowpack??0;
  const sun=design.earth && exposure(design.earth);
  const accumulation=halo?new Float32Array(n*n):undefined;
  const hollow=(k:number,d:number)=>((padded[k-d]+padded[k+d]+padded[k-n*d]+padded[k+n*d])*.25-padded[k])*5/(d*3);
  for(let j=-halo;j<width+halo;j++)for(let i=-halo;i<width+halo;i++){
    const k=(j+pad)*n+i+pad,l=index(i,j)*3;
    const outside=i<0 || j<0 || i>=width || j>=width;
    if(outside && (i%2 || j%2))continue;
    const x=padded[k-1]-padded[k+1],z=padded[k+n]-padded[k-n],d=Math.hypot(x,step*2,z);
    if(!outside){normal[l]=x/d;normal[l+1]=step*2/d;normal[l+2]=z/d;}
    if(i%2 || j%2)continue;
    const m=index(i,j);
    const gradient=Math.hypot(x,z)/4;
    const bounded=1/Math.max(1,gradient);
    features[0]=-x*.25*bounded;
    features[1]=z*.25*bounded;
    features[2]=Math.min(1,gradient);
    features[3]=Math.max(-1,Math.min(1,hollow(k,1)));
    features[4]=Math.max(-1,Math.min(1,hollow(k,3)));
    const windward=Math.max(-1,Math.min(1,(padded[k]-padded[k-3-2*n])/5));
    // Retention uses exposure, elevation, shelter and season. Distance to
    // water affects soil moisture only, so we need no water atlas in the halo.
    const climate=sun && design.earth?suitability(design.earth,sun(x/d,-z/d,step*2/d),
      padded[k]/93,windward,features[4],outside?96:Math.abs(channel[m])):undefined;
    dense(habitat.snow[0],features,5,scratch,false);
    dense(habitat.snow[1],scratch,16,score,true);
    let depth=Math.fround(Math.max(0,Math.min(3,Math.expm1(score[0]))));
    if(climate)depth=Math.min(3,depth*Math.exp(1.22*climate.retention));
    if(accumulation)accumulation[k]=depth;
    if(outside)continue;
    snow[m]=depth;
    features[5]=Math.min(2.25,-.53+frost*.31+height[m]*(.018+.014*frost));
    features[6]=(canopy[m]-.45)*1.6;
    dense(habitat.cover[0],features,7,scratch,false);
    dense(habitat.cover[1],scratch,16,score,true);
    const trees=1/(1+Math.exp(-score[0]));
    const stand=layer(seed^0xdead,(cx+i*step-48)/92,(cy+j*step-48)/92,false,2);
    canopy[m]=(design.dry && !river) || (design.region && design.cover===0)?0:Math.min(1,(.21+.79*stand)*Math.sqrt(trees)*(1.05+(design.cover??.4)));
    ice[m]=1/(1+Math.exp(-score[1]));
    if(design.region){
      const use=landUse(seed,design.region,cx+i*step-48,cy+j*step-48,design.earth?.[0],context(design));
      const clearing=Math.max(use.open,use.rock,use.ice,use.crop,use.water);
      canopy[m]*=Math.min(1.16,.89+.34*use.trees-.63*clearing);
      ice[m]=mix(ice[m],use.ice,.18*frost);
      if(design.crops){
        fields[m]=Math.max(0,Math.min(1,.67+.52*use.crop-.69*use.trees-.24*use.built));
        canopy[m]*=(1-ease((fields[m]-.13)/.52))*.61;
      }
      if(design.coast && channel[m]<6)canopy[m]=0;
    }
    if(climate){
      const shore=design.coast?channel[m]:Math.abs(channel[m]);
      const viable=ease((shore-2)/4);
      canopy[m]*=viable*climate.trees;
      if(design.dry)canopy[m]*=1-ease((shore-7)/11);
      fields[m]*=viable*ease((climate.wet+.1)/.52)*climate.trees;
      ice[m]=Math.min(1,Math.max(0,ice[m]+climate.retention*.7));
    }
  }
  if(accumulation){
    const neighbours=[-2,2,-2*n,2*n];
    for(let j=0;j<width;j+=2)for(let i=0;i<width;i+=2){
      const k=(j+pad)*n+i+pad;
      let depth=accumulation[k];
      for(const offset of neighbours){
        const other=k+offset;
        depth-=snowFlux(padded[k]-padded[other],accumulation[k],accumulation[other]);
      }
      snow[index(i,j)]=depth;
    }
  }
  // Optical and physics grids stay dense. Only the lower-frequency cover
  // probabilities are interpolated, using the same edge samples in both tiles.
  for(const attr of [canopy,ice,snow,fields]){
    for(let j=0;j<width;j+=2)for(let i=1;i<width;i+=2){
      const k=index(i,j);attr[k]=(attr[k-1]+attr[k+1])*.5;
    }
    for(let j=1;j<width;j+=2)for(let i=0;i<width;i++){
      const k=index(i,j);attr[k]=(attr[k-width]+attr[k+width])*.5;
    }
  }
  if(design.crops)for(let k=0;k<fields.length;k++){
    // Preserve a continuous grassy setback on both banks. Do it after
    // interpolation so a narrow meander cannot be paved over by its corners.
    const slope=normal[k*3+1];
    fields[k]*=ease((Math.abs(channel[k])-5)/6)*ease((slope-.88)/.09);
  }
  if(design.ecotone)for(let k=0;k<fields.length;k++){
    // Interpolation can bleed vegetation back onto a river bend. The real
    // channel overrides the sampled atlas; predicted ice is a soft penalty.
    const shore=design.coast?channel[k]:Math.abs(channel[k]);
    const ground=ease((shore-(design.coast?5:2.5))/1.5);
    const persistent=ease((ice[k]-.48)/.47)*frost;
    canopy[k]*=ground*(1-persistent)*ease((normal[k*3+1]-.66)/.19);
    fields[k]*=ground*(1-persistent);
  }
  return {height,fields,canopy,normal,channel,ice,snow};
}

// One local redistribution of relative snow depth, evaluated on both sides
// from the same pre-transfer field. Each of four exits gets at most 20%.
// The roughness threshold is a visual prior, not an avalanche forecast.
export function snowFlux(drop:number,here:number,there:number) {
  const mobility=ease((Math.abs(drop)/(2*step)-.48)/.85);
  return .2*mobility*(drop>0?here:-there);
}

// Sample the same triangular floor as the controller on both sides of a
// prospective trunk. A flat forward sample can hide a drop behind its roots.
export function rootSite(ground:Surface,x:number,y:number,coast=false){
  if(Math.min(x,y,96-x,96-y)<1)return {grade:0,veto:"edge"} as const;
  const distance=sampleGrid(ground.channel,x,y);
  if(coast?distance<6:Math.abs(distance)<2.5)return {grade:0,veto:"water"} as const;
  if(sampleGrid(ground.fields,x,y)>.46)return {grade:0,veto:"crop"} as const;
  const z=sampleGrid(ground.height,x,y);
  const slope=(i:number,j:number)=>Math.abs(sampleGrid(ground.height,x+i,y+j)-z);
  const grade=Math.max(slope(1,0),slope(-1,0),slope(0,1),slope(0,-1),
    Math.max(slope(1,1),slope(-1,1),slope(1,-1),slope(-1,-1))*Math.SQRT1_2);
  return {grade,veto:grade>.85?"slope":undefined} as const;
}

// Exactly the same diagonal and interpolation as the renderer, including the
// last row and column. A one metre cell cut by that diagonal has no interior peak.
export function sampleGrid(a:Float32Array,x:number,y:number) {
  const i=Math.min(width-2,Math.floor(x/step)),j=Math.min(width-2,Math.floor(y/step));
  const k=index(i,j),u=x/step-i,v=y/step-j;
  return u+v<=1?a[k]*(1-u-v)+a[k+1]*u+a[k+width]*v:
    a[k+width+1]*(u+v-1)+a[k+width]*(1-u)+a[k+1]*(1-v);
}

export function envelope(h:Float32Array) {
  const top=new Float32Array(96*96);
  for(let j=0;j<96;j++)for(let i=0;i<96;i++){
    top[j*96+i]=Math.max(sampleGrid(h,i,j),sampleGrid(h,i+1,j),
      sampleGrid(h,i,j+1),sampleGrid(h,i+1,j+1));
  }
  return top;
}
