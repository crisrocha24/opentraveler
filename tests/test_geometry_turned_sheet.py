"""Rotational shaft and bent sheet bracket."""

import math
from collections import Counter

import pytest
from build123d import Align, Axis, Box, Cylinder, GeomType, Pos, Rot, chamfer, export_step

from mfgr.geometry import analyze
from mfgr.model import FeatureKind as K, StockKind

MIN = (Align.MIN, Align.MIN, Align.MIN)
ZMIN = (Align.CENTER, Align.CENTER, Align.MIN)


def _run(part, tmp_path, name):
    step = tmp_path / f"{name}.step"
    export_step(part, str(step))
    return analyze(str(step), str(tmp_path / f"{name}_out"))


@pytest.fixture(scope="module")
def shaft(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("shaft")
    s = (
        Cylinder(20, 30, align=ZMIN)
        + Pos(0, 0, 30) * Cylinder(15, 40, align=ZMIN)
        + Pos(0, 0, 70) * Cylinder(10, 30, align=ZMIN)
    )
    top = s.edges().filter_by(GeomType.CIRCLE).sort_by(Axis.Z)[-1]
    s = chamfer(top, length=1.0)
    return _run(s, tmp, "shaft")


def test_shaft(shaft):
    k = Counter(f.kind for f in shaft.features)
    assert shaft.is_rotational and not shaft.is_sheet_metal
    assert k[K.turned_diameter] == 3
    assert k[K.chamfer] == 1
    for none in (K.through_hole, K.blind_hole, K.counterbore, K.pocket, K.slot, K.step, K.fillet, K.bend):
        assert k[none] == 0, none
    assert k[K.planar_face] == 2  # both end faces
    td = sorted((f.params["diameter"], f.params["length"]) for f in shaft.features if f.kind == K.turned_diameter)
    assert td == [pytest.approx((20.0, 29.0)), pytest.approx((30.0, 40.0)), pytest.approx((40.0, 30.0))]
    (ch,) = [f for f in shaft.features if f.kind == K.chamfer]
    assert ch.params["width"] == pytest.approx(1.0, abs=1e-4)
    assert ch.params["radial"] == pytest.approx(1.0, abs=1e-4)
    assert ch.params["angle"] == pytest.approx(45.0, abs=1e-3)
    assert shaft.stock == StockKind.bar_round
    assert shaft.stock_size_mm == (105.0, 45.0, 45.0)
    assert shaft.removed_volume_mm3 == pytest.approx(math.pi / 4 * 45**2 * 105 - shaft.volume_mm3, rel=1e-9)


@pytest.fixture(scope="module")
def bracket(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("bracket")
    t, r, w = 2.0, 2.0, 40.0
    ring = Rot(90, 0, 0) * (Cylinder(r + t, w) - Cylinder(r, w))  # axis along Y
    f1 = Box(30, w, t, align=MIN)  # x 0..30, z 0..2
    bend1 = (Pos(30, w / 2, t + r) * ring) & (Pos(30, 0, 0) * Box(r + t, w, r + t, align=MIN))
    web = Pos(30 + r, 0, t + r) * Box(t, w, 36, align=MIN)  # x 32..34, z 4..40
    bend2 = (Pos(36, w / 2, 40) * ring) & (Pos(32, 0, 40) * Box(r + t, w, r + t, align=MIN))
    f2 = Pos(36, 0, 42) * Box(30, w, t, align=MIN)  # x 36..66, z 42..44
    part = f1 + bend1 + web + bend2 + f2
    part -= Pos(10, 12, 1) * Cylinder(3, 10)
    part -= Pos(10, 28, 1) * Cylinder(3, 10)
    part -= Pos(51, 20, 43) * Cylinder(4, 10)
    return _run(part, tmp, "bracket")


def test_bracket(bracket):
    k = Counter(f.kind for f in bracket.features)
    assert bracket.is_sheet_metal and not bracket.is_rotational
    assert bracket.sheet_thickness_mm == pytest.approx(2.0, abs=1e-4)
    assert k[K.bend] == 2
    assert k[K.through_hole] == 3
    for none in (K.blind_hole, K.counterbore, K.pocket, K.slot, K.step, K.fillet, K.chamfer, K.turned_diameter):
        assert k[none] == 0, none
    for b in (f for f in bracket.features if f.kind == K.bend):
        assert b.params["radius"] == pytest.approx(2.0, abs=1e-4)
        assert b.params["thickness"] == pytest.approx(2.0, abs=1e-4)
        assert b.params["angle"] == pytest.approx(90.0, abs=1e-3)
        assert b.params["length"] == pytest.approx(40.0, abs=1e-4)
        assert abs(b.axis.y) == pytest.approx(1.0)
    dias = sorted(f.params["diameter"] for f in bracket.features if f.kind == K.through_hole)
    assert dias == [pytest.approx(6.0), pytest.approx(6.0), pytest.approx(8.0)]
    assert all(f.params["depth"] == pytest.approx(2.0) for f in bracket.features if f.kind == K.through_hole)
    assert bracket.stock == StockKind.sheet
    # flat blank: 30 + 36 + 30 + 2 bends * pi/2 * (r + 0.44 t) = 105.05 -> + 10 border
    assert bracket.stock_size_mm == (116.0, 50.0, 2.0)


@pytest.fixture(scope="module")
def walled(tmp_path_factory):
    """The bent bracket with openings in its web (the wall at x 32..34): an obround slot,
    a rectangular cutout and a tilted rectangle (an opening of no recognised shape)."""
    tmp = tmp_path_factory.mktemp("walled")
    t, r, w = 2.0, 2.0, 40.0
    ring = Rot(90, 0, 0) * (Cylinder(r + t, w) - Cylinder(r, w))
    part = (Box(30, w, t, align=MIN)
            + ((Pos(30, w / 2, t + r) * ring) & (Pos(30, 0, 0) * Box(r + t, w, r + t, align=MIN)))
            + Pos(30 + r, 0, t + r) * Box(t, w, 36, align=MIN)
            + ((Pos(36, w / 2, 40) * ring) & (Pos(32, 0, 40) * Box(r + t, w, r + t, align=MIN)))
            + Pos(36, 0, 42) * Box(30, w, t, align=MIN))
    part -= Pos(10, 12, 1) * Cylinder(3, 10)
    rx = Rot(0, 90, 0)
    part -= Pos(33, 12, 12) * rx * Cylinder(2, 10) + Pos(33, 12, 20) * rx * Cylinder(2, 10) + Pos(33, 12, 16) * Box(10, 4, 8)
    part -= Pos(33, 28, 30) * Box(10, 8, 6)
    part -= Pos(33, 30, 16) * Rot(30, 0, 0) * Box(10, 5, 5)
    return _run(part, tmp, "walled")


def test_sheet_wall_openings_are_features(walled):
    assert walled.is_sheet_metal
    k = Counter(f.kind for f in walled.features)
    assert k[K.bend] == 2 and k[K.through_hole] == 1
    (slot,) = [f for f in walled.features if f.kind == K.slot]
    assert slot.params["width"] == pytest.approx(4.0, abs=1e-3)
    assert slot.params["length"] == pytest.approx(12.0, abs=1e-3)
    assert abs(slot.axis.x) == pytest.approx(1.0)
    pockets = [f for f in walled.features if f.kind == K.pocket]
    (cut,) = [f for f in pockets if f.params.get("cutout")]
    assert (cut.params["length"], cut.params["width"]) == (pytest.approx(8.0, abs=1e-3), pytest.approx(6.0, abs=1e-3))
    assert cut.location.y == pytest.approx(28.0, abs=1e-3) and cut.location.z == pytest.approx(30.0, abs=1e-3)
    (odd,) = [f for f in pockets if f.params.get("unrecognised")]
    assert odd.params["through"] == 1.0
