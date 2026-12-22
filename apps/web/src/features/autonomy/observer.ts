import * as T from "three";
import { bodyFrame, poseInterval, sceneTime } from "./live";
import { Course, perceptionLayer } from "./perception";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import type { AgentCoreLiveTelemetry } from "./agentCore";
import { catalogMapModel, loadGeometry, disposeScene, loadAircraft, type CatalogMapGeometry } from "./scene";
import type { AutonomyVector3 } from "./workspaceStore";

import type { loadStation, Station } from "./splats";

export type View = "chase" | "perception" | "free" | "overhead" | Station;
export type Action = "left" | "right" | "up" | "down" | "closer" | "farther" | "reset";
export interface ObserverOptions {
  map: string | null;
  mapDigest?: string;
  aircraft: string | null;
  route: AutonomyVector3[];
  onPhoto?: (state: "loading" | "ready" | "missing") => void;
  onStatus: (layer: "map" | "aircraft", ready: boolean) => void;
}

const Y = new T.Vector3(0, 1, 0);
const enu = (e: number, n: number, u: number) => new T.Vector3(e, u, -n);
const radians = Math.PI / 180;
const toWorld = new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0, 0), -Math.PI / 2);
const toENU = toWorld.clone().invert();
const finite3 = (v?: number[]) => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
const damping = (seconds: number, period: number) => -Math.expm1(-seconds / period);

// Heading is clockwise from north. The GLBs were exported with +X forward
// and +Y up. Resolve the actual body, never the optical sensor's attitude.
export function measuredPose(value: AgentCoreLiveTelemetry, lastHeading = 0) {
  const { east_m: e, north_m: n, up_m: u, body_rotation_enu: axes, collision_center_model_m: offset } = value;
  if (value.mode !== "simulation" || value.coordinate_frame !== "gazebo-enu"
    || ![e, n, u, value.updated_at_unix_ms].every(Number.isFinite)) return null;
  const position = enu(e!, n!, u!);
  const bearing = Number.isFinite(value.body_heading_deg) ? value.body_heading_deg! * radians : lastHeading;
  const rotation = new T.Quaternion().setFromAxisAngle(Y, Math.PI / 2 - bearing);
  if (bodyFrame(axes)) {
    const basis = new T.Matrix4().makeBasis(
      new T.Vector3(...axes[0]), new T.Vector3(...axes[1]), new T.Vector3(...axes[2]),
    ).transpose();
    rotation.setFromRotationMatrix(basis).premultiply(toWorld).multiply(toENU).normalize();
    // Core publishes the collision centre minus its *rest* offset.
    // Undo that translation before applying the live rotation to the GLB.
    if (offset && finite3(offset)) {
      const delta = enu(offset[0], offset[1], offset[2]);
      position.add(delta).sub(delta.applyQuaternion(rotation));
    }
  }
  return { position, rotation, bearing, stamp: sceneTime(value) ?? value.updated_at_unix_ms };
}

type Pose = NonNullable<ReturnType<typeof measuredPose>>;

export function blendPose(a: Pose, b: Pose, fraction: number) {
  const t = T.MathUtils.clamp(fraction, 0, 1);
  const turn = b.bearing - a.bearing;
  return {
    position: a.position.clone().lerp(b.position, t),
    rotation: a.rotation.clone().slerp(b.rotation, t),
    bearing: a.bearing + Math.atan2(Math.sin(turn), Math.cos(turn)) * t,
    stamp: b.stamp,
  };
}

// Interpolate consecutive measurements on the source clock. Network jitter
// must not restart a turn or replace an intermediate measured corner.
export class PoseBuffer {
  private queue: { pose: Pose; at: number }[] = [];
  private received = 0;
  private source: AgentCoreLiveTelemetry | null = null;
  private cadence = 0;

