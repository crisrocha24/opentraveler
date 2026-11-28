"""Re-measure a generated STEP and compare it with its ground truth.

The truth is analytic (from the generator's parameters); this reads the STEP
back through OCCT and checks body count, exact bounding box, volume and the set
of cylindrical surfaces (radius + axis line), which pins down every hole, bore,
turned diameter, pocket corner and bend.
"""

from __future__ import annotations

from collections import Counter


def _occ_bbox(shape) -> tuple[list[float], list[float]]:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    a, b = box.CornerMin(), box.CornerMax()
    return [a.X(), a.Y(), a.Z()], [b.X(), b.Y(), b.Z()]


def cylinder_signature(shape) -> Counter:
    """Counter of radius -> number of distinct cylinder axis-lines with that radius."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder

    lines = set()
    for f in shape.faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() != GeomAbs_Cylinder:
            continue
        c = s.Cylinder()
        ax = c.Axis()
        d = ax.Direction()
        dx, dy, dz = d.X(), d.Y(), d.Z()
        # canonical direction sign: first significant component positive
        lead = next(v for v in (dx, dy, dz) if abs(v) > 1e-6)
        if lead < 0:
            dx, dy, dz = -dx, -dy, -dz
        p = ax.Location()
        px, py, pz = p.X(), p.Y(), p.Z()
        t = px * dx + py * dy + pz * dz
        foot = (px - t * dx, py - t * dy, pz - t * dz)
        key = (round(c.Radius(), 3),) + tuple(round(v, 2) + 0.0 for v in foot) + tuple(round(v, 3) + 0.0 for v in (dx, dy, dz))
        lines.add(key)
    return Counter(k[0] for k in lines)


def measure(step_path: str) -> dict:
    from build123d import import_step

    shape = import_step(step_path)
    mn, mx = _occ_bbox(shape)
    solids = shape.solids()
    return {
        "bodies": len(solids),
        "bbox_min": mn,
        "bbox_max": mx,
        "volume_mm3": sum(s.volume for s in solids),
        "faces": len(shape.faces()),
        "cylinders": dict(cylinder_signature(shape)),
    }


def compare(truth: dict, m: dict, bbox_tol: float = 0.01, vol_rel: float = 1e-5) -> list[dict]:
    checks = []

    def chk(name, expected, measured, ok):
        checks.append({"name": name, "expected": expected, "measured": measured, "ok": bool(ok)})

    chk("bodies", truth["bodies"], m["bodies"], truth["bodies"] == m["bodies"])
    for i, ax in enumerate("xyz"):
        for which, key in (("min", "bbox_min"), ("max", "bbox_max")):
            e = truth["bbox"][which][i]
            g = m[key][i]
            chk(f"bbox_{which}_{ax}", e, round(g, 4), abs(e - g) <= bbox_tol)
    ev, gv = truth["volume_mm3"], m["volume_mm3"]
    chk("volume_mm3", ev, round(gv, 3), abs(ev - gv) <= max(vol_rel * ev, 0.05))
    exp = {round(c["radius"], 3): c["count"] for c in truth["measure_checks"]["cylinders"]}
    got = {round(float(r), 3): n for r, n in m["cylinders"].items()}
    chk("cylinders", exp, got, exp == got)
    return checks


def validate_part(step_path: str, truth: dict) -> dict:
    try:
        m = measure(step_path)
    except Exception as e:  # unreadable STEP is a generator failure
        return {"part_id": truth["part_id"], "ok": False, "error": f"{type(e).__name__}: {e}", "checks": []}
    checks = compare(truth, m)
    return {"part_id": truth["part_id"], "ok": all(c["ok"] for c in checks), "checks": checks,
            "measured": {k: v for k, v in m.items() if k != "cylinders"} | {"cylinders": {str(k): v for k, v in m["cylinders"].items()}}}
