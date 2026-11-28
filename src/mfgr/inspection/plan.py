"""draft_plan: the characteristics a shop would balloon, with gauge, sampling and
the operation that makes it.

What gets a characteristic (the way an inspector reads a drawing):
* every semantic PMI dimension and geometric tolerance in the model (source "pmi");
* overall size;
* each feature's sizes; repeated features (same kind, size and tolerance on the same
  axis) are one pattern: "4X hole dia 4.50", listing every feature it covers;
* locations: one characteristic per distinct coordinate from the datum, a pitch for
  an evenly spaced row, a PCD for a bolt circle;
* countersinks: diameter and included angle;
* untoleranced edge breaks (chamfers, fillets) are not ballooned one by one: one
  "per general note" characteristic per kind covers them all.

Ids are "C001", "C002", ... in a fixed order: PMI first, overall size, then features
in geometry order. The same geometry always gives the same ids.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from mfgr.model import (Characteristic, Confidence, Feature, FeatureKind, InspectionPlan, PartGeometry, PartInput,
                        Routing, SamplingRule, Tolerance)

from . import gauges, tolerances

K = FeatureKind

CRITICAL_HALF_BAND_MM = 0.05  # same threshold the routing uses for in-process inspection
AQL_LOT_SIZE = 500  # non-critical characteristics on lots this big go to AQL sampling
CONFIRMED_SOURCES = ("pmi", "drawing", "engineer")
HOLE_KINDS = {K.through_hole, K.blind_hole, K.threaded_hole, K.counterbore}
EDGE_BREAKS = (K.chamfer, K.fillet)
SAME_MM = 0.01  # two sizes or coordinates within this are the same dimension


@dataclass
class _Draft:
    feature: Feature | None
    char_type: str  # gauges.BY_TYPE key
    description: str
    nominal: float | None
    unit: str = "mm"
    primary: bool = False  # carries the feature's own tolerance
    tol: Tolerance | None = None  # forced tolerance (thread: attribute; PMI)
    default_kind: str = "linear"  # linear | edge | angle | sheet_angle | none
    feature_ids: list[str] = field(default_factory=list)  # every feature covered (pattern)
    reasons: list[str] = field(default_factory=list)

    def fids(self) -> list[str]:
        if self.feature_ids:
            return list(self.feature_ids)
        return [self.feature.id] if self.feature is not None else []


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


def _label(f: Feature) -> str:
    return f.kind.value.replace("_", " ")


def _xyz(v) -> tuple[float, float, float]:
    return (v.x, v.y, v.z)


def _on_turning_axis(geo: PartGeometry, i: int, value: float) -> bool:
    lo, hi = _xyz(geo.bbox.min), _xyz(geo.bbox.max)
    return geo.is_rotational and abs(value - (lo[i] + hi[i]) / 2) < 0.01


# ---------------------------------------------------------------- sizes

def _size_drafts(f: Feature, geo: PartGeometry) -> list[_Draft]:
    """The feature's own sizes (no locations)."""
    k = f.kind
    d: list[_Draft] = []
    if k in HOLE_KINDS:
        dia = _p(f, "diameter")
        if k == K.threaded_hole:
            pitch = _p(f, "pitch", "thread_pitch")
            nom = _p(f, "thread_nominal") or dia
            name = f"M{nom:g}" + (f"x{pitch:g}" if pitch else "") if nom else "thread"
            d.append(_Draft(f, "thread", f"thread {name}", nom, primary=True,
                            tol=Tolerance(plus=0.0, minus=0.0, source=f.tolerance.source if f.tolerance else "default"),
                            default_kind="none"))
            depth = _p(f, "thread_depth", "depth")
            if depth and f.kind != K.through_hole:
                d.append(_Draft(f, "depth", f"thread depth {depth:g}", depth))
        else:
            d.append(_Draft(f, "hole_diameter", f"hole dia {dia:.2f}" if dia else "hole dia", dia, primary=True))
            if k == K.counterbore:
                cd, cdep = _p(f, "cbore_diameter", "counterbore_diameter"), _p(f, "cbore_depth", "counterbore_depth")
                d.append(_Draft(f, "hole_diameter", "counterbore dia", cd))
                d.append(_Draft(f, "depth", "counterbore depth", cdep))
            if k == K.blind_hole:
                d.append(_Draft(f, "depth", "hole depth", _p(f, "depth")))
    elif k in (K.pocket, K.slot):
        w, L, D = _p(f, "width"), _p(f, "length"), _p(f, "depth")
        d.append(_Draft(f, "inside_size", f"{_label(f)} width", w, primary=True))
        d.append(_Draft(f, "inside_size", f"{_label(f)} length", L))
        through = (f.params.get("through") or 0) > 0
        sheet_through = geo.is_sheet_metal and D and geo.sheet_thickness_mm and abs(D - geo.sheet_thickness_mm) < 1e-6
        if not (through or sheet_through):
            d.append(_Draft(f, "depth", f"{_label(f)} depth", D))
    elif k == K.step:
        h, w = _p(f, "height", "depth"), _p(f, "width")
        d.append(_Draft(f, "height", "step height", h, primary=True))
        d.append(_Draft(f, "height", "step width", w))
    elif k == K.turned_diameter:
        dia, L = _p(f, "diameter"), _p(f, "length")
        d.append(_Draft(f, "outside_diameter", f"dia {dia:.3f}" if dia else "dia", dia, primary=True))
        if L:
            d.append(_Draft(f, "outside_size", f"length {L:g}", L))
    elif k == K.chamfer:
        d.append(_Draft(f, "chamfer", "chamfer", _p(f, "size", "width"), primary=True, default_kind="edge"))
    elif k == K.fillet:
        d.append(_Draft(f, "radius", "radius", _p(f, "radius"), primary=True, default_kind="edge"))
    elif k == K.bend:
        ang = _p(f, "angle")
        d.append(_Draft(f, "angle", f"bend angle {ang:g} deg" if ang else "bend angle", ang,
                        unit="deg", primary=True, default_kind="sheet_angle"))
    elif k == K.planar_face and f.tolerance is not None:
        ai = _axis_index(f)
        if ai is not None and f.location is not None:
            loc = _xyz(f.location)[ai]
            lo = _xyz(geo.bbox.min)[ai]
            d.append(_Draft(f, "height", f"face height {'XYZ'[ai]}", round(loc - lo, 4), primary=True))
        else:
            d.append(_Draft(f, "profile", "face profile", 0.0, primary=True))
    elif k == K.outer_profile and f.tolerance is not None:
        d.append(_Draft(f, "profile", "outer profile", 0.0, primary=True))
    return d


