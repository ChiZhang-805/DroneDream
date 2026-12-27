import * as T from "three";
import { catalogGraphNodePosition } from "../../autonomy/assetPresentation";
import { loadGeometry, disposeScene, loadAircraft, type CatalogMapGeometry } from "../../autonomy/scene";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { isDesktopRuntime } from "../../../desktop/bridge";
import { observerWorld, terrain } from "../../autonomy/observer";
import { buildingDistance, open, point, raster, traffic, type Field, type Lane, type Place } from "./space";
import { recipe, title } from "./mind";
import { build } from "./dream";
import { prepareRelief } from "./landscape";
import type { World } from "../control/pilot";
export const campusDigest = "9175ec9d03e6f648ab9064e9f25634b644cef06291137257f3ac0edbd0a0e0fd";
export const maps = [
  ["kumpula-campus", "Kumpula", "昆普拉校区"],
  ["kalasatama-waterfront", "Kalasatama", "卡拉萨塔马滨水区"],
  ["meilahti-hospital-campus", "Meilahti", "梅拉赫蒂医院园区"],
  ["suomenlinna-sea-fortress", "Suomenlinna", "芬兰堡"],
  ["uutela-coastal-forest", "Uutela", "乌特拉海岸林"],
  ["vuosaari-harbour", "Vuosaari", "沃萨里港"],
];
if (import.meta.env.DEV && typeof __LOCAL_CAMPUS__ !== "undefined" && __LOCAL_CAMPUS__)
  maps.unshift(["haining", "ZJU · Haining", "浙大海宁国际校区"]);
// Local campus semantic centres in the registered Gazebo ENU frame.
// Heights and standoff distances are camera preferences in the sandbox.
const campus: Place[] = import.meta.env.DEV
  ? [
      { name: "钟楼", en: "Clock tower", x: -0.688, y: 1.07, z: 36, distance: 26 },
      // The outside of the circular library is 33–37 m from its centre.
      // Leave room to see the facade rather than aiming over the roof.
      { name: "图书馆", en: "Library", x: -35.226, y: 37.444, z: 10, distance: 56 },
      { name: "北教学楼A", en: "North A", x: 36.981, y: 121.354, z: 10, distance: 43 },
      { name: "北教学楼B", en: "North B", x: 46.613, y: 68.08, z: 9, distance: 40 },
      { name: "求真湖", en: "Lake", x: -223.354, y: 17.58, z: 1, distance: 46 },
      { name: "启尔桥", en: "Bridge", x: -209.641, y: -44.37, z: 4, distance: 25 },
      { name: "学生服务中心", en: "Student centre", x: 35.656, y: -99.038, z: 10, distance: 46 },
      { name: "综合体育馆", en: "Gym", x: -61.761, y: 251.495, z: 12, distance: 48 },
    ]
  : [];
