"""Quadcopter motor mount with arm-tube clamp ring (7075-T6).

A 4 mm round motor plate for a 2306-class motor (M3 on 16 and 19 mm patterns,
8 mm shaft clearance) sits at the end of a 16 mm carbon arm tube. A short neck
blends into a clamp ring wrapped round the tube (16.00 H8 bore, 3 mm wall). The
ring is split by a 1.6 slot underneath; two ears either side of the slot carry
two counterbored M3 screws across it. Tube axis (X) is perpendicular to the
motor axis (Z).
"""

from __future__ import annotations

import math
import sys

from build123d import (BuildPart, BuildSketch, Circle, CounterBoreHole, Hole, Location, Locations,
                       Mode, Plane, Polygon, Pos, Rectangle, add, chamfer, extrude, fillet)

from _common import near, prism, save, tangent_hull, try_op

NAME = "quad_motor_mount"
VIEW = (-1.0, 1.25, 1.1)

SEAT = (22.0, 0.0)      # motor axis (Z)
R_PLATE, PLATE_T = 16.0, 4.0
TUBE_R, WALL = 8.0, 3.0
RING_R = TUBE_R + WALL  # 11
TUBE_Z = -12.0          # ring top 1 mm below the plate top
X0, X1 = -24.0, 2.0     # ring extent along the tube
NECK_C = (5.0, 0.0)     # centre of the neck tongue
WEB_T = 8.0
EAR_W, EAR_B = 12.4, -28.0
SCREW_Z = -24.5


def _fillet_any(edges, radii):
    for r in radii:
        try:
            return fillet(edges, r)
        except Exception:  # noqa: BLE001
            continue
    return None


def build():
    yz = Plane(origin=(X0, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    with BuildPart() as p:
        # clamp ring with the two ears below it
        with BuildSketch(yz):
            with Locations((0, TUBE_Z)):
                Circle(RING_R)
            with Locations((0, (TUBE_Z + EAR_B) / 2)):
                Rectangle(EAR_W, TUBE_Z - EAR_B)
        extrude(amount=X1 - X0)
        # round motor plate with a tapered neck whose rounded tongue rests on the ring end
        with BuildSketch(Pos(0, 0, -PLATE_T)):
            with Locations(SEAT):
                Circle(R_PLATE)
            with Locations(NECK_C):
                Circle(RING_R)
            Polygon(*tangent_hull(NECK_C, RING_R, SEAT, R_PLATE), align=None)
        extrude(amount=PLATE_T)
        # gusset web under the neck, from the plate down to the ring end
        prof = [(-2.0, -2.0), (13.0, -2.0), (2.0, -19.0), (-2.0, -19.0)]
        add(prism([(x, -WEB_T / 2, z) for x, z in prof], (0, WEB_T, 0)))
    part = p.part

    def neck_blend(s):
        edges = [e for e in s.edges()
                 if near(abs(e.center().Y), WEB_T / 2, 0.05) and -2.5 < e.center().X < 14
                 and e.center().Z < -PLATE_T + 0.1]
        return _fillet_any(edges, (2.0, 1.5, 1.0)) if edges else None
    part = try_op(neck_blend, part, "neck blend")

    def ear_blend(s):
        edges = [e for e in s.edges() if near(abs(e.center().Y), EAR_W / 2, 0.05)
                 and TUBE_Z - RING_R < e.center().Z < TUBE_Z - 2 and near(e.center().X, (X0 + X1) / 2, 0.5)]
        return _fillet_any(edges, (1.5, 1.0)) if edges else None
    part = try_op(ear_blend, part, "ear blend")

    part = try_op(lambda s: chamfer([e for e in s.edges() if near(e.center().Z, 0.0, 0.01)
                                     and e.center().X > 5], 0.5), part, "plate chamfer")

    with BuildPart() as p:
        add(part)
        # 16 H8 tube bore through the ring
        with Locations(Location((X0, 0, TUBE_Z), (0, -90, 0))):
            Hole(TUBE_R, depth=X1 - X0)
        # clamp slot through the bottom of the ring and between the ears
        with BuildSketch(yz):
            with Locations((0, (TUBE_Z + EAR_B) / 2 - 1)):
                Rectangle(1.6, TUBE_Z - EAR_B + 2)
        extrude(amount=X1 - X0, mode=Mode.SUBTRACT)
        # two M3 cap screws across the slot, counterbored on +Y
        for x in (X0 + 6.5, X1 - 6.5):
            with Locations(Location((x, EAR_W / 2, SCREW_Z), (-90, 0, 0))):
                CounterBoreHole(1.7, 3.0, 2.5)
        # motor pattern: M3 clearance on 16 and 19 mm, 8 mm shaft clearance
        pts = []
        for r, start in ((8.0, 45.0), (9.5, 135.0)):
            for k in range(2):
                a = math.radians(start + 180 * k)
                pts.append(Pos(SEAT[0] + r * math.cos(a), SEAT[1] + r * math.sin(a), 0))
        with Locations(*pts):
            Hole(1.6, depth=PLATE_T)
        with Locations(Pos(SEAT[0], SEAT[1], 0)):
            Hole(4.0, depth=PLATE_T)
    return p.part


if __name__ == "__main__":
    print(save(build(), NAME, sys.argv[1] if len(sys.argv) > 1 else "out"))
