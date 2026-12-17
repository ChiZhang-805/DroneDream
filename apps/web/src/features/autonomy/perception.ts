import * as T from "three";
import type { AgentCoreLiveTelemetry, FlightPerception } from "./agentCore";
import { bodyFrame, forecast, fresh, movingTracks, sourceTime } from "./live";

const finite = (v: number[]) => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
const world = ([e,n,u]: number[]) => new T.Vector3(e,u,-n);
const cap = (points: number[][], count: number) =>
  Array.isArray(points) && points.length <= count && points.every(finite) ? points : [];

// Bearing follows displacement, never stationary yaw. Measure across several samples
// so a centimetre of position noise during a camera action cannot spin the spectator.
export class Course {
  private origin?: T.Vector3;
  private stamp = 0;
  private previous = 0;
  private execution?: string;
  heading = 0;
  speed = 0;

  update(p: T.Vector3, stamp: number, heading: number, execution?: string, inspecting = false) {
    const reset = !this.origin || execution !== this.execution || stamp < this.previous ||
      stamp - this.previous > 600 || p.distanceTo(this.origin) > 20;
    if (reset) {
      // A telemetry pause cuts the trail, but does not turn the spectator
      // with a hovering camera on the same flight.
      if (!this.origin || execution !== this.execution || stamp < this.previous ||
          p.distanceTo(this.origin) > 20) this.heading = heading;
      this.execution = execution;
    } else if (stamp === this.previous) return false;
    this.previous = stamp;
    const d = this.origin ? p.clone().sub(this.origin) : new T.Vector3();
    const dt = stamp - this.stamp;
    if (reset || inspecting) this.speed = 0;
    if (!reset && dt < 180) return false;
    const groundSpeed = reset ? 0 : Math.hypot(d.x,d.z) * 1000 / dt;
    if (groundSpeed >= 15) {
      // A position reset must not turn the spectator towards the correction.
      this.origin = p.clone();
      this.stamp = stamp;
      this.speed = 0;
      return true;
    }
    // Keep stops and yaw-only inspection steady. A map correction cannot
    // make the camera surge by one whole vehicle length in a single frame.
    if (!inspecting) this.speed = groundSpeed > .24 ? Math.min(6,groundSpeed) : 0;
    if (!reset && Math.hypot(d.x,d.z) > Math.max(inspecting ? .16 : .055, dt * (inspecting ? .00048 : .00022))) {
      const next = Math.atan2(d.x,-d.z);
      // Settling can briefly reverse the velocity. Require a sustained
      // retreat before orbiting to the other side of the aircraft.
      if (Math.cos(next-this.heading) < -.45 && Math.hypot(d.x,d.z) < .48) {
        if (dt < 1800) return false;
      } else this.heading = next;
    } else if (!reset && dt < 500) return false;
    this.origin = p.clone();
    this.stamp = stamp;
    return reset;
  }
}

