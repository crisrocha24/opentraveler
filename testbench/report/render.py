"""Headless isometric thumbnails: STEP -> OCCT tessellation -> numpy z-buffer -> PNG.

No GPU, no display, no extra dependency (PNG is written with zlib). Faces are
flat-shaded; B-rep face boundaries with a crease and silhouettes are drawn as
dark lines so holes and pockets read clearly at thumbnail size.
"""

from __future__ import annotations

import math
import struct
import zlib

import numpy as np

VIEW = np.array([1.0, -1.0, 0.85])  # camera direction (towards the viewer): front-right-top iso
LIGHT = np.array([0.35, -0.55, 1.0])
BASE = np.array([150.0, 170.0, 192.0])  # steel blue-grey
EDGE = np.array([38.0, 44.0, 54.0])


def _basis():
    d = VIEW / np.linalg.norm(VIEW)
    right = np.cross(np.array([0.0, 0.0, 1.0]), d)
    right /= np.linalg.norm(right)
    up = np.cross(d, right)
    return right, up, d


def tessellate(shape, tol: float | None = None):
    """(vertices (n,3), triangles (m,3), face id per triangle (m,))"""
    bb = shape.bounding_box()
    diag = math.dist((bb.min.X, bb.min.Y, bb.min.Z), (bb.max.X, bb.max.Y, bb.max.Z)) or 1.0
    tol = tol or diag / 400.0
    vs, ts, fid = [], [], []
    n = 0
    for i, f in enumerate(shape.faces()):
        try:
            v, t = f.tessellate(tol, 0.3)
        except Exception:
            continue
        if not t:
            continue
        vs.extend((p.X, p.Y, p.Z) for p in v)
        ts.extend((a + n, b + n, c + n) for a, b, c in t)
        fid.extend([i] * len(t))
        n += len(v)
    return np.asarray(vs, float), np.asarray(ts, int), np.asarray(fid, int)


def rasterize(V, T, F, w: int = 320, h: int = 240, ss: int = 2) -> np.ndarray:
    """RGBA uint8 image (h, w, 4), transparent background."""
    W, H = w * ss, h * ss
    right, up, d = _basis()
    sx, sy, sz = V @ right, V @ up, V @ d
    pad = 0.08
    span = max((sx.max() - sx.min()) / (1 - 2 * pad) / W, (sy.max() - sy.min()) / (1 - 2 * pad) / H, 1e-9)
    cx, cy = (sx.max() + sx.min()) / 2, (sy.max() + sy.min()) / 2
    px = (sx - cx) / span + W / 2
    py = H / 2 - (sy - cy) / span
    zbuf = np.full((H, W), -np.inf)
    shade = np.zeros((H, W))
    fbuf = np.full((H, W), -1, int)
    nbuf = np.zeros((H, W, 3))
    L = LIGHT / np.linalg.norm(LIGHT)
    a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    nrm = np.cross(b - a, c - a)
    ln = np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm = np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0)
    facing = nrm @ d
    nrm[facing < 0] *= -1  # robust to winding; the z-buffer hides back faces anyway
    inten = 0.38 + 0.62 * np.clip(nrm @ L, 0, 1)
    for k in range(len(T)):
        i0, i1, i2 = T[k]
        x = np.array([px[i0], px[i1], px[i2]])
        y = np.array([py[i0], py[i1], py[i2]])
        z = np.array([sz[i0], sz[i1], sz[i2]])
        x0, x1 = max(int(math.floor(x.min())), 0), min(int(math.ceil(x.max())), W - 1)
        y0, y1 = max(int(math.floor(y.min())), 0), min(int(math.ceil(y.max())), H - 1)
        if x1 < x0 or y1 < y0:
            continue
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        zz = w0 * z[0] + w1 * z[1] + w2 * z[2]
        sub = zbuf[y0:y1 + 1, x0:x1 + 1]
        upd = inside & (zz > sub)
        sub[upd] = zz[upd]
        shade[y0:y1 + 1, x0:x1 + 1][upd] = inten[k]
        fbuf[y0:y1 + 1, x0:x1 + 1][upd] = F[k]
        nbuf[y0:y1 + 1, x0:x1 + 1][upd] = nrm[k]
    filled = fbuf >= 0
    # edges: face-id change with a crease, or silhouette against background
    edge = np.zeros((H, W), bool)
    for dy, dx in ((0, 1), (1, 0)):
        fa, fb = fbuf[: H - dy, : W - dx], fbuf[dy:, dx:]
        na, nb = nbuf[: H - dy, : W - dx], nbuf[dy:, dx:]
        crease = (na * nb).sum(-1) < 0.985
        e = (fa != fb) & (((fa >= 0) & (fb >= 0) & crease) | ((fa >= 0) ^ (fb >= 0)))
        edge[: H - dy, : W - dx] |= e
    rgb = shade[..., None] * BASE[None, None, :]
    rgb[edge] = EDGE
    alpha = np.where(filled | edge, 255.0, 0.0)
    img = np.concatenate([rgb, alpha[..., None]], -1)
    img = img.reshape(h, ss, w, ss, 4).mean(axis=(1, 3))
    return np.clip(img, 0, 255).astype(np.uint8)


def write_png(path: str, img: np.ndarray) -> None:
    h, w, c = img.shape
    raw = b"".join(b"\x00" + img[y].tobytes() for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def render_step(step_path: str, png_path: str, w: int = 320, h: int = 240) -> None:
    from build123d import import_step

    shape = import_step(step_path)
    V, T, F = tessellate(shape)
    write_png(png_path, rasterize(V, T, F, w, h))
