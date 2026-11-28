"""draft_drawing: STEP + geometry + inspection plan -> a ballooned, self-checked sheet."""

from __future__ import annotations

import datetime as _dt
import os
from fractions import Fraction

from mfgr.model import Confidence, Drawing, DrawingDimension, InspectionPlan, PartGeometry, PartInput

from .annotate import Ann, Builder, Val, bind, choose_orientation, is_note_characteristic
from .export import read_dxf_texts, write_dxf, write_pdf, write_svg
from .fmt import general_block_lines
from .layout import BALLOON_R, Layout, notes_height
from .sheet import Sheet, Text, prim_bbox, rect_inflate, rects_overlap, seg_hits_rect, segments, text_width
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
            balloon_no: dict[str, int], scale: float, names: list[str]) -> Attempt:
    W, H = SHEETS[sheet_size]
    at = Attempt(scale)
    frame = frame_rect(Sheet(W, H))
    tb = title_rect(Sheet(W, H))
    has_top = "top" in names
    s = scale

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
            out[side] = max(e, e2) + (2.0 if max(e, e2) else 0.0)
        return out

    zero = {"left": 0.0, "right": 0.0, "top": 0.0, "bottom": 0.0}
    bf, br = bands_for("front"), bands_for("right")
    bt = bands_for("top") if has_top else zero
    f, r, iso = views["front"], views["right"], views["iso"]
    t = views["top"]
    wf, hf = f.size
    ht = t.size[1] if has_top else 0.0
    wr = r.size[0]

    def envelopes(xf, yf):
        xr = xf + wf * s + bf["right"] + br["left"] + VIEW_GAP
        yt = yf + hf * s + bf["top"] + bt["bottom"] + VIEW_GAP
        env = {
            "front": (xf - bf["left"], yf - bf["bottom"], xf + wf * s + bf["right"], yf + hf * s + bf["top"]),
            "right": (xr - br["left"], yf - br["bottom"], xr + wr * s + br["right"], yf + hf * s + br["top"]),
        }
        if has_top:
            env["top"] = (xf - bt["left"], yt - bt["bottom"], xf + wf * s + bt["right"], yt + ht * s + bt["top"])
        return xr, yt, env

    x_front = frame[0] + max(bf["left"], bt["left"]) + 4.0
    y_front = frame[1] + max(bf["bottom"], br["bottom"]) + 4.0
    x_right, y_top, env = envelopes(x_front, y_front)
    tbk = rect_inflate(tb, 3.0)
    if rects_overlap(env["right"], tbk):
        y_front = tb[3] + 5.0 + br["bottom"]
        x_right, y_top, env = envelopes(x_front, y_front)
    top_y = max(e[3] for e in env.values())
    right_x = max(e[2] for e in env.values())
    if top_y > frame[3] - 3.0:
        at.problems.append("views do not fit the sheet height")
    if right_x > frame[2] - 3.0:
        at.problems.append("views do not fit the sheet width")
    # spread into the free space: up to half the slack upward, a third to the right
    vslack = frame[3] - 3.0 - top_y
    if vslack > 0:
        dy = vslack * 0.5
        _, _, env2 = envelopes(x_front, y_front + dy)
        if not rects_overlap(env2["right"], tbk):
            y_front += dy
            env = env2
    hslack = frame[2] - 3.0 - max(e[2] for e in env.values())
    if hslack > 0:
        dx = min(hslack * 0.3, 40.0)
        _, _, env2 = envelopes(x_front + dx, y_front)
        if not rects_overlap(env2["right"], tbk):
            x_front += dx
    x_right, y_top, env = envelopes(x_front, y_front)
    f.scale, f.ox, f.oy = s, x_front, y_front
    r.scale, r.ox, r.oy = s, x_right, y_front
    if has_top:
        t.scale, t.ox, t.oy = s, x_front, y_top
    # iso: the first free region in the upper right that takes the largest scale
    regions = []
    if has_top:
        regions.append((env["top"][2] + VIEW_GAP, max(env["right"][3], tb[3]) + VIEW_GAP, frame[2] - 8, frame[3] - 8))
    regions.append((env["right"][0], max(env["right"][3], env["front"][3], tb[3]) + VIEW_GAP, frame[2] - 8,
                    frame[3] - 8))
    regions.append((env["right"][2] + VIEW_GAP, tb[3] + VIEW_GAP, frame[2] - 8, frame[3] - 8))
    iw, ih = iso.size
    iso_s, reg = None, None
    for cand in [c for c in SCALES if c <= s]:
        for rg in regions:
            if iw * cand <= rg[2] - rg[0] and ih * cand <= rg[3] - rg[1]:
                iso_s, reg = cand, rg
                break
        if iso_s:
            break
    if iso_s is None or iso_s < s / 4:
        at.problems.append("no room for the isometric view")
        iso_s, reg = (iso_s or s / 4), (reg or regions[0])
    iso.scale = iso_s
    iso.ox = (reg[0] + reg[2]) / 2 - iw * iso_s / 2
    iso.oy = (reg[1] + reg[3]) / 2 - ih * iso_s / 2 + (3.0 if iso_s != s else 0.0)
    at.iso_scale = iso_s

    # pass 2: draw
    sheet = Sheet(W, H, sheet_size)
    draw_border(sheet)
    draw_title_block(sheet, part_number=part.part_number, revision=part.revision, description=part.description,
                     material=part.material or "NOT SPECIFIED", finish=part.finish or "",
                     scale=scale_text(s), sheet_no="1 OF 1", date=_dt.date.today().isoformat(), size=sheet_size)
    lay = Layout(sheet, frame, [tb], balloon_no)
    for name in names:
        lay.draw_view(views[name])
    lay.draw_view(iso, hidden=False)
    if iso_s != s:
        ir = iso.sheet_rect()
        lay.text(Text((ir[0] + ir[2]) / 2, ir[1] - 5, f"ISOMETRIC VIEW  SCALE {scale_text(iso_s)}", 2.5,
                      anchor="middle", owner="label", kind="label"))
    for vname, cx, cy, rr in b.centermarks:
        if vname in names:
            lay.centermark(views[vname], cx, cy, rr)
    for vname, p, q in b.centerlines:
        if vname in names:
            lay.centerline(views[vname], p, q)
    for vname in names:
        v = views[vname]
        for side in ("left", "right", "top", "bottom"):
            ords = _group(b.anns, vname, "ordinate", side)
            e = lay.ordinate_side(v, side, ords) if ords else 0.0
            lin = _group(b.anns, vname, "linear", side)
            if lin:
                lay.linear_side(v, side, lin, start=(e + 6.0) if e else 10.0)
    # notes block: first free spot
    nsz = 3.0
    widths = [text_width("NOTES:", nsz, True)]
    for i, (sn, a) in enumerate(notes, 1):
        for k, sub in enumerate(sn.split("\n")):
            widths.append(text_width(f"{i}. {sub}", nsz) + (lay.ann_bw(a) + 1.0 if (a and k == 0) else 0.0))
    nw = max(widths) + 2
    nh = notes_height(sum(1 + sn.count("\n") for sn, _ in notes), nsz)
    cands = [(tb[0], tb[3] + 3.0), (frame[0] + 5, frame[1] + 5), (frame[0] + 5, frame[3] - 5 - nh),
             (tb[0] - nw - 6, frame[1] + 5), (frame[2] - nw - 5, frame[3] - 5 - nh)]
    placed = None
    for x, y in cands:
        rr = (x, y, x + nw, y + nh)
        if lay.free(rr, pad=2.0):
            placed = rr
            break
    if placed is None:  # scan the sheet, bottom-right first
        y = frame[1] + 4
        while placed is None and y + nh < frame[3] - 4:
            x = frame[2] - 4 - nw
            while x > frame[0] + 4:
                rr = (x, y, x + nw, y + nh)
                if lay.free(rr, pad=2.0):
                    placed = rr
                    break
                x -= 6
            y += 6
    if placed is None:
        placed = (cands[0][0], cands[0][1], cands[0][0] + nw, cands[0][1] + nh)
        at.problems.append("no clear space for the notes")
    lay.rects.append((placed, "keepout"))
    for a in b.anns:
        if a.kind == "callout" and a.view in names:
            lay.callout(views[a.view], a)
        elif a.kind in ("linear", "ordinate", "callout") and a.view not in names:
            at.problems.append(f"annotation for the omitted {a.view} view")
    lay.notes(placed[0] + 1.0, placed[3] - 1.0, notes, size=nsz)
    at.sheet = sheet
    at.layout = lay
    at.problems += lay.problems
    return at


