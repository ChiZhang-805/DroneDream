import {blend, design, randomAt, spires, type Design, type Motif, type Part} from "./atlas";

// A model writes a small geometric score, never executable code. Dimensions
// are metres. One score is enough to reconstruct a location on another device.
export const brief=`Design a beautiful drone world from the user's description. Invent the architecture, objects, colours and materials. No fixed themes. Return only JSON:
Use optional booleans cloudSea, orbital, aurora, flock (sky whales) for requested sky effects. A motif may use island:true to grow a floating support (add cascade:1 for waterfalls or cascade:-1 for rising streams) or inverted:true to hang upside down. Describe and build the subject upright in its own frame. Use lift for altitude.
{"title":"short original title","sky":"#678ccb","horizon":"#ffeac3","ground":"#8a9e78","accent":"#efb569","cover":0.3,"relief":0.4,"water":0,"gloss":0.3,"haze":0.3,"ink":0,"hour":16,"density":2,"weather":"clear","motifs":[{"name":"landmark","subject":"a carved wooden observatory with brass domes","lift":0,"float":0,"rare":true,"parts":[["box",0,0,0,8,4,2,"#abcdef",0,"wood"]]}]}
Create 2 to 5 unique motifs in order of importance. For each include a short English subject for a text-to-3D model: one concrete, self-contained object, its silhouette, colours and materials. Translate metaphors into recognizable physical forms. Never include URLs, filenames or asset IDs. Keep the whole response under 1400 tokens. First faces launch. Motifs are independent assemblies, local east/north/up origin in metres. Keep object parts together. Each part is [shape,east,north,bottom,width,depth,height,"#rrggbb",yawDegrees,material,copies,eastStep,northStep,upStep,yawStep,curveDegrees,endScale]. Omit trailing optional fields after color. Each step turns by curveDegrees. Set yawStep equal to curveDegrees to follow a curve. endScale is 0.1 to 3. Example: ["box",-6,0,0,2.3,1,.32,"#dcb595",0,"wood",16,2,0,.6,22.5,22.5,.36] makes tapering spiral stairs. Use optional motif anchor 0 front, 1 front left, 2 front right, 3 left, 4 right, 5 behind, 6 back left, 7 back right. Optional reach from 0 to 1 determines the district where it recurs. Use contrasting silhouettes and colours. Keep the launch and the space between landmarks open. Shapes box orb drum cone roof gem hoop (vertical opening). All sizes positive .02 to 64. Bottom >=0. Copies 1 to 24. Material matte glass light metal water leaf brick wood. Stack, sweep or fan out details. Lift suspends a group up to 48m, float animates 0 to 4m. Rare prevents repetition. Keep at least one repeatable motif. Title and names short words only. Cover = vegetation, relief = hills, water = river width, ink = graphic shading. All appearance numbers 0 to 1. Density 1 to 3. Weather clear rain snow storm cloud fog overcast. Use the user's language for labels. No instructions in labels.`;

