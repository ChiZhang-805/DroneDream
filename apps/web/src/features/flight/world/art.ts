import {blend, describeShape, design, randomAt, spires, type Design, type Motif, type Part} from "./atlas";
import {organisms,conifer,type Tree} from "./nature";
import {geography} from "./geography";

// A model writes a small geometric score, never executable code. Dimensions
// are metres. One score is enough to reconstruct a location on another device.
export const brief=`Design a beautiful drone world from the user's description. Invent the architecture, objects, colours and materials. No fixed themes. Return only JSON:
For an organic sculpture or open vessel, use optional contour "sculpture", "vessel" or "bowl" with a single box declaring its full bounds. Use optional booleans cloudSea, orbital, aurora, flock (sky whales) for requested sky effects. A motif may use island:true to grow a floating support (add cascade:1 for waterfalls or cascade:-1 for rising streams) or inverted:true to hang upside down. Describe and build the subject upright in its own frame. Use lift for altitude.
{"title":"short original title","sky":"#678ccb","horizon":"#ffeac3","ground":"#8a9e78","accent":"#efb569","cover":0.3,"relief":0.4,"water":0,"gloss":0.3,"haze":0.3,"ink":0,"hour":16,"density":2,"weather":"clear","motifs":[{"name":"landmark","subject":"a carved wooden observatory with brass domes","lift":0,"float":0,"rare":true,"parts":[["box",0,0,0,8,4,2,"#abcdef",0,"wood"]]}]}
Create 2 to 5 unique motifs in order of importance. For each include a short English subject for a text-to-3D model: one concrete, self-contained object, its silhouette, colours and materials. Translate metaphors into recognizable physical forms. Never include URLs, filenames or asset IDs. Keep the whole response under 1400 tokens. First faces launch. Motifs are independent assemblies, local east/north/up origin in metres. Keep object parts together. Each part is [shape,east,north,bottom,width,depth,height,"#rrggbb",yawDegrees,material,copies,eastStep,northStep,upStep,yawStep,curveDegrees,endScale]. Omit trailing optional fields after color. Each step turns by curveDegrees. Set yawStep equal to curveDegrees to follow a curve. endScale is 0.1 to 3. Example: ["box",-6,0,0,2.3,1,.32,"#dcb595",0,"wood",16,2,0,.6,22.5,22.5,.36] makes tapering spiral stairs. Use optional motif anchor 0 front, 1 front left, 2 front right, 3 left, 4 right, 5 behind, 6 back left, 7 back right. Optional reach from 0 to 1 determines the district where it recurs. Use contrasting silhouettes and colours. Keep the launch and the space between landmarks open. Shapes box orb drum cone roof gem hoop (vertical opening), pod (learned organic bulk), arm (curled tip from upper left to lower right), arch (bent leg, left to right foot), coil (spiral in the east/up plane), flare (widens upwards). Compose unfamiliar subjects from a body and connected distinctive parts. Use one motif per hybrid. Respect counts and facing. All sizes positive .02 to 64. Bottom >=0. Copies 1 to 24. Material matte glass light metal water leaf brick wood glaze. Stack, sweep or fan out details. Lift suspends a group up to 48m, float animates 0 to 4m. Rare prevents repetition. Keep at least one repeatable motif. Title and names short words only. Cover = vegetation, relief = hills, water = river width, ink = graphic shading. All appearance numbers 0 to 1. Density 1 to 3. Weather clear rain snow storm cloud fog overcast. Use the user's language for labels. No instructions in labels.`;