// Share existing, registered world geometry. No second map or per-frame mesh copies.
export function perceptionLayer(scene: T.Scene) {
  const group = new T.Group();
  group.visible = false;
  scene.add(group);
  const original = new Map<T.Mesh, T.Material | T.Material[]>();
  const hidden: T.Mesh[] = [];
  const slate = new T.MeshStandardMaterial({color:0x425773, flatShading:true, roughness:1, side:T.DoubleSide});
  const land = new T.MeshStandardMaterial({color:0x263b50, flatShading:true, side:T.DoubleSide});
  // Preserve fine pavement and facade variation without reusing photographic colours.
  slate.onBeforeCompile = shader => {
    shader.vertexShader = "varying vec3 at;\n" + shader.vertexShader.replace("#include <begin_vertex>",
      "#include <begin_vertex>\nat=(modelMatrix*vec4(transformed,1.)).xyz;");
    shader.fragmentShader = "varying vec3 at;\n" + shader.fragmentShader.replace("#include <color_fragment>", `
      #include <color_fragment>
      float grade=smoothstep(-.15,1.8,at.y);
      diffuseColor.rgb*=mix(.46,1.,grade);
      #ifdef USE_MAP
        vec3 ink = texture2D(map,vMapUv).rgb;
        float tone = sqrt(dot(ink,vec3(.25,.6,.15)));
        float tree = smoothstep(.015,.07,ink.g-max(ink.r,ink.b));
        float glass = smoothstep(.04,.22,ink.b-ink.r);
        diffuseColor.rgb = diffuse * mix(.45,1.,grade) * (.47+tone*1.12)
          * mix(vec3(1.),vec3(.54,1.17,.89),tree)
          * mix(vec3(1.),vec3(.76,1.19,1.5),glass);
      #endif
    `);
  };
  function style(root: T.Object3D | undefined, active: boolean) {
    group.visible = active;
    if (!active) {
      original.forEach((m,o) => {o.material=m;});
      for (const mesh of hidden) mesh.visible = true;
      original.clear(); hidden.length = 0;
    } else root?.traverse(mesh => {
      if (!(mesh instanceof T.Mesh) || !mesh.visible || original.has(mesh)) return;
      if (mesh.material instanceof T.ShaderMaterial || mesh.geometry.getAttribute("leaf")) {
        hidden.push(mesh); mesh.visible = false; return;
      }
      if (!slate.map && mesh.geometry.getAttribute("opening") && mesh.material.map) {
        slate.map = mesh.material.map;
        slate.needsUpdate = true;
      }
      original.set(mesh, mesh.material);
      mesh.material = mesh.userData.terrain ? land : slate;
    });
  }

  // A short optical footprint shows pointing direction only, never visibility past a wall.
  const fan = new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({
    color:0xffdea0,opacity:.19,transparent:true,depthWrite:false,side:T.DoubleSide,
  }));
  fan.geometry.setAttribute("position",new T.Float32BufferAttribute([0,0,0, 1,0,-1, 1,0,1],3));
  fan.visible=false;
  group.add(fan);
  const trail: T.Vector3[] = [];
  const gaps = new WeakSet<T.Vector3>();
  // Cylinders avoid platform-dependent 1 px WebGL line widths at oblique angles.
  const makeStrip = (color: number, opacity: number, width: number, size: number) => {
    const mesh = new T.InstancedMesh(new T.CylinderGeometry(width,width,1,8,1,true),
      new T.MeshBasicMaterial({color, transparent:true, opacity, depthWrite:false}), size);
    mesh.frustumCulled = false; mesh.count = 0;
    const temp = new T.Object3D(), axis = new T.Vector3(0,1,0);
    group.add(mesh);
    return (points:T.Vector3[]) => {
      mesh.count = 0;
      for (let i=1;i<points.length && mesh.count<size;i++) {
        const start = points[i-1], end = points[i], delta = end.clone().sub(start);
        if (gaps.has(end)) continue;
        const distance = delta.length();
        if (distance < .001 || distance > 20) continue;
        temp.position.lerpVectors(start,end,.5);
        temp.scale.y=distance+.003;
        temp.quaternion.setFromUnitVectors(axis,delta.normalize());
        temp.updateMatrix();
        mesh.setMatrixAt(mesh.count++,temp.matrix);
      }
      mesh.instanceMatrix.needsUpdate = true;
    };
  };
  const history = makeStrip(0x60aaff,.76,.021,160);
  const future = makeStrip(0x51f4c2,.96,.032,25);
  const motion = makeStrip(0xffac53,.85,.024,12);
  const plumb = makeStrip(0xc7d9eb,.47,.009,1);
  const dots = (color:number, radius:number, n:number) => {
    const mesh = new T.InstancedMesh(new T.SphereGeometry(radius,8,6),
      new T.MeshBasicMaterial({color}),n);
    mesh.count=0; mesh.frustumCulled=false;
    group.add(mesh);
    const matrix = new T.Matrix4();
    return (points:number[][]) => {
      mesh.count=0;
      for (const v of cap(points,n)) mesh.setMatrixAt(mesh.count++,matrix.makeTranslation(world(v)));
      mesh.instanceMatrix.needsUpdate=true;
    };
  };
  const hits=dots(0x8ad9e8,.047,96), tracks=dots(0xffbb60,.19,12);
  const ground = new T.Mesh(new T.RingGeometry(.26,.3,40),
    new T.MeshBasicMaterial({color:0xa3d3ff,transparent:true,opacity:.85,side:T.DoubleSide}));
  ground.rotation.x=-Math.PI/2; ground.visible=false;
  group.add(ground);
  const ray = new T.Raycaster(new T.Vector3(),new T.Vector3(0,-1,0),.02,150);
  let previous: FlightPerception | undefined;
  let expiry=0, nextSurface=0;
  return {
    style,
    record(position:T.Vector3, restart:boolean, gap=false) {
      if (restart) {trail.length=0; nextSurface=0;}
      if (gap || !trail.length || position.distanceToSquared(trail[trail.length-1])>.0144) {
        const point = position.clone();
        if (gap) gaps.add(point);
        trail.push(point);
        if (trail.length>160) trail.shift();
        history(trail);
      }
    },
    draw(pose:AgentCoreLiveTelemetry, body:T.Group, focus:T.Vector3, obstacles:T.Mesh[], now:number) {
      const time = sourceTime(pose);
      const mount = pose.rgb_mount, q=mount?.orientation_wxyz;
      fan.visible = false;
      if (mount && finite(mount.position_m) && Array.isArray(q) && q.length===4 &&
          q.every(Number.isFinite) && Math.abs(Math.hypot(...q)-1)<.001 &&
          Number.isFinite(mount.fov) && mount.fov>0 && mount.fov<Math.PI &&
          bodyFrame(pose.body_rotation_enu) &&
          time >= pose.updated_at_unix_ms && time-pose.updated_at_unix_ms<550) {
        fan.visible=true;
        fan.position.copy(world(mount.position_m)).applyQuaternion(body.quaternion).add(body.position);
        fan.quaternion.set(q[1],q[3],-q[2],q[0]).premultiply(body.quaternion);
        const reach = pose.phase==="ACTION" ? 2.7 : 1.4;
        fan.scale.set(reach,1,reach*Math.tan(.5*mount.fov));
      }
      const view=pose.perception;
      if (view !== previous || (expiry && time >= expiry) || (!expiry && fresh(view,time))) {
        previous=view;
        const valid=view && fresh(view,time);
        const path=forecast(view,time);
        future(path.length ? [focus,...path.map(world)] : []);
        hits(valid ? view.hits : []);
        const tracked = movingTracks(view,time);
        tracks(valid ? view.motion ? tracked.map(t=>t.origin) : view.tracks : []);
        const arrows: T.Vector3[] = [];
        for (const t of tracked) {
          const start = world(t.origin), velocity = world(t.velocity);
          if (velocity.length()<.05) continue;
          gaps.add(start);
          // The producer subtracts the object's age at exposure. Keep the
          // measured origin and draw only the remaining supported distance.
          const horizon = (t.until - view!.depth_stamp!) / 1000;
          arrows.push(start,start.clone().addScaledVector(velocity,horizon));
        }
        motion(arrows);
        expiry=valid ? Math.min(view.depth_stamp!+550,view.stamp+550,
          path.length?view.until:Infinity,...tracked.map(t=>t.until)) : 0;
      }
      if (now >= nextSurface) {
        nextSurface=now+105;
        ray.ray.origin.copy(focus);
        let nearest=Infinity;
        for(const mesh of obstacles) {
          if (mesh.userData.bounds && !ray.ray.intersectsBox(mesh.userData.bounds)) continue;
          const hit=ray.intersectObject(mesh,false)[0];
          if(hit) nearest=Math.min(nearest,hit.distance);
        }
        ground.visible=Number.isFinite(nearest);
        if (ground.visible) ground.position.set(focus.x,focus.y-nearest+.025,focus.z);
        plumb(ground.visible ? [focus,ground.position] : []);
      }
      return expiry>0 || fan.visible;
    },
    dispose() {
      style(undefined,false);
      group.traverse(o=>{if(o instanceof T.InstancedMesh)o.dispose();});
      slate.dispose();land.dispose();
    },
  };
}
