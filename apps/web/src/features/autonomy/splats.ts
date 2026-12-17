import * as T from "three";

export type Station = "belfry" | "qier" | "shore";
type Camera = { enu: number[]; rotation: number[] };
type Shot = {
  width: number; height: number; K: number[][]; count: number; sha256: string;
  offset: number[]; rotation: number[]; scale: number; cameras: Camera[]; checkRms: number;
};

export function stationFraction(start: T.Vector3, position: T.Vector3, baseline: T.Vector3, pan: number) {
  const distance = baseline.lengthSq();
  return T.MathUtils.clamp(0.5 + pan + (distance > 0
    ? position.clone().sub(start).dot(baseline) / distance : 0), 0.08, 0.92);
}

// gsplat PLY stores log radii, wxyz, opacity logits and channel-major SH.
export function unpack(bytes: ArrayBuffer, count: number) {
  const header = new TextDecoder().decode(new Uint8Array(bytes, 0, Math.min(bytes.byteLength, 4096)));
  const end = header.indexOf("end_header\n");
  const fields = ["x", "y", "z", ...["dc", "rest"].flatMap((key, i) =>
    Array.from({ length: i ? 45 : 3 }, (_, j) => "f_" + key + "_" + j)),
    "opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"];
  const offset = end + 11;
  if (end < 0 || !Number.isInteger(count) || count < 1 || count > 300000 ||
    header.slice(0, end) !== "ply\nformat binary_little_endian 1.0\nelement vertex " + count + "\n"
      + fields.map(f => "property float " + f + "\n").join("") ||
    bytes.byteLength !== offset + 236 * count) throw new Error("Unsupported Gaussian payload");
  const raw = new Float32Array(bytes.slice(offset));
  const data = new Float32Array(2048 * 4 * Math.ceil(count / 128));
  const q = new T.Quaternion(), m = new T.Matrix4(), radius = new T.Vector3();
  for (let i = 0; i < count; i++) {
    const p = 59 * i, d = 64 * i;
    data[d] = raw[p]; data[d + 1] = raw[p + 1]; data[d + 2] = raw[p + 2];
    data[d + 3] = 1 / (1 + Math.exp(-raw[p + 51]));
    q.set(raw[p + 56], raw[p + 57], raw[p + 58], raw[p + 55]);
    if (q.lengthSq() < 1e-16 || !Number.isFinite(raw[p + 51])) throw new Error("Invalid Gaussian pose");
    q.normalize();
    radius.set(Math.exp(raw[p + 52]), Math.exp(raw[p + 53]), Math.exp(raw[p + 54]));
    const a = m.makeRotationFromQuaternion(q).scale(radius).elements;
    for (let j = 0; j < 3; j++) for (let k = 0; k < 3; k++)
      data[d + 4 + j * 4 + k] = a[j * 4 + k];
    for (let c = 0; c < 3; c++) {
      data[d + 16 + c * 16] = raw[p + 3 + c];
      for (let k = 0; k < 15; k++) data[d + 17 + c * 16 + k] = raw[p + 6 + c * 15 + k];
    }
  }
  if (!data.every(Number.isFinite)) throw new Error("Invalid Gaussian attributes");
  return data;
}

