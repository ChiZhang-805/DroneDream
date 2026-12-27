import { Pilot, features, type Lesson, type Config, type World } from "./pilot";
import type { Sample } from "../library";
import { offset, dist, flat, height, angle, type Point } from "../world/space";


// Run two independent aircraft on a common physics clock in a disposable
// worker. Divide the survey by half-plane. Never count hidden/unsampled
// ground as covered and never issue control commands to the live session.
export function survey(world:World,c:Config,formation=false) {
  if(world.indoor) return;
  const base=world.home;
  const pads=[-1,1].map(sign=>{
    for(const d of [4,6,8,10,12,16]){
      const pad=offset(base,sign*Math.PI/2,d,0);
      if(height(world.field,pad.x,pad.y,1.5)<.2) return pad;
    }
  });
  const team:Pilot[]=[],routes:Point[][]=[[],[]],cells=new Set<string>();
  const tracks:Point[][]=[[],[]];
  for(let k=0;k<2;k++){
    const home=pads[k];
    if(!home)return;
    const sign=k?1:-1;
    const drone=new Pilot({...world,home},c);
    const legs=formation?[[0,12],[0,24],[0,36]]:[[5,18],[16,24],[21,5]];
    for(const [x,y] of legs){
      const q=offset(offset(home,0,y),sign*Math.PI/2,x);
      const z=formation?Math.max(10,...pads.map(p=>height(world.field,p!.x,p!.y+y,2)+3)):
        Math.max(9+k*5,height(world.field,q.x,q.y,2)+3);
      if(!Number.isFinite(z) || z>38 || z>(world.field.ceiling??110))continue;
      routes[k].push({...q,z});
    }
    if(routes[k].length<2 || !drone.command({kind:"go",home:true,stops:routes[k].map(q=>({...q,pass:true}))}))return;
    team.push(drone);
  }
  let separation=Infinity,formationError=0;
  const baseline=flat(team[0].s.p,team[1].s.p);
  const inspect=()=>{
    for(let k=0;k<2;k++){
      const s=team[k].s;
      tracks[k].push({...s.p});
      if(!s.armed || s.p.z<2 || s.dropoutUntil || s.t-s.scan>.14)continue;
      for(const [i,range] of s.range.entries()){
        for(let d=1;d<Math.min(18,range-.5);d++){
          const q=offset(s.fix?.p??s.p,s.yaw+(i-12)*.105,d);
          cells.add(Math.floor(q.x)+","+Math.floor(q.y));
        }
      }
    }
  };
  inspect();
  for(let step=1;step<=120*150;step++){
    for(const pilot of team)pilot.step();
    separation=Math.min(separation,dist(team[0].s.p,team[1].s.p));
    if(separation<3 || team.some(p=>p.s.crash))return;
    if(formation) {
      const a=team[0].s.p,b=team[1].s.p;
      formationError=Math.max(formationError,Math.hypot(b.x-a.x-baseline,b.y-a.y,b.z-a.z));
      if(formationError>2.5)return;
    }
    if(step%24===0) inspect();
    if(team.every(p=>!p.s.armed)){
      if(team.some(p=>p.s.result!=="complete"))return;
      inspect();
      return {tracks,seconds:step/120,separation,formationError:formation?formationError:undefined,cells:cells.size,
        distance:team.map(p=>p.s.length),charge:team.map(p=>p.s.energy)};
    }
  }
}

export function preference(prompt: string) {
  const text = prompt.trim().toLowerCase();
  if (!text) return "balanced";
  if (/不要|别|无需|不用|不想|not |never/.test(text)) return;
  if (/降落|落地|着陆|landing|descent/.test(text) && /慢|轻|稳|柔|缓|太快|slow|soft|gentle/.test(text)) return "landing";
  if (/转弯|转向|急转|turn/.test(text) && /急|慢|柔|缓|太快|生硬|sharp|smooth|slow/.test(text)) return "turn";
  if (/续航|省电|耗电|节能|economy|battery|energy/.test(text)) return "energy";
  if (/悬停|定点|hover/.test(text) && /晃|漂|不稳|稳住|drift|wobble/.test(text)) return "hover";
  if (/制动|刹车|brak/.test(text)) return "braking";
  if (/平稳|平滑|抖|颠|smooth|jerk/.test(text)) return "smooth";
  if (/更快|快一点|加速|faster|speed/.test(text)) return "speed";
}

