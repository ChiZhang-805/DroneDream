import { Group, InstancedMesh, Matrix4, Scene, Box3, BoxGeometry, BufferGeometry, Float32BufferAttribute, Mesh, MeshStandardMaterial, PerspectiveCamera, Texture, Vector3 } from "three";
import { describe, expect, it, vi } from "vitest";

import type { AgentCoreLiveTelemetry } from "./agentCore";
import { finishCampus, groundMap, lakeCamera, openings, sunCamera } from "./campus";
import { bodyFrame, forecast, fresh, mapSignal, navigationSample, measuredRoute, movingTracks, hasObserver } from "./live";
import { Course, perceptionLayer } from "./perception";
import { alignSun, blendPose, chaseOffset, clearDistance, facadeScale, measuredPose, PoseBuffer } from "./observer";
import { stationFraction, unpack } from "./splats";

describe("campus rendering", () => {
  it("covers every campus corner and the tower in the fixed shadow pass", () => {
    const direction = new Vector3(31,70,26);
    const bounds = new Box3(new Vector3(-790,-.35,-583),new Vector3(557,57,795));
    const camera = sunCamera(bounds,direction);
    expect(camera.near).toBeGreaterThan(0);
    expect(camera.getWorldDirection(new Vector3()).dot(direction.clone().normalize())).toBeCloseTo(-1);
    for (const x of [-790,557]) for (const y of [-.35,57]) for (const z of [-583,795]) {
      const corner = new Vector3(x,y,z).project(camera);
      expect(Math.max(...corner.toArray().map(Math.abs))).toBeLessThan(1);
    }
  });

  it("locks masonry shadows to whole light-space pixels as the camera moves", () => {
    const sun = new Vector3(31,70,26);
    const across = new Vector3(26,0,-31).normalize();
    const up = new Vector3().crossVectors(sun,across).normalize();
    const step = 40/1024;
    const origin = new Vector3(-201,7.1,38);
    const snapped = alignSun(origin.clone(),sun,step);
    expect(snapped.dot(sun)).toBeCloseTo(origin.dot(sun),8);
    for (const axis of [across, up]) {
      const pixel = snapped.dot(axis)/step;
      expect(pixel).toBeCloseTo(Math.round(pixel),8);
      const small = snapped.clone().addScaledVector(axis,step*.49);
      expect(alignSun(small,sun,step).distanceTo(snapped)).toBeLessThan(1e-8);
      const next = snapped.clone().addScaledVector(axis,step*.51);
      expect(alignSun(next,sun,step).distanceTo(snapped)).toBeCloseTo(step,8);
    }
  });

  it("keeps the same room on both triangles and at tile boundaries", () => {
    const make = openings({"college-pane-2":[100.5,200.5,300.5,400.5]});
    const corners = [[100.5,400.5],[300.5,400.5],[300.5,200.5],[100.5,200.5]];
    const mesh = new BufferGeometry();
    mesh.setAttribute("position",new Float32BufferAttribute([4,3,1, 7,3,2, 7,6,2, 4,6,1],3));
    mesh.setAttribute("uv",new Float32BufferAttribute(corners.flatMap(([x,y])=>[x/6144,y/4096]),2));
    mesh.setIndex([0,1,2]);
    const first=make(mesh);
    mesh.setIndex([0,2,3]);
    const second=make(mesh);
    expect([first.getX(1),first.getY(1),first.getZ(1)]).toEqual([1,0,1]);
    expect([second.getX(3),second.getY(3),second.getZ(3)]).toEqual([0,1,1]);
    expect(first.getW(1)).toBe(second.getW(3));
    for (const name of ["reading", "reading-0", "reading-8"]) {
      const reading = openings({[name]:[100.5,200.5,300.5,400.5]});
      const stone = reading(mesh);
      mesh.setIndex([0,1,2]);
      const other = reading(mesh);
      mesh.setIndex([0,2,3]);
      expect(stone.getY(3)).toBeCloseTo(Math.hypot(3,1),6);
      expect(stone.getY(3)).toBe(other.getY(1));
      expect(stone.getZ(3)).toBe(8);
      expect(stone.getW(3)).toBe(second.getW(3));
    }
    expect(openings({"hall-glass":[100.5,200.5,300.5,400.5]})(mesh).getZ(3)).toBe(9);
    const finishes = {"academic-pane-0":.75, "limestone-pane-3":1.25, doors:10,
      portal:12, arcade:13, shop:14, lobby:15, screen:16, clay:17, gable:20, roof:22};
    for (const [name,kind] of Object.entries(finishes)) {
      const bind = openings({[name]:[100.5,200.5,300.5,400.5]});
      expect(bind(mesh).getZ(3)).toBe(kind);
      mesh.setIndex([0,1,2]);
      expect(bind(mesh).getZ(1)).toBe(kind);
      mesh.setIndex([0,2,3]);
    }
    expect(openings({academic:[0,0,7000,1]})(mesh).getZ(0)).toBe(0);
    mesh.getAttribute("uv").setXY(3,.5,.5);
    expect(make(mesh).getZ(0)).toBe(0);
  });
  it("binds cropped stone strips without leaking across adjacent materials", () => {
    const stone = openings({ashlar:[100.5,200.5,300.5,400.5]});
    const mesh = new BufferGeometry();
    mesh.setAttribute("position",new Float32BufferAttribute([1,0,0, 2,0,0, 1,3,0],3));
    mesh.setAttribute("uv",new Float32BufferAttribute(
      [111,211, 280,211, 111,392].map((n,i)=>n/(i%2?4096:6144)),2));
    mesh.setIndex([0,1,2]);
    expect(stone(mesh).getZ(2)).toBe(11);
    const walls = openings({academic:[100.5,200.5,300.5,400.5],limestone:[301.5,200.5,501.5,400.5]});
    expect(walls(mesh).getZ(1)).toBe(4);
    mesh.getAttribute("uv").setX(1,301.5/6144);
    expect(walls(mesh).getZ(0)).toBe(0);
    mesh.getAttribute("uv").setX(0,309/6144).setX(2,325/6144);
    expect(walls(mesh).getZ(1)).toBe(6);
    mesh.getAttribute("uv").setX(0,111/6144).setX(1,280/6144).setX(2,111/6144);
    mesh.getAttribute("uv").setY(2,402/4096);
    expect(stone(mesh).getZ(0)).toBe(0);
  });

  it("supersamples small windows within the pixel budget", () => {
    expect(facadeScale(640,360,1)).toBe(2);
    expect(facadeScale(1280,720,1)**2*1280*720).toBeCloseTo(1_650_000);
    expect(facadeScale(1920,1080,1.5)).toBe(1.5);
  });
  it("reflects only the observer across the measured water plane", () => {
    const camera=new PerspectiveCamera(58,1.6);
    camera.position.set(-30,7,85);
    camera.lookAt(0,2,63);
    const reflected=new PerspectiveCamera();
    lakeCamera(camera,reflected);
    expect(reflected.position.y).toBeCloseTo(-7.052);
    const forward=camera.getWorldDirection(new Vector3());
    forward.y*=-1;
    expect(reflected.getWorldDirection(new Vector3()).distanceTo(forward)).toBeLessThan(1e-6);
    expect(camera.position.y).toBe(7);
  });
});

