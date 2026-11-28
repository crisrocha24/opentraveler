import { useEffect, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { api } from "../api";
import { useDark } from "./theme";

// One offscreen renderer shared by every card; renders are queued so a long
// list never holds more than one WebGL context for thumbnails.
let shared: { renderer: THREE.WebGLRenderer; env: THREE.Texture } | null = null;
let queue: Promise<unknown> = Promise.resolve();
const cache = new Map<string, Promise<string>>();

function renderer() {
  if (!shared) {
    const r = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    r.setPixelRatio(1);
    r.setSize(520, 390, false);
    r.toneMapping = THREE.NeutralToneMapping;
    const pm = new THREE.PMREMGenerator(r);
    const env = pm.fromScene(new RoomEnvironment(), 0.04).texture;
    pm.dispose();
    shared = { renderer: r, env };
  }
  return shared;
}

async function renderGlb(draftId: string, dark: boolean): Promise<string> {
  const buf = await (await api()).getFile(draftId, "model.glb", "binary");
  const gltf = await new GLTFLoader().parseAsync(buf, "");
  const { renderer: r, env } = renderer();
  const scene = new THREE.Scene();
  scene.environment = env;
  scene.add(new THREE.HemisphereLight("#ffffff", "#8090a0", 0.6));
  const key = new THREE.DirectionalLight("#ffffff", 1.6);
  key.position.set(1, 2, 1.4);
  scene.add(key);
  const mat = new THREE.MeshStandardMaterial({ color: dark ? "#aab3bd" : "#c9d0d8", metalness: 0.45, roughness: 0.38, side: THREE.DoubleSide });
  const edge = new THREE.LineBasicMaterial({ color: "#26303a", transparent: true, opacity: 0.55 });
  gltf.scene.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    m.material = mat;
    m.add(new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 28), edge));
  });
  scene.add(gltf.scene);
  const box = new THREE.Box3().setFromObject(gltf.scene);
  const s = box.getBoundingSphere(new THREE.Sphere());
  const cam = new THREE.PerspectiveCamera(26, 4 / 3, s.radius / 50, s.radius * 50);
  const dir = new THREE.Vector3(1, 0.8, 1.2).normalize();
  cam.position.copy(s.center).addScaledVector(dir, s.radius / Math.sin((26 * Math.PI) / 360) * 1.02);
  cam.lookAt(s.center);
  r.render(scene, cam);
  const url = r.domElement.toDataURL("image/png");
  scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose?.(); });
  mat.dispose(); edge.dispose();
  return url;
}

function glbThumb(draftId: string, dark: boolean): Promise<string> {
  const k = `${draftId}|${dark}`;
  let p = cache.get(k);
  if (!p) {
    p = queue.then(() => renderGlb(draftId, dark));
    queue = p.catch(() => undefined);
    cache.set(k, p);
  }
  return p;
}

/** Part thumbnail: the given image, or a render of the draft's model.glb. */
export function Thumb(props: { draftId: string; thumb?: { light: string; dark: string } | null; alt: string }) {
  const dark = useDark();
  const given = props.thumb ? (dark ? props.thumb.dark : props.thumb.light) : null;
  const [src, setSrc] = useState<string | null>(given);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (given) { setSrc(given); return; }
    let off = false;
    setSrc(null);
    glbThumb(props.draftId, dark).then((u) => { if (!off) setSrc(u); }, () => { if (!off) setFailed(true); });
    return () => { off = true; };
  }, [given, props.draftId, dark]);
  if (failed) return <div className="thumb empty" aria-label="No model" />;
  if (!src) return <div className="thumb sk" aria-label="Rendering thumbnail" />;
  return <img className="thumb" src={src} alt={props.alt} draggable={false} />;
}
