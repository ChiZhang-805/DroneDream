import { survey, train, type course } from "./academy";
import { Clock, Pilot, type Command, type Config, type State, type World } from "./pilot";

type Receipt = {id:number; ok:boolean};
export type Frame = { reuseScans?:boolean; receipt?: Receipt; s: State; seconds: number; wall: number; gaps: number; stamp?: number; epoch?: number };
export type Init = { kind: "init"; world: World; config: Config; state?: State; epoch?: number; paused?: boolean };
type Trial = { kind:"survey"; world:World; config:Config; formation?:boolean } | { kind:"trial"; world: World; config: Config; tuning: number[]; goal: string; route?:ReturnType<typeof course> };
let pilot: Pilot | undefined;
let clock = new Clock();
let last = 0;
let inputTime = 0;
let epoch = 0;
let sentScans=-1;

function update(now: number, force = false, receipt?:Receipt) {
  if (!pilot) return;
  if (now - inputTime > 280) pilot.axes = [0, 0, 0, 0];
  const paused = pilot.s.paused || pilot.s.crash;
  clock.tick(now, pilot);
  if (force || (!paused && (now - last >= 16 || pilot.s.paused || pilot.s.crash))) {
    const stamp = performance.timeOrigin + now - clock.debt * 1000;
    // Scans are append-only between missions. Avoid sending thousands of
    // unchanged range samples on every 60 Hz pose update.
    const count=pilot.s.scans.length;
    const reuseScans=count>0 && sentScans===count;
    sentScans=count;
    postMessage({
      s: reuseScans?{...pilot.s,scans:[]}:pilot.s,
      reuseScans,
      seconds: clock.steps / 120,
      wall: clock.elapsed,
      gaps: clock.gaps,
      stamp,
      epoch,
      receipt,
    } satisfies Frame);
    last = now;
  }
}
self.onmessage = ({ data }: MessageEvent<Init | (Command & {ticket?:number}) | Trial>) => {
  const now = performance.now();
  if(data.kind==="survey"){
    if(!pilot) postMessage(survey(data.world,data.config,data.formation));
    return;
  }
  if (data.kind === "trial") {
    // A dedicated, short-lived worker only. Never block live pilot input.
    if (!pilot) postMessage(train(data.world,data.config,data.tuning,data.goal,data.route));
    return;
  }
  if (data.kind === "init") {
    clock = new Clock();
    sentScans=-1;
    epoch = data.epoch ?? 0;
    inputTime = last = now;
    pilot = new Pilot(data.world, data.config, data.state);
    pilot.s.paused = !!data.paused;
  } else if (pilot) {
    update(now);
    if (data.kind === "input") inputTime = now;
    const accepted = pilot.command(data);
    if (data.ticket !== undefined) {
      update(now,true,{id:data.ticket,ok:accepted===true});
      return;
    }
  }
  update(now, data.kind !== "input");
};
setInterval(() => update(performance.now()), 6);