const vertexShader = `
uniform highp sampler2D atlas;
uniform vec2 screenPx;
uniform vec3 localEye;
attribute float pointId;
varying vec2 delta;
varying vec4 tint;
vec4 readAt(int n) {
  int i = int(pointId)*16 + n;
  return texelFetch(atlas, ivec2(i%2048,i/2048),0);
}
vec3 radiance(vec3 dir) {
  float x=dir.x,y=dir.y,z=dir.z;
  vec4 a=vec4(0.28209479, -0.48860251*y, 0.48860251*z, -0.48860251*x);
  vec4 b=vec4(1.09254843*x*y,-1.09254843*y*z,0.31539157*(3.*z*z-1.),-1.09254843*x*z);
  vec4 c=vec4(0.54627422*(x*x-y*y),-0.59004359*y*(3.*x*x-y*y),
    2.89061144*x*y*z,-0.4570458*y*(5.*z*z-1.));
  vec4 d=vec4(0.37317633*z*(5.*z*z-3.),-0.4570458*x*(5.*z*z-1.),
    1.44530572*z*(x*x-y*y),-0.59004359*x*(x*x-3.*y*y));
  vec3 value=vec3(.5);
  for(int k=0;k<3;k++) {
    int j=4+4*k;
    value[k]+=dot(a,readAt(j))+dot(b,readAt(j+1))+dot(c,readAt(j+2))+dot(d,readAt(j+3));
  }
  return max(value,vec3(0.));
}
void main() {
  vec4 centre=readAt(0);
  vec4 eye=modelViewMatrix*vec4(centre.xyz,1.);
  gl_Position=vec4(2.,2.,2.,1.);
  if(eye.z>=-.01 || centre.w<.0039) return;
  vec4 clip=projectionMatrix*eye;
  mat3 axes=mat3(modelViewMatrix)*mat3(readAt(1).xyz,readAt(2).xyz,readAt(3).xyz);
  vec2 factor=vec2(projectionMatrix[0][0],projectionMatrix[1][1])*.5*screenPx/(-eye.z);
  vec3 u=vec3(1.,0.,-eye.x/eye.z)*axes*factor.x;
  vec3 v=vec3(0.,1.,-eye.y/eye.z)*axes*factor.y;
  float xx=dot(u,u),xy=dot(u,v),yy=dot(v,v);
  float det=max(0.,xx*yy-xy*xy);
  float alpha=centre.w*sqrt(det/(det+.3*(xx+yy)+.09));
  if(alpha<.0039) return;
  // Cholesky of the projected, antialiased 2D covariance.
  float l=sqrt(xx+.3), h=xy/l;
  mat2 footprint=mat2(l,h,0.,sqrt(max(.00001,yy+.3-h*h)));
  delta=position.xy*min(3.32,sqrt(2.*log(255.*alpha)));
  clip.xy+=2.*(footprint*delta)*clip.w/screenPx;
  tint=vec4(radiance(normalize(centre.xyz-localEye)),alpha);
  gl_Position=clip;
}`;

const fragmentShader = `
varying vec2 delta;
varying vec4 tint;
void main() {
  float opacity=min(.999,tint.a*exp(-.5*dot(delta,delta)));
  if(opacity<1./255.) discard;
  gl_FragColor=vec4(tint.rgb,opacity);
}`;

// Stable counting sort back-to-front. Translation alone cannot change depth order.
function sorter(data: Float32Array, ids: T.InstancedBufferAttribute) {
  const bins = new Uint32Array(65536), keys = new Uint16Array(ids.count);
  const previous = new T.Vector3(), z = new T.Vector3();
  return (matrix: T.Matrix4) => {
    const e = matrix.elements;
    z.set(e[2], e[6], e[10]).normalize();
    if (z.distanceToSquared(previous) < 1e-7) return;
    previous.copy(z);
    bins.fill(0);
    for (let i = 0; i < ids.count; i++) {
      const p = i * 64;
      const depth = z.x * data[p] + z.y * data[p+1] + z.z * data[p+2];
      // Some photo sets lie well beyond 32 local units. A fixed linear clamp
      // collapses the entire far shore into one bin, inverting occlusions.
      const k = Math.max(0, Math.min(65535, Math.floor(32768 + Math.asinh(depth) * 3000)));
      bins[k]++; keys[i] = k;
    }
    let n = 0;
    for (let k = 0; k < bins.length; k++) { const size = bins[k]; bins[k] = n; n += size; }
    for (let i = 0; i < keys.length; i++) ids.array[bins[keys[i]]++] = i;
    ids.needsUpdate = true;
  };
}

async function resource(path: string, signal: AbortSignal) {
  const response = await fetch("/__campus/" + path, { signal, cache: "no-store" });
  if (!response.ok) throw new Error("Local photo scene unavailable");
  return response;
}

const vector = (a: number[], n: number) => Array.isArray(a) && a.length === n && a.every(Number.isFinite);
const rotation = (q: number[]) => vector(q, 4) && Math.abs(Math.hypot(...q) - 1) < 0.0001;

