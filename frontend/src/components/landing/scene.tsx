import { Canvas, useFrame } from "@react-three/fiber";
import { Sparkles, useGLTF } from "@react-three/drei";
import { Component, Suspense, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Mesh, MeshStandardMaterial, type Group } from "three";

type DragState = { x: number; y: number; active: boolean; lastX: number; lastY: number };

const ids = ["hero", "architecture", "capabilities", "modalities", "get-started"] as const;
const desktopPoses = [
  { x: 0.48, y: 0.05, scale: 1.18, spin: 0.15 },
  { x: -0.5, y: -0.05, scale: 0.87, spin: 0.9 },
  { x: 0.48, y: -0.08, scale: 0.78, spin: 1.75 },
  { x: -0.48, y: -0.06, scale: 0.84, spin: 2.7 },
  { x: 0.54, y: -0.28, scale: 0.82, spin: 3.8 },
];
const mobilePoses = [
  { x: 0, y: 0.6, scale: 0.62, spin: 0.15 },
  { x: 0.55, y: -0.58, scale: 0.44, spin: 0.9 },
  { x: 0.55, y: -0.62, scale: 0.42, spin: 1.75 },
  { x: -0.54, y: -0.62, scale: 0.43, spin: 2.7 },
  { x: 0.54, y: -0.62, scale: 0.42, spin: 3.8 },
];

function interpolate(a: number, b: number, amount: number) {
  return a + (b - a) * amount;
}

function currentPose(mobile: boolean, centers: number[]) {
  const poses = mobile ? mobilePoses : desktopPoses;
  const center = window.scrollY + window.innerHeight * 0.5;
  if (centers.length !== ids.length) return poses[0]!;
  const last = centers.length - 1;
  if (center <= (centers[0] ?? 0)) return poses[0]!;
  if (center >= (centers[last] ?? Infinity)) return poses[last]!;
  for (let index = 0; index < last; index += 1) {
    const start = centers[index]!;
    const end = centers[index + 1]!;
    if (center <= end) {
      const amount = Math.max(0, Math.min(1, (center - start) / Math.max(1, end - start)));
      const a = poses[index]!;
      const b = poses[index + 1]!;
      return {
        x: interpolate(a.x, b.x, amount),
        y: interpolate(a.y, b.y, amount),
        scale: interpolate(a.scale, b.scale, amount),
        spin: interpolate(a.spin, b.spin, amount),
      };
    }
  }
  return poses[last]!;
}

function NeuralModel({ mobile, drag, onReady }: { mobile: boolean; drag: React.RefObject<DragState>; onReady: () => void }) {
  const path = mobile ? "/media/neural-core-mobile.glb" : "/media/neural-core.glb";
  const { scene } = useGLTF(path);
  const model = useMemo(() => scene.clone(true), [scene]);
  useEffect(() => {
    model.traverse((object) => {
      if (!(object instanceof Mesh)) return;
      const materials = (Array.isArray(object.material) ? object.material : [object.material]).map((material) => material.clone());
      object.material = Array.isArray(object.material) ? materials : materials[0]!;
      for (const material of materials) {
        if (material instanceof MeshStandardMaterial) {
          material.roughness = Math.min(material.roughness, 0.48);
          material.metalness = Math.max(material.metalness, 0.14);
          material.needsUpdate = true;
        }
      }
    });
  }, [model]);
  const rig = useRef<Group>(null);
  const sectionCenters = useRef<number[]>([]);
  useEffect(() => onReady(), [onReady]);
  useEffect(() => {
    const updateCenters = () => {
      sectionCenters.current = ids.map((id) => {
        const section = document.getElementById(id);
        if (!section) return 0;
        const rect = section.getBoundingClientRect();
        return rect.top + window.scrollY + rect.height * 0.5;
      });
    };
    updateCenters();
    const observer = new ResizeObserver(updateCenters);
    ids.forEach((id) => {
      const section = document.getElementById(id);
      if (section) observer.observe(section);
    });
    window.addEventListener("resize", updateCenters);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", updateCenters);
    };
  }, []);

  useFrame(({ size, clock }, delta) => {
    const group = rig.current;
    if (!group) return;
    const pose = currentPose(mobile, sectionCenters.current);
    const frame = Math.min(delta, 0.05);
    const ease = 1 - Math.exp(-3.2 * frame);
    const height = 2 * Math.tan((40 * Math.PI) / 360) * 7;
    const width = height * (size.width / size.height);
    group.position.x = interpolate(group.position.x, pose.x * width * 0.5, ease);
    group.position.y = interpolate(group.position.y, pose.y * height * 0.5 + Math.sin(clock.elapsedTime * 0.7) * 0.025, ease);
    const modelScale = pose.scale * (mobile ? 0.8 : 1);
    group.scale.setScalar(interpolate(group.scale.x, modelScale, ease));
    group.rotation.y = interpolate(group.rotation.y, pose.spin + drag.current.x, ease);
    group.rotation.x = interpolate(group.rotation.x, -0.12 + drag.current.y, ease);
    group.rotation.z = Math.sin(clock.elapsedTime * 0.35) * 0.025;
  });

  return <group ref={rig}><pointLight color="#9d6dff" intensity={14} distance={5} position={[1.1,1.4,1.4]} /><pointLight color="#69dcff" intensity={9} distance={5} position={[-1.4,-.6,1.2]} /><primitive object={model} /><Sparkles count={mobile ? 18 : 45} scale={mobile ? 2.5 : 3.4} size={1.5} speed={0.28} color="#aa8fff" /></group>;
}

class ModelErrorBoundary extends Component<{ children: ReactNode; onError: () => void }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch() { this.props.onError(); }
  render() { return this.state.failed ? null : this.props.children; }
}

export function NeuralScene({ mobile, reducedMotion, drag }: { mobile: boolean; reducedMotion: boolean; drag: React.RefObject<DragState> }) {
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [canRender] = useState(() => {
    try {
      const canvas = document.createElement("canvas");
      return Boolean(canvas.getContext("webgl2") || canvas.getContext("webgl"));
    } catch {
      return false;
    }
  });
  const showCanvas = !reducedMotion && canRender && !failed;
  return (
    <div className="landing-model-layer" aria-hidden="true">
      <picture className={`landing-model-poster ${ready && showCanvas ? "is-hidden" : ""}`}>
        <source media="(max-width: 760px)" srcSet="/media/neural-core-poster-mobile.webp" />
        <img src="/media/neural-core-poster.webp" alt="" width="900" height="900" />
      </picture>
      {showCanvas && (
        <ModelErrorBoundary onError={() => setFailed(true)}>
          <Suspense fallback={null}>
            <Canvas
              className="landing-model-canvas"
              camera={{ fov: 40, near: 0.1, far: 100, position: [0, 0, 7] }}
              dpr={mobile ? [1, 1.3] : [1, 1.75]}
              gl={{ alpha: true, antialias: !mobile, powerPreference: "high-performance" }}
            >
              <ambientLight intensity={1.2} color="#a796ff" />
              <directionalLight intensity={2.4} color="#b78fff" position={[3, 4, 5]} />
              <directionalLight intensity={1.7} color="#61d8f3" position={[-4, -1, -3]} />
              <NeuralModel mobile={mobile} drag={drag} onReady={() => setReady(true)} />
            </Canvas>
          </Suspense>
        </ModelErrorBoundary>
      )}
    </div>
  );
}

export type { DragState };
