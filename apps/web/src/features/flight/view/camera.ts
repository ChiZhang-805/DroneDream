import * as T from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { disposeScene } from "../../autonomy/scene";
import { watchSurface } from "../../autonomy/observer";
import { angle, clamp, flat, height, offset, point, visible, towards, type Viewpoint } from "../world/space";
import { environment, vec, training } from "./environment";
import { compareFrame, recognize, fabricColor, retina, imageDepth } from "./vision";
import { optics, type State, type Config } from "../control/pilot";
import { span, type Design } from "../world/atlas";
import { aircraft, type loadWorld } from "../world/load";

const elevated=(district:Design)=>Number(!!district.cloudSea || district.motifs.some(m=>m.island));

export const panels = [
  "Fly",
  "Explore",
  "Missions",
  "Hangar",
  "Academy",
  "Gallery",
  "Settings",
  "Camera",
  "Controls",
];
export const cn = ["飞行", "探索", "任务", "机库", "飞行学校", "相册", "设置", "镜头", "操作"];
export const viewNames = ["跟随", "机载", "电影", "环绕", "侧拍", "地面", "俯视", "感知", "自由"];
export const weather = ["clear", "cloud", "overcast", "rain", "storm", "fog", "snow"];
export const skies = ["晴朗", "多云", "阴天", "小雨", "大雨", "大雾", "小雪"];
export const views = ["Chase", "FPV", "Cinema", "Orbit", "Side", "Ground", "Top", "Perception", "Free"];
export const shots = [
  "Normal",
  "Orbit",
  "Reveal",
  "Fly through",
  "Pull away",
  "Top down",
  "Panorama",
  "Timelapse",
];
export const lens = {
  view: 0,
  shot: 0,
  speed: 1,
  pitch: -6,
  zoom: 1,
  exposure: 1,
  temperature: 0,
  shutter: 120,
  aperture: 0,
  aspect: 0,
  guides: false,
  quality: 2,
  scale: 1,
  fps: 60,
  adaptive: true,
  stereo: false,
  comfort: false,
  distance: 2.7,
  lift: .9,
  inertia: .14,
  fov: 51,
  pan: 0,
  director: false,
  trace: false,
  hide: false,
};
export type Lens = typeof lens;
const unit = Math.PI / 180;
const south = new T.Vector3(0, 0, -1);
const from = (p: T.Vector3) => point(p.x, -p.z, p.y);
export async function camera(
  canvas: HTMLCanvasElement,
  data: Awaited<ReturnType<typeof loadWorld>>,
  kit: string,
  signal: AbortSignal,
) {
  const { view, world: w } = data;
  const scene = new T.Scene();
  scene.add(view.scene);
  const model = await aircraft(kit).catch((e) => {
    disposeScene(scene);
    throw e;
  });
  if (signal.aborted) {
    disposeScene(scene);
    disposeScene(model.scene);
    throw new Error("Closed");
  }
  const render = new T.WebGLRenderer({ canvas, powerPreference: "high-performance", antialias: true });
  // draw() submits shader compilation and texture transfers asynchronously.
  // Avoid queuing more complete scenes behind an unfinished first frame.
  const gl=render.getContext() as WebGL2RenderingContext;
  let first:WebGLSync|null=null,deadline=0;
  function warmup(){
    if(!stream || !gl.fenceSync)return;
    first=gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0);
    deadline=performance.now()+3000;
    gl.flush();
  }
  function warming(cancel=false){
    if(!first)return false;
    if(!cancel && !gl.isContextLost() && performance.now()<deadline &&
      gl.clientWaitSync(first,0,0)===gl.TIMEOUT_EXPIRED)return true;
    gl.deleteSync(first);first=null;
    return false;
  }
  const anisotropy = Math.min(8, render.capabilities.getMaxAnisotropy());
  view.scene.traverse(o => {
    if (!(o instanceof T.Mesh)) return;
    for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
      if (m.map && m.map.anisotropy < anisotropy) {
        m.map.anisotropy = anisotropy;
        m.map.needsUpdate = true;
      }
    }
  });
  const controlsCamera = new T.PerspectiveCamera(51, 1, 0.065, 2400);
  const controls = new OrbitControls(controlsCamera, canvas);
  controls.enabled = false;
  controls.minDistance = 0.5;
  controls.maxDistance = 1100;
  const stream=("stream" in view ? view.stream:undefined) as
    ReturnType<typeof import("./horizon").horizon>["view"]["stream"] | undefined;
  const env = environment(scene, w);
  const stereo=new T.StereoCamera();
  stereo.aspect=.5;
  // An immersive spectator has its own WebGL context. Its head pose must
  // never replace the optical camera, screen recording or pointer projection.
  let helmet:XRSession|undefined, entering=false, closed=false;
  let renderFrame:((time:number)=>void)|undefined;
  let presenting=false;
  async function headset() {
    if (entering || closed) return;
    if (helmet) {await helmet.end();return;}
    if (!navigator.xr) throw Error("WebXR unavailable");
    entering=true;
    try {
      const session=await navigator.xr.requestSession("immersive-vr");
      if (closed || signal.aborted) {await session.end();return;}
      helmet=session;
      let viewer:T.WebGLRenderer|undefined;
      const leave=()=>{
        if(helmet!==session)return;
        helmet=undefined;presenting=false;
        viewer?.setAnimationLoop(null);
        viewer?.dispose();
      };
      try {
        viewer=new T.WebGLRenderer({antialias:false,powerPreference:"high-performance"});
        const xr=viewer;
        // Use a seated origin so room floor height is not added to the lens.
        const seat=new T.Group(), head=new T.PerspectiveCamera(70,1,.065,2400);
        seat.add(head);
        xr.xr.enabled=true;
        xr.xr.setReferenceSpaceType("local");
        xr.xr.setFramebufferScaleFactor(.85);
        const ready=xr.xr.setSession(session);
        session.addEventListener("end",leave,{once:true});
        await ready;
        if(closed || helmet!==session) {leave();return;}
        xr.setAnimationLoop((time,frame)=>{
          if(helmet!==session || !frame || session.visibilityState==="hidden") {
            presenting=false;return;
          }
          presenting=true;
          try {
            renderFrame?.(time);
            seat.position.copy(eye.position);
            seat.quaternion.copy(eye.quaternion);
            seat.updateMatrixWorld(true);
            xr.render(scene,head);
          } catch {
            presenting=false;
            void session.end().catch(leave);
          }
        });
      } catch (error) {
        await session.end().catch(()=>undefined);
        leave();
        throw error;
      }
    } finally {entering=false;}
  }
  let mirror:HTMLVideoElement|undefined;
  function closeMirror(){
    if(!mirror) return;
    const video=mirror;mirror=undefined;
    video.pause();
    if(video.srcObject instanceof MediaStream) for(const track of video.srcObject.getTracks()) track.stop();
    video.srcObject=null;
  }
  async function secondScreen(){
    if(mirror && document.pictureInPictureElement===mirror) {
      await document.exitPictureInPicture();
      closeMirror();return;
    }
    if(mirror || signal.aborted)return;
    const video=mirror=document.createElement("video");
    try{
      video.muted=true;video.playsInline=true;
      video.srcObject=canvas.captureStream(30);
      video.addEventListener("leavepictureinpicture",()=>{if(video===mirror)closeMirror();},{once:true});
      await video.play();
      if(video===mirror && !signal.aborted)await video.requestPictureInPicture();
    }catch(error){
      if(video===mirror)closeMirror();
      throw error;
    }
  }
  let exposure=1;
  if(stream) render.toneMapping=T.NeutralToneMapping;
  const markers=training(scene);
  let detail = ("nearby" in view ? view.nearby : undefined) as
    | ReturnType<typeof import("../../autonomy/campus").finishCampus>
    | undefined;
  let surfaceFailed = false;
  watchSurface(render, () => {
    surfaceFailed = true;
  });
  const rig = new T.Group(),
    drone = model.scene;
  scene.add(rig);
  rig.add(drone);
  const bounds = new T.Box3().setFromObject(drone);
  drone.position.y = -bounds.min.y;
  const rotors: T.Mesh[] = [];
  const paint = new T.MeshStandardMaterial({ color: 0xffffff, roughness: 0.3, metalness: 0.15 });
  drone.traverse((child) => {
    if (child instanceof T.Mesh) {
      child.castShadow = true;
      if (child.name.includes("rotor_") && !child.name.includes("motor")) {
        // The GLBs use a blade corner as the local origin. Move each pivot
        // to the shaft, preserving the original rest pose and shared mesh.
        child.geometry.computeBoundingBox();
        const pivot = child.geometry.boundingBox!.getCenter(new T.Vector3());
        child.position.add(pivot.clone().multiply(child.scale).applyQuaternion(child.quaternion));
        const source = child.geometry;
        child.geometry = source.clone().translate(-pivot.x, -pivot.y, -pivot.z);
        source.dispose();
        child.userData.rest = child.quaternion.clone();
        child.userData.dimensions = child.scale.clone();
        rotors.push(child);
      }
    }
  });
  const cover = new T.Mesh(new T.BoxGeometry(0.21, 0.045, 0.127), paint);
  cover.position.set(-0.018, 0.236, 0);
  rig.add(cover);
  const black=new T.MeshStandardMaterial({color:0x273538,roughness:.49});
  const guard=new T.Mesh(new T.TorusGeometry(.405,.009,8,56),black);
  guard.rotation.x=Math.PI/2;guard.position.y=.22;
  const sensorCap=new T.Mesh(new T.CylinderGeometry(.047,.049,.053,24),black);
  sensorCap.position.set(.02,.305,0);
  const gimbal=new T.Mesh(new T.SphereGeometry(.045,16,12),black);
  gimbal.position.set(.118,.112,0);
  const objective=new T.Mesh(new T.CylinderGeometry(.023,.023,.052,24),
    new T.MeshStandardMaterial({color:0x27415d,metalness:.6,roughness:.25}));
  objective.rotation.z=Math.PI/2;objective.position.set(.16,.11,0);
  rig.add(guard,sensorCap,gimbal,objective);
  const bench = new T.Mesh(
    new T.CylinderGeometry(0.89, 0.86, 0.1, 64),
    new T.MeshStandardMaterial({ color: 0x32383a, roughness: 0.56 }),
  );
  bench.receiveShadow = true;
  scene.add(bench);
  const guide = new T.Group();
  scene.add(guide);
  const sensor = new T.LineSegments(
    new T.BufferGeometry(),
    new T.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.84 }),
  );
  const line = new T.Line(new T.BufferGeometry(), new T.LineBasicMaterial({ color: 0x66ffcf, depthTest: false }));
  const pts = new Float32Array(150),
    colors = new Float32Array(150);
  sensor.geometry.setAttribute("position", new T.BufferAttribute(pts, 3));
  sensor.geometry.setAttribute("color", new T.BufferAttribute(colors, 3));
  sensor.frustumCulled = line.frustumCulled = false;
  const reticle = new T.Mesh(
    new T.OctahedronGeometry(0.64),
    new T.MeshBasicMaterial({ wireframe: true, color: 0xffcd62 }),
  );
  const area=new T.Mesh(new T.RingGeometry(.88,1,40),
    new T.MeshBasicMaterial({color:0x78f6c8,transparent:true,opacity:.7,side:T.DoubleSide}));
  area.rotation.x=-Math.PI/2;
  const fan=new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({
    color:0x56d7c3,opacity:.14,transparent:true,side:T.DoubleSide,depthWrite:false
  }));
  const vertices=new Float32Array(24*9);
  fan.geometry.setAttribute("position",new T.BufferAttribute(vertices,3));
  fan.frustumCulled=false;
  guide.add(line, sensor, reticle,fan,area);
  const mask = new T.Group();
  scene.add(mask);
  const boxes = w.actors.map((a) => {
    const box = new T.LineSegments(
      new T.EdgesGeometry(new T.BoxGeometry(a.radius * 2, a.size, a.radius * 2)),
      new T.LineBasicMaterial({ color: 0xffc86e }),
    );
    mask.add(box);
    return box;
  });
  const dark = new T.Color(0x1b2731);
  const eye = controlsCamera;
  eye.layers.enable(1);
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const photoEye = eye.clone();
  // A separate low resolution optical pass. No HUD, chase rig, helper
  // overlays, viewer crop or camera controls can affect these pixels.
  const optical=new T.PerspectiveCamera(51,96/54,.065,1200);
  const pixels=new Uint8Array(96*54*4);
  const feed=new T.WebGLRenderTarget(96,54);
  feed.texture.colorSpace=T.SRGBColorSpace;
  // The display and the sensor use different tone mapping/output programs.
  // Precompile the offscreen variant before enabling input. This submits no
  // observations and never holds the sensor target across an async boundary.
  async function prepare(s:State,c:Config,l:Lens) {
    if(!stream && !w.indoor)return;
    // Populate the streamed terrain, light rig and vegetation before asking
    // Three for their shader variants. An empty scene misses most programs.
    stream?.update(s,c,false,l.quality);
    env.update(s,c,vec(s.p),false,l.quality);
    render.shadowMap.enabled=env.sun.castShadow=l.quality>=2;
    render.shadowMap.type=T.PCFSoftShadowMap;
    const before=render.getRenderTarget();
    let compiling:Promise<unknown>;
    try {
      render.setRenderTarget(feed);
      compiling=render.compileAsync(scene,optical);
    } finally {
      render.setRenderTarget(before);
    }
    await compiling;
  }
  // Mission photos share the sensor's aspect, never the shape of the app
  // window. Keep the view and the low-resolution recognition pass independent.
  let still:T.WebGLRenderTarget|undefined;
  async function readPhoto(target:T.WebGLRenderTarget) {
    const {width:w,height:h}=target;
    const rgba=new Uint8Array(w*h*4);
    await render.readRenderTargetPixelsAsync(target,0,0,w,h,rgba);
    const out=document.createElement("canvas");
    out.width=w;out.height=h;
    const ctx=out.getContext("2d")!;
    const image=ctx.createImageData(w,h),row=4*w;
    for(let j=0;j<h;j++) image.data.set(rgba.subarray(j*row,(j+1)*row),(h-1-j)*row);
    ctx.putImageData(image,0,0);
    return out;
  }
  async function observe(s:State,c:Config,sample?:(cells:number[])=>void) {
    const before=render.getRenderTarget();
    const wasVisible=[guide.visible,mask.visible,rig.visible];
    const background=scene.background;
    try {
      guide.visible=mask.visible=rig.visible=false;
      scene.background=null;
      optical.position.copy(vec(s.p));optical.position.y+=.17;
      optical.rotation.set(0,-s.yaw,0,"YXZ");
      optical.fov=optics(c);
      optical.updateProjectionMatrix();
      render.setRenderTarget(feed);
      render.render(scene,optical);
      // Restore the display immediately. Never wait for a GPU fence on the HUD thread.
      const candidate=s.actors.map((p,index)=>({index,p,d:flat(p,s.p)}))
        .filter(({p,d,index})=>w.actors[index]?.kind<=2 && d<Math.min(s.sight,9) &&
          Math.abs(angle(towards(s.p,p)-s.yaw))<.65)
        .sort((a,b)=>a.d-b.d)
        .map(({p,index})=>{
          const target={...p,z:p.z+(w.actors[index].kind===1?1.28:1.18)};
          return {index,uv:vec(target).project(optical),target};
        }).find(({uv,target})=>uv.z>0 && uv.z<1 && Math.abs(uv.x)<.95 && Math.abs(uv.y)<.9 &&
          visible(w.field,{...s.p,z:s.p.z+.17},target));
      const depth=imageDepth(s),query=s.target ?? s.stops[0]?.identify;
      return render.readRenderTargetPixelsAsync(feed,0,0,96,54,pixels).then(()=>{
        sample?.(retina(pixels,96,54));
        const observation=recognize(pixels,96,54,depth,!!w.field.atlas && !w.indoor,true);
        if(optics(c)!==51) delete observation.near;
        if(candidate) {
          // WebGL readback starts in the lower left. Only use the pixels,
          // never the colour configured in the world editor.
          const {uv,index}=candidate;
          const i=4*(Math.floor(48*(1+uv.x))+96*Math.floor(27*(1+uv.y)));
          const color=fabricColor([pixels[i],pixels[i+1],pixels[i+2]]);
          if(color) observation.person={index,color};
        }
        return compareFrame(observation,query,pixels,true);
      });
    } finally {
      render.setRenderTarget(before);
      [guide.visible,mask.visible,rig.visible]=wasVisible;
      scene.background=background;
    }
  }
  let frameCamera=eye;
  function viewpoint():Viewpoint {
    const {position:p,quaternion:q,fov}=frameCamera;
    return {position:[p.x,p.y,p.z],orientation:[q.x,q.y,q.z,q.w],fov,body:rig.visible};
  }
  const blendFrom = new T.Vector3();
  let transition=0, previousExternal=false;
  let last = -1,
    style = "",
    yaw = 0,
    reach = 0,
    framing = 0,
    origin = new T.Vector3(),
    started = 0,
    phase = 0;
  let arrow = "",
    width = 0,
    high = 0,
    economy = false,
    adaptive = false,
    quality = -1,
    scale = 0;
  const pickActor=(x:number,y:number)=>{
    const ray=new T.Raycaster();
    ray.setFromCamera(new T.Vector2(x*2-1,1-y*2),eye);
    const hit=ray.intersectObjects(env.subjects.filter(a=>a.visible),true)[0];
    if(!hit)return;
    ray.far=hit.distance;
    if(ray.intersectObjects(view.obstacles,false).length)return;
    const index=env.subjects.findIndex(a=>a.getObjectById(hit.object.id));
    if(index>=0)return {index,point:from(hit.point)};
  };
  const pointOnScreen = (x: number, y: number) => {
    const ray = new T.Raycaster();
    ray.setFromCamera(new T.Vector2(x * 2 - 1, 1 - y * 2), eye);
    const b = view.obstacles.filter((m) => !m.userData.bounds || ray.ray.intersectsBox(m.userData.bounds));
    const hit = ray.intersectObjects(b, false)[0];
    const floor = ray.ray.intersectPlane(new T.Plane(new T.Vector3(0, 1, 0), 0), new T.Vector3());
    const q = hit?.point ?? floor;
    return q && Number.isFinite(height(w.field, q.x, -q.z)) ? from(q) : undefined;
  };
  function clear(f: T.Vector3, q: T.Vector3) {
    const total = Math.min(f.distanceTo(q), 120);
    for (let d = 0.24; d < total; d += 0.22) {
      const k = d / total,
        x = f.x + (q.x - f.x) * k,
        y = f.y + (q.y - f.y) * k,
        z = f.z + (q.z - f.z) * k;
      const h = height(w.field, x, -z, 0.025,y+.08);
      if (h > 0.26 && h > y - 0.08) return q.lerp(f, 1 - Math.max(0.12, d - 0.22) / total);
    }
    return q;
  }
  function draw(s: State, c: Config, l: Lens, garage = false, photo = false, replay = false, compact=false) {
    const cam = photo ? photoEye : eye;
    const reduced = motion.matches || l.comfort;
    const scan = l.view === 7 && !photo && !garage;
    const dt = clamp(s.t - last, 0, 0.12);
    const key = [l.view, l.shot, garage, reduced].join("/");
    const cut = last < 0 || last > s.t || last + 0.6 < s.t || key !== style;
    // Meter only the viewer. Off-screen optics use the original, ungraded
    // render target and keep their own visibility and confidence thresholds.
    if(stream && !photo) {
      const reading=s.vision?.exposure??1;
      const target=garage || scan || !Number.isFinite(reading)?1:clamp(reading,.74,1.45);
      exposure=cut?target:exposure+(target-exposure)*(1-Math.exp(-dt*1.35));
      render.toneMappingExposure=exposure;
    }
    const focus = vec(s.p);
    const external=!garage && !photo && !scan && l.view!==8 && l.view!==1 && l.shot!==6;
    if (!photo) {
      if (cut) {
        const continuous=last>=0 && s.t>=last && s.t-last<.18;
        transition=continuous && previousExternal && external && !reduced ? performance.now() : 0;
        blendFrom.copy(cam.position);
      }
      previousExternal=external;
      markers(s);
    }
    focus.y += 0.17;
    if (!photo) {
      if (
        width !== canvas.clientWidth ||
        high !== canvas.clientHeight ||
        economy !== compact ||
        adaptive !== l.adaptive ||
        quality !== l.quality ||
        scale !== l.scale
      ) {
        width = Math.max(1, canvas.clientWidth);
        high = Math.max(1, canvas.clientHeight);
        quality = l.quality;
        scale = l.scale;
        economy=compact;
        const ratio=[0.58, 0.8, 1, Math.min(1.6, devicePixelRatio), scale][quality];
        render.setPixelRatio(economy?Math.min(ratio,Math.sqrt(330000/(width*high))):ratio);
        render.setSize(width, high, false);
        adaptive=l.adaptive;
        // Changing the directional shadow count forces Three to compile
        // every lit shader again on the flight thread. Reuse the existing
        // program and texture when adaptive resolution lowers the tier.
        const shadow=env.sun.shadow;
        const dynamic=quality>=2;
        const keep=!!stream && adaptive && !!shadow.map && render.shadowMap.enabled;
        const shadowSize=dynamic?(quality>=3?2048:1024):shadow.mapSize.x;
        if(shadow.mapSize.x!==shadowSize) {
          shadow.map?.dispose();shadow.map=null;
          shadow.mapSize.set(shadowSize,shadowSize);
        }
        render.shadowMap.enabled = env.sun.castShadow = dynamic || keep;
        shadow.autoUpdate=dynamic;
        shadow.intensity=dynamic?1:0;
        render.shadowMap.type = T.PCFSoftShadowMap;
      }
      if (cut) {
        origin = focus.clone();
        started = s.t;
      }
      last = s.t;
      style = key;
      yaw += angle(s.yaw - yaw) * (cut || reduced ? 1 : 1 - Math.exp(-dt / Math.max(.03,l.inertia)));
      if (s.armed) phase = (phase + dt * (92 + s.speed * 4)) % (Math.PI * 2);
      rotors.forEach((r, i) => {
        r.quaternion.copy(r.userData.rest);
        r.rotateZ(phase * (i === 0 || i === 1 ? 1 : -1));
        r.scale.copy(r.userData.dimensions);
        r.scale.x *= c.blades;
        r.scale.y *= c.blades;
      });
      paint.color.set(c.color);
      cover.scale.y = c.battery;
      guard.visible=c.frameMass>.25;
      sensorCap.visible=c.sensor==="laser" && c.kit!=="lidar";
      sensorCap.position.y=.282+.024*c.battery;
      gimbal.visible=c.mount==="stabilized" && c.kit!=="gimbal";
      objective.visible=gimbal.visible || (c.optic!==undefined && c.optic!=="standard");
      objective.scale.y=c.optic==="tele"?1.65:1;
      objective.scale.x=objective.scale.z=c.optic==="wide"?1.26:1;
      rig.position.copy(vec(s.p));
      rig.rotation.set(0, Math.PI / 2 - s.yaw, 0, "YXZ");
      rig.rotateZ(-Math.atan((s.a.x * Math.sin(s.yaw) + s.a.y * Math.cos(s.yaw)) / 9.81));
      rig.rotateX(Math.atan((s.a.x * Math.cos(s.yaw) - s.a.y * Math.sin(s.yaw)) / 9.81));
      bench.visible = garage;
      bench.position.copy(rig.position);
      bench.position.y -= 0.05;
      controls.enabled = garage || l.view === 8;
      stream?.update(s,c,replay,quality);
      env.update(s, c, focus, garage, quality);
      if (scan || l.trace) {
        area.visible=scan && !!s.fix && !s.dropoutUntil;
      area.position.copy(focus);
      area.scale.setScalar(.5+(s.fix?.error??0));
      fan.visible=scan && s.range.length===25 && !s.dropoutUntil;
      sensor.geometry.setDrawRange(0,s.range.length*2);
        for (const [i, d] of s.range.entries()) {
          const color = new T.Color(d < 4 ? 0xff7957 : d < 13 ? 0xfad790 : 0x54e5dc);
          focus.toArray(pts, i * 6);
          vec(offset(s.p, s.yaw + (i - 12) * 0.105, d, s.p.z + 0.17)).toArray(pts, i * 6 + 3);
          if(i>0) {
            const at=(i-1)*9;
            focus.toArray(vertices,at);
            vertices.set(pts.subarray(i*6-3,i*6),at+3);
            vertices.set(pts.subarray(i*6+3,i*6+6),at+6);
          }
          color.toArray(colors, i * 6);
          color.toArray(colors, i * 6 + 3);
        }
        fan.geometry.attributes.position.needsUpdate=true;
        sensor.geometry.attributes.position.needsUpdate = sensor.geometry.attributes.color.needsUpdate = true;
        const id = JSON.stringify(s.route);
        if (id !== arrow) {
          line.geometry.dispose();
          line.geometry = new T.BufferGeometry().setFromPoints([focus, ...s.route.map(vec)]);
          arrow = id;
        }
        line.visible = s.route.length > 0;
        if (line.visible) {
          line.geometry.attributes.position.setXYZ(0, focus.x, focus.y, focus.z);
          line.geometry.attributes.position.needsUpdate = true;
        }
        reticle.visible = !!s.stops[0]?.look;
        if (s.stops[0]?.look) reticle.position.copy(vec(s.stops[0].look));
        boxes.forEach((b, i) => {
          const p = s.actors[i];
          b.visible = !!p && !s.dropoutUntil && flat(p,s.p)<s.sight &&
            Math.abs(angle(towards(s.p,p)-s.yaw))<1.26 &&
            visible(w.field,{...s.p,z:s.p.z+.17},{...p,z:p.z+w.actors[i].size*.75});
          if (p) {
            b.position.copy(vec(p));
            b.position.y += w.actors[i].size * 0.5;
          }
        });
      }
    }
    const sensorFrame=photo && (!s.stops[0]?.reshoot || s.stops[0].crop===optical.aspect);
    cam.aspect = sensorFrame?optical.aspect:width/high;
    // Show the skyline from launch without changing the sensor or photo lens.
    const exterior=!photo && !garage && !l.shot && l.view===0 && w.field.atlas;
    const blend=clamp(s.p.y/span-1,0,1);
    const here=exterior?elevated(exterior.design):0;
    const there=exterior && exterior.design.next?elevated(exterior.design.next):here;
    const skyline=here+(there-here)*blend*blend*(3-2*blend);
    const rise=clamp(1-s.p.z/26,0,1);
    const reveal=rise*rise*(3-2*rise);
    const lowHeight=exterior?clamp(1-s.p.z/12,0,1):0;
    const opening=lowHeight*lowHeight*(3-2*lowHeight);
    // Fit the launch landmark above the aircraft, clear of the mode switcher.
    // Weight by bearing and range to ease out as we turn or leave the pad.
    const site=exterior && w.places[0];
    const elevation=site?Math.atan2(site.z*1.86-s.p.z,flat(s.p,site)+3.6):0;
    const frameTop=site?opening*(1-skyline)*clamp((elevation-.24)/.43,0,1)*
      Math.max(0,Math.cos(angle(towards(s.p,site)-yaw-l.pan*unit)))**4*
      clamp(1-flat(s.p,w.home)/27,0,1):0;
    // Protect horizontal coverage in narrow windows, including after takeoff.
    const portrait=exterior?clamp((1.12-cam.aspect)/.68,0,1):0;
    // Pull back from a broad obstruction, with damping for the half-metre
    // range steps. Never steer the vehicle or reframe its onboard sensor.
    const chase=!photo && !garage && !l.shot && l.view===0 && !reduced && !w.indoor;
    const wall=chase && s.mode==="assist" && !s.dropoutUntil && s.t-s.scan<.14 && s.range.length===25?
      clamp((16-Math.max(s.range[10],s.range[12],s.range[14]))/12,0,1):0;
    if(!photo) framing=cut?wall:framing+(wall-framing)*(1-Math.exp(-dt*2.75));
    const retreat=chase?framing:0;
    const wide=skyline*(12+9*reveal)+(1-skyline)*9*opening+portrait*(31-11*skyline)+retreat*12+frameTop*13;
    cam.fov = photo ? optics(c) : clamp((l.fov+wide)/l.zoom*(l.view===1?optics(c)/51:1), 12, 105);
    cam.updateProjectionMatrix();
    guide.visible = scan || (l.trace && !photo && !garage);
    mask.visible = sensor.visible = scan;
    const t = Math.max(0, s.t - started) * l.speed;
    const bodyView = photo || (!garage && (l.view === 1 || l.shot === 6));
    rig.visible = !bodyView && (garage || !l.hide);
    if (bodyView) {
      cam.position.copy(focus);
      cam.up.set(0, 1, 0);
      const look = s.stops[0]?.look;
      if (look && (photo || ((c.mount==="stabilized" || l.director) && s.phase==="observe"))) cam.lookAt(vec(look));
      else if (!photo && s.mode==="assist" && c.assist==="focus" && s.lock) cam.lookAt(vec(s.lock));
      else cam.rotation.set(photo && !s.stops[0]?.reshoot ? 0 : l.pitch * unit, -s.yaw - (photo ? 0 : l.pan * unit + (l.shot === 6 && !reduced ? t * .25 : 0)), 0, "YXZ");
    } else if (controls.enabled) {
      if (cut) {
        cam.up.set(0, 1, 0);
        controls.target.copy(focus);
        cam.position.copy(focus).add(new T.Vector3(garage ? 0.97 : 5, garage ? 0.54 : 3, garage ? 0.85 : 5));
      }
      controls.update();
    } else {
      const low = 1 - clamp(s.p.z / 4, 0, 1);
      let az = yaw + l.pan * unit,
        d = l.distance + (reduced ? 0 : Math.min(1.35, s.speed * .12)),
        up = l.lift + .22 * low,
        lead = 0.17;
      d+=skyline*(1.3+1.2*reveal)+(1-skyline)*opening*.86+retreat*2.2;
      up=Math.max(.25,up-skyline*.65*reveal-(1-skyline)*.39*opening)+retreat*.72;
      // A floating subject has no base at ground level. Leave room for
      // its upper silhouette and the full oscillation under the HUD.
      const hover=exterior?clamp((exterior.design.motifs[0].lift??0)/10,0,1):0;
      lead+=skyline*(.15+1.35*reveal)+(1-skyline)*opening*.58+frameTop*(.39+.37*hover);
      d+=portrait*2.1;
      lead+=portrait*.33;
      if (l.view === 2) {
        const lake = w.places.find((p) => p.en === "Lake");
        const side = lake && flat(lake, s.p) < 100 ? 1.35 : s.phase === "landing" ? 1.03 : s.p.z < 3 ? 0.64 : 0;
        az += side;
        up = Math.max(l.lift,0.46 + clamp(s.p.z / 7, 0, 1) * 0.85);
        d += 0.8 + Math.max(0, 1 - s.speed / 4);
      }
      if (l.view === 3 || l.shot === 1) {
        az += reduced ? .75 : t * .38;
        d = 3.2;
      }
      if (l.view === 4) az += Math.PI / 2;
      if (scan) {
        up = 7;
        d = 8;
        lead = 2.5;
      }
      if (l.shot === 2) {
        up = 0.25 + Math.min(6, t * 0.72);
        d += 1;
      }
      if (l.shot === 3) {
        d = 1.7;
        up = 0.3;
        lead = 0.05;
      }
      if (l.shot === 4) {
        d += Math.min(30, t * 1.5);
        up += d * 0.32;
      }
      const q = focus.clone().add(new T.Vector3(-Math.sin(az) * d, up, Math.cos(az) * d));
      if (l.view === 5)
        q.copy(origin)
          .add(new T.Vector3(5, 0, 3))
          .setY(1.65);
      const top = l.view === 6 || l.shot === 5;
      if (top) {
        q.copy(focus).add(new T.Vector3(0,32,0));
        // Look from below any floating island, canopy or bridge overhead.
        if(w.field.atlas)clear(focus,q);
      }
      if (!top) {
        clear(focus, q);
        // When a wall closes in, raise the observer before it clips into
        // the airframe. Keep the aircraft and its optical camera untouched.
        if (q.distanceToSquared(focus) < 1.21 && l.view !== 5) {
          const high = clear(
            focus,
            focus.clone().add(new T.Vector3(-Math.sin(az) * 0.5, 2.1, Math.cos(az) * 0.5)),
          );
          if (high.distanceToSquared(focus) > q.distanceToSquared(focus)) q.copy(high);
        }
        const space = q.distanceTo(focus);
        reach = cut || reduced || space < reach ? space : reach + (space - reach) * (1 - Math.exp(-dt * 6));
        if (space > 0 && reach < space && l.view !== 5) q.lerp(focus, 1 - reach / space);
      }
      if (transition && external && !reduced) {
        const u=clamp((performance.now()-transition)/420,0,1);
        const blend=u*u*(3-2*u);
        q.lerp(blendFrom,1-blend);
        // Lift a cross-body transition over the rotors, then check the
        // interpolated sight line against the scene again.
        if (q.distanceToSquared(focus)<2.25) q.y=Math.max(q.y,focus.y+1.45);
        clear(focus,q);
        if (u>=1) transition=0;
      } else if ((l.view === 2 || l.view === 0) && !cut && !reduced && !top && dt > 0 && l.inertia) {
        q.lerp(cam.position, Math.exp(-dt / l.inertia));
        // A fast yaw reversal must not sweep the lens through the aircraft.
        if (q.distanceToSquared(focus) < 1)
          q.copy(focus).add(new T.Vector3(-Math.sin(az), 1.3, Math.cos(az)));
        clear(focus, q);
      } else if (!dt && !cut && !s.paused && !top && !reduced && (l.view === 0 || l.view === 2)) {
        q.copy(cam.position);
        clear(focus, q);
      }
      if(w.indoor) {q.y=Math.min(12.64,q.y);clear(focus,q);}
      cam.position.copy(q);
      cam.up.copy(top ? south : new T.Vector3(0, 1, 0));
      cam.lookAt(focus.x, focus.y + (top || l.view === 5 ? 0 : lead), focus.z);
    }
    if(w.indoor) cam.position.y=Math.min(12.64,cam.position.y);
    const saved=photo && s.capture && s.stops[0]?.reshoot ? s.stops[0].viewpoint : undefined;
    if (saved) {
      cam.position.fromArray(saved.position);
      cam.quaternion.fromArray(saved.orientation).normalize();
      cam.fov=saved.fov;
      cam.updateProjectionMatrix();
      rig.visible=saved.body;
    }
    frameCamera=cam;
    if (photo) detail?.hideReflection();
    if (detail && !photo) {
      detail.light(render, env.sun.position.clone().sub(focus));
      detail(cam.position, reduced ? 0 : s.t * 1000, c.wind, c.weather, l.quality);
      if (l.quality >= 3 && !photo && !scan) detail.reflect(render, scene, cam);
      else detail.hideReflection();
    }
    scene.background = scan ? dark : null;
    const density=env.fog.density;
    if(scan) env.fog.density=.013;
    // The campus spans hundreds of metres. At cruise altitude the default
    // extinction hid the opposite shore even on clear afternoons. Limit this
    // correction to external viewing and preserve dawn mist and sensor frames.
    if(external && w.map==="haining" && c.weather==="clear"){
      const noon=clamp((Math.sin((s.day-6)*Math.PI/12)-.12)*3,0,1);
      env.fog.density*=1-.39*noon*clamp((s.p.z-8)/30,0,1);
    }
    if(sensorFrame){
      const before=render.getRenderTarget();
      try {
        const h=quality>=3?1080:720;
        if(!still){
          still=new T.WebGLRenderTarget(h*optical.aspect,h,{samples:2});
          still.texture.colorSpace=T.SRGBColorSpace;
        }else if(still.height!==h) still.setSize(h*optical.aspect,h);
        render.setRenderTarget(still);
        render.render(scene,cam);
        return readPhoto(still);
      } finally {
        render.setRenderTarget(before);
      }
    }
    const pair=l.stereo && !garage && !scan && l.view!==8;
    const preview=compact && !photo && !pair && !scan && stream;
    try {
      if(preview){
        preview.preview(true);
        env.fog.density=Math.max(density,.019);
      }
      if(pair){
        // Headset / side-by-side display. Only split the spectator view.
        // Flight sensors and shutter frames retain their own monoscopic lens.
        cam.updateMatrixWorld();
        cam.focus=Math.max(2,l.distance);
        stereo.update(cam);
        const half=Math.floor(width/2);
        render.setScissorTest(true);
        render.setScissor(0,0,half,high);
        render.setViewport(0,0,half,high);
        render.render(scene,stereo.cameraL);
        render.setScissor(half,0,width-half,high);
        render.setViewport(half,0,width-half,high);
        render.render(scene,stereo.cameraR);
      } else render.render(scene,cam);
    } finally {
      if(preview)preview.preview(false);
      if(pair){render.setScissorTest(false);render.setViewport(0,0,width,high);}
      env.fog.density=density;
    }
    if (surfaceFailed && detail) {
      detail.fallback();
      detail = undefined;
      render.render(scene, cam);
    }
  }
  return {
    simplified:drone.userData.simplified===true,
    prepare,warmup,warming,
    secondScreen,
    headset,
    immersive:()=>presenting,
    wearing:()=>!!helmet,
    onHeadsetFrame:(callback:(time:number)=>void)=>{renderFrame=callback;},
    surfaces:stream?.bank,
    draw,
    observe,
    pointOnScreen,pickActor,
    viewpoint,
    framed:(name:string)=>stream?.framed(photoEye,name,env.subjects),
    eye,
    restore() {
      last = -1;
      quality = -1;
      render.shadowMap.needsUpdate = true;
      env.sun.shadow.needsUpdate = true;
    },
    dispose() {
      closed=true;renderFrame=undefined;
      warming(true);
      void helmet?.end().catch(()=>undefined);
      closeMirror();
      feed.dispose();
      still?.dispose();
      stream?.dispose();
      view.scene.traverse(node=>{if(node instanceof T.InstancedMesh) node.dispose();});
      env.sun.shadow.dispose();
      controls.dispose();
      detail?.fallback();
      disposeScene(scene);
      dropsCleanup();
      render.dispose();
    },
  };
  function dropsCleanup() {
    scene.traverse((o) => {
      if (o instanceof T.Points) {
        o.geometry.dispose();
        o.material.dispose();
      }
    });
  }
}
