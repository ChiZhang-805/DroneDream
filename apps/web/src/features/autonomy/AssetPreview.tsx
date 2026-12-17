import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import type { CatalogAssetKind } from "./assetPresentation";
import { prepareCatalogVehicleMeshes } from "./droneModel";
import {
  catalogMapModel, loadGeometry, disposeScene, loadAircraft,
  type CatalogBuildingSelection, type CatalogMapMetadata,
} from "./scene";

export type { CatalogBuildingSelection, CatalogMapMetadata } from "./scene";

type Props = {
  kind: CatalogAssetKind;
  previewKey: string | null;
  name: string;
  chinese: boolean;
  onMapMetadata?: (metadata: CatalogMapMetadata | null) => void;
  onVehicleMetadata?: (metadata: CatalogVehicleMetadata | null) => void;
  onBuildingSelect?: (building: CatalogBuildingSelection | null) => void;
};

type CatalogVehiclePartSelection = {
  number: string;
  name: string;
  name_zh: string;
  function: string;
  function_zh: string;
};

export type CatalogVehicleMetadata = {
  model: string;
  source_revision: string;
  mass_kg: number;
  size_m: [number, number, number];
};

function fitCameraToModel(
  camera: THREE.PerspectiveCamera,
  controls: OrbitControls,
  model: THREE.Object3D,
  padding = 1.12,
): void {
  const bounds: THREE.Box3 = model.userData.displayedBounds ?? new THREE.Box3().setFromObject(model);
  if (bounds.isEmpty()) return;
  const center = bounds.getCenter(new THREE.Vector3());
  const radius = bounds.getBoundingSphere(new THREE.Sphere()).radius;
  const verticalFov = THREE.MathUtils.degToRad(camera.fov * 0.5);
  const horizontalFov = Math.atan(Math.tan(verticalFov) * camera.aspect);
  const distance = radius / Math.sin(Math.min(verticalFov, horizontalFov)) * padding;
  controls.target.copy(center);
  camera.position.copy(center).add(
    new THREE.Vector3(0.74, 0.56, 0.86).normalize().multiplyScalar(distance),
  );
  camera.near = Math.max(0.02, distance / 2000);
  camera.far = Math.max(320, distance * 12);
  camera.updateProjectionMatrix();
  controls.minDistance = Math.max(0.1, radius * 0.35);
  controls.maxDistance = Math.max(30, distance * 4);
  controls.update();
}

