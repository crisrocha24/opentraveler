import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { api } from "../api";

const BASE = new THREE.Color("#b9bec5");
const HIGHLIGHT = new THREE.Color("#f0a020");

interface Ctx {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  faces: Map<number, THREE.Mesh[]>;
  box: THREE.Box3 | null;
  render: () => void;
}

function faceIndex(o: THREE.Object3D | null): number | null {
  for (let n: THREE.Object3D | null = o; n; n = n.parent) {
    const m = /^face_(\d+)$/.exec(n.name);
    if (m) return Number(m[1]);
  }
  return null;
}

type View = "iso" | "top" | "front" | "right";

function placeCamera(c: Ctx, view: View) {
  if (!c.box) return;
  const center = c.box.getCenter(new THREE.Vector3());
  const size = c.box.getSize(new THREE.Vector3()).length() || 1;
  const dir = {
    iso: new THREE.Vector3(1, 0.9, 1.2),
    top: new THREE.Vector3(0, 1, 0.0001),
    front: new THREE.Vector3(0, 0, 1),
    right: new THREE.Vector3(1, 0, 0),
  }[view].normalize();
  const dist = size / (2 * Math.tan((c.camera.fov * Math.PI) / 360)) * 1.05;
  c.camera.position.copy(center).addScaledVector(dir, dist);
  c.camera.near = size / 200;
  c.camera.far = size * 50;
  c.camera.updateProjectionMatrix();
  c.controls.target.copy(center);
  c.controls.update();
  c.render();
}

export function Viewer(props: {
  draftId: string;
  glbName: string | null;
  highlight: number[];
  label?: string | null;
  onPickFace?: (face: number) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const ctx = useRef<Ctx | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error" | "none">(props.glbName ? "loading" : "none");
  const [err, setErr] = useState("");
  const [hover, setHover] = useState<number | null>(null);
  const pickRef = useRef(props.onPickFace);
  pickRef.current = props.onPickFace;

  // renderer lifecycle
  useEffect(() => {
    const el = host.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor("#e9ecef");
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight("#ffffff", "#8a9099", 1.6));
    const key = new THREE.DirectionalLight("#ffffff", 1.6);
    key.position.set(1, 2, 1.5);
    scene.add(key);
    const fill = new THREE.DirectionalLight("#ffffff", 0.5);
    fill.position.set(-1.5, -0.5, -1);
    scene.add(fill);
    const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 10000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = false;
    const c: Ctx = {
      renderer, scene, camera, controls, faces: new Map(), box: null,
      render: () => renderer.render(scene, camera),
    };
    // keep the lights fixed to the camera so every view is lit
    controls.addEventListener("change", () => { key.position.copy(camera.position); c.render(); });
    ctx.current = c;

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      c.render();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();

    const ray = new THREE.Raycaster();
    const pick = (ev: PointerEvent): number | null => {
      const r = renderer.domElement.getBoundingClientRect();
      const p = new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(p, camera);
      const meshes = [...c.faces.values()].flat();
      const hit = ray.intersectObjects(meshes, false)[0];
      return hit ? faceIndex(hit.object) : null;
    };
    let down: [number, number] | null = null;
    const onDown = (e: PointerEvent) => { down = [e.clientX, e.clientY]; };
    const onUp = (e: PointerEvent) => {
      if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 4) {
        const f = pick(e);
        if (f != null) pickRef.current?.(f);
      }
      down = null;
    };
    const onMove = (e: PointerEvent) => { if (!down) setHover(pick(e)); };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);
    renderer.domElement.addEventListener("pointermove", onMove);
    renderer.domElement.addEventListener("pointerleave", () => setHover(null));

    return () => {
      ro.disconnect();
      controls.dispose();
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose?.();
        const mat = m.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(mat)) mat.forEach((x) => x.dispose()); else mat?.dispose?.();
      });
      renderer.dispose();
      el.removeChild(renderer.domElement);
      ctx.current = null;
    };
  }, []);

  // load model
  useEffect(() => {
    const name = props.glbName;
    if (!name) { setState("none"); return; }
    let cancelled = false;
    setState("loading");
    (async () => {
      try {
        const buf = await (await api()).getFile(props.draftId, name, "binary");
        const gltf = await new GLTFLoader().parseAsync(buf, "");
        const c = ctx.current;
        if (cancelled || !c) return;
        const root = gltf.scene;
        c.faces.clear();
        root.traverse((o) => {
          const mesh = o as THREE.Mesh;
          if (!mesh.isMesh) return;
          const src = mesh.material as THREE.MeshStandardMaterial;
          const base = src.color ? src.color.clone() : BASE.clone();
          const mat = new THREE.MeshStandardMaterial({
            color: base, metalness: 0.15, roughness: 0.65, side: THREE.DoubleSide,
            polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
          });
          mat.userData.base = base;
          mesh.material = mat;
          const edges = new THREE.LineSegments(
            new THREE.EdgesGeometry(mesh.geometry, 25),
            new THREE.LineBasicMaterial({ color: "#4a525c", transparent: true, opacity: 0.55 }),
          );
          edges.raycast = () => {};
          mesh.add(edges);
          const f = faceIndex(mesh);
          if (f != null) c.faces.set(f, [...(c.faces.get(f) ?? []), mesh]);
        });
        c.scene.add(root);
        c.box = new THREE.Box3().setFromObject(root);
        placeCamera(c, "iso");
        setState("ready");
      } catch (e) {
        if (!cancelled) { setErr(String((e as Error).message ?? e)); setState("error"); }
      }
    })();
    return () => {
      cancelled = true;
      const c = ctx.current;
      if (c) {
        for (const o of [...c.scene.children]) if (o.type === "Group" || o.type === "Object3D") c.scene.remove(o);
        c.faces.clear();
        c.render();
      }
    };
  }, [props.draftId, props.glbName]);

  // highlight
  const hl = props.highlight.join(",");
  useEffect(() => {
    const c = ctx.current;
    if (!c || state !== "ready") return;
    const set = new Set(props.highlight);
    for (const [f, meshes] of c.faces) {
      for (const m of meshes) {
        const mat = m.material as THREE.MeshStandardMaterial;
        const on = set.has(f);
        mat.color.copy(on ? HIGHLIGHT : (mat.userData.base as THREE.Color));
        mat.emissive.set(on ? "#5a3200" : "#000000");
        mat.transparent = set.size > 0 && !on;
        mat.opacity = set.size > 0 && !on ? 0.55 : 1;
        mat.depthWrite = !(set.size > 0 && !on);
        mat.needsUpdate = true;
      }
    }
    c.render();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hl, state]);

  const setView = (v: View) => { if (ctx.current) placeCamera(ctx.current, v); };

  return (
    <div className="viewer">
      <div ref={host} style={{ position: "absolute", inset: 0 }} />
      {state === "ready" && (
        <div className="viewer-hud">
          <button className="btn small" onClick={() => setView("iso")}>Iso</button>
          <button className="btn small" onClick={() => setView("top")}>Top</button>
          <button className="btn small" onClick={() => setView("front")}>Front</button>
          <button className="btn small" onClick={() => setView("right")}>Right</button>
        </div>
      )}
      {state === "loading" && <div className="viewer-msg">Loading model…</div>}
      {state === "none" && <div className="viewer-msg">No model for this draft.</div>}
      {state === "error" && <div className="viewer-msg">Model failed to load: {err}</div>}
      <div className="viewer-info">
        <span className="box">{props.label ?? "Select an operation or characteristic to highlight its faces."}</span>
        {hover != null && <span className="box num">face_{hover}</span>}
      </div>
    </div>
  );
}
