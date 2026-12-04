import * as THREE from "three";
import { $$, prefersReducedMotion } from "../utils/dom";

type HeroPreset = "iso" | "gpu" | "board";

const PRESETS: Record<HeroPreset, { rotX: number; rotY: number; camZ: number }> = {
  iso: { rotX: 0.22, rotY: -0.38, camZ: 5.4 },
  gpu: { rotX: 0.14, rotY: 0.42, camZ: 4.8 },
  board: { rotX: 0.42, rotY: -0.1, camZ: 5.15 },
};

export function mountHero3D(container: HTMLElement): () => void {
  if (prefersReducedMotion()) {
    return () => {};
  }

  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      powerPreference: "high-performance",
    });
  } catch {
    return () => {};
  }

  const canvas = renderer.domElement;
  canvas.className = "hero-3d-canvas";
  canvas.setAttribute("aria-hidden", "true");
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 100);
  camera.position.set(0, 0.15, 5.4);

  const root = new THREE.Group();
  scene.add(root);

  const geometries: THREE.BufferGeometry[] = [];
  const materials: THREE.Material[] = [];
  const trackGeo = <T extends THREE.BufferGeometry>(geo: T): T => {
    geometries.push(geo);
    return geo;
  };
  const trackMat = <T extends THREE.Material>(mat: T): T => {
    materials.push(mat);
    return mat;
  };

  // Materials
  const pcbMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: 0x0e120f,
      metalness: 0.35,
      roughness: 0.58,
    }),
  );
  const darkAnodizedMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: 0x1a201d,
      metalness: 0.82,
      roughness: 0.26,
    }),
  );
  const brushedTitaniumMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: 0x3b4440,
      metalness: 0.88,
      roughness: 0.22,
    }),
  );
  const copperMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: 0xb87344,
      metalness: 0.86,
      roughness: 0.24,
    }),
  );
  const voltMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: 0xa3e635,
      emissive: 0x5c8f08,
      emissiveIntensity: 0.72,
      metalness: 0.45,
      roughness: 0.22,
    }),
  );
  const voltLineMat = trackMat(
    new THREE.LineBasicMaterial({
      color: 0xa3e635,
      transparent: true,
      opacity: 0.55,
    }),
  );
  const slateLineMat = trackMat(
    new THREE.LineBasicMaterial({
      color: 0x73827a,
      transparent: true,
      opacity: 0.2,
    }),
  );

  // 1. Backplate Chassis Frame & Motherboard PCB
  const chassisGroup = new THREE.Group();
  root.add(chassisGroup);

  const boardGeo = trackGeo(new THREE.BoxGeometry(2.55, 2.05, 0.08));
  const boardMesh = new THREE.Mesh(boardGeo, pcbMat);
  boardMesh.position.set(0, 0, -0.18);
  chassisGroup.add(boardMesh);

  const boardEdgeGeo = trackGeo(new THREE.EdgesGeometry(boardGeo));
  boardMesh.add(new THREE.LineSegments(boardEdgeGeo, slateLineMat));

  // Rear CNC Frame Backing
  const frameGeo = trackGeo(new THREE.BoxGeometry(2.74, 2.24, 0.06));
  const frameMesh = new THREE.Mesh(frameGeo, darkAnodizedMat);
  frameMesh.position.set(0, 0, -0.27);
  chassisGroup.add(frameMesh);

  // 2. VRM Heatsink Armor (Top + Left fins)
  const vrmLeftGeo = trackGeo(new THREE.BoxGeometry(0.32, 1.08, 0.24));
  const vrmLeft = new THREE.Mesh(vrmLeftGeo, darkAnodizedMat);
  vrmLeft.position.set(-0.96, 0.28, -0.02);
  chassisGroup.add(vrmLeft);

  const vrmStripeGeo = trackGeo(new THREE.BoxGeometry(0.035, 0.88, 0.02));
  const vrmStripe = new THREE.Mesh(vrmStripeGeo, voltMat);
  vrmStripe.position.set(-0.96, 0.28, 0.11);
  chassisGroup.add(vrmStripe);

  const vrmTopGeo = trackGeo(new THREE.BoxGeometry(0.95, 0.22, 0.2));
  const vrmTop = new THREE.Mesh(vrmTopGeo, brushedTitaniumMat);
  vrmTop.position.set(-0.22, 0.78, -0.04);
  chassisGroup.add(vrmTop);

  // 3. CPU Pump / Precision Coldplate Block
  const cpuBlockGeo = trackGeo(new THREE.BoxGeometry(0.56, 0.56, 0.22));
  const cpuBlock = new THREE.Mesh(cpuBlockGeo, darkAnodizedMat);
  cpuBlock.position.set(-0.22, 0.28, -0.02);
  chassisGroup.add(cpuBlock);

  const cpuHaloGeo = trackGeo(new THREE.TorusGeometry(0.18, 0.018, 12, 40));
  const cpuHalo = new THREE.Mesh(cpuHaloGeo, voltMat);
  cpuHalo.position.set(-0.22, 0.28, 0.11);
  chassisGroup.add(cpuHalo);

  // 4. Quad DDR5 RAM Modules
  const dimmGeo = trackGeo(new THREE.BoxGeometry(0.055, 0.72, 0.22));
  const dimmCapGeo = trackGeo(new THREE.BoxGeometry(0.048, 0.68, 0.025));
  for (let i = 0; i < 4; i += 1) {
    const x = 0.34 + i * 0.11;
    const dimm = new THREE.Mesh(dimmGeo, darkAnodizedMat);
    dimm.position.set(x, 0.3, -0.03);
    chassisGroup.add(dimm);

    const cap = new THREE.Mesh(dimmCapGeo, i % 2 === 0 ? voltMat : brushedTitaniumMat);
    cap.position.set(x, 0.3, 0.09);
    chassisGroup.add(cap);
  }

  // 5. M.2 NVMe Shield + PCIe Armor
  const nvmeGeo = trackGeo(new THREE.BoxGeometry(0.92, 0.16, 0.1));
  const nvme = new THREE.Mesh(nvmeGeo, brushedTitaniumMat);
  nvme.position.set(-0.22, -0.18, -0.09);
  chassisGroup.add(nvme);

  // 6. Sculpted Flagship Graphics Card Assembly (Foreground hero element)
  const gpuGroup = new THREE.Group();
  gpuGroup.position.set(0.06, -0.52, 0.34);
  root.add(gpuGroup);

  const shroudGeo = trackGeo(new THREE.BoxGeometry(2.38, 0.62, 0.44));
  const shroudMesh = new THREE.Mesh(shroudGeo, darkAnodizedMat);
  gpuGroup.add(shroudMesh);

  const shroudEdgeGeo = trackGeo(new THREE.EdgesGeometry(shroudGeo));
  shroudMesh.add(new THREE.LineSegments(shroudEdgeGeo, voltLineMat));

  // Brushed top trim & copper heatpipes peeking out
  const backplateGeo = trackGeo(new THREE.BoxGeometry(2.34, 0.05, 0.42));
  const backplate = new THREE.Mesh(backplateGeo, brushedTitaniumMat);
  backplate.position.set(0, 0.32, 0);
  gpuGroup.add(backplate);

  const heatpipeGeo = trackGeo(new THREE.CylinderGeometry(0.024, 0.024, 2.26, 12));
  heatpipeGeo.rotateZ(Math.PI / 2);
  [-0.08, 0.08].forEach((zOff) => {
    const pipe = new THREE.Mesh(heatpipeGeo, copperMat);
    pipe.position.set(0, 0.25, zOff);
    gpuGroup.add(pipe);
  });

  // Top Volt Brand Rail on GPU
  const railGeo = trackGeo(new THREE.BoxGeometry(0.96, 0.045, 0.025));
  const railMesh = new THREE.Mesh(railGeo, voltMat);
  railMesh.position.set(-0.42, 0.22, 0.23);
  gpuGroup.add(railMesh);

  // Triple Precision Turbine Fans mounted inside GPU front
  const fanGroupList: THREE.Group[] = [];
  const fanOuterRingGeo = trackGeo(new THREE.TorusGeometry(0.24, 0.02, 12, 36));
  const fanHubGeo = trackGeo(new THREE.CylinderGeometry(0.065, 0.065, 0.04, 18));
  fanHubGeo.rotateX(Math.PI / 2);
  const fanBladeGeo = trackGeo(new THREE.BoxGeometry(0.05, 0.2, 0.015));

  [-0.72, 0, 0.72].forEach((fanX) => {
    const ring = new THREE.Mesh(fanOuterRingGeo, brushedTitaniumMat);
    ring.position.set(fanX, -0.02, 0.225);
    gpuGroup.add(ring);

    const spinner = new THREE.Group();
    spinner.position.set(fanX, -0.02, 0.22);
    const hub = new THREE.Mesh(fanHubGeo, voltMat);
    spinner.add(hub);

    for (let b = 0; b < 7; b += 1) {
      const bladePivot = new THREE.Group();
      bladePivot.rotation.z = (b / 7) * Math.PI * 2;
      const blade = new THREE.Mesh(fanBladeGeo, darkAnodizedMat);
      blade.position.y = 0.12;
      blade.rotation.y = 0.35;
      bladePivot.add(blade);
      spinner.add(bladePivot);
    }
    gpuGroup.add(spinner);
    fanGroupList.push(spinner);
  });

  // 7. Outer Precision Orbital Wireframe Brackets
  const outerRingGeo = trackGeo(new THREE.TorusGeometry(2.15, 0.008, 8, 96));
  const outerRingMat = trackMat(
    new THREE.MeshBasicMaterial({
      color: 0xa3e635,
      transparent: true,
      opacity: 0.16,
    }),
  );
  const outerRing = new THREE.Mesh(outerRingGeo, outerRingMat);
  outerRing.rotation.x = Math.PI / 2.7;
  outerRing.rotation.y = -0.3;
  scene.add(outerRing);

  // Studio Three-Point Hardware Lighting
  const ambient = new THREE.AmbientLight(0xd9e3dc, 0.7);
  const keyLight = new THREE.DirectionalLight(0xf8faf9, 2.2);
  keyLight.position.set(4.5, 5.5, 6);
  const coolFill = new THREE.DirectionalLight(0x7dd3fc, 0.85);
  coolFill.position.set(-5, 2, -2);
  const voltRim = new THREE.PointLight(0xa3e635, 3.6, 12);
  voltRim.position.set(-2.4, -1.3, 3.0);
  scene.add(ambient, keyLight, coolFill, voltRim);

  const resize = () => {
    const width = container.clientWidth || 440;
    const height = container.clientHeight || 400;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
  };

  resize();
  container.appendChild(canvas);
  container.classList.add("is-3d-ready");

  let activePreset: HeroPreset = "iso";
  let targetX = PRESETS.iso.rotX;
  let targetY = PRESETS.iso.rotY;
  let targetZ = PRESETS.iso.camZ;
  let pointerOffsetX = 0;
  let pointerOffsetY = 0;

  const onPointerMove = (event: PointerEvent) => {
    const rect = container.getBoundingClientRect();
    const nx = ((event.clientX - rect.left) / Math.max(rect.width, 1)) * 2 - 1;
    const ny = ((event.clientY - rect.top) / Math.max(rect.height, 1)) * 2 - 1;
    pointerOffsetY = nx * 0.28;
    pointerOffsetX = ny * 0.16;
  };
  const onPointerLeave = () => {
    pointerOffsetX = 0;
    pointerOffsetY = 0;
  };
  container.addEventListener("pointermove", onPointerMove, { passive: true });
  container.addEventListener("pointerleave", onPointerLeave, { passive: true });

  const presetButtons = $$<HTMLButtonElement>("[data-hero-preset]");
  const onPresetClick = (event: Event) => {
    const button = event.currentTarget as HTMLButtonElement;
    const preset = (button.dataset.heroPreset || "iso") as HeroPreset;
    if (!(preset in PRESETS)) return;
    activePreset = preset;
    targetX = PRESETS[preset].rotX;
    targetY = PRESETS[preset].rotY;
    targetZ = PRESETS[preset].camZ;
    presetButtons.forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn === button));
    });
  };
  presetButtons.forEach((btn) => btn.addEventListener("click", onPresetClick));

  let isVisible = true;
  let rafId = 0;
  const clock = new THREE.Clock();

  const renderFrame = () => {
    if (!isVisible) return;
    const elapsed = clock.getElapsedTime();
    const swayY = Math.sin(elapsed * 0.45) * 0.08;
    const swayX = Math.cos(elapsed * 0.35) * 0.04;
    const desiredX = targetX + pointerOffsetX + swayX;
    const desiredY = targetY + pointerOffsetY + swayY;

    root.rotation.x += (desiredX - root.rotation.x) * 0.06;
    root.rotation.y += (desiredY - root.rotation.y) * 0.06;
    camera.position.z += (targetZ - camera.position.z) * 0.06;

    // Gentle floating GPU assembly depth cue when inspected
    const gpuFloat = activePreset === "gpu" ? 0.48 : 0.34;
    gpuGroup.position.z += (gpuFloat - gpuGroup.position.z) * 0.07;

    fanGroupList.forEach((fan, idx) => {
      fan.rotation.z = elapsed * (idx === 1 ? -4.2 : 4.2);
    });
    cpuHalo.rotation.z = elapsed * 0.65;
    outerRing.rotation.z = elapsed * 0.12;

    renderer.render(scene, camera);
    rafId = window.requestAnimationFrame(renderFrame);
  };

  const observer = new IntersectionObserver(
    (entries) => {
      const visible = entries[0]?.isIntersecting ?? true;
      if (visible && !isVisible) {
        isVisible = true;
        clock.getDelta();
        rafId = window.requestAnimationFrame(renderFrame);
      } else if (!visible && isVisible) {
        isVisible = false;
        window.cancelAnimationFrame(rafId);
      }
    },
    { threshold: 0.05 },
  );
  observer.observe(container);

  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(container);
  rafId = window.requestAnimationFrame(renderFrame);

  return () => {
    window.cancelAnimationFrame(rafId);
    observer.disconnect();
    resizeObserver.disconnect();
    container.removeEventListener("pointermove", onPointerMove);
    container.removeEventListener("pointerleave", onPointerLeave);
    presetButtons.forEach((btn) => btn.removeEventListener("click", onPresetClick));
    geometries.forEach((geo) => geo.dispose());
    materials.forEach((mat) => mat.dispose());
    renderer.dispose();
    canvas.remove();
    container.classList.remove("is-3d-ready");
  };
}