function validShot(shot: Shot, name: Station) {
  return shot && shot.width === 4096 && shot.height === 1825 && vector(shot.offset, 3)
    && rotation(shot.rotation) && Number.isFinite(shot.scale) && shot.scale > 0
    && Number.isFinite(shot.checkRms) && shot.checkRms >= 0 && shot.checkRms <= (name === "qier" ? 9 : 2.5)
    && Array.isArray(shot.K) && shot.K.length === 3 && shot.K.every(row => vector(row, 3))
    && shot.K[0][0] > 0 && shot.K[1][1] === shot.K[0][0]
    && Array.isArray(shot.cameras) && shot.cameras.length >= 2
    && shot.cameras.every(v => v && vector(v.enu, 3) && v.enu[2] > 0 && rotation(v.rotation));
}

export async function loadStation(name: Station, digest: string, signal: AbortSignal) {
  const index = await (await resource("registration.json", signal)).json();
  const shot: Shot = index.views?.[name];
  if (!digest || index.map !== digest || index.frame !== "gazebo-enu" ||
      index.purpose !== "local-observer-only" || !validShot(shot, name)) throw new Error("Unregistered photo scene");
  const bytes = await (await resource(name + ".ply", signal)).arrayBuffer();
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    x => x.toString(16).padStart(2, "0")).join("");
  if (hash !== shot.sha256 || signal.aborted) throw new Error("Photo scene changed");
  const data = unpack(bytes, shot.count);
  const texture = new T.DataTexture(data, 2048, data.length / 8192, T.RGBAFormat, T.FloatType);
  texture.needsUpdate = true;
  const geometry = new T.InstancedBufferGeometry();
  geometry.setAttribute("position", new T.Float32BufferAttribute([-1,-1,0, 1,-1,0, 1,1,0, -1,1,0], 3));
  geometry.setIndex([0,1,2,0,2,3]);
  const ids = new T.InstancedBufferAttribute(new Float32Array(shot.count), 1);
  ids.setUsage(T.DynamicDrawUsage);
  geometry.setAttribute("pointId", ids);
  geometry.instanceCount = shot.count;
  const sort = sorter(data, ids);
  const screen = new T.Vector2(), eye = new T.Vector3();
  const material = new T.ShaderMaterial({
    uniforms: { atlas: { value: texture }, screenPx: { value: screen }, localEye: { value: eye } },
    vertexShader, fragmentShader, transparent: true, depthWrite: false, depthTest: false,
  });
  const mesh = new T.Mesh(geometry, material);
  mesh.frustumCulled = false;
  mesh.scale.setScalar(shot.scale);
  mesh.quaternion.fromArray(shot.rotation);
  mesh.position.fromArray(shot.offset);
  mesh.updateMatrixWorld();
  const inverse = mesh.matrixWorld.clone().invert();
  const scene = new T.Scene();
  scene.background = new T.Color(0x182127);
  scene.add(mesh);
  const camera = new T.PerspectiveCamera();
  const path = shot.cameras.map(v => ({
    p: new T.Vector3().fromArray(v.enu), q: new T.Quaternion().fromArray(v.rotation).normalize(),
  }));
  const baseline = path.at(-1)!.p.clone().sub(path[0].p);
  const matrix = new T.Matrix4();
  return {
    name,
    draw(renderer: T.WebGLRenderer, origin: T.Vector3, position: T.Vector3, pan: number) {
      renderer.getDrawingBufferSize(screen);
      const frame = stationFraction(origin, position, baseline, pan) * (path.length - 1);
      const i = Math.floor(frame), t = frame - i;
      camera.position.lerpVectors(path[i].p, path[i+1].p, t);
      camera.quaternion.slerpQuaternions(path[i].q, path[i+1].q, t);
      camera.updateMatrixWorld();
      eye.copy(camera.position).applyMatrix4(inverse);
      // Crop to the window without stretching or recentring the original principal point.
      const ratio = Math.max(screen.x / shot.width, screen.y / shot.height) * 1.025;
      const w = screen.x / ratio, h = screen.y / ratio;
      const near = .01, f = near / shot.K[0][0];
      const left = (shot.width / 2 - shot.K[0][2] - w / 2) * f;
      const top = (shot.K[1][2] - shot.height / 2 + h / 2) * f;
      camera.projectionMatrix.makePerspective(left, left + w*f, top, top - h*f, near, 100000);
      camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
      sort(matrix.multiplyMatrices(camera.matrixWorldInverse, mesh.matrixWorld));
      renderer.render(scene, camera);
      return frame;
    },
    dispose() { geometry.dispose(); material.dispose(); texture.dispose(); },
  };
}
