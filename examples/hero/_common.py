"""Shared helpers for the hero example parts. Units: mm."""

from __future__ import annotations

import math
from pathlib import Path

from build123d import Face, Part, Vector, Wire, export_step, extrude


def tangent_hull(c1: tuple[float, float], r1: float, c2: tuple[float, float], r2: float):
    """Points of the quadrilateral joining two circles along their outer tangents.

    The union of this polygon and both circles is the convex hull of the circles.
    """
    (x1, y1), (x2, y2) = c1, c2
    dx, dy = x2 - x1, y2 - y1
    d = math.hypot(dx, dy)
    base = math.atan2(dy, dx)
    theta = math.acos((r1 - r2) / d)
    pts = []
    for sgn in (1, -1):
        a = base + sgn * theta
        pts.append((x1 + r1 * math.cos(a), y1 + r1 * math.sin(a)))
        pts.append((x2 + r2 * math.cos(a), y2 + r2 * math.sin(a)))
    # order: c1+, c2+, c2-, c1-
    return [pts[0], pts[1], pts[3], pts[2]]


def prism(points: list[tuple[float, float, float]], direction: tuple[float, float, float]) -> Part:
    """Extrude a planar polygon (3D points) along `direction` (its length is the distance)."""
    wire = Wire.make_polygon([Vector(*p) for p in points], close=True)
    try:
        face = Face(wire)
    except Exception:  # older build123d
        face = Face.make_from_wires(wire)
    v = Vector(*direction)
    return extrude(face, amount=v.length, dir=v.normalized())


def edges_where(shape, pred):
    return [e for e in shape.edges() if pred(e)]


def near(a: float, b: float, tol: float = 1e-3) -> bool:
    return abs(a - b) < tol


def try_op(fn, shape, label: str):
    """Apply an optional cosmetic operation; keep the shape unchanged if OCCT refuses."""
    try:
        out = fn(shape)
        if out is not None and valid(out):
            return out
    except Exception as exc:  # noqa: BLE001
        print(f"  note: skipped {label}: {exc}")
    return shape


def save(part, name: str, out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.step"
    export_step(part, str(path))
    return path


def gtype(edge) -> str:
    """Geometry type name ("LINE", "CIRCLE", ...) across build123d versions."""
    g = edge.geom_type
    g = g() if callable(g) else g
    return getattr(g, "name", str(g)).upper()


def valid(shape) -> bool:
    v = shape.is_valid
    return bool(v() if callable(v) else v)


def inset_polygon(pts: list[tuple[float, float]], d: float) -> list[tuple[float, float]]:
    """Offset a convex polygon inward by d (mitred corners). Works for either winding."""
    n = len(pts)
    area = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))
    sgn = 1.0 if area > 0 else -1.0
    lines = []
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        ex, ey = x2 - x1, y2 - y1
        L = math.hypot(ex, ey)
        nx, ny = -ey / L * sgn, ex / L * sgn  # inward normal
        lines.append(((x1 + nx * d, y1 + ny * d), (ex, ey)))
    out = []
    for i in range(n):
        (p, r), (q, s) = lines[i - 1], lines[i]
        den = r[0] * s[1] - r[1] * s[0]
        t = ((q[0] - p[0]) * s[1] - (q[1] - p[1]) * s[0]) / den
        out.append((p[0] + t * r[0], p[1] + t * r[1]))
    return out
