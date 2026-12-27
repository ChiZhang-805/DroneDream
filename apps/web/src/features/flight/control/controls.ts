// Only movement keys can be remapped. Mode, return and camera shortcuts stay reserved.
export const movement = "WASDQEZC";
export const available = "ABCDEFGIJKLMNOQSUWXYZ";
export const padKeys = [0,1,2,3,4,5,8,9,10,11,12,13,14,15];
export function bindPad(keys: number[], action: number, next: number) {
  if (!padKeys.includes(next) || !Number.isInteger(action) || action<0 || action>=keys.length) return keys;
  const result=keys.slice(), other=keys.indexOf(next);
  if (other>=0) result[other]=keys[action];
  result[action]=next;
  return result;
}
export const standard = () => ({
  keys: movement,
  dead: 0.14,
  gain: 1,
  curve: 1,
  buttons: [0,1,2,3,9],
  invert: false,
  swap: false,
  center: [0, 0, 0, 0],
});
export type Controls = ReturnType<typeof standard>;
const slot = "DroneDream.controls";

export function readControls(): Controls {
  const base = standard();
  try {
    const p = JSON.parse(localStorage.getItem(slot) ?? "null");
    if (typeof p?.keys !== "string" || p.keys.length !== movement.length ||
        new Set(p.keys).size !== movement.length || [...p.keys].some(k => !available.includes(k))) return base;
    if (!Number.isFinite(p.gain) || p.gain < .3 || p.gain > 2 ||
        !Number.isFinite(p.dead) || p.dead < .03 || p.dead > .4 ||
        !Array.isArray(p.center) || p.center.length !== 4 ||
        !p.center.every((n: number) => Number.isFinite(n) && Math.abs(n) <= .25)) return base;
    const buttons = Array.isArray(p.buttons) && p.buttons.length===base.buttons.length &&
      new Set(p.buttons).size===base.buttons.length && p.buttons.every((i:number)=>padKeys.includes(i))
      ? p.buttons : base.buttons;
    const curve = Number.isFinite(p.curve) && p.curve>=1 && p.curve<=3 ? p.curve : base.curve;
    return { buttons, curve, keys: p.keys, gain: p.gain, dead: p.dead, center: p.center,
      invert: p.invert === true, swap: p.swap === true };
  } catch {
    return base;
  }
}

export function saveControls(c: Controls) {
  try {
    localStorage.setItem(slot, JSON.stringify(c));
    return true;
  } catch {
    return false;
  }
}

export function bind(keys: string, at: number, next: string) {
  const out = [...keys], other = keys.indexOf(next);
  if (other >= 0) out[other] = keys[at];
  out[at] = next;
  return out.join("");
}

export function mapped(c: Controls, code: string) {
  if (!/^Key[A-Z]$/.test(code)) return "";
  const index = c.keys.indexOf(code[3]);
  return index < 0 ? "" : "Key" + movement[index];
}

export function stickValue(c: Controls, pad: Gamepad | undefined, axis: number) {
  const i = c.swap ? (axis + 2) % 4 : axis;
  if (!pad || !Number.isFinite(pad.axes[i])) return 0;
  const n = pad.axes[i] - c.center[i];
  const span = 1 - Math.sign(n) * c.center[i] - c.dead;
  const strength = Math.min(1, (Math.max(0, Math.abs(n) - c.dead) / span) ** c.curve * c.gain);
  return Math.sign(n) * strength * (c.invert && axis === 1 ? -1 : 1);
}
export function controller() {
  try {
    return navigator.getGamepads?.().find(g=>g?.mapping==="standard" && g.connected && g.axes.length>=4) ?? undefined;
  } catch {
    return undefined;
  }
}
// Body-relative right, forward, up and clockwise yaw in [-1,1].
// Radial dead zone keeps a centered stick still, including on touch devices.
export function deflection(x:number,y:number,radius:number) {
  const length=Math.hypot(x,y);
  if (!Number.isFinite(length+radius) || radius<=0 || length<=radius*.1) return [0,0];
  const magnitude=Math.min(1,(length/radius-.1)/.9);
  return [x/length*magnitude,-y/length*magnitude];
}
export function inputs(c:Controls, keys:Set<string>, pad?:Gamepad, mouse=[0,0]) {
  const key=(name:string)=>Number(keys.has("Key"+name));
  const axis=(i:number)=>stickValue(c,pad,i);
  return [
    key("D")-key("A")+axis(2)+mouse[0],
    key("W")-key("S")-axis(3)+mouse[1],
    key("E")-key("Q")-axis(1),
    key("C")-key("Z")+axis(0),
  ].map(x=>Number.isFinite(x) ? Math.max(-1,Math.min(1,x)) : 0);
}
export function pilotAxes([right,forward,up,yaw]:number[], heading?:number|null) {
  // Missing heading cannot be interpreted as north. Vertical and yaw axes
  // are independent of the horizontal world frame.
  const norm=Math.max(1,Math.hypot(right,forward));
  const bearing=Number.isFinite(heading) ? Number(heading)*Math.PI/180 : undefined;
  return [
    bearing===undefined ? 0 : (forward*Math.cos(bearing)-right*Math.sin(bearing))/norm,
    bearing===undefined ? 0 : (forward*Math.sin(bearing)+right*Math.cos(bearing))/norm,
    up ? -up*.5 : 0,yaw*18,
  ];
}
