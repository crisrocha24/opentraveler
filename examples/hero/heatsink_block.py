"""Machined finned heatsink (6063-T5 or 6061-T6).

14 fins 2.0 thick on a 6.0 pitch, 32 tall, fin roots R2 from a 4 mm ball-nose
end mill, a 0.5 deep die-pad pocket, four mounting lugs with 3.4 holes and four M3 device holes (tap drill 2.5 x 6) on
the flat underside (flatness 0.05 under the device).
"""

from __future__ import annotations

import sys

from build123d import (Align, Box, BuildPart, BuildSketch, Circle, Hole, Location, Locations, Mode,
                       Plane, Pos, Rectangle, RectangleRounded, add, chamfer, extrude)

from _common import near, save, try_op

NAME = "heatsink_block"
VIEW = (1.25, -1.0, 1.3)

BASE = 8.0
FIN_H = 32.0
FIN_T, GAP = 2.0, 4.0
NFIN = 14
WID = NFIN * FIN_T + (NFIN - 1) * GAP   # 80
LEN = 80.0
LUG, LUG_R, LUG_Y, LUG_T = 6.0, 6.0, 28.0, 6.0


def build():
    with BuildPart() as p:
        Box(LEN, WID, BASE + FIN_H, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # four mounting lugs with full-radius ends
        with BuildSketch():
            for sx in (1, -1):
                for sy in (1, -1):
                    with Locations((sx * (LEN / 2 + LUG / 2), sy * LUG_Y)):
                        Rectangle(LUG, 2 * LUG_R)
                    with Locations((sx * (LEN / 2 + LUG), sy * LUG_Y)):
                        Circle(LUG_R)
        extrude(amount=LUG_T)
    part = p.part
    part = try_op(lambda s: chamfer([e for e in s.edges() if near(e.center().Z, BASE + FIN_H)
                                     and (near(abs(e.center().Y), WID / 2))], 0.5),
                  part, "top chamfer")

    with BuildPart() as p:
        add(part)
        # fin gaps: 4 wide with full-radius root, milled along X
        yz = Plane(origin=(-LEN / 2, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
        with BuildSketch(yz):
            for i in range(NFIN - 1):
                y = -WID / 2 + FIN_T + GAP / 2 + i * (FIN_T + GAP)
                with Locations((y, BASE + GAP / 2)):
                    Circle(GAP / 2)
                with Locations((y, BASE + GAP / 2 + (FIN_H + 2) / 2)):
                    Rectangle(GAP, FIN_H + 2)
        extrude(amount=LEN, mode=Mode.SUBTRACT)
        # ear holes
        with Locations(*[Pos(sx * (LEN / 2 + LUG), sy * LUG_Y, LUG_T) for sx in (1, -1) for sy in (1, -1)]):
            Hole(1.7, depth=LUG_T)
        # die-pad pocket and device holes on the underside
        with BuildSketch(Pos(0, 0, 0)):
            RectangleRounded(42, 30, 3)
        extrude(amount=0.5, mode=Mode.SUBTRACT)
        up = (180, 0, 0)
        with Locations(*[Location((sx * 27, sy * 20, 0), up) for sx in (1, -1) for sy in (1, -1)]):
            Hole(1.25, depth=6)
    return p.part


if __name__ == "__main__":
    print(save(build(), NAME, sys.argv[1] if len(sys.argv) > 1 else "out"))