def _countersink_drafts(f: Feature) -> list[_Draft]:
    dia, half = _p(f, "diameter"), _p(f, "angle")
    out = [_Draft(f, "hole_diameter", f"countersink dia {dia:.2f}" if dia else "countersink dia", dia, primary=True)]
    if half:
        inc = round(2 * half, 3)
        out.append(_Draft(f, "angle", f"countersink angle {inc:g} deg", inc, unit="deg", default_kind="angle"))
    return out


# ---------------------------------------------------------------- locations

def _even_pitch(vals: list[float]) -> float | None:
    if len(vals) < 3:
        return None
    steps = [b - a for a, b in zip(vals, vals[1:])]
    return steps[0] if max(steps) - min(steps) <= SAME_MM else None


def _circle(pts: list[tuple[float, float]]) -> tuple[tuple[float, float], float] | None:
    """Bolt circle: three or more points equidistant from their centroid."""
    if len(pts) < 3:
        return None
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    r = [math.hypot(p[0] - cx, p[1] - cy) for p in pts]
    if min(r) < 0.5 or max(r) - min(r) > SAME_MM:
        return None
    xs = {round(p[0] / SAME_MM) for p in pts}
    ys = {round(p[1] / SAME_MM) for p in pts}
    if len(xs) * len(ys) == len(pts):
        return None  # an axis-aligned grid (a rectangle's corners are on a circle too): dimension X / Y
    return (cx, cy), sum(r) / len(r)


