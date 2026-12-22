import type { PerspectiveCamera } from "three";
import { flat, clamp } from "../world/space";
import { equipment, type Config, type State, type World } from "../control/pilot";
import { vec } from "./environment";

export function sound() {
  const ctx = new AudioContext();
  const motor = ctx.createOscillator(),
    mix = ctx.createGain(),
    stereo = ctx.createStereoPanner();
  const delay = ctx.createDelay(),
    echo = ctx.createGain();
  delay.delayTime.value = 0.109;
  motor.type = "triangle";
  mix.gain.value = 0;
  motor.connect(mix).connect(stereo).connect(ctx.destination);
  mix.connect(delay).connect(echo).connect(ctx.destination);
  motor.start();
  const buffer = ctx.createBuffer(1, ctx.sampleRate * 3, ctx.sampleRate);
  const samples = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
  const air = ctx.createBufferSource(),
    wind = ctx.createBiquadFilter(),
    room = ctx.createGain();
  air.buffer = buffer;
  air.loop = true;
  room.gain.value = 0;
  air.connect(wind).connect(room).connect(ctx.destination);
  air.start();
  let airborne=false;
  let previous = 0,
    stamp = 0,
    bird = 0;
  return {
    close() {
      void ctx.close();
    },
    update(s: State, c: Config, eye: PerspectiveCamera, w: World) {
      const now = ctx.currentTime,
        rel = vec(s.p).sub(eye.position),
        d = rel.length();
      const approach = clamp((previous - d) / Math.max(0.01, now - stamp), -25, 25);
      previous = d;
      stamp = now;
      const wet = c.weather === "rain" || c.weather === "storm";
      const lake = w.places.find((p) => p.en === "Lake");
      const shore = lake && flat(s.p, lake) < 65;
      wind.frequency.setTargetAtTime(wet ? 4300 : shore ? 1100 : 430, now, 0.18);
      room.gain.setTargetAtTime(
        s.paused
          ? 0
          : c.ambience * (0.022 + c.wind * 0.005 + (wet ? 0.025 : 0) + (shore ? 0.023 * (1 + 0.4 * Math.sin(s.t)) : 0)),
        now,
        0.1,
      );
      if (airborne && !s.armed && s.result==="complete" && c.ambience>0) {
        for (const [i,hz] of [523.25,659.25].entries()) {
          const tone=ctx.createOscillator(), gain=ctx.createGain();
          const start=now+i*.095;
          tone.frequency.value=hz;
          tone.connect(gain).connect(ctx.destination);
          gain.gain.setValueAtTime(0,start);
          gain.gain.linearRampToValueAtTime(.04*c.ambience,start+.02);
          gain.gain.exponentialRampToValueAtTime(.0001,start+.32);
          tone.start(start);
          tone.stop(start+.35);
        }
      }
      airborne=s.armed;
      const load=Math.sqrt((equipment(c).mass+s.load)/2.125)/Math.max(.6,c.blades);
      motor.frequency.setTargetAtTime(
        ((104 * load + s.speed * 4 + Math.hypot(s.a.x, s.a.y) * 5 + Math.max(0, s.a.z) * 3) * 343) / (343 - approach),
        now,
        0.045,
      );
      mix.gain.setTargetAtTime(s.armed && !s.paused ? c.motorVolume * 0.092 / (1 + d * 0.16) : 0, now, 0.04);
      stereo.pan.setTargetAtTime(
        clamp(rel.normalize().applyQuaternion(eye.quaternion.clone().invert()).x, -1, 1),
        now,
        0.06,
      );
      echo.gain.setTargetAtTime(s.range.some((k) => k < 10) ? 0.24 : 0.015, now, 0.12);
      if (!s.paused && s.light > 0.48 && now > bird && !wet) {
        bird = now + 5 + Math.random() * 13;
        const tone = ctx.createOscillator(),
          g = ctx.createGain();
        tone.connect(g).connect(ctx.destination);
        tone.frequency.setValueAtTime(1750, now);
        tone.frequency.linearRampToValueAtTime(2350, now + 0.15);
        g.gain.setValueAtTime(0, now);
        g.gain.linearRampToValueAtTime(0.01 * c.ambience, now + 0.04);
        g.gain.linearRampToValueAtTime(0, now + 0.18);
        tone.start();
        tone.stop(now + 0.2);
      }
    },
  };
}
type Speech = {
  lang: string;
  processLocally: boolean;
  start(): void;
  abort(): void;
  onresult: (e: { results: { transcript: string }[][] }) => void;
  onerror: () => void;
};
type SpeechWindow = { SpeechRecognition?: new () => Speech; webkitSpeechRecognition?: new () => Speech };
export function listen(zh: boolean, done: (s: string) => void, fail: () => void) {
  const api = window as SpeechWindow;
  const Recognize = api.SpeechRecognition ?? api.webkitSpeechRecognition;
  if (!Recognize) {
    fail();
    return;
  }
  const recognition = new Recognize();
  if (!("processLocally" in recognition)) {
    fail();
    return;
  }
  recognition.processLocally = true;
  recognition.lang = zh ? "zh-CN" : "en-US";
  recognition.onresult = (e) => done(e.results[0][0].transcript);
  recognition.onerror = fail;
  try {
    recognition.start();
    return recognition;
  } catch {
    fail();
  }
}