// Use a bounded part of the actual flight. Never pass photos, task text or
// an entire save into a tuning job. Both candidates fly identical waypoints.
// For labelled examples the next observed position is the intended leg,
// not a destination inferred from a building name. Exclude control handovers,
// impacts, sensor gaps and obstacle interventions.
export function demonstrations(samples:Sample[]) {
  const rows:Lesson[]=[];
  const stride=Math.max(2,Math.ceil(samples.length/96));
  for (let i=0;i+10<samples.length;i+=stride) {
    const a=samples[i],b=samples[i+10];
    if (!a.armed || a.mode==="auto" || a.p.z<3 || b.t-a.t<.65 || b.t-a.t>1.45 ||
        flat(a.p,b.p)<1 || !b.armed) continue;
    const window=samples.slice(i,i+11);
    if (window.some((q,j)=>q.reason || q.mode!==a.mode || q.range.length!==25 ||
        q.phase==="landing" || q.phase==="crash" || !q.armed || Math.abs(q.v.z)>1.5 ||
        (j>0 && (q.t<=window[j-1].t || q.t-window[j-1].t>.25)))) continue;
    const row=features(a,b.p);
    row[4]=Math.hypot(window[4].v.x,window[4].v.y);
    if (row.every(Number.isFinite) && row[4]>=1 && row[4]<=14 && row[1]>0) rows.push(row);
  }
  return rows;
}

export function course(world: World, samples: Sample[]) {
  const points:Point[] = [];
  const first = samples[0];
  const start = first?.checkpoint;
  if (!start || start.flight > 1 || flat(start.origin,world.home)>1) return;
  let distance = 0, maxYaw = 0, braking = 0, drift = 0, holds = 0;
  for (let i=1;i<samples.length;i++) {
    const a=samples[i-1], b=samples[i];
    const delta=b.t-a.t;
    if (delta<=0 || delta>.35) continue;
    maxYaw=Math.max(maxYaw,Math.abs(angle(b.yaw-a.yaw))/delta);
    if (b.reason) braking+=delta;
    if (b.phase==="observe" && b.stops[0]) {
      drift+=dist(b.p,b.stops[0]);
      holds++;
    }
    if (points.length>=4 || b.phase==="return" || b.phase==="landing" || b.p.z<3) continue;
    const prev=points.at(-1) ?? world.home;
    const leg=flat(prev,b.p);
    if (leg<10 || distance+leg>65 || b.p.z>35 || height(world.field,b.p.x,b.p.y,1.1)>b.p.z-1.5) continue;
    distance+=leg;
    points.push({...b.p});
  }
  if (!points.length) return;
  return {points,examples:demonstrations(samples),t:first.t,yaw:start.yaw,weather:first.settings?.weather,wind:first.settings?.wind,
    hour:first.day,maxYaw,braking,drift:holds?drift/holds:undefined};
}
type Course = ReturnType<typeof course>;