def _location_drafts(fs: list[Feature], geo: PartGeometry, name: str) -> list[_Draft]:
    """Locations of one feature or a pattern from the datum corner (bbox min): each
    distinct coordinate once, a pitch for an even row, a PCD for a bolt circle."""
    f0 = fs[0]
    if any(f.location is None for f in fs):
        return []
    ai = _axis_index(f0)
    if ai is None:  # compound axis: true position on the CMM
        return [_Draft(f0, "profile", f"{name} true position (compound axis)", 0.0,
                       feature_ids=[f.id for f in fs])]
    lo = _xyz(geo.bbox.min)
    plane = [i for i in range(3) if i != ai]
    out: list[_Draft] = []
    pts = [tuple(_xyz(f.location)[i] - lo[i] for i in plane) for f in fs]
    circ = _circle(pts)  # type: ignore[arg-type]
    if circ is not None:
        (cx, cy), r = circ
        out.append(_Draft(f0, "position", f"{name} on PCD {2 * r:.2f}", round(2 * r, 4),
                          feature_ids=[f.id for f in fs]))
        for i, c in zip(plane, (cx, cy)):
            if not _on_turning_axis(geo, i, c + lo[i]):
                out.append(_Draft(f0, "position", f"{name} PCD center {'XYZ'[i]} {c:.2f} from datum", round(c, 4),
                                  feature_ids=[f.id for f in fs]))
        return out
    for k, i in enumerate(plane):
        coords: list[tuple[float, list[str]]] = []
        for f, p in zip(fs, pts):
            v = p[k]
            if _on_turning_axis(geo, i, v + lo[i]):
                continue  # on the turning axis: located by the lathe
            for c in coords:
                if abs(c[0] - v) <= SAME_MM:
                    c[1].append(f.id)
                    break
            else:
                coords.append((v, [f.id]))
        coords.sort(key=lambda c: c[0])
        vals = [c[0] for c in coords]
        pitch = _even_pitch(vals)
        ax = "XYZ"[i]
        if pitch is not None:
            out.append(_Draft(f0, "position", f"{name} position {ax} {vals[0]:.2f} from datum", round(vals[0], 4),
                              feature_ids=coords[0][1]))
            out.append(_Draft(f0, "position", f"{name} pitch {ax} {len(vals) - 1}X {pitch:.2f}", round(pitch, 4),
                              feature_ids=[x for c in coords for x in c[1]]))
            continue
        for v, ids in coords:
            out.append(_Draft(f0, "position", f"{name} position {ax} {v:.2f} from datum", round(v, 4),
                              feature_ids=ids))
    return out


# ---------------------------------------------------------------- grouping

def _tol_key(f: Feature):
    t = f.tolerance
    return None if t is None else (round(t.plus, 4), round(t.minus, 4), t.source)


def _pattern_key(f: Feature):
    """Features that are the same dimension: same kind, size, axis direction, tolerance."""
    if f.kind not in HOLE_KINDS | {K.pocket, K.slot} and f.kind != K.chamfer:
        return None
    ai = _axis_index(f)
    sign = None
    if ai is not None and f.axis is not None:
        sign = (ai, _xyz(f.axis)[ai] > 0) if f.kind != K.through_hole else (ai,)
    keys = ("diameter", "depth", "pitch", "thread_nominal", "cbore_diameter", "cbore_depth", "length", "width",
            "angle", "through")
    sizes = tuple(round(float(f.params.get(k) or 0.0), 2) for k in keys)
    return (f.kind.value, sign, sizes, _tol_key(f))


def _line_dist(f: Feature, g: Feature) -> float | None:
    """Distance from g's location to f's axis line."""
    if f.axis is None or f.location is None or g.location is None:
        return None
    a = _xyz(f.axis)
    n = math.sqrt(sum(x * x for x in a)) or 1.0
    a = tuple(x / n for x in a)
    d = [gx - fx for gx, fx in zip(_xyz(g.location), _xyz(f.location))]
    t = sum(x * y for x, y in zip(d, a))
    return math.sqrt(max(sum(x * x for x in d) - t * t, 0.0))


def _countersinks(geo: PartGeometry) -> set[str]:
    """Conical chamfers coaxial with a hole on a prismatic part: functional countersinks."""
    if geo.is_rotational:
        return set()
    holes = [f for f in geo.features if f.kind in HOLE_KINDS]
    out = set()
    for f in geo.features:
        if f.kind != K.chamfer or not _p(f, "diameter") or f.axis is None:
            continue
        hole_dias = [(_p(h, "diameter") or 0.0) for h in holes if (dd := _line_dist(h, f)) is not None and dd < 0.05]
        if any(0 < hd < (_p(f, "diameter") or 0.0) for hd in hole_dias):
            out.add(f.id)
    return out


