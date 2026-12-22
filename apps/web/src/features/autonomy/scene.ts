import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { catalogGraphNodePosition, type CatalogGraphNode } from "./assetPresentation";

type CatalogCollisionPrimitive = {
  center_x: number;
  center_y: number;
  center_z: number;
  size_x: number;
  size_y: number;
  size_z: number;
  yaw_rad: number;
  semantic: string;
};

type CatalogGraphEdge = {
  from_node: string;
  to_node: string;
};

type CatalogBuildingFootprint = {
  building_id: string;
  height_m: number;
  base_z_m?: number;
  points: [number, number][];
  holes?: [number, number][][];
  semantic: "building";
  name: string;
  name_zh: string;
  function: string;
  function_zh: string;
};

export type CatalogBuildingSelection = Pick<CatalogBuildingFootprint, "building_id" | "name" | "name_zh" | "function" | "function_zh"> & {
  number: string;
};

export type CatalogMapMetadata = {
  bounds_m: { x: number; y: number; z: number };
  coordinate_frame: string;
  resolution_m: number;
  building_count: number;
  source: string;
};

export type CatalogMapGeometry = {
  schema_version: "dronedream.catalog-map-geometry.v1";
  metadata?: CatalogMapMetadata;
  building_footprints?: CatalogBuildingFootprint[];
  vegetation_footprints?: Array<{ points: [number, number][]; holes?: [number, number][][]; height_m: number; base_z_m?: number }>;
  primitives: CatalogCollisionPrimitive[];
  nodes: CatalogGraphNode[];
  edges: CatalogGraphEdge[];
  texture_url?: string;
};

export function disposeScene(scene: THREE.Object3D): void {
  scene.traverse((object) => {
    if (!(object instanceof THREE.Mesh) && !(object instanceof THREE.Line) && !(object instanceof THREE.Sprite)) return;
    if (object instanceof THREE.Mesh || object instanceof THREE.Line) object.geometry.dispose();
    const materials = Array.isArray(object.material) ? object.material : [object.material];
    materials.forEach((material) => {
      Object.values(material).forEach((value) => { if (value instanceof THREE.Texture) value.dispose(); });
      material.dispose();
    });
  });
}

export async function loadGeometry(key: string, signal?: AbortSignal): Promise<CatalogMapGeometry> {
  const response = await fetch(catalogMapUrl(key), { signal });
  if (!response.ok) throw new Error("Map geometry unavailable");
  const geometry = await response.json() as CatalogMapGeometry;
  if (geometry.schema_version !== "dronedream.catalog-map-geometry.v1") throw new Error("Unknown scene");
  return geometry;
}

function catalogMapUrl(previewKey: string): string {
  const base = import.meta.env.BASE_URL.endsWith("/") ? import.meta.env.BASE_URL : `${import.meta.env.BASE_URL}/`;
  return `${base}assets/maps/geometry/${encodeURIComponent(previewKey)}.json`;
}

export async function loadAircraft(key: string) {
  const base = import.meta.env.BASE_URL;
  const path = (base.endsWith("/") ? base : base + "/") + "assets/aircraft/";
  return new GLTFLoader().loadAsync(path + encodeURIComponent(key) + ".glb");
}

function numberedBuildingFootprints(footprints: CatalogBuildingFootprint[]): Array<CatalogBuildingFootprint & { number: string }> {
  const priority = ["Chemicum", "Exactum and Physicum", "Dynamicum", "Kumpula Campus Library", "Kumpula Campus Sports Centre"];
  return [...footprints]
    .sort((left, right) => {
      const leftPriority = priority.indexOf(left.name);
      const rightPriority = priority.indexOf(right.name);
      if (leftPriority !== rightPriority) {
        if (leftPriority < 0) return 1;
        if (rightPriority < 0) return -1;
        return leftPriority - rightPriority;
      }
      return left.name.localeCompare(right.name, "en");
    })
    .map((footprint, index) => ({ ...footprint, number: String(index + 1).padStart(3, "0") }));
}

