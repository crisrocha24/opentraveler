"""In-process analysis: STEP -> PartGeometry. Call through `mfgr.geometry.analyze`,
which runs this in a sandboxed subprocess."""

from __future__ import annotations

import math
import os
import re

import numpy as np

from mfgr.model import BBox, Feature, FeatureKind, PartGeometry, StockKind, Tolerance, Vec3

from . import _features as fx
from . import _grooves as gv
from ._glb import export_glb
from ._occ import AxisLine, bbox, build_records, count_solids, volume
from ._step import PmiItem, load_step, thread_callout

KIND_ORDER = [
    FeatureKind.through_hole,
    FeatureKind.blind_hole,
    FeatureKind.threaded_hole,
    FeatureKind.counterbore,
    FeatureKind.pocket,
    FeatureKind.slot,
    FeatureKind.step,
    FeatureKind.turned_diameter,
    FeatureKind.bend,
    FeatureKind.chamfer,
    FeatureKind.fillet,
    FeatureKind.outer_profile,
    FeatureKind.planar_face,
]

# stock allowances (mm)
ROUND_DIA_ALLOW = 2.0  # on diameter, then up to the next stock size
ROUND_LEN_ALLOW = 5.0  # facing both ends + part-off
PLATE_XY_ALLOW = 6.0  # 3 mm per side for the saw cut / outer profile
PLATE_T_ALLOW = 2.0  # 1 mm per side for facing
BAR_LEN_ALLOW = 5.0
BAR_SECTION_ALLOW = 2.0
SHEET_BORDER = 10.0  # 5 mm skeleton border around the blank
STD_ROUND = [
    3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 30, 32, 35, 38, 40, 45, 50, 55, 60, 65, 70,
    75, 80, 85, 90, 95, 100, 110, 120, 130, 140, 150, 160, 170, 180, 190, 200, 220, 250, 280, 300,
]


def _v(a) -> Vec3:
    return Vec3(x=float(a[0]), y=float(a[1]), z=float(a[2]))


def _vr(a) -> Vec3:
    return Vec3(x=round(float(a[0]), 6) + 0.0, y=round(float(a[1]), 6) + 0.0, z=round(float(a[2]), 6) + 0.0)


def _up(x: float) -> float:
    return float(math.ceil(x - 1e-9))


def _round_stock(d: float) -> float:
    for s in STD_ROUND:
        if s >= d - 1e-9:
            return float(s)
    return _up(d / 10.0) * 10.0


def _attach_pmi(feats: list[Feature], pmi: list[PmiItem]) -> None:
    for item in pmi:
        matches = [f for f in feats if set(f.face_ids) & set(item.face_ids)]
        if not matches:
            continue
        def score(f: Feature) -> tuple[int, int]:
            val_hit = item.value is not None and any(abs(v - item.value) < 1e-3 for v in f.params.values())
            return (0 if val_hit else 1, KIND_ORDER.index(f.kind))
        f = sorted(matches, key=score)[0]
        if item.kind == "dimension":
            if item.plus is not None and item.minus is not None and f.tolerance is None:
                f.tolerance = Tolerance(plus=float(item.plus), minus=float(item.minus), source="pmi")
            if item.value is not None:
                f.params.setdefault("pmi_nominal", float(item.value))
        else:
            key = "gdt_" + re.sub(r"[^a-z0-9]+", "_", item.type_name.split("_")[-1].lower()).strip("_")
            if item.value is not None:
                f.params[key] = float(item.value)
        call = thread_callout(item.name)
        if call and f.kind in (FeatureKind.through_hole, FeatureKind.blind_hole):
            f.kind = FeatureKind.threaded_hole
            m = re.match(r"M(\d+(?:[.,]\d+)?)(?:\s*[xX]\s*(\d+(?:[.,]\d+)?))?", call)
            if m:
                f.params["thread_nominal"] = float(m.group(1).replace(",", "."))
                if m.group(2):
                    f.params["pitch"] = float(m.group(2).replace(",", "."))