export function trial(world: World, config: Config, params: number[],
  objective = "balanced", baseline = false, route?: Course, policy:Lesson[] = []) {
  const sim = new Pilot(world, baseline ? config : { ...config, style: "Custom", tuning: params, lessons: policy });
  if (route) {
    sim.s.t=route.t;
    sim.s.yaw=route.yaw;
  }
  const stops = route?.points.map(q=>({...q})) ?? [offset(world.home, 0, 15, 7), offset(world.home, 1.3, 13, 8)];
  if (!route) for (const q of stops) q.z = Math.max(q.z, height(world.field, q.x, q.y, 2) + 3);
  sim.command({ kind: "go", home: true, stops });
  let jerk = 0,
    prev = {...sim.s.a},
    braking = 0, since = 0, held = 0,
    drift = 0,
    yaw = 0,
    descent = 0;
  const path = [],
    lessons: Lesson[] = [];
  for (let i = 0; i < 120 * 100 && sim.s.armed; i++) {
    sim.step();
    yaw = Math.max(yaw, Math.abs(sim.s.rate));
    if (sim.s.phase === "landing") descent = Math.max(descent,-sim.s.v.z);
    if (sim.s.reason) {
      since += Math.hypot(sim.s.v.x,sim.s.v.y)/120;
      braking = Math.max(braking,since);
    } else since=0;
    if (i % 12 === 0) {
      jerk += dist(sim.s.a, prev);
      prev = { ...sim.s.a };
      path.push({ ...sim.s.p });
      const goal = sim.s.route[0];
      if (goal && Math.hypot(goal.x - sim.s.p.x, goal.y - sim.s.p.y) > 0.25) {
        const row = features(sim.s, goal);
        row[4] = Math.hypot(sim.s.v.x, sim.s.v.y);
        lessons.push(row);
      }
      if (sim.s.phase === "observe" && sim.s.stops[0]) {
        drift += dist(sim.s.p, sim.s.stops[0]);
        held++;
      }
    }
  }
  const s = sim.s,
    used = 100 - s.energy;
  drift /= Math.max(1,held);
  const penalty = objective === "hover" ? 200*drift : objective==="braking" ? 50*braking : objective === "landing" ? 30*descent :
    objective === "turn" ? 45*yaw : objective === "energy" ? 95*used :
    objective === "smooth" ? jerk*3 : objective === "speed" ? s.flight*3 : 0;
  const score = s.result === "complete" ? s.flight + jerk * .45 + drift * 2 + used * 5 + penalty : Infinity;
  return { params, score, seconds:s.flight, jerk, drift, used, yaw, descent,
    limit:config.descent, path, lessons, braking };
}
export function train(world: World, config: Config, tuning: number[], objective = "balanced", route?: Course) {
  const start = route ? {...config, hour:route.hour,cycle:false,
    weather:route.weather ?? config.weather,wind:route.wind ?? config.wind} : config;
  const baseline = trial(world,start,tuning,objective,true,route);
  const candidates = [baseline];
  const settings = objective === "landing" ? {...start,descent:Math.max(.5,start.descent*.55)} : start;
  const turn = objective === "turn" ? Math.max(.4,tuning[2]*.6) : tuning[2];
  for (const speed of [4,7,10])
    for (const accel of [1.6,2.8,4])
      candidates.push(trial(world,settings,[speed,accel,turn,tuning[3]],objective,false,route));
  const metric=(run:typeof baseline)=>{
    switch (objective) {
      case "turn":return run.yaw;
      case "hover":return run.drift;
      case "landing":return run.descent;
      case "energy":return run.used;
      case "smooth":return run.jerk;
      case "speed":return run.seconds;
      case "braking":return run.braking;
      default:return run.score;
    }
  };
  const eligible=(run:typeof baseline)=>Number.isFinite(run.score) &&
    (!Number.isFinite(baseline.score) || metric(run)<=metric(baseline)+1e-6);
  const winner=candidates.filter(eligible).sort((a,b)=>a.score-b.score)[0]??baseline;
  // Bound inference work and reserve room for human demonstrations.
  const manual=route?.examples??[];
  // Keep coverage of earlier flights when fitting a new style. The pilot
  // still applies the new policy only after a complete paired simulation.
  const memory=config.style==="Custom"?config.lessons.slice(0,32):[];
  const room=160-manual.length-memory.length;
  const step=Math.max(1,Math.ceil(winner.lessons.length/Math.max(1,room)));
  const policy=[...manual,...memory,...winner.lessons.filter((_,i)=>i%step===0)].slice(0,160);
  const trained=trial(world,{...settings,descent:winner.limit},winner.params,objective,false,route,policy);
  const useModel=policy.length>0 && eligible(trained) && trained.score<=winner.score &&
    (!Number.isFinite(baseline.score) || trained.score<baseline.score);
  const best=useModel ? {...trained,lessons:policy} : winner;
  return {baseline,best,route,objective,changed:best!==baseline,
    examples:useModel?manual.length:0,policy:useModel ? policy : []};
}
