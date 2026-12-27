import {
  flat,
  nearPlace,
  placeName,
  identifySite, isVisual, type VisualTarget,
  landmarks as visualTargets,
  siteNames,
  framing,
  occluded,
  surface,
  height,
  mix,
  offset,
  point,
  towards,
  vantage,
  visible,
  type Point,
  path,
  type Stop,
} from "../world/space";
import {nearby,span} from "../world/atlas";
import {device,offlineIntent,type Inference} from "../world/mind";
import type { Command, Config, State, World } from "./pilot";
import directions from "../models/directions.json";
import {network} from "../models/infer";

const phasesPerTrip=8;
const actionCount=9;
const vocabulary=new Map(directions.words.map((word,i)=>[word,i]));
export const language={
  pace:network(["指令与分段航速","Instruction pacing"],directions.layers,
    directions.words.length*4,phasesPerTrip*actionCount,()=>
      vocabulary.size===directions.words.length && directions.words[0]==="<pad>" &&
      directions.words[1]==="<unknown>" && directions.words.every(word=>typeof word==="string" && !!word.trim()))
};

// Distilled from eight action distributions. Only suggest a cruise cap after
// the mission parser has resolved the actual objects, exclusions and return.
export function phrasing(text:string){
  const lexicon:Record<string,string>={
    起飞:"take off",飞向:"fly towards",前往:"go to",飞到:"fly to",去:"go to",
    然后:"then",再:"then",接着:"then",最后:"then",沿着:"along",上方:"above",
    看看:"facing",观察:"facing",环绕:"around",绕:"around",穿过:"through",
    左转:"turn left",右转:"turn right",视点:"turn",角度:"turn",侧面:"side",
    返航:"go back",回来:"go back",返回:"go back",降落:"land",落地:"land",
    寻找:"go to",搜寻:"go to",识别:"facing",确认:"facing",视角:"turn",
    树林:"trees",湖:"water",河:"water",桥:"bridge",钟楼:"building",灯塔:"building",楼:"building",路:"road",
  };
  const normalized=text.toLowerCase().replace(new RegExp(Object.keys(lexicon).join("|"),"g"),
    word=>" "+lexicon[word]+" ");
  const tokens=normalized.match(/[a-z]+(?:'[a-z]+)?|[0-9]+|[\u4e00-\u9fff]|[.,!?]/g)?.slice(0,256);
  if(!tokens)return;
  const ids=tokens.map(word=>Math.max(1,vocabulary.get(word)??1));
  if(ids.filter(i=>i>1).length<Math.max(3,ids.length*.33))return;
  const input=Array<number>(directions.words.length*4).fill(0);
  for(const [i,id] of ids.entries()){
    const k=Math.floor(i*4/ids.length)*directions.words.length+id;
    input[k]=Math.min(2,input[k]+1);
  }
  const logits=language.pace.predict(input);
  return Array.from({length:phasesPerTrip},(_,i)=>{
    const phase=logits.slice(actionCount*i,actionCount*(i+1));
    const scores=phase.map(z=>Math.exp(z-Math.max(...phase)));
    // Lower forward probability indicates more turning or altitude changes.
    return .85+.15*scores[0]/scores.reduce((a,b)=>a+b);
  });
}
export type Job = {
  cmd?: Command;
  notice?: string;
  unrecognized?: boolean;
  remember?: boolean;
  photo?: boolean;
  video?: boolean;
  director?: boolean;
  speed?: number;
  sunset?: boolean;
};

export function quantities(raw: string) {
  return raw.replace(/[零一二两三四五六七八九十百点]+(?=\s*(?:米|度|秒|张|分钟|个|处|号))/gu, (word) => {
    const digit = (ch: string) => "零一二三四五六七八九".indexOf(ch === "两" ? "二" : ch);
    const [whole, fraction] = word.split("点");
    let total = 0, n = 0;
    for (const ch of whole) {
      if (ch === "十" || ch === "百") {
        total += (n || 1) * (ch === "十" ? 10 : 100);
        n = 0;
      } else n = n * 10 + digit(ch);
    }
    return String(total + n) + (fraction ? "." + Array.from(fraction, digit).join("") : "");
  });
}
// Only the user's noun is a visual query. Never fill it from the map,
// especially for a GPS-free search in a world that may not contain it.
function visualQuery(clause:string):VisualTarget|undefined {
  const match=clause.match(/(?:寻找|找找|找一找|搜寻|搜索|识别|辨认|认出|确认是不是|\b(?:find|seek|search for|identify|recognise|recognize|locate)\s+)([^,，。！!;；?\n]+)/i);
  if(!match)return;
  const noun=match[1].trim().replace(/^(?:一[只个座架艘辆尊栋]|(?:an?|the)\s+)/i,"")
    .split(/然后|换个|换一|再拍|拍照|返航|回来|并|之后|无图|\b(?:and (?:return|take|check)|then)\b/)[0].replace(/[.。]$/,"").trim();
  if(!noun || /还有|和|以及|或者|或是|不要|没有|取消|停止|车牌|^(?:它|这个|那个|目标|地标|意象\s*[a-z])$|\b(?:or|and|not|stop|cancel|landmark|it|this)\b/i.test(noun))return;
  const key="visual:"+noun;
  return isVisual(key)?key:undefined;
}

const negative = /不准|不要|(?<![特识])别|无需|不用|取消|停止|禁止|不再|不想|不能|不许|不必|暂不|先不|不(?:回|去|拍|降|升|返|飞|停|绕|转|识别)|\b(?:no|not|never|don't|stop|cancel|avoid|without)\b/i;
const returning = /回家|回去|回来|返回|返航|回起点|\b(?:return|home)\b/;
const repeatView = /换.{0,3}(视点|角度|位置)|重新观察|重观|another angle|recheck/;
const orbit = /环绕|绕|一圈|\borbit\b/;

export function challengeReason(w: World, s: State, c: Config, index: number) {
  const t = (zh: string, en: string) => c.zh ? zh : en;
  const required = new Map([[1, "Lake"], [2, "Clock tower"], [9, "Bridge"]]).get(index);
  if (required && !w.places.some((p) => p.en === required))
    return t("地图缺少该地标", "Landmark unavailable");
  if (index === 3 && w.places.length < 5) return t("需要 5 个地标", "Needs five landmarks");
  if (index === 4 && (s.day < 16 || s.day >= 19)) return t("切到黄昏", "Set dusk");
  if (index === 6 && c.weather !== "fog") return t("切到雾天", "Set fog");
  if (index === 12 && w.map !== "uutela-coastal-forest") return t("切到乌特拉", "Open Uutela");
  return "";
}

export function bookmarkIndex(text: string) {
  const match = quantities(text.trim()).match(/^(?:请)?(?:再)?(?:去|回到|飞到)(?:我)?(?:收藏|标记)(?:的)?第?(\d+)(?:个|处|号)(?:拍摄点|收藏点|地点|位置)?(?:拍照|看看)?[。！!]?$/);
  return match ? Number(match[1])-1 : undefined;
}

function landmarks(w: World, clauses: string[]) {
  const aliases=(p:World["places"][number]) => w.field.atlas ? siteNames(p.name) ?? [] : [];
  const names = w.places.flatMap(p => [...new Set([p.name, p.en, ...aliases(p)])].filter(Boolean)
    .map(x => ({ p, alias: x.toLowerCase() }))).sort((a,b) => b.alias.length - a.alias.length);
  const catalog: World["places"] = [];
  const instructions: string[] = [];
  for (const clause of clauses) {
    // Generated labels are untrusted. Even a landmark called "Home" cannot
    // turn a standalone flight control into a visit or a new launch.
    if(w.field.atlas && /^(?:请|现在|马上|立即|立刻|直接|自动|再|飞|please |go )*(?:起飞|返航|回家|回去|回来|返回|回起点|降落|落地|悬停|暂停|停下|取消任务|接管|手动|辅助|自主|return(?: home)?|home|land|hold(?: position)?|hover|take off|manual|auto|assist)(?:降落|落地|吧|了|驾驶|模式| now| to base)?[.!！]*$/i.test(clause)) continue;
    let start = 0;
    for (let i = 0; i < clause.length; i++) {
      const hit = names.find(({ alias }) => clause.startsWith(alias, i)
        && (!/^[a-z0-9]/.test(alias) || !/[a-z0-9]/.test(clause[i-1] ?? ""))
        && (!/[a-z0-9]$/.test(alias) || !/[a-z0-9]/.test(clause[i+alias.length] ?? "")));
      if (!hit) continue;
      if (catalog.length >= 12 || names.some(x => x.alias === hit.alias && x.p !== hit.p)) return;
      catalog.push(hit.p);
      i+=hit.alias.length-1;
      instructions.push(clause.slice(start,i+1));
      start = i+1;
    }
    if (!start && /^(?:请|帮我|带我)?(?:先|再)?(?:去|前往|飞往|飞到|visit |go to )/i.test(clause) && !/这里|那里|这栋|逛|漫游|探索|回去/.test(clause)) return;
    if (catalog.length) instructions[instructions.length - 1] += " " + clause.slice(start);
  }
  return {catalog,instructions};
}

export const fieldCommands={
  cross:/^(?:穿过云海|穿越云海|去云海彼岸|飞到彼岸|cross the clouds|cross the portal)[。!！.]?$/i,
  frame:/^(?:寻找最佳机位|最佳机位拍照|find best shot|frame this)[。!！.]?$/i,
  search:/^(?:搜寻未拍地标|巡检未拍地标|survey unphotographed landmarks)[。!！.]?$/i,
};
export function request(
  w: World,
  s: State,
  c: Config,
  text: string,
  challenge = -1,
  pin?: Point,
  visited: string[] = [],
): Job {
  const field = w.field,
    home = s.armed ? s.origin : s.p;
  const name = (a: World["places"][number]) => placeName(a,c.zh);
  const fail = (zh: string, en: string) => ({ notice: c.zh ? zh : en });
  const no = fail("没有满足净空和视线要求的观察点", "No clear viewpoint for this target");
  const stops: Stop[] = [];
  const go = (home = true): Job => ({ cmd: { kind: "go", stops, home, challenge } });
  const target = (id: string) => w.places.find((p) => p.en === id);
  function add(t: Point, r = 15, title = "", rotate = 0, review = false) {
    const start = stops.at(-1) ?? s.p;
    let q:Stop|undefined;
    const rear=rotate===Math.PI;
    for (const yaw of rear ? [rotate] : review ? [rotate,-rotate,1.2,-1.2,2.3,-2.3] : [rotate]) {
      const view=vantage(field,start,t,r,yaw);
      if (!view || (review && (stops.some(b=>flat(b,view)<=2) || flat(start,view)<=2))) continue;
      // A fallback on the original side does not satisfy a rear inspection.
      if (rear && Math.cos(towards(t,start)-towards(t,view))>-.5) continue;
      q=view;
      break;
    }
    if (!q) return false;
    stops.push({ ...q, shot: true, name: title, place:w.places.find(p=>p===t)?.en, review });
    return true;
  }
  function circle(t: Point, r: number, title: string) {
    const base = towards(t, stops.at(-1)??s.p);
    let top = Math.max(14, t.z + 6);
    for (let i = 0; i <= 16; i++) {
      const q = offset(t, base + (i * Math.PI) / 8, r);
      top = Math.max(top, height(field, q.x, q.y, 2) + 4);
      const shot = i % 4 === 0 && i < 16;
      stops.push({ ...q, look:t, shot, ring:true, pass:!shot, name:title, place:w.places.find(p=>p===t)?.en });
    }
    for (const stop of stops.slice(-17)) {
      stop.z = top;
      if (stop.shot) {
        stop.look=surface(field,stop,t,r);
        if (!stop.look) return false;
      }
    }
    return top <= 100;
  }
  const short = offset(home, 0, 10, 7);
  short.z = Math.max(short.z, height(field, short.x, short.y, 2) + 4);
  if (challenge >= 0) {
    const reason = challengeReason(w,s,c,challenge);
    if (reason) return { notice: reason };
    if (challenge === 0) stops.push({ ...home, z: 5 });
    if (challenge === 1 || challenge === 2 || challenge === 9) {
      const p = target(challenge === 1 ? "Lake" : challenge === 2 ? "Clock tower" : "Bridge");
      if (!p) return fail("本地图没有对应地标", "Landmark absent on this map");
      if (challenge === 1 ? !circle(p, p.distance, name(p)) : !add(p, p.distance, name(p))) return no;
      if (challenge === 9 && !add(p, p.distance, name(p), 1, true)) return no;
    }
    if (challenge === 3) {
      for (const p of w.places) if (stops.length < 5) add(p, p.distance, name(p));
      if (stops.length < 5) return no;
    }
    if (challenge === 4 && (s.day < 16 || s.day >= 19))
      return fail("请在 16–19 点起飞", "Launch between 16:00 and 19:00");
    if (challenge === 6 && c.weather !== "fog") return fail("请先选择雾天", "Select fog first");
    if (challenge === 4 || challenge === 5)
      stops.push({ ...home, z: challenge === 4 ? 34 : 74, look: point(home.x, home.y + 1), shot: true });
    if ([6, 7, 14, 15].includes(challenge))
      stops.push({ ...short, action: challenge === 15 ? "fault" : challenge === 14 ? "check" : undefined });
    if (challenge === 8) {
      const p = target("North A") ?? w.places[0];
      if (
        !p ||
        !add(p, p.distance, name(p)) ||
        !add(p, p.distance, name(p), 0.65, true) ||
        !add(p, p.distance, name(p), 0.65, true)
      )
        return no;
    }
    if (challenge === 10 || challenge === 12) {
      if (challenge === 12 && w.map !== "uutela-coastal-forest")
        return fail("请到 Uutela 训练区进行模拟田块巡视", "Use Uutela for the simulated field grid");
      for (let i = 0; i < 6; i++) {
        const b = point(home.x + [0, 15, 15, 0, 0, 15][i], home.y + Math.floor(i / 2) * 10);
        stops.push({
          ...b,
          z: Math.max(28, height(field, b.x, b.y, 2) + 8),
          look: { ...b, y: b.y + 0.1 },
          shot: true,
        });
      }
    }
    if (challenge===16) {
      // Flat training panels are rendered on confirmed open ground only.
      for (let i=0;i<16;i++) {
        const centre=offset(home,i*Math.PI/8,14,0);
        if (height(field,centre.x,centre.y,5)>.05) continue;
        for (const side of [-1,1]) {
          const panel=point(centre.x+side*2,centre.y,.04);
          stops.push({...panel,z:7,look:panel,action:"panel",shot:true});
        }
        break;
      }
    }
    if (challenge===17) {
      stops.push({...short,action:"interrupt"});
      stops.push({...home,z:7,action:"restore"});
    }
    if (challenge === 11 || challenge === 13) {
      const q = w.places.find((p) => height(field, p.x, p.y, 1) < 0.25 && flat(home, p) > 10);
      const b = q ?? w.actors.find((a) => a.kind === 0)?.to;
      if (!b || height(field, b.x, b.y, 1) > 0.25) return no;
      stops.push({
        ...b,
        z: challenge === 11 ? 4 : 12,
        look: point(b.x, b.y + 0.1, 0.4),
        shot: true,
        action: challenge === 11 ? "drop" : "beacon",
      });
    }
    return stops.length ? go() : no;
  }
  const inertial=/(?:无|不用|不使用|没有|关闭|禁用)\s*(?:gps|卫星定位|先验地图|地图)|(?:without|no)\s+(?:gps|(?:a )?(?:prior )?map)\b|gps[- ]free/i;
  const blind=inertial.test(text);
  const raw = quantities(text.replace(inertial,"无图").trim().toLowerCase().replaceAll("’", "'"))
    .replace(/^(?:后面|剩下|之前)的任务取消[，,]\s*(?=.+)/,"")
    .replace(/沿着湖边|绕湖边/g,"环绕求真湖")
    .replace(/^(?:请)?再?(低|高)一点$/, (_, word: string) => "飞"+word+"2米");
  const unclear = () => fail("请确认要执行的动作和目标，当前任务保持不变。", "Please clarify the action and target. The mission is unchanged.");
  if (!raw || raw.length > 1000) return unclear();
  // A compound return still means landing at launch. Resolve the complete
  // instruction before landmark matching or splitting the two actions.
  if(!blind && /^(?:(?:please )?(?:return(?: home| to base)?|go home)(?:,\s*|\s+)(?:(?:and|then|and then) )?land(?: now)?|(?:请|现在|立即|马上)?(?:返航|返回起点|回家|回到起点)[，,\s]*(?:然后|并|再)?(?:降落|落地))[.。！!]*$/.test(raw))
    return {cmd:{kind:"home"}};
  // Deliberate commands only. In particular, a portal reference in a
  // description or a cancellation is not authority to replace an active route.
  if (fieldCommands.cross.test(raw)) {
    if(!field.atlas?.design.next) return fail("当前世界没有彼岸","This world has no crossing");
    const far=s.p.y>=span*1.5;
    const destinations=w.places.filter(q=>far?q.y<span:q.y>=span*1.5);
    for(const p of destinations.sort((a,b)=>flat(a,s.p)-flat(b,s.p))){
      if(add(p,p.distance,name(p)))return go(false);
    }
    return no;
  }
  if(fieldCommands.frame.test(raw)){
    if(!pin)return fail("先点选主体","Select a subject first");
    const ranked=[];
    for(let i=0;i<12;i++){
      const q=vantage(field,s.p,pin,12,i*Math.PI/6);
      if(!q?.look || occluded(q,q.look,w.actors,s.actors))continue;
      const quality=framing(field,q,q.look,w.actors,s.actors);
      if(quality<55 || !path(field,s.p,q,s.speedLimit))continue;
      ranked.push({q,score:quality-.14*flat(q,s.p)-.25*Math.abs(q.z-pin.z-3)});
    }
    const best=ranked.sort((a,b)=>b.score-a.score)[0];
    if(!best)return no;
    stops.push({...best.q,shot:true});
    return go(false);
  }
  if(fieldCommands.search.test(raw)){
    const candidates=w.places.filter(p=>!visited.includes(p.en));
    while(candidates.length && stops.length<4){
      const from=stops.at(-1)??s.p;
      candidates.sort((a,b)=>flat(from,a)-flat(from,b));
      const site=candidates.shift()!;
      if(add(site,site.distance,name(site)) && !path(field,from,stops.at(-1)!,s.speedLimit))stops.pop();
    }
    return stops.length?go():fail("没有尚未拍摄且可达的地标","No reachable unphotographed sites");
  }
  if (w.map!=="haining" && /海宁|求真湖|启尔桥|\bhaining\b/.test(raw))
    return fail("当前地图不是海宁校区，请先切换地图。","Select the Haining campus map first.");
  if (/叫什么|什么楼|什么地方|这是什么|是哪|what (?:building|is)|which building/.test(raw)) {
    const selected = pin ?? s.lock ?? s.stops[0]?.look ?? s.done.at(-1)?.look;
    const place = selected && nearPlace(w.places,selected);
    return place ? fail("地图标注附近为"+place.name+"，尚未做视觉确认。","Nearby map label · "+placeName(place,false)+" (unconfirmed)")
      : fail("请点选建筑。无法根据当前地图确定名称。","Select a building. No unambiguous map label here.");
  }
  if (/^(?:回到|回去|刚才|上个|之前).*(?:视角|角度|机位|位置)|previous (?:view|angle)/.test(raw) && !negative.test(raw)) {
    const prior = [...s.done].reverse().find(q=>q.look && !q.pass && flat(q,s.p)>1);
    if (!prior) return fail("没有可返回的已观察机位","No previous viewpoint");
    const {x,y,z,look,name,place} = prior;
    const stop = {x,y,z,look,name,place,review:true,shot:/拍|photo/.test(raw)};
    if (s.armed) return {cmd:{kind:"detour",stop}};
    stops.push(stop);
    return go(false);
  }
  if (/^(?:取消|停止)(?:当前|剩余|后面|全部)?(?:任务|飞行)$|^cancel mission$/.test(raw))
    return { cmd: { kind: "cancel" } };
  // “换个角度再去乙” completes the observation at 甲. Keep the modifier
  // with that stop, including when the speaker omits punctuation.
  // Resolve visual searches before consulting the scene catalogue. A search
  // for a missing tower must produce exactly the same launch order.
  if(blind || /完全未知|未知环境|unknown environment/.test(raw)){
    const query=raw.replace(/\blighthouse\b/g,"beacon").replace(/\bclock[ -]?tower\b/g,"clock tower");
    const targets=visualTargets.filter(([zh,en])=>query.includes(zh) || query.includes(en.toLowerCase()));
    if(targets.length && /和|以及|或是|或者|\b(?:and|or) (?!return|check|take|land|come back)/.test(query))return unclear();
    if(!targets.length && /寻找|找找|找一找|搜寻|搜索|识别|辨认|\b(?:find|seek|search|identify|locate)\b/.test(query)){
      const target=visualQuery(query);
      if(!target || s.armed || negative.test(query) || /环绕|投放|绕圈|限速|orbit|drop|speed/.test(query) ||
         !field.atlas || w.indoor)return unclear();
      return {cmd:{kind:"scout",blind:true,seek:true,target,pacing:phrasing(query)}};
    }
    if(targets.length && /搜寻|寻找|找找|找一找|找出|找到|搜索|识别|探索|\b(?:find|seek|search|identify|locate|explore)\b/.test(query)){
      if(s.armed || targets.length!==1 || negative.test(query) || /环绕|投放|绕圈|限速|\d|orbit|drop|speed/.test(query))return unclear();
      if(!field.atlas || w.indoor)return fail("看图搜寻地标仅支持生成的室外世界","Visual search requires a generated outdoor world.");
      return {cmd:{kind:"scout",blind:true,seek:true,target:targets[0][1],pacing:phrasing(query)}};
    }
  }
  const clauses = raw.split(/[,，。！!;；\n]|(?:然后|接着|最后|改为|但是|而是)|(?<=角度|视点|位置|重观|观察|重拍)再(?=去|前往|飞到|飞向|飞往)|\b(?:then|instead|but)\b/).map(x => x.trim()).filter(Boolean);
  const withheld = clauses.filter(x => negative.test(x));
  const noShots = new Set<number>();
  let namedCount=0;
  for (const clause of clauses) {
    if (negative.test(clause)) {
      if (/拍|照|录|video|photo/.test(clause)) noShots.add(namedCount-1);
    } else namedCount += landmarks(w,[clause])?.catalog.length ?? 0;
  }
  const noHome = withheld.some(x => returning.test(x));
  const noPhoto = withheld.some(x => /拍|照|录|video|photo/.test(x));
  if (withheld.some(x => /不(?:要|用)?取消|别不|不要不/.test(x))) return unclear();
  const allowed = clauses.filter(x => !negative.test(x));
  const msg = allowed.join("，");
  if (!msg) {
    if (noHome && s.armed && (s.goHome || s.returning)) return { cmd: { kind: "cancelReturn" } };
    return unclear();
  }
  if (noHome && returning.test(msg)) return unclear();
  if (noShots.has(-1) && /拍照|拍摄|录像|take (?:a )?photo|record video/.test(msg)) return unclear();
  if (noHome && s.armed && /^(?:继续(?:飞行|飞|任务)?|resume|continue)$/.test(msg))
    return {cmd:{kind:"cancelReturn"}};
  if (/统计|数一数|识别车牌|count (?:people|cars)|follow (?:that|the) person/.test(msg)) return unclear();
  if (/(?:起飞|take off)/.test(msg) && /降落|落地|\bland\b/.test(msg) && !returning.test(msg)) return unclear();
  if ((msg.match(/[向往][左右前后]|左转|右转|上升|下降|turn (?:left|right)|\b(?:left|right|forward|backward)\b/g) ?? []).length > 1) return unclear();
  const homeward = !noHome && returning.test(msg.replace(/如果.*?(?:电量不足|没电).*?回来/g,""));
  const speed =
    msg.match(/(?:每秒\s*|(?:限速|速度)\D{0,6})(\d+(?:\.\d+)?)\s*米/) ??
    msg.match(/(\d+(?:\.\d+)?)\s*(?:米每秒|米\/秒|m\/s|mps|meters? per second)/);
  const limit = speed ? Number(speed[1]) : undefined;
  if (limit !== undefined && (limit < 1 || limit > 14))
    return fail("航速范围为每秒 1 至 14 米", "Choose a speed between 1 and 14 m/s");
  const slow = /慢|slow/.test(msg),
    fast = /快|faster/.test(msg);
  const again = repeatView.test(msg);
  const targets = landmarks(w,allowed);
  if (!targets) return unclear();
  const {catalog,instructions} = targets;
  if (catalog.length && withheld.some(x => catalog.some(p =>
    [p.en,p.name,...(field.atlas ? siteNames(p.name) ?? [] : [])]
      .some(name => name && x.includes(name.toLowerCase()))))) return unclear();
  if (catalog.length && !homeward && /降落|落地|\bland\b/.test(msg)) return unclear();
  const around = orbit.test(msg);
  const director = /宣传片|短片|自动运镜|cinematic|highlight reel/.test(msg);
  const exploring = director || /逛|漫游|探索|风景|游览|特色|roam|tour|explore/.test(msg);
  if(!catalog.length && !s.armed && !w.indoor && field.atlas && !withheld.length &&
     !around && !director && !exploring && !limit && !pin && !/投放|起飞|降落(?!$)|drop/.test(msg)){
    const query=visualQuery(msg);
    if(query){
      const label=query.slice(7);
      const target=visualTargets.find(([zh,en])=>label===zh || label===en.toLowerCase())?.[1] ?? query;
      return {cmd:{kind:"scout",blind:true,seek:true,target,pacing:phrasing(msg)}};
    }
  }
  if(blind && (catalog.length || !exploring || director))
    return fail("无 GPS 可探索返航，也可指定一个目标进行视觉搜寻。",
      "Without GPS, explore and return or name one subject to search for.");
  if (!catalog.length && exploring && !director && (blind || !w.places.length ||
      /自主探索|未知|陌生|这个地方|附近|找.*适合拍照|unknown|survey the area/.test(msg))) {
    if (s.armed || noPhoto || noHome || withheld.length || limit!==undefined)
      return fail("探索会拍照并返航，请在起飞前确认","Survey takes photos and returns. Start on the ground.");
    return {cmd:blind || /完全未知|未知环境|unknown environment/.test(msg)?
      {kind:"scout",blind:true}:{kind:"scout"}};
  }
  if (!catalog.length && !homeward) {
    const simple = msg.replace(/[。！!.，,\s]+$/, "");
    if (/^(?:切换?到?|改成|换成|进入)?(?:手动(?:驾驶|模式)?|我来(?:飞|接管)|manual|take over)$/.test(simple))
      return { cmd: { kind: "mode", mode: "manual" } };
    if (/^(?:切换?到?|改成|换成|进入)?(?:辅助(?:驾驶|模式)?|assist(?:ed)?)$/.test(simple))
      return { cmd: { kind: "mode", mode: "assist" } };
    if (
      /^(?:切换?到?|改成|换成|进入)?(?:自主(?:驾驶|模式|飞行)?|自动驾驶|交给你|继续(?:飞行|飞|任务|原任务|原来的任务)?|auto|resume(?: mission)?)$/.test(
        simple,
      )
    )
      return { cmd: { kind: "mode", mode: "auto" } };
  }
  if (!catalog.length && /保持(?:原地|位置|悬停)|停下|悬停|暂停|hold position|^hold$|hover/.test(msg))
    return { cmd: { kind: "hold" } };
  if (/起飞|take off/.test(msg) && !catalog.length && !homeward) return { cmd: { kind: "launch" } };
  if (/降落|\bland$/.test(msg) && !homeward && !catalog.length) return { cmd: { kind: "land" } };
  if (!catalog.length && /换到它背后|它的背面|到背面|背后看看|behind it/.test(msg)) {
    const prior = s.phase==="observe" ? s.stops[0] : [...s.done].reverse().find(q=>q.look && !q.pass) ?? s.stops[0];
    const selected=pin??s.lock;
    const landmark=selected ? nearPlace(w.places,selected) : w.places.find(q=>q.en===prior?.place);
    const subject=landmark ?? selected ?? prior?.look;
    if (!subject || !add(subject,landmark?.distance ?? 14,landmark?name(landmark):prior?.name,Math.PI,true)) return no;
    if (noPhoto) stops[0].shot = false;
    return s.armed && !homeward && !noHome ? {cmd:{kind:"detour",stop:stops[0]}} : go(homeward);
  }
  if (!catalog.length && pin && /这里|那里|这个|这栋|此处|背面|here|there|orbit|环绕|靠近/.test(msg)) {
    if (around ? !circle(pin, 16, "◎") : !add(pin, /靠近/.test(msg) ? 7 : 14, "◎", /背面/.test(msg) ? Math.PI : 0))
      return no;
    if (again && !add(pin, 15, "◎", 0.7, true)) return no;
    if (noPhoto) stops.forEach(q => { q.shot = false; });
    return go(homeward);
  }
  const roam = exploring && !catalog.length;
  if (roam) {
    const cost = (p: (typeof w.places)[number]) =>
      flat(s.p, p) +
      (visited.includes(p.en) ? (c.style === "Explorer" ? 500 : 180) : 0) +
      (visible(field, s.p, p) ? 0 : 25);
    const local=field.atlas && flat(s.p,w.home)>span ?
      nearby(field.atlas,s.p.x,s.p.y).map(site=>({...site,en:site.name})) : undefined;
    if(local && !local.length) return fail("附近还没找到合适的观景点","No nearby viewpoints found");
    catalog.push(...(local??[...w.places]).sort((a,b)=>cost(a)-cost(b)));
  }
  for (const [i,p] of catalog.entries()) {
    const clause = instructions[i] ?? msg;
    const before = stops.length;
    const circleHere = orbit.test(clause) || (director && !w.indoor && i === 1 && s.energy >= 45);
    const skipPhoto = noShots.has(-1) || noShots.has(i) || (noPhoto && !namedCount);
    const transit = /经过|途经|路过|pass by/.test(clause);
    const rear=/背后|背面|behind|rear side/.test(clause);
    if (circleHere ? !circle(p, p.distance, name(p)) : !add(p, p.distance, name(p),rear?Math.PI:0)) {
      if (roam && director && circleHere && !orbit.test(clause)) {
        stops.length=before;
        if(add(p,p.distance,name(p))) continue;
      }
      if (roam && !circleHere) continue;
      return no;
    }
    const count = Number(clause.match(/(\d+)\s*(?:张|photos?)/)?.[1] ?? 1);
    if (count > 6 || !count) return unclear();
    if (circleHere && /\d+\s*(?:张|photos?)/.test(clause)) {
      const ring = stops.slice(before);
      for (const [i,q] of ring.entries()) {
        q.shot=i<16 && Math.floor((i+1)*count/16)>Math.floor(i*count/16);
        if (q.shot) {
          q.look=surface(field,q,p,p.distance);
          if (!q.look) return no;
        }
      }
    }
    if (!circleHere) {
      for (let n=1; n < Math.max(repeatView.test(clause) ? 2 : 1,count); n++)
        if (!add(p, p.distance, name(p), (/侧面|侧拍|side view/.test(clause) ? Math.PI/2 : .7) * n, true)) return no;
    }
    for (const stop of stops.slice(before)) {
      if (stop.review && /侧面|侧拍|side view/.test(clause)) stop.side=true;
      if (skipPhoto || transit) stop.shot = false;
      if (/辨认|识别|认出|确认是不是|\b(?:identify|recognise|recognize)\b/i.test(clause)) {
        const query=visualQuery(clause);
        const label=query?.slice(7);
        const requested=visualTargets.find(([zh,en])=>label===zh || label===en.toLowerCase())?.[1];
        const site=field.atlas && !w.indoor && (requested ?? query ?? identifySite(p.name));
        if(!site || skipPhoto || transit)
          return fail("此目标暂不支持独立看图识别，可改为拍照查看","Cannot identify this target visually. Try a photo instead.");
        if(stop.shot)stop.identify=site;
      }
      stop.pass = transit || (circleHere && !stop.shot);
      const hold = clause.match(/(?:停留|悬停|wait)\s*(\d+(?:\.\d+)?)\s*(?:秒|s)/);
      if (hold && !circleHere) stop.dwell = Math.min(90,Number(hold[1]));
    }
    if (roam && i>= (s.energy < 25 ? 0 : 2) && stops.length) break;
  }
  if (stops.length) {
    const video = !noPhoto && (director || /视频|video/.test(msg));
    if(stops.length>1 && !slow && !fast && limit===undefined && !withheld.length){
      const phases=phrasing(msg);
      if(phases)stops.forEach((q,i)=>{q.pace=phases[Math.floor(phases.length*i/stops.length)];});
    }
    return {
      ...(s.armed && !noHome && !homeward && /临时|顺路|插入|再继续原任务|detour|on the way/.test(msg)
        ? { cmd: {kind:"insert" as const, stops} }
        : go(!noHome && (homeward || exploring || video))),
      director,
      video,
      sunset: /日落|夕阳|sunset/.test(msg),
      speed: limit ?? (slow ? 2 : fast ? 10 : undefined),
    };
  }
  if (roam) return no;
  if (again || /刚才|previous/.test(msg)) {
    const last = s.phase==="observe" ? s.stops[0] : [...s.done].reverse().find(q=>q.look && !q.pass) ?? s.stops[0];
    if (!last?.look) return no;
    const landmark=w.places.find(q=>q.en===last.place);
    if (!add(landmark??last.look, landmark?.distance??Math.max(8,flat(last,last.look)), last.name, again ? .75 : 0, again)) return no;
    if (noPhoto) stops.forEach(q => { q.shot = false; });
    if (s.armed && !homeward && !noHome) return {cmd:{kind:"insert",stops}};
    return go(!noHome && (homeward || s.goHome));
  }
  // Accept an explicit horizontal out-and-back without treating an unrelated
  // movement and a return as permission to start a new mission.
  const roundTrip=homeward && !withheld.length && (
    /^(?:请)?(?:先)?[向往][前后左右](?:飞行|飞|移动)?\s*\d+(?:\.\d+)?\s*米(?:后)?[，\s]*(?:再)?(?:回来|返航|回去|回家|返回|回起点)(?:降落|落地)?[.!！]?$/.test(msg) ||
    /^(?:please )?(?:fly |move )?(?:forward|backward|left|right)\s+\d+(?:\.\d+)?\s*(?:m|meters?|metres?)[，\s]+(?:and )?return(?: home)?[.!]?$/.test(msg)
  );
  if (homeward && !roundTrip) {
    if (!/^(?:请|现在|立即|马上|直接|自动|立刻|再|然后|飞|please |go )*(?:回家|回去|回来|返回|返航|回起点|return(?: home)?|home)(?:降落|落地|吧|了| now| to base)?[.！!]*$/.test(msg)) return unclear();
    return { cmd: { kind: "home" } };
  }
  const turn = msg.match(/(左转|右转|turn left|turn right)\s*(\d+(?:\.\d+)?)\s*(?:度|°|degrees?)/);
  if (turn) {
    const degrees = Number(turn[2]);
    if (!s.armed || degrees > 180 || !degrees) return unclear();
    return {cmd: {kind: "turn", degrees: degrees * (/左|left/.test(turn[1]) ? -1 : 1)}};
  }
  if (/飞高|升高|上升|下降|飞低|[向往][左右前后]|higher|lower|left|right|forward|backward/.test(msg)) {
    const side = /[向往][左右]|left|right/.test(msg);
    const forward = /[向往][前后]|forward|backward/.test(msg);
    const value = msg.match(/(-?\d+(?:\.\d+)?)\s*(?:米|m\b|meters?|metres?)/);
    const amount = value ? Number(value[1]) : side || forward ? 5 : 8;
    const maxDistance=field.atlas && (side || forward)?900:100;
    if (!(amount > 0 && amount <= maxDistance) || (side && forward) || speed) return unclear();
    const dz = /低|下降|lower/.test(msg) ? -amount : amount;
    const z = side || forward ? Math.max(3,s.p.z) : /到|至|\bto\b/.test(msg) ? amount : s.p.z + dz;
    if (z < 1 || z > 100) return no;
    const q = offset(s.p, s.yaw + (side ? Math.PI/2 : 0),
      side || forward ? (/[向往][左后]|left|backward/.test(msg) ? -amount : amount) : 0, z);
    if(field.atlas && (side || forward) && amount>100)
      q.z=Math.max(q.z,6,height(field,q.x,q.y,1.6)+3);
    if(q.z>100) return no;
    if (height(field, q.x, q.y, 1) > q.z - 1) return no;
    stops.push({ ...q, shot: /拍|photo/.test(msg) });
    if (!homeward && !noHome && s.armed && (s.stops.length || s.returning)) return { cmd: { kind: "detour", stop: stops[0] } };
    return go(!noHome && (homeward || s.goHome));
  }
  if (slow || fast || speed)
    return {
      cmd: { kind: "speed", value: limit ?? (slow ? 2 : 10) },
      remember: /以后|记住|always/.test(msg),
    };
  if (!noPhoto && /拍照|拍一张|拍1张|photo/.test(msg)) return { photo: true };
  return {unrecognized:true,...fail(
    "本地指令未识别。可输入地标名、带我逛逛、慢一点或返航。",
    "Try a landmark, tour, slow down or return home.",
  )};
}
export const actions = ["visit","orbit","review","pass","look"] as const;
export type Action = typeof actions[number];
export type Itinerary = {
  route?: Stop[];
  gear?: Pick<Config,"optic"|"mount"|"sensor">;
  steps: { place:string; action:Action; dwell?:number; count?:number; side?:boolean }[];
  kit?:string;
  tuning?:number[];
  lens?:{fov:number; pitch:number; zoom:number; pan:number};
  home:boolean;
  hour:number;
  view:number;
  weather:string;
  speed:number;
};

// Translate only representable commands. Never silently drop a stop or turn a
// "pass by" into a photo. The user still previews and confirms the draft.
export function draft(w:World,s:State,c:Config,words:string,base:Itinerary): Itinerary | undefined {
  const job=request(w,{...s,armed:false},c,words);
  if (job.cmd?.kind!=="go" || job.video || !job.cmd.stops.length || /背面|背后|behind|rear side/i.test(words) ||
      /全景|等待日落|panorama|wait for sunset/i.test(words)) return;
  const steps:Itinerary["steps"]=[];
  const stops=job.cmd.stops;
  for (let i=0;i<stops.length;) {
    const first=stops[i];
    if (!first.place || steps.length===10) return;
    const start=i++;
    if (first.ring) i+=16;
    else while (i<stops.length && stops[i].review && stops[i].place===first.place) i++;
    const group=stops.slice(start,i);
    const count=group.filter(x=>x.shot).length;
    if ((first.ring && !count) || (group.length>1 && !first.ring && !count)) return;
    const action=first.ring ? "orbit" : first.pass ? "pass" : !count ? "look" : count>1 ? "review":"visit";
    steps.push({place:first.place,action,dwell:first.dwell,count:count||undefined,side:group[1]?.side});
  }
  return {...base,route:undefined,steps,home:job.cmd.home,speed:job.speed??base.speed,hour:job.sunset?17.5:base.hour};
}
// A device model may propose an itinerary, never control the aircraft.
export async function planLocally(w:World,s:State,c:Config,words:string,base:Itinerary,signal:AbortSignal,local?:Inference) {
  const direct=draft(w,s,c,words,base);
  if(direct) return direct;
  if(!words.trim() || words.length>600 || !w.places.length || /取消|不要|别|不去|不拍|停下|降落|cancel|never|don.t|avoid|without|stop/i.test(words)) return;
  const options=w.places.slice(0,24).map((q,index)=>[index,q.en.slice(0,64),q.name.slice(0,64)]);
  const result=await device(words,
    'Propose a drone photo tour. Use only listed place indices. If a requested place is absent return {}. '+
    'Output JSON {"steps":[{"index":0,"action":"visit"}],"home":true}. Actions visit (photo), look, pass, review, orbit. '+
    'No more than 10 steps. Catalog '+JSON.stringify(options),signal,local);
  if(signal.aborted) return;
  if(!result) {
    const intent=offlineIntent(words);
    if(intent!=="tour") return;
    return draft(w,s,c,intent,base);
  }
  if(!Array.isArray(result.steps) || !result.steps.length || result.steps.length>10 || typeof result.home!=="boolean") return;
  const steps:Itinerary["steps"]=[];
  for(const item of result.steps) {
    if(!Number.isInteger(item?.index) || !options[item.index] || !actions.includes(item.action)) return;
    steps.push({place:w.places[item.index].en,action:item.action});
  }
  const suggestion={...base,route:undefined,steps,home:result.home};
  if(itinerary(w,s,c,suggestion).cmd?.kind==="go") return suggestion;
}

function between(value: number,lo:number,hi:number) {
  return Number.isFinite(value) && value>=lo && value<=hi;
}
export function readTrip(data: string, world: World): Itinerary | undefined {
  if (data.length > 65536 || world.map === "haining") return;
  try {
    const raw = JSON.parse(data);
    if (raw?.map !== world.map || raw?.format !== "DroneDream.tour" ||
        !Array.isArray(raw.steps) || (!raw.steps.length && !raw.route) || raw.steps.length > 10 ||
        typeof raw.home !== "boolean" || !Number.isInteger(raw.view) || raw.view < 0 || raw.view > 7 ||
        !Number.isFinite(raw.hour) || raw.hour < 0 || raw.hour >= 24 ||
        !Number.isFinite(raw.speed) || raw.speed < 1 || raw.speed > 14 ||
        !["clear","cloud","overcast","snow","fog","rain","storm"].includes(raw.weather)) return;
    const extras: Pick<Itinerary,"kit"|"lens"|"tuning"|"gear"|"route"> = {};
    if(raw.route!==undefined) {
      if(raw.steps.length || !Array.isArray(raw.route) || !raw.route.length || raw.route.length>128) return;
      extras.route=[];
      const valid=(q:Point)=>q && [q.x,q.y,q.z].every(Number.isFinite) && q.z>=0 &&
        q.z<=Math.min(105,world.field.ceiling??105) && Number.isFinite(height(world.field,q.x,q.y,0));
      for (const q of raw.route) {
        if(!valid(q) || q.z<.5 || height(world.field,q.x,q.y,.6)>q.z-.5 ||
          (q.look!==undefined && !valid(q.look)) ||
          (q.dwell!==undefined && !between(q.dwell,0,90)) ||
          (q.heading!==undefined && !between(q.heading,-Math.PI,Math.PI)) ||
          (q.shot!==undefined && typeof q.shot!=="boolean") ||
          (q.pass!==undefined && typeof q.pass!=="boolean") || (q.shot && q.pass)) return;
        const {x,y,z,pass,shot,dwell,heading}=q;
        extras.route.push({x,y,z,pass,shot,dwell,heading,look:q.look && point(q.look.x,q.look.y,q.look.z)});
      }
    }
    if(raw.gear!==undefined) {
      const {optic,mount,sensor}=raw.gear;
      if(!["standard","wide","tele"].includes(optic)||!["fixed","stabilized"].includes(mount)||
        !["kit","laser","depth"].includes(sensor)) return;
      extras.gear={optic,mount,sensor};
    }
    if (raw.kit!==undefined) {
      if (!["depth","lidar","gimbal"].includes(raw.kit)) return;
      extras.kit=raw.kit;
    }
    if (raw.tuning!==undefined) {
      if (!Array.isArray(raw.tuning) || raw.tuning.length!==4 ||
          !raw.tuning.every((v:number,i:number)=>between(v,[1,1,.4,.8][i],[14,5,2.4,2][i]))) return;
      extras.tuning=raw.tuning;
    }
    if (raw.lens!==undefined) {
      const {fov,pitch,zoom,pan}=raw.lens;
      if (!between(fov,30,90) || !between(pitch,-90,45) || !between(zoom,.65,4) || !between(pan,-180,180)) return;
      extras.lens={fov,pitch,zoom,pan};
    }
    const steps: Itinerary["steps"] = [];
    for (const step of raw.steps) {
      if (!actions.includes(step?.action) || !world.places.some(q => q.en === step.place)) return;
      const {place,action,dwell,count,side}=step;
      if (dwell!==undefined && (!between(dwell,0,90) || action==="orbit")) return;
      if (count!==undefined && (!Number.isInteger(count) || !between(count,1,6) ||
        action==="look" || action==="pass" || (action==="review" ? count<2 : action==="visit" && count!==1))) return;
      if (side!==undefined && typeof side!=="boolean") return;
      steps.push({place,action,dwell,count,side});
    }
    return {...extras,steps, home:raw.home, view:raw.view, hour:raw.hour, weather:raw.weather, speed:raw.speed};
  } catch {
    return;
  }
}

export function shareTrip(trip: Itinerary, world: World) {
  const raw = JSON.stringify({...trip, format:"DroneDream.tour", map:world.map});
  const safe = readTrip(raw,world);
  return safe && JSON.stringify({...safe, format:"DroneDream.tour", map:world.map});
}

export function itinerary(w: World, s: State, c: Config, trip: Itinerary): Job {
  const stops: Stop[] = [];
  const fail = { notice: c.zh ? "请调整航点或目标，未找到安全航线" : "Change the stops to find a clear route" };
  if (trip.kit && trip.kit!==c.kit) return {notice:(c.zh?"请先在机库选择 ":"Choose this aircraft first · ")+trip.kit};
  if(trip.route) {
    const checked=readTrip(JSON.stringify({...trip,format:"DroneDream.tour",map:w.map}),w);
    if(!checked?.route) return fail;
    stops.push(...checked.route);
  }
  if ((!trip.steps.length && !stops.length) || trip.steps.length > 10) return fail;
  const margin=trip.tuning?.[3] ?? (c.style==="Custom" ? c.tuning[3] : undefined);
  let start = s.p;
  for(const q of stops) {
    if(!path(w.field,start,q,trip.speed,4,margin)) return fail;
    start=q;
  }
  for (const { place,action,dwell,count,side } of trip.steps) {
    const target = w.places.find(q => q.en === place);
    if (!target) return fail;
    const name = placeName(target,c.zh);
    const clause = action === "orbit" ? "orbit "+place : action === "pass" ? "pass by "+place
      : action === "review" ? place+" recheck" : place;
    const job = request(w,{...s,p:start},c,clause+(count?" "+count+" photos":"")+(side?" side view":""));
    if (job.cmd?.kind !== "go") return fail;
    for (const stop of job.cmd.stops) {
      if (stop.name !== name || !path(w.field,start,stop,trip.speed,4,margin)) return fail;
      if (action==="look") stop.shot=false;
      if (dwell) stop.dwell=dwell;
      stops.push(stop);
      start = stop;
    }
  }
  if (trip.home && !path(w.field,start,{...(s.armed ? s.origin : s.p),z:4},trip.speed,4,margin)) return fail;
  return {cmd:{kind:"go",stops,home:trip.home,limit:trip.speed,tuning:trip.tuning},speed:trip.speed};
}

export function drawRoute(w: World, start: Point, points: Point[]): Stop[] {
  const stops: Stop[] = [];
  for (const p of points) {
    if (![p.x,p.y,p.z].every(Number.isFinite)) return [];
    if (stops.length && flat(stops.at(-1)!,p)<3) continue;
    const z = Math.max(7,p.z+3,height(w.field,p.x,p.y,2)+3);
    if (z>100 || !path(w.field,stops.at(-1) ?? start,{...p,z},5) || stops.length >= 32) return [];
    stops.push({...p,z});
  }
  return stops;
}

export function area(w: World, a: Point, b: Point): Stop[] {
  const points = [a, point(b.x, a.y), b, point(a.x, b.y)];
  const top = Math.max(15, ...points.map((p) => height(w.field, p.x, p.y, 2) + 6));
  return top > 100 ? [] : points.map((p) => ({ ...p, z: top, look: mix(p, mix(a, b, 0.5), 0.1), shot: true }));
}