export function catalogMapModel(geometry: CatalogMapGeometry, space: "preview" | "enu" = "preview", localTexture?: string): { root: THREE.Group; buildings: THREE.Mesh[] } {
  const root = new THREE.Group();
  const base = import.meta.env.BASE_URL.endsWith("/") ? import.meta.env.BASE_URL : `${import.meta.env.BASE_URL}/`;
  const terrainTexture = geometry.texture_url
    ? new THREE.TextureLoader().load(localTexture ?? `${base}${geometry.texture_url}`)
    : null;
  if (terrainTexture) {
    terrainTexture.colorSpace = THREE.SRGBColorSpace;
    terrainTexture.wrapS = THREE.ClampToEdgeWrapping;
    terrainTexture.wrapT = THREE.ClampToEdgeWrapping;
  }
  const terrainMaterial = new THREE.MeshStandardMaterial({
    color: terrainTexture ? 0xffffff : 0x4e5967,
    map: terrainTexture,
    roughness: 0.92,
    metalness: 0,
  });
  const wallMaterial = new THREE.MeshStandardMaterial({ color: 0xb7bdc9, roughness: 0.78, metalness: 0.03 });
  const obstacleMaterial = new THREE.MeshStandardMaterial({ color: 0x8d96a5, roughness: 0.8, metalness: 0.04 });
  const buildings: THREE.Mesh[] = [];
  const hasExactBuildingFootprints = Boolean(geometry.building_footprints?.length);
  for (const primitive of geometry.primitives) {
    if (primitive.semantic === "building" && hasExactBuildingFootprints) continue;
    const material = primitive.semantic === "terrain"
      ? terrainMaterial
      : primitive.semantic === "wall"
        ? wallMaterial
        : obstacleMaterial;
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(primitive.size_x, primitive.size_z, primitive.size_y), material);
    mesh.position.set(primitive.center_x, primitive.center_z, -primitive.center_y);
    mesh.rotation.y = -primitive.yaw_rad;
    mesh.userData.terrain = primitive.semantic === "terrain";
    mesh.castShadow = primitive.semantic !== "terrain";
    mesh.receiveShadow = true;
    root.add(mesh);
  }

  for (const footprint of numberedBuildingFootprints(geometry.building_footprints ?? [])) {
    if (footprint.points.length < 3 || !Number.isFinite(footprint.height_m) || footprint.height_m <= 0) continue;
    const shape = new THREE.Shape();
    footprint.points.forEach(([x, y], index) => {
      if (index === 0) shape.moveTo(x, y);
      else shape.lineTo(x, y);
    });
    shape.closePath();
    for (const ring of footprint.holes ?? []) {
      const hole = new THREE.Path();
      ring.forEach(([x, y], index) => {
        if (index === 0) hole.moveTo(x, y);
        else hole.lineTo(x, y);
      });
      hole.closePath();
      shape.holes.push(hole);
    }
    const buildingGeometry = new THREE.ExtrudeGeometry(shape, {
      depth: footprint.height_m,
      bevelEnabled: false,
      curveSegments: 1,
      steps: 1,
    });
    // ExtrudeGeometry grows along local +Z. Rotating -90 degrees maps that
    // height to world +Y while preserving map ENU as world (X, -Z).
    buildingGeometry.rotateX(-Math.PI / 2);
    const building = new THREE.Mesh(buildingGeometry, new THREE.MeshStandardMaterial({
      color: space === "enu" ? 0xe0dad0 : 0xc2c8d2,
      roughness: 0.76,
      metalness: 0.03,
      emissive: 0x000000,
    }));
    building.position.y = footprint.base_z_m ?? 0;
    building.name = footprint.building_id;
    building.userData.catalogBuilding = {
      building_id: footprint.building_id,
      name: footprint.name,
      name_zh: footprint.name_zh,
      function: footprint.function,
      function_zh: footprint.function_zh,
      number: footprint.number,
    } satisfies CatalogBuildingSelection;
    building.castShadow = true;
    building.receiveShadow = true;
    root.add(building);
    buildings.push(building);
  }

  const canopyMaterial = new THREE.MeshStandardMaterial({ color: space === "enu" ? 0x547454 : 0x335c26, roughness: 1, metalness: 0 });
  for (const footprint of geometry.vegetation_footprints ?? []) {
    const shape = new THREE.Shape(footprint.points.map(([x, y]) => new THREE.Vector2(x, y)));
    for (const ring of footprint.holes ?? []) {
      shape.holes.push(new THREE.Path(ring.map(([x, y]) => new THREE.Vector2(x, y))));
    }
    const canopyGeometry = new THREE.ExtrudeGeometry(shape, {
      depth: footprint.height_m, bevelEnabled: false, curveSegments: 1, steps: 1,
    });
    canopyGeometry.rotateX(-Math.PI / 2);
    const canopy = new THREE.Mesh(canopyGeometry, canopyMaterial);
    canopy.position.y = footprint.base_z_m ?? 0;
    canopy.castShadow = true;
    canopy.receiveShadow = true;
    root.add(canopy);
  }

  // Flight telemetry uses unmodified metres. The catalogue thumbnail alone
  // needs a centred model, clipping planes and the full navigation network.
  if (space === "enu") return { root, buildings };
  const nodeById = new Map(geometry.nodes.map((node) => [node.node_id, node]));
  const routePositions: number[] = [];
  for (const edge of geometry.edges) {
    const from = nodeById.get(edge.from_node);
    const to = nodeById.get(edge.to_node);
    if (!from || !to) continue;
    const fromPosition = catalogGraphNodePosition(from);
    const toPosition = catalogGraphNodePosition(to);
    if (!fromPosition || !toPosition) continue;
    routePositions.push(
      fromPosition[0], fromPosition[2] + 0.09, -fromPosition[1],
      toPosition[0], toPosition[2] + 0.09, -toPosition[1],
    );
  }
  if (routePositions.length) {
    const routeGeometry = new THREE.BufferGeometry();
    routeGeometry.setAttribute("position", new THREE.Float32BufferAttribute(routePositions, 3));
    const routes = new THREE.LineSegments(
      routeGeometry,
      new THREE.LineBasicMaterial({ color: 0x45c9e8, transparent: true, opacity: 0.82 }),
    );
    root.add(routes);
  }

  const bounds = new THREE.Box3().setFromObject(root);
  const terrain = geometry.primitives.find((primitive) => primitive.semantic === "terrain");
  if (terrain) {
    bounds.min.x = terrain.center_x - terrain.size_x / 2;
    bounds.max.x = terrain.center_x + terrain.size_x / 2;
    bounds.min.z = -terrain.center_y - terrain.size_y / 2;
    bounds.max.z = -terrain.center_y + terrain.size_y / 2;
  }
  if (!bounds.isEmpty()) {
    const center = bounds.getCenter(new THREE.Vector3());
    root.position.set(-center.x, -bounds.min.y, -center.z);
    const displayedBounds = bounds.clone().translate(root.position);
    root.userData.displayedBounds = displayedBounds;
    if (terrain) {
      // Clip the view at the registered map boundary, keeping complete source
      // buildings and their runtime collision geometry intact.
      const planes = [
        new THREE.Plane(new THREE.Vector3(1, 0, 0), -displayedBounds.min.x),
        new THREE.Plane(new THREE.Vector3(-1, 0, 0), displayedBounds.max.x),
        new THREE.Plane(new THREE.Vector3(0, 0, 1), -displayedBounds.min.z),
        new THREE.Plane(new THREE.Vector3(0, 0, -1), displayedBounds.max.z),
      ];
      root.traverse((object) => {
        if (!(object instanceof THREE.Mesh) && !(object instanceof THREE.Line)) return;
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        materials.forEach((material) => { material.clippingPlanes = planes; material.clipShadows = true; });
      });
    }
  }
  return { root, buildings };
}