  push(value: AgentCoreLiveTelemetry, now: number) {
    const tail = this.queue.at(-1);
    const restart = this.source?.execution_id !== value.execution_id;
    const next = measuredPose(value, restart ? 0 : tail?.pose.bearing);
    if (!next || !Number.isFinite(now)) return;
    const interval = poseInterval(this.source, value);
    if (interval <= 0) return;
    this.source = value;
    const cut = restart || !tail || now - this.received > 600 || interval > 600
      || tail.pose.position.distanceTo(next.position) > 20;
    this.received = now;
    if (cut || !tail) {
      this.queue = [{ pose: next, at: now }];
      this.cadence = 0;
      return;
    }
    this.sample(now);
    this.cadence = this.cadence ? 0.8 * this.cadence + 0.2 * interval : interval;
    const duration = T.MathUtils.clamp(interval, 16, 320);
    // On starvation hold the last observed pose. Recover with a bounded
    // delay, never extrapolate and never replay a backlog after suspension.
    if (tail.at < now) tail.at = now;
    const at = tail.at + duration;
    const horizon = Math.min(340, Math.max(140, this.cadence * 2));
    if (at > now + horizon) {
      const current = this.sample(now)!;
      this.queue = [{ pose: current, at: now }, { pose: next, at: now + horizon }];
    } else {
      this.queue.push({ pose: next, at });
    }
  }

  moving(now: number) { return (this.queue.at(-1)?.at ?? 0) > now; }

  sample(now: number) {
    while (this.queue.length > 1 && this.queue[1].at <= now) this.queue.shift();
    const [a, b] = this.queue;
    if (!b) return a?.pose;
    return blendPose(a.pose, b.pose, (now - a.at) / (b.at - a.at));
  }
}

export function chaseOffset(bearing: number, distance: number, elevation = 0.31) {
  return new T.Vector3(-Math.sin(bearing), elevation, Math.cos(bearing)).normalize().multiplyScalar(distance);
}

// Batch the many vegetation footprints and walls for the flight viewport.
// Keep individual bounds for near-camera obstruction checks.
export function terrain(geometry: CatalogMapGeometry, localTexture?: string) {
  const { root } = catalogMapModel(geometry, "enu", localTexture);
  const obstacles: T.Mesh[] = [];
  const batches = new Map<string, T.Mesh<T.BufferGeometry, T.MeshStandardMaterial>[]>();
  for (const child of root.children) {
    if (!(child instanceof T.Mesh) || child.userData.terrain) continue;
    child.updateMatrixWorld();
    child.geometry.computeBoundingBox();
    child.userData.bounds = child.geometry.boundingBox.clone().applyMatrix4(child.matrixWorld);
    obstacles.push(child);
    const key = child.material.color.getHexString();
    if (!batches.has(key)) batches.set(key, []);
    batches.get(key)!.push(child);
  }
  const scene = new T.Group();
  scene.add(root);
  const ground = root.children.find(child => child.userData.terrain) as T.Mesh<T.BoxGeometry, T.MeshStandardMaterial> | undefined;
  const photo = ground?.material.map;
  if (photo) photo.anisotropy = 4;
  const bounds = geometry.primitives.find(p => p.semantic === "terrain");
  for (const batch of batches.values()) {
    if (batch.length < 2) continue;
    const buffers = batch.map(mesh => {
      const buffer = mesh.geometry.index ? mesh.geometry.toNonIndexed() : mesh.geometry.clone();
      return buffer.applyMatrix4(mesh.matrixWorld);
    });
    const combined = mergeGeometries(buffers);
    buffers.forEach(buffer => buffer.dispose());
    if (!combined) continue;
    const surface = new T.Mesh(combined, batch[0].material);
    // Project only onto upward-facing surfaces. Vertical walls must not
    // stretch a single row of aerial photography across an entire facade.
    if (bounds && photo) {
      const pos = combined.getAttribute("position");
      const normal = combined.getAttribute("normal");
      const uv = combined.getAttribute("uv");
      const tint = new Float32Array(pos.count * 3);
      const foliage = Boolean(batch[0].material.color.g > batch[0].material.color.r);
      const white = new T.Color(0xffffff);
      const stone = new T.Color(0xe2ded5);
      const leaf = new T.Color(0x648361);
      for (let i = 0; i < pos.count; i++) {
        uv.setXY(i, 0.5 + (pos.getX(i) - bounds.center_x) / bounds.size_x,
          0.5 - (pos.getZ(i) + bounds.center_y) / bounds.size_y);
        const roof = normal.getY(i) > 0.9;
        const color = roof ? white : foliage ? leaf : stone;
        const shade = roof ? 1 : 0.58 + 0.42 * Math.min(1, Math.max(0, pos.getY(i)) / 12);
        tint.set([color.r * shade, color.g * shade, color.b * shade], i * 3);
      }
      combined.setAttribute("color", new T.BufferAttribute(tint, 3));
      surface.material.map = photo;
      surface.material.vertexColors = true;
      surface.material.color.set(0xffffff);
      surface.material.onBeforeCompile = shader => {
        shader.vertexShader = "varying float roof;\n" + shader.vertexShader.replace(
          "#include <beginnormal_vertex>", "#include <beginnormal_vertex>\nroof = step(0.9, normal.y);");
        shader.fragmentShader = "varying float roof;\n" + shader.fragmentShader.replace(
          "#include <map_fragment>",
          "diffuseColor.rgb *= mix(vec3(1.0), texture2D(map, vMapUv).rgb, 0.78 * roof);");
      };
    }
    surface.receiveShadow = true;
    surface.castShadow = true;
    scene.add(surface);
    for (const mesh of batch) mesh.visible = false;
  }
  return { scene, obstacles };
}

