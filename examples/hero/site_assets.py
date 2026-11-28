"""Site assets for the hero parts, from the real pipeline code.

Run from the repository root after ``make_all.py`` has written examples/hero/out/*.step:

    uv run python examples/hero/site_assets.py

For each part it writes, under examples/hero/out/<name>/:
  model.glb      mfgr.geometry.analyze() output (one node per B-rep face)
  geometry.json  face count, feature counts by kind, stock, bounding box
  outline.json   hidden-line projection along the part's thinnest axis: visible and
                 hidden edges as 2D polylines in mm, plus the view's true overall size
and examples/hero/out/site.json with test counts per module (pytest --collect-only).
Nothing here is drawn by hand: every line and number comes from the STEP file or the
test suite.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
sys.path.insert(0, str(ROOT / "src"))

# Test files -> pipeline stage. A stage with no test files shows 0.
STAGES = {
    "geometry": ("mfgr.geometry", ["test_geometry_"]),
    "routing": ("mfgr.routing", ["test_routing_"]),
    "inspection": ("mfgr.inspection", ["test_inspection_"]),
    "drawing": ("mfgr.drawing", ["test_drawing_"]),
    "review": ("mfgr.api + web", ["test_api_", "test_mcp_", "test_model"]),
    "carbon": ("mfgr.carbon", ["test_carbon_"]),
}


def _poly(edge, tol=0.15) -> list[float]:
    """Edge -> flat [x0, y0, x1, y1, ...] in mm, sampled finely enough for curves."""
    from build123d import GeomType

    if edge.geom_type == GeomType.LINE:
        ts = [0.0, 1.0]
    else:
        n = max(8, min(96, int(edge.length / 1.5)))
        ts = [i / n for i in range(n + 1)]
    pts = []
    for t in ts:
        p = edge.position_at(t)
        pts += [round(p.X, 2), round(p.Y, 2)]
    return pts


def _label(f) -> str:
    """Short drafting label from a feature's own params, e.g. 'through hole d30.0'."""
    p = f.params
    kind = f.kind.value.replace("_", " ")
    if "diameter" in p:
        return f"{kind} Ø{p['diameter']:.1f}" + (f" x {p['depth']:.1f} deep" if p.get("depth") else "")
    if f.kind.value in ("fillet",) and "radius" in p:
        return f"{kind} R{p['radius']:.1f}"
    if f.kind.value == "chamfer" and "width" in p:
        return f"{kind} {p['width']:.1f}"
    if "length" in p and "width" in p:
        return f"{kind} {p['length']:.1f} x {p['width']:.1f}" + (f" x {p['depth']:.1f}" if p.get("depth") else "")
    return kind


def outline(step: Path) -> dict:
    from build123d import Vector, import_step

    shape = import_step(str(step))
    bb = shape.bounding_box()
    size = [bb.size.X, bb.size.Y, bb.size.Z]
    axis = min(range(3), key=lambda i: size[i])  # look along the thinnest axis
    look = [Vector(1, 0, 0), Vector(0, -1, 0), Vector(0, 0, 1)][axis]
    up = (0, 0, 1) if axis != 2 else (0, 1, 0)
    c = bb.center()
    origin = c + look * (max(size) * 4)
    visible, hidden = shape.project_to_viewport(tuple(origin), viewport_up=up, look_at=tuple(c))
    vis = [_poly(e) for e in visible]
    hid = [_poly(e) for e in hidden]
    xs = [v for p in vis for v in p[0::2]]
    ys = [v for p in vis for v in p[1::2]]
    return {
        "view": ["along X", "along Y", "along Z"][axis],
        "bbox": [min(xs), min(ys), max(xs), max(ys)],
        "width_mm": round(max(xs) - min(xs), 1),
        "height_mm": round(max(ys) - min(ys), 1),
        "visible": vis,
        "hidden": hid,
    }


def test_counts() -> dict:
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                       cwd=ROOT, capture_output=True, text=True, timeout=900)
    per_file = Counter()
    for line in r.stdout.splitlines():
        m = re.match(r"tests/(test_[\w]+)\.py::", line)
        if m:
            per_file[m.group(1)] += 1
    stages = {}
    for key, (module, prefixes) in STAGES.items():
        n = sum(c for f, c in per_file.items() if any(f.startswith(p) for p in prefixes))
        stages[key] = {"module": module, "tests": n}
    return {"total": sum(per_file.values()), "stages": stages, "files": dict(sorted(per_file.items()))}


def main() -> int:
    from mfgr.geometry import analyze

    only = set(sys.argv[1:])
    steps = sorted(OUT.glob("*.step"))
    if not steps:
        print("no STEP files; run make_all.py first", file=sys.stderr)
        return 1
    for step in steps:
        name = step.stem
        if only and name not in only:
            continue
        d = OUT / name
        d.mkdir(exist_ok=True)
        g = analyze(str(step), str(d))
        kinds = Counter(f.kind for f in g.features)
        (d / "geometry.json").write_text(encoding="utf-8", data=json.dumps({
            "face_count": g.face_count,
            "feature_count": len(g.features),
            "features_by_kind": dict(sorted(kinds.items())),
            "stock": g.stock,
            "stock_size_mm": g.stock_size_mm,
            "volume_mm3": round(g.volume_mm3, 1),
            "bbox": g.bbox.model_dump(),
            "features": [{"id": f.id, "kind": f.kind.value, "label": _label(f), "face_ids": f.face_ids}
                         for f in g.features],
        }, indent=2, default=str))
        o = outline(step)
        (d / "outline.json").write_text(json.dumps(o, separators=(",", ":")))
        print(f"{name}: {g.face_count} faces, {len(g.features)} features, "
              f"outline {len(o['visible'])}+{len(o['hidden'])} edges {o['width_mm']}x{o['height_mm']} {o['view']}")
    tc = test_counts()
    (OUT / "site.json").write_text(json.dumps({
        "source_commit": os.environ.get("MAIN_COMMIT"),  # commit of the pipeline code that was run
        "date": datetime.date.today().isoformat(),
        "tests": tc,
    }, indent=2))
    print(f"tests: {tc['total']} collected; " + ", ".join(f"{k} {v['tests']}" for k, v in tc["stages"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