def _feature_units(geo: PartGeometry) -> tuple[list[list[Feature]], dict[K, list[Feature]]]:
    """Groups of features ballooned together (patterns, in first-feature order), and the
    untoleranced edge breaks left to the general note."""
    csk = _countersinks(geo)
    units: list[list[Feature]] = []
    by_key: dict[object, list[Feature]] = {}
    general: dict[K, list[Feature]] = {}
    for f in geo.features:
        if f.kind in EDGE_BREAKS and f.id not in csk and f.tolerance is None:
            general.setdefault(f.kind, []).append(f)
            continue
        key = _pattern_key(f)
        if key is not None:
            key = (key, f.id in csk)
            if key in by_key:
                by_key[key].append(f)
                continue
            by_key[key] = grp = [f]
            units.append(grp)
        else:
            units.append([f])
    return units, general


def _unit_drafts(fs: list[Feature], geo: PartGeometry, csk: set[str]) -> list[_Draft]:
    f0 = fs[0]
    n = len(fs)
    prefix = f"{n}X " if n > 1 else ""
    ids = [f.id for f in fs]
    head = f"{f0.id}{'..' + fs[-1].id if n > 1 else ''}"
    sizes = _countersink_drafts(f0) if f0.id in csk else _size_drafts(f0, geo)
    out: list[_Draft] = []
    for d in sizes:
        d.description = f"{head} {prefix}{d.description}"
        d.feature_ids = ids
        out.append(d)
    if f0.kind in HOLE_KINDS | {K.pocket, K.slot} and f0.id not in csk:
        out += _location_drafts(fs, geo, f"{head} {prefix}{_label(f0)}")
    return out


def _general_note_drafts(general: dict[K, list[Feature]]) -> list[_Draft]:
    out = []
    for kind in EDGE_BREAKS:
        fs = general.get(kind, [])
        if not fs:
            continue
        sizes = [s for f in fs if (s := _p(f, "size", "width") if kind == K.chamfer else _p(f, "radius"))]
        nominal = max(set(round(s, 2) for s in sizes), key=lambda s: sum(1 for x in sizes if round(x, 2) == s)) \
            if sizes else None
        what = "chamfers" if kind == K.chamfer else "fillets / radii"
        d = _Draft(fs[0], "chamfer" if kind == K.chamfer else "radius",
                   f"{len(fs)}X {what} untoleranced, per general note"
                   + (f" (typ {nominal:g})" if nominal else ""),
                   nominal if nominal else 0.0, primary=False, default_kind="edge", feature_ids=[f.id for f in fs])
        if not nominal:
            d.reasons.append("edge-break size not read from the geometry; the general note governs")
        out.append(d)
    return out


# ---------------------------------------------------------------- PMI

_PMI_TYPE = {
    "Size_Diameter": "hole_diameter", "Size_Radius": "radius", "Size_CurveLength": "outside_size",
    "Size_Thickness": "outside_size", "Size_Angular": "angle", "Location_Angular": "angle",
}


def _pmi_drafts(geo: PartGeometry) -> list[_Draft]:
    by_id = {f.id: f for f in geo.features}
    out: list[_Draft] = []
    for a in geo.pmi:
        feat = next((by_id[i] for i in a.feature_ids if i in by_id), None)
        if a.kind == "dimension":
            if a.value is None or a.value <= 0:
                continue
            ct = "angle" if a.unit == "deg" else _PMI_TYPE.get(a.type, "position" if a.type.startswith("Location")
                                                              else "outside_size")
            if ct == "hole_diameter" and feat is not None and feat.kind not in HOLE_KINDS:
                ct = "outside_diameter"
            label = a.name or a.type.replace("_", " ")
            desc = f"PMI {label} {a.value:g}{' deg' if a.unit == 'deg' else ''}"
            reasons = []
            if a.plus is not None and a.minus is not None:
                tol = Tolerance(plus=abs(a.plus), minus=abs(a.minus), source="pmi")
            else:
                tol = None
                reasons.append("PMI dimension carries no tolerance; general tolerance applies")
            out.append(_Draft(feat, ct, desc, a.value, unit=a.unit, primary=False, tol=tol,
                              default_kind="angle" if a.unit == "deg" else "linear",
                              feature_ids=list(a.feature_ids), reasons=reasons))
        elif a.kind == "geometric_tolerance":
            if a.value is None or a.value <= 0:
                out.append(_Draft(feat, "profile", f"PMI {a.type or 'geometric tolerance'} (no zone value)", 0.0,
                                  feature_ids=list(a.feature_ids),
                                  reasons=["geometric tolerance without a zone value; enter it"]))
                continue
            zone = "dia " if a.zone == "diameter" else ""
            ref = f" | {' | '.join(a.datums)}" if a.datums else ""
            out.append(_Draft(feat, "profile", f"PMI {a.type or 'geometric tolerance'} {zone}{a.value:g}{ref}", 0.0,
                              tol=Tolerance(plus=a.value, minus=0.0, source="pmi"), feature_ids=list(a.feature_ids)))
    return out


