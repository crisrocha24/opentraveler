"""draft_plan: one characteristic per toleranced dimension, with gauge,
sampling and the operation that makes it.

Ids are "C001", "C002", ... in a fixed order: overall size first, then the
features in geometry order, each feature's characteristics in a fixed order.
The same geometry always gives the same ids.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from mfgr.model import (Characteristic, Confidence, Feature, FeatureKind, InspectionPlan, PartGeometry, PartInput,
                        Routing, SamplingRule, Tolerance)

from . import gauges, tolerances
from .patterns import Pattern, find_patterns

K = FeatureKind

CRITICAL_HALF_BAND_MM = 0.05  # same threshold the routing uses for in-process inspection
AQL_LOT_SIZE = 500  # non-critical characteristics on lots this big go to AQL sampling
CONFIRMED_SOURCES = ("pmi", "drawing", "engineer")
HOLE_KINDS = {K.through_hole, K.blind_hole, K.threaded_hole, K.counterbore}


@dataclass
class _Draft:
    feature: Feature | None
    char_type: str  # gauges.BY_TYPE key
    description: str
    nominal: float | None
    unit: str = "mm"
    primary: bool = False  # carries the feature's own tolerance
    tol: Tolerance | None = None  # forced tolerance (thread: attribute)
    default_kind: str = "linear"  # linear | edge | angle | sheet_angle | none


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


def _positions(f: Feature, geo: PartGeometry) -> list[_Draft]:
    if f.location is None:
        return []
    ai = _axis_index(f)
    if ai is None:  # compound axis: true position on the CMM
        return [_Draft(f, "profile", f"{f.id} {_label(f)} true position (compound axis)", 0.0)]
    loc = (f.location.x, f.location.y, f.location.z)
    lo = (geo.bbox.min.x, geo.bbox.min.y, geo.bbox.min.z)
    hi = (geo.bbox.max.x, geo.bbox.max.y, geo.bbox.max.z)
    out = []
    for i, name in enumerate("XYZ"):
        if i == ai:
            continue
        c = (lo[i] + hi[i]) / 2
        if geo.is_rotational and abs(loc[i] - c) < 0.01:
            continue  # on the turning axis: located by the lathe, no separate check
        out.append(_Draft(f, "position", f"{f.id} {_label(f)} position {name} {loc[i] - lo[i]:.2f} from datum",
                          round(loc[i] - lo[i], 4)))
    return out


def _shoulder_length(f: Feature, geo: PartGeometry, L: float | None) -> float | None:
    """A turned diameter's length as drawn and measured: shoulder to shoulder, through
    the chamfers on its ends (the geometry gives the cylindrical run only)."""
    if not L or f.location is None or f.axis is None:
        return L
    a = (f.axis.x, f.axis.y, f.axis.z)
    n = math.sqrt(sum(x * x for x in a)) or 1.0
    a = tuple(x / n for x in a)
    c = (f.location.x, f.location.y, f.location.z)
    tc = sum(p * q for p, q in zip(c, a))
    dia = _p(f, "diameter")
    add = 0.0
    for g in geo.features:
        if g.kind != K.chamfer or g.location is None or g.axis is None or not _p(g, "radial"):
            continue
        gd, gr = _p(g, "diameter") or -1.0, _p(g, "radial") or 0.0
        if dia is None or min(abs(gd - dia), abs(gd - 2 * gr - dia)) > 0.01:
            continue  # the chamfer's large or small end sits on this diameter
        if abs(gd - dia) > 0.01 and any(x.kind == K.turned_diameter and abs((_p(x, "diameter") or 0) - gd) < 0.01
                                        for x in geo.features):
            continue  # a transition cone between two diameters belongs to the larger
        gl = (g.location.x, g.location.y, g.location.z)
        rad = [p - q for p, q in zip(gl, c)]
        tg = sum(p * q for p, q in zip(gl, a))
        off = math.sqrt(max(0.0, sum(x * x for x in rad) - (tg - tc) ** 2))
        w = _p(g, "width") or 0.0
        if off < 0.01 and abs(abs(tg - tc) - (L / 2 + w / 2)) < 0.01:
            add += w
    return round(L + add, 4)


def _label(f: Feature) -> str:
    return f.kind.value.replace("_", " ")


def _feature_drafts(f: Feature, geo: PartGeometry) -> list[_Draft]:
    k = f.kind
    d: list[_Draft] = []
    if k in HOLE_KINDS:
        dia = _p(f, "diameter")
        if k == K.threaded_hole:
            pitch = _p(f, "pitch", "thread_pitch")
            name = f"M{dia:g}" + (f"x{pitch:g}" if pitch else "") if dia else "thread"
            d.append(_Draft(f, "thread", f"{f.id} thread {name}", dia, primary=True,
                            tol=Tolerance(plus=0.0, minus=0.0, source=f.tolerance.source if f.tolerance else "default"),
                            default_kind="none"))
            depth = _p(f, "thread_depth", "depth")
            if depth:
                d.append(_Draft(f, "depth", f"{f.id} thread depth {depth:g}", depth))
        else:
            d.append(_Draft(f, "hole_diameter", f"{f.id} hole dia {dia:.2f}" if dia else f"{f.id} hole dia",
                            dia, primary=True))
            if k == K.counterbore:
                cd, cdep = _p(f, "cbore_diameter", "counterbore_diameter"), _p(f, "cbore_depth", "counterbore_depth")
                d.append(_Draft(f, "hole_diameter", f"{f.id} counterbore dia", cd))
                d.append(_Draft(f, "depth", f"{f.id} counterbore depth", cdep))
            if k == K.blind_hole:
                depth = _p(f, "depth")
                d.append(_Draft(f, "depth", f"{f.id} hole depth", depth))
        d += _positions(f, geo)
    elif k == K.slot and _p(f, "groove"):
        # face groove: checked by its diameters, width and depth (no length: it is a ring)
        d.append(_Draft(f, "inside_size", f"{f.id} groove width", _p(f, "width"), primary=True))
        d.append(_Draft(f, "depth", f"{f.id} groove depth", _p(f, "depth")))
        d.append(_Draft(f, "hole_diameter", f"{f.id} groove outer dia", _p(f, "outer_diameter")))
        d.append(_Draft(f, "outside_diameter", f"{f.id} groove inner dia", _p(f, "inner_diameter")))
    elif k == K.slot and _p(f, "keyway"):
        d.append(_Draft(f, "inside_size", f"{f.id} keyway width", _p(f, "width"), primary=True))
        if _p(f, "internal") and _p(f, "bore_diameter") and _p(f, "depth"):
            # a hub keyway is gauged across the bore to its floor (DIN 6885-1 t2: +0.2/0)
            over = round(_p(f, "bore_diameter") + _p(f, "depth"), 4)
            d.append(_Draft(f, "depth", f"{f.id} keyway depth over bore {over:g}", over,
                            tol=Tolerance(plus=0.2, minus=0.0, source="default")))
        else:
            d.append(_Draft(f, "depth", f"{f.id} keyway depth", _p(f, "depth")))
        if not _p(f, "internal"):
            d.append(_Draft(f, "inside_size", f"{f.id} keyway length", _p(f, "length")))
            d += _positions(f, geo)
    elif k in (K.pocket, K.slot):
        w, L, D = _p(f, "width"), _p(f, "length"), _p(f, "depth")
        d.append(_Draft(f, "inside_size", f"{f.id} {_label(f)} width", w, primary=True))
        d.append(_Draft(f, "inside_size", f"{f.id} {_label(f)} length", L))
        if not (geo.is_sheet_metal and D and geo.sheet_thickness_mm and abs(D - geo.sheet_thickness_mm) < 1e-6):
            d.append(_Draft(f, "depth", f"{f.id} {_label(f)} depth", D))
        d += _positions(f, geo)
    elif k == K.step and _p(f, "flat"):
        # wrench flats: across-flats size, length, and where they start along the shaft
        d.append(_Draft(f, "outside_size", f"{f.id} across flats {_p(f, 'across_flats'):g}", _p(f, "across_flats"),
                        primary=True))
        d.append(_Draft(f, "outside_size", f"{f.id} flat length {_p(f, 'length'):g}", _p(f, "length")))
        if f.location is not None:
            s = geo.bbox.size
            i = max(range(3), key=lambda k2: s[k2])
            turned = [g for g in geo.features if g.kind == K.turned_diameter and g.axis is not None]
            if turned:
                a = turned[0].axis
                i = max(range(3), key=lambda k2: abs((a.x, a.y, a.z)[k2]))
            loc = (f.location.x, f.location.y, f.location.z)[i]
            lo = (geo.bbox.min.x, geo.bbox.min.y, geo.bbox.min.z)[i]
            start = round(loc - (_p(f, "length") or 0) / 2 - lo, 4)
            d.append(_Draft(f, "position", f"{f.id} flat position {'XYZ'[i]} {start:g} from datum", start))
    elif k == K.step and _p(f, "boss"):
        d.append(_Draft(f, "height", f"{f.id} lug thickness {_p(f, 'thickness'):g}", _p(f, "thickness"),
                        primary=True))
        d.append(_Draft(f, "outside_size", f"{f.id} lug width {_p(f, 'width'):g}", _p(f, "width")))
    elif k == K.step:
        h, w = _p(f, "height", "depth"), _p(f, "width")
        d.append(_Draft(f, "height", f"{f.id} step height", h, primary=True))
        d.append(_Draft(f, "height", f"{f.id} step width", w))
    elif k == K.turned_diameter:
        dia, L = _p(f, "diameter"), _p(f, "length")
        L = _shoulder_length(f, geo, L)
        d.append(_Draft(f, "outside_diameter", f"{f.id} dia {dia:.3f}" if dia else f"{f.id} dia", dia, primary=True))
        if L:
            d.append(_Draft(f, "outside_size", f"{f.id} length {L:g}", L))
    elif k == K.chamfer:
        # geometry gives the chamfer leg as "width"; older callers use "size"
        size = _p(f, "width", "size")
        d.append(_Draft(f, "chamfer", f"{f.id} chamfer {size:g}" if size else f"{f.id} chamfer", size, primary=True,
                        default_kind="edge"))
    elif k == K.fillet:
        d.append(_Draft(f, "radius", f"{f.id} radius", _p(f, "radius"), primary=True, default_kind="edge"))
    elif k == K.bend:
        ang = _p(f, "angle")
        d.append(_Draft(f, "angle", f"{f.id} bend angle {ang:g} deg" if ang else f"{f.id} bend angle", ang,
                        unit="deg", primary=True, default_kind="sheet_angle"))
    elif k == K.planar_face and f.tolerance is not None:
        ai = _axis_index(f)
        if ai is not None and f.location is not None:
            loc = (f.location.x, f.location.y, f.location.z)[ai]
            lo = (geo.bbox.min.x, geo.bbox.min.y, geo.bbox.min.z)[ai]
            d.append(_Draft(f, "height", f"{f.id} face height {'XYZ'[ai]}", round(loc - lo, 4), primary=True))
        else:
            d.append(_Draft(f, "profile", f"{f.id} face profile", 0.0, primary=True))
    elif k == K.outer_profile and f.tolerance is not None:
        d.append(_Draft(f, "profile", f"{f.id} outer profile", 0.0, primary=True))
    return d


def _pattern_drafts(p: Pattern, geo: PartGeometry) -> list[_Draft]:
    """A bolt circle or a row is checked once: the member size, the circle diameter or
    the pitch, and (for a row) where its first member sits."""
    f = p.members[0]
    tag = f" ({p.count}X)"
    out = []
    for d in _feature_drafts(f, geo):
        if d.char_type == "position":
            if p.kind in ("linear", "grid"):
                d.description += " (first of row)" if p.kind == "linear" else " (first of field)"
                out.append(d)
            continue
        d.description += tag
        out.append(d)
    if p.kind == "circular":
        out.append(_Draft(f, "position", f"{f.id} {_label(f)} bolt circle PCD {p.diameter:g}{tag}", p.diameter))
    else:
        out.append(_Draft(f, "position", f"{f.id} {_label(f)} pitch {p.pitch:g}{tag}", p.pitch))
    return out


def _overall(geo: PartGeometry) -> list[_Draft]:
    s = geo.bbox.size
    if geo.is_rotational:
        # the turning axis: the one whose cross-section is round (a flange can be
        # wider than the part is long)
        turned = [f for f in geo.features if f.kind == FeatureKind.turned_diameter and f.axis is not None]
        if turned:
            a = turned[0].axis
            i = max(range(3), key=lambda k: abs((a.x, a.y, a.z)[k]))
        else:
            round_ = [k for k in range(3) if abs(s[(k + 1) % 3] - s[(k + 2) % 3]) < 1e-3]
            i = round_[0] if len(round_) == 1 else max(range(3), key=lambda k: s[k])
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


def draft_plan(part: PartInput, geo: PartGeometry, routing: Routing,
               engineer_tolerances: list[dict] | None = None) -> InspectionPlan:
    """Draft the inspection plan. Also writes each characteristic id onto the routing
    operations that make or re-check it (`Operation.inspection_characteristic_ids`).

    `engineer_tolerances`: the part's stated tolerances (meta.json "tolerances", or a
    customer drawing's), applied over the defaults with source "engineer"; see
    `drawing_tolerances`."""
    made_by, last_op = _making_ops(routing)
    drafts = _overall(geo)
    member_of = {f.id: p for p in find_patterns(geo.features) for f in p.members}
    for f in geo.features:
        p = member_of.get(f.id)
        if p is None:
            drafts += _feature_drafts(f, geo)
        elif f is p.members[0]:
            drafts += _pattern_drafts(p, geo)

    chars: list[Characteristic] = []
    for i, dr in enumerate(drafts, start=1):
        reasons: list[str] = []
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
        # operation link
        seq = made_by.get(f.id) if f is not None else last_op
        if seq is None:
            reasons.append("no routing operation makes this feature")
        ready = not reasons
        score = 0.95 if ready else (0.4 if reasons == ["default general tolerance; engineer must confirm"] else 0.2)
        chars.append(Characteristic(
            id=f"C{i:03d}", feature_id=f.id if f is not None else None, description=dr.description,
            nominal=round(nominal, 4), plus=round(plus, 4), minus=round(minus, 4), unit=dr.unit,  # type: ignore[arg-type]
            gauge=gauge, sampling=sampling, operation_seq=seq, critical=critical,
            confidence=Confidence(score=score, ready=ready, reasons=reasons,
                                  estimates={"band": round(band, 4)}),
        ))

    if engineer_tolerances:
        from .drawing_tolerances import apply
        chars = apply(chars, engineer_tolerances, geo, part.quantity, CRITICAL_HALF_BAND_MM)
        for c in chars:
            if c.operation_seq is None and c.feature_id is None:
                c.operation_seq = last_op
    _link_routing(routing, chars)
    return InspectionPlan(part_number=part.part_number, revision=part.revision, characteristics=chars)


def _link_routing(routing: Routing, chars: list[Characteristic]) -> None:
    by_seq = {op.seq: op for op in routing.operations}
    for op in routing.operations:
        op.inspection_characteristic_ids = []
    for c in chars:
        targets = set()
        if c.operation_seq is not None:
            targets.add(c.operation_seq)
        if c.feature_id is not None:  # inspection ops that re-list the feature (in-process, CMM)
            for op in routing.operations:
                if c.feature_id in op.feature_ids:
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
        if c.feature_id:
            by_feat.setdefault(c.feature_id, []).append(c)
    dimensional = HOLE_KINDS | {K.pocket, K.slot, K.step, K.turned_diameter, K.chamfer, K.fillet, K.bend}
    first_of = {f.id: p.members[0].id for p in find_patterns(geo.features) for f in p.members}
    for f in geo.features:
        cs = by_feat.get(first_of.get(f.id, f.id), [])
        if (f.tolerance is not None or f.kind in dimensional) and not cs:
            gaps.append(f"{f.id} ({f.kind.value}) has no characteristic")
            continue
        if f.tolerance is not None and f.kind != K.threaded_hole:
            t = f.tolerance
            if not any(abs(c.plus - abs(t.plus)) < 1e-9 and abs(c.minus - abs(t.minus)) < 1e-9 for c in cs):
                gaps.append(f"{f.id} tolerance +{t.plus}/-{t.minus} not carried to any characteristic")
    if not any(c.feature_id is None for c in plan.characteristics):
        gaps.append("no overall-size characteristic")
    return gaps