describe("registered photo stations", () => {
  it("limits movement to the photographed baseline, with no drift from perpendicular motion", () => {
    const p = new Vector3(15, 4, 2);
    const baseline = new Vector3(0, 10, 0);
    expect(stationFraction(p, new Vector3(-8, 4, 20), baseline, 0)).toBe(.5);
    expect(stationFraction(p, new Vector3(15, 6, 2), baseline, .1)).toBeCloseTo(.8);
    expect(stationFraction(p, new Vector3(15, -30, 2), baseline, 0)).toBe(.08);
    expect(stationFraction(p, new Vector3(15, 400, 2), baseline, 0)).toBe(.92);
    expect(stationFraction(p, p, new Vector3(), .1)).toBe(.6);
  });

  it("does not apply a surface map in another frame, on a stale digest or after cancellation", async () => {
    const bytes = new Uint8Array([6,2,9]).buffer;
    const data = { width:4096, height:4096, close:vi.fn() };
    const decode = vi.fn().mockResolvedValue(data);
    const hash = new Uint8Array(32);
    const index = {
      map:"wrong", frame:"gazebo-enu", purpose:"local-observer-only",
      ground:{bounds:[-790,-795,557,583], sha256:"bad"},
    };
    const get = vi.fn(async () => ({ok:true,json:async () => index,arrayBuffer:async () => bytes}));
    vi.stubGlobal("fetch",get);
    vi.stubGlobal("crypto",{subtle:{digest:async () => hash}});
    vi.stubGlobal("createImageBitmap",decode);
    const controller = new AbortController();
    try {
      const load = () => groundMap("active", controller.signal);
      expect(await load()).toBeUndefined();
      expect(get).toHaveBeenCalledTimes(1);
      index.map = "active";
      index.ground.bounds[0]++;
      expect(await load()).toBeUndefined();
      expect(get).toHaveBeenCalledTimes(2);
      index.ground.bounds[0]--;
      expect(await load()).toBeUndefined();
      expect(decode).not.toHaveBeenCalled();
      index.ground.sha256 = "00".repeat(32);
      const loaded = await load();
      expect(loaded?.flipY).toBe(false);
      loaded?.dispose();
      expect(data.close).toHaveBeenCalledOnce();
      controller.abort();
      expect(await load()).toBeUndefined();
      expect(decode).toHaveBeenCalledOnce();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("adds deterministic leaves near a distant camera and releases them without moving the surface", () => {
    const geometry = new BufferGeometry();
    const vertices = [320, 6, 160, 321, 6, 160, 320, 7, 160];
    geometry.setAttribute("position", new Float32BufferAttribute(vertices, 3));
    geometry.setAttribute("uv", new Float32BufferAttribute(
      [1050,3622,1132,3622,1050,3687].map((v,i) => v / (i%2 ? 4096 : 6144)), 2));
    geometry.setIndex([0,1,2]);
    geometry.computeBoundingBox();
    const map = new Texture();
    map.image = { width: 6144, height: 4096 };
    const tile = new Mesh(geometry, new MeshStandardMaterial({ map }));
    const near = new Vector3(320, 5, 160);
    const original = tile.material.onBeforeCompile;
    const update = finishCampus([tile]);
    update(new Vector3());
    expect(tile.children).toHaveLength(0);
    update(near);
    const first = tile.children[0] as Mesh;
    const stems = first.geometry.getAttribute("leaf").array;
    expect(stems.length).toBeGreaterThan(0);
    let disposed = false;
    first.geometry.addEventListener("dispose", () => { disposed = true; });
    update(new Vector3());
    expect(disposed).toBe(true);
    expect(tile.children).toHaveLength(0);
    update(near);
    expect((tile.children[0] as Mesh).geometry.getAttribute("leaf").array).toEqual(stems);
    expect(Array.from(geometry.getAttribute("position").array)).toEqual(vertices);
    expect(tile.material.onBeforeCompile).not.toBe(original);
    update.fallback();
    update.fallback();
    update(new Vector3());
    update(near);
    expect(tile.children).toHaveLength(0);
    expect(tile.material.onBeforeCompile).toBe(original);
    expect(tile.material.map).toBe(map);
    geometry.dispose();
    tile.material.dispose();
    map.dispose();
  });

  it("rejects truncated payloads and unbounded point counts before allocating GPU data", () => {
    for (const count of [0, 1, 300001, NaN]) {
      expect(() => unpack(new ArrayBuffer(4), count)).toThrow(/Unsupported/);
    }
  });
});

function sample(east = 0, heading = 0, stamp = 100): AgentCoreLiveTelemetry {
  return {
    schema_version: "dronedream.live-telemetry.v1", mode: "simulation", coordinate_frame: "gazebo-enu",
    east_m: east, north_m: 7, up_m: 3, body_heading_deg: heading, updated_at_unix_ms: stamp,
  };
}

describe("simulation observer", () => {
  it("rejects partial routes without drawing a shortcut or accepting a hardware feed", () => {
    expect(measuredRoute([[0, 0, 0], null, [0, 0, 4]])).toBe(false);
    expect(measuredRoute([[0, 0, 0], [0, NaN, 4]])).toBe(false);
    expect(measuredRoute([[0, 0, 0], [0, 3, 4]])).toBe(true);
    expect(hasObserver([{ mode: "hardware", kind: "gps", id: "gps", label: "GPS",
      ready: true, transport: "agent-core-telemetry" }])).toBe(false);
  });

  it("keeps north at -Z and east at +X with the lens above and behind", () => {
    const north = measuredPose(sample(2))!;
    expect(north.position.toArray()).toEqual([2, 3, -7]);
    expect(new Vector3(1, 0, 0).applyQuaternion(north.rotation).z).toBeCloseTo(-1);
    const offset = chaseOffset(north.bearing, 3);
    expect(offset.z).toBeGreaterThan(0);
    expect(offset.y).toBeGreaterThan(0);
    expect(offset.length()).toBeCloseTo(3);
    expect(chaseOffset(measuredPose(sample(0, 90))!.bearing, 4).x).toBeLessThan(0);
    expect(chaseOffset(Math.PI, 3).z).toBeLessThan(0);
  });

  it("shares one proper body frame for the model and its camera", () => {
    expect(bodyFrame([[0,-1,0],[1,0,0],[0,0,1]])).toBe(true);
    for (const axes of [
      [[1,0,0],[0,1,0],[0,0,-1]], [[2,0,0],[0,.5,0],[0,0,1]],
      [[1,.03,0],[0,1,0],[0,0,1]], [[1,0,0],[0,1,0],[NaN,0,1]],
    ]) {
      expect(bodyFrame(axes)).toBe(false);
      const result = measuredPose({...sample(),body_rotation_enu:axes})!;
      expect(result.rotation.angleTo(measuredPose(sample())!.rotation)).toBeCloseTo(0);
    }
  });

  it("does not mistake a localization jump for a turn onto a side street", () => {
    const course = new Course();
    course.update(new Vector3(),0,0);
    expect(course.update(new Vector3(4,0,0),200,0)).toBe(true);
    expect(course.heading).toBe(0);
    expect(course.speed).toBe(0);
    expect(course.update(new Vector3(4,0,-.2),400,0)).toBe(false);
    expect(course.speed).toBeCloseTo(1);
  });

  it("rotates the model about its actual centre without rolling the lens", () => {
    const value = sample(2, 90);
    value.body_rotation_enu = [[1, 0, 0], [0, 0, -1], [0, 1, 0]];
    value.collision_center_model_m = [0, 0, 0.25];
    const pose = measuredPose(value)!;
    const centre = new Vector3(0, 0.25, 0).applyQuaternion(pose.rotation).add(pose.position);
    expect(centre.distanceTo(new Vector3(2, 3.25, -7))).toBeCloseTo(0);
    expect(pose.position.z).toBeCloseTo(-7.25);
    expect(chaseOffset(pose.bearing, 2).z).toBeCloseTo(0);
  });

  it("uses the short arc across north and keeps the last bearing at vertical attitudes", () => {
    const start = measuredPose(sample(0, 359))!;
    const end = measuredPose(sample(0, 1))!;
    expect(Math.cos(blendPose(start, end, 0.5).bearing)).toBeCloseTo(1);
    expect(measuredPose({ ...sample(), body_heading_deg: null }, 1.3)?.bearing).toBe(1.3);
  });

  it("interpolates only measured samples, freezes on loss and cuts on a discontinuity", () => {
    const buffer = new PoseBuffer();
    expect(buffer.sample(0)).toBeUndefined();
    buffer.push(sample(), 100);
    buffer.push(sample(4, 0, 200), 200);
    buffer.push(sample(30, 0, 199), 220);
    expect(buffer.sample(250)?.position.x).toBeCloseTo(2);
    expect(buffer.sample(900)?.position.x).toBeCloseTo(4);
    buffer.push(sample(100, 0, 300), 1000);
    expect(buffer.sample(1000)?.position.x).toBe(100);
  });

  it("uses measured scene time across forward and backward guest clock steps", () => {
    const buffer = new PoseBuffer();
    const frame = (x: number, utc: number, ms: number) =>
      ({ ...sample(x, 0, utc), simulation_time_ns: ms * 1e6 });
    buffer.push(frame(0, 1000, 0), 0);
    buffer.push(frame(2, 4000, 100), 100);
    expect(buffer.sample(150)?.position.x).toBeCloseTo(1);
    buffer.push(frame(4, 1200, 200), 200);
    buffer.push(frame(12, 4200, 150), 210);
    buffer.push(frame(13, 4300, 200), 220);
    expect(buffer.sample(250)?.position.x).toBeCloseTo(3);
    expect(buffer.sample(300)?.position.x).toBeCloseTo(4);
    buffer.push(frame(7, 1400, 300), 1050);
    expect(buffer.sample(1050)?.position.x).toBe(7);
    buffer.push(sample(9, 0, 1500), 1150);
    expect(buffer.sample(1150)?.position.x).toBe(9);
    buffer.push(frame(10, 1600, 400), 1250);
    expect(buffer.sample(1250)?.position.x).toBe(10);
  });

  it("keeps a measured corner when two telemetry responses arrive together", () => {
    const buffer = new PoseBuffer();
    buffer.push(sample(0, 0, 100), 100);
    buffer.push(sample(1, 0, 180), 180);
    buffer.push({ ...sample(1, 90, 260), north_m: 9 }, 210);
    expect(buffer.sample(260)?.position.toArray()).toEqual([1, 3, -7]);
    expect(buffer.sample(300)?.position.z).toBeCloseTo(-8);
    expect(buffer.sample(370)?.position.z).toBe(-9);
    expect(buffer.moving(370)).toBe(false);
  });

  it("cuts to a new mission even if it starts with an older clock", () => {
    const buffer = new PoseBuffer();
    buffer.push({ ...sample(8, 250, 1000), execution_id: "a" }, 100);
    buffer.push({ ...sample(2, 0, 300), execution_id: "b" }, 130);
    expect(buffer.sample(130)?.position.x).toBe(2);
    buffer.push({ ...sample(5, 0, 970), execution_id: "b" }, 145);
    expect(buffer.sample(145)?.position.x).toBe(5);
  });

  it("tracks takeoff, cruise, return and landing without requiring a route", () => {
    const buffer = new PoseBuffer();
    for (const [i, up] of [0, 4, 8, 8, 4, 0].entries()) {
      const now = (i + 1) * 100;
      buffer.push({ ...sample(i <= 2 ? i : 5 - i, i <= 2 ? 90 : 270, now), up_m: up }, now);
      expect(buffer.sample(now + 100)?.position.y).toBe(up);
    }
    expect(buffer.sample(2000)?.position.x).toBe(0);
  });

  it("shortens the sight line before a wall but ignores an obstacle behind the lens", () => {
    const wall = new Mesh(new BoxGeometry(2, 2, 0.2));
    wall.position.z = 2;
    wall.updateMatrixWorld();
    expect(clearDistance(new Vector3(), new Vector3(0, 0, 4), [wall])).toBeCloseTo(1.72);
    expect(clearDistance(new Vector3(), new Vector3(0, 0, 1), [wall])).toBe(1);
    wall.geometry.dispose();
    [wall.material].flat().forEach(material => material.dispose());
  });

  it("never turns physical GPS, incomplete data or invalid altitude into simulation positions", () => {
    expect(measuredPose({ ...sample(), mode: "hardware" })).toBeNull();
    expect(measuredPose({ ...sample(), coordinate_frame: "wgs84" })).toBeNull();
    expect(measuredPose({ ...sample(), north_m: undefined })).toBeNull();
    expect(measuredPose({ ...sample(), up_m: NaN })).toBeNull();
  });
});

describe("perception and chase", () => {
  it("frames real horizontal travel and resets on inspection, gaps and pose jumps", () => {
    const course = new Course();
    const update = (stamp:number,east:number,inspect=false) =>
      course.update(new Vector3(east,12,0), stamp, 0, "leg", inspect);
    update(100,0);
    update(300,1);
    expect(course.speed).toBeCloseTo(5);
    update(400,1,true);
    expect(course.speed).toBe(0);
    update(1100,4);
    expect(course.speed).toBe(0);
    update(1300,10);
    expect(course.speed).toBe(0);
  });
  const view = {
    source:"onboard", stamp:1100, depth_stamp:1000, healthy:true, until:1320, action:"continue",
    prediction:[[0,0,6],[0,.6,6]], hits:[], tracks:[], velocity:[0,1,0],
  };
  it("keeps satellite and barometer samples separate from a stale map", () => {
    const samples = {readback_ms:1000, degraded:false, navigation_ms:1900};
    expect(navigationSample(samples,2000)).toBe(true);
    expect(mapSignal(samples,2000)).toBe("gap");
    expect(navigationSample(samples,1800)).toBe(false);
    expect(navigationSample(samples,4100)).toBe(false);
    expect(navigationSample(undefined,2000)).toBe(false);
  });
  it("distinguishes a PX4 map receipt, a gap and native fallback from live depth", () => {
    const fusion = {readback_ms:1100, degraded:false};
    expect(mapSignal(undefined,1200)).toBeNull();
    expect(mapSignal({...fusion,readback_ms:null},1200)).toBe("waiting");
    expect(mapSignal(fusion,1200)).toBe("received");
    const aid = { stamp: 1000, xy: "fused", z: "fused" } as const;
    expect(mapSignal({...fusion, aid},1200)).toBe("fused");
    expect(mapSignal({...fusion, aid:{...aid,z:"waiting"}},1200)).toBe("horizontal");
    expect(mapSignal({...fusion, aid:{...aid,xy:"waiting"}},1200)).toBe("height");
    expect(mapSignal({...fusion, aid:{...aid,xy:"rejected"}},1200)).toBe("rejected");
    expect(mapSignal({...fusion, aid, partial:{stamp:1150,rank:2}},1200)).toBe("partial");
    expect(mapSignal({...fusion, aid, partial:{stamp:1150,rank:2}},1900)).toBe("gap");
    expect(mapSignal({...fusion, readback_ms:2900, aid},3000)).toBe("received");
    expect(mapSignal({...fusion, aid, degraded:true},1200)).toBe("native");
    expect(mapSignal(fusion,1850)).toBe("gap");
    expect(mapSignal(fusion,1099)).toBe("gap");
    expect(mapSignal({...fusion,degraded:true},1200)).toBe("native");
  });

  it("retires each extrapolation by source age even when depth is still valid", () => {
    const track = {origin:[1,2,3],velocity:[0,1,0],until:1250};
    const data = {...view,motion:[track,{...track,until:1350},{...track,velocity:[0,NaN,1]}]};
    expect(movingTracks(data,1200)).toEqual([track]);
    expect(movingTracks(data,1250)).toEqual([]);
    expect(movingTracks({...data,healthy:false},1200)).toEqual([]);
  });

  it("expires the prediction before the depth and never promotes a map or hold", () => {
    expect(forecast(view,1200)).toEqual(view.prediction);
    expect(forecast({...view,action:"slow"},1200)).toHaveLength(2);
    expect(forecast(view,1320)).toEqual([]);
    expect(fresh(view,1320)).toBe(true);
    expect(fresh(view,1550)).toBe(false);
    for (const changed of [{source:"simulation-ground-truth"},{depth_stamp:null},{depth_stamp:1230},
      {healthy:false},{stamp:1201},{stamp:NaN}]) {
      expect(fresh({...view,...changed},1200)).toBe(false);
    }
    for (const changed of [{action:"hold"},{until:3000},{prediction:[[0,1,NaN]]},
      {prediction:[[0,0,0],[.01,0,0]]},{prediction:[[0,0],[1,1,1]]}]) {
      expect(forecast({...view,...changed},1200)).toEqual([]);
    }
  });

  it("clips an older obstacle track to the support left at exposure", () => {
    const clock = vi.spyOn(Date,"now").mockReturnValue(1120);
    const scene = new Scene();
    const layer = perceptionLayer(scene);
    try {
      const track = {origin:[1,2,3],velocity:[2,0,0],until:1150};
      const pose = {...sample(),perception:{...view,motion:[track]}};
      const arrows = (scene.children[0] as Group).children.find(m =>
        m instanceof InstancedMesh && m.geometry.type === "CylinderGeometry" &&
        m.instanceMatrix.count === 12) as InstancedMesh;
      layer.draw(pose,new Group(),new Vector3(),[],1);
      expect(arrows.count).toBe(1);
      const m = new Matrix4();
      arrows.getMatrixAt(0,m);
      expect(new Vector3().setFromMatrixPosition(m).x).toBeCloseTo(1.15);
      clock.mockReturnValue(1150);
      layer.draw(pose,new Group(),new Vector3(),[],31);
      expect(arrows.count).toBe(0);
    } finally { clock.mockRestore(); layer.dispose(); }
  });

  it("keeps known segments across a dropout without drawing across it", () => {
    const scene = new Scene();
    const layer = perceptionLayer(scene);
    const strips = (scene.children[0] as Group).children.filter(m=>m instanceof InstancedMesh);
    const segments = () => strips.reduce((sum,m)=>sum + m.count,0);
    layer.record(new Vector3(),true);
    layer.record(new Vector3(1,0,0),false);
    layer.record(new Vector3(5,0,0),false,true);
    expect(segments()).toBe(1);
    layer.record(new Vector3(6,0,0),false);
    expect(segments()).toBe(2);
    layer.record(new Vector3(),true);
    expect(segments()).toBe(0);
    layer.dispose();
  });

  it("does not orbit during overshoot, then follows a sustained return", () => {
    const course = new Course();
    course.update(new Vector3(),0,0);
    course.update(new Vector3(0,0,.18),240,Math.PI);
    expect(course.heading).toBe(0);
    course.update(new Vector3(0,0,.55),480,Math.PI);
    expect(Math.abs(course.heading)).toBeCloseTo(Math.PI);
  });

  it("follows measured displacement through a turn and ignores yaw while inspecting", () => {
    const course = new Course();
    const p = (x:number,y=0) => new Vector3(x,y,-2);
    expect(course.update(p(0),0,0,"one")).toBe(true);
    course.update(p(.01,1),200,Math.PI,"one");
    expect(course.heading).toBe(0);
    course.update(p(.4,1),400,Math.PI,"one");
    expect(course.heading).toBeCloseTo(Math.PI/2);
    course.update(p(.31,1),600,0,"one",true);
    expect(course.heading).toBeCloseTo(Math.PI/2);
    expect(course.update(p(.31,1),1600,0,"one",true)).toBe(true);
    expect(course.heading).toBeCloseTo(Math.PI/2);
    expect(course.update(p(0),1700,0,"two")).toBe(true);
    expect(course.heading).toBe(0);
  });
});