export function clearDistance(origin: T.Vector3, offset: T.Vector3, obstacles: T.Mesh[]) {
  const distance = offset.length();
  if (!obstacles.length || !distance) return distance;
  const ray = new T.Raycaster(origin, offset.clone().normalize(), 0.01, distance + 0.2);
  let result = distance;
  for (const mesh of obstacles) {
    if (mesh.userData.bounds && !ray.ray.intersectsBox(mesh.userData.bounds)) continue;
    const hit = ray.intersectObject(mesh, false)[0];
    if (hit) result = Math.min(result, Math.max(0, hit.distance - 0.18));
  }
  return result;
}

function routeLine(points: AutonomyVector3[]) {
  const line = new T.Line(new T.BufferGeometry().setFromPoints(
    points.map(p => enu(p.x, p.y, p.z))),
  new T.LineDashedMaterial({ color: 0x074a83, dashSize: 2, gapSize: 1, depthTest: false }));
  line.computeLineDistances();
  line.renderOrder = 2;
  return line;
}

export async function observerWorld(key: string, signal: AbortSignal, digest?: string) {
  if (import.meta.env.DEV && key === "haining" && digest) {
    const { GLTFLoader } = await import("three/examples/jsm/loaders/GLTFLoader.js");
    const response = await fetch("/__campus/observer.glb", { signal, cache: "no-store" });
    if (!response.ok) throw new Error("Local campus unavailable");
    const { scene } = await new GLTFLoader().parseAsync(await response.arrayBuffer(), "");
    if (signal.aborted || scene.userData.contentSha256 !== digest) {
      disposeScene(scene);
      throw new Error("Campus geometry differs from the active flight");
    }
    const obstacles: T.Mesh[] = [];
    scene.updateMatrixWorld(true);
    scene.traverse(object => {
      if (!(object instanceof T.Mesh)) return;
      // The local GLB only stores positions and UVs. Shadow normal bias
      // needs vertex normals even when the wall uses flat fragment normals.
      if (!object.geometry.getAttribute("normal")) object.geometry.computeVertexNormals();
      object.castShadow = object.receiveShadow = true;
      object.geometry.computeBoundingBox();
      object.userData.bounds = object.geometry.boundingBox!.clone().applyMatrix4(object.matrixWorld);
      if (object.material.map) object.material.map.anisotropy = 4;
      obstacles.push(object);
    });
    const { finishCampus, groundMap } = await import("./campus");
    const ground = await groundMap(digest, signal).catch(() => undefined);
    return { scene, obstacles, nearby: finishCampus(obstacles, ground) };
  }
  const geometry = await loadGeometry(key, signal);
  if (signal.aborted) throw new Error("Observer closed");
  return terrain(geometry);
}

// At small window sizes use the spare pixels for sub-pixel coverage, also
// on GPUs where the browser rejects MSAA. Never downsample a high-DPI panel.
export function facadeScale(width: number, height: number, native: number) {
  return Math.max(native, Math.min(2, Math.sqrt(1_650_000 / Math.max(1, width*height))));
}