declare const __LOCAL_CAMPUS__: boolean;
function validGeometry(value:Partial<CatalogMapGeometry>|null): value is CatalogMapGeometry {
  return value?.schema_version==="dronedream.catalog-map-geometry.v1" &&
    Array.isArray(value.primitives) && Array.isArray(value.nodes) && Array.isArray(value.edges);
}
export const mapName=(id:string)=>maps.find(m=>m[0]===id)??title(id);
// Display names never change world addresses, stored geometry or route IDs.
// Resolve older saves first so creating another world cannot relabel them.
export function mapLabels(worlds:string[],custom:Record<string,string>,zh:boolean) {
  const labels=new Map<string,string>();
  const used=new Set<string>();
  const locale=zh?2:1;
  for(const id of [...maps.map(m=>m[0]),...worlds.slice().reverse()]){
    if(labels.has(id))continue;
    const builtIn=mapName(id)?.[locale];
    if(!builtIn)continue;
    let base=custom[id] || builtIn;
    if(!custom[id] && used.has(base)){
      const site=recipe(id)?.design?.motifs.find(m=>m.name!==base);
      if(site)base+=" · "+site.name;
    }
    let label=base;
    for(let i=2;used.has(label);i++)label=base+" ("+i+")";
    labels.set(id,label);
    used.add(label);
  }
  return labels;
}
export async function loadWorld(map: string, signal: AbortSignal) {
  const spec=recipe(map);
  if (spec) {
    signal.throwIfAborted();
    if(spec.design && !spec.design.wilderness && (spec.design.relief>.04 || (spec.design.next?.relief??0)>.04)) {
      await prepareRelief(signal,spec.design.basins?"basins":spec.design.spatial);
    }
    const result=build(spec);
    if("stream" in result.view && result.view.stream){
      await result.view.stream.bank.ready;
      if(signal.aborted) result.view.stream.dispose();
      signal.throwIfAborted();
    }
    return result;
  }
  const cache = await cached(map);
  const saved = await cache?.match(urls(map)[0]).catch(()=>undefined);
  const candidate=await saved?.json().catch(()=>null);
  if (saved && !validGeometry(candidate)) await cache?.delete(urls(map)[0]).catch(()=>false);
  const geometry: CatalogMapGeometry | null =
    map === "haining" ? null : validGeometry(candidate) ? candidate : await loadGeometry(map,signal);
  const texture = await cache?.match(urls(map)[1]).catch(()=>undefined);
  const image = await texture?.blob().catch(()=>undefined);
  const src = image?.size ? URL.createObjectURL(image) : undefined;
  if (src) signal.addEventListener("abort", () => URL.revokeObjectURL(src), { once: true });
  const view = geometry
    ? terrain(geometry, src)
    : await observerWorld(map, signal, campusDigest);
  if (signal.aborted) {
    if (src) URL.revokeObjectURL(src);
    disposeScene(view.scene);
    throw new Error("Closed");
  }
  const base = geometry?.primitives.find((p) => p.semantic === "terrain");
  const width = base ? Math.floor(base.size_x) : 1222,
    depth = base ? Math.floor(base.size_y) : 1267;
  const field: Field = {
    x: base ? Math.ceil(base.center_x - width / 2) : -723,
    y: base ? Math.ceil(base.center_y - depth / 2) : -748,
    w: width,
    h: depth,
    cells: new Float32Array(width * depth),
  };
  view.scene.updateMatrixWorld(true);
  const v = new T.Vector3();
  for (const mesh of view.obstacles) {
    const { index, attributes } = mesh.geometry;
    const vertex = (i: number) => {
      v.fromBufferAttribute(attributes.position, index ? index.getX(i) : i).applyMatrix4(mesh.matrixWorld);
      return point(v.x, -v.z, v.y);
    };
    for (let i = 0; i < (index?.count ?? attributes.position.count); i += 3)
      raster(field, vertex(i), vertex(i + 1), vertex(i + 2));
  }
  const origin = geometry?.nodes[0] && catalogGraphNodePosition(geometry.nodes[0]);
  const start = origin ? point(origin[0], origin[1]) : point(13, 12);
  const home = (geometry && open(field, start, 1.6, 35, 20)) || open(field, start, 1.6, 100);
  if (!home) {
    disposeScene(view.scene);
    throw new Error("No open launch site");
  }
  const places: Place[] = geometry ? [] : campus;
  if (geometry) {
    for (const b of geometry.building_footprints ?? []) {
      if (places.length >= 12) break;
      if (!b.points.length) continue;
      const [x, y] = b.points.reduce(
        ([i, j], [u, v]) => [i + u / b.points.length, j + v / b.points.length],
        [0, 0],
      );
      const en = b.name || "Building " + (places.length + 1);
      places.push({
        name: b.name_zh || en,
        en,
        x,
        y,
        z: b.height_m * 0.68,
        distance: buildingDistance(Math.max(...b.points.map(([u, v]) => Math.hypot(x - u, y - v)))),
      });
    }
    for (let i = 0; i < geometry.nodes.length && places.length < 8; i += Math.ceil(geometry.nodes.length / 8)) {
      const p = catalogGraphNodePosition(geometry.nodes[i]);
      if (p)
        places.push({ name: "观察点 " + (i + 1), en: "Point " + (i + 1), x: p[0], y: p[1], z: 1, distance: 14 });
    }
  }
  const actors = traffic(field, home, map==="haining");
  for (const a of actors)
    if (a.kind===3 && !a.variant) {
      // Place lamps perpendicular to the lane, including east-west roads.
      const horizontal=Math.abs(a.to.x-a.from.x)>Math.abs(a.to.y-a.from.y);
      const x=Math.floor(a.from.x+(horizontal?0:2.4))-field.x,
        y=Math.floor(a.from.y+(horizontal?2.4:0))-field.y;
      if (x >= 0 && x < field.w && y >= 0 && y < field.h) {
        const i = y * field.w + x;
        field.cells[i] = Math.max(field.cells[i], 4.25);
      }
    }
  const lanes: Lane[]=[];
  if (geometry) {
    const roads=new Map<string,ReturnType<typeof point>>();
    for (const n of geometry.nodes) {
      const q=catalogGraphNodePosition(n);
      if (q && /road|street|lane|driveway/i.test(n.semantic))
        roads.set(n.node_id,point(q[0],q[1],q[2]));
    }
    for (const edge of geometry.edges) {
      const from=roads.get(edge.from_node), to=roads.get(edge.to_node);
      if (from && to) lanes.push({from,to});
    }
  }
  // Vehicle paths are simulated corridors, not surveyed road centrelines.
  if (!lanes.length) lanes.push(...actors.filter(a=>a.kind===3 && a.speed>0));
  const world: World = { map, field, places, home, actors, lanes };
  return { world, view };
}
// Only public assets shipped with this origin are eligible. Packaged
// installations already own these files and never need duplicate copies.
const prefix = "DroneDream.flight/";
export const offlineSupported = () =>
  !isDesktopRuntime() && "caches" in window && location.protocol.startsWith("http");
