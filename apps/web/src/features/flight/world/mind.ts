import {across,design,motifsOf,type Design} from "./atlas";
import opticalWeights from "../models/proximity.json";
import {brief,composition} from "./art";

// Compact bilingual intent model. Character n-grams keep it usable without a
// tokenizer, network, or model service. Examples describe concepts, not images.
const places = {
  city:"城市 都市 高楼 林立 摩天大楼 街道 闹市 霓虹 夜景 街区 楼宇之间 楼与楼之间 赛博 车水马龙 skyline city neon downtown street skyscrapers metropolis",
  village:"村庄 乡村 农村 村子 小镇 田园 小屋 老家 炊烟 屋舍 village rural cottage hamlet countryside town",
  fields:"自由 开阔 辽阔 一望无际 田野 稻田 农田 麦田 花海 草原 田间 牧场 油菜花 广袤 金黄 风吹麦浪 farm fields meadow wheat pasture flowers",
  forest:"自然 森林 树林 树梢 松树 山林 湖畔 山谷 林间 绿意 幽静 安静 静谧 放松 散心 河边 湖边 没人 空旷 清新 静静 静一静 无人 荒野 呼吸 散散心 世界尽头 远离喧嚣 山水 水面 湖泊 水边 海边 nature forest trees woodland valley lake mountains peaceful quiet",
  room:"屋子 屋内 房间 室内 屋里 客厅 卧室 家里 沙发 书房 公寓 room indoor lounge apartment bedroom studio",
  class:"教室 课堂 课桌 校园 黑板 上课 学校 讲台 同桌 classroom chalkboard school desks lecture",
  fairy:"童话 魔法 梦幻 奇幻 幻想 城堡 仙境 天空之城 云雨之间 云端 云间 云海 龙雨之间 梦境 童年 蘑菇 星星 梦里 fairy fairytale magic fantasy castle wonderland dream",
};
export type PlaceKind=keyof typeof places;
const styles={
  anime:"漫画 动漫 动画 二次元 日漫 卡通 赛璐璐 anime cartoon cel manga",
  pastel:"粉色 治愈 糖果 马卡龙 童话 水彩 温柔 浪漫 pastel candy watercolor",
  neon:"霓虹 赛博 未来 蓝紫 cyberpunk neon futuristic",
};
const actions={
  survey:"找找适合拍照的地方 自己去探索 探索未知环境 找到最适合拍照的建筑 看看周围有什么 勘察这一带 寻找取景点 survey explore unknown find a photogenic building scout the area",
  movie:"拍一条宣传片 拍个短片 录一段电影 帮我剪个视频 航拍大片 拍个大片 制作航拍片 aerial movie cinematic film a trailer highlight reel",
  tour:"随便逛逛 转一圈看看 带我四处看看 带我去兜风 带我游览 参观一下 随便飞飞 带我随便飞飞 take me sightseeing show me around take a tour",
};
function features(text:string) {
  const terms=new Map<string,number>();
  for(const word of text.toLowerCase().match(/[a-z]+|[\u3400-\u9fff]+/g)??[]) {
    const latin=/[a-z]/.test(word);
    for(let n=latin?3:1;n<=Math.min(word.length,latin?6:3);n++)
      for(let i=0;i<=word.length-n;i++) terms.set(word.slice(i,i+n),n===1?.16:n);
  }
  return terms;
}
function classifier<T extends string>(corpus:Record<T,string>) {
  const samples=(Object.keys(corpus) as T[]).flatMap(label=>corpus[label].split(" ").map(word=>({label,word,x:features(word)})));
  return (text:string)=>{
    const x=features(text);
    let score=0, choice:T|undefined;
    for(const row of samples) {
      let total=0,dot=0;
      for(const [term,w] of row.x) {total+=w*w;dot+=w*(x.get(term)??0);}
      const match=dot/Math.sqrt(total||1);
      if(match>score && dot/total>.38) {score=match;choice=row.label;}
    }
    return score>=1.95?choice:undefined;
  };
}
const location=classifier(places), art=classifier(styles), intent=classifier(actions);
export const names:Record<PlaceKind,[string,string]>={
  city:["Skyline","街巷"],village:["Orchard","乡村"],fields:["Meadow","田野"],
  forest:["Lakewood","林湖"],class:["Classroom","教室"],room:["Studio","客厅"],fairy:["Moonvale","童话谷"],
};
export const looks={natural:["Natural","自然"],anime:["Anime","动漫"],pastel:["Pastel","柔彩"],neon:["Neon","霓虹"]};
export const props={pond:["Pond","池塘"],palace:["Castle","城堡"],orchard:["Grove","林地"],tower:["Spire","高塔"],flowers:["Flowers","花海"]};
export type Prop=keyof typeof props;
type Legacy={kind:PlaceKind;style:keyof typeof looks;seed:number;density:number;layers?:Prop[]};
export type Recipe=(Legacy & {design?:undefined}) |
  {design:Design;seed:number;density:number;kind?:PlaceKind;style?:keyof typeof looks;layers?:Prop[]};
