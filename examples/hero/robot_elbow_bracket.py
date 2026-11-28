"""6-DOF robot arm elbow link bracket (6061-T6).

Bearing boss with a 6204 seat (47 H7 x 15 deep, 38 shoulder bore), a motor/reducer
pilot boss with a counterbored M5 bolt circle, two lightening pockets with R6
corners (10 mm end mill), raised hubs blended into the web with R2 fillets.
"""

from __future__ import annotations

import sys

from build123d import (Axis, BuildPart, add, BuildSketch, Circle, CounterBoreHole, Hole, Locations,
                       Mode, Polygon, PolarLocations, Pos, RectangleRounded, chamfer, extrude, fillet)

from _common import gtype, near, save, tangent_hull, try_op

NAME = "robot_elbow_bracket"
VIEW = (1.0, -1.3, 1.05)

A, RA = (0.0, 0.0), 36.0      # bearing boss
B, RB = (150.0, 0.0), 32.0    # pilot boss
HUB_RA, HUB_RB = 33.0, 29.0   # raised hubs, inset 3 from the boss edge
WEB_T = 16.0
HUB_T = 28.0


def build():
    with BuildPart() as p:
        with BuildSketch():
            Circle(RA)
            with Locations(B):
                Circle(RB)
            Polygon(*tangent_hull(A, RA, B, RB), align=None)
        extrude(amount=WEB_T)
        with BuildSketch():
            Circle(HUB_RA)
            with Locations(B):
                Circle(HUB_RB)
        extrude(amount=HUB_T)
    part = p.part

    # blend hubs into the web (concave edges at the web top) and break outer edges
    def blend(s):  # full-circle concave edges where the hubs meet the web
        edges = [e for e in s.edges() if near(e.center().Z, WEB_T, 0.01) and gtype(e) == "CIRCLE"
                 and (near(e.radius, HUB_RA, 0.01) or near(e.radius, HUB_RB, 0.01))]
        return fillet(edges, 2.5) if edges else None
    part = try_op(blend, part, "hub blend")

    def break_bottom(s):
        edges = [e for e in s.edges() if near(e.center().Z, 0.0, 0.01)]
        return chamfer(edges, 1.0)
    part = try_op(break_bottom, part, "bottom chamfer")

    with BuildPart() as p:
        add(part)
        # lightening pockets, 10 deep, 6 mm floor
        with BuildSketch(Pos(0, 0, WEB_T)):
            with Locations((62, 0)):
                RectangleRounded(36, 44, 6)
            with Locations((103, 0)):
                RectangleRounded(30, 42, 6)
        extrude(amount=-10, mode=Mode.SUBTRACT)
        # 6204 bearing seat + shoulder bore
        with Locations(Pos(0, 0, HUB_T)):
            Hole(23.5, depth=15)
        with Locations(Pos(0, 0, HUB_T)):
            Hole(19.0)
        # M4 bearing cover holes (tap drill 3.3 x 10)
        with Locations(Pos(0, 0, HUB_T)):
            with PolarLocations(30, 4, start_angle=45):
                Hole(1.65, depth=10)
        # reducer pilot bore and counterbored M5 bolt circle
        with Locations(Pos(B[0], B[1], HUB_T)):
            Hole(15.0)
        with Locations(Pos(B[0], B[1], HUB_T)):
            with PolarLocations(22, 6, start_angle=30):
                CounterBoreHole(2.75, 4.75, 5.5)
    return p.part


if __name__ == "__main__":
    print(save(build(), NAME, sys.argv[1] if len(sys.argv) > 1 else "out"))