def _covered_by_pmi(dr: _Draft, pmi: list[_Draft]) -> bool:
    """A derived characteristic the model's PMI already states (same feature, same value)."""
    if dr.nominal is None:
        return False
    for p in pmi:
        if p.nominal is None or p.unit != dr.unit or not set(p.fids()) & set(dr.fids()):
            continue
        if abs(p.nominal - dr.nominal) <= SAME_MM or (p.char_type == "radius" and abs(2 * p.nominal - dr.nominal) <= SAME_MM):
            return True
    return False


# ---------------------------------------------------------------- overall

def _turning_axis(geo: PartGeometry) -> int:
    s = geo.bbox.size
    for f in geo.features:
        if f.kind == K.turned_diameter and (i := _axis_index(f)) is not None:
            return i
    rad = [i for i in range(3) for j in range(3) if i != j and abs(s[i] - s[j]) < 0.01]
    if len(rad) == 2:  # two equal extents are the diameter; the third is the axis
        return next(i for i in range(3) if i not in rad)
    return max(range(3), key=lambda k: s[k])


def _overall(geo: PartGeometry) -> list[_Draft]:
    s = geo.bbox.size
    if geo.is_rotational:
        i = _turning_axis(geo)
        dia = max(s[k] for k in range(3) if k != i)
        return [_Draft(None, "outside_size", f"Overall length {s[i]:.2f}", s[i]),
                _Draft(None, "outside_diameter", f"Overall dia {dia:.2f}", dia)]
    out = [_Draft(None, "outside_size", f"Overall size {n} {v:.2f}", v) for n, v in zip("XYZ", s)]
    if geo.is_sheet_metal and geo.sheet_thickness_mm:
        out.append(_Draft(None, "outside_size", f"Sheet thickness {geo.sheet_thickness_mm:g}",
                          geo.sheet_thickness_mm))
    return out


def _making_ops(routing: Routing) -> tuple[dict[str, int], int | None]:
    """feature id -> seq of the first op that lists it (the op that makes it; inspection
    ops list features again later). Also the last op that makes something new."""
    first: dict[str, int] = {}
    last_new = None
    for op in sorted(routing.operations, key=lambda o: o.seq):
        new = [fid for fid in op.feature_ids if fid not in first]
        for fid in new:
            first[fid] = op.seq
        if new:
            last_new = op.seq
    return first, last_new


