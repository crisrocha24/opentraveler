"""draft_drawing: STEP + geometry + inspection plan -> a ballooned, self-checked sheet."""

from __future__ import annotations

import datetime as _dt
import os
from fractions import Fraction

from mfgr.model import Confidence, Drawing, DrawingDimension, InspectionPlan, PartGeometry, PartInput

from .annotate import Ann, Builder, Val, bind, choose_orientation, is_note_characteristic
from .export import read_dxf_texts, write_dxf, write_pdf, write_svg
from .layout import BALLOON_R, Layout, notes_height
from .sheet import Sheet, Text, prim_bbox, rect_inflate, rects_overlap, seg_hits_rect, segments
from .titleblock import draw_border, draw_title_block, frame_rect, title_rect
from .views import View, project_view

SHEETS = {"A3": (420.0, 297.0), "A4": (297.0, 210.0), "B": (431.8, 279.4), "C": (558.8, 431.8)}
SCALES = [10.0, 5.0, 4.0, 2.0, 1.0, 0.5, 0.4, 0.2, 0.1, 0.05, 0.02, 0.01]
VIEW_GAP = 12.0


def scale_text(s: float) -> str:
    f = Fraction(s).limit_denominator(1000)
    if f >= 1:
        return f"{f.numerator}:{f.denominator}" if f.denominator != 1 else f"{f.numerator}:1"
    return f"1:{num_(1 / s)}"