function layers(words:string) {
  const tests:Record<Prop,RegExp>={pond:/池塘|水池|湖|pond|lake/i,palace:/城堡|宫殿|castle|palace/i,
    orchard:/树林|森林|林地|orchard|grove|forest/i,tower:/塔|spire|tower/i,flowers:/花海|花田|鲜花|flowers|blossom/i};
  return (Object.keys(tests) as Prop[]).filter(k=>tests[k].test(words));
}
export function address({kind,style,seed,density,layers,design}:Recipe) {
  if(design) return "dream.open."+seed+"."+density+"."+JSON.stringify(design);
  return ["dream",kind,style,seed,density,...(layers??[])].join(".");
}
export function recipe(id:string):Recipe|undefined {
  if(typeof id!=="string" || id.length>14600) return;
  if(id.startsWith("dream.open.")){
    const head=/^dream\.open\.(\d{1,10})\.([123])\./.exec(id);
    if(!head || +head[1]>4294967295) return;
    try {
      const plan=design(JSON.parse(id.slice(head[0].length)));
      if(!plan) return;
      const r={seed:+head[1],density:+head[2],design:plan};
      if(address(r)===id) return r;
    } catch {return;}
    return;
  }
  const [tag,k,s,n,d,...extra]=id.split(".");
  if(extra.length>5 || extra.some(v=>!Object.hasOwn(props,v)) || new Set(extra).size!==extra.length) return;
  if(tag!=="dream" || !Object.hasOwn(names,k) || !Object.hasOwn(looks,s) || !/^\d{1,10}$/.test(n) || +n>4294967295 || !/^[123]$/.test(d)) return;
  const result:Recipe={...(extra.length?{layers:extra as Prop[]}:{}),kind:k as PlaceKind,style:s as keyof typeof looks,seed:+n,density:+d};
  if(address(result)===id) return result;
}
const labels=new Map<string,string[]>();
export function title(id:string) {
  const cached=labels.get(id);
  if(cached) return cached;
  const r=recipe(id);
  if(r?.design) {
    const item=[id,r.design.title,r.design.title];
    if(labels.size>=48) labels.delete(labels.keys().next().value!);
    labels.set(id,item);
    return item;
  }
  if(r) return [id,...names[r.kind].map((word,i)=>word+" · "+looks[r.style][i])];
}
export function climate(text:string) {
  const weather=/停雨|雨停|雪停|停雪|不(?:再)?下[雨雪]|放晴|晴天|\bclear\b|stop (?:the )?(rain|snow)/i.test(text)?"clear":
    /下(?:一?点|些|一场)?雪|雪景|飘(?:一?点|些)?雪|大雪|小雪|雪中|雪下大|snow/i.test(text)?"snow":/暴雨|大雨|雨下大|storm/i.test(text)?"storm":
    /下(?:一?点|些|一场)?雨|雨天|雨中|小雨|细雨|雨夜|逆雨|雨.*(?:倒着飞|往上|向上)|rising rain|reverse rain|\brain(?:y|ing|fall)?\b/i.test(text)?"rain":/雾|fog|mist/i.test(text)?"fog":
    /阴天|overcast/i.test(text)?"overcast":/多云|cloudy/i.test(text)?"cloud":undefined;
  const hour=/夜|晚上|天黑|night/i.test(text)?21:/金色时刻|金色夕照|golden hour/i.test(text)?17.25:/落日|日落|黄昏|傍晚|夕阳|暮色|sunset|dusk/i.test(text)?17.8:
    /清晨|日出|早晨|黎明|sunrise|dawn/i.test(text)?6.5:/下午|\bafternoon\b/i.test(text)?16.5:
    /中午|正午|\bnoon\b/i.test(text)?12:undefined;
  return {...(weather?{weather}:{}),...(hour!==undefined?{hour,cycle:false}:{})};
}
export function imagine(words:string,seed:number) {
  const style=art(words);
  const kind=(/小镇|村庄|乡村|村子|village|town/i.test(words)?"village":
    /田野|麦田|稻田|meadow/i.test(words)?"fields":/教室|classroom/i.test(words)?"class":
    /城市|都市|city/i.test(words)?"city":location(words))??(style==="neon"?"city":style==="pastel"?"fairy":style?"village":undefined);
  const extra=layers(words).filter(k=>!(kind==="fairy" && k==="palace") &&
    !(kind==="forest" && (k==="orchard" || k==="pond")));
  if(!kind && !extra.length) return;
  return {kind:kind??"fields",...(extra.length?{layers:extra}:{}),style:style??(kind==="fairy"?"pastel":"natural"),seed:seed>>>0,
    density:/稀疏|开阔|空旷|sparse|spacious/i.test(words)?1:/密集|茂密|dense|busy/i.test(words)?3:2} satisfies Recipe;
}
export function inspiration(words:string) {
  return /我(?:该|应该|可以)(?:去|飞到?)哪|推荐.{0,4}(?:地点|地方|世界)|where (?:should|can) (?:i|we) fly|不知道(?:该|要)?(?:飞|去)|没想好(?:去|飞)|随便.{0,6}(?:世界|场景|环境|地图)|给我.{0,4}惊喜|帮我选.{0,4}(?:地方|地图)|想找个|随机(?:生成|世界|场景|地图)|surprise me|not sure where|random world/i.test(words);
}
export function canvasIntent(words:string) {
  if(/吗[？?。!！]?$|请问|是什么|叫什么|在哪|(?:where|what) (?:is|are)|^is (?:this|that)|[?？]$/i.test(words) && !inspiration(words)) return false;
  return !/取消|不要|别|不想|stop|cancel|don.t|返航|落地|降落|悬停|回来|回家|起飞|接管|继续|\b(?:return|home|land|resume|hold|manual|take off|go to|visit)\b/i.test(words) &&
    (inspiration(words) || /飞进|飞到|生成|构建|想象|创造|来一[个片座]|带我去|我想[去在]|进入|世界|场景|去.{1,14}飞一圈|imagine|create|generate|world|take me to/i.test(words) ||
     (words.length<=48 && !/去|拍|起飞|转|前往|切换|绕|探索|继续|看看|改|衣|自由飞行|任务|visit|orbit|take off|photo|explore/i.test(words)));
}
// Explicit creation or an imagined destination with a list of contents.
// Keep "take me to the balloon" and action sequences as flight commands.
export function describeScene(words:string) {
  if(!canvasIntent(words) || /拍照|环绕|看看|观察|绕一圈|探索|查看|抵达|\b(?:photograph|inspect|orbit|explore)\b/i.test(words)) return false;
  return /^(?:请|帮我|请帮我|我想)?(?:生成|构建|构造|创造|想象|创建|设计)|^(?:please )?(?:imagine|create|generate|design)\b/i.test(words) ||
    /^(?:带我去|我想去|飞进|进入).{2,50}(?:世界|梦境|场景|河谷|天空|城市|山谷|森林|村庄|小镇|岛屿|云海)[，,:： ]*(?:那里|里面|那儿)?有.{2,}/u.test(words) ||
    /^take me to .{1,52}\b(?:world|valley|city|forest|island|village|dream)\b.*\bwith\b/i.test(words);
}
// Unknown subjects keep generic public labels. Resolve the short noun in
// an explicit visit from the local surface cache without exporting its text.
export function localSubject(words:string,scene:Design,lookup:(id:string)=>string|undefined) {
  if(!/^(?:请|帮我|带我)?(?:先|再)?(?:去|飞到|前往|飞往|visit |go to |take me to )/i.test(words) || describeScene(words)) return words;
  const names=new Map<string,string[]>();
  for(const [index,m] of motifsOf(scene).entries()){
    if(!m.asset || !/^(?:(?:意象|Form) [A-H]|光影雕塑|Light sculpture)$/.test(m.name)) continue;
    const text=lookup(m.asset)?.trim().replace(/^(?:一[个只座台枚把艘架]|an? )/i,"");
    if(!text || !/^[\p{L}][\p{L} -]{1,39}$/u.test(text) ||
        /返航|降落|回来|悬停|手动|起飞|不要|取消|暂停|接管|停止|\b(?:land|home|return|hold|cancel|stop|take off|manual)\b/i.test(text)) continue;
    const key=text.toLowerCase();
    names.set(key,[...(names.get(key)??[]),index<scene.motifs.length?m.name:across(scene,m.name)]);
  }
  const ordered=[...names].sort(([a],[b])=>b.length-a.length);
  if(!ordered.length) return words;
  // Only substitute complete nouns in visit clauses. Never search inside a
  // command verb, another landmark, or the text just substituted.
  const noun=new RegExp(ordered.map(([key])=>key).join("|"),"giu");
  return words.replace(noun,(word:string,start:number)=>{
    const labels=names.get(word.toLowerCase());
    if(labels?.length!==1) return word;
    const before=words.slice(0,start),after=words.slice(start+word.length);
    if(!/(?:^|[，、,;；]|然后|再|以及|和|\band )\s*(?:请|帮我|带我)?(?:先|再|然后)?(?:去|飞到|前往|飞往|visit |go to |take me to )?\s*(?:一[个只座台枚把艘架]|an? )?$/i.test(before)
       || !/^(?:$|[，、,;；。.!！\s]|看看|拍|观察|绕|转|和|再|然后|以及|旁|附近)/i.test(after)) return word;
    return labels[0];
  });
}
export function offlineIntent(words:string) {
  if(/不|别|取消|暂停|降落|落地|悬停|返航|回家|手动|接管|[0-9]|don.t|never|cancel|stop|\bland\b|return|hold|manual|without|\bno\b/i.test(words)) return;
  const choice=intent(words);
  if(choice==="survey" && /找|勘察|探索|周围|survey|find|explore|scout/i.test(words)) return "探索未知环境";
  if(choice==="movie" && /拍|录|制作|电影|视频|movie|film|trailer|cinematic|reel/i.test(words)) return "宣传片";
  if(choice==="tour" && /逛|带我|游览|参观|tour|show me|sightseeing/i.test(words)) return "tour";
}
export const swatches=["#dc3634","#346cdc","#22a768","#f6bf39","#f6f7ff","#222328","#a55ad5","#ff83bc","#f47c28"];
export function colorName(hex:string,zh:boolean) {
  const k=swatches.indexOf(hex);
  return (zh?["红","蓝","绿","黄","白","黑","紫","粉","橙"]:["red","blue","green","yellow","white","black","purple","pink","orange"])[k];
}
export function fabricColor(rgb:number[]) {
  const scale=Math.max(...rgb);
  if(scale<32) return;
  if(Math.min(...rgb)/scale>.83) return scale>145?swatches[4]:scale<68?swatches[5]:undefined;
  let best=.12, match:string|undefined;
  for(const hex of swatches) {
    const reference=[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
    const max=Math.max(...reference);
    const error=reference.reduce((d,c,i)=>d+(c/max-rgb[i]/scale)**2,0);
    if(error<best) {best=error;match=hex;}
  }
  return match;
}
const colors:[RegExp,string][]=[
  [/红|red/i,"#dc3634"],[/蓝|blue/i,"#346cdc"],[/绿|green/i,"#22a768"],
  [/黄|yellow/i,"#f6bf39"],[/白|white/i,"#f6f7ff"],[/黑|black/i,"#222328"],
  [/紫|purple/i,"#a55ad5"],[/粉|pink/i,"#ff83bc"],[/橙|orange/i,"#f47c28"],
];
export function shirt(words:string) {
  if(/不要|别|取消|不改|不换|don.t|never/i.test(words)) return;
  if(!/衣服|衣裳|上衣|外套|穿|shirt|coat/i.test(words)) return;
  const color=colors.find(([re])=>re.test(words.split(/改成|换成|变成|换为|变为|改为|变| to /i).at(-1)!))?.[1];
  if(color) return color;
}
// A lightweight visual vocabulary in feature space. Relative green/blue
// coverage, vertical & horizontal edge support, texture and depth continuity.
// Predictions describe appearance, never a specific building identity.
const visual=[
  ["canopy",.68,.04,.1,.12,.18,.25],["canopy",.37,.08,.23,.24,.31,.42],
  ["facade",.02,.08,.27,.19,.16,.95],["facade",.04,.08,.13,.14,.1,.77],
  ["sky",.01,.85,.01,.01,.01,0],["open",.14,.13,.02,.04,.03,0],
  ["open",.02,.04,.04,.1,.05,.09],["water",.02,.55,.05,.15,.07,.07],
] as const;
// Four horizon strips per bearing. WebGL readback starts at the lower left.
// Keep the training representation independent of HUD, crop and scene labels.
export function retina(pixels:ArrayLike<number>,width:number,height:number) {
  const cells:number[]=[];
  if(width!==96 || height!==54 || pixels.length!==width*height*4) return cells;
  for(let col=0;col<12;col++) for(let row=0;row<4;row++) {
    let r=0,g=0,b=0,square=0;
    for(let x=col*8;x<col*8+8;x++) for(let y=7+row*10;y<17+row*10;y++) {
      const i=4*(y*width+x);
      r+=pixels[i];g+=pixels[i+1];b+=pixels[i+2];square+=pixels[i+1]**2;
    }
    cells.push(Math.round(r/80),Math.round(g/80),Math.round(b/80),
      Math.round(Math.sqrt(Math.max(0,square/80-(g/80)**2))));
  }
  return cells;
}

// Calibrated for the standard forward optics. Compare reflected views so
// handedness of the scene cannot introduce a persistent yaw bias.
export function proximity(cells:number[]) {
  if(cells.length!==192 || !cells.every(v=>Number.isFinite(v)&&v>=0&&v<=255)) return;
  const run=(layers:typeof opticalWeights[number],start:number,step:number)=>{
    let x=Array.from({length:96},(_,i)=>cells[(start+step*Math.floor(i/16))*16+i%16]/128-1);
    for(const layer of layers) {
      x=layer.map(row=>{
        let sum=row[x.length];
        for(let i=0;i<x.length;i++)sum+=row[i]*x[i];
        return layer.length===1?sum/4096:Math.tanh(sum/4096);
      });
    }
    return x[0];
  };
  return [0,3,6].map(i=>{
    let total=0;
    for(const layers of opticalWeights)
      total+=1/(1+Math.exp(-.5*(run(layers,i,1)+run(layers,i+5,-1))));
    return total/opticalWeights.length;
  });
}

export type Vision=ReturnType<typeof recognize>;
export function recognize(pixels:ArrayLike<number>,width:number,height:number,depth:number[]) {
  let green=0,blue=0,dx=0,dy=0,edges=0,sum=0,cx=0,n=0,light=0;
  for(let y=Math.floor(height*.2);y<height*.8;y++) for(let x=Math.floor(width*.19);x<width*.81;x++) {
    const i=4*(x+y*width),r=pixels[i],g=pixels[i+1],b=pixels[i+2];
    if(g>r*1.09 && g>b*1.08) green++;
    if(b>r*1.15 && b>g*1.02) blue++;
    const horizontal=Math.abs(g-pixels[i-3])>24, vertical=Math.abs(g-pixels[i-4*width+1])>24;
    if(horizontal) dx++;
    if(vertical) dy++;
    if(horizontal||vertical) {edges++;cx+=x;}
    light+=.2126*r+.7152*g+.0722*b;
    sum+=g;n++;
  }
  const centre=depth.slice(9,16);
  const d=centre[3]??0;
  const continuity=d>0 && d<29 ? centre.filter(v=>Math.abs(v-d)<Math.max(.65,d*.16)).length/7:0;
  const x=[green/n,blue/n,dx/n,dy/n,edges/n,continuity];
  const result=visual.map(([label,...row])=>{
    const distance=row.reduce<number>((v,value,i)=>v+(x[i]-value)**2,0);
    return {label,distance};
  }).sort((a,b)=>a.distance-b.distance)[0];
  const confidence=Math.max(0,1-Math.sqrt(result.distance));
  const label=confidence<.53 || sum/n<24 || sum/n>243 || (result.label==="facade" && !continuity) ? "unknown":result.label;
  const brightness=n?light/n:128;
  const exposure=brightness<88?Math.min(1.45,88/Math.max(1,brightness)):brightness>181?
    Math.max(.74,181/brightness):1;
  return {label,confidence,...(brightness>30 && brightness<237 && edges/n>.005 && width===96 && height===54
    ?{near:proximity(retina(pixels,width,height))}:{}),...(Number.isFinite(exposure)?{exposure}:{}),person:undefined as {index:number;color:string}|undefined,detail:edges/n,balance:edges?cx/(edges*width)-.5:0,range:d};
}
export function visionName(v:Vision,zh:boolean) {
  return zh ? {sky:"天空",canopy:"植被",facade:"建筑立面",water:"水面",open:"开阔区域",unknown:"待确认"}[v.label] : v.label;
}
export type Concept={spec:Recipe;weather:string;hour:number;local:boolean;subjects?:string[];sketches?:Design["motifs"]};
type LocalSession={prompt:(text:string,options:{signal:AbortSignal})=>Promise<string>;destroy:()=>void};
type Settings={expectedInputs:{type:"text";languages:string[]}[];expectedOutputs:{type:"text";languages:string[]}[]};
type OnDevice={
  availability:(options:Settings)=>Promise<string>;
  create:(options:Settings & {signal:AbortSignal})=>Promise<LocalSession>;
};
// Device designs contain bounded local geometry only. The model cannot
// supply executable code, flight controls or a request to launch.
export type Inference=(prompt:string,world?:boolean)=>Promise<string>;
export function outline(words:string,seed=crypto.getRandomValues(new Uint32Array(1))[0]):Concept {
  const transition=/(?:穿(?:过|越)(?:一片)?(?:云海|云层|雾海|大雾|传送门)[，,。 ]*(?:之后|后)?(?:抵达|进入|到达|来到|是|飞到)?|穿越到|进入另一个世界[，, ]*|through (?:the )?(?:clouds|mist|portal) (?:and )?(?:into|to) )/i;
  const [origin,dest]=words.split(transition,2).map(s=>s.trim());
  if(origin && dest){
    const launch=composition(origin,seed);
    const arrival=composition(dest,seed^0x4761);
    const plan=design({...launch.design,next:arrival.design});
    if(plan?.next){
      const sky=climate(origin);
      return {spec:{seed,density:2,design:plan},subjects:[...launch.subjects,...arrival.subjects],
        weather:sky.weather??"clear",hour:sky.hour??16,local:false};
    }
  }
  const ideas:PlaceKind[]= ["village","fields","forest","fairy","city","room","class"];
  const kind=inspiration(words)?ideas[seed%ideas.length]:"forest";
  const base=imagine(words,seed)??{kind,style:kind==="fairy"?"pastel":"natural",seed,density:2};
  const sky=climate(words);
  // Only an explicit request for an ordinary enclosed room needs the
  // enclosed legacy field. A word like "school" must not bound a whole world.
  const indoor=(base.kind==="room" || base.kind==="class") &&
    /^(?:我想去|飞进|去|生成|来一个|在|a |an |the |take me to )?(?:普通的?|空的?|一间|宽敞的?|empty |quiet )?(?:教室|房间|客厅|卧室|classroom|room|living room|bedroom)(?:里|飞行|飞一圈)?[。.!！]?$/i.test(words.trim());
  const scene=indoor?undefined:composition(words,seed,inspiration(words));
  const spec:Recipe=scene?{...base,design:scene.design}:base;
  return {spec,subjects:scene?.subjects,weather:sky.weather??"clear",hour:sky.hour??(base.style==="neon"?20:16),local:false};
}
export async function suggest(words:string,signal:AbortSignal,local?:Inference):Promise<Concept> {
  const fallback=outline(words),base=fallback.spec,seed=base.seed,sky=climate(words);
  if(base.design?.next) return fallback;
  const answer=await device(words,brief,signal,local);
  if(!answer) return fallback;
  // Only a fresh draft may opt into denser vegetation. Do not infer it
  // while parsing an old address or when a model omits canopy cover.
  const woods=typeof answer.cover==="number" && answer.cover>.25 && answer.cover<=1;
  const plan=design(woods?{...answer,habitat:true}:answer);
  if(plan && !plan.next && !plan.motifs.some(m=>m.asset)) {
    // Descriptions belong to the editable draft only. Never accept cached
    // object references from a language model.
    const subjects=(answer.motifs as {subject?:unknown}[]).map((m,i)=>
      (typeof m.subject==="string" && m.subject.trim().slice(0,240)) || plan.motifs[i].name);
    const weather=typeof answer.weather==="string" &&
      ["clear","rain","snow","storm","fog","cloud","overcast"].includes(answer.weather)?answer.weather:fallback.weather;
    const hour=typeof answer.hour==="number" && answer.hour>=0 && answer.hour<24?answer.hour:fallback.hour;
    const density=typeof answer.density==="number" && [1,2,3].includes(answer.density)?answer.density:base.density;
    return {spec:{seed,density,design:plan},subjects,weather:sky.weather??weather,hour:sky.hour??hour,local:true};
  }
  // Interpret older on-device presets only if the entire legacy schema fits.
  const {kind,style,density,weather,hour}=answer;
  if("motifs" in answer || typeof kind!=="string" || !Object.hasOwn(names,kind) ||
    typeof style!=="string" || !Object.hasOwn(looks,style) || typeof density!=="number" ||
    ![1,2,3].includes(density) || typeof weather!=="string" ||
    !["clear","rain","snow","storm","fog","cloud","overcast"].includes(weather) ||
    typeof hour!=="number" || !Number.isFinite(hour) || hour<0 || hour>=24) return fallback;
  return {spec:{kind:kind as PlaceKind,style:style as keyof typeof looks,seed,density,layers:base.layers},
    weather:sky.weather??weather,hour:sky.hour??hour,local:true};
}

export async function device(words:string,instructions:string,signal:AbortSignal,local?:Inference) {
  if(signal.aborted) return;
  const prompt=instructions+" User description "+JSON.stringify(words.slice(0,600));
  const run=async()=>{
    if(local) return local(prompt,instructions===brief);
    const model=(globalThis as typeof globalThis & {LanguageModel?:OnDevice}).LanguageModel;
    if(!model) return;
    const options:Settings={expectedInputs:[{type:"text",languages:[/[\u3400-\u9fff]/.test(words)?"zh":"en"]}],
      expectedOutputs:[{type:"text",languages:["en"]}]};
    if(await model.availability(options)!=="available" || signal.aborted) return;
    const session=await model.create({...options,signal});
    try {
      if(!signal.aborted) return await session.prompt(prompt,{signal});
    } finally {session.destroy();}
  };
  // availability() and IPC may outlive the UI. A timeout always yields the
  // built-in draft and a late answer can never change the chosen world.
  let release:()=>void=()=>{};
  const cancel=new Promise<undefined>(resolve=>{release=()=>resolve(undefined);});
  signal.addEventListener("abort",release,{once:true});
  try {
    const answer=await Promise.race([cancel,run()]);
    if(!answer || answer.length>8192 || signal.aborted) return;
    const content=answer.trim();
    const fenced=/^```(?:json)?\s*([\s\S]+?)\s*```$/i.exec(content);
    const result:unknown=JSON.parse(fenced?.[1]??content);
    if(result && typeof result==="object" && !Array.isArray(result)) return result as Record<string,unknown>;
  } catch {return;}
  finally {signal.removeEventListener("abort",release);}
}
