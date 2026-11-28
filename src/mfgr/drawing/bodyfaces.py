"""Body faces a sheet dimensions from: the bounding box, except where lugs stand out
of the body (a lug tip is a full round, not a face to measure from)."""

from __future__ import annotations

import math

from mfgr.model import Feature, FeatureKind, PartGeometry


def _p(f: Feature, *names: str) -> float | None:
    for n in names:
        v = f.params.get(n)
        if v is not None and v > 0:
            return float(v)
    return None


def _axis_index(f: Feature) -> int | None:
    if f.axis is None:
        return None
    a = (abs(f.axis.x), abs(f.axis.y), abs(f.axis.z))
    n = math.sqrt(sum(x * x for x in a))
    if n < 1e-12:
        return None
    i = max(range(3), key=lambda k: a[k])
    return i if a[i] / n >= math.cos(math.radians(1.0)) else None


def body_datums(geo: PartGeometry) -> tuple[list[float], list[float]]:
    """Faces per axis (lo, hi): the bounding box, or where lugs stand out of the body,
    the body face the lugs stand out of."""
    lo = [geo.bbox.min.x, geo.bbox.min.y, geo.bbox.min.z]
    hi = [geo.bbox.max.x, geo.bbox.max.y, geo.bbox.max.z]
    bosses = [g for g in geo.features if g.kind == FeatureKind.step and _p(g, "boss") and g.location is not None]
    for i in range(3):
        for g in bosses:
            ext = max(_p(g, "length") or 0, _p(g, "width") or 0)
            c = (g.location.x, g.location.y, g.location.z)[i]
            if ext <= 0 or _axis_index(g) == i:
                continue  # a lug stands out across its own thickness direction, not along it
            mn, mx = getattr(geo.bbox.min, "xyz"[i]), getattr(geo.bbox.max, "xyz"[i])
            if c - mn < ext - 0.5:
                lo[i] = max(lo[i], mn + ext)
            if mx - c < ext - 0.5:
                hi[i] = min(hi[i], mx - ext)
    return lo, hi


def on_lug(f: Feature, geo: PartGeometry, i: int) -> bool:
    """A hole in a lug, outside the body along axis i: the lug's full round locates it."""
    if f.location is None:
        return False
    lo, hi = body_datums(geo)
    v = (f.location.x, f.location.y, f.location.z)[i]
    return v < lo[i] - 1e-6 or v > hi[i] + 1e-6
