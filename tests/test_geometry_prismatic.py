"""Prismatic parts: plate with holes + pocket, block with a counterbore."""

from collections import Counter

import pytest
from build123d import Align, Box, Cylinder, Pos, export_step

from mfgr.geometry import analyze
from mfgr.model import FeatureKind as K, StockKind

MIN = (Align.MIN, Align.MIN, Align.MIN)


def _run(part, tmp_path, name):
    step = tmp_path / f"{name}.step"
    export_step(part, str(step))
    return analyze(str(step), str(tmp_path / f"{name}_out"))


def _kinds(geo):
    return Counter(f.kind for f in geo.features)


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("plate")
    p = Box(100, 80, 12, align=MIN)
    for x, y in [(10, 10), (90, 10), (10, 70), (90, 70)]:
        p -= Pos(x, y, 6) * Cylinder(3.3, 20)  # 4x through dia 6.6
    p -= Pos(25, 40, 12) * Cylinder(4, 12)  # blind dia 8, depth 6
    p -= Pos(60, 40, 12) * Box(40, 30, 10)  # pocket 40 x 30, depth 5
    return _run(p, tmp, "plate")


def test_plate_counts(plate):
    k = _kinds(plate)
    assert k[K.through_hole] == 4
    assert k[K.blind_hole] == 1
    assert k[K.pocket] == 1
    for none in (K.counterbore, K.threaded_hole, K.slot, K.step, K.chamfer, K.fillet, K.bend, K.turned_diameter):
        assert k[none] == 0, none
    assert k[K.outer_profile] == 1
    assert k[K.planar_face] == 2


def test_plate_sizes(plate):
    thru = [f for f in plate.features if f.kind == K.through_hole]
    for f in thru:
        assert f.params["diameter"] == pytest.approx(6.6, abs=1e-4)
        assert f.params["depth"] == pytest.approx(12.0, abs=1e-4)
        assert abs(f.axis.z) == pytest.approx(1.0)
    locs = sorted((round(f.location.x, 3), round(f.location.y, 3)) for f in thru)
    assert locs == [(10, 10), (10, 70), (90, 10), (90, 70)]

    (blind,) = [f for f in plate.features if f.kind == K.blind_hole]
    assert blind.params["diameter"] == pytest.approx(8.0, abs=1e-4)
    assert blind.params["depth"] == pytest.approx(6.0, abs=1e-4)
    assert blind.axis.z == pytest.approx(1.0)  # opens upward
    assert (blind.location.x, blind.location.y, blind.location.z) == pytest.approx((25, 40, 12), abs=1e-4)
    assert len(blind.face_ids) == 2  # wall + floor

    (pocket,) = [f for f in plate.features if f.kind == K.pocket]
    assert pocket.params["length"] == pytest.approx(40.0, abs=1e-4)
    assert pocket.params["width"] == pytest.approx(30.0, abs=1e-4)
    assert pocket.params["depth"] == pytest.approx(5.0, abs=1e-4)
    assert pocket.axis.z == pytest.approx(1.0)
    assert len(pocket.face_ids) == 5  # floor + 4 walls

    (prof,) = [f for f in plate.features if f.kind == K.outer_profile]
    assert prof.params["perimeter"] == pytest.approx(360.0, abs=1e-3)


def test_plate_part_level(plate):
    assert not plate.is_rotational and not plate.is_sheet_metal
    assert plate.sheet_thickness_mm is None
    assert plate.stock == StockKind.plate
    assert plate.stock_size_mm == (106.0, 86.0, 14.0)
    assert plate.bbox.size == pytest.approx((100, 80, 12), abs=1e-4)
    # 4 holes x (wall) + blind (wall+floor) + pocket (5) + top/bottom + 4 sides = 17 faces
    assert plate.face_count == 17
    import math

    vol = 100 * 80 * 12 - 4 * math.pi * 3.3**2 * 12 - math.pi * 16 * 6 - 40 * 30 * 5
    assert plate.volume_mm3 == pytest.approx(vol, rel=1e-6)
    assert plate.removed_volume_mm3 == pytest.approx(106 * 86 * 14 - vol, rel=1e-6)
    assert [f.id for f in plate.features] == [f"F{i:03d}" for i in range(1, len(plate.features) + 1)]
    used = [i for f in plate.features for i in f.face_ids]
    assert len(used) == len(set(used)) == plate.face_count  # every face claimed exactly once


@pytest.fixture(scope="module")
def cbore_block(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cbore")
    b = Box(50, 50, 30, align=MIN)
    b -= Pos(25, 25, 15) * Cylinder(3.3, 40)  # through dia 6.6
    b -= Pos(25, 25, 30) * Cylinder(5.5, 13)  # cbore dia 11, depth 6.5
    return _run(b, tmp, "cbore")


def test_counterbore(cbore_block):
    k = _kinds(cbore_block)
    assert k[K.counterbore] == 1
    assert k[K.through_hole] == 0 and k[K.blind_hole] == 0
    assert k[K.pocket] == 0 and k[K.step] == 0 and k[K.slot] == 0
    (cb,) = [f for f in cbore_block.features if f.kind == K.counterbore]
    assert cb.params["diameter"] == pytest.approx(6.6, abs=1e-4)
    assert cb.params["cbore_diameter"] == pytest.approx(11.0, abs=1e-4)
    assert cb.params["cbore_depth"] == pytest.approx(6.5, abs=1e-4)
    assert cb.params["depth"] == pytest.approx(23.5, abs=1e-4)
    assert cb.params["through"] == 1.0
    assert cb.axis.z == pytest.approx(1.0)
    assert cb.location.z == pytest.approx(30.0, abs=1e-4)
    assert len(cb.face_ids) == 3  # cbore wall, cbore floor, hole wall
    assert cbore_block.stock == StockKind.bar_rect
    assert not cbore_block.is_rotational and not cbore_block.is_sheet_metal