const urls = (key: string) => {
  const base = import.meta.env.BASE_URL.replace(/\/?$/, "/");
  if (["depth", "lidar", "gimbal"].includes(key))
    return [base + "assets/aircraft/x500-" + (key === "lidar" ? "lidar-front" : key) + ".glb"];
  if (key === "haining" || !maps.some((m) => m[0] === key)) return [];
  return [base + "assets/maps/geometry/" + key + ".json", base + "assets/maps/images/" + key + "-source.jpg"];
};
async function cached(key: string) {
  if (!offlineSupported() || !urls(key).length) return;
  try {
    if (await caches.has(prefix + key)) return await caches.open(prefix + key);
  } catch {
    return;
  }
}
export async function aircraft(kit: string) {
  const saved = await (await cached(kit))?.match(urls(kit)[0]).catch(()=>undefined);
  if (saved) {
    try {
      return await new GLTFLoader().parseAsync(await saved.arrayBuffer(), "");
    } catch {
      // Invalidate only the unreadable GLB, never other offline resources.
      await (await cached(kit))?.delete(urls(kit)[0]).catch(()=>false);
    }
  }
  try {
    return await loadAircraft("x500-" + (kit === "lidar" ? "lidar-front" : kit));
  } catch(error) {
    if(!["depth","lidar","gimbal"].includes(kit)) throw error;
    // A missing cosmetic GLB must not strand a locally generated world.
    // This geometry never supplies a vehicle contract or sensor calibration.
    const scene=new T.Group();
    scene.userData.simplified=true;
    const dark=new T.MeshStandardMaterial({color:0x27343a,metalness:.36,roughness:.47});
    const white=new T.MeshStandardMaterial({color:0xe0eaeb,metalness:.4,roughness:.29});
    const add=(geometry:T.BufferGeometry,x:number,y:number,z:number,material=dark)=>{
      const obj=new T.Mesh(geometry,material);
      obj.position.set(x,y,z);scene.add(obj);return obj;
    };
    add(new T.BoxGeometry(.24,.07,.16),0,.18,0);
    for(const i of [-1,1]) {
      add(new T.BoxGeometry(.25,.02,.02),0,.01,i*.112,white);
      add(new T.BoxGeometry(.02,.16,.02),0,.085,i*.088,white).rotation.x=-i*.31;
      add(new T.BoxGeometry(.5,.019,.027),0,.19,0).rotation.y=i*Math.PI/4;
      for(const j of [-1,1]) {
        const x=i*.177,z=j*.177;
        add(new T.CylinderGeometry(.024,.023,.048,12),x,.2,z,i>0?white:dark);
        const blade=add(new T.BoxGeometry(.236,.02,.005),x,.229,z);
        blade.rotation.x=-Math.PI/2;
        blade.name="rotor_"+i+"_"+j;
      }
    }
    if(kit==="lidar") add(new T.CylinderGeometry(.039,.039,.044,20),.015,.3,0);
    if(kit==="gimbal") add(new T.SphereGeometry(.043,12,8),.106,.11,0);
    add(new T.BoxGeometry(.036,.042,.081),.118,kit==="depth"?.18:.112,0);
    return {scene};
  }
}
type Operation = "read" | "store" | "remove";
const pending=new Map<string,{op:Operation; task:Promise<number>}>();

export function offline(key:string,op:Operation):Promise<number> {
  if (!offlineSupported() || !urls(key).length) return Promise.resolve(0);
  const prior=pending.get(key);
  if (prior?.op===op) return prior.task;
  // One writer per pack. A remove must run after, not during, a download.
  const task:Promise<number>=(prior?.task ?? Promise.resolve(0)).catch(()=>0)
    .then(()=>syncPack(key,op))
    .finally(()=>{if (pending.get(key)?.task===task) pending.delete(key);});
  pending.set(key,{op,task});
  return task;
}
async function syncPack(key:string,op:Operation) {
  const name=prefix+key;
  if (op==="remove") {
    await caches.delete(name);
    return 0;
  }
  const pack=op==="store" ? await caches.open(name) : await cached(key);
  if (!pack) return 0;
  let total=0;
  for (const url of urls(key)) {
    const entry=await pack.match(url);
    let data=await entry?.blob().catch(()=>undefined);
    if (!data?.size || !entry?.ok || data.type.includes("text/html")) {
      if (op==="read") return 0;
      const response=await fetch(url);
      if (!response.ok || response.status===206) throw Error("Incomplete asset");
      data=await response.blob();
      if (!data.size || data.type.includes("text/html")) throw Error("Invalid asset");
      if (url.endsWith(".json") && !validGeometry(JSON.parse(await data.text())))
        throw Error("Invalid geometry");
      if (url.endsWith(".glb") && await data.slice(0,4).text()!=="glTF") throw Error("Invalid aircraft");
      if (url.endsWith(".jpg") && new DataView(await data.slice(0,2).arrayBuffer()).getUint16(0)!==0xffd8)
        throw Error("Invalid map image");
      await pack.put(url,new Response(data));
    }
    total+=data.size;
  }
  return total;
}
