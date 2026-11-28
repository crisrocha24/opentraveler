"""Rules engine: picks the operations of a routing from the part geometry.

Output is a list of `PlannedOp` in routing order, with no times yet. Each
planned op carries the rule problems that must block `ready` (`blockers`) and
the routing-level questions it raised. Times are added by `physics`.

Rule ids match `ShopConfig.rules`; a rule that the shop has disabled is skipped.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from mfgr.model import Feature, FeatureKind, Material, PartGeometry, PartInput, ShopConfig, Vec3, WorkCenter

from .shop import cutting_data, wc_data

K = FeatureKind

HOLE_KINDS = {K.through_hole, K.blind_hole, K.threaded_hole, K.counterbore}
# features that need a known access axis to be put in a setup
AXIS_REQUIRED = HOLE_KINDS | {K.pocket, K.slot, K.step}
# features a fiber laser cuts in sheet
LASER_KINDS = {K.through_hole, K.slot, K.outer_profile, K.pocket, K.fillet}

CRITICAL_HALF_BAND_MM = 0.05  # explicit tolerance at or tighter than +/-0.05 -> in-process inspection
CMM_HALF_BAND_MM = 0.025  # at or tighter than +/-0.025 -> CMM

_COS_1DEG = math.cos(math.radians(1.0))


@dataclass
class PlannedOp:
    tag: str  # stock_saw, laser, turn, mill, mill5, brake, deburr, wash, outside, inspect_inproc, cmm, inspect_final, pack
    wc: WorkCenter
    description: str
    feature_ids: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)  # rule problems: keep the line not ready
    ctx: dict = field(default_factory=dict)  # data for the time model (axis, bulk share, ...)


@dataclass
class Plan:
    ops: list[PlannedOp]
    questions: list[str]
    global_blockers: list[str]  # problems that make every line not ready
    material: Material | None
    material_placeholder: bool


# ---------------------------------------------------------------------------
# geometry helpers
# ---------------------------------------------------------------------------

def half_band(f: Feature) -> float | None:
    if f.tolerance is None:
        return None
    return (abs(f.tolerance.plus) + abs(f.tolerance.minus)) / 2.0


def fits(wc: WorkCenter, dims: tuple[float, float, float]) -> bool:
    """Part (any orientation) fits the work center envelope."""
    a = sorted(float(d) for d in dims)
    b = sorted(float(d) for d in wc.max_envelope_mm)
    return all(x <= y + 1e-9 for x, y in zip(a, b))


def pick_wc(shop: ShopConfig, kind: str, dims: tuple[float, float, float]) -> tuple[WorkCenter | None, str | None]:
    """Cheapest (then smallest) work center of `kind` whose envelope fits."""
    cands = [wc for wc in shop.work_centers if wc.kind == kind]
    if not cands:
        return None, f"shop has no {kind} work center"
    ok = [wc for wc in cands if fits(wc, dims)]
    if not ok:
        d = " x ".join(f"{x:.0f}" for x in dims)
        return None, f"part/stock {d} mm does not fit any {kind} work center ({', '.join(w.id for w in cands)})"
    ok.sort(key=lambda w: (w.machine_rate_per_hr, math.prod(w.max_envelope_mm), w.id))
    return ok[0], None


def unit(v: Vec3) -> tuple[float, float, float] | None:
    n = math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)
    if n < 1e-12:
        return None
    return (v.x / n, v.y / n, v.z / n)


def axis_key(v: Vec3) -> str | None:
    u = unit(v)
    if u is None:
        return None
    names = ("X", "Y", "Z")
    for i, c in enumerate(u):
        if abs(c) >= _COS_1DEG:
            return ("+" if c > 0 else "-") + names[i]
    return "(" + ",".join(f"{c:+.3f}" for c in u) + ")"


def is_principal(key: str) -> bool:
    return not key.startswith("(")


def part_dims(geo: PartGeometry) -> tuple[float, float, float]:
    return tuple(float(x) for x in geo.bbox.size)  # type: ignore[return-value]


def stock_dims(geo: PartGeometry) -> tuple[float, float, float]:
    s = geo.stock_size_mm
    if s and all(x > 0 for x in s):
        return (float(s[0]), float(s[1]), float(s[2]))
    return part_dims(geo)


def rotation_axis(geo: PartGeometry) -> tuple[float, float, float]:
    for f in geo.features:
        if f.kind == K.turned_diameter and f.axis is not None:
            u = unit(f.axis)
            if u:
                return u
    size = part_dims(geo)
    i = max(range(3), key=lambda k: size[k])
    return tuple(1.0 if k == i else 0.0 for k in range(3))  # type: ignore[return-value]


def _parallel(u: tuple[float, float, float], v: Vec3 | None) -> bool:
    if v is None:
        return False
    w = unit(v)
    if w is None:
        return False
    return abs(sum(a * b for a, b in zip(u, w))) >= _COS_1DEG


def _on_axis(geo: PartGeometry, axis: tuple[float, float, float], loc: Vec3 | None, tol: float = 0.5) -> bool:
    if loc is None:
        return True  # unknown location on a parallel hole: assume a center hole
    c = ((geo.bbox.min.x + geo.bbox.max.x) / 2, (geo.bbox.min.y + geo.bbox.max.y) / 2,
         (geo.bbox.min.z + geo.bbox.max.z) / 2)
    d = (loc.x - c[0], loc.y - c[1], loc.z - c[2])
    t = sum(a * b for a, b in zip(d, axis))
    perp = [d[i] - t * axis[i] for i in range(3)]
    return math.sqrt(sum(p * p for p in perp)) <= tol


# ---------------------------------------------------------------------------
# finish parsing
# ---------------------------------------------------------------------------

_NO_FINISH = ("none", "as machined", "as-machined", "break edges", "deburr", "n/a", "na", "raw")


def parse_finish(finish: str | None) -> dict:
    """-> {"anodize": bool, "heat_treat": bool, "bead_blast": bool, "unknown": [tokens]}"""
    out = {"anodize": False, "heat_treat": False, "bead_blast": False, "unknown": []}
    if not finish:
        return out
    for raw in finish.replace(";", ",").replace("+", ",").replace("/", ",").split(","):
        t = raw.strip().lower()
        if not t:
            continue
        if "anod" in t:
            out["anodize"] = True
        elif "heat treat" in t or "harden" in t or t.startswith("ht") or "temper" in t or "quench" in t:
            out["heat_treat"] = True
        elif "bead" in t or "blast" in t:
            out["bead_blast"] = True
        elif t in _NO_FINISH:
            pass
        else:
            out["unknown"].append(raw.strip())
    return out


# ---------------------------------------------------------------------------
# the rules
# ---------------------------------------------------------------------------

def plan_operations(part: PartInput, geo: PartGeometry, shop: ShopConfig, material: Material | None,
                    material_note: str | None) -> Plan:
    enabled = set(shop.rules) if shop.rules else None

    def on(rule: str) -> bool:
        return enabled is None or rule in enabled

    ops: list[PlannedOp] = []
    questions: list[str] = []
    gblock: list[str] = []
    placeholder = material is None
    if material_note:
        questions.append(material_note)
    if material is None:
        # not a global blocker: draft.py marks only the material-dependent lines
        material = next((m for m in shop.materials if m.code == "AL6061-T6"), None) or (
            shop.materials[0] if shop.materials else None)
    if part.quantity is None:
        questions.append("Lot quantity not given: enter the typical order quantity.")
        gblock.append("lot quantity unknown; setup/fixture plan and history match depend on it")
    elif part.quantity <= 0:
        questions.append(f"Lot quantity {part.quantity} is not valid.")
        gblock.append(f"invalid lot quantity {part.quantity}")

    def need(kind: str, dims, what: str) -> WorkCenter | None:
        wc, why = pick_wc(shop, kind, dims)
        if wc is None:
            questions.append(f"No work center for {what}: {why}.")
            gblock.append(f"routing incomplete: no work center for {what}")
        return wc

    sdims = stock_dims(geo)
    pdims = part_dims(geo)
    feats = list(geo.features)
    used: set[str] = set()

    # ---- stock prep ------------------------------------------------------
    cut_ops: list[PlannedOp] = []
    if geo.is_sheet_metal:
        if on("sheet_laser_brake"):
            wc = need("laser", sdims, "laser cutting the blank")
            if wc is not None:
                lf = [f for f in feats if f.kind in LASER_KINDS]
                op = PlannedOp("laser", wc, "Laser cut blank, holes and cutouts", [f.id for f in lf])
                t = geo.sheet_thickness_mm or min(sdims)
                cd = cutting_data(material) if material else None
                maxt = wc_data(wc).max_sheet_mm.get(cd.group if cd else "", 0.0) if cd else 0.0
                if cd is None or cd.laser_k is None:
                    op.blockers.append(f"{material.code if material else 'material'} is not laser-cut in this shop")
                    questions.append(f"{material.code if material else 'Material'} cannot be laser cut here; "
                                     "choose another cutting method.")
                elif t > maxt:
                    op.blockers.append(f"sheet {t:.1f} mm exceeds {wc.id} capacity {maxt:.0f} mm for {cd.group}")
                    questions.append(f"Sheet thickness {t:.1f} mm is over the laser limit ({maxt:.0f} mm).")
                if geo.sheet_thickness_mm is None:
                    op.blockers.append("sheet thickness not reported by geometry; using smallest stock dimension")
                op.ctx["thickness"] = t
                cut_ops.append(op)
                used |= {f.id for f in lf}
    elif on("stock_prep") and geo.stock.value in ("bar_round", "bar_rect", "plate"):
        wc, why = pick_wc(shop, "saw", sdims)
        if wc is not None:
            cut_ops.append(PlannedOp("stock_saw", wc, f"Saw cut {geo.stock.value.replace('_', ' ')} stock "
                                     f"{' x '.join(f'{x:.0f}' for x in sdims)}"))
        else:
            questions.append(f"Stock {' x '.join(f'{x:.0f}' for x in sdims)} mm does not fit the saw: "
                             "order stock cut to size?")
    ops += cut_ops

    # ---- turning ---------------------------------------------------------
    machining: list[PlannedOp] = []
    if geo.is_rotational and on("turn_rotational") and not geo.is_sheet_metal:
        ax = rotation_axis(geo)
        tf = []
        for f in feats:
            if f.id in used:
                continue
            if f.kind == K.turned_diameter:
                tf.append(f)
            elif f.kind in (K.chamfer, K.fillet, K.planar_face) and (f.axis is None or _parallel(ax, f.axis)):
                tf.append(f)
            elif f.kind in HOLE_KINDS and _parallel(ax, f.axis) and _on_axis(geo, ax, f.location):
                tf.append(f)
            elif f.kind == K.step and _parallel(ax, f.axis):
                tf.append(f)
        wc = need("lathe", pdims, "turning")
        if wc is not None:
            op = PlannedOp("turn", wc, "Turn OD, face, drill on center" if tf else "Turn and face",
                           [f.id for f in tf])
            op.ctx["bulk"] = True
            op.ctx["axis"] = ax
            machining.append(op)
            used |= {f.id for f in tf}

    # ---- milling: one setup per access axis ------------------------------
    mill_feats = [f for f in feats if f.id not in used and f.kind != K.bend
                  and not (geo.is_sheet_metal and f.kind == K.chamfer)]
    groups: dict[str, list[Feature]] = {}
    no_axis: list[Feature] = []
    for f in mill_feats:
        key = axis_key(f.axis) if f.axis is not None else None
        if key is None:
            no_axis.append(f)
        else:
            groups.setdefault(key, []).append(f)
    principal = {k: v for k, v in groups.items() if is_principal(k)}
    compound = {k: v for k, v in groups.items() if not is_principal(k)}
    if not principal and not compound and no_axis:
        principal["+Z"] = []
    need_mill_bulk = not geo.is_sheet_metal and not machining  # prismatic: bulk removal on the mill
    if not principal and not compound and need_mill_bulk and geo.removed_volume_mm3 > 0:
        principal["+Z"] = []

    mill_ops: list[PlannedOp] = []
    if principal and on("mill_setup_per_axis"):
        order = sorted(principal, key=lambda k: (-len(principal[k]), k))
        wc = need("mill_3ax", stock_dims(geo) if not machining else pdims, "3-axis milling")
        if wc is not None:
            for i, key in enumerate(order, start=1):
                fs = principal[key]
                op = PlannedOp("mill", wc, f"Mill setup {i}: features from {key}", [f.id for f in fs])
                op.ctx["axis_key"] = key
                op.ctx["setup_index"] = i
                if i == 1 and no_axis:
                    for f in no_axis:
                        op.feature_ids.append(f.id)
                        if f.kind in AXIS_REQUIRED:
                            op.blockers.append(f"{f.id} ({f.kind.value}) has no access axis; assumed setup 1 ({key})")
                    no_axis = []
                mill_ops.append(op)
    if compound and on("five_axis_compound"):
        wc = need("mill_5ax", stock_dims(geo) if not machining else pdims, "compound-angle features (5-axis)")
        if wc is not None:
            fs = [f for k in sorted(compound) for f in compound[k]]
            op = PlannedOp("mill5", wc, f"5-axis: {len(compound)} compound-angle orientation(s)", [f.id for f in fs])
            op.ctx["orientations"] = len(compound)
            if no_axis:
                for f in no_axis:
                    op.feature_ids.append(f.id)
                    if f.kind in AXIS_REQUIRED:
                        op.blockers.append(f"{f.id} ({f.kind.value}) has no access axis")
                no_axis = []
            mill_ops.append(op)
    if no_axis:  # nothing took them
        ids = ", ".join(f.id for f in no_axis)
        questions.append(f"Features {ids} have no machining operation.")
        gblock.append(f"routing incomplete: {ids} not assigned to any operation")
    if need_mill_bulk and mill_ops:
        principal_ops = [o for o in mill_ops if o.tag == "mill"] or mill_ops
        for o in principal_ops:
            o.ctx["bulk_share"] = 1.0 / len(principal_ops)
    machining += mill_ops
    ops += machining

    # ---- forming ---------------------------------------------------------
    bends = [f for f in feats if f.kind == K.bend]
    if bends:
        if not geo.is_sheet_metal:
            questions.append("Bends found on a part that is not sheet metal; check the geometry.")
            gblock.append("bend features on a non-sheet part")
        elif on("sheet_laser_brake"):
            wc = need("brake", sdims, "press brake forming")
            if wc is not None:
                op = PlannedOp("brake", wc, f"Form {len(bends)} bend(s)", [f.id for f in bends])
                op.ctx["thickness"] = geo.sheet_thickness_mm or min(sdims)
                ops.append(op)

    # ---- deburr + wash ---------------------------------------------------
    cutting = [o for o in ops if o.tag in ("laser", "turn", "mill", "mill5")]
    if cutting and on("deburr_after_cut"):
        wc = need("deburr", pdims, "deburr")
        if wc is not None:
            chamfers = [f.id for f in feats if geo.is_sheet_metal and f.kind == K.chamfer]
            ops.append(PlannedOp("deburr", wc, "Deburr all edges" + (", sheet edge breaks" if chamfers else ""),
                                 chamfers))
    fin = parse_finish(part.finish)
    if part.finish is None:
        questions.append("Finish not specified: routing assumes no coating or heat treatment.")
    if cutting and on("wash"):
        wc = need("finish", pdims, "wash")
        if wc is not None:
            op = PlannedOp("wash", wc, "Wash and dry" + (", bead blast" if fin["bead_blast"] else ""))
            op.ctx["bead_blast"] = fin["bead_blast"]
            ops.append(op)
    elif fin["bead_blast"]:
        wc = need("finish", pdims, "bead blast")
        if wc is not None:
            op = PlannedOp("wash", wc, "Bead blast")
            op.ctx["bead_blast"] = True
            ops.append(op)

    # ---- outside processing ---------------------------------------------
    if on("outside_finish"):
        for flag, wid, what, prop in (("heat_treat", "OSP-HT", "heat treat", "heat_treatable"),
                                      ("anodize", "OSP-ANOD", "anodize", "anodizable")):
            if not fin[flag]:
                continue
            wc = next((w for w in shop.work_centers if w.id == wid and fits(w, pdims)), None)
            if wc is None:
                wc = next((w for w in shop.work_centers if w.kind == "outside" and what.split()[0] in w.name.lower()
                           and fits(w, pdims)), None)
            if wc is None:
                questions.append(f"No outside-processing work center for {what}.")
                gblock.append(f"routing incomplete: no work center for {what}")
                continue
            op = PlannedOp("outside", wc, f"Outside processing: {what} ({part.finish})")
            if material is not None and not placeholder and not getattr(cutting_data(material), prop):
                op.blockers.append(f"{what} specified but {material.code} is not normally {what}d")
                questions.append(f"Finish '{part.finish}' asks for {what}, which does not suit {material.code}.")
            if flag == "heat_treat":
                op.blockers.append("confirm heat treat sequence relative to finish machining")
            ops.append(op)
    for tok in fin["unknown"]:
        questions.append(f"Finish '{tok}' is not a process this shop routes; add the operation manually.")
        gblock.append(f"routing incomplete: finish '{tok}' not routed")

    # ---- inspection -----------------------------------------------------
    tight = [f for f in feats if (hb := half_band(f)) is not None and hb <= CMM_HALF_BAND_MM + 1e-12]
    if on("inspect_after_critical"):
        out: list[PlannedOp] = []
        for o in ops:
            out.append(o)
            if o.tag not in ("turn", "mill", "mill5", "laser", "brake"):
                continue
            crit = [fid for fid in o.feature_ids
                    if (f := _feat(geo, fid)) is not None and (hb := half_band(f)) is not None
                    and hb <= CRITICAL_HALF_BAND_MM + 1e-12]
            if crit:
                wc = need("inspect", pdims, "in-process inspection")
                if wc is not None:
                    ip = PlannedOp("inspect_inproc", wc, f"In-process inspect after {o.wc.id}: {', '.join(crit)}",
                                   list(crit))
                    ip.ctx["after"] = o
                    out.append(ip)
        ops = out
    if tight and on("cmm_tight_tolerance"):
        wc = need("cmm", pdims, "CMM inspection of tolerances at or under +/-0.025 mm")
        if wc is not None:
            ops.append(PlannedOp("cmm", wc, f"CMM inspect {len(tight)} tight feature(s)", [f.id for f in tight]))
    if on("final_inspect"):
        wc = need("inspect", pdims, "final inspection")
        if wc is not None:
            ops.append(PlannedOp("inspect_final", wc, "Final inspection"))
    if on("pack"):
        wc = need("pack", pdims, "pack")
        if wc is not None:
            ops.append(PlannedOp("pack", wc, "Pack"))

    # dedupe questions, keep order
    seen: set[str] = set()
    qs = [q for q in questions if not (q in seen or seen.add(q))]
    return Plan(ops=ops, questions=qs, global_blockers=gblock, material=material, material_placeholder=placeholder)


def _feat(geo: PartGeometry, fid: str) -> Feature | None:
    for f in geo.features:
        if f.id == fid:
            return f
    return None
