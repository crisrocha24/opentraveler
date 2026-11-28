"""Surface texture symbols (ASME Y14.36 / ISO 1302) on the surfaces they control.

A part note or finish such as "Journals ground Ra 0.4; elsewhere Ra 1.6" becomes a
symbol leadered to each journal, and the remainder ("elsewhere Ra 1.6") the general
symbol in the title block's finish field. A requirement whose surface cannot be found
stays a note, and the sheet says why.
"""

from __future__ import annotations

import re

from .annotate import Ann, Builder
from .gdt import Gdt

SURF = "√"  # drawn as the surface texture symbol (sheet.symbol_strokes "surface")
RA = re.compile(r"\bRa\s*(\d+(?:\.\d+)?)", re.I)


def _sym(ra: str) -> list:
    return [SURF, f" Ra {ra}"]


class Surface:
    def __init__(self, b: Builder, geo, chars, notes: list[str], finish: str):
        self.b, self.geo, self.notes, self.finish = b, geo, notes, finish or ""
        self.g = Gdt(b, geo, chars, notes, chars)
        self.used: list[str] = []
        self.reasons: list[str] = []
        self.general: str | None = None

    def _leader(self, pt, ra: str, view: str = "front") -> None:
        self.b.add(Ann(self.b.nid("S"), "callout", view, [_sym(ra)], target=pt, target_r=0.0, edge_snap=False))

    def _place(self, what: str, ra: str) -> bool:
        w = what.lower()
        rot = self.b.o.family == "rotational"
        if "journal" in w and rot:
            js = self.g._journals()
            done = False
            for ft in js:
                for s in self.g._sections():
                    if s[0].id == ft.id:
                        # a quarter along the journal, clear of its size and frame leaders
                        self._leader((s[1] + 0.25 * (s[2] - s[1]), self.g._axis_y() + s[3]), ra)
                        done = True
            return done
        if "groove" in w and getattr(self.b, "groove_geom", None) is not None:
            fx, fl, yi, yo = self.b.groove_geom
            self._leader((fl, (yi + yo) / 2), ra, view="detail")
            return True
        if "groove" in w:
            for a in self.b.anns:
                if a.kind == "callout" and any("GROOVE" in str(p) for ln in a.lines for p in ln):
                    a.lines.append(_sym(ra))
                    return True
            return False
        if any(k in w for k in ("device face", "pad", "underside", "bottom face", "base face", "mounting face")):
            pt = self.g._face_point(True, rank=1)  # the other stretch of the face: clear of the flatness leader
            if pt is None:
                return False
            self._leader(pt, ra)
            return True
        return False

    def apply(self) -> str:
        for n in self.notes:
            m = RA.search(n)
            if not m:
                continue
            if self._place(n, m.group(1)):
                self.used.append(n)
            else:
                self.reasons.append(f"surface texture in note '{n}': the surface was not found; kept as a note")
        fin = self.finish
        parts = [p.strip() for p in re.split(r"[;,]", fin) if p.strip()]
        keep = []
        for p in parts:
            m = RA.search(p)
            if not m:
                keep.append(p)
                continue
            pl = p.lower()
            if any(k in pl for k in ("elsewhere", "general", "all over", "unless", "remaining", "other")):
                self.general = m.group(1)
                continue
            if self._place(p, m.group(1)):
                rest = RA.sub("", p).strip()
                if rest:
                    keep.append(rest)
            else:
                keep.append(p)
                self.reasons.append(f"surface texture '{p}': the surface was not found; left in the title block")
        out = "; ".join(keep)
        if self.general:
            g = f"{SURF} Ra {self.general} ({SURF}) UOS"
            out = f"{g}; {out}" if out else g
        return out


def apply_surface(b: Builder, geo, chars, notes: list[str], finish: str):
    s = Surface(b, geo, chars, notes, finish)
    fin = s.apply()
    return s.used, fin, s.reasons, s.general
