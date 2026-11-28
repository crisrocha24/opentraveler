"""Quadcopter motor mount with integrated arm clamp (7075-T6).

Motor seat for a 2306-class motor (M3 on 16 and 19 mm patterns, 8 mm shaft
relief), a split clamp for a 16 mm carbon arm tube (16.00 H8 bore, 1.5 slit),
two M3 pinch screws with counterbores, R1 blend between seat and clamp.
"""

from __future__ import annotations

import math
import sys

from build123d import (Align, BuildPart, BuildSketch, Circle, CounterBoreHole, Hole, Location,
                       Locations, Mode, Plane, Pos, Rectangle, SlotCenterToCenter, add, chamfer, extrude, fillet)

from _common import gtype, near, save, try_op

NAME = "quad_motor_mount"
VIEW = (0.9, 1.3, 0.95)

SEAT = (22.0, 0.0)     # motor axis
TUBE_Z = -11.0         # arm tube axis height
X0, X1 = -26.0, 6.0    # clamp extent along the tube


def build():
    with BuildPart() as p:
        # motor seat plate, 4 thick, top face at z=0
        with BuildSketch(Pos(0, 0, -4)):
            with Locations(((X0 + SEAT[0]) / 2, 0)):
                Rectangle(SEAT[0] - X0, 22)
            with Locations(SEAT):
                Circle(16)
        extrude(amount=4)
        # clamp body: profile in YZ, extruded along X
        yz = Plane(origin=(X0, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
        with BuildSketch(yz):
            with Locations((0, TUBE_Z)):
                Circle(11)
            with Locations((0, TUBE_Z / 2)):
                Rectangle(22, -TUBE_Z)
            with Locations((0, TUBE_Z - 8)):
                Rectangle(14, 16)
        extrude(amount=X1 - X0)
    part = p.part

    def plan_corners(s):  # concave corners of the outer profile, R3
        edges = [e for e in s.edges() if gtype(e) == "LINE" and abs(e.center().Y) > 10.9
                 and 9.8 < e.center().X < 11.0]
        return fillet(edges, 3.0) if edges else None
    part = try_op(plan_corners, part, "profile corner fillets")

    def blend(s):  # clamp front face into the seat underside
        edges = [e for e in s.edges() if near(e.center().Z, -4.0, 0.01) and near(e.center().X, X1, 0.01)]
        return fillet(edges, 2.0) if edges else None
    part = try_op(blend, part, "seat-clamp blend")

    def top_break(s):
        edges = [e for e in s.edges() if near(e.center().Z, 0.0, 0.01)]
        return chamfer(edges, 0.5)
    part = try_op(top_break, part, "top chamfer")

    with BuildPart() as p:
        add(part)
        # arm tube bore 16 H8, through
        with Locations(Location((X0, 0, TUBE_Z), (0, -90, 0))):
            Hole(8.0, depth=X1 - X0)
        # clamp slit, 1.5 wide, from the bore to the bottom
        with BuildSketch(Plane(origin=(X0, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))):
            with Locations((0, TUBE_Z - 12)):
                Rectangle(1.5, 24)
        extrude(amount=X1 - X0, mode=Mode.SUBTRACT)
        # M3 pinch screws across the slit, counterbore on +Y
        for x in (-18.0, -2.0):
            with Locations(Location((x, 7, TUBE_Z - 12), (-90, 0, 0))):
                CounterBoreHole(1.7, 3.25, 3.0)
        # motor holes: M3 clearance on 16 and 19 mm patterns, 8 mm shaft relief
        pts = []
        for r, start in ((8.0, 45.0), (9.5, 135.0)):
            for k in range(2):
                a = math.radians(start + 180 * k)
                pts.append(Pos(SEAT[0] + r * math.cos(a), r * math.sin(a), 0))
        with Locations(*pts):
            Hole(1.6)
        with Locations(Pos(SEAT[0], 0, 0)):
            Hole(4.0)
        # wire exit slot toward the arm
        with BuildSketch(Pos(0, 0, 0)):
            with Locations((12, 0)):
                SlotCenterToCenter(5, 3.5)
        extrude(amount=-4, mode=Mode.SUBTRACT)
    return p.part


if __name__ == "__main__":
    print(save(build(), NAME, sys.argv[1] if len(sys.argv) > 1 else "out"))