def draft_plan(part: PartInput, geo: PartGeometry, routing: Routing) -> InspectionPlan:
    """Draft the inspection plan. Also writes each characteristic id onto the routing
    operations that make or re-check it (`Operation.inspection_characteristic_ids`)."""
    made_by, last_op = _making_ops(routing)
    pmi = _pmi_drafts(geo)
    csk = _countersinks(geo)
    units, general = _feature_units(geo)
    derived: list[_Draft] = []
    for fs in units:
        derived += _unit_drafts(fs, geo, csk)
    derived += _general_note_drafts(general)
    drafts = pmi + _overall(geo) + [d for d in derived if not _covered_by_pmi(d, pmi)]

    chars: list[Characteristic] = []
    for i, dr in enumerate(drafts, start=1):
        reasons: list[str] = list(dr.reasons)
        f = dr.feature
        nominal = dr.nominal
        if nominal is None:
            reasons.append("nominal not available from the geometry; enter it")
            nominal = 0.0
        # tolerance
        if dr.tol is not None:
            plus, minus, source = dr.tol.plus, dr.tol.minus, dr.tol.source
        elif dr.primary and f is not None and f.tolerance is not None:
            plus, minus, source = abs(f.tolerance.plus), abs(f.tolerance.minus), f.tolerance.source
        else:
            source = "default"
            if dr.char_type == "profile":
                dev = 0.25  # default profile/position zone (half-width)
            elif dr.default_kind == "edge":
                dev = tolerances.edge(nominal)
            elif dr.default_kind == "sheet_angle":
                dev = tolerances.angle(None, sheet=True)
            elif dr.default_kind == "angle":
                dev = tolerances.angle(None)
            else:
                dev = tolerances.linear(nominal)
            plus = minus = dev
        if source not in CONFIRMED_SOURCES:
            reasons.append("default general tolerance; engineer must confirm")
        band = plus + minus
        half = band / 2.0
        critical = (source in CONFIRMED_SOURCES and dr.char_type != "thread" and half <= CRITICAL_HALF_BAND_MM + 1e-12)
        gauge, why = gauges.select(dr.char_type, nominal, band if dr.char_type != "thread" else 1.0)
        if why:
            reasons.append(why)
        # sampling
        if critical:
            sampling = SamplingRule(kind="all")
        elif part.quantity is not None and part.quantity >= AQL_LOT_SIZE:
            sampling = SamplingRule(kind="aql", aql=1.0)
            reasons.append("AQL 1.0 is a placeholder; confirm the sampling standard and level")
        else:
            sampling = SamplingRule(kind="first_last")
        if part.quantity is None:
            reasons.append("lot quantity unknown; sampling not final")
        # operation link: the last op that makes any of the features (a pattern is done then)
        fids = dr.fids()
        if fids:
            seqs = [made_by[x] for x in fids if x in made_by]
            seq = max(seqs) if seqs else None
        else:
            seq = last_op
        if seq is None:
            reasons.append("no routing operation makes this feature")
        ready = not reasons
        score = 0.95 if ready else (0.4 if reasons == ["default general tolerance; engineer must confirm"] else 0.2)
        fid = f.id if f is not None else (fids[0] if fids else None)
        chars.append(Characteristic(
            id=f"C{i:03d}", feature_id=fid, description=dr.description,
            nominal=round(nominal, 4), plus=round(plus, 4), minus=round(minus, 4), unit=dr.unit,  # type: ignore[arg-type]
            gauge=gauge, sampling=sampling, operation_seq=seq, critical=critical,
            confidence=Confidence(score=score, ready=ready, reasons=reasons,
                                  estimates={"band": round(band, 4)}),
            feature_ids=fids, source=source,  # type: ignore[arg-type]
        ))

    _link_routing(routing, chars)
    return InspectionPlan(part_number=part.part_number, revision=part.revision, characteristics=chars)


def _covers(c: Characteristic) -> list[str]:
    return list(c.feature_ids) or ([c.feature_id] if c.feature_id else [])


def _link_routing(routing: Routing, chars: list[Characteristic]) -> None:
    by_seq = {op.seq: op for op in routing.operations}
    for op in routing.operations:
        op.inspection_characteristic_ids = []
    for c in chars:
        targets = set()
        if c.operation_seq is not None:
            targets.add(c.operation_seq)
        cov = set(_covers(c))
        if cov:  # ops that re-list the feature (in-process, CMM)
            for op in routing.operations:
                if cov & set(op.feature_ids):
                    targets.add(op.seq)
        for s in sorted(targets):
            if c.id not in by_seq[s].inspection_characteristic_ids:
                by_seq[s].inspection_characteristic_ids.append(c.id)


def coverage_gaps(geo: PartGeometry, plan: InspectionPlan) -> list[str]:
    """Every toleranced feature (and every dimensional feature) has a characteristic,
    and an explicit tolerance is carried onto one of them."""
    gaps = []
    by_feat: dict[str, list[Characteristic]] = {}
    for c in plan.characteristics:
        for fid in _covers(c):
            by_feat.setdefault(fid, []).append(c)
    dimensional = HOLE_KINDS | {K.pocket, K.slot, K.step, K.turned_diameter, K.chamfer, K.fillet, K.bend}
    for f in geo.features:
        cs = by_feat.get(f.id, [])
        if (f.tolerance is not None or f.kind in dimensional) and not cs:
            gaps.append(f"{f.id} ({f.kind.value}) has no characteristic")
            continue
        if f.tolerance is not None and f.kind != K.threaded_hole:
            t = f.tolerance
            if not any(abs(c.plus - abs(t.plus)) < 1e-9 and abs(c.minus - abs(t.minus)) < 1e-9 for c in cs):
                gaps.append(f"{f.id} tolerance +{t.plus}/-{t.minus} not carried to any characteristic")
    if not any(c.description.startswith(("Overall", "Sheet thickness")) for c in plan.characteristics):
        gaps.append("no overall-size characteristic")
    return gaps
