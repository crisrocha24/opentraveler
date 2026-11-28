"""Compare a draft (as plain dicts, i.e. ``model_dump()``) with a part's ground truth.

Every function takes the truth JSON written by ``testbench.synth`` and one stage's
output, and returns a small dict of numbers plus human-readable mismatches. The
definitions are in docs/TESTBENCH.md; the important one is ``escapes``: a line
the system marked ``ready=True`` that disagrees with the truth (target 0).
"""

from __future__ import annotations

import math

# truth kinds the geometry stage is scored on; other predicted kinds (planar_face,
# outer_profile, fillet, step) are descriptive and not counted against precision
SCORED_KINDS = {"through_hole", "blind_hole", "threaded_hole", "counterbore", "pocket", "slot",
                "turned_diameter", "chamfer", "bend"}
HOLE_KINDS = {"through_hole", "blind_hole", "threaded_hole"}

# work-center kinds that are the same step for scoring
KIND_EQUIV = {"mill_5ax": "mill_3ax", "cmm": "inspect"}
NEUTRAL_KINDS = {"finish"}  # wash / bead blast: allowed anywhere, never scored
FLEXIBLE_KINDS = {"deburr"}  # must be present the right number of times; position not scored


def _v(d):
    return None if d is None else (d["x"], d["y"], d["z"])


def _unit(a):
    n = math.sqrt(sum(c * c for c in a)) or 1.0
    return tuple(c / n for c in a)


def _parallel(a, b, tol=0.995) -> bool:
    if a is None or b is None:
        return True
    a, b = _unit(a), _unit(b)
    return abs(sum(x * y for x, y in zip(a, b))) >= tol


def _line_dist(p, a, q) -> float:
    """Distance from point q to the line through p along a."""
    if p is None or q is None or a is None:
        return 0.0
    a = _unit(a)
    d = [q[i] - p[i] for i in range(3)]
    t = sum(d[i] * a[i] for i in range(3))
    return math.sqrt(max(0.0, sum((d[i] - t * a[i]) ** 2 for i in range(3))))


def _close(a, b, tol) -> bool:
    return a is not None and b is not None and abs(a - b) <= tol


def _p(params: dict, *keys):
    for k in keys:
        if params.get(k) is not None:
            return params[k]
    return None


def feature_match(t: dict, g: dict) -> bool:
    """Does predicted geometry feature ``g`` describe truth feature ``t``?"""
    tk, gk = t["kind"], g["kind"]
    tp, gp = t["params"], g.get("params") or {}
    ta, ga = _v(t.get("axis")), _v(g.get("axis"))
    tl, gl = _v(t.get("location")), _v(g.get("location"))
    if tk in HOLE_KINDS:
        if gk not in HOLE_KINDS or (gk != tk and "threaded_hole" not in (tk, gk)):
            return False
        return (_close(tp["diameter"], _p(gp, "diameter"), 0.05) and _parallel(ta, ga)
                and _line_dist(tl, ta, gl) <= 0.5)
    if tk == "counterbore":
        return (gk == "counterbore" and _close(tp["diameter"], _p(gp, "diameter"), 0.05)
                and _close(tp["cb_diameter"], _p(gp, "cbore_diameter", "cb_diameter"), 0.05)
                and _line_dist(tl, ta, gl) <= 0.5)
    if tk == "pocket":
        if gk != "pocket":
            return False
        dims = sorted([_p(gp, "length") or 0, _p(gp, "width") or 0])
        want = sorted([tp["length"], tp["width"]])
        return all(abs(a - b) <= 0.1 for a, b in zip(dims, want)) and _parallel(ta, ga)
    if tk == "slot":
        return gk in ("slot", "pocket", "step") and _close(tp["width"], _p(gp, "width"), 0.05) and _parallel(ta, ga)
    if tk == "turned_diameter":
        return gk == "turned_diameter" and _close(tp["diameter"], _p(gp, "diameter"), 0.05)
    if tk == "chamfer":
        return gk == "chamfer" and _close(tp["size"], _p(gp, "width", "size"), 0.05)
    if tk == "bend":
        r = _p(gp, "radius", "inner_radius")
        return (gk == "bend" and r is not None and (abs(r - tp["inner_radius"]) <= 0.1)
                and _close(tp["angle"], _p(gp, "angle"), 1.0))
    return False