// Keep the directional shadow grid fixed on the masonry while the chase
// camera moves. Rounding world X/Z alone would shear an oblique sun grid.
export function alignSun(target: T.Vector3, offset: T.Vector3, texel: number) {
  const across = new T.Vector3().crossVectors(Y, offset).normalize();
  const up = new T.Vector3().crossVectors(offset, across).normalize();
  for (const axis of [across, up]) {
    const p = target.dot(axis);
    target.addScaledVector(axis, Math.round(p / texel) * texel - p);
  }
  return target;
}

// The failing program is still in use by Three during this callback. Ask
// the owner to swap materials only after its render pass has completed.
export function watchSurface(renderer: T.WebGLRenderer, failed: () => void) {
  renderer.debug.onShaderError = (gl,program,vertex,fragment) => {
    const detail = gl.getShaderSource(fragment)?.includes("vec3 detail(vec3 color, vec2 atlas)");
    const foliage = gl.getShaderSource(vertex)?.includes("attribute vec4 leaf;");
    if (detail || foliage) failed();
    console.error("Observer shader error",gl.getProgramInfoLog(program),
      gl.getShaderInfoLog(vertex),gl.getShaderInfoLog(fragment));
  };
}

export function createObserver(canvas: HTMLCanvasElement, options: ObserverOptions) {
  // Keep multisampling on for building silhouettes and recessed edges.
  // Photo splats have their own pixel budget below.
  const renderer = new T.WebGLRenderer({
    canvas, antialias: true, powerPreference: "high-performance",
  });
  const scene = new T.Scene();
  const camera = new T.PerspectiveCamera(49, 1, 0.025, 6000);
  const controls = new OrbitControls(camera, canvas);
  controls.enabled = false;
  controls.minDistance = 0.5;
  controls.maxDistance = 1400;
  controls.maxPolarAngle = Math.PI / 2 - 0.008;
  controls.zoomSpeed = 0.72;
  controls.screenSpacePanning = false;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const buffer = new PoseBuffer();
  const body = new T.Group();
  const course = new Course();
  const layer = perceptionLayer(scene);
  let current: AgentCoreLiveTelemetry | undefined;
  let landscape: T.Object3D | undefined;
  let elevation = .31;
  const sun = new T.DirectionalLight(0xfff2dc, 2.15);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFSoftShadowMap;
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -20, right: 20, top: 20, bottom: -20, near: 1, far: 145 });
  sun.shadow.camera.updateProjectionMatrix();
  const texel = (sun.shadow.camera.right - sun.shadow.camera.left) / sun.shadow.mapSize.x;
  sun.shadow.normalBias = 0.018;
  sun.shadow.bias = -0.0002;
  scene.add(sun.target);
  scene.background = new T.Color(0xc7deec);
  const fog = new T.FogExp2(0xdde8ed, 0.0028);
  scene.fog = fog;
  scene.add(body, sun, new T.HemisphereLight(0xf3faff, 0x998675, 1.75));
  const grid = new T.GridHelper(1600, 320, 0x81929a, 0xb3c5cc);
  scene.add(grid);
  const marker = new T.Mesh(new T.ConeGeometry(0.18, 0.58, 8), new T.MeshStandardMaterial({ color: 0x116ca8 }));
  marker.rotation.z = -Math.PI / 2;
  marker.position.y = 0.17;
  body.add(marker);
  const sunOffset = new T.Vector3(31, 70, 26);
  const ring = new T.Mesh(new T.RingGeometry(0.65, 1, 36),
    new T.MeshBasicMaterial({ color: 0x0070bd, depthTest: false }));
  ring.rotation.x = -Math.PI / 2;
  ring.renderOrder = 3;
  scene.add(ring);
  const abort = new AbortController();
  let obstacles: T.Mesh[] = [];
  let nearby: ReturnType<typeof import("./campus").finishCampus> | undefined;
  let failedSurface = false;
  watchSurface(renderer, () => { if (nearby) failedSurface = true; });
  let span = 0.78;
  let center = new T.Vector3(0, 0.16, 0);
  let mode: View = "chase";
  let photo: Awaited<ReturnType<typeof loadStation>> | undefined;
  let photoRequest: AbortController | undefined;
  let origin: T.Vector3 | undefined;
  let pan = 0;
  let shift = 0;
  const photoSize = new T.Vector2();
  function station(view: View) {
    photoRequest?.abort();
    photo?.dispose();
    const reset = !!photo;
    photo = undefined;
    if (reset) resize();
    pan = shift = 0;
    if (view !== "belfry" && view !== "qier" && view !== "shore") return;
    const digest = options.mapDigest;
    if (!import.meta.env.DEV || options.map !== "haining" || !digest) {
      options.onPhoto?.("missing");
      return;
    }
    const controller = photoRequest = new AbortController();
    options.onPhoto?.("loading");
    void import("./splats").then(m => m.loadStation(view, digest, controller.signal))
      .then(result => {
        if (controller.signal.aborted) { result.dispose(); return; }
        photo = result;
        resize();
        options.onPhoto?.("ready");
        invalidate();
      }).catch(() => { if (!controller.signal.aborted) options.onPhoto?.("missing"); });
  }
  let switched = true;
  let route = routeLine(options.route);
  let routeKey = "";
  let extent = new T.Box3().setFromObject(route);
  scene.add(route);
  let lastTime = 0;
  let bearing = 0;
  let reach = 0;
  let travel = 0;
  let zoom = 1;
  let dirty = true;
  const invalidate = () => { dirty = true; };
  controls.addEventListener("change", invalidate);

  if (options.map) {
    void observerWorld(options.map, abort.signal, options.mapDigest)
      .then(world => {
        if (abort.signal.aborted) { disposeScene(world.scene); return; }
        if ("nearby" in world) {
          nearby = world.nearby;
          // Keep the near plane inside the 18 cm chase clearance. A wider
          // depth range wastes most of the precision on the first few cm.
          camera.near = .1;
          camera.updateProjectionMatrix();
          nearby?.light(renderer,sunOffset);
          // At grazing angles the PCF samples span more than one texel.
          // Offset the shadow lookup only, leaving the actual mesh in place.
          sun.shadow.normalBias = 1.55 * texel;
        }
        obstacles = world.obstacles;
        scene.add(world.scene);
        landscape = world.scene;
        layer.style(landscape, mode === "perception");
        grid.visible = false;
        options.onStatus("map", true);
        invalidate();
      })
      .catch(() => { if (!abort.signal.aborted) options.onStatus("map", false); });
  } else options.onStatus("map", false);

  if (options.aircraft) {
    void loadAircraft(options.aircraft).then(({ scene: model }) => {
      if (abort.signal.aborted) { disposeScene(model); return; }
      const bounds = new T.Box3().setFromObject(model);
      center = bounds.getCenter(new T.Vector3());
      const size = bounds.getSize(new T.Vector3());
      span = T.MathUtils.clamp(Math.max(size.x, size.y, size.z), 0.3, 6);
      marker.visible = false;
      model.traverse(object => { if (object instanceof T.Mesh) object.castShadow = true; });
      body.add(model);
      options.onStatus("aircraft", true);
      invalidate();
    }).catch(() => { if (!abort.signal.aborted) options.onStatus("aircraft", false); });
  } else options.onStatus("aircraft", false);

  function resize() {
    const { clientWidth: width, clientHeight: height } = canvas;
    if (!width || !height) return;
    const native = Math.min(window.devicePixelRatio || 1, 1.75);
    const campus = import.meta.env.DEV && options.map === "haining";
    const ratio = campus && !photo ? facadeScale(width,height,native) : native;
    renderer.setPixelRatio(ratio);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    invalidate();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  resize();

  function render(now: number) {
    const sensing = mode === "perception";
    const animate = !sensing && nearby && !reduced.matches && !photo && now - lastTime >= 50;
    if (document.hidden || (!dirty && !switched && !animate)) return;
    const pose = buffer.sample(now);
    if (!pose) return;
    const dt = T.MathUtils.clamp((now - lastTime) / 1000, 0, 0.1);
    lastTime = now;
    body.position.copy(pose.position);
    body.quaternion.copy(pose.rotation);
    const focus = center.clone().applyQuaternion(body.quaternion).add(body.position);
    ring.visible = mode === "overhead";
    route.visible = ring.visible || sensing;
    route.material.color.setHex(sensing ? 0x94adc1 : 0x074a83);
    route.material.depthTest = sensing;
    route.material.dashSize = sensing ? .32 : 2;
    route.material.gapSize = sensing ? .29 : 1;
    fog.density = mode === "overhead" ? 0 : sensing ? .021 : .0028;
    controls.enabled = mode === "free";
    const instant = switched || reduced.matches;
    const turn = course.heading - bearing;
    const delta = Math.atan2(Math.sin(turn), Math.cos(turn));
    bearing += instant ? delta : T.MathUtils.clamp(delta * damping(dt, .38), -dt*1.32, dt*1.32);
    const pitch = sensing ? .63 : .31;
    elevation += (pitch - elevation) * (instant ? 1 : damping(dt,.24));
    let limitForFrame = reach;
    const chase = sensing || mode === "chase" || mode === "belfry" || mode === "qier" || mode === "shore";
    if (chase) {
      const targetSpeed = reduced.matches || photo ? 0 : course.speed;
      travel = instant ? targetSpeed : T.MathUtils.lerp(travel, targetSpeed,
        damping(dt, targetSpeed > travel ? .65 : .42));
      const distance = span * Math.max(2.55, 3.2 / camera.aspect) * zoom *
        (1+2.75*(elevation-.31)) * (1 + .054 * travel);
      let offset = chaseOffset(bearing, distance, elevation);
      let limit = clearDistance(focus, offset, obstacles);
      // Pull in immediately at a wall. If that would put the lens inside the
      // airframe, try a higher viewing angle first. Ease back out in open air.
      if (limit < span * 1.15) {
        for (const elevation of [1.1, 3, 40]) {
          const high = chaseOffset(bearing, distance, elevation);
          const available = clearDistance(focus, high, obstacles);
          if (available > limit) { offset = high; limit = available; }
          if (available >= span * 1.15) break;
        }
      }
      limitForFrame = limit;
      reach = instant || limit < reach ? limit : T.MathUtils.lerp(reach, limit, damping(dt, 0.25));
      offset.setLength(Math.max(0.08, reach));
      camera.position.copy(focus).add(offset);
      camera.up.copy(Y);
      const lead = Math.min(travel * .25, reach * .16);
      camera.lookAt(focus.x + Math.sin(bearing)*lead, focus.y + reach * .117,
        focus.z - Math.cos(bearing)*lead);
    } else if (mode === "overhead") {
      extent.expandByPoint(focus);
      const size = extent.getSize(new T.Vector3());
      const target = extent.getCenter(new T.Vector3());
      const height = Math.max(16, size.z, size.x / camera.aspect) * 0.64 / Math.tan(camera.fov * radians / 2);
      const altitude = Math.max(55, extent.max.y) + height;
      camera.position.set(target.x, altitude, target.z);
      camera.up.set(0, 0, -1);
      camera.lookAt(target);
      ring.position.copy(focus);
      ring.scale.setScalar((altitude - focus.y) * 0.016);
    } else if (switched) {
      camera.up.copy(Y);
      controls.target.copy(focus);
      camera.position.copy(focus).add(chaseOffset(bearing - 0.75, span * 5, 0.62));
      controls.update();
    }
    switched = false;
    sun.target.position.copy(nearby && mode === "free" ? controls.target : focus);
    if (nearby) alignSun(sun.target.position, sunOffset, texel);
    sun.position.copy(sun.target.position).add(sunOffset);
    const expiring = sensing && current && layer.draw(current,body,focus,obstacles,now);
    if (!sensing) {
      nearby?.light(renderer,sunOffset);
      nearby?.(camera.position, reduced.matches ? 0 : now);
    }
    if (mode === "overhead" || sensing) nearby?.hideReflection();
    else nearby?.reflect(renderer, scene, camera);
    if (photo && origin) {
      shift = instant ? pan : T.MathUtils.lerp(shift, pan, damping(dt, 0.16));
      const p = pose.position;
      photo.draw(renderer, origin, new T.Vector3(p.x, -p.z, p.y), shift);
      renderer.getSize(photoSize);
      const { x, y } = photoSize;
      const w = Math.round(x * .31), h = Math.round(y * .31);
      renderer.setScissorTest(true);
      renderer.setViewport(x-w-12, 12, w, h);
      renderer.setScissor(x-w-12, 12, w, h);
      renderer.render(scene, camera);
      renderer.setScissorTest(false);
      renderer.setViewport(0, 0, x, y);
    } else renderer.render(scene, camera);
    // Three.js reports a link failure during a draw. Defer disposal until
    // that pass ends and request a retry even when the aircraft is paused.
    if (failedSurface && nearby) {
      nearby.fallback();
      nearby = undefined;
      failedSurface = false;
      dirty = true;
      return;
    }
    dirty = !!expiring || Math.abs(pitch-elevation) > .001 || buffer.moving(now) || (!!photo && Math.abs(shift - pan) > .001) || (chase &&
      (Math.abs(Math.sin(turn / 2)) > 0.0005 || Math.abs(reach - limitForFrame) > 0.001 ||
       (!reduced.matches && !photo && Math.abs(travel-course.speed) > .01)));
  }

  const visibility = () => {
    lastTime = 0;
    invalidate();
    renderer.setAnimationLoop(document.hidden ? null : render);
  };
  document.addEventListener("visibilitychange", visibility);
  visibility();
  return {
    setPose(value: AgentCoreLiveTelemetry) {
      const changedFlight = !!current && current.execution_id !== value.execution_id;
      const pose = measuredPose(value, changedFlight ? 0 : course.heading);
      if (!pose || poseInterval(current ?? null, value) <= 0) return;
      const restart = !current || current.execution_id !== value.execution_id;
      current = value;
      const reset = course.update(pose.position,pose.stamp,pose.bearing,value.execution_id,
        value.phase === "ACTION" || value.phase === "CHECKPOINT");
      if (restart) switched = true;
      layer.record(pose.position,restart,reset && !restart);
      buffer.push(value, performance.now());
      if (restart) {
        const p = pose.position;
        origin = new T.Vector3(p.x, -p.z, p.y);
      }
      // A new execution may not have published its route yet. Never show the
      // previous mission or use its bounds for the new overhead view.
      const provided = value.route_points_m;
      const points = Array.isArray(provided) && provided.every(finite3) ? provided
        : changedFlight ? [] : undefined;
      if (points) {
        if (changedFlight) routeKey = "";
        const key = JSON.stringify(points);
        if (key !== routeKey) {
          routeKey = key;
          scene.remove(route);
          disposeScene(route);
          route = routeLine(points.map(([x, y, z]) => ({ x, y, z })));
          extent = new T.Box3().setFromObject(route);
          scene.add(route);
        }
      }
      invalidate();
    },
    setView(view: View) {
      if (view === mode) return;
      station(view);
      const sensing = view === "perception";
      if (sensing !== (mode === "perception")) {
        layer.style(landscape,sensing);
        (scene.background as T.Color).setHex(sensing ? 0x1b3048 : 0xc7deec);
        fog.color.setHex(sensing ? 0x1b3048 : 0xdde8ed);
        grid.visible = !landscape;
      }
      switched = !((sensing && mode === "chase") || (mode === "perception" && view === "chase"));
      mode = view;
      invalidate();
    },
    act(action: Action) {
      if (action === "reset") { zoom = 1; switched = true; pan = 0; }
      else if (photo && (action === "left" || action === "right")) {
        pan = T.MathUtils.clamp(pan + (action === "left" ? -.12 : .12), -.8, .8);
      }
      else if (mode === "free") {
        const orbit = new T.Spherical().setFromVector3(camera.position.clone().sub(controls.target));
        if (action === "left") orbit.theta -= 0.24;
        if (action === "right") orbit.theta += 0.24;
        if (action === "up") orbit.phi -= 0.16;
        if (action === "down") orbit.phi += 0.16;
        if (action === "closer") orbit.radius *= 0.8;
        if (action === "farther") orbit.radius *= 1.25;
        orbit.phi = T.MathUtils.clamp(orbit.phi, 0.02, Math.PI / 2 - 0.008);
        camera.position.setFromSpherical(orbit).add(controls.target);
        controls.update();
      } else if (mode === "chase" || mode === "perception") {
        zoom = T.MathUtils.clamp(zoom * (action === "closer" ? 0.8 : 1.25), 0.65, 3);
      }
      invalidate();
    },
    dispose() {
      photoRequest?.abort();
      photo?.dispose();
      abort.abort();
      observer.disconnect();
      document.removeEventListener("visibilitychange", visibility);
      renderer.setAnimationLoop(null);
      controls.dispose();
      layer.dispose();
      sun.shadow.dispose();
      grid.geometry.dispose();
      grid.material.dispose();
      disposeScene(scene);
      renderer.dispose();
    },
  };
}
