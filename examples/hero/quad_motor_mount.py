"""Quadcopter motor mount with integrated arm clamp (7075-T6).

Motor seat for a 2306-class motor (M3 on 16 and 19 mm patterns, 8 mm shaft
relief, wire exit slot) on a 4 mm plate. Below it a round split clamp for a
16 mm carbon arm tube: 16.00 H8 bore, 1.6 clamp slot, two M3 cap screws across
the slot with counterbores, R2 fillets where the clamp barrel meets the plate.
"""

from __future__ import annotations

import math
import sys

from build123d import (Axis, BuildPart, BuildSketch, Circle, CounterBoreHole, Hole, Location,
                       Locations, Mode, Plane, Pos, Rectangle, SlotCenterToCenter, add, chamfer,
                       extrude, fillet)

from _common import gtype, near, save, try_op

NAME = "quad_motor_mount"
VIEW = (0.85, 1.25, 1.2)

SEAT = (24.0, 0.0)     # motor axis
R_SEAT = 16.0
PLATE_T = 4.0
TUBE_R = 8.0           # 16 mm tube
BARREL_R = 12.0
TUBE_Z = -13.0         # barrel top 1 mm inside the plate
X0, X1 = -28.0, 6.0    # clamp barrel extent along the tube
EAR_W, EAR_B = 12.0, -32.0
SCREW_Z = -27.0


def build():
    yz = Plane(origin=(X0, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    with BuildPart() as p:
        # clamp barrel and screw ears, extruded along the tube axis (X)
        with BuildSketch(yz):
            with Locations((0, TUBE_Z)):
                Circle(BARREL_R)
            with Locations((0, (TUBE_Z + EAR_B) / 2)):
                Rectangle(EAR_W, TUBE_Z - EAR_B)
        extrude(amount=X1 - X0)
        # motor plate, top face at z=0
        with BuildSketch(Pos(0, 0, -PLATE_T)):
            with Locations(((X0 + SEAT[0]) / 2, 0)):
                Rectangle(SEAT[0] - X0, 2 * BARREL_R)
            with Locations(SEAT):
                Circle(R_SEAT)
        extrude(amount=PLATE_T)
    part = p.part

    def barrel_blend(s):  # barrel into the plate underside
        edges = [e for e in s.edges() if near(e.center().Z, -PLATE_T, 0.01) and gtype(e) == "LINE"
                 and near(e.center().X, (X0 + X1) / 2, 0.5) and abs(e.center().Y) < BARREL_R - 0.5]
        if not edges:
            return None
        for r in (2.0, 1.5, 1.0):
            try:
                return fillet(edges, r)
            except Exception:  # noqa: BLE001
                continue
        return None
    part = try_op(barrel_blend, part, "barrel blend")

    def plate_corners(s):  # concave corners of the plate outline, R3
        xc = SEAT[0] - math.sqrt(R_SEAT ** 2 - BARREL_R ** 2)
        edges = [e for e in s.edges() if gtype(e) == "LINE" and near(abs(e.center().Y), BARREL_R, 0.05)
                 and near(e.center().X, xc, 0.3)]
        return fillet(edges, 3.0) if edges else None
    part = try_op(plate_corners, part, "plate corner fillets")

    def ear_blend(s):  # ears into the barrel
        edges = [e for e in s.edges() if gtype(e) == "LINE" and near(abs(e.center().Y), EAR_W / 2, 0.05)
                 and TUBE_Z - BARREL_R < e.center().Z < TUBE_Z - 1 and near(e.center().X, (X0 + X1) / 2, 0.5)]
        return fillet(edges, 1.5) if edges else None
    part = try_op(ear_blend, part, "ear blend")

    part = try_op(lambda s: chamfer([e for e in s.edges() if near(e.center().Z, 0.0, 0.01)], 0.5),
                  part, "top chamfer")

    with BuildPart() as p:
        add(part)
        # arm tube bore 16 H8 through the barrel
        with Locations(Location((X0, 0, TUBE_Z), (0, -90, 0))):
            Hole(TUBE_R, depth=X1 - X0)
        # clamp slot, 1.6 wide, from the bore through the ears
        with BuildSketch(yz):
            with Locations((0, (TUBE_Z + EAR_B) / 2 - 1)):
                Rectangle(1.6, TUBE_Z - EAR_B + 2)
        extrude(amount=X1 - X0, mode=Mode.SUBTRACT)
        # two M3 cap screws across the slot, counterbored on +Y
        for x in (X0 + 8.0, X1 - 8.0):
            with Locations(Location((x, EAR_W / 2, SCREW_Z), (-90, 0, 0))):
                CounterBoreHole(1.7, 3.0, 2.5)
        # motor holes: M3 clearance on 16 and 19 mm patterns, 8 mm shaft relief
        pts = []
        for r, start in ((8.0, 45.0), (9.5, 135.0)):
            for k in range(2):
                a = math.radians(start + 180 * k)
                pts.append(Pos(SEAT[0] + r * math.cos(a), SEAT[1] + r * math.sin(a), 0))
        with Locations(*pts):
            Hole(1.6, depth=PLATE_T)
        with Locations(Pos(SEAT[0], SEAT[1], 0)):
            Hole(4.0, depth=PLATE_T)
        # wire exit slot
        with BuildSketch(Pos(0, 0, 0)):
            with Locations((12.5, 0)):
                SlotCenterToCenter(5, 3.5)
        extrude(amount=-PLATE_T, mode=Mode.SUBTRACT)
    return p.part


if __name__ == "__main__":
    print(save(build(), NAME, sys.argv[1] if len(sys.argv) > 1 else "out"))