def score_features(truth: dict, geo: dict) -> dict:
    tf = truth["features"]
    pf = [g for g in geo.get("features", []) if g["kind"] in SCORED_KINDS]
    used: set[int] = set()
    missed = []
    for t in tf:
        hit = next((i for i, g in enumerate(pf) if i not in used and feature_match(t, g)), None)
        if hit is None:
            missed.append(f"{t['id']} {t['kind']} {_desc(t['params'])}")
        else:
            used.add(hit)
    extra = [f"{g.get('id')} {g['kind']} {_desc(g.get('params') or {})}" for i, g in enumerate(pf) if i not in used]
    n_t, n_p, n_m = len(tf), len(pf), len(used)
    out = {
        "truth": n_t, "predicted": n_p, "matched": n_m,
        "recall": n_m / n_t if n_t else 1.0,
        "precision": n_m / n_p if n_p else (1.0 if n_t == 0 else 0.0),
        "missed": missed[:20], "extra": extra[:20],
        "stock_ok": geo.get("stock") == truth["stock"]["kind"],
        "sheet_ok": bool(geo.get("is_sheet_metal")) == truth["is_sheet_metal"],
    }
    gb = geo.get("bbox")
    if gb:
        size = (gb["max"]["x"] - gb["min"]["x"], gb["max"]["y"] - gb["min"]["y"], gb["max"]["z"] - gb["min"]["z"])
        out["bbox_ok"] = all(abs(a - b) <= 0.05 for a, b in zip(sorted(size), sorted(truth["bbox_size"])))
    return out


def _desc(p: dict) -> str:
    keys = ("diameter", "cb_diameter", "cbore_diameter", "length", "width", "depth", "size", "radius", "angle")
    return " ".join(f"{k}={p[k]:g}" for k in keys if isinstance(p.get(k), (int, float)))


# ---------------------------------------------------------------- routing

def _norm_kind(k: str) -> str:
    return KIND_EQUIV.get(k, k)


def routing_rows(routing: dict, shop: dict) -> list[dict]:
    wc = {w["id"]: w for w in shop["work_centers"]}
    rows = []
    for o in routing.get("operations", []):
        w = wc.get(o["work_center_id"], {})
        rows.append({"seq": o["seq"], "kind": w.get("kind", "?"), "work_center": w.get("name", o["work_center_id"]),
                     "description": o["description"], "setup_min": o["setup_min"],
                     "run_min": o["run_min_per_part"], "machine_min": o["machine_min_per_part"],
                     "ready": o["confidence"]["ready"], "reasons": o["confidence"].get("reasons", [])})
    return rows


def _edit_distance(a: list, b: list) -> int:
    dp = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, len(b) + 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
            prev = cur
    return dp[-1]


def score_routing(truth: dict, rows: list[dict], questions: list[str]) -> dict:
    exp = [_norm_kind(o["kind"]) for o in truth["operations_expected"]]
    got = [_norm_kind(r["kind"]) for r in rows if r["kind"] not in NEUTRAL_KINDS]
    dist = _edit_distance(exp, got)
    # deburr placement (before or after forming / finishing) is shop preference: its count must match,
    # its position is not scored
    same_order = [k for k in exp if k not in FLEXIBLE_KINDS] == [k for k in got if k not in FLEXIBLE_KINDS]
    same_flex = all(exp.count(k) == got.count(k) for k in FLEXIBLE_KINDS)
    exp_set = set(exp)
    escapes = [f"op {r['seq']} {r['kind']} '{r['description']}' marked ready but the part needs no {r['kind']}"
               for r in rows if r["ready"] and _norm_kind(r["kind"]) not in exp_set and r["kind"] not in NEUTRAL_KINDS]
    q = " ".join(questions).lower()
    asked = {"material": "material" in q, "finish": ("finish" in q or "outside" in q
                                                       or (truth["part_input"].get("finish") or "~~") in q)}
    missing_q = [k for k in truth.get("expected_questions", []) if not asked.get(k, False)]
    return {
        "expected": exp, "got": got,
        "sequence_match": same_order and same_flex,
        "kinds_match": sorted(exp) == sorted(got),
        "sequence_score": 1.0 - dist / max(len(exp), len(got), 1),
        "mill_setups_expected": exp.count("mill_3ax"), "mill_setups_got": got.count("mill_3ax"),
        "missing_questions": missing_q,
        "escapes": escapes,
    }


# coarse independent reference model (not the routing module's physics) for the time error
_MACH = {"AL6061-T6": 1.0, "AL7075-T6": 0.9, "SS304": 0.3, "CS1018": 0.45, "AS4140": 0.35, "A36": 0.4, "POM": 1.3}


