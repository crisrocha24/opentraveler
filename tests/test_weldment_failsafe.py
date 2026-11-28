"""Weldments and multi-body parts: never a ready line. The routing must not present a
saw + mill route for a part that is not one machined body from one stock."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from test_routing_parts import bracket, v

from mfgr.model import BBox, Feature, FeatureKind, Member, PartGeometry, PartInput, StockKind
from mfgr.routing import draft_routing
from mfgr.routing.shop import demo_shop

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

K = FeatureKind


def weldment():
    """L weldment: 10 mm base plate 200 x 100 with 4 holes, 8 mm upright 100 x 120."""
    feats = [Feature(id=f"F00{i + 1}", kind=K.through_hole, axis=v(0, 0, 1), params={"diameter": 11.0, "depth": 10},
                     location=v(x, y, 10)) for i, (x, y) in enumerate([(150, 20), (150, 80), (180, 20), (180, 80)])]
    feats.append(Feature(id="F005", kind=K.planar_face, axis=v(0, 0, 1), params={"area": 15000.0},
                         location=v(100, 50, 10)))
    members = [Member(index=0, kind="plate", bbox=BBox(min=v(0, 0, 0), max=v(200, 100, 10)), volume_mm3=196000,
                      thickness_mm=10),
               Member(index=1, kind="plate", bbox=BBox(min=v(0, 0, 10), max=v(8, 100, 130)), volume_mm3=96000,
                      thickness_mm=8)]
    geo = PartGeometry(
        source_file="wld.step", bbox=BBox(min=v(0, 0, 0), max=v(200, 100, 130)), volume_mm3=292000.0,
        surface_area_mm2=90000.0, face_count=24, is_rotational=False, is_sheet_metal=False,
        stock=StockKind.bar_rect, stock_size_mm=(203.0, 103.0, 133.0),
        removed_volume_mm3=203 * 103 * 133 - 292000.0, features=feats, bodies=2, members=members)
    part = PartInput(part_number="WLD-1", material="A36", quantity=10, finish="none", step_path="wld.step")
    return part, geo


def _not_ready(r):
    assert r.operations
    for o in r.operations:
        assert not o.confidence.ready, (o.description, o.confidence.reasons)
        assert any("possible weldment / multi-body" in x for x in o.confidence.reasons), o.description


def test_multi_body_weldment_routes_cut_weld_and_blocks_every_line():
    shop = demo_shop()
    part, geo = weldment()
    r = draft_routing(part, geo, shop)
    _not_ready(r)
    kinds = {w.id: w.kind for w in shop.work_centers}
    ks = [kinds[o.work_center_id] for o in r.operations]
    assert ks[:2] == ["laser", "weld"] and "saw" not in ks and "mill_3ax" not in ks
    weld = r.operations[1]
    assert weld.machine_min_per_part > 0 and "2 members" in weld.description
    assert any("may not be one machined body" in q for q in r.questions)


def test_fused_single_solid_with_implausible_stock_fit_blocks():
    part, geo = bracket()
    # a thin L fused into one solid: machining it from the envelope bar would remove ~93 %
    geo = geo.model_copy(update={"stock": StockKind.bar_rect, "stock_size_mm": (203.0, 103.0, 133.0),
                                 "volume_mm3": 190000.0, "removed_volume_mm3": 203 * 103 * 133 - 190000.0})
    _not_ready(draft_routing(part, geo, demo_shop()))


def test_weld_note_blocks_even_a_plain_block():
    part, geo = bracket()
    part = part.model_copy(update={"notes": ["Weld all around, 5 mm fillet"]})
    _not_ready(draft_routing(part, geo, demo_shop()))


def test_unexplained_faces_block():
    part, geo = bracket()
    feats = [f.model_copy(update={"face_ids": [i]}) for i, f in enumerate(geo.features)]
    geo = geo.model_copy(update={"features": feats, "face_count": 40})  # 8 of 40 faces explained
    _not_ready(draft_routing(part, geo, demo_shop()))
    geo = geo.model_copy(update={"face_count": 12})  # 8 of 12: a normal part
    r = draft_routing(part, geo, demo_shop())
    assert not any("possible weldment" in x for o in r.operations for x in o.confidence.reasons)


@pytest.mark.parametrize("index", [6, 13, 20])
def test_synthetic_weldments_have_zero_ready_lines(tmp_path, index):
    """Testbench weldment family, real STEP through geometry and routing: zero ready lines."""
    pytest.importorskip("build123d")
    from mfgr.geometry import analyze
    from testbench.synth import FAMILY_ORDER, generate_one

    assert FAMILY_ORDER[index % len(FAMILY_ORDER)] == "weldment"
    t = generate_one(index, 7, tmp_path)
    step = tmp_path / "parts" / t["step_file"]
    geo = analyze(str(step), str(tmp_path / "geo"))
    assert geo.bodies >= 2 and len(geo.members) == geo.bodies
    assert all(m.kind == "plate" for m in geo.members)
    p = t["part_input"]
    part = PartInput(part_number=t["part_id"], material=p.get("material"), quantity=p.get("quantity") or 10,
                     finish=p.get("finish"), step_path=str(step))
    r = draft_routing(part, geo, demo_shop())
    _not_ready(r)
    kinds = {w.id: w.kind for w in demo_shop().work_centers}
    assert "weld" in [kinds[o.work_center_id] for o in r.operations]
