"""Tiny hand-drawn SVG sheets for the drawing linter tests.

Line styles follow the generator's sheet styles (ISO 128 weights):
visible 0.5, hidden 0.3 dashed 3/1.5, center 0.25 long-dash dot, thin 0.25,
medium 0.35, border 0.7. Coordinates are sheet mm, y down.
"""

from __future__ import annotations

import math

STYLE = {
    "visible": 'stroke-width="0.5"',
    "hidden": 'stroke-width="0.3" stroke-dasharray="3.0,1.5"',
    "center": 'stroke-width="0.25" stroke-dasharray="10.0,1.5,2.0,1.5"',
    "cutting": 'stroke-width="0.5" stroke-dasharray="10.0,1.5,2.0,1.5"',
    "thin": 'stroke-width="0.25"',
    "medium": 'stroke-width="0.35"',
    "border": 'stroke-width="0.7"',
}


class Sheet:
    def __init__(self, w: float = 420.0, h: float = 297.0, frame: bool = True, title: bool = True,
                 notes: bool = True, pn: str = "OT-9001", rev: str = "A", scale: str = "1:1",
                 material: str = "6061-T6 ALUMINIUM"):
        self.w, self.h = w, h
        self.geo: list[str] = []
        self.txt: list[str] = []
        self.balloons: list[str] = []
        if frame:
            self.rect(10, 10, w - 10, h - 10, "border")
        if title:
            x0, y0, x1, y1 = 220, 227, w - 10, h - 10
            self.line(x0, y0, x1, y0, "medium")
            self.line(x0, y0, x0, y1, "medium")
            for y in (240, 255, 270):
                self.line(x0, y, x1, y, "medium")
            lab = [("TITLE", 222, 230), ("PART NUMBER", 222, 243), ("REV", 380, 243), ("MATERIAL", 222, 258),
                   ("FINISH", 320, 258), ("SCALE", 222, 273), ("SIZE", 270, 273), ("SHEET", 320, 273),
                   ("DATE", 360, 273), ("DRAWN", 222, 282), ("CHECKED", 290, 282), ("APPROVED", 350, 282)]
            for s, x, y in lab:
                self.text(x, y, s, 2.0)
            for s, x, y in [("TEST PLATE", 222, 237), (pn, 222, 251), (rev, 382, 251), (material, 222, 266),
                            ("CLEAR ANODIZE", 322, 266), (scale, 222, 278), ("A3", 270, 278), ("1 OF 1", 320, 278),
                            ("2026-11-27", 360, 278)]:
                self.text(x, y, s, 3.5)
        if notes:
            self.text(20, 235, "NOTES:", 3.5, bold=True)
            self.text(20, 241, "1. DIMENSIONS ARE IN MILLIMETERS. INTERPRET PER ASME Y14.5-2018.", 3.5)
            self.text(20, 247, "2. UNLESS OTHERWISE SPECIFIED, TOLERANCES: LINEAR ±0.1, ANGLES ±0.5°.", 3.5)
            self.text(20, 253, "3. BREAK SHARP EDGES 0.2 MAX.", 3.5)

    # ---- primitives
    def line(self, x1, y1, x2, y2, cls="visible"):
        self.geo.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" {STYLE[cls]}/>')
        return self

    def rect(self, x0, y0, x1, y1, cls="visible"):
        for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
            self.line(*a, *b, cls)
        return self

    def circle(self, cx, cy, r, cls="visible"):
        self.geo.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" {STYLE[cls]}/>')
        return self

    def path(self, d, cls="visible"):
        self.geo.append(f'<path d="{d}" {STYLE[cls]}/>')
        return self

    def arrow(self, tip, direction, length=3.0, width=1.0):
        dx, dy = direction
        n = math.hypot(dx, dy)
        dx, dy = dx / n, dy / n
        bx, by = tip[0] - dx * length, tip[1] - dy * length
        px, py = -dy * width / 2, dx * width / 2
        pts = f"{tip[0]},{tip[1]} {bx + px},{by + py} {bx - px},{by - py}"
        self.geo.append(f'<polygon points="{pts}" stroke-width="0.25" fill="#111111"/>')
        return self

    def text(self, x, y, s, size=3.5, rot=0, bold=False):
        tr = f' transform="rotate(-90 {x} {y})"' if rot == 90 else ""
        b = ' font-weight="bold"' if bold else ""
        self.txt.append(f'<text x="{x}" y="{y}" font-size="{size}"{b}{tr}>{s}</text>')
        return self

    def depth_glyph(self, x, y, size=3.5):
        """The generator's vector depth symbol (three strokes) at baseline x, y."""
        h, w, m = 0.72 * size, 0.8 * size, 0.08 * size
        c = w / 2
        strokes = [[(x + m, y - h), (x + w - m, y - h)], [(x + c, y - h), (x + c, y)],
                   [(x + c - 0.22 * size, y - 0.3 * size), (x + c, y), (x + c + 0.22 * size, y - 0.3 * size)]]
        for st in strokes:
            pts = " ".join(f"{a},{b}" for a, b in st)
            self.txt.append(f'<polyline points="{pts}" fill="none" stroke="#111" stroke-width="{0.09 * size}"/>')
        return self

    def balloon(self, label, ids, cx, cy, r=3.6):
        if "-" in str(label):
            w = 2 * r + 4
            pts = f"{cx - w / 2},{cy - r} {cx + w / 2},{cy - r} {cx + w / 2},{cy + r} {cx - w / 2},{cy + r}"
            shape = f'<polygon points="{pts}" fill="#ffffff" stroke-width="0.35"/>'
        else:
            shape = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#ffffff" stroke-width="0.35"/>'
        idstr = " ".join(ids)
        self.balloons.append(f'<g class="balloon" data-balloon="{label}" data-characteristic-id="{idstr}">{shape}'
                             f'<text x="{cx - 1.5}" y="{cy + 1}" font-size="3.5">{label}</text></g>')
        return self

    # ---- composite: a dimensioned plate that passes on its own
    def plate(self, x0=40, y0=40, x1=300, y1=200):
        self.rect(x0, y0, x1, y1)
        # horizontal size under the view
        yd = y1 + 10
        self.line(x0, y1 + 1, x0, yd + 2, "thin").line(x1, y1 + 1, x1, yd + 2, "thin")
        xm = (x0 + x1) / 2
        self.line(x0, yd, xm - 10, yd, "thin").line(xm + 10, yd, x1, yd, "thin")
        self.arrow((x0, yd), (-1, 0)).arrow((x1, yd), (1, 0))
        self.text(xm - 6, yd + 1.2, f"{x1 - x0:g}")
        # vertical size left of the view
        xd = x0 - 10
        self.line(x0 - 1, y0, xd - 2, y0, "thin").line(x0 - 1, y1, xd - 2, y1, "thin")
        ym = (y0 + y1) / 2
        self.line(xd, y0, xd, ym - 10, "thin").line(xd, ym + 10, xd, y1, "thin")
        self.arrow((xd, y0), (0, -1)).arrow((xd, y1), (0, 1))
        self.text(xd - 6.5, ym + 1.2, f"{y1 - y0:g}")
        return self

    def svg(self) -> str:
        return "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}mm" height="{self.h}mm" '
            f'viewBox="0 0 {self.w} {self.h}">',
            f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="#ffffff"/>',
            '<g fill="none" stroke="#111111">', *self.geo, "</g>",
            *self.balloons,
            '<g fill="#111111" stroke="none" font-family="Helvetica, Arial, sans-serif">', *self.txt, "</g>",
            "</svg>"])
