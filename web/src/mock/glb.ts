// Builds a small binary glTF of the sample bracket from boxes, discs and
// rectangles. One mesh node per B-rep face, named face_<i>, matching the
// face_ids in the sample draft. Pure byte writing; no exporter dependency.

type V = [number, number, number];
interface Prim { pos: number[]; nrm: number[]; idx: number[] }

function quad(p: Prim, a: V, b: V, c: V, d: V, n: V) {
  const base = p.pos.length / 3;
  for (const v of [a, b, c, d]) { p.pos.push(...v); p.nrm.push(...n); }
  p.idx.push(base, base + 1, base + 2, base, base + 2, base + 3);
}

function disc(p: Prim, c: V, r: number, axis: "x" | "z", sign: 1 | -1, seg = 32) {
  const base = p.pos.length / 3;
  const n: V = axis === "z" ? [0, 0, sign] : [sign, 0, 0];
  p.pos.push(...c); p.nrm.push(...n);
  for (let i = 0; i <= seg; i++) {
    const t = (i / seg) * Math.PI * 2;
    const v: V = axis === "z"
      ? [c[0] + r * Math.cos(t), c[1] + r * Math.sin(t), c[2]]
      : [c[0], c[1] + r * Math.cos(t), c[2] + r * Math.sin(t)];
    p.pos.push(...v); p.nrm.push(...n);
  }
  for (let i = 1; i <= seg; i++) {
    if (sign > 0) p.idx.push(base, base + i, base + i + 1);
    else p.idx.push(base, base + i + 1, base + i);
  }
}

/** The 6 faces of an axis-aligned box, in order: -z, +z, -x, +x, -y, +y. */
function boxFaces(x0: number, y0: number, z0: number, x1: number, y1: number, z1: number): Array<(p: Prim) => void> {
  return [
    (p) => quad(p, [x0, y0, z0], [x0, y1, z0], [x1, y1, z0], [x1, y0, z0], [0, 0, -1]),
    (p) => quad(p, [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1], [0, 0, 1]),
    (p) => quad(p, [x0, y0, z0], [x0, y0, z1], [x0, y1, z1], [x0, y1, z0], [-1, 0, 0]),
    (p) => quad(p, [x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1], [1, 0, 0]),
    (p) => quad(p, [x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1], [0, -1, 0]),
    (p) => quad(p, [x0, y1, z0], [x0, y1, z1], [x1, y1, z1], [x1, y1, z0], [0, 1, 0]),
  ];
}

const E = 0.15; // decal lift above the parent face, mm

/** face index -> geometry. Keep in sync with sample.ts features. */
function faces(): Prim[] {
  const base = boxFaces(0, 0, 0, 120, 80, 15); // 0..5
  const top = boxFaces(0, 0, 15, 120, 50, 25); // block on the front half
  const list: Array<(p: Prim) => void> = [
    ...base, // 0 bottom, 1 ledge top, 2 -x, 3 +x, 4 front, 5 back
    top[1], // 6 raised top
    top[2], // 7 -x
    top[3], // 8 +x
    top[4], // 9 front
    top[5], // 10 step wall
    (p) => disc(p, [15, 65, 15 + E], 4.25, "z", 1), // 11 hole Ø8.5 ledge
    (p) => disc(p, [105, 65, 15 + E], 4.25, "z", 1), // 12
    (p) => disc(p, [30, 25, 25 + E], 3.3, "z", 1), // 13 hole Ø6.6 raised
    (p) => disc(p, [90, 25, 25 + E], 3.3, "z", 1), // 14
    (p) => quad(p, [40, 13, 25 + E], [80, 13, 25 + E], [80, 37, 25 + E], [40, 37, 25 + E], [0, 0, 1]), // 15 pocket
    (p) => disc(p, [120 + E, 25, 20], 3.0, "x", 1), // 16 M6 tapped hole, +X face
  ];
  return list.map((fn) => { const p: Prim = { pos: [], nrm: [], idx: [] }; fn(p); return p; });
}