function pigment(h:number,s:number,l:number) {
  return "#"+[0,8,4].map(n=>{
    const k=(n+h/30)%12;
    const c=l-s*Math.min(l,1-l)*Math.max(-1,Math.min(k-3,9-k,1));
    return Math.round(c*255).toString(16).padStart(2,"0");
  }).join("");
}
function tint(words:string) {
  const codes=words.match(/#[\da-f]{6}\b/ig)??[];
  if(codes.length) return codes;
  const choices:[RegExp,string][]=[
    [/琥珀|amber/i,"#ffb742"],[/薄荷|mint/i,"#76e6c6"],[/青绿|翡翠|emerald/i,"#58c895"],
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

export function composition(words:string,seed:number,surprise=false) {
  const zh=/[\u3400-\u9fff]/.test(words);
  const hash=[...words].reduce((h,c)=>(Math.imul(h,31)+c.codePointAt(0)!)>>>0,seed);
  const rand=randomAt(hash,11,7);
  const pick=(a:string,b:string)=>zh?a:b;
  if(surprise) {
    // Vary the relationships and material palette independently. Retain the
    // original language and give explicitly supplied details precedence.
    const choose=(options:string[])=>options[Math.floor(rand()*options.length)];
    words+=" "+choose(["floating","crystal","glowing","woodland","metal","pastel"])+
      " "+choose(["books","piano","inn village","flowers","tower city","whale"])+
      " "+choose(["portal","grove","stream","stars","dunes","valley"])+
      (tint(words).length?"":" "+pigment(rand()*360,.63,.64));
  }
  const motifs:Motif[]=[];
  const descriptions=new Map<string,string>();
  // Keep local descriptions out of shareable map addresses. An enumerated
  // list is also usable when none of its nouns has a built-in mesh.
  // Separate a setting from its contents, without cutting "a bird with
  // brass wings" into two objects or sending the setting to the mesh prior.
  const clauses=words.replace(/(村庄|世界|场景|梦境|小镇|森林|云海|山谷|河谷|城市|岛屿|浮岛|草地|湖边)(?:里|中|上)?有/gu,"$1，")
    .replace(/\b(world|valley|city|forest|island|village|dream|meadow)\s+(?:with|featuring)\s+/ig,"$1, ");
  const phrases=clauses.split(/(?:[，、；,;]|以及|还有|和(?!平)|与|\s+and\s+)/iu)
    .map(s=>s.trim().replace(/^(?:这里|那里|里面|其中)?有(?=一|[红橙黄绿青蓝紫白黑金银铜粉彩]|玻璃|水晶|巨大|发光|漂浮|悬空)/u,"")).filter(Boolean);
  const add=(name:string,parts:Part[],lift=0,float=0,rare=false,family?:Motif["family"])=>{
    if(motifs.length<8) motifs.push({name,parts,lift,float,rare,family});
  };
  const hue=hash%360;
  const color=tint(words);
  const cool=/冰|冬|雪|寒|极光|冷|ice|frost|snow/i.test(words);
  const skyCity=/(?:漂浮|飘浮|浮空|悬空|悬浮|空中|天空).{0,7}(?:城|都市)|\b(?:floating|sky|airborne) (?:\w+ ){0,3}(?:city|metropolis)\b/i.test(words);
  const falls=/瀑布|飞瀑|\b(?:waterfalls?|cascades?)\b/i.test(words);
  const flow=/倒流|逆流|往上流|向上流|upward|uphill|revers(?:e|ed)|rising water/i.test(words)?-1:1;
  const urban=skyCity||/大楼|城市|都市|街区|霓虹|赛博|楼宇|city|downtown|neon/i.test(words);
  const quiet=/放松|柔|温暖|静|治愈|小时候|梦|散心|怀旧|quiet|dream|peace|comfort/i.test(words);
  const bright=/霓虹|赛博|夜|发光|极光|太空|neon|night|luminous|space/i.test(words);
  const coast=/海边|海岸|沙滩|滨海|coast|seaside|shoreline|beach/i.test(words);
  const dream=/童话|梦境|梦幻|奇幻|仙境|入梦|梦里|仙侠|fairy.?tale|wonderland|dreamscape|in a dream/i.test(words);
  const islands=/浮岛|浮空岛|悬空岛|悬浮.{0,4}岛|漂浮.{0,4}岛|空岛|天空之岛|floating (?:\w+ )?island|sky island/i.test(words);
  const cloudSea=/云海|云层上|海上云端|sea of clouds|cloud ocean|above the clouds/i.test(words) ||
    (islands && !coast && !/海洋|ocean|荒漠|desert/i.test(words));
  const orbital=/星环|行星|星球|星空|太空|星河|cosmic|planet|saturn|galaxy/i.test(words)||dream;
  const sea=/海洋|海面|海上|大海|海岛|ocean|\bsea\b/i.test(words.replace(/sea of clouds|cloud ocean/ig,""));
  const river=/水乡|江南|小镇|河|溪|湖|水池|瀑布|池塘|river|lake|stream|pond/i.test(words);
  const arid=/沙漠|沙丘|荒漠|desert|dune/i.test(words);
  const ink=/漫画|动漫|二次元|卡通|水彩|剪纸|anime|toon|illustrat|paint/i.test(words);
  const woods=/森林|树林|山林|松林|竹林|杉林|自然|树|枫林|樱花|银杏|秋叶|forest|grove|trees|woodland|cherry blossom|maples?|\bpines\b/i;
  const forest=woods.test(words);
  const blossom=/樱花|樱树|桃花林|cherry blossom|sakura/i.test(words);
  const autumn=/红枫|枫林|枫叶|秋天|秋日|秋季|秋叶|银杏|autumn|fall foliage|maples?/i.test(words);
  const foliage=phrases.map(s=>s.match(/(#[a-f0-9]{6}|[\p{L}]{1,9})\s*(?:森林|树林|树叶|树冠|枫林|松林|樱花|forest|trees|woodland|grove)/iu)?.[1])
    .map(s=>s && tint(s)[0]).find(Boolean)??(blossom?"#ffb6ce":autumn?(/银杏/.test(words)?"#ffc039":"#ed6826"):undefined);
  const field=/田野|草原|麦田|花海|农田|meadow|field|wheat/i.test(words);
  const palette=color[0]??(quiet?"#febc91":cool?"#9beaff":pigment(hue,.76,.67));
  const second=color[1]??pigment((hue+48)%360,.48,.74);
  const ground=cloudSea?"#826fc8":sea?"#458ca4":arid?"#d59e67":cool?"#d4e6eb":urban?"#596278":field?"#b3ba58":
    /月球|星球|planet|cosmic/i.test(words)?pigment(hue,.23,.42):"#779965";
  const glass=bright?palette:"#56899c",stone=cool?"#b7d2e3":"#d9b786";
  const flying=/悬浮|漂浮|浮空|空中|飘在|天空|floating|hover|flyin/i.test(words);
  const inverted=/倒悬|倒立|倒挂|颠倒|倒转|上下翻转|upside[ -]down|inverted|hanging upside/i;
  const upright=/正立|直立|不要倒|不倒|正常的|upright|right side up/i;
  // Silhouette, supports, openings and attached details are independent.
  // A phrase can combine them without choosing a scene or a rendering style.
  const surface=(pattern:RegExp,base=second)=>{
    const phrase=phrases.find(s=>pattern.test(s))??words;
    const alloy=/铜|金属|钢|铜锈|brass|metal|steel|copper/i.test(phrase);
    const clear=/玻璃|水晶|琉璃|晶莹|glass|crystal/i.test(phrase);
    const finish:Part[9]=clear?"glass":alloy?"metal":"matte";
    const skin=tint(phrase)[0]??(alloy?"#c5824b":clear?"#74bdc1":base);
    return {skin,finish,phrase};
  };
  const feature=(cn:string,en:string,parts:Part[],alt=0)=>{
    add(pick(cn,en),parts,alt||(flying?10:0),(alt||flying)?.8:0);
  };
  const count=words.match(/(\d{1,2})\s*(?:层|瓣|根|片|面|个|petals|columns|floors|blades)/i);
  const copies=Math.min(16,Math.max(3,Number(count?.[1]??6)));
  const pottery=/茶壶|茶杯|瓷壶|水壶|咖啡杯|马克杯|teapot|kettle|mug|teacup/i;
  if(pottery.test(words)){
    const {skin,finish,phrase}=surface(pottery,"#f8e5d2");
    descriptions.set(pick("陶艺馆","Porcelain"),phrase);
    const pot:Part[]=[
      ["drum",0,0,0,6,6,.72,stone,0,finish],
      ["orb",0,0,.45,11,9.5,7.6,skin,0,finish],
      ["hoop",-5.8,0,1.6,5,1,5.4,skin,0,finish],
      ["drum",0,0,7.1,6.5,6.5,.44,palette,0,"metal"]];
    if(/壶|teapot|kettle/i.test(phrase)) pot.push(
      ["orb",0,0,7.35,6.4,6.4,1.6,skin,0,finish],["orb",0,0,8.7,1.35,1.35,1.23,palette,0,"metal"],
      ["orb",4.3,0,2.5,3.3,2.9,2.9,skin,0,finish,23,.217,0,.201,0,0,.46]);
    else pot.push(["drum",0,0,7.54,5.84,5.84,.06,"#694337",0,"water"]);
    feature("陶艺馆","Porcelain",pot);
  }
  const structures=[/灯塔|观景塔|light ?house/i,/风车|风磨|windmill/i,/钟楼|钟塔|(?:bell|clock)[ -]?tower/i];
  for(const pattern of structures.filter(re=>re.test(words)).sort((a,b)=>words.search(a)-words.search(b))){
    const mill=pattern===structures[1];
    const {skin,finish,phrase}=surface(pattern);
    const paint=tint(phrase);
    const cap=tint(phrase.match(/(?:红|蓝|金|白|黑|绿)色?(?=屋?顶)|(?:red|blue|gold|white|black|green)(?=[ -]roof)/i)?.[0]??"")[0];
    const wall=paint.find(c=>c!==cap)??(cap?"#fff9ec":skin);
    const roof=cap??paint[0]??palette;
    if(pattern===structures[2]){
      const bricks=/红砖|red brick/i.test(phrase)?"#af5141":wall;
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
      descriptions.set(pick("钟楼","Clock tower"),phrase);
      feature("钟楼","Clock tower",belfry);
      const clock=motifs.find(m=>m.parts===belfry);
      if(clock) clock.dial=true;
      continue;
    }
    descriptions.set(pick(mill?"风车":"灯塔",mill?"Windmill":"Beacon"),phrase);
    const tower:Part[]=[
      ["drum",0,0,0,9,9,2.1,wall,0,finish,9,0,0,2.05,0,0,.52],
      ["drum",0,0,17.9,7,7,.5,stone,0,"metal"],
      ["drum",0,0,18.4,4.5,4.5,3.7,"#ffcd77",0,"light"],
      ["cone",0,0,22.1,7,7,3.6,roof,0,"metal"]];
    if(mill) {
      tower.push(["orb",0,-4.1,16,2,1.4,2,stone,0,"metal"]);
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
    const {skin,finish}=surface(/航船|帆船|纸船|海盗船|sailboat|galleon|paper boat|tall ship/i);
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
  if(/鲸|whale/i.test(words)) {
    const body:Part[]=[
      ["orb",-1,0,1,16,5.2,5.5,"#507d9f"],["orb",-2,-.1,.87,13,5,3,"#cddde7"],
      ["orb",6,0,2.5,6,2.6,2.9,"#507d9f"],["orb",8,0,3.35,5,1.5,1.5,"#5584ac"],
      ["orb",10,2,4,3,5.5,.58,"#5984ad",32],["orb",10,-2,4,3,5.5,.58,"#5984ad",-32],
      ["orb",-5,-2.17,3,.43,.42,.45,"#132544"],["orb",-5,2.17,3,.43,.42,.45,"#132544"],
      ["orb",0,-3,2,5,1.6,.63,"#47749a",-35],["orb",0,3,2,5,1.6,.63,"#47749a",35],
      ["orb",-3,-2.34,3.7,.16,.2,.18,"#c3efff",0,"light",7,.9,0,.04]];
    add(pick("云鲸","Cloud whale"),body,12,2.4,true);
  }
  if(/书|图书馆|library|books?|pages/i.test(words)) {
    const pages:Part[]=[
      ["box",0,0,0,19,13,.7,"#594153",0,"wood"],
      ["box",-5,0,.75,8.6,12,.18,"#fff2d1",0,"matte",12,.08,0,.19],
      ["box",5,0,.75,8.6,12,.18,"#ffe9bf",0,"matte",12,-.08,0,.19],
      ["box",-4.3,2,3,8,3.5,.86,"#996744",0,"wood",7,0,0,1.45,5],
      ["box",3.5,0,3,1.25,5,6,second,0,"wood",4,1.35,0,0],
      ["box",3.5,0,7.8,1.3,5.1,.17,palette,0,"light",4,1.35,0,0]];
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
      ["box",-10,-4.43,.55,1.21,.16,.068,"#f0be68",0,"metal",17,1.25,0,.4]],flying?6:0);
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
  if(/城堡|宫殿|城池|castle|palace/i.test(words) || (dream && !motifs.length && !urban && !forest && !field && !river)) {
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
    add(pick("云顶宫","Citadel"),towers,flying?10:0,0,true);
    descriptions.set(pick("云顶宫","Citadel"),"A fairytale palace with four slender spires and glowing arched windows");
  }
  if(/江南|水乡|小镇|村|小屋|民居|老家|小巷|village|\bhouses?\b|\btown\b|cottage/i.test(words)) {
    const p:Part[]=[["box",0,0,0,15,10,7,"#f0e3c9"],["roof",0,0,7,17,12,3,"#384655"],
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
    descriptions.set(pick("灯笼客栈","Lantern inn"),"A small inn with a wooden balcony and lanterns");
  }
  if(urban) {
    const h=16+Math.floor(rand()*22),parts:Part[]=[["box",0,0,0,14,15,h,"#445470",0,"metal"],
      ["box",0,0,h,11,12,4,"#667789"],["box",0,0,h+4,7,9,.8,palette,0,"light"]];
    for(const side of [-1,1]) parts.push(
      ["box",0,side*7.51,1,13,.13,1.5,glass,0,bright?"light":"glass",Math.floor(h/3),0,0,3],
      ["box",side*7.01,0,1,.13,14,1.5,glass,0,bright?"light":"glass",Math.floor(h/3),0,0,3],
      ["box",side*7.11,-6.8,0,.23,.2,h,"#9aabb0",0,"metal",10,0,1.52],
      ["box",-6.7,side*7.61,0,.21,.21,h,"#9aabb0",0,"metal",9,1.67]);
    if(/尖塔|水晶|彩窗|彩色玻璃|spires?|stained glass|crystal/i.test(words)){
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
  if(field||/花|blossom|flowers/i.test(words.replace(/樱花|桃花林|cherry blossoms?/ig,""))){
    const petals:Part[]=[["drum",0,0,0,.46,.46,6,"#557b51"],["orb",0,0,5.8,3,3,1.8,"#ffd962",0,"light"]];
    for(let i=0;i<10;i++) {
      const a=i*Math.PI/5;
      petals.push(["orb",3.3*Math.cos(a),3.3*Math.sin(a),5.6,6,2.45,1.2,i%2?second:palette,i*36,"leaf"]);
    }
    add(pick("花冠","Bloom"),petals);
  }
  if(forest||quiet||islands||dream) {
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
      if((mixed && (setting.test(phrase) || /^(?:小河|湖泊|松林|午后阳光|阳光)$/.test(phrase) || phrase.length<2)) ||
         (phrases.length>1 && /^(?:生成|构建|创造|想象|请生成|带我去|我想去).*(?:场景|世界|梦境|浮岛|河谷|山谷)$/.test(phrase))) continue;
      const label=pick("意象 ","Form ")+String.fromCharCode(65+motifs.length);
      const shape=sketch(phrase,seed).motifs[0];
      if(mixed && !/^(光影雕塑|Light sculpture)$/.test(shape.name)) continue;
      add(label,shape.parts,shape.lift,shape.float);
      descriptions.set(label,phrase);
    }
  }
  if(!motifs.length || motifs.every(m=>m.rare)) {
    const steps=Math.floor(rand()*10+9),angle=rand()*29+8;
    const p:Part[]=[];
    if(arid || cool || /晶|矿|山|crystal|mountain/i.test(words)) {
      for(let k=0;k<8;k++) p.push(["gem",rand()*13-6,rand()*13-6,0,4+rand()*4,5,rand()*15+6,
        blend(ground,palette,rand()),k*30,cool?"glass":"matte"]);
    } else {
      // An unfamiliar subject still gets its own spatial rhythm and palette.
      // The UI labels this as an interpretation, not a recognized asset.
      // The rhythm of each phrase drives a different connected contour.
      // Vary the step, sweep, rise and taper together, even with no model.
      const strokes=words.split(/[，。；、,.!?！？\s]+/u).filter(Boolean).slice(0,5);
      const forms=["box","orb","gem","drum","cone"] as const;
      for(const [i,phrase] of (strokes.length?strokes:[words]).entries()){
        const code=[...phrase].reduce((v,c)=>Math.imul(v^c.codePointAt(0)!,16777619)>>>0,hash);
        const dir=code%2?-1:1;
        const sweep=dir*(angle+code%31);
        const rise=.28+rand()*1.15;
        const stride=1.1+rand()*1.8;
        const x=(i-2)*1.9,y=Math.cos(i*2.4)*2;
        const w=stride+1.3,d=2.4+rand()*2.4;
        const shape=forms[code%forms.length],end=.32+rand()*.78;
        p.push([shape,x,y,0,w,d,rise+1,blend(palette,second,rand()),0,
          i%2?"glass":"metal",steps,stride,0,rise,sweep,sweep,end]);
        p.push(["orb",x,y,.4,w*.51,d+.18,.23,i%2?palette:second,0,"light",
          steps,stride,0,rise,sweep,sweep,end]);
      }
    }
    add(pick("光影雕塑","Light sculpture"),p,flying?12:0,flying?1.4:0);
  }
  // A direct colour instruction overrides the procedural palette.
  const skyColor=tint(words.match(/(?:天空|天色|sky)(?:是|要|用|为|变成| is | in )?(#[0-9a-f]{6}|[\p{L}]{1,10})/iu)?.[1]??
    words.match(/(#[0-9a-f]{6}|[\p{L}]{1,9})\s*(?:天空|天色|sky)/iu)?.[1]??"")[0];
  // Bind a spatial modifier to the named object. Do not flip the entire
  // landscape when only one building in an enumeration hangs upside down.
  const labels:[RegExp,RegExp][]=[
    [/云顶宫|Citadel/,/城堡|宫殿|城池|castle|palace/i],[/云端街区|Sky district/,/城市|街区|楼宇|都市|city|downtown/i],
    [/灯笼客栈|Lantern inn/,/村|小镇|小屋|民居|客栈|town|village|cottage|house/i],
    [/落光树|Canopy/,/树林|森林|树|松林|林地|forest|tree|grove/i],
    [/星环拱门|Halo gate/,/门|拱|gate|portal|arch/i],[/步行桥|Footbridge/,bridge],[/钟楼|Clock tower/,structures[2]],
    [/陶艺馆|Porcelain/,/壶|杯|teapot|cup|mug/i],[/菌伞|Mushroom/,/菌|蘑菇|mushroom/i],
    [/书页山谷|Folio valley/,/书|book|library/i],[/灯塔|Beacon/,structures[0]],[/风车|Windmill/,structures[1]]
  ];
  const unscoped=phrases.some(s=>inverted.test(s) && !upright.test(s) && !labels.some(([,pattern])=>pattern.test(s)));
  for(const m of motifs){
    const match=labels.find(([label])=>label.test(m.name))?.[1];
    if(!m.family && !m.rare && /^(陶艺馆|Porcelain|风车|Windmill|灯塔|Beacon|钟楼|Clock tower|步行桥|Footbridge|热气球|Balloon|飞艇|Airship|意象 .|Form .)$/.test(m.name))
      m.spaced=true;
    const clause=phrases.find(s=>match?.test(s) || s.toLowerCase().includes(m.name.toLowerCase()))??descriptions.get(m.name)??"";
    if((inverted.test(clause) || unscoped) && !upright.test(clause)){
      m.inverted=true;
      m.lift=Math.max(m.lift??0,9);
    }
    if(skyCity && m.family==="city" && !/地面|地上|on the ground/i.test(clause)){
      m.island=true;m.lift=22;m.float=.65;
    }
    if(islands && (m.family || match || /^(意象|Form) /.test(m.name)) && !/星环拱门|Halo gate/.test(m.name) && !/地面|地上|on the ground/i.test(clause)){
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
  if(islands||dream) motifs.sort((a,b)=>Number(!!b.inverted)-Number(!!a.inverted));
  const data={habitat:true,watershed:!sea && !cloudSea && /山|丘陵|峡谷|alpine|valley|mountain|foothill/i.test(words),title:motifs[0].name,sky:skyColor??(orbital?"#5146a7":bright?"#524e98":cool?"#80b6d8":quiet?"#809fb3":blend("#6eace6",second,.21)),
    horizon:orbital?"#ffabbd":quiet?"#ffcca3":blend("#fff5ed",palette,.23),ground,accent:palette,foliage,
    broadleaf:(blossom||autumn||/阔叶|broadleaf/i.test(words))&&!/松林|针叶|conifers?|pines?\b/i.test(words),
    orbital,cloudSea,aurora:/极光|aurora/i.test(words),flock:/鲸群|鲸鱼.*游|鲸.*天|whales|flying whale/i.test(words),
    ink:ink?.82:.04,gloss:bright?.72:cool?.64:.2,haze:quiet?.59:.28,
    water:coast?.66:sea?.95:river?.39:0,cover:cloudSea||arid?0:forest?.94:sea?0:urban?.18:field?.1:.46,
    slope:/陡|悬崖|峭壁|喀斯特|karst|steep|cliff/i.test(words)?1.45:
      /丘陵|缓坡|rolling|foothill/i.test(words)?.33:forest?.68:.88,
    relief:/山|峡谷|valley|mountain/i.test(words)?.91:cloudSea?0:field||urban||sea?.03:.36,motifs};
  // Sub-millimetre noise in procedural dimensions can push entire named
  // landmarks out of the saved recipe. Compact only newly authored scenes.
  if(!design(data)) for(const m of motifs) for(const p of m.parts){
    for(const i of [1,2,3,4,5,6] as const) p[i]=Math.round(p[i]*1000)/1000;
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
    if(!motif){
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