def reference_minutes(truth: dict) -> dict:
    """Per-part minutes at the truth lot size: sum(setup)/qty + sum(run)."""
    qty = truth["part_input"].get("quantity") or 1
    mach = _MACH.get(truth["part_input"].get("material"), 0.6)
    mrr = 30.0 * mach  # cm3/min
    sx, sy, sz = truth["bbox_size"]
    feats = truth["features"]
    by_op: dict[int, tuple[float, float]] = {}
    for o in truth["operations_expected"]:
        k = o["kind"]
        fs = [f for f in feats if f["id"] in o.get("feature_ids", [])]
        if k == "saw":
            area = sorted((sx, sy, sz))[0] * sorted((sx, sy, sz))[1] / 100.0
            s, r = 10.0, area / (20.0 * mach) + 1.0
        elif k == "mill_3ax":
            s, r = 30.0, sum(f["removed_mm3"] for f in fs) / 1000.0 / mrr + 0.5 * len(fs) + 2.0
        elif k == "lathe":
            stock = truth["stock"]["size_mm"]
            v = math.pi * (stock[0] / 2) ** 2 * stock[2] - truth["volume_mm3"]
            s, r = 30.0, max(v, 0.0) / 1000.0 / mrr + 2.0
        elif k == "laser":
            s, r = 10.0, 2 * (sx + sy) / 2000.0 + 0.5 + 0.05 * len(feats)
        elif k == "brake":
            nb = sum(f["kind"] == "bend" for f in feats)
            s, r = 10.0 + 5.0 * max(nb - 1, 0), 0.3 * nb
        elif k == "weld":
            s, r = 15.0, sum(w["length_mm"] for w in truth["params"].get("welds", [])) / 150.0
        elif k == "deburr":
            s, r = 0.0, 2.0 + 0.2 * len(feats)
        elif k == "inspect":
            s, r = 5.0, 0.5 * truth["characteristic_count"]
        elif k == "outside":
            s, r = 0.0, 0.0
        else:
            s, r = 0.0, 1.0
        by_op[o["seq"]] = (s, r)
    total = sum(s / qty + r for s, r in by_op.values())
    return {"per_part_min": total, "setup_min": sum(s for s, _ in by_op.values()),
            "run_min": sum(r for _, r in by_op.values()), "quantity": qty}


def routing_minutes(rows: list[dict], qty: int) -> float:
    return sum(r["setup_min"] / max(qty, 1) + r["run_min"] for r in rows if r["kind"] != "outside")


# ---------------------------------------------------------------- inspection

def _true_values(truth: dict) -> list[tuple[float, str]]:
    vals = [(c["nominal"], c["unit"]) for c in truth["characteristics_expected"]]
    for f in truth["features"]:
        for k, v in f["params"].items():
            if isinstance(v, (int, float)):
                vals.append((float(v), "deg" if k == "angle" else "mm"))
                if k in ("diameter", "cb_diameter", "length", "width"):
                    vals.append((float(v) / 2, "mm"))  # radii and half-widths
    for i in range(3):
        vals += [(truth["bbox"]["min"][i], "mm"), (truth["bbox"]["max"][i], "mm")]
    vals.append((90.0, "deg"))
    return vals


def _tol(unit: str) -> float:
    return 0.5 if unit == "deg" else 0.01


def score_inspection(truth: dict, plan: dict) -> dict:
    chars = plan.get("characteristics", [])
    exp = truth["characteristics_expected"]
    covered, missed = 0, []
    for e in exp:
        want = [e["nominal"], *e.get("alternates", [])]
        if any(c.get("unit", "mm") == e["unit"] and any(abs(c["nominal"] - w) <= _tol(e["unit"]) for w in want)
               for c in chars):
            covered += 1
        else:
            missed.append(e["description"])
    tv = _true_values(truth)
    escapes = [f"{c['id']} '{c['description']}' nominal {c['nominal']:g} marked ready but no such dimension"
               for c in chars if c["confidence"]["ready"]
               and not any(u == c.get("unit", "mm") and abs(v - c["nominal"]) <= _tol(u) for v, u in tv)]
    return {"expected": len(exp), "drafted": len(chars), "covered": covered,
            "coverage": covered / len(exp) if exp else 1.0, "missed": missed[:20],
            "ready": sum(c["confidence"]["ready"] for c in chars), "escapes": escapes}


# ---------------------------------------------------------------- drawing

def _numbers(text: str) -> list[float]:
    import re

    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text or "")]


def score_drawing(truth: dict, drawing: dict) -> dict:
    texts = [d.get("text", "") for d in drawing.get("dimensions", [])]
    nums = [n for t in texts for n in _numbers(t)]
    req = truth["drawing_required_dims"]
    missing = [f"{d['label']} {d['nominal']:g}" for d in req
               if not any(abs(n - w) <= _tol(d["unit"]) for n in nums for w in [d["nominal"], *d.get("alternates", [])])]
    checks = drawing.get("checks", {}) or {}
    ready = bool((drawing.get("confidence") or {}).get("ready"))
    escapes = [f"drawing marked ready but missing {m}" for m in missing] if ready else []
    return {"required": len(req), "present": len(req) - len(missing),
            "coverage": (len(req) - len(missing)) / len(req) if req else 1.0,
            "missing": missing[:20], "checks": checks, "all_checks_pass": all(checks.values()) if checks else None,
            "escapes": escapes}