export function RepositoryAsset3DView({ kind, previewKey, name, chinese, onBuildingSelect, onMapMetadata, onVehicleMetadata }: Props) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [loading, setLoading] = useState(false);
  const [selectedVehiclePart, setSelectedVehiclePart] = useState<CatalogVehiclePartSelection | null>(null);
  const onBuildingSelectRef = useRef(onBuildingSelect);
  const onMapMetadataRef = useRef(onMapMetadata);
  onMapMetadataRef.current = onMapMetadata;
  const onVehicleMetadataRef = useRef(onVehicleMetadata);
  onVehicleMetadataRef.current = onVehicleMetadata;

  useEffect(() => {
    onBuildingSelectRef.current = onBuildingSelect;
  }, [onBuildingSelect]);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return undefined;
    if (navigator.userAgent.toLocaleLowerCase("en-US").includes("jsdom")) return undefined;
    onMapMetadataRef.current?.(null);
    onVehicleMetadataRef.current?.(null);
    setUnavailable(false);
    setLoading(false);
    setSelectedVehiclePart(null);
    let cancelled = false;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: "high-performance" });
    } catch {
      setUnavailable(true);
      return undefined;
    }
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.02;
    renderer.shadowMap.enabled = true;
    renderer.localClippingEnabled = true;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    mount.appendChild(renderer.domElement);
    onBuildingSelectRef.current?.(null);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xf7fafc);
    scene.add(new THREE.HemisphereLight(0xffffff, 0xd9e0e8, 2.2));
    const sun = new THREE.DirectionalLight(0xffffff, 3.2);
    sun.position.set(-18, 28, 16);
    sun.castShadow = true;
    scene.add(sun);
    const camera = new THREE.PerspectiveCamera(38, 1, 0.05, 320);
    camera.position.set(kind === "map" ? 30 : 7.8, kind === "map" ? 24 : 5.8, kind === "map" ? 34 : 8.5);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.enablePan = true;
    controls.enableZoom = true;
    controls.mouseButtons.LEFT = THREE.MOUSE.ROTATE;
    controls.mouseButtons.MIDDLE = THREE.MOUSE.DOLLY;
    controls.mouseButtons.RIGHT = THREE.MOUSE.PAN;
    controls.minDistance = kind === "map" ? 5 : 2.8;
    controls.maxDistance = kind === "map" ? 125 : 30;
    controls.target.set(0, kind === "map" ? 2.6 : 0, 0);

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let pointerDown: { x: number; y: number } | null = null;
    let buildings: THREE.Mesh[] = [];
    let selectedBuildingId: string | null = null;
    const themeColorText = getComputedStyle(mount).getPropertyValue("--dd-brand-middle").trim() || "#a94cff";
    const themeColor = new THREE.Color(themeColorText);
    const selectBuilding = (selection: CatalogBuildingSelection | null) => {
      if (!selection) return;
      selectedBuildingId = selection.building_id;
      for (const building of buildings) {
        const material = building.material as THREE.MeshStandardMaterial;
        const selected = building.userData.catalogBuilding?.building_id === selectedBuildingId;
        material.color.set(selected ? themeColor : 0xc2c8d2);
        material.emissive.set(selected ? themeColor : 0x000000);
        material.emissiveIntensity = selected ? 0.26 : 0;
        material.roughness = selected ? 0.52 : 0.76;
        building.scale.y = selected ? 1.025 : 1;
      }
      onBuildingSelectRef.current?.(selection);
    };
    const vehiclePartForObject = (object: THREE.Object3D): CatalogVehiclePartSelection | undefined => {
      let candidate: THREE.Object3D | null = object;
      while (candidate) {
        const part = candidate.userData.catalogVehiclePart as CatalogVehiclePartSelection | undefined;
        if (part) return part;
        candidate = candidate.parent;
      }
      return undefined;
    };
    const selectVehiclePart = (selection: CatalogVehiclePartSelection) => {
      modelRoot.traverse((object) => {
        if (!(object instanceof THREE.Mesh)) return;
        const part = vehiclePartForObject(object);
        const selected = part?.number === selection.number;
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        materials.forEach((candidate) => {
          if (!(candidate instanceof THREE.MeshStandardMaterial)) return;
          if (candidate.userData.baseColor === undefined) {
            candidate.userData.baseColor = candidate.color.getHex();
            candidate.userData.baseEmissive = candidate.emissive.getHex();
            candidate.userData.baseEmissiveIntensity = candidate.emissiveIntensity;
          }
          candidate.color.set(selected ? themeColor : Number(candidate.userData.baseColor));
          candidate.emissive.set(selected ? themeColor : Number(candidate.userData.baseEmissive));
          candidate.emissiveIntensity = selected ? 0.42 : Number(candidate.userData.baseEmissiveIntensity);
        });
      });
      setSelectedVehiclePart(selection);
    };
    const onPointerDown = (event: PointerEvent) => {
      pointerDown = { x: event.clientX, y: event.clientY };
    };
    const onPointerUp = (event: PointerEvent) => {
      if (!pointerDown) return;
      const distance = Math.hypot(event.clientX - pointerDown.x, event.clientY - pointerDown.y);
      pointerDown = null;
      if (distance > 5) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.set(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      );
      raycaster.setFromCamera(pointer, camera);
      const intersections = raycaster.intersectObjects(modelRoot.children, true);
      if (kind === "map") {
        const bounds: THREE.Box3 | undefined = modelRoot.userData.displayedBounds;
        const hit = intersections.find((intersection) => Boolean(intersection.object.userData.catalogBuilding)
          && (!bounds || (intersection.point.x >= bounds.min.x && intersection.point.x <= bounds.max.x
            && intersection.point.z >= bounds.min.z && intersection.point.z <= bounds.max.z)));
        const selection = hit?.object.userData.catalogBuilding as CatalogBuildingSelection | undefined;
        if (selection) selectBuilding(selection);
      } else {
        const hit = intersections.find((intersection) => {
          return Boolean(vehiclePartForObject(intersection.object));
        });
        if (!hit) return;
        const selection = vehiclePartForObject(hit.object);
        if (selection) selectVehiclePart(selection);
      }
    };
    renderer.domElement.addEventListener("pointerdown", onPointerDown);
    renderer.domElement.addEventListener("pointerup", onPointerUp);

    const modelRoot = new THREE.Group();
    scene.add(modelRoot);
    if (kind === "vehicle" && previewKey) {
      setLoading(true);
      void loadAircraft(previewKey)
        .then(({ scene: model }) => {
          if (cancelled) { disposeScene(model); return; }
          onVehicleMetadataRef.current?.(model.userData.catalogVehicle ?? null);
          prepareCatalogVehicleMeshes(model);
          modelRoot.add(model);
          fitCameraToModel(camera, controls, modelRoot, 1.04);
          setLoading(false);
        })
        .catch(() => {
          if (cancelled) return;
          setLoading(false);
          setUnavailable(true);
        });
    } else if (previewKey) {
      setLoading(true);
      void loadGeometry(previewKey)
        .then((geometry) => {
          if (cancelled) return;
          onMapMetadataRef.current?.(geometry.metadata ?? null);
          const model = catalogMapModel(geometry);
          buildings = model.buildings;
          modelRoot.add(model.root);
          modelRoot.userData.displayedBounds = model.root.userData.displayedBounds;
          fitCameraToModel(camera, controls, modelRoot, 1.04);
          const firstBuilding = buildings[0]?.userData.catalogBuilding as CatalogBuildingSelection | undefined;
          if (firstBuilding) selectBuilding(firstBuilding);
          setLoading(false);
        })
        .catch(() => {
          if (cancelled) return;
          setLoading(false);
          setUnavailable(true);
        });
    } else {
      setUnavailable(true);
    }

    const resize = () => {
      const width = Math.max(1, mount.clientWidth);
      const height = Math.max(1, mount.clientHeight);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      if (modelRoot.children.length) fitCameraToModel(camera, controls, modelRoot, 1.04);
    };
    const observer = new ResizeObserver(resize);
    observer.observe(mount);
    resize();
    let frame = 0;
    const render = () => {
      controls.update();
      renderer.render(scene, camera);
      frame = window.requestAnimationFrame(render);
    };
    render();
    return () => {
      cancelled = true;
      window.cancelAnimationFrame(frame);
      observer.disconnect();
      renderer.domElement.removeEventListener("pointerdown", onPointerDown);
      renderer.domElement.removeEventListener("pointerup", onPointerUp);
      controls.dispose();
      disposeScene(scene);
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
    };
  }, [kind, previewKey]);

  return (
    <div
      ref={mountRef}
      className="autonomy-repository-3d-view"
      data-selected-vehicle-part={selectedVehiclePart?.number}
      role="img"
      aria-label={chinese ? `${name} 的交互式三维视图` : `Interactive 3D view of ${name}`}
    >
      {unavailable ? <p>{kind === "map"
        ? (chinese ? "没有可验证的三维几何，未生成替代模型。" : "No verified 3D geometry is available; no substitute model was generated.")
        : (chinese ? "当前设备无法创建三维视图。" : "3D view is unavailable on this device.")}</p> : null}
      {loading ? <p className="autonomy-repository-3d-loading">{chinese ? "正在加载三维场景…" : "Loading 3D scene…"}</p> : null}
      {kind === "vehicle" && selectedVehiclePart ? <aside className="autonomy-vehicle-part-card" aria-live="polite">
        <dl>
          <div><dt>{chinese ? "编号" : "No."}</dt><dd>{selectedVehiclePart.number}</dd></div>
          <div><dt>{chinese ? "名称" : "Name"}</dt><dd>{chinese ? selectedVehiclePart.name_zh : selectedVehiclePart.name}</dd></div>
          <div><dt>{chinese ? "功能" : "Function"}</dt><dd>{chinese ? selectedVehiclePart.function_zh : selectedVehiclePart.function}</dd></div>
        </dl>
      </aside> : null}
    </div>
  );
}
