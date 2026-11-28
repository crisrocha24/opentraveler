"""Binary glTF (GLB) export with one mesh node per B-rep face.

Node ``face_<i>`` (with ``extras.face_id == i``) holds the triangles of face id ``i``,
so the viewer can map a picked triangle straight back to a feature's ``face_ids``.
Coordinates stay in millimetres in part space; the root node ``part`` carries a
-90 deg X rotation so Z-up CAD data shows upright in Y-up glTF viewers.
"""

from __future__ import annotations

import json
import struct

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location

from ._occ import bbox, face_list

FLOAT, UINT = 5126, 5125
ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER = 34962, 34963


def _face_mesh(face) -> tuple[np.ndarray, np.ndarray] | None:
    loc = TopLoc_Location()
    tri = BRep_Tool.Triangulation_s(face, loc)
    if tri is None or tri.NbTriangles() == 0:
        return None
    trsf = loc.Transformation()
    pts = np.empty((tri.NbNodes(), 3), dtype=np.float64)
    for i in range(1, tri.NbNodes() + 1):
        p = tri.Node(i).Transformed(trsf)
        pts[i - 1] = (p.X(), p.Y(), p.Z())
    rev = face.Orientation() == TopAbs_REVERSED
    idx = np.empty((tri.NbTriangles(), 3), dtype=np.uint32)
    for i in range(1, tri.NbTriangles() + 1):
        t = tri.Triangle(i)
        a, b, c = t.Value(1) - 1, t.Value(2) - 1, t.Value(3) - 1
        idx[i - 1] = (a, c, b) if rev else (a, b, c)
    return pts, idx


def _normals(pts: np.ndarray, idx: np.ndarray) -> np.ndarray:
    n = np.zeros_like(pts)
    tri = pts[idx]
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    for k in range(3):
        np.add.at(n, idx[:, k], fn)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    ln[ln == 0] = 1.0
    return n / ln


def export_glb(shape, path: str) -> int:
    """Tessellate and write `path`. Returns the number of face nodes written."""
    lo, hi = bbox(shape)
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    BRepMesh_IncrementalMesh(shape, max(0.01, diag * 1e-3), False, 0.35, True)
    faces = face_list(shape)

    blob = bytearray()
    views, accessors, meshes, nodes = [], [], [], []

    def add_view(data: bytes, target: int) -> int:
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), "target": target})
        blob.extend(data)
        return len(views) - 1

    for i, f in enumerate(faces):
        node = {"name": f"face_{i}", "extras": {"face_id": i}}
        m = _face_mesh(f)
        if m is not None:
            pts, idx = m
            nrm = _normals(pts, idx)
            p32 = pts.astype(np.float32)
            vp = add_view(p32.tobytes(), ARRAY_BUFFER)
            vn = add_view(nrm.astype(np.float32).tobytes(), ARRAY_BUFFER)
            vi = add_view(idx.astype(np.uint32).tobytes(), ELEMENT_ARRAY_BUFFER)
            accessors.append({
                "bufferView": vp, "componentType": FLOAT, "count": len(p32), "type": "VEC3",
                "min": [float(x) for x in p32.min(axis=0)], "max": [float(x) for x in p32.max(axis=0)],
            })
            ap = len(accessors) - 1
            accessors.append({"bufferView": vn, "componentType": FLOAT, "count": len(p32), "type": "VEC3"})
            an = len(accessors) - 1
            accessors.append({"bufferView": vi, "componentType": UINT, "count": int(idx.size), "type": "SCALAR"})
            ai = len(accessors) - 1
            meshes.append({
                "name": f"face_{i}",
                "primitives": [{"attributes": {"POSITION": ap, "NORMAL": an}, "indices": ai, "mode": 4}],
            })
            node["mesh"] = len(meshes) - 1
        nodes.append(node)

    root = {"name": "part", "rotation": [-0.7071067811865476, 0.0, 0.0, 0.7071067811865476],
            "children": list(range(1, len(nodes) + 1))}
    while len(blob) % 4:
        blob.append(0)
    doc = {
        "asset": {"version": "2.0", "generator": "mfgr.geometry", "extras": {"units": "mm"}},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [root] + nodes,
        "meshes": meshes,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    if not meshes:
        for k in ("meshes", "accessors", "bufferViews", "buffers"):
            doc.pop(k)
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    chunks = struct.pack("<II", len(js), 0x4E4F534A) + js
    if meshes:
        chunks += struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)))
        fh.write(chunks)
    return len(nodes)
