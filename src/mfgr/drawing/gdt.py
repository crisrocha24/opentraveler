"""Geometric tolerances as feature control frames and datum feature symbols
(ASME Y14.5-2018), attached to the features they control.

An engineer tolerance such as "Flange face runout to bore" with the note "axial
runout 0.02 to datum A" becomes a frame ``| ↗ | 0.02 | A |`` leadered to the
flange face; "Datum A = 25 H7 bore" becomes a datum feature symbol under the bore's
size callout. A tolerance or datum whose feature cannot be found stays a ballooned
note, and the sheet says why (never silently).

Frames and datum boxes are text lines drawn with frame glyphs: the layout boxes
every line that contains "│" (layout.Layout.frame_text).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from mfgr.model import FeatureKind

from .annotate import DIA, Ann, Builder, Val, _vec, fit_of
from .fmt import num

SYM = {"total runout": "⌰", "runout": "↗", "flatness": "⏥", "perpendicular": "⟂", "parallel": "∥",
       "position": "⌖"}
SPACER = " "


@dataclass
class Fcf(Val):
    sym: str = ""
    tol: float = 0.0
    datums: str = ""

    def render(self) -> str:
        cells = [self.sym, num(self.tol)] + ([self.datums] if self.datums else [])
        return "│ " + " │ ".join(cells) + " │"


@dataclass
class DatumBox(Val):
    letter: str = "A"

    def render(self) -> str:
        return f"│ {self.letter} │"


def _kind(text: str) -> str | None:
    t = text.lower()
    for k in ("total runout", "runout", "flatness", "perpendicular", "parallel"):
        if k in t:
            return k
    return None


def parse(c) -> tuple[str, float, str] | None:
    """(kind, tolerance, datum reference) of a geometric-tolerance characteristic."""
    if c.feature_id is not None or abs(c.nominal) > 1e-9:
        return None
    k = _kind(c.description)
    if k is None:
        return None
    tol = c.plus + c.minus
    m = re.search(r"\(([^()]*)\)\s*$", c.description)
    inner = m.group(1) if m else c.description
    num_m = re.search(r"\d+(?:\.\d+)?", inner)
    after = inner[num_m.end():] if num_m else ""
    refs = re.findall(r"\b([A-Z](?:-[A-Z])*)\b", after)
    return k, tol, (refs[0] if refs else "")


def _target_words(c) -> str:
    d = c.description
    return d[:d.index("(")].lower() if "(" in d else d.lower()


class Gdt:
    def __init__(self, b: Builder, geo, chars, part_notes: list[str], all_chars=None):
        self.b, self.geo, self.chars, self.notes = b, geo, chars, part_notes
        self.all_chars = list(all_chars) if all_chars is not None else list(chars)
        self.reasons: list[str] = []
        self.placed: list = []
        self.used_notes: list[str] = []
        self.surface_anns: dict[str, Ann] = {}  # target key -> its frame callout

    # ---------- targets ----------
    def _front(self):
        return self.b.views["front"]

    def _sections(self):
        """Turned diameters as (feature, x0, x1, r) in the front view."""
        f = self._front()
        out = []
        for ft in self.geo.features:
            if ft.kind != FeatureKind.turned_diameter or ft.location is None:
                continue
            d = ft.params.get("diameter") or 0
            L = ft.params.get("length") or 0
            xc, _ = f.project(_vec(ft.location))
            out.append((ft, xc - L / 2, xc + L / 2, d / 2))
        return out

    def _axis_y(self) -> float:
        f = self._front()
        bb = f.bbox
        return (bb[1] + bb[3]) / 2

    def _journals(self) -> list:
        """Turned diameters with the tightest fit that appears on two or more of them."""
        fits: dict[str, list] = {}
        for c in self.all_chars:
            if c.feature_id is None:
                continue
            ft = next((x for x in self.geo.features if x.id == c.feature_id), None)
            if ft is None or ft.kind != FeatureKind.turned_diameter:
                continue
            fit = fit_of(c)
            if fit and "thread" not in c.description.lower():
                fits.setdefault(fit, []).append(ft)
        grp = [v for v in fits.values() if len(v) >= 2]
        if not grp:
            return []
        best = min(grp, key=lambda v: min((x.params.get("diameter") or 0) for x in v))
        return sorted(best, key=lambda x: self._front().project(_vec(x.location))[0])

    def _journal_point(self, ft):
        for s in self._sections():
            if s[0].id == ft.id:
                return ((s[1] + s[2]) / 2, self._axis_y() + s[3])
        return None

    def _flange_face_point(self):
        secs = self._sections()
        if not secs:
            return None
        fl = max(secs, key=lambda s: s[3])
        ya = self._axis_y()
        f = self._front()
        groove = next((x for x in self.geo.features if x.kind == FeatureKind.slot and x.params.get("groove")
                       and x.location is not None), None)
        xs = (fl[1], fl[2])
        if groove is not None:
            gx, _ = f.project(_vec(groove.location))
            x = min(xs, key=lambda q: abs(q - gx))
        else:
            bb = f.bbox
            x = min(xs, key=lambda q: min(abs(q - bb[0]), abs(q - bb[2])))
        # the face line itself (the cylinder ends short of it by the chamfer)
        outward = -1.0 if x == fl[1] else 1.0
        best = None
        for x1, y1, x2, y2 in f.lines_v:
            if abs(x1 - x2) > 1e-6 or max(y1, y2) <= ya + 1e-3:
                continue
            d = (x1 - x) * outward
            if not (-0.01 <= d <= 3.0) or max(y1, y2) < ya + 0.6 * fl[3]:
                continue
            lo, hi = max(min(y1, y2), ya), max(y1, y2)
            key = (round(d, 3), -(hi - lo))
            if best is None or key < best[0]:
                best = (key, x1, lo, hi)
        if best is None:
            return None
        y = (best[2] + best[3]) / 2
        if groove is not None:
            # the face between the groove and the rim (the groove is open in the section)
            go = (groove.params.get("outer_diameter") or 0) / 2
            if ya + go < best[3]:
                y = (max(best[2], ya + go) + best[3]) / 2
        return (best[1], y)

    def _face_point(self, low: bool):
        """A point on the longest visible horizontal edge at the top (or bottom) of the
        front view: the face the tolerance controls, seen edge-on."""
        f = self._front()
        bb = f.bbox
        y = bb[1] if low else bb[3]
        best = None
        for x1, y1, x2, y2 in f.lines_v:
            if abs(y1 - y) < 1e-3 and abs(y2 - y) < 1e-3:
                L = abs(x2 - x1)
                if best is None or L > best[0]:
                    best = (L, min(x1, x2), max(x1, x2))
        if best is None:
            return None
        return (best[1] + 0.25 * (best[2] - best[1]), y)

    def _size_callouts(self, pred) -> list[Ann]:
        out = []
        for a in self.b.anns:
            if a.kind != "callout":
                continue
            for v in a.values():
                if any(pred(c) for c in v.chars):
                    out.append(a)
                    break
        return out

    # ---------- placing ----------
    def _frame_callout(self, view: str, pt, lines, key: str) -> Ann:
        a = Ann(self.b.nid("G"), "callout", view, lines, target=pt, target_r=0.0, edge_snap=False)
        self.b.add(a)
        self.surface_anns[key] = a
        return a

    def apply(self) -> None:
        rot = self.b.o.family == "rotational"
        for c in self.chars:
            p = parse(c)
            if p is None:
                continue
            kind, tol, ref = p
            words = _target_words(c)
            sym = SYM[kind]
            if kind in ("perpendicular", "parallel", "position") and not ref:
                self.reasons.append(f"{c.id} '{c.description}': a {kind} tolerance needs a datum reference; "
                                    "shown as a note")
                continue
            if kind in ("runout", "total runout") and rot:
                if "journal" in words:
                    js = self._journals()
                    if not js:
                        continue
                    for k, ft in enumerate(js):
                        pt = self._journal_point(ft)
                        if pt is None:
                            continue
                        val = Fcf(0.0, unit="gdt", sym=sym, tol=tol, datums=ref)
                        if k == 0:
                            val.chars.append(c)
                        self._frame_callout("front", pt, [[val]], f"journal:{ft.id}")
                    self.placed.append(c)
                    continue
                pt = self._flange_face_point() if "face" in words else None
                if pt is None:
                    continue
                val = Fcf(0.0, unit="gdt", sym=sym, tol=tol, datums=ref, chars=[c])
                self._frame_callout("front", pt, [[val]], "face")
                self.placed.append(c)
                continue
            if kind == "flatness":
                low = any(w in words for w in ("device", "under", "bottom", "base", "pad"))
                pt = self._face_point(low)
                if pt is None:
                    continue
                val = Fcf(0.0, unit="gdt", sym=sym, tol=tol, chars=[c])
                self._frame_callout("front", pt, [[val]], "low" if low else "high")
                self.placed.append(c)
                continue
            if kind in ("perpendicular", "parallel") and "bore" in words:
                bores = self._size_callouts(lambda ch: ch.feature_id is not None and fit_of(ch) is not None
                                            and "hole dia" in ch.description)
                if not bores:
                    continue
                for k, a in enumerate(bores):
                    val = Fcf(0.0, unit="gdt", sym=sym, tol=tol, datums=ref)
                    if k == 0:
                        val.chars.append(c)
                    a.lines.append([val])
                self.placed.append(c)
                continue
        self._datums()

    def _datums(self) -> None:
        rot = self.b.o.family == "rotational"
        for note in self.notes:
            m = re.match(r"^\s*datums?\s+([A-Z](?:\s*(?:,|and)\s*[A-Z])*)\s*=\s*(.+)$", note, re.I)
            if not m:
                continue
            letters = re.findall(r"[A-Z]", m.group(1))
            what = m.group(2).lower()
            done = 0
            if "journal" in what and rot:
                js = self._journals()
                for letter, ft in zip(letters, js):  # front journal first
                    a = self.surface_anns.get(f"journal:{ft.id}")
                    if a is None:
                        pt = self._journal_point(ft)
                        if pt is None:
                            continue
                        a = Ann(self.b.nid("G"), "callout", "front", [], target=pt, target_r=0.0)
                        a.notes.append("datum-tip")
                        self.b.add(a)
                    else:
                        a.lines.append([SPACER])
                    a.lines.append([DatumBox(0.0, unit="gdt", letter=letter)])
                    done += 1
            elif "bore" in what:
                dm = re.search(r"(\d+(?:\.\d+)?)", what)
                dia = float(dm.group(1)) if dm else None
                cs = self._size_callouts(lambda ch: ch.feature_id is not None and "hole dia" in ch.description
                                         and (dia is None or abs(ch.nominal - dia) < 0.01))
                if cs and letters:
                    cs[0].lines += [[SPACER], [DatumBox(0.0, unit="gdt", letter=letters[0])]]
                    done = 1
            elif "face" in what and letters:
                low = any(w in what for w in ("device", "under", "bottom", "base"))
                a = self.surface_anns.get("low" if low else "high")
                if a is not None:
                    a.lines += [[SPACER], [DatumBox(0.0, unit="gdt", letter=letters[0])]]
                    done = 1
                else:
                    pt = self._face_point(low)
                    if pt is not None:
                        a = Ann(self.b.nid("G"), "callout", "front", [[DatumBox(0.0, unit="gdt",
                                                                                letter=letters[0])]],
                                target=pt, target_r=0.0)
                        a.notes.append("datum-tip")
                        self.b.add(a)
                        done = 1
            if done and done >= len(letters):
                self.used_notes.append(note)
            elif letters:
                self.reasons.append(f"datum note '{note}': the datum feature was not found; kept as a note")


def apply_gdt(b: Builder, geo, chars, part_notes: list[str], all_chars=None):
    g = Gdt(b, geo, chars, part_notes, all_chars)
    g.apply()
    return g.placed, g.used_notes, g.reasons


__all__ = ["Fcf", "DatumBox", "apply_gdt", "parse", "DIA"]