def number_balloons(anns: list[Ann], plan: InspectionPlan, names: list[str]) -> dict[str, int]:
    """Balloon numbers follow the drawing (view by view, reading order) so that the
    characteristics of one callout get consecutive numbers and collapse into a
    single range balloon. Each characteristic still has its own number."""
    order = {n: i for i, n in enumerate(names)}
    plan_idx = {c.id: i for i, c in enumerate(plan.characteristics)}

    def key(a: Ann):
        vi = order.get(a.view, len(order)) if a.kind != "note" else len(order) + 1
        if a.kind == "callout":
            x, y = a.target
        else:
            x, y = a.p1
        kind_rank = {"linear": 0, "ordinate": 0, "callout": 1, "note": 2}[a.kind]
        return (vi, kind_rank, -round(y, 1), round(x, 1))

    out: dict[str, int] = {}
    n = 0
    for a in sorted(anns, key=key):
        for cid in sorted(a.char_ids, key=lambda c: plan_idx.get(c, 0)):
            if cid not in out:
                n += 1
                out[cid] = n
    for c in plan.characteristics:  # anything not placed keeps a number too
        if c.id not in out:
            n += 1
            out[c.id] = n
    return out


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
    # a turned part needs no top view: it repeats the front view
    names = ["front", "right"] if orient.family == "rotational" else ["front", "top", "right"]
    required = names + ["iso"]
    views_ok = all(len(views[n].visible) > 0 for n in required)
    if not views_ok:
        reasons.append("a required view came out empty: " + ", ".join(n for n in required if not views[n].visible))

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
                    # every link is inspected: the overall becomes a reference dimension
                    # (still ballooned, as first-article practice allows)
                    a.ref = True

    # notes: general, feature notes, then characteristics that are notes by nature
    notes: list[tuple[str, Ann | None]] = [
        ("DIMENSIONS ARE IN MILLIMETERS. INTERPRET PER ASME Y14.5-2018.", None),
        ("\n".join(general_block_lines()), None),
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

    balloon_no = number_balloons(b.anns + note_anns, plan, names)

    best: Attempt | None = None
    best_score = None
    W, H = SHEETS[sheet_size]
    fr = frame_rect(Sheet(W, H))
    tbr = title_rect(Sheet(W, H))
    wf, hf = views["front"].size
    _, ht = views["top"].size
    wr, _ = views["right"].size
    attempts = []
    for s in SCALES:
        if (wf + wr) * s > (fr[2] - fr[0]) - 40 or (hf + (ht if "top" in names else 0)) * s > (fr[3] - fr[1]) - 40:
            continue
        at = _render(part, sheet_size, views, b, notes, balloon_no, s, names)
        ov = _check_overlaps(at.sheet, fr, tbr)
        fits = _check_fits(at.sheet, fr)
        score = len(ov) + len(fits) + len(at.problems)
        at.overlaps, at.fits = ov, fits
        attempts.append({"scale": s, "problems": at.problems, "overlaps": ov[:10], "fits": fits[:10]})
        if best is None or score < best_score or (score == best_score and s > best.scale):
            best, best_score = at, score
        if score == 0:
            break
    if best is None:
        best = _render(part, sheet_size, views, b, notes, balloon_no, SCALES[-1], names)
        best.overlaps = _check_overlaps(best.sheet, fr, tbr)
        best.fits = _check_fits(best.sheet, fr)
    import json

    with open(os.path.join(out_dir, f"{part.part_number}_{part.revision}_layout.json"), "w", encoding="utf-8") as fh:
        json.dump(attempts, fh, indent=1)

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
        balloons = set()
        for t in dx:
            if t[3] == "balloon":
                lo, _, hi = t[1].partition("-")
                if lo.isdigit():
                    balloons.update(str(n) for n in range(int(lo), int(hi or lo) + 1))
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
                   views=required if views_ok else [n for n in required if views[n].visible],
                   dimensions=dims, svg_path=svg, pdf_path=pdf, dxf_path=dxf, checks=checks,
                   confidence=Confidence(score=round(score, 3), ready=ready, reasons=reasons,
                                         estimates={"scale": best.scale, "iso_scale": best.iso_scale}))
