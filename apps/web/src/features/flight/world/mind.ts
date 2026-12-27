import {across,describeShape,design,motifsOf,type Design} from "./atlas";
import {brief,composition,exclusions} from "./art";
import {twilight,type Earth} from "./geography";
import {assembleSubject,living,objectZh,partsEn,partsZh} from "./parts";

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
export const props={bed:["Bed","床"],desks:["Desks","课桌"],empty:["Unfurnished","无家具"],vacant:["Unoccupied","无人"],
  pond:["Pond","池塘"],palace:["Castle","城堡"],orchard:["Grove","林地"],tower:["Spire","高塔"],flowers:["Flowers","花海"]};
export type Prop=keyof typeof props;
type Legacy={kind:PlaceKind;style:keyof typeof looks;seed:number;density:number;layers?:Prop[]};
export type Recipe=(Legacy & {design?:undefined}) |
  {design:Design;seed:number;density:number;kind?:PlaceKind;style?:keyof typeof looks;layers?:Prop[]};
function layers(words:string) {
  const tests:Record<Exclude<Prop,"bed"|"desks"|"empty"|"vacant">,RegExp>={pond:/池塘|水池|湖|pond|lake/i,palace:/城堡|宫殿|castle|palace/i,
    orchard:/树林|森林|林地|orchard|grove|forest/i,tower:/塔|spire|tower/i,flowers:/花海|花田|鲜花|flowers|blossom/i};
  return (Object.keys(tests) as (keyof typeof tests)[]).filter(k=>tests[k].test(words));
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
  if(extra.some(t=>["empty","vacant","bed","desks"].includes(t))){
    if(k!=="room" && k!=="class")return;
    const furniture=extra.filter(t=>t!=="vacant");
    if(furniture.length>1 || furniture.some(t=>t!=="empty" && t!==(k==="room"?"bed":"desks")))return;
  }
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
  if(r?.layers?.includes("bed"))return [id,"Bedroom","卧室"];
  if(r) return [id,...names[r.kind].map((word,i)=>word+" · "+looks[r.style][i])];
}
export function climate(text:string,earth?:Earth) {
  const weather=/停雨|雨停|雪停|停雪|不(?:再)?下[雨雪]|放晴|晴天|无雪|没有雪|不要(?:再)?下雪|\b(?:clear|snow[- ]free|no snow|without snow)\b|stop (?:the )?(rain|snow)/i.test(text)?"clear":
    /下(?:一?点|些|一场)?雪|雪景|飘(?:一?点|些)?雪|大雪|小雪|雪中|雪下大|\bsnow(?:ing|fall|storm|y)?\b(?![- ](?:capped|covered|clad|mountains?|hills?|peaks?|forest|ground|valley)\b)/i.test(text)?"snow":/暴雨|大雨|雨下大|storm/i.test(text)?"storm":
    /下(?:一?点|些|一场)?雨|雨天|雨中|小雨|细雨|雨夜|逆雨|雨.*(?:倒着飞|往上|向上)|rising rain|reverse rain|\brain(?:y|ing|fall)?\b/i.test(text)?"rain":/雾|fog|mist/i.test(text)?"fog":
    /阴天|overcast/i.test(text)?"overcast":/多云|cloudy/i.test(text)?"cloud":undefined;
  const hour=/夜|晚上|天黑|night/i.test(text)?21:/金色时刻|金色夕照|golden hour/i.test(text)?17.25:/落日|日落|黄昏|傍晚|夕阳|晚霞|暮色|sunset|afterglow|dusk/i.test(text)?17.8:
    /清晨|晨光|日出|早晨|黎明|sunrise|dawn/i.test(text)?6.5:/下午|午后|\bafternoon\b/i.test(text)?16.5:
    /中午|正午|\bnoon\b/i.test(text)?12:undefined;
  const edge=/日出|朝阳|日落|夕阳|晚霞|黄昏|暮色|sunrise|sunset|dusk|golden hour/i.test(text);
  return {...(weather?{weather}:{}),...(hour!==undefined?{hour:edge?twilight(earth,hour):hour,cycle:false}:{})};
}
export function cue(text:string,earth?:Earth){
  const m=/^(?:(?:再过|飞行)?(\d{1,3})秒后|in (\d{1,3}) seconds?)[，, ]*(.+?)[。！!.]?$/i.exec(text.trim());
  if(!m || /不要|取消|不许|别|禁止|不想|返航|起飞|降落|飞[向到往行]|拍|跟踪|转向|悬停|穿越|\b(?:don't|never|not|land|return|fly|take\s*off|go|turn|track|hover|shoot|record|photo)\b/i.test(m[3]))return;
  const seconds=Number(m[1]??m[2]);
  const update=climate(m[3],earth);
  if(seconds>0 && seconds<=600 && Object.keys(update).length)return {seconds,update};
}
// Saved schedules may alter only the sky, never airframe settings or permissions.
export function schedule(input:unknown) {
  const out:{at:number;update:ReturnType<typeof climate>}[]=[];
  if(!Array.isArray(input)) return out;
  for(const entry of input){
    if(!Number.isFinite(entry?.at) || entry.at<0 || !entry.update)continue;
    const {hour,weather}=entry.update;
    const update:ReturnType<typeof climate>={};
    if(Number.isFinite(hour) && hour>=0 && hour<24)Object.assign(update,{hour,cycle:false});
    if(["clear","rain","snow","storm","cloud","overcast","fog"].includes(weather))update.weather=weather;
    if(Object.keys(update).length)out.push({at:entry.at,update});
  }
  return out.sort((a,b)=>a.at-b.at).slice(0,12);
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
const createIntent=/^(?:请|帮我|请帮我|我想)?(?:生成|构建|构造|创造|想象|创建|设计)|^(?:please )?(?:imagine|create|generate|design)\b/i;
export function canvasIntent(words:string) {
  if(/吗[？?。!！]?$|请问|是什么|叫什么|在哪|(?:where|what) (?:is|are)|^is (?:this|that)|[?？]$/i.test(words) && !inspiration(words)) return false;
  // 「生成山谷，不要树木」 excludes trees. 「不要生成山谷」 cancels creation.
  // Remove recognised scenery exclusions only after an explicit creation verb.
  if(createIntent.test(words))words=exclusions(words).subject;
  return !/取消|不要|别|不想|stop|cancel|don.t|返航|落地|降落|悬停|回来|回家|起飞|接管|继续|\b(?:return|home|land|resume|hold|manual|take off|go to|visit)\b/i.test(words) &&
    (inspiration(words) || /飞进|飞到|生成|构建|想象|创造|来一[个片座]|带我去|我想[去在]|进入|世界|场景|去.{1,14}飞一圈|imagine|create|generate|world|take me to/i.test(words) ||
     (words.length<=48 && !/去|拍|起飞|转|前往|切换|绕|探索|继续|看看|改|衣|自由飞行|任务|visit|orbit|take off|photo|explore/i.test(words)));
}
// Explicit creation or an imagined destination with a list of contents.
// Keep "take me to the balloon" and action sequences as flight commands.
export function describeScene(words:string) {
  if(!canvasIntent(words) || /拍照|环绕|看看|观察|绕一圈|探索|查看|抵达|\b(?:photograph|inspect|orbit|explore)\b/i.test(words)) return false;
  return createIntent.test(words) ||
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
export type Concept={spec:Recipe;weather:string;hour:number;local:boolean;subjects?:string[];sketches?:Design["motifs"]};
type LocalSession={prompt:(text:string,options:{signal:AbortSignal})=>Promise<string>;destroy:()=>void};
type Settings={expectedInputs:{type:"text";languages:string[]}[];expectedOutputs:{type:"text";languages:string[]}[]};
type OnDevice={
  availability:(options?:Settings)=>Promise<string>;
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
    const plan=design({...launch.design,landform:undefined,districts:true,spatial:true,basins:true,parcels:true,infill:true,promenade:true,learned:true,detail:true,
      next:{...arrival.design,landform:undefined,districts:true,spatial:true,basins:true,parcels:true,infill:true,promenade:true,learned:true,detail:true}});
    if(plan?.next){
      const sky=climate(exclusions(origin).subject,plan.earth);
      return {spec:{seed,density:2,design:plan},subjects:[...launch.subjects,...arrival.subjects],
        weather:sky.weather??"clear",hour:sky.hour??(plan.aurora?20:16),local:false};
    }
  }
  const ideas:PlaceKind[]= ["village","fields","forest","fairy","city","room","class"];
  const kind=inspiration(words)?ideas[seed%ideas.length]:"forest";
  const base=imagine(words,seed)??{kind,style:kind==="fairy"?"pastel":"natural",seed,density:2};
  const sky=climate(exclusions(words).subject);
  // A lighting or time qualifier must not turn a room into an outdoor prop.
  // Keep outdoor compositions, e.g. a school *beside* a lake, unbounded.
  const enclosed=/教室|课堂|房间|客厅|卧室|屋内|屋里|室内|书房|\b(?:classroom|room|bedroom|indoors?)\b/i;
  const outside=/室外|户外|教室外|房间外|外面|山脉|草原|海上|城市|森林|浮岛|漂浮|湖边|村庄|\b(?:outside|outdoors?|city|forest|village|mountains?|floating)\b/i;
  if(enclosed.test(words) && !outside.test(words)){
    const classroom=/教室|课堂|classroom/i.test(words);
    // Occupancy and furnishing are independent. An empty classroom usually
    // still has its chairs. A room without furniture can still have people.
    const empty=/空的?房间|空荡荡|无家具|没有(?:任何)?(?:家具|桌椅|课桌)|unfurnished|empty room|(?:no|without) (?:any )?(?:furniture|desks|chairs)/i.test(words);
    const vacant=/空教室|空的教室|空的?房间|空无一人|没有人|没人|无人(?!机)|无人的|unoccupied|vacant|empty (?:room|classroom)|(?:no|without) (?:any )?(?:people|students)/i.test(words);
    const bed=!classroom && /卧室|床|bedroom|\bbed\b/i.test(words);
    const props:Prop[]=empty?["empty"]:classroom?["desks"]:bed?["bed"]:[];
    if(vacant)props.push("vacant");
    return {spec:{kind:classroom?"class":"room",seed,density:base.density,style:base.style,
      ...(props.length?{layers:props}:{})},weather:sky.weather??"clear",hour:sky.hour??16,local:false};
  }
  const scene=composition(words,seed,inspiration(words));
  const spec:Recipe={...base,design:design({...scene.design,districts:true,spatial:true,basins:true,parcels:true,infill:true,promenade:true,learned:true,detail:true})
    ??scene.design};
  return {spec,subjects:scene?.subjects,weather:sky.weather??"clear",hour:climate(words,spec.design?.earth).hour??(spec.design?.aurora || base.style==="neon"?20:16),local:false};
}
export async function suggest(words:string,signal:AbortSignal,local?:Inference):Promise<Concept> {
  const fallback=outline(words),base=fallback.spec,seed=base.seed,absent=exclusions(words);
  const sky=climate(absent.subject,base.design?.earth);
  if(!base.design || base.design.next || base.design.wilderness || base.design.herd || base.design.trees) return fallback;
  // Local models do better reasoning about connected parts than writing
  // a whole map in metres. Preserve the existing biome and district priors.
  const open=base.design && (base.design.motifs[0].contour==="sculpture" && !base.design.motifs[0].solid ||
    /^(花冠|Bloom)$/.test(base.design.motifs[0].name) && /像|形状|如同|shaped|like/i.test(words));
  const parts=/[\u3400-\u9fff]/.test(words)?(living(words)?partsZh:objectZh):partsEn;
  const prompt=local && open?parts:brief;
  const answer=await device(words,prompt,signal,local);
  if(!answer) return fallback;
  if(base.design && answer.pieces){
    const draft=assembleSubject(answer,words,base.design,fallback.subjects);
    if(!draft)return fallback;
    return {...fallback,spec:{...base,design:draft.design},subjects:draft.subjects,local:true};
  }
  // Only a fresh draft may opt into denser vegetation. Do not infer it
  // while parsing an old address or when a model omits canopy cover.
  const woods=typeof answer.cover==="number" && answer.cover>.25 && answer.cover<=1;
  const plan=design({...answer,earth:base.design.earth,region:base.design.region,
    ...(absent.trees?{cover:0}:{}),...(absent.river?{water:base.design.water}:{}),
    topology:base.design.topology,ecotone:base.design.ecotone,landform:base.design.landform,
    dry:base.design.dry,wilderness:false,snowpack:base.design.snowpack,districts:true,spatial:true,
    basins:true,parcels:true,infill:true,promenade:true,learned:true,detail:true,...(woods?{habitat:true}:{})});
  if(plan && !plan.next && !plan.motifs.some(m=>m.asset ||
    (absent.trees && (m.family==="grove" || m.neighbours==="grove")) ||
    (absent.houses && (m.family==="city" || m.family==="village" || m.neighbours==="city" || m.neighbours==="village")))) {
    // Descriptions belong to the editable draft only. Never accept cached
    // object references from a language model.
    const subjects=(answer.motifs as {subject?:unknown}[]).map((m,i)=>
      (typeof m.subject==="string" && m.subject.trim().slice(0,240)) || plan.motifs[i].name);
    for(const [i,m] of plan.motifs.entries())if(m.contour || m.parts.some(p=>p[0]==="pod"))m.hint=describeShape(subjects[i]);
    const weather=typeof answer.weather==="string" &&
      ["clear","rain","snow","storm","fog","cloud","overcast"].includes(answer.weather)?answer.weather:fallback.weather;
    const hour=typeof answer.hour==="number" && answer.hour>=0 && answer.hour<24?answer.hour:fallback.hour;
    const density=typeof answer.density==="number" && [1,2,3].includes(answer.density)?answer.density:base.density;
    // Canonical field order is part of the portable address. Recheck its
    // size after adding predicted shape codes, even for local model replies.
    const enriched=design(plan);
    if(!enriched)return fallback;
    return {spec:{seed,density,design:enriched},subjects,weather:sky.weather??(absent.changed?fallback.weather:weather),hour:sky.hour??hour,local:true};
  }
  // Interpret older on-device presets only if the entire legacy schema fits.
  if(absent.changed)return fallback;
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
    if(local) return local(prompt,[brief,objectZh,partsZh,partsEn].includes(instructions));
    const model=(globalThis as typeof globalThis & {LanguageModel?:OnDevice}).LanguageModel;
    if(!model || await model.availability()!=="available" || signal.aborted) return;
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
