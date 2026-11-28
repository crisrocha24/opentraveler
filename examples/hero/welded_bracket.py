"""Welded clevis bracket (S355 / A572-50 plate), three plate types.

10 mm base with two 11 x 20 slots and two 11 holes for M10, 10 mm upright with a
40 radius head and a 20 H8 pin bore (machined after welding), two 8 mm gussets
with 8 mm copes for weld access. Fillet welds a6 / a5 shown as beads.
"""

from __future__ import annotations

import sys

from build123d import (Align, Axis, Box, BuildPart, BuildSketch, Circle, Cylinder, Location, Locations, Mode,
                       Plane, Pos, SlotCenterToCenter, add, extrude)

from _common import prism, save

NAME = "welded_bracket"
VIEW = (1.15, -1.0, 0.85)

TB, TU, TG = 10.0, 10.0, 8.0
X_UP = -60.0            # back face of the upright
XF = X_UP + TU          # front face of the upright
GUSSETS = (26.0, -34.0)  # y of the -Y face of each gusset


def _gusset(y0):
    pts = [(XF + 8, TB), (30, TB), (30, TB + 6), (XF, TB + 66), (XF, TB + 8)]
    return prism([(x, y0, z) for x, z in pts], (0, TG, 0))


def build():
    with BuildPart() as p:
        with Locations(Pos(10, 0, 0)):
            Box(140, 80, TB, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations(Pos(X_UP + TU / 2, 0, TB)):
            Box(TU, 80, 80, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations(Location((X_UP + TU / 2, 0, TB + 80), (0, 90, 0))):
            Cylinder(40, TU)
        for y0 in GUSSETS:
            add(_gusset(y0))
        # fillet weld beads
        add(prism([(XF, -40, TB), (XF + 6, -40, TB), (XF, -40, TB + 6)], (0, 80, 0)))  # upright to base
        for y0 in GUSSETS:
            for side, s in ((y0, -1), (y0 + TG, 1)):
                add(prism([(XF + 8, side, TB), (XF + 8, side + s * 5, TB), (XF + 8, side, TB + 5)],
                          (30 - XF - 8, 0, 0)))                                        # gusset to base
                add(prism([(XF, side, TB + 8), (XF + 5, side, TB + 8), (XF, side + s * 5, TB + 8)],
                          (0, 0, 58)))                                                 # gusset to upright
    part = p.part

    with BuildPart() as p:
        add(part)
        # 20 H8 pin bore through the upright head
        with Locations(Location((X_UP + TU / 2, 0, TB + 80), (0, 90, 0))):
            Cylinder(10, TU + 2, mode=Mode.SUBTRACT)
        # base fixing: two slots at the front, two holes at the back
        with BuildSketch(Pos(0, 0, TB)):
            with Locations((58, 22), (58, -22)):
                SlotCenterToCenter(9, 11)
            with Locations((-25, 13), (-25, -13)):
                Circle(5.5)
        extrude(amount=-TB, mode=Mode.SUBTRACT)
    return p.part


if __name__ == "__main__":
    print(save(build(), NAME, sys.argv[1] if len(sys.argv) > 1 else "out"))