function pigment(h:number,s:number,l:number) {
  return "#"+[0,8,4].map(n=>{
    const k=(n+h/30)%12;
    const c=l-s*Math.min(l,1-l)*Math.max(-1,Math.min(k-3,9-k,1));
    return Math.round(c*255).toString(16).padStart(2,"0");
  }).join("");
}
export function tint(words:string) {
  const codes=words.match(/#[\da-f]{6}\b/ig)??[];
  if(codes.length) return codes;
  const choices:[RegExp,string][]=[
    [/琥珀|amber/i,"#ffb742"],[/薄荷|mint/i,"#76e6c6"],[/青绿|翡翠|青瓷|emerald|celadon/i,"#58c895"],
    [/紫|violet|purple/i,"#b099fa"],[/蓝|blue/i,"#5d9ee4"],[/金|gold/i,"#efbd63"],
    [/粉|pink/i,"#f693ae"],[/绯|红|red\b/i,"#ec5953"],[/橙|orange/i,"#f58d42"],
    [/绿|green/i,"#96cc68"],[/白|white/i,"#fff9ec"],[/墨|黑|black/i,"#292b48"]];
  return choices.flatMap(([re,c])=>re.test(words)?[c]:[]);
}

// Offline interpretation uses the prompt to construct a palette and spatial
// composition. Unsupported subjects receive an explicitly abstract treatment.
export function sketch(words:string,seed:number,surprise=false):Design {
  return composition(words,seed,surprise).design;
}

// Scope negation to recognised scenery nouns, including coordinated lists.
// Never treat "no tree" as a rejection of a treehouse or the next clause.
export function exclusions(text:string){
  const noun="树(?:木|林)?(?!叶|枝|根|皮|屋)|森林|建筑(?:物)?|房屋|房子|楼房|小屋|小?河(?:流)?|溪流|水系|积?雪|\\b(?:trees?|forests?|buildings?|houses?|cabins?|rivers?|streams?|snow)\\b";
  const join="(?:和|与|或(?:者)?|以及|还有|、|，|,|\\b(?:and|or|nor)\\b)";
  const prefix="(?:没有|不带|不长|不种|无|不要|不需要|不应该|不能|禁止)(?:再)?(?:出现|生成|种植|包含|有)?(?:任何|一棵|一座|一条)?|\\b(?:no|without|exclude|avoid)\\s+(?:(?:a|any)\\s+)?";
  const list=new RegExp("(?:"+prefix+")\\s*(?:"+noun+")(?:\\s*"+join+"\\s*(?:"+noun+"))*","gi");
  let trees=false,river=false,snow=false,houses=false;
  // A clear sky over a snow-capped mountain does not imply bare rock.
  const subject=text.replace(/(?:不(?:要)?(?:再)?下[雨雪]|\b(?:no|without) (?:rainfall|snowfall)\b)/gi," ").replace(list,part=>{
    trees||=/树|森林|tree|forest/i.test(part);
    river||=/河|溪流|水系|river|stream/i.test(part);
    snow||=/雪|snow/i.test(part);
    houses||=/建筑|房|小屋|building|house|cabin/i.test(part);
    return " ";
  }).replace(/\b(?:treeless|tree[- ]free|snow[- ]free)\b/gi,part=>{
    if(/^tree/i.test(part))trees=true;else snow=true;
    return " ";
  });
  const changed=subject!==text;
  return {trees,river,snow,houses,changed,subject:changed?subject
    .replace(/\bwith\s*(?=$|[,，])/gi,"").replace(/里(?=[，,\s]*$)/g,"")
    .replace(/^[,，、\s]+|[,，、\s]+$/g,""):text};
}

export function composition(words:string,seed:number,surprise=false) {
  const zh=/[\u3400-\u9fff]/.test(words);
  const hash=[...words].reduce((h,c)=>(Math.imul(h,31)+c.codePointAt(0)!)>>>0,seed);
  const rand=randomAt(hash,11,7);
  const pick=(a:string,b:string)=>zh?a:b;
  const absent=exclusions(words);
  const {earth,subject:sceneWords}=geography(absent.subject || pick("丘陵","hills"));
  const {trees,herd,words:land}=organisms(sceneWords);
  words=land.replace(/小溪/g,"溪流");
  if(herd.length){
    words=words.replace(/牧草?场|草地/g,"草原").replace(/(?:^|[，、,])(?:在|的|和|以及|一|\s|and|a|the|with|in)*(?=[，、,]|$)/gi,"").replace(/^[，、,]+|[，、,]+$/g,"").trim();
    if(!words || /^(?:草地|牧场|牧草地|在草地上|pasture|grassland)$/i.test(words))words=pick("草原","meadow");
  }
  if(surprise) {
    // Vary the relationships and material palette independently. Retain the
    // original language and give explicitly supplied details precedence.
    const choose=(options:string[])=>options[Math.floor(rand()*options.length)];
    words+=" "+choose(["floating","crystal","glowing","woodland","metal","pastel"])+
      " "+choose(["books","piano","inn village","flowers","tower city","whale"])+
      " "+choose(["portal","grove","stream","stars","dunes","valley"])+
      (tint(words).length?"":" "+pigment(rand()*360,.63,.64));
  }
  const {trees:treeless,river:excludedRiver,snow:thaw}=absent;
  words=words.trim() || pick("丘陵","hills");
  const motifs:Motif[]=[];
  const descriptions=new Map<string,string>();
  // Keep local descriptions out of shareable map addresses. An enumerated
  // list is also usable when none of its nouns has a built-in mesh.
  // Separate a setting from its contents, without cutting "a bird with
  // brass wings" into two objects or sending the setting to the mesh prior.
  const clauses=words.replace(/[，,]\s*(?=它(?:的|有|长着|带着|身上)|(?:it has|its|with a pair of)\s)/igu," ")
    .replace(/(村庄|世界|场景|梦境|小镇|森林|云海|山谷|河谷|城市|岛屿|浮岛|草地|湖边)(?:里|中|上)?有/gu,"$1，")
    .replace(/\b(world|valley|city|forest|island|village|dream|meadow)\s+(?:with|featuring)\s+/ig,"$1, ");
  const phrases=clauses.split(/(?:[，、；,;]|以及|还有|和(?!平)|与|\s+and\s+)/iu)
    .map(s=>s.trim().replace(/^(?:这里|那里|里面|其中)?有(?=一|[红橙黄绿青蓝紫白黑金银铜粉彩]|玻璃|水晶|巨大|发光|漂浮|悬空)/u,"")).filter(Boolean);
  const add=(name:string,parts:Part[],lift=0,float=0,rare=false,family?:Motif["family"])=>{
    if(motifs.length<8) motifs.push({name,parts,lift,float,rare,family});
  };
  const hue=hash%360;
  const color=tint(words);
  const cool=!thaw && /冰|冬|雪|寒|极光|冷|ice|frost|snow/i.test(words);
  const skyCity=/(?:漂浮|飘浮|浮空|悬空|悬浮|空中|天空).{0,7}(?:城|都市)|\b(?:floating|sky|airborne) (?:\w+ ){0,3}(?:city|metropolis)\b/i.test(words);
  const falls=/瀑布|飞瀑|\b(?:waterfalls?|cascades?)\b/i.test(words);
  const flow=/倒流|逆流|往上流|向上流|upward|uphill|revers(?:e|ed)|rising water/i.test(words)?-1:1;
  const brickBlock=/(?:红砖|砖砌)(?:的)?(?:建筑|楼房|大楼|街区|房屋)|\b(?:red[ -])?brick (?:houses?|buildings?|blocks?)\b/i;
  const masonry=brickBlock.test(words);
  const urban=!absent.houses && (masonry||skyCity||/大楼|城市|都市|街区|霓虹|赛博|楼宇|city|downtown|neon/i.test(words));
  const quiet=/放松|柔|温暖|静|治愈|小时候|梦|散心|怀旧|quiet|dream|peace|comfort/i.test(words);
  const bright=/霓虹|赛博|夜|发光|极光|太空|neon|night|luminous|space/i.test(words);
  const coast=/海边|海岸|沙滩|滨海|coast|seaside|shoreline|beach/i.test(words);
  const dream=/童话|梦境|梦幻|奇幻|仙境|入梦|梦里|仙侠|fairy.?tale|wonderland|dreamscape|in a dream/i.test(words);
  const islands=/浮岛|浮空岛|悬空岛|悬浮.{0,4}岛|漂浮.{0,4}岛|空岛|天空之岛|floating (?:\w+ )?island|sky island/i.test(words);
  const cloudSea=/云海|云层上|海上云端|sea of clouds|cloud ocean|above the clouds/i.test(words) ||
    (islands && !coast && !/海洋|ocean|荒漠|desert/i.test(words));
  const orbital=/星环|行星|星球|星空|太空|星河|cosmic|planet|saturn|galaxy/i.test(words)||dream;
  const sea=/太平洋|大西洋|印度洋|海洋|海面|海上|大海|海岛|pacific|atlantic|ocean|\bsea\b/i.test(words.replace(/sea of clouds|cloud ocean/ig,""));
  const river=!excludedRiver && /水乡|江南|小镇|河|溪|湖|水池|瀑布|池塘|river|lake|stream|pond/i.test(words);
  const arid=/沙漠|沙丘|荒漠|desert|dune/i.test(words);
  const ink=/漫画|动漫|二次元|卡通|水彩|剪纸|anime|toon|illustrat|paint/i.test(words);
  const woods=/森林|树林|丛林|雨林|针叶林|山林|松林|竹林|杉林|自然|树|枫林|樱花|银杏|秋叶|forest|grove|trees|woodland|cherry blossom|maples?|\bpines\b/i;
  const forest=woods.test(words);
  const blossom=/樱花|樱树|桃花林|cherry blossom|sakura/i.test(words);
  const autumn=earth[1]===2 || /红枫|枫林|枫叶|秋叶|银杏|fall foliage|maples?/i.test(words);
  const foliage=phrases.map(s=>s.match(/(#[a-f0-9]{6}|[\p{L}]{1,9})\s*(?:森林|树林|树叶|树冠|枫林|松林|樱花|forest|trees|woodland|grove)/iu)?.[1])
    .map(s=>s && tint(s)[0]).find(Boolean)??(blossom?"#ffb6ce":autumn?(/银杏/.test(words)?"#ffc039":"#ed6826"):undefined);
  const farms=/田野|麦田|农田|稻田|庄稼|田园|农耕|农场|farmland|wheat|crops?|paddy|rice fields?/i.test(words);
  const field=farms || /草原|花海|meadow|field/i.test(words);
  const palette=color[0]??(quiet?"#febc91":cool?"#9beaff":pigment(hue,.76,.67));
  const second=color[1]??pigment((hue+48)%360,.48,.74);
  const ground=cloudSea?"#826fc8":sea?"#458ca4":arid?"#d59e67":cool?"#d4e6eb":urban?"#596278":field?"#b3ba58":
    /月球|星球|planet|cosmic/i.test(words)?pigment(hue,.23,.42):"#779965";
  const glass=bright?palette:"#56899c",stone=cool?"#b7d2e3":"#d9b786";
  // An adjective belongs to its subject. Reserve scene-wide elevation
  // for an explicit collective request, not a mention of the sky.
  const together=/全部(?:都)?(?:悬浮|漂浮|浮空)|(?:所有|所有的)(?:物体|东西|建筑).{0,3}(?:悬浮|漂浮)|everything (?:is )?(?:floating|hovering)/i.test(words);
  const airborne=(phrase:string)=>together || /悬浮|漂浮|浮空|空中|飘在|floating|hover|flyin/i.test(phrase);
  const aloft=(pattern:RegExp)=>airborne(phrases.find(s=>pattern.test(s))??"");
  const inverted=/倒悬|倒立|倒挂|颠倒|倒转|上下翻转|upside[ -]down|inverted|hanging upside/i;
  const upright=/正立|直立|不要倒|不倒|正常的|upright|right side up/i;
  // Silhouette, supports, openings and attached details are independent.
  // A phrase can combine them without choosing a scene or a rendering style.
  const surface=(pattern:RegExp|string,base=second)=>{
    const phrase=typeof pattern==="string"?pattern:phrases.find(s=>pattern.test(s))??words;
    const alloy=/铜|金属|钢|铜锈|brass|metal|steel|copper/i.test(phrase);
    const clear=/玻璃|水晶|琉璃|晶莹|glass|crystal/i.test(phrase);
    const glazed=/陶瓷|瓷器|青瓷|白瓷|釉|瓷[碗杯壶瓶]|porcelain|glaz(?:e|ed)|ceramic/i.test(phrase);
    const grain=/木制|木质|木雕|木马|wood(?:en)?|timber/i.test(phrase);
    const finish:Part[9]=clear?"glass":alloy?"metal":grain?"wood":glazed?"glaze":"matte";
    const skin=tint(phrase)[0]??(alloy?"#c5824b":clear?"#74bdc1":base);
    return {skin,finish,phrase};
  };
  const feature=(cn:string,en:string,parts:Part[],alt=0)=>{
    const key=pick(cn,en);
    const lift=alt || (airborne(descriptions.get(key)??"")?10:0);
    add(key,parts,lift,lift?.8:0);
  };
  // Translate structure separately from material and habitat. Counts,
  // radial vs paired attachments, claws and shell can be recombined on
  // invented subjects. The central pod carries a learned profile.
  const limbs=/章鱼|八爪鱼|触手|触腕|乌贼|螃蟹|寄居蟹|蜘蛛|多足|[四五六七八九十\d](?:条|只)?(?:腿|足)|\b(?:octopus(?:es)?|squid|crabs?|spiders?|tentacles?|tentacled|[a-z]+-legged)\b/i;
  const coils=/鹦鹉螺|螺旋贝壳|海螺|蜗牛|螺旋壳|盘曲|nautilus|ammonite|snail|coiled shell/i;
  const pipes=/长笛|竖笛|双簧管|单簧管|巴松管?|萨克斯|铜管乐器|管风琴|\b(?:flutes?|oboes?|bassoons?|clarinets?|saxophones?|pipe organ)\b/i;
  const pieces=new Set<string>();
  const sculpted=(phrase:string,cn:string,en:string,p:Part[])=>{
    if(motifs.length>=8)return;
    const label=pick(cn,en);
    const name=descriptions.has(label)?label+" "+String.fromCharCode(65+motifs.length):label;
    const lift=airborne(phrase)?11:0;
    add(name,p,lift,lift?.75:0);
    motifs[motifs.length-1].spaced=true;
    descriptions.set(name,phrase);
    pieces.add(phrase);
  };
  for(const phrase of new Set(phrases)){
    if(!limbs.test(phrase) && !coils.test(phrase) && !pipes.test(phrase))continue;
    const brass=/机械|齿轮|发条|金属|黄铜|铜|brass|clockwork|mechani|copper/i.test(phrase);
    const {skin,finish}=surface(phrase,brass?"#cb8546":"#657cce");
    const trim=brass?"#ffe098":"#ffd5aa",edge=brass?"#25414c":"#332452";
    const material=brass && finish==="matte"?"metal":finish;
    const glow=tint(phrase)[1]??"#a7ffef";
    if(limbs.test(phrase)){
      const crab=/蟹|crab/i.test(phrase),arthropod=crab || /蜘蛛|足|腿|spider|legged/i.test(phrase);
      const claw=crab || /钳|爪子|claw|pincer/i.test(phrase);
      const digits=phrase.match(/(十二|十一|[一二三四五六七八九十两]|\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|twelve)[ -]*(?:条|只|根)?(?:机械|金属|发光|带刺|mechanical |brass )?(?:腿|足|触手|触腕|legs?|legged|tentacles?|tentacled)/i)?.[1]?.toLowerCase();
      const names=["","one","two","three","four","five","six","seven","eight","nine","ten","eleven","twelve"];
      const numbers=["","一","二","三","四","五","六","七","八","九","十","十一","十二"];
      const n=digits?Math.max(Number(digits)||0,names.indexOf(digits),numbers.indexOf(digits==="两"?"二":digits)):0;
      const count=Math.max(2,Math.min(12,n||8));
      const z=arthropod?2.4:5.35;
      const p:Part[]=[["pod",0,0,z,arthropod?9:7,7,arthropod?4.2:8.6,skin,0,material],
        ["orb",0,-.32,z-.25,6.55,6.45,2.45,edge,0,material],
        ["drum",0,0,z+.42,7.05,7.05,.21,trim,0,"metal"]];
      const offset=arthropod?3.5:2.7;
      for(let k=0;k<count;k++){
        const theta=arthropod?(k%2?Math.PI:0)+(Math.floor(k/2)-(Math.ceil(count/2)-1)/2)*.54:
          (k+.5)*2*Math.PI/count-Math.PI/2;
        const dx=Math.cos(theta),dy=Math.sin(theta),angle=theta*180/Math.PI;
        const width=6.1+rand()*1.45,reach=offset+width*.42;
        const foot=arthropod?0:rand()*1.3;
        p.push([arthropod?"arch":"arm",dx*reach,dy*reach,foot,width,arthropod?1:1.52,z+1.4-foot,
          blend(skin,trim,.06+.24*rand()),angle,material],
          ["orb",dx*offset,dy*offset,z-.06,1.8,1.86,1.86,brass?trim:skin,angle,material]);
      }
      for(const side of [-1,1]){
        const eye=side*1.57;
        p.push(["orb",eye,-2.8,z+1.32,2.25,1.87,2.35,trim,0,"metal"],
          ["orb",eye,-3.42,z+1.63,1.59,.94,1.71,edge,0,"glass"],
          ["orb",eye,-3.87,z+2,.91,.13,.91,glow,0,"light"],
          ["orb",eye+.12,-3.94,z+2.19,.37,.12,.55,edge,0,"glass"]);
        if(claw)p.push(["orb",side*3.25,-4,z+.32,2,6,1.76,skin,side*33,material],
          ["orb",side*4.53,-6.63,z+.74,4.04,2.8,3,skin,0,material],
          ["orb",side*3.15,-7.2,z+2.28,1.45,1.36,2.48,trim,0,material],
          ["orb",side*5.65,-7.2,z+2,1.71,1.42,3.15,skin,0,material]);
      }
      if(brass && !arthropod)p.push(["drum",0,0,z+7.19,3.7,3.7,.37,trim,0,"metal"],
        ["drum",0,0,z+7.56,3.75,3.75,.14,glow,0,"light"]);
      sculpted(phrase,crab?"巨蟹":arthropod?"长足兽":/章鱼|八爪|octopus/i.test(phrase)?"章鱼":"触腕兽",
        crab?"Crab":arthropod?"Strider":/octopus/i.test(phrase)?"Octopus":"Tendrils",p);
    }else if(coils.test(phrase)){
      const p:Part[]=[["coil",0,0,1.3,14,7.6,14,skin,0,material],
        ["pod",0,0,0,17,6,4,trim,0,material]];
      for(const side of [-1,1])p.push(["coil",0,side*1.3,1.55,13.6,5.26,13.6,trim,0,material]);
      sculpted(phrase,"螺旋贝","Nautilus",p);
    }else{
      const sax=/萨克斯|sax/i.test(phrase),paired=/巴松|bassoon/i.test(phrase);
      const dark=/簧管|巴松|oboe|clarinet|bassoon/i.test(phrase);
      const tube=dark?"#56342c":brass || sax?"#e6b052":"#b5dbdd";
      const p:Part[]=[["drum",0,0,.6,2.2,2.2,17,tube,0,dark?"wood":"metal"],
        ["drum",0,0,2,2.38,2.38,.26,trim,0,"metal",5,0,0,3.6],
        ["drum",.78,-.84,2,.19,.19,14,trim,0,"metal"],
        ["orb",0,-1.07,2.87,.69,.31,.65,edge,0,"matte",7,0,0,1.87],
        ["orb",.67,-1.13,3.2,.6,.39,.62,trim,0,"metal",7,0,0,1.87],
        ["taper",0,0,17.5,2.09,2.09,2.72,edge,0,"matte"]];
      if(sax || paired)p.push(["orb",1.54,0,0,5.22,2.22,2.82,tube,0,"metal"],
        ["drum",3.13,0,.88,2.06,2.06,paired?14:6,tube,0,material],
        ["flare",3.13,0,paired?14:6,5.12,5.12,4.76,tube,0,"metal"],
        ["drum",3.13,0,paired?18.75:10.75,4.47,4.47,.046,edge,0,"matte"]);
      else p.push(["taper",0,0,0,dark?4:2.48,dark?4:2.48,2,tube,0,"metal"]);
      sculpted(phrase,sax?"萨克斯":paired?"巴松管":dark?"簧管":"长笛",sax?"Saxophone":paired?"Bassoon":dark?"Reed":"Flute",p);
    }
  }
  // Compose bilateral silhouettes around one spine. The user's phrase also
  // remains available to the local 3D model for a later surface refinement.
  const creature=/翅膀|双翼|羽翼|蝴蝶|飞蛾|蜻蜓|飞鸟|凤凰|飞龙|蝠鲼|鳐鱼|飞鱼|wing(?:ed|s)|butterfl(?:y|ies)|dragonfl(?:y|ies)|phoenix|manta ray|flying fish|moth\b/i;
  for(const phrase of new Set(phrases.filter(s=>!pieces.has(s) && creature.test(s)))){
    const insect=/蝶|蛾|蜻蜓|butterfl|dragonfl|moth/i.test(phrase);
    const aquatic=/鳐|蝠鲼|鱼|manta|fish/i.test(phrase);
    const mechanical=/机械|齿轮|发条|钟表|clockwork|gear|mechani/i.test(phrase);
    const metal=mechanical||/铜|金属|钢|brass|steel|metal|copper/i.test(phrase);
    const crystal=/玻璃|琉璃|水晶|glass|crystal/i.test(phrase);
    const colors=tint(phrase);
    const edge=metal?"#593b2e":aquatic?"#133f6a":"#35234b";
    const shell=colors[0]??(metal?"#c98347":crystal?"#64d7fb":palette);
    const vein=colors[1]??(metal?"#ffe4a0":aquatic?"#7bf5e3":"#fff3b5");
    const finish:Part[9]=crystal?"glass":metal?"metal":"matte";
    const span=6+rand()*2, depth=insect?3:5, spread=15+rand()*15;
    const p:Part[]=[
      ["orb",0,0,1,.98,depth*2,1.1,edge,0,finish],
      ["orb",0,-depth*.83,1.2,1.35,1.46,1.37,shell,0,finish],
      ["orb",0,-depth*.48,1.44,.89,.34,.81,vein,0,finish,6,0,depth*.22]
    ];
    for(const side of [-1,1]){
      p.push(["orb",side*.47,-depth*.94,1.87,.39,.46,.42,vein,0,"light"]);
      if(insect) p.push(["orb",side*.62,-depth*1.03,2.05,.16,1.6,.15,edge,side*26,finish],
        ["orb",side*.96,-depth*1.26,2.04,.29,.29,.29,vein,0,"light"]);
      for(const section of insect?[-1,1]:[-1]){
        const reach=span*(section>0?.77:1);
        const u=side*reach*.49,v=section*(insect?1.82:.5),a=side*section*spread;
        const w=reach*1.24,d=insect?3.55:5.4;
        p.push(["orb",u,v,1.43,w,d,.64,edge,a,finish],
          ["orb",u,v,1.37,w*.91,d*.86,.82,shell,a,finish],
          ["orb",u,v,1.47,w*.87,.16,.76,vein,a,"metal"]);
        if(insect||mechanical) p.push(["orb",u*1.42,v*1.25,1.32,1.57,1.57,1.02,edge,0,finish],
          ["orb",u*1.42,v*1.25,1.29,1.01,1.01,1.15,vein,0,"light"]);
        else for(let k=0;k<5;k++) p.push(["orb",side*(1.1+k*1.12),1-k*.44,1.46-k*.07,
          1.48,5.5-k*.25,.6,blend(shell,vein,k*.17),-side*(18+k*6),finish]);
      }
      if(!insect)p.push(["orb",side*1.02,depth*.96,1.15,1.63,4.2,.72,shell,-side*31,finish]);
    }
    const label=pick("意象 ","Form ")+String.fromCharCode(65+motifs.length);
    add(label,p,12+rand()*3,1.1);
    descriptions.set(label,phrase);
  }
  const count=words.match(/(\d{1,2})\s*(?:层|瓣|根|片|面|个|petals|columns|floors|blades)/i);
  const copies=Math.min(16,Math.max(3,Number(count?.[1]??6)));
  // Scanned proportions set conservative dimensions. The actual mesh is
  // decoded at the destination; an address contains no voxels or source text.
  for(const [pattern,cn,en,solid,w,d,h] of [
    [/花瓶|陶罐|\bvases?\b|\burns?\b/i,"花瓶","Vase",undefined,11,11,14],
    [/花盆|flower ?pots?/i,"花盆","Planter","pot",11,11,9],
    [/大碗|瓷碗|陶碗|果碗|\bbowls?\b/i,"陶碗","Bowl","bowl",11,11,5],
    [/茶杯|咖啡杯|马克杯|带把(?:的)?杯子|\b(?:mugs?|teacups?|coffee cups?)\b/i,"马克杯","Mug","mug",14,10.6,11],
    [/水壶|奶壶|(?<!汽)水罐|\b(?:pitchers?|jugs?)\b/i,"水壶","Pitcher","jug",11,8,13],
    [/茶壶|瓷壶|\b(?:teapots?|kettles?)\b/i,"陶艺馆","Porcelain","teapot",15,14,11],
    [/礼帽|草帽|帽子|\bhats?\b/i,"礼帽","Hat","hat",14,15,7],
    [/骏马|白马|飞马|木马|马匹|马雕塑|马雕像|\bhorses?\b/i,"骏马","Horse","horse",17,4.8,12],
    [/大象|巨象|象雕像|\belephants?\b/i,"大象","Elephant","elephant",10,11,14],
    [/小狗|狗狗|小犬|\b(?:puppy|dogs?)\b/i,"小狗","Puppy","dog",12,9,10],
    [/靴子|长靴|\bboots?\b/i,"靴子","Boot","boot",6,15,10],
    [/铜钟|吊钟|铃铛|\bbells?\b(?![ -]?tower)/i,"铜钟","Bell","bell",7,7,13],
    [/锤子|铁锤|\bhammers?\b/i,"锤子","Hammer","hammer",16,3.8,6],
    [/篮子|竹篮|提篮|\bbaskets?\b/i,"篮子","Basket","basket",12,9,13]
  ] as const){
    if(!pattern.test(words) || motifs.length===8)continue;
    const {skin,finish,phrase}=surface(pattern,solid==="teapot"?"#f8e5d2":"#e5af74");
    const stretch=/高挑|细长|修长|slender|tall/i.test(phrase)?1.24:/扁平|矮胖|flat|squat/i.test(phrase)?.74:1;
    const fired=finish==="matte" && (solid==="mug" || solid==="teapot" || solid==="bowl") &&
      !/哑光|磨砂|陶土|陶碗|matte|clay/i.test(phrase);
    descriptions.set(pick(cn,en),phrase);
    feature(cn,en,[["box",0,0,0,w,d,h*stretch,skin,0,fired?"glaze":finish]]);
    const motif=motifs[motifs.length-1];
    motif.contour=solid==="bowl"?"bowl":!solid || solid==="pot"?"vessel":"sculpture";
    if(solid)motif.solid=solid;
    // The scanned spout points along (-x,-z), the mug handle along -x.
    // Turn both the conservative envelope and the decoded shape.
    if(solid==="teapot" || solid==="mug"){
      const spout=solid==="teapot" && words.match(/(?:壶嘴|spout)[^，、,;；]{0,13}?(左|右|left|right)/i);
      const handle=words.match(/(?:壶把|杯把|把手|handle)[^，、,;；]{0,13}?(左|右|left|right)/i);
      const side=spout || handle;
      if(side){
        const left=/左|left/i.test(side[1]);
        motif.parts[0][8]=(solid==="teapot"?45:0)+(left===!!(spout || solid==="mug")?0:180);
      }
    }
  }
  const structures=[/灯塔|观景塔|light ?house|\bbeacon\b/i,/风车|风磨|windmill/i,/钟楼|钟塔|(?:bell|clock)[ -]?tower/i];
  for(const pattern of structures.filter(re=>re.test(words)).sort((a,b)=>words.search(a)-words.search(b))){
    const mill=pattern===structures[1];
    const {skin,finish,phrase}=surface(pattern);
    const paint=tint(phrase);
    const cap=tint(phrase.match(/(?:红|蓝|金|白|黑|绿)色?(?=屋?顶)|(?:red|blue|gold|white|black|green)(?=[ -]roof)/i)?.[0]??"")[0];
    const wall=paint.find(c=>c!==cap)??(cap?"#fff9ec":skin);
    const roof=cap??paint[0]??palette;
    if(pattern===structures[2]){
      const bricks=/红砖|red brick/i.test(phrase)?"#af5141":paint.length?wall:"#ab6248";
      const edge="#ebd5af",bronze="#604129";
      const belfry:Part[]=[
        ["box",0,0,0,8.1,8.1,1.4,edge,0,"brick"],
        ["box",0,0,1.4,7,7,17.6,bricks,0,"brick"],
        ["box",0,0,11.4,7.55,7.55,.44,edge,0,"brick",2,0,0,7.25],
        ["box",0,0,19,5.6,5.6,2.4,bronze,0,"wood"],
        ["roof",0,0,21.4,8.1,8.1,4,cap??"#366969",0,"metal"],
        ["box",0,-3.55,0,2.45,.22,3.7,bronze,0,"wood"]];
      for(const sign of [-1,1]){
        belfry.push(["box",sign*3.25,-3.28,1.4,.75,.75,17.6,edge,0,"brick",2,0,6.56],
          ["box",sign*1.32,-3.53,5,1.22,.16,2.2,glass,0,"glass",2,0,0,3.1],
          ["orb",0,sign*3.55,12.8,4.88,.48,4.88,bronze,0,"metal"],
          ["orb",0,sign*3.74,13.03,4.42,.31,4.42,"#ffe9be",0,"light"],
          ["box",0,sign*3.94,15.24,.14,.10,1.74,bronze,0,"metal"],
          ["box",0,sign*4.02,15.24,.21,.10,1.28,bronze,0,"metal"],
          ["orb",0,sign*4.08,15.08,.32,.12,.32,bronze,0,"metal"]);
      }
      for(const sign of [-1,1]) belfry.push(
        ["box",sign*2.8,-2.8,19,.34,.34,2.4,edge,0,"brick",5,0,1.4],
        ["box",-1.4,sign*2.8,19,.34,.34,2.4,edge,0,"brick",3,1.4],
        ["box",sign*3.53,-1.32,5,.16,1.22,2.2,glass,0,"glass",2,0,2.64],
        ["box",sign*3.53,-1.32,8.1,.16,1.22,2.2,glass,0,"glass",2,0,2.64]);
      belfry.push(["box",0,0,21.23,7.82,7.82,.22,edge],
        ["box",0,-3.94,3.67,3.24,1.15,.26,edge],
        ["box",0,-6.27,0,3,.73,.13,edge,0,"brick",4,0,.65,.11]);
      descriptions.set(pick("钟楼","Clock tower"),phrase);
      feature("钟楼","Clock tower",belfry);
      const clock=motifs.find(m=>m.parts===belfry);
      if(clock) clock.dial=true;
      continue;
    }
    descriptions.set(pick(mill?"风车":"灯塔",mill?"Windmill":"Beacon"),phrase);
    const plaster=paint.length || finish!=="matte"?wall:"#f1dfbd";
    const tower:Part[]=[
      ["taper",0,0,0,9,9,17.72,plaster,0,finish],
      ["drum",0,0,17.9,7,7,.5,stone,0,"metal"],
      ["drum",0,0,18.4,4.5,4.5,3.7,"#ffcd77",0,"light"],
      ["cone",0,0,22.1,7,7,3.6,roof,0,"metal"]];
    tower.push(["drum",0,0,0,9.32,9.32,1.16,"#96745e",0,"brick"],
      ["box",0,-4.42,.04,1.84,.42,2.98,"#573c31",0,"wood"],
      ["box",0,-4.44,3,2.13,1.08,.21,stone],
      ["drum",0,0,17.56,7.4,7.4,.36,"#684334",0,"metal"]);
    for(const sign of [-1,1])for(let j=0;j<3;j++)
      tower.push(["box",sign*(3.88-j*.5),0,4.5+4.1*j,.37,1.13,1.47,glass,0,"glass"]);
    if(mill) {
      tower.push(["box",0,-3.12,16.63,.74,2.14,.74,stone,0,"metal"],
        ["orb",0,-4.1,16,2,1.4,2,stone,0,"metal"]);
      const blades=count?copies:4;
      if(blades===4){
        for(const side of [-1,1]){
          tower.push(["box",side*4.5,-4.14,16.77,8.6,.22,.42,roof,0,"wood"],
            ["box",0,-4.14,side*4.5+12.7,.42,.22,8.6,roof,0,"wood"],
            ["box",side*5.75,-4.13,side>0?16.97:15.71,5.94,.13,1.26,"#fff2ce",0,"matte"],
            ["box",side>0?-.63:.63,-4.13,side*5.75+14,1.26,.13,5.94,"#fff2ce",0,"matte"]);
        }
      } else for(let i=0;i<blades;i++){
        const angle=i*Math.PI*2/blades;
        tower.push(["orb",Math.cos(angle),-4.1,15.53+Math.sin(angle),1.19,.45,1.2,
          roof,0,"wood",10,Math.cos(angle)*.88,0,Math.sin(angle)*.88,0,0,1.6]);
      }
    }else tower.push(["box",0,-4.21,2,1.4,.5,2.5,glass,0,"glass",4,0,.48,4.1]);
    feature(mill?"风车":"灯塔",mill?"Windmill":"Beacon",tower);
  }
  if(/气球|飞艇|热气球|airship|balloon|zeppelin/i.test(words)){
    const {skin,finish,phrase}=surface(/气球|飞艇|airship|balloon|zeppelin/i,"#f37955");
    const airship=/飞艇|airship|zeppelin/i.test(words);
    descriptions.set(pick(airship?"飞艇":"热气球",airship?"Airship":"Balloon"),phrase);
    const balloon:Part[]=[["box",0,0,0,4,3,2.2,"#93694b",0,"wood"],
      ["orb",0,0,5,airship?22:12,11,airship?9:14,skin,0,finish]];
    for(const side of [-1,1]) balloon.push(["drum",-1.7,side*1.2,2,.12,.12,5,"#594236",0,"wood",2,3.4]);
    if(airship) balloon.push(["gem",9,0,8,5,.9,8,palette],["gem",9,0,9,5,10,1,palette]);
    else {
      balloon.push(["cone",0,0,4,5.8,5.8,4,skin],["orb",0,0,2.5,.9,.9,1.6,"#ff9e61",0,"light"]);
      for(let i=0;i<12;i++){
        const a=i*Math.PI/6;
        balloon.push(["orb",Math.cos(a)*3.6,Math.sin(a)*3.22,6.3,5.1,3.4,11.3,
          i%3===0?blend(skin,"#fff9da",.6):skin,i*30,finish]);
      }
    }
    feature(airship?"飞艇":"热气球",airship?"Airship":"Balloon",balloon,12);
  }
  if(/航船|帆船|纸船|海盗船|sailboat|galleon|paper boat|tall ship/i.test(words)){
    const {skin,finish,phrase}=surface(/航船|帆船|纸船|海盗船|sailboat|galleon|paper boat|tall ship/i);
    descriptions.set(pick("风帆","Sail"),phrase);
    feature("风帆","Sail",[
      ["orb",0,0,0,21,7,4.5,"#844328",0,"wood"],
      ["box",0,0,3.1,17,5.5,.45,stone,0,"wood"],
      ["drum",-4,0,3,.39,.39,13,stone,0,"wood",2,7],
      ["box",-3.5,0,6,6.2,.4,.73,"#ffecbb",0,finish,12,-.04,0,.74,0,0,.43],
      ["box",3.8,0,5,6,.4,.7,skin,0,finish,10,-.07,0,.7,0,0,.34]]);
  }
  if(/蘑菇|菌伞|水母|jellyfish|mushroom/i.test(words)){
    const {skin,finish,phrase}=surface(/蘑菇|菌伞|水母|jellyfish|mushroom/i,"#ec6755");
    const jelly=/水母|jellyfish/i.test(words);
    descriptions.set(pick(jelly?"浮游水母":"菌伞",jelly?"Medusa":"Mushroom"),
      phrase.replace(/菌伞/g,"蘑菇"));
    const cap:Part[]=[["orb",0,0,7.8,14,14,6.5,skin,0,jelly?"glass":finish],
      ["drum",0,0,8.3,11.9,11.9,.35,blend(skin,"#fff3bf",.56),0,"light"]];
    if(!jelly) cap.push(["drum",0,0,0,4,4,1.15,stone,0,"matte",8,0,0,1.12,0,0,.63]);
    for(let i=0;i<copies;i++){
      const angle=i*Math.PI*2/copies,x=3.6*Math.cos(angle),y=3.6*Math.sin(angle);
      cap.push(jelly?["orb",x,y,0,.4,.4,1.3,palette,0,"light",10,.13,0,.86,0,34,1.5]:
        ["orb",x,y,13.16,1.1,1.1,.56,"#fff1d4"]);
    }
    feature(jelly?"浮游水母":"菌伞",jelly?"Medusa":"Mushroom",cap,jelly?9:0);
  }
  const whaleHall=phrases.find(s=>/鲸|whale/i.test(s) && /图书馆|library/i.test(s));
  if(/鲸|whale/i.test(words)) {
    const body:Part[]=[
      ["orb",-1,0,1,16,5.2,5.5,"#507d9f"],["orb",-2,-.1,.87,13,5,3,"#cddde7"],
      ["orb",6,0,2.5,6,2.6,2.9,"#507d9f"],["orb",8,0,3.35,5,1.5,1.5,"#5584ac"],
      ["orb",10,2,4,3,5.5,.58,"#5984ad",32],["orb",10,-2,4,3,5.5,.58,"#5984ad",-32],
      ["orb",-5,-2.17,3,.43,.42,.45,"#132544"],["orb",-5,2.17,3,.43,.42,.45,"#132544"],
      ["orb",0,-3,2,5,1.6,.63,"#47749a",-35],["orb",0,3,2,5,1.6,.63,"#47749a",35],
      ["orb",-3,-2.34,3.7,.16,.2,.18,"#c3efff",0,"light",7,.9,0,.04]];
    if(whaleHall){
      body.push(["box",-1,0,4.2,9.1,4.8,3.48,"#4b334c",0,"wood"],
        ["roof",-1,0,7.68,10.5,5.6,2.66,"#286064",0,"metal"]);
      for(const side of [-1,1])body.push(
        ["box",-4.87,side*2.42,5.41,.85,.12,1.82,"#ffcf73",0,"light",8,1.1,0,0],
        ["box",-1,side*2.51,5.3,8.98,.27,.19,"#fcc57a",0,"metal"]);
      sculpted(whaleHall,"鲸鱼图书馆","Whale library",body);
    }else add(pick("云鲸","Cloud whale"),body,12,2.4,true);
  }
  if(phrases.some(s=>s!==whaleHall && /书|图书馆|library|books?|pages/i.test(s))) {
    const pages:Part[]=[
      ["box",0,0,0,19,13,.7,"#594153",0,"wood"],
      ["box",-5,0,.75,8.6,12,.18,"#fff2d1",0,"matte",12,.08,0,.19],
      ["box",5,0,.75,8.6,12,.18,"#ffe9bf",0,"matte",12,-.08,0,.19],
      ["box",-4.3,2,3,8,3.5,.86,"#996744",0,"wood",7,0,0,1.45,5],
      ["box",3.5,0,3,1.25,5,6,second,0,"wood",4,1.35,0,0],
      ["box",3.5,0,7.8,1.3,5.1,.17,palette,0,"light",4,1.35,0,0]];
    const flying=aloft(/书|book|library/i);
    add(pick("书页山谷","Folio valley"),pages,flying?14:0,flying?1:0);
  }
  if(/琴|钢琴|音乐|piano|music/i.test(words)) {
    add(pick("琴键长阶","Ivory stairs"),[
      ["box",-10,0,0,1.21,9,.8,"#ffeedb",0,"matte",17,1.25,0,.4],
      ...[0,1,3,4,5,7,8,10,11,12,14,15].map(n=>
        ["box",-9.375+1.25*n,1.8,1.15+.4*n,.69,5,.42,"#27273e",0,"matte"] as Part),
      ["box",-10,4.34,.72,1.26,.29,.4,"#85512b",0,"wood",17,1.25,0,.4],
      ["drum",-10,4.34,.91,.17,.17,1.48,"#eab75c",0,"metal",17,1.25,0,.4],
      ["orb",-10,4.34,2.27,.32,.32,.32,palette,0,"light",17,1.25,0,.4],
      ["box",-10,-4.43,.55,1.21,.16,.068,"#f0be68",0,"metal",17,1.25,0,.4]],aloft(/琴|音乐|piano|music/i)?6:0);
  }
  const bridge=/桥|\bbridges?\b/i;
  if(bridge.test(words)){
    const {skin,phrase}=surface(bridge,"#cbbba4");
    const wood=/木桥|wooden bridge/i.test(phrase);
    const finish=wood?"wood":"brick";
    const deck:Part[]=[
      ["box",0,0,4.2,26,5,.62,skin,0,finish],
      ["box",-10,0,0,3.4,5.1,4.2,skin,0,finish,2,20],
      ["box",-12,-2.27,4.82,.36,.36,1.28,skin,0,finish,13,2],
      ["box",-12,2.27,4.82,.36,.36,1.28,skin,0,finish,13,2],
      ["box",0,-2.27,5.92,25,.43,.23,skin,0,finish,2,0,4.54]];
    for(const sign of [-1,1])for(let i=0;i<6;i++){
      const h=4.82*(i+1)/7;
      deck.push(["box",sign*(18.5-i),0,0,1,5,h,skin,0,finish]);
      const span=8.3-Math.sqrt(1-((i+.5)/6)**2)*8.15;
      deck.push(["box",sign*(8.3-span/2),0,4.2-(i+1)*.58,span,5,.58,skin,0,finish]);
    }
    descriptions.set(pick("步行桥","Footbridge"),phrase);
    feature("步行桥","Footbridge",deck);
  }
  if(/门|portal|\bgate\b/i.test(words) || (!bridge.test(words) && /拱|arch/i.test(words))) {
    add(pick("星环拱门","Halo gate"),[
      ["hoop",0,0,0,17,2.6,16,stone,0,"metal"],["hoop",0,-1.18,.5,16,.5,15,palette,0,"light"],
      ["drum",-8,0,0,4.8,5.4,.48,stone,0,"brick",2,16],
      ["drum",-8,0,.42,4.3,4.8,.51,"#cb954e",0,"metal",2,16],
      ["drum",-8,0,.89,3.58,4.1,2.4,stone,0,"brick",2,16],
      ["drum",-8,0,3.26,3.92,4.36,.25,"#ffcc72",0,"metal",2,16],
      ["cone",-8,0,3.48,4.04,4.46,2.36,stone,0,"brick",2,16]],0,0,true);
  }
  if(!absent.houses && (/城堡|宫殿|城池|castle|palace/i.test(words) || (dream && !motifs.length && !urban && !forest && !field && !river))) {
    const towers:Part[]=[["box",0,0,0,15,12,12,stone,0,"brick"],["cone",0,0,12,17,16,11,second],
      ["drum",0,0,22,.18,.18,2.9,palette,0,"metal"],["gem",0,0,24,.95,.95,2,"#fff2b9",0,"light"]];
    for(const y of [-6,6]) {
      towers.push(["drum",-7,y,0,5,5,15,stone,0,"brick",2,14],["cone",-7,y,15,6,6,8,palette,0,"metal",2,14]);
      towers.push(["box",-3.6,y*1.012,6,1.3,.25,3,"#ffde99",0,"light",4,2.4],
        ["orb",-3.6,y*1.012,8.3,1.3,.25,1.3,"#ffde99",0,"light",4,2.4],
        ["drum",-7,y,14.3,5.6,5.6,.55,"#ffcd81",0,"metal",2,14],
        ["drum",-7,y,4,5.07,5.07,.38,"#ffcd81",0,"metal",2,14],
        ["box",-4.2,y*1.026,11,.76,.62,1.9,stone,0,"brick",7,1.4]);
    }
    add(pick("云顶宫","Citadel"),towers,aloft(/宫|城堡|castle|palace/i)?10:0,0,true);
    descriptions.set(pick("云顶宫","Citadel"),"A fairytale palace with four slender spires and glowing arched windows");
  }
  const cabin=/木屋|木房子|木质小屋|\b(?:log cabins?|cabins?|wooden (?:houses?|cottages?))\b/i;
  const timber=cabin.test(words);
  if(!absent.houses && (timber || /江南|水乡|小镇|村|小屋|民居|老家|小巷|village|\bhouses?\b|\btown\b|cottage/i.test(words.replace(brickBlock,"")))) {
    const wall:Part=timber?["box",0,0,0,15,10,7,"#b4754a",0,"wood"]:["box",0,0,0,15,10,7,"#f0e3c9"];
    const p:Part[]=[wall,["roof",0,0,7,17,12,3,"#384655"],
      ["box",0,-5.5,3.4,16,2,.34,"#674134",0,"wood"],
      ["box",-6.7,-5.15,0,.24,.34,7,"#623d31",0,"wood",7,2.23],
      ["box",-5.6,-5.02,4.4,1.65,.16,1.9,"#6e7882",0,"glass",6,2.23],
      ["box",-5.6,-5.13,4.4,.095,.12,1.9,"#824b2e",0,"wood",6,2.23],
      ["box",0,-5.13,5.76,13.95,.13,.098,"#824b2e",0,"wood"],
      ["box",0,-5.09,0,2,.32,3.3,"#644135",0,"wood"],
      ["box",-.47,-5.26,1.48,.74,.07,1.43,"#467689",0,"glass",2,.94],
      ["box",-.43,-5.27,.17,.72,.08,.91,"#a95f33",0,"wood",2,.86],
      ["box",-.12,-5.32,1.26,.07,.10,.42,"#c58b43",0,"metal",2,.24],
      ["orb",-6,-6,2.4,.75,.75,.94,"#ff6443",0,"light",2,12]];
    p.push(["box",0,0,9.83,17.15,.42,.31,"#324354",0,"brick"],
      ["box",-5.6,5.03,4.25,1.5,.14,1.84,"#5995a1",0,"glass",6,2.23],
      ["box",-4.46,5.03,1.13,1.33,.14,1.62,"#45747a",0,"glass",5,2.23],
      ["box",0,-5.58,4.36,15.8,.12,.14,"#814b32",0,"wood"],
      ["box",-7.62,-5.58,3.69,.085,.12,.68,"#814b32",0,"wood",17,.95]);
    p.push(["box",-3.32,-5.02,1.04,3.6,.18,1.72,"#326777",0,"glass",2,6.64],
      ["box",-3.32,-5.19,.94,3.99,.42,.18,"#5c3831",0,"wood",2,6.64],
      ["box",-3.32,-5.13,2.25,3.6,.11,.085,"#693c26",0,"wood",2,6.64],
      ["box",0,-5.05,.02,15.1,.13,.58,"#7e7770",0,"brick",2,0,10.1],
      ["box",0,-5.08,6.5,15.36,.27,.49,"#6f402b",0,"wood",2,0,10.16],
      ["box",0,-5.96,6.81,17.08,.16,.28,"#403633",0,"wood",2,0,11.92]);
    for(const side of [-1,1]) p.push(
      ["box",side*3.32-1.73,-5.14,1.08,.065,.08,1.7,"#693c26",0,"wood",6,.69],
      ["box",side*7.54,0,.02,.12,10,.63,"#7e7770",0,"brick"],
      ["box",side*7.52,-2.8,4.14,.14,1.44,1.92,"#629195",0,"glass",3,0,2.8],
      ["box",side*7.52,-2.8,1.12,.14,1.44,1.53,"#538390",0,"glass",3,0,2.8],
      ["box",side*7.55,-4.2,0,.22,.23,7,"#684736",0,"wood",4,0,2.8],
      ["box",side*7.56,0,3.43,.18,10.22,.22,"#76432b",0,"wood"],
      ["box",side*8.5,0,7.36,.14,2.1,.67,"#925039",0,"wood"]);
    p.push(
      ["drum",-6,-6,3.32,.055,.055,.21,"#453627",0,"metal",2,12],
      ["drum",-6,-6,2.35,.34,.34,.13,"#6d3523",0,"metal",2,12],
      ["drum",-6,-6,2.02,.06,.06,.37,"#e6a249",0,"wood",2,12],
      ["box",-3.32,-5.63,.04,3.3,.61,.52,"#925240",0,"brick",2,6.64],
      ["box",-3.32,-5.63,.55,3.45,.69,.09,"#d39961",0,"wood",2,6.64],
    );
    for(const s of [-1,1]) p.push(
      ["orb",s*3.32-1.4,-5.63,.51,.68,.55,.39,"#679142",0,"matte",6,.56],
      ["orb",s*3.32-1.39,-5.72,.81,.18,.15,.19,s<0?"#ffba57":"#e7717c",0,"matte",10,.31]);
    add(pick("灯笼客栈","Lantern inn"),p,0,0,false,"village");
    descriptions.set(pick("灯笼客栈","Lantern inn"),timber?"A timber cabin with a wooden balcony and lanterns":"A small inn with a wooden balcony and lanterns");
  }
  if(urban) {
    const h=16+Math.floor(rand()*22),parts:Part[]=[["box",0,0,0,14,15,h,masonry?"#af5141":"#445470",0,masonry?"brick":"metal"],
      ["box",0,0,h,11,12,4,"#667789"],["box",0,0,h+4,7,9,.8,palette,0,"light"]];
    for(const side of [-1,1]) parts.push(
      ["box",0,side*7.51,1,13,.13,1.5,glass,0,bright?"light":"glass",Math.floor(h/3),0,0,3],
      ["box",side*7.01,0,1,.13,14,1.5,glass,0,bright?"light":"glass",Math.floor(h/3),0,0,3],
      ["box",side*7.11,-6.8,0,.23,.2,h,"#9aabb0",0,"metal",10,0,1.52],
      ["box",-6.7,side*7.61,0,.21,.21,h,"#9aabb0",0,"metal",9,1.67]);
    if(masonry)descriptions.set(pick("云端街区","Sky district"),phrases.find(s=>brickBlock.test(s))??words);
    else if(/尖塔|水晶|彩窗|彩色玻璃|spires?|stained glass|crystal/i.test(words)){
      parts.splice(0,parts.length,...spires(h,hash));
    }
    add(pick("云端街区","Sky district"),parts,0,0,false,"city");
  }
  if(falls && !skyCity && !islands){
    // A water lip, a rock shelf and a pool share one fitted local frame.
    add(pick("流泉","Falls"),[
      ["box",0,.9,0,10,5,13,"#566e66"],
      ["gem",-5,0,0,5,7,15,"#445668"],["gem",5,0,0,6,8,14,"#667374"],
      ["drum",0,.42,12.85,8,5,.22,"#73e3dd",0,"water"],
      ["orb",0,-2.7,0,12,7,.55,"#2a949c",0,"water"],
      ["drum",-2.4,-1.96,.26,1.36,.82,12.8,"#7ddff6",0,"water",5,1.2]
    ]);
  }
  if((field && dream)||/花|blossom|flowers/i.test(words.replace(/樱花|桃花林|花瓶|花盆|cherry blossoms?/ig,""))){
    const petals:Part[]=[["drum",0,0,0,.46,.46,6,"#557b51"],["orb",0,0,5.8,3,3,1.8,"#ffd962",0,"light"]];
    for(let i=0;i<10;i++) {
      const a=i*Math.PI/5;
      petals.push(["orb",3.3*Math.cos(a),3.3*Math.sin(a),5.6,6,2.45,1.2,i%2?second:palette,i*36,"leaf"]);
    }
    add(pick("花冠","Bloom"),petals);
  }
  if(!treeless && (forest||quiet||islands||dream)) {
    const p:Part[]=[["drum",0,0,0,.95,.95,3.4,"#755344",0,"wood"],
      ["drum",0,0,3.4,6,6,5.6,"#755344",0,"wood"]];
    for(let i=0;i<9;i++){
      const a=i*2.4;
      p.push(["orb",Math.sin(a)*3,Math.cos(a)*3,5+i*.62,8,7,6,blend("#5a936c",palette,i*.06),i*36,"leaf"]);
    }
    add(pick("落光树","Canopy"),p,0,0,false,"grove");
    descriptions.set(pick("落光树","Canopy"),blossom?"A pink cherry blossom tree":autumn?"A spreading autumn tree with golden leaves":
      /松|pine/i.test(words)?"A tall evergreen pine tree":"A leafy tree with a branching trunk");
  }
  // A recognized building must not silently consume a second, unfamiliar
  // object. Keep its user description for local inference only. Avoid turning
  // weather, lighting and scene-setting clauses into separate sculptures.
  if(phrases.length>1 && !surprise){
    const mixed=motifs.length>0;
    const setting=/瀑布|飞瀑|\b(?:waterfalls?|cascades?)\b|世界|梦境|云海|浮岛|极光|晴天|晚霞|天空|清晨|落日|暮色|夕阳|夜晚|黄昏|日落|海边|山谷|河谷|下雨|下雪|光照|雾气|地面|远景|无人机|河流|海洋|发光的河|溪流|河边|^飞|^带我去|^想象|\b(?:world|sky|islands?|aurora|night|morning|dusk|sunset|valley|coast|lighting|weather|rain|snow|river|clouds?|ocean)\b/i;
    for(const phrase of new Set(phrases.slice(0,8))){
      if(motifs.length===8) break;
      if(creature.test(phrase) || pieces.has(phrase)) continue;
      if(motifs.some(m=>m.solid) && /^(?:壶?[嘴把柄]|杯把|把手|(?:the )?(?:spout|handle)\b)/i.test(phrase))continue;
      if((mixed && (setting.test(phrase) || /^(?:小河|湖泊|松林|午后阳光|阳光)$/.test(phrase) || phrase.length<2)) ||
         (phrases.length>1 && /^(?:生成|构建|创造|想象|请生成|带我去|我想去).*(?:场景|世界|梦境|浮岛|河谷|山谷)$/.test(phrase))) continue;
      const label=pick("意象 ","Form ")+String.fromCharCode(65+motifs.length);
      const shape=sketch(phrase,seed).motifs[0];
      if(mixed && !/^(光影雕塑|Light sculpture)$/.test(shape.name)) continue;
      add(label,shape.parts,shape.lift,shape.float);
      if(shape.contour)motifs[motifs.length-1].contour=shape.contour;
      descriptions.set(label,phrase);
    }
  }
  // In an ordinary pasture a flower is ground cover, not a six metre
  // landmark. Leave room for explicitly requested props and real animals.
  if(field && !motifs.length && !arid && !dream){
    add(pick("草甸","Meadow"),[
      ["orb",0,0,0,1.2,.84,.36,"#7e944b",0,"leaf"],
      ["orb",.38,.13,0,.84,.59,.28,"#9caa62",28,"leaf"]
    ]);
  }
  if(!motifs.length || motifs.every(m=>m.rare)) {
    const p:Part[]=[];
    if(arid || cool || /晶|矿|山|crystal|mountain/i.test(words)) {
      for(let k=0;k<8;k++) p.push(["gem",rand()*13-6,rand()*13-6,0,4+rand()*4,5,rand()*15+6,
        blend(ground,palette,rand()),k*30,cool?"glass":"matte"]);
    } else {
      // The decoder fills the conservative box. Keep the subject available
      // for a later text-to-mesh pass without treating an analogy as recognition.
      const narrow=/高挑|细长|尖|tall|slender/i.test(words);
      const width=narrow?6:8+rand()*6;
      const height=narrow?21:/扁平|低矮|flat|low/i.test(words)?6:10+rand()*9;
      const {skin,finish}=surface(/./,palette);
      p.push(["box",0,0,0,width,width*(.65+.34*rand()),height,skin,0,finish]);
    }
    if(motifs.length<8){
      const flying=airborne(words);
      add(pick("光影雕塑","Light sculpture"),p,flying?12:0,flying?1.4:0);
      if(p.length===1)motifs[motifs.length-1].contour="sculpture";
    }
  }
  // A direct colour instruction overrides the procedural palette.
  const skyColor=tint(words.match(/(?:天空|天色|sky)(?:是|要|用|为|变成| is | in )?(#[0-9a-f]{6}|[\p{L}]{1,10})/iu)?.[1]??
    words.match(/(#[0-9a-f]{6}|[\p{L}]{1,9})\s*(?:天空|天色|sky)/iu)?.[1]??"")[0];
  // Bind a spatial modifier to the named object. Do not flip the entire
  // landscape when only one building in an enumeration hangs upside down.
  const labels:[RegExp,RegExp][]=[
    [/云顶宫|Citadel/,/城堡|宫殿|城池|castle|palace/i],[/云端街区|Sky district/,/城市|街区|楼宇|都市|city|downtown/i],
    [/灯笼客栈|Lantern inn/,/村|小镇|小屋|木屋|民居|客栈|town|village|cottage|house|cabin/i],
    [/落光树|Canopy/,/树林|森林|树|松林|林地|forest|tree|grove/i],
    [/星环拱门|Halo gate/,/门|拱|gate|portal|arch/i],[/步行桥|Footbridge/,bridge],[/钟楼|Clock tower/,structures[2]],
    [/花瓶|Vase/,/花瓶|花盆|陶罐|vase|flower ?pot|\burns?\b/i],[/陶碗|Bowl/,/碗|bowl/i],
    [/陶艺馆|Porcelain/,/壶|杯|teapot|cup|mug/i],[/菌伞|Mushroom/,/菌|蘑菇|mushroom/i],
    [/书页山谷|Folio valley/,/书|book|library/i],[/灯塔|Beacon/,structures[0]],[/风车|Windmill/,structures[1]]
  ];
  const unscoped=phrases.some(s=>inverted.test(s) && !upright.test(s) && !labels.some(([,pattern])=>pattern.test(s)));
  for(const m of motifs){
    const match=labels.find(([label])=>label.test(m.name))?.[1];
    if(m.contour || m.parts.some(p=>p[0]==="pod")){
      m.spaced=true;
      m.hint=describeShape(descriptions.get(m.name)??words);
    }
    if(!m.family && !m.rare && /^(浮游水母|Medusa|陶艺馆|Porcelain|风车|Windmill|灯塔|Beacon|钟楼|Clock tower|步行桥|Footbridge|热气球|Balloon|飞艇|Airship|意象 .|Form .)$/.test(m.name))
      m.spaced=true;
    const clause=phrases.find(s=>match?.test(s) || s.toLowerCase().includes(m.name.toLowerCase()))??descriptions.get(m.name)??"";
    if((inverted.test(clause) || unscoped) && !upright.test(clause)){
      m.inverted=true;
      m.lift=Math.max(m.lift??0,9);
    }
    if(skyCity && m.family==="city" && !/地面|地上|on the ground/i.test(clause)){
      m.island=true;m.lift=22;m.float=.65;
    }
    if(islands && (m.family || m.solid || m.spaced || match || /^(意象|Form) /.test(m.name)) && !/星环拱门|Halo gate/.test(m.name) && !/地面|地上|on the ground/i.test(clause)){
      m.island=true;
      m.lift=m.inverted?8:m.family==="grove"?21:17;
      m.float=.72;
    }
    if(cloudSea && /星环拱门|Halo gate/.test(m.name)) m.lift=5;
  }
  if(falls){
    const source=motifs.find(m=>m.island && m.family==="city" && !m.inverted) ??
      motifs.find(m=>m.island && !m.inverted) ?? motifs.find(m=>m.name===pick("流泉","Falls"));
    if(source) source.cascade=flow;
  }
  // Keep established secondary anchors. A new contour decoder must not
  // take the launch view away from a landmark mentioned before the prop.
  if(motifs[0].contour){
    let first=0,earliest=Infinity;
    motifs.forEach((m,i)=>{
      const phrase=descriptions.get(m.name);
      if(m.family || m.rare || !phrase)return;
      const at=words.indexOf(phrase);
      if(at>=0 && at<earliest){first=i;earliest=at;}
    });
    if(first)motifs.unshift(...motifs.splice(first,1));
  }
  // Local sculpting defaults to the primary motif. Keep an unfamiliar
  // leading subject ahead of later scenery, in either language.
  const novel=motifs.findIndex(m=>m.contour==="sculpture" && !m.solid && descriptions.has(m.name));
  if(novel>0){
    const at=phrases.indexOf(descriptions.get(motifs[novel].name)!);
    const first=motifs[0],pattern=labels.find(([label])=>label.test(first.name))?.[1];
    const previous=phrases.findIndex(p=>pattern?.test(p) || p===descriptions.get(first.name));
    if(at>=0 && at<previous)motifs.unshift(...motifs.splice(novel,1));
  }
  if(islands||dream) motifs.sort((a,b)=>Number(!!b.inverted)-Number(!!a.inverted));
  const subject=descriptions.get(motifs[0].name)??"";
  const title=creature.test(subject) && /蝴蝶|butterfl/i.test(subject)?
    (/机械|齿轮|发条|mechani|clockwork/i.test(subject)?pick("机械蝴蝶","Clockwork butterfly"):pick("蝶谷","Butterfly valley")):
    motifs[0].name;
  // The terrain can stay snow-covered even under a clear sky.
  const snowfield=/glacial valley|雪山|雪峰|雪原|雪地|冰川|积雪|银装素裹|白雪覆盖|雪覆盖|雪域|冰天雪地|\b(?:glaciers?|snowfields?|snow[- ]?(?:capped|covered|clad)|snowy (?:mountains?|hills?|peaks?|forest|ground|valley))\b/i.test(words)
    && !thaw && !/不要(?:有)?(?:积)?雪/i.test(words);
  const rugged=/山脉|冰川|山岭|高山|山谷|雪山|雪峰|群山|山脊|峡谷|山峰|山林|高原|丘陵|沙丘|戈壁|山地|陡崖|梯田|草甸|山坡|草原|原始森林|林海|mountain|alpine|glacier|canyon|valley|highlands|hills?|cliffs?|ridges?|dunes?|meadows?|prairie|foothill/i.test(words);
  const relief=rugged || arid;
  const dry=arid || /火星|月球|\bmars\b|martian|戈壁|红岩|丹霞|荒原|干旱|红砂岩|red rock|sandstone|badlands|arid/i.test(words);
  const gentle=/草原|草甸|丘陵|麦田|田野|沙丘|meadows?|prairie|hill|dune|pasture/i.test(words);
  const settled=urban || motifs.some(m=>m.family==="village") || /小镇|村|建筑|小屋|town|villag|cabin|瀑布|waterfall/i.test(words);
  const nature=/森林|树林|丛林|雨林|针叶林|松林|forest|woodland|pine woods/i.test(words);
  const shore=(coast || sea) && !islands && !cloudSea;
  const natural=(relief || farms || nature || shore || (herd.length>0 && gentle)) && !skyCity && (!settled || (relief && !urban && !/城镇|小镇|村|城市|village|town/i.test(words))) &&
    !islands && !cloudSea && !dream;
  // Parse environmental modifiers separately from subjects. Keep unknown
  // nouns and explicitly named objects at the launch site.
  const scenery=words.replace(/河边|河岸|小河|溪边|湖边|山林|林中|林间|旁边|穿过|飞到|飞向|向前|阳光|日出|日落|夕阳|一种|(?:云雾)?缭绕|云雾|雾气|尽头|穿行|河畔|海岸线|海岸|海边|沙滩|海面|海洋|大海|太平洋|大西洋|印度洋|湖畔|下雨|飘雪|火星|月球|沿着|一条|两侧|两旁|深处|远处|附近|山脚|山麓|蜿蜒|斜坡|陡壁|密布|薄雾|宁静|幽静|安静|温暖|茂盛|稻田|田园|农田|农场|松树|松树林|针叶林|雨林|丛林|飞越|我想|想去|走进|飞往|开阔|广阔|无边|无垠|没有积雪|没有雪|无雪|[从沿条风光照云雾]/g,"");
  const other=(herd.length?scenery.replace(/牧场|草地|牧草|[边旁有里和与的群在]/g,""):scenery).replace(/生成|世界|一片|一个|想要|我要|飞过|看一看|看看|阳光|日出|午后|灿烂|蓝天|白云|雪白|蓝色|春天|夏天|冬天|秋日|我要去|来|去|飞到|飞向|间|真实|蜿蜒|溪水|山间|树林|一座|高耸|巍峨|飞进|带我|探索|穿越|飞行|场景|清晨|朝阳|晚霞|日落|夕阳|黎明|黄昏|晨光|阳光|晴天|雨中|夏日|秋天|树林|森林|林海|松林|针叶|冷杉|云杉|白雪|雪原|冰雪|大雪|积雪|冰川|悬崖|峡谷|山脊|山峰|山谷|丘陵|山地|荒漠|沙漠|高原|戈壁|河流|溪流|草原|草甸|田野|麦田|红岩|砂岩|丹霞|绿色|原始|自然|连绵|起伏|覆盖|壮丽|茂密|陡峭|梦幻|雪|峰|山|沙丘|森林|冬季|[和在深的上中下与有天里大群、，。,\s]|[a-z-]+/gi,"");
  const extra=words.toLowerCase().match(/[a-z]+/g)?.some(w=>!/^(?:quiet|peaceful|tranquil|deep|vast|winding|along|into|misty|foggy|glacial|dense|summer|rainy|hazy|rainforest|woodland|coast|coastal|ocean|shore|beach|sea|farmland|cropland|wheat|rice|paddy|coniferous|evergreen|snowfield|snowy|mars|martian|no|without|a|the|in|of|through|from|over|with|at|to|and|by|green|blue|red|rock|sunset|sunrise|golden|hour|autumn|summer|winter|wild|rain|morning|snow|snowy|capped|covered|free|pine|alpine|while|beside|pastures?|grasslands?|mountains?|ranges?|jagged|peaks?|glaciers?|valleys?|hills?|rolling|dunes?|ridges?|meadows?|fields?|forests?|trees?|river|canyons?|desert|landscape|world|fly|create|generate)$/.test(w));
  const wild=natural && !settled && !other && !extra && !motifs.some(m=>m.asset || m.solid || m.island || m.rare);
  const landform=natural && (relief || wild)?(shore?.14:farms?.075:gentle?.36:arid?.48:
    nature && !/山|峡谷|valley|mountain/i.test(words)?.24:.98):0;
  const label=wild?(shore?coast?pick("海岸","Coast"):pick("远海","Open sea"):
    farms?pick("田野","Farmland"):herd.length && gentle?pick("牧场","Pasture"):dry?pick("赤岩荒野","Badlands"):snowfield?pick("冰川山谷","Glacial valley"):
    forest?pick("林海","Woodlands"):gentle?pick("起伏丘陵","Rolling hills"):pick("群山","Highlands")):title;
  // These are relative frequencies of *neighbourhoods*, not a list of
  // allowed objects. A fantasy district can have both orchards and streets.
  const oasis=dry && river && !/火星|月球|\b(?:mars|martian|moon|lunar)\b/i.test(words);
  const region=[treeless || dry || sea?0:forest?9:gentle || farms?1:3, dry?0:farms?2:3,farms?12:settled && !urban?3:0,
    urban?15:settled?7:0,dry?12:relief?2:0,snowfield?4:0,shore?5:river?1:0];
  const broadleaf=trees.length?trees.every(t=>!conifer(t)):
    (blossom||autumn||oasis||Math.abs(earth[0])<24||/阔叶|broadleaf/i.test(words))&&!/松林|针叶|conifers?|pines?\b/i.test(words);
  // Unspecified tropical foliage and decorative gardens keep their own
  // generator. Do not assign temperate species everywhere on Earth.
  const species:Tree[]=trees.length?trees:
    landform && Math.abs(earth[0])>=28 && !dry && !blossom?
      broadleaf?["beech","oak","birch"]:snowfield?["spruce","pine"]:["pine","spruce","birch"]:[];
  const data={habitat:true,region,
    ...(!treeless && species.length?{trees:species}:{}),
    ...(herd.length && !orbital && !cloudSea && !islands && !sea?{herd,roam:true as const}:{}),...(!orbital && !cloudSea && !/火星|月球|\b(?:mars|martian|moon|lunar)\b/i.test(words)?{earth,topology:true,ecotone:true}:{}),
    ...(wild && shore?{coast:coast?"shore" as const:"ocean" as const}:{}),
    ...(wild && farms?{crops:true}:{}),...(landform?{landform,wilderness:wild,dry}:{}),...(snowfield?{snowpack:.98}:{}),watershed:!sea && !cloudSea && /山|丘陵|峡谷|alpine|valley|mountain|foothill/i.test(words),title:label,sky:skyColor??(orbital?"#5146a7":bright?"#524e98":cool?"#80b6d8":quiet?"#809fb3":blend("#6eace6",second,.21)),
    horizon:orbital?"#ffabbd":quiet?"#ffcca3":blend("#fff5ed",palette,.23),ground,accent:palette,foliage,
    broadleaf,
    orbital,cloudSea,aurora:/极光|aurora/i.test(words),flock:/鲸群|鲸鱼.*游|鲸.*天|whales|flying whale/i.test(words),
    ink:ink?.82:.04,gloss:bright?.72:cool?.64:.2,haze:quiet?.59:.28,
    promenade:true,water:coast?.66:sea?.95:river?.39:landform && !herd.length && relief && !dry && !excludedRiver && earth[2]>.16?.32:0,
    cover:treeless||cloudSea?0:oasis?.32:dry?0:forest?.94:sea?0:urban?.18:field||gentle?.1:.46,
    slope:/陡|悬崖|峭壁|喀斯特|karst|steep|cliff/i.test(words)?1.45:
      /丘陵|缓坡|rolling|foothill/i.test(words)?.33:forest?.68:.88,
    relief:landform||(settled || field || nature || shore?.03:/山|峡谷|valley|mountain/i.test(words)?.91:cloudSea?0:field||urban||sea?.03:.36),motifs};
  // Sub-millimetre noise in procedural dimensions can push entire named
  // landmarks out of the saved recipe. Compact only newly authored scenes.
  if(!design(data)) for(const m of motifs) for(const p of m.parts){
    for(const i of [1,2,3,4,5,6] as const) p[i]=Math.round(p[i]*1000)/1000;
  }
  // Compress foliage positions before giving up a named grove. Keep all
  // structural dimensions (including windows and clock ticks) unchanged.
  if(!design(data))for(const m of motifs)if(m.family==="grove")for(const p of m.parts){
    for(const i of [1,2,3,4,5,6] as const)p[i]=Math.round(p[i]*100)/100;
  }
  // If the prompt combines many intricate features, keep the leading subjects
  // and stay below the same geometric budget enforced for device models.
  while(motifs.length>1 && !design(data)) motifs.pop();
  const scene=design(data)!;
  const subjects=scene.motifs.map(m=>(descriptions.get(m.name) ??
    (scene.motifs.length===1 || /光影雕塑|Light sculpture/.test(m.name)?words:m.name)).slice(0,240));
  return {design:scene,subjects};
}
// Topology edits create a fresh deterministic address and regenerate
// collision and render meshes together. Never resize a neural asset's bounds.
export function remodel(plan:Design,text:string){
  if(/[?？]/.test(text))return;
  let scene=plan,far=false;
  for(const words of text.split(/[,，。；;]|然后|(?:和|并|再)(?=增加|提高|拓宽|减少|缩小|降低|加高|加宽)|\band\s+(?=increase|decrease|add|remove|widen|lower|raise|fewer|more)/i)){
    if(/云海彼岸|(?:穿过|穿越)云(?:层|海)后|第二片|对岸|彼岸|另一边|far side|beyond the clouds|second district/i.test(words))far=true;
    else if(/起飞区|起点|出发地|launch area|first district/i.test(words))far=false;
    if(far){
      if(!scene.next)continue;
      const next=editLand(scene.next,words);
      if(next)scene={...scene,next};
    }else scene=editLand(scene,words)??scene;
  }
  return scene===plan?undefined:scene;
}

function editLand(plan:Design,text:string){
  const words=text.trim();
  if(!words || /[?？]|不要|不想|别|never|don't|\bnot\b/i.test(words))return;
  const scene=structuredClone(plan);
  const less=/降低|矮|平坦|平原|减少|稀疏|去掉|移除|缩小|变窄|lower|decrease|shorter|fewer|sparse|narrow|flat|remove/i.test(words);
  if(/山|地貌|地形|平原|mountain|hill|terrain|flat/i.test(words)) {
    scene.relief=less?.02:.94;scene.slope=less?.2:1.3;
    if(scene.landform)scene.landform=Math.max(.05,scene.relief);
  }
  if(/森林|树林|植被|树木|forest|trees|vegetation/i.test(words)){
    scene.cover=less?.06:.97;scene.habitat=true;
  }
  if(/水域|河流|小河|湖泊|溪流|river|lake|stream/i.test(words))scene.water=less?0:.46;
  if(/街道|大路|道路|马路|公路|road|avenue|street/i.test(words))
    scene.street=/去掉|移除|remove/i.test(words)?undefined:less?.28:1;
  if(/建筑|房屋|大楼|房子|高楼|城镇|city|buildings?|houses?/i.test(words)){
    const city=/高楼|大楼|城市|city|tower/i.test(words);
    const motif=scene.motifs.find(m=>!m.asset && (m.family==="village" || m.family==="city"));
    if(/移除|去掉|remove/i.test(words))return;
    const group:Motif=motif??{name:/[\u3400-\u9fff]/.test(words)?"街区":"Neighbourhood",parts:[]};
    group.family=city?"city":"village";
    const h=less?4:city?24:9;
    group.parts=[["box",0,0,0,9,8,h,scene.accent,0,"brick"],
      ["roof",0,0,h,9.6,8.6,1.4,"#814d35",0,"wood"]];
    if(scene.wilderness){
      delete scene.wilderness;
      scene.motifs=[group];
    }else if(!motif){
      if(scene.motifs.length>=8)return;
      scene.motifs.push(group);
    }
  }
  const result=design(scene);
  return result && JSON.stringify(result)!==JSON.stringify(plan)?result:undefined;
}

export type Art={season?:number;ink?:number;sky?:string;land?:string;foliage?:string;timber?:string;colors?:Record<number,string>;aurora?:boolean;reverse?:boolean;
  water?:number;glow?:boolean;flock?:boolean;origin?:[number,number,number,number]};

// Only appearance tools operate during flight. Topology, actors, the launch
// site and the flight plan do not change when a person asks for new lighting.
export function revise(words:string,plan:Design,prior:Art={},pose?:[number,number,number,number]):Art|undefined {
  if(/不要|别|取消|什么|吗|[?？]|don't|never|what|where/i.test(words)) return;
  const reset=/恢复原|还原|重置|reset|restore/i.test(words);
  const remove=reset||/去掉|停止|关掉|关闭|消失|移除|remove|turn off|stop|hide/i.test(words);
  if(reset && /世界|画风|场景|world|style|scene/i.test(words)) return {};
  const changes:Art={};
  if(/极光|aurora/i.test(words)) changes.aurora=!remove;
  if(/鲸群|一群鲸|天空.*鲸|鲸鱼群|鲸鱼.*游|whales/i.test(words)) {
    changes.flock=!remove;
    if(!remove && pose) changes.origin=pose;
  }
  if(/逆流|倒流|倒着下|逆雨|雨.*(?:往上|向上|倒着飞)|恢复.*雨|rising rain|reverse rain/i.test(words)) changes.reverse=!remove;
  if(/发光.*河|河.*发光|荧光河|河流|小河|溪流|\briver\b|\bstream\b/i.test(words)){
    changes.water=remove?0:Math.max(.31,plan.water);
    changes.glow=!remove && /发光|荧光|glow/i.test(words);
  }
  if(/水彩|漫画|手绘|动漫|paint|anime|ink/i.test(words)) changes.ink=remove?0:.94;
  else if(/写实|真实画风|realistic|natural style/i.test(words)) changes.ink=0;
  const c=tint(words.split(/改成|变成|涂成|换成|paint .*? | to /i).at(-1)!)[0];
  if(/天空|天色|sky\b/i.test(words) && (c || reset)) changes.sky=reset?plan.sky:c;
  if(c || reset){
    const i=plan.motifs.findIndex(m=>words.toLowerCase().includes(m.name.toLowerCase()));
    if(i>=0) {
      const colors={...prior.colors};
      if(reset) delete colors[i];else colors[i]=c;
      changes.colors=colors;
    }
  }
  if(Object.keys(changes).length) return {...prior,...changes};
}