def num_(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _load_shape(step_path: str):
    from build123d import import_step

    shp = import_step(step_path)
    return shp.wrapped if hasattr(shp, "wrapped") else shp


def _views(shape, orient) -> dict[str, View]:
    views = {name: project_view(shape, name, orient.A, orient.V) for name in ("front", "top", "right")}
    views["iso"] = project_view(shape, "iso", orient.A, orient.V, hidden=False)
    return views


class Attempt:
    def __init__(self, scale: float):
        self.scale = scale
        self.sheet: Sheet | None = None
        self.layout: Layout | None = None
        self.problems: list[str] = []
        self.iso_scale = scale


def _group(anns: list[Ann], view: str, kind: str, side: str | None = None) -> list[Ann]:
    return [a for a in anns if a.view == view and a.kind == kind and (side is None or a.side == side)]


def _render(part: PartInput, sheet_size: str, views: dict[str, View], b: Builder, notes: list[tuple[str, Ann | None]],
            balloon_no: dict[str, int], scale: float) -> Attempt:
    W, H = SHEETS[sheet_size]
    at = Attempt(scale)
    frame = frame_rect(Sheet(W, H))
    tb = title_rect(Sheet(W, H))
    nh = notes_height(len(notes))
    notes_rect = (tb[0], tb[3] + 2.0, tb[2], tb[3] + 2.0 + nh)

    # pass 1: measure annotation bands of each principal view at this scale
    def bands_for(vname: str) -> dict[str, float]:
        v = views[vname]
        v.scale, v.ox, v.oy = scale, 0.0, 0.0
        scratch = Layout(Sheet(W, H), (-1e6, -1e6, 1e6, 1e6), [], balloon_no)
        out = {"left": 0.0, "right": 0.0, "top": 0.0, "bottom": 0.0}
        for side in out:
            ords = _group(b.anns, vname, "ordinate", side)
            e = scratch.ordinate_side(v, side, ords) if ords else 0.0
            lin = _group(b.anns, vname, "linear", side)
            e2 = scratch.linear_side(v, side, lin, start=(e + 6.0) if e else 10.0) if lin else 0.0
            out[side] = max(e, e2)
        return out

    bf, bt, br = bands_for("front"), bands_for("top"), bands_for("right")
    f, t, r, iso = views["front"], views["top"], views["right"], views["iso"]
    wf, hf = f.size
    _, ht = t.size
    wr, _ = r.size
    s = scale
    left = max(bf["left"], bt["left"]) + 4.0
    x_front = frame[0] + left
    gap_fr = bf["right"] + br["left"] + VIEW_GAP
    x_right = x_front + wf * s + gap_fr
    bottom = max(bf["bottom"], br["bottom"]) + 4.0
    y_front = frame[1] + bottom
    right_env = (x_right - br["left"], y_front - br["bottom"], x_right + wr * s + br["right"],
                 y_front + hf * s + br["top"])
    keep = (tb[0], tb[1], tb[2], notes_rect[3])
    if rects_overlap(right_env, rect_inflate(keep, 3.0)):
        y_front = keep[3] + 6.0 + br["bottom"]
    gap_ft = bf["top"] + bt["bottom"] + VIEW_GAP
    y_top = y_front + hf * s + gap_ft
    top_env_top = y_top + ht * s + bt["top"]
    right_env_right = x_right + wr * s + br["right"]
    if top_env_top > frame[3] - 3.0:
        at.problems.append("views do not fit the sheet height")
    if right_env_right > frame[2] - 3.0:
        at.problems.append("views do not fit the sheet width")
    # spread: centre the group horizontally in the free width
    slack = frame[2] - 3.0 - max(right_env_right, x_front + wf * s + bt["right"])
    if slack > 0:
        dx = min(slack * 0.35, 40.0)
        if rects_overlap((right_env[0] + dx, min(right_env[1], y_front - br["bottom"]), right_env[2] + dx, right_env[3]),
                         rect_inflate(keep, 3.0)):
            dx = 0.0
        x_front += dx
        x_right += dx
    f.scale, f.ox, f.oy = s, x_front, y_front
    t.scale, t.ox, t.oy = s, x_front, y_top
    r.scale, r.ox, r.oy = s, x_right, y_front
    # iso in the upper-right region
    reg_x0 = max(x_front + wf * s + bt["right"], x_right - br["left"]) + VIEW_GAP
    reg_y0 = max(y_front + hf * s + br["top"], notes_rect[3]) + VIEW_GAP
    reg = (reg_x0, reg_y0, frame[2] - 6.0, frame[3] - 6.0)
    iw, ih = iso.size
    iso_s = None
    for cand in [c for c in SCALES if c <= s]:
        if iw * cand <= reg[2] - reg[0] and ih * cand <= reg[3] - reg[1]:
            iso_s = cand
            break
    if iso_s is None or iso_s < s / 4:
        at.problems.append("no room for the isometric view")
        iso_s = iso_s or s / 4
    iso.scale = iso_s
    iso.ox = (reg[0] + reg[2]) / 2 - iw * iso_s / 2
    iso.oy = (reg[1] + reg[3]) / 2 - ih * iso_s / 2
    at.iso_scale = iso_s

    # pass 2: draw
    sheet = Sheet(W, H, sheet_size)
    draw_border(sheet)
    draw_title_block(sheet, part_number=part.part_number, revision=part.revision, description=part.description,
                     material=part.material or "SEE NOTE - NOT SPECIFIED", finish=part.finish or "",
                     scale=scale_text(s), sheet_no="1 OF 1", date=_dt.date.today().isoformat(), size=sheet_size)
    lay = Layout(sheet, frame, [tb, notes_rect], balloon_no)
    for name in ("front", "top", "right"):
        lay.draw_view(views[name])
    lay.draw_view(iso, hidden=False)
    if iso_s != s:
        ir = iso.sheet_rect()
        lay.text(Text((ir[0] + ir[2]) / 2, ir[1] - 5, f"ISOMETRIC VIEW  SCALE {scale_text(iso_s)}", 2.5,
                      anchor="middle", owner="label", kind="label"))
    for vname, cx, cy, rr in b.centermarks:
        lay.centermark(views[vname], cx, cy, rr)
    for vname, p, q in b.centerlines:
        lay.centerline(views[vname], p, q)
    for vname in ("front", "top", "right"):
        v = views[vname]
        for side in ("left", "right", "top", "bottom"):
            ords = _group(b.anns, vname, "ordinate", side)
            e = lay.ordinate_side(v, side, ords) if ords else 0.0
            lin = _group(b.anns, vname, "linear", side)
            if lin:
                lay.linear_side(v, side, lin, start=(e + 6.0) if e else 10.0)
    for a in b.anns:
        if a.kind == "callout":
            lay.callout(views[a.view], a)
    lay.notes(notes_rect[0] + 2.0, notes_rect[3] - 1.0, notes)
    at.sheet = sheet
    at.layout = lay
    at.problems += lay.problems
    return at


def _check_overlaps(sheet: Sheet, frame, tb) -> list[str]:
    """Text and balloons must not touch other text, other annotation lines or views."""
    issues = []
    texts = [t for t in sheet.texts() if t.kind in ("dim", "balloon", "note", "label")]
    boxes = [(t, t.bbox()) for t in texts]
    view_rects = {}
    for p in sheet.prims:
        o = getattr(p, "owner", None) or ""
        if o.startswith("view:"):
            bb = prim_bbox(p)
            r = view_rects.get(o)
            view_rects[o] = bb if r is None else (min(r[0], bb[0]), min(r[1], bb[1]), max(r[2], bb[2]), max(r[3], bb[3]))
    ann_segs = []
    for p in sheet.prims:
        o = getattr(p, "owner", None) or ""
        if o.startswith("view:") or o in ("border", "title") or isinstance(p, Text):
            continue
        if getattr(p, "fill", False):
            continue
        for sgm in segments(p):
            ann_segs.append((sgm, o))
    for i, (t, bb) in enumerate(boxes):
        inner = rect_inflate(bb, -0.15)
        for t2, bb2 in boxes[i + 1:]:
            if t.kind == "balloon" and t2.kind == "balloon" and t.owner == t2.owner and t.s == t2.s:
                continue
            if rects_overlap(inner, rect_inflate(bb2, -0.15)):
                issues.append(f"text '{t.s}' overlaps '{t2.s}'")
        for o, vr in view_rects.items():
            if t.kind != "note" and rects_overlap(inner, vr):
                issues.append(f"text '{t.s}' overlaps the {o[5:]} view")
        if t.kind in ("dim", "label", "note"):
            for sgm, o in ann_segs:
                if t.kind == "dim" and o.endswith(":b") and o[:-2] == t.owner:
                    continue
                if seg_hits_rect(*sgm, inner):
                    issues.append(f"text '{t.s}' is crossed by a line ({o})")
                    break
        if t.kind != "note" and rects_overlap(inner, tb):
            issues.append(f"text '{t.s}' overlaps the title block")
    return sorted(set(issues))


def _check_fits(sheet: Sheet, frame) -> list[str]:
    issues = []
    for p in sheet.prims:
        o = getattr(p, "owner", None) or ""
        if o == "border":
            continue
        bb = prim_bbox(p)
        if bb[0] < frame[0] - 1e-6 or bb[1] < frame[1] - 1e-6 or bb[2] > frame[2] + 1e-6 or bb[3] > frame[3] + 1e-6:
            issues.append(f"{type(p).__name__} ({o or 'unowned'}) falls outside the drawing frame")
    return sorted(set(issues))


def draft_drawing(part: PartInput, step_path: str, geo: PartGeometry, plan: InspectionPlan, out_dir: str,
                  sheet_size: str = "A3") -> Drawing:
    os.makedirs(out_dir, exist_ok=True)
    reasons: list[str] = []
    shape = _load_shape(step_path)
    orient = choose_orientation(geo)
    views = _views(shape, orient)
    views_ok = all(len(views[n].visible) > 0 for n in ("front", "top", "right", "iso"))
    if not views_ok:
        reasons.append("a principal view came out empty: " +
                       ", ".join(n for n in ("front", "top", "right", "iso") if not views[n].visible))

    b = Builder(geo, views, orient)
    b.build()
    reasons += b.reasons

    unbound, bind_reasons = bind(b.anns, plan.characteristics)
    reasons += bind_reasons

    # over-dimensioning: a full chain plus the overall -> drop one unbound chain link,
    # or show the overall as reference.
    chain = [a for a in b.anns if a.omittable]
    if chain:
        free = [a for a in chain if not a.char_ids]
        if free:
            b.anns.remove(free[-1])
        else:
            for a in b.anns:
                if a.kind == "linear" and a.rank == 2 and a.view == chain[0].view and a.side == chain[0].side:
                    if a.char_ids:
                        reasons.append(f"overall length carries {a.char_ids} but every chain link is also "
                                       "toleranced; the chain over-dimensions the part")
                    else:
                        a.ref = True

    # notes: general, feature notes, then characteristics that are notes by nature
    notes: list[tuple[str, Ann | None]] = [
        ("DIMENSIONS ARE IN MILLIMETERS. INTERPRET PER ASME Y14.5-2018.", None),
        ("UNLESS OTHERWISE SPECIFIED, GENERAL TOLERANCES ISO 2768-m.", None),
    ]
    if not part.material:
        notes.append(("MATERIAL NOT SPECIFIED - ENGINEER TO CONFIRM.", None))
        reasons.append("material is not specified")
    for a in b.anns:
        if a.kind == "note":
            notes.append((a.text(), a))
    note_anns = []
    for c in unbound:
        desc = c.description.upper()
        if is_note_characteristic(c) and (c.plus or c.minus):
            desc += f" ({c.plus:g}/-{c.minus:g})" if c.plus != c.minus else f" ({c.plus:g})"
        a = Ann(f"NC{c.id}", "note", None, [[desc]])
        a.extra_chars.append(c)
        note_anns.append(a)
        notes.append((a.text(), a))
        if not is_note_characteristic(c):
            reasons.append(f"{c.id} '{c.description}' ({c.nominal:g} {c.unit}) matches no dimension on the drawing; "
                           "shown as a note")

    balloon_no = {c.id: i + 1 for i, c in enumerate(plan.characteristics)}

    best: Attempt | None = None
    best_score = None
    W, H = SHEETS[sheet_size]
    fr = frame_rect(Sheet(W, H))
    tbr = title_rect(Sheet(W, H))
    wf, hf = views["front"].size
    _, ht = views["top"].size
    wr, _ = views["right"].size
    for s in SCALES:
        if (wf + wr) * s > (fr[2] - fr[0]) - 40 or (hf + ht) * s > (fr[3] - fr[1]) - 40:
            continue
        at = _render(part, sheet_size, views, b, notes, balloon_no, s)
        ov = _check_overlaps(at.sheet, fr, tbr)
        fits = _check_fits(at.sheet, fr)
        score = len(ov) + len(fits) + len(at.problems)
        at.overlaps, at.fits = ov, fits
        if best is None or score < best_score:
            best, best_score = at, score
        if score == 0:
            break
    if best is None:
        best = _render(part, sheet_size, views, b, notes, balloon_no, SCALES[-1])
        best.overlaps = _check_overlaps(best.sheet, fr, tbr)
        best.fits = _check_fits(best.sheet, fr)

    sheet = best.sheet
    lay = best.layout
    base = os.path.join(out_dir, f"{part.part_number}_{part.revision}")
    svg, pdf, dxf = base + ".svg", base + ".pdf", base + ".dxf"
    write_svg(sheet, svg)
    write_pdf(sheet, pdf, title=f"{part.part_number} rev {part.revision}")
    write_dxf(sheet, dxf)

    # dimensions list
    dims: list[DrawingDimension] = []
    placed_ids = set()
    for a in b.anns + note_anns:
        pl = lay.placed.get(a.id)
        if pl is None:
            continue
        text = a.text()
        vname = a.view or "notes"
        ids = a.char_ids
        if ids:
            for cid in ids:
                dims.append(DrawingDimension(characteristic_id=cid, view=vname, text=text, balloon=balloon_no[cid]))
                placed_ids.add(cid)
        else:
            dims.append(DrawingDimension(characteristic_id=None, view=vname, text=text, balloon=None))

    missing = [c.id for c in plan.characteristics if c.id not in placed_ids]
    if missing:
        reasons.append("characteristics not on the drawing: " + ", ".join(missing))
    all_dim = not missing and not any("matches no dimension" in r for r in reasons)

    # round trip: the DXF must reopen and carry every dimension text and balloon number
    out_ok = True
    try:
        dx = read_dxf_texts(dxf)
        dxf_texts = {t[1] for t in dx}
        balloons = {t[1] for t in dx if t[3] == "balloon"}
        for a in b.anns + note_anns:
            pl = lay.placed.get(a.id)
            if pl is None:
                continue
            for t in pl.texts:
                if t.s not in dxf_texts:
                    out_ok = False
                    reasons.append(f"DXF is missing text '{t.s}'")
        for d in dims:
            if d.balloon is not None and str(d.balloon) not in balloons:
                out_ok = False
                reasons.append(f"DXF is missing balloon {d.balloon}")
        with open(pdf, "rb") as fh:
            data = fh.read()
        import re

        if not data.startswith(b"%PDF") or len(re.findall(rb"/Type\s*/Page\b", data)) != 1:
            out_ok = False
            reasons.append("PDF is not a single-page document")
    except Exception as e:  # pragma: no cover - reported, never silent
        out_ok = False
        reasons.append(f"output re-read failed: {e}")

    no_overlaps = not best.overlaps and not any("overlap" in p or "no clear space" in p for p in best.problems)
    fits_sheet = not best.fits and not any("fit" in p or "no room" in p for p in best.problems)
    reasons += best.overlaps[:20] + best.fits[:20] + best.problems
    checks = {
        "all_characteristics_dimensioned": all_dim,
        "no_overlaps": no_overlaps,
        "fits_sheet": fits_sheet,
        "views_present": views_ok,
        "outputs_valid": out_ok,
        "geometry_matches_features": not b.reasons,
    }
    ready = all(checks.values()) and not reasons
    n_bad = sum(1 for v in checks.values() if not v)
    score = 1.0 if ready else max(0.0, 0.9 - 0.15 * n_bad - 0.02 * len(reasons))
    # de-duplicate reasons, keep order
    seen = set()
    reasons = [r for r in reasons if not (r in seen or seen.add(r))]
    return Drawing(part_number=part.part_number, revision=part.revision, sheet=sheet_size,
                   views=["front", "top", "right", "iso"] if views_ok else
                   [n for n in ("front", "top", "right", "iso") if views[n].visible],
                   dimensions=dims, svg_path=svg, pdf_path=pdf, dxf_path=dxf, checks=checks,
                   confidence=Confidence(score=round(score, 3), ready=ready, reasons=reasons,
                                         estimates={"scale": best.scale, "iso_scale": best.iso_scale}))
