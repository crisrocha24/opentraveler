"""Milled block: end step, through slot, closed slot, corner fillets, chamfered bottom edge."""

import math
from collections import Counter

import pytest
from build123d import Align, Axis, Box, Pos, SlotCenterToCenter, chamfer, export_step, extrude, fillet

from mfgr.geometry import analyze
from mfgr.model import FeatureKind as K

MIN = (Align.MIN, Align.MIN, Align.MIN)


@pytest.fixture(scope="module")
def block(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("milled")
    b = Box(80, 50, 20, align=MIN)
    b -= Pos(0, 0, 12) * Box(15, 50, 10, align=MIN)  # step: floor z=12, wall at x=15
    b -= Pos(40, 25, 20) * Box(8, 60, 10)  # through slot, width 8, depth 5, along y
    b -= Pos(62, 25, 20) * extrude(SlotCenterToCenter(20, 8).rotate(Axis.Z, 90), amount=-4)  # closed slot
    b = fillet(b.edges().filter_by(Axis.Z).group_by(Axis.X)[-1], radius=3)  # 2 vertical edges at x=80
    # bottom edges along y; the chamfer runs on around the tangent fillet corners
    b = chamfer(b.edges().filter_by(Axis.Y).group_by(Axis.Z)[0], length=1.5)
    step = tmp / "milled.step"
    export_step(b, str(step))
    return analyze(str(step), str(tmp / "out"))


def test_counts(block):
    k = Counter(f.kind for f in block.features)
    assert k[K.slot] == 2
    assert k[K.step] == 1
    assert k[K.fillet] == 2
    assert k[K.chamfer] == 6  # 4 planar runs + 2 conical pieces around the fillets
    assert k[K.pocket] == 0 and k[K.through_hole] == 0 and k[K.blind_hole] == 0
    assert k[K.outer_profile] == 1


def test_sizes(block):
    slots = sorted((f.params["width"], f.params["length"], f.params["depth"], len(f.face_ids))
                   for f in block.features if f.kind == K.slot)
    assert slots == [pytest.approx((8.0, 28.0, 4.0, 5)), pytest.approx((8.0, 50.0, 5.0, 3))]
    (st,) = [f for f in block.features if f.kind == K.step]
    assert (st.params["width"], st.params["length"], st.params["depth"]) == pytest.approx((15.0, 50.0, 8.0))
    assert st.axis.z == pytest.approx(1.0)
    for f in (f for f in block.features if f.kind == K.fillet):
        assert f.params["radius"] == pytest.approx(3.0)
        assert f.params["angle_deg"] == pytest.approx(90.0)
    for f in (f for f in block.features if f.kind == K.chamfer):
        legs = (f.params.get("leg_a", f.params.get("size")), f.params.get("leg_b", f.params.get("radial")))
        assert legs == pytest.approx((1.5, 1.5), abs=1e-4)
        assert f.params["angle_deg"] == pytest.approx(45.0, abs=1e-3)
    (prof,) = [f for f in block.features if f.kind == K.outer_profile]
    assert prof.params["perimeter"] == pytest.approx(50 + 44 + 2 * 77 + 2 * (math.pi / 2 * 3), abs=1e-3)