def analyze_in_process(step_path: str, out_dir: str, write_glb: bool = True) -> PartGeometry:
    loaded = load_step(step_path)
    shape = loaded.shape
    if count_solids(shape) == 0:
        raise ValueError("STEP file has no solid body (surfaces or wireframe only)")
    lo, hi = bbox(shape)
    vol = abs(volume(shape))
    recs, edges = build_records(shape)
    ctx = fx.Ctx(shape=shape, recs=recs, edges=edges, bb_min=lo, bb_max=hi)

    rot_axis: AxisLine | None = fx.rotational_axis(ctx)
    sheet = None if rot_axis is not None else fx.sheet_analysis(ctx)
    is_sheet = rot_axis is None and fx.is_sheet(sheet, ctx)

    gv.find_face_grooves(ctx)
    gv.find_keyed_bores(ctx)
    fx.find_holes(ctx)
    if rot_axis is not None:
        fx.find_turned(ctx, rot_axis)
        gv.find_shaft_keyseats(ctx, rot_axis)
        gv.find_shaft_flats(ctx, rot_axis)
        fx.find_chamfers(ctx, planar=True)
        fx.find_fillets(ctx)
        fx.find_planar_extremes(ctx, rot_axis.dv)
    elif is_sheet:
        fx.find_bends(ctx, sheet)
        fx.find_sheet_profile(ctx, sheet)
    else:
        fx.find_depressions(ctx)
        gv.find_full_radius_slots(ctx)  # after: an end-milled slot's round ends are not full-radius slots
        fx.find_chamfers(ctx, planar=True)
        fx.find_fillets(ctx)
        fx.find_outer_profile(ctx)
        fx.find_planar_extremes(ctx, ctx.primary_axis)

    # stock
    if rot_axis is not None:
        pts = [p for e in edges.values() for p in e.samples] or [v for r in recs for v in r.vertices]
        rmax = max(float(np.linalg.norm(rot_axis.radial(p))) for p in pts)
        ts = [rot_axis.t(p) for p in pts]
        length = max(ts) - min(ts)
        dia = _round_stock(2 * rmax + ROUND_DIA_ALLOW)
        slen = _up(length + ROUND_LEN_ALLOW)
        stock, stock_size = StockKind.bar_round, (slen, dia, dia)
        stock_vol = math.pi * dia * dia / 4.0 * slen
    elif is_sheet:
        fl, fw = fx.flat_pattern(ctx, sheet)
        fl, fw = max(fl, fw), min(fl, fw)
        t = sheet.thickness
        stock, stock_size = StockKind.sheet, (_up(fl + SHEET_BORDER), _up(fw + SHEET_BORDER), round(t, 3))
        stock_vol = stock_size[0] * stock_size[1] * t
    else:
        a, b, c = sorted((float(x) for x in hi - lo), reverse=True)  # length >= width >= thickness
        if a >= 3.0 * b:
            stock = StockKind.bar_rect
            stock_size = (_up(a + BAR_LEN_ALLOW), _up(b + BAR_SECTION_ALLOW), _up(c + BAR_SECTION_ALLOW))
        elif c <= 0.5 * b:
            stock = StockKind.plate
            stock_size = (_up(a + PLATE_XY_ALLOW), _up(b + PLATE_XY_ALLOW), _up(c + PLATE_T_ALLOW))
        else:
            stock = StockKind.bar_rect
            stock_size = (_up(a + BAR_LEN_ALLOW), _up(b + BAR_SECTION_ALLOW), _up(c + BAR_SECTION_ALLOW))
        stock_vol = stock_size[0] * stock_size[1] * stock_size[2]

    # stable ids: by kind, then by lowest face id
    raw = sorted(ctx.feats, key=lambda f: (KIND_ORDER.index(f.kind), min(f.face_ids) if f.face_ids else -1))
    feats = [
        Feature(
            id=f"F{n:03d}",
            kind=f.kind,
            face_ids=sorted(f.face_ids),
            params=dict(f.params),
            axis=_vr(f.axis) if f.axis is not None else None,
            location=_vr(f.location) if f.location is not None else None,
        )
        for n, f in enumerate(raw, start=1)
    ]
    has_pmi = bool(loaded.pmi)
    if has_pmi:
        try:
            _attach_pmi(feats, loaded.pmi)
        except Exception:
            pass

    glb_path = None
    if write_glb:
        os.makedirs(out_dir, exist_ok=True)
        glb_path = os.path.join(out_dir, "model.glb")
        export_glb(shape, glb_path)

    area = sum(r.area for r in recs)
    return PartGeometry(
        source_file=os.path.abspath(step_path),
        bbox=BBox(min=_v(lo), max=_v(hi)),
        volume_mm3=vol,
        surface_area_mm2=area,
        face_count=len(recs),
        is_rotational=rot_axis is not None,
        is_sheet_metal=is_sheet,
        sheet_thickness_mm=round(sheet.thickness, 6) if is_sheet else None,
        stock=stock,
        stock_size_mm=tuple(float(x) for x in stock_size),
        removed_volume_mm3=max(0.0, stock_vol - vol),
        features=feats,
        has_pmi=has_pmi,
        glb_path=glb_path,
    )