export function buildSampleGlb(): ArrayBuffer {
  const prims = faces();
  const bufferViews: object[] = [];
  const accessors: object[] = [];
  const meshes: object[] = [];
  const nodes: object[] = [];
  let offset = 0;
  const chunks: ArrayBuffer[] = [];

  const push = (data: ArrayBuffer, target: number) => {
    const pad = (4 - (data.byteLength % 4)) % 4;
    bufferViews.push({ buffer: 0, byteOffset: offset, byteLength: data.byteLength, target });
    chunks.push(data);
    if (pad) chunks.push(new ArrayBuffer(pad));
    offset += data.byteLength + pad;
    return bufferViews.length - 1;
  };

  prims.forEach((p, i) => {
    const pos = new Float32Array(p.pos);
    const nrm = new Float32Array(p.nrm);
    const idx = new Uint16Array(p.idx);
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    for (let k = 0; k < pos.length; k += 3) for (let a = 0; a < 3; a++) {
      min[a] = Math.min(min[a], pos[k + a]); max[a] = Math.max(max[a], pos[k + a]);
    }
    const bvP = push(pos.buffer, 34962), bvN = push(nrm.buffer, 34962), bvI = push(idx.buffer, 34963);
    accessors.push({ bufferView: bvP, componentType: 5126, count: pos.length / 3, type: "VEC3", min, max });
    accessors.push({ bufferView: bvN, componentType: 5126, count: nrm.length / 3, type: "VEC3" });
    accessors.push({ bufferView: bvI, componentType: 5123, count: idx.length, type: "SCALAR" });
    const a = accessors.length;
    meshes.push({ name: `face_${i}`, primitives: [{ attributes: { POSITION: a - 3, NORMAL: a - 2 }, indices: a - 1, material: i >= 11 ? 1 : 0 }] });
    nodes.push({ name: `face_${i}`, mesh: i });
  });

  const gltf = {
    asset: { version: "2.0", generator: "mfgr-web mock" },
    scene: 0,
    // glTF is Y-up; the part is modelled Z-up, so rotate the root -90° about X.
    scenes: [{ nodes: [prims.length] }],
    nodes: [...nodes, { name: "part", children: prims.map((_, i) => i), rotation: [-Math.SQRT1_2, 0, 0, Math.SQRT1_2] }],
    meshes,
    materials: [
      { name: "body", pbrMetallicRoughness: { baseColorFactor: [0.72, 0.74, 0.77, 1], metallicFactor: 0.2, roughnessFactor: 0.6 }, doubleSided: true },
      { name: "feature", pbrMetallicRoughness: { baseColorFactor: [0.35, 0.37, 0.4, 1], metallicFactor: 0.2, roughnessFactor: 0.6 }, doubleSided: true },
    ],
    accessors,
    bufferViews,
    buffers: [{ byteLength: offset }],
  };

  const enc = new TextEncoder();
  let jsonBytes = enc.encode(JSON.stringify(gltf));
  const jpad = (4 - (jsonBytes.length % 4)) % 4;
  if (jpad) { const j = new Uint8Array(jsonBytes.length + jpad); j.set(jsonBytes); j.fill(0x20, jsonBytes.length); jsonBytes = j; }

  const total = 12 + 8 + jsonBytes.length + 8 + offset;
  const out = new ArrayBuffer(total);
  const dv = new DataView(out);
  const u8 = new Uint8Array(out);
  dv.setUint32(0, 0x46546c67, true); // "glTF"
  dv.setUint32(4, 2, true);
  dv.setUint32(8, total, true);
  dv.setUint32(12, jsonBytes.length, true);
  dv.setUint32(16, 0x4e4f534a, true); // "JSON"
  u8.set(jsonBytes, 20);
  let o = 20 + jsonBytes.length;
  dv.setUint32(o, offset, true);
  dv.setUint32(o + 4, 0x004e4942, true); // "BIN\0"
  o += 8;
  for (const c of chunks) { u8.set(new Uint8Array(c), o); o += c.byteLength; }
  return out;
}
