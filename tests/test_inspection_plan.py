"""Inspection plan: characteristics, default tolerances, gauges, sampling, links, coverage."""

from __future__ import annotations

import pytest
from test_routing_parts import bracket, compound_block, pmi, shaft, sheet_bracket

from mfgr.inspection import coverage_gaps, draft_plan
from mfgr.inspection import gauges, tolerances
from mfgr.model import Routing
from mfgr.routing import draft_routing
from mfgr.routing.shop import demo_shop


def plan_for(make, **kw):
    part, geo = make(**kw)
    r = draft_routing(part, geo, demo_shop())
    return part, geo, r, draft_plan(part, geo, r)


def chars_of(plan, fid):
    return [c for c in plan.characteristics if c.feature_id == fid]


@pytest.mark.parametrize("make", [bracket, shaft, sheet_bracket, compound_block])
def test_coverage_every_toleranced_feature(make):
    part, geo, r, plan = plan_for(make)
    assert coverage_gaps(geo, plan) == []
    for f in geo.features:
        if f.tolerance is not None:
            assert chars_of(plan, f.id), f.id


def test_coverage_check_catches_a_gap():
    part, geo, r, plan = plan_for(bracket)
    dropped = plan.model_copy(update={"characteristics": [c for c in plan.characteristics if c.feature_id != "F005"]})
    gaps = coverage_gaps(geo, dropped)
    assert any("F005" in g for g in gaps)


def test_ids_sequential_and_stable():
    _, _, _, p1 = plan_for(bracket)
    _, _, _, p2 = plan_for(bracket)
    ids = [c.id for c in p1.characteristics]
    assert ids == [f"C{i:03d}" for i in range(1, len(ids) + 1)]
    assert [(c.id, c.description, c.nominal) for c in p1.characteristics] == \
           [(c.id, c.description, c.nominal) for c in p2.characteristics]


def test_bracket_characteristics():
    part, geo, r, plan = plan_for(bracket)
    overall = [c for c in plan.characteristics if c.feature_id is None]
    assert [c.nominal for c in overall] == [100.0, 60.0, 20.0]
    assert [c.id for c in overall] == ["C001", "C002", "C003"]
    # hole: diameter + two positions in the plane normal to its axis
    f2 = chars_of(plan, "F002")
    assert [c.nominal for c in f2] == [6.6, 10.0, 10.0]
    assert "dia" in f2[0].description and "position X" in f2[1].description and "position Y" in f2[2].description
    # side hole (axis X) is located in Y and Z
    f6 = chars_of(plan, "F006")
    assert "position Y" in f6[1].description and "position Z" in f6[2].description
    # blind hole has a depth
    assert any("depth" in c.description and c.nominal == 10 for c in chars_of(plan, "F007"))
    # thread is an attribute check with a thread gauge
    th = chars_of(plan, "F004")[0]
    assert th.gauge == "thread gauge" and th.plus == 0 and th.minus == 0 and "M6" in th.description
    # pocket width/length/depth
    assert [c.nominal for c in chars_of(plan, "F005")[:3]] == [20.0, 40.0, 8.0]
    # chamfer
    assert chars_of(plan, "F008")[0].gauge == "chamfer gauge"


def test_default_tolerances_are_not_ready():
    part, geo, r, plan = plan_for(bracket)
    c = chars_of(plan, "F002")[0]
    assert c.plus == c.minus == tolerances.linear(6.6) == 0.15
    assert not c.confidence.ready
    assert any("default general tolerance" in x for x in c.confidence.reasons)
    for ch in plan.characteristics:
        if ch.confidence.ready:
            f = next((f for f in geo.features if f.id == ch.feature_id), None)
            assert f is not None and f.tolerance is not None and f.tolerance.source in ("pmi", "drawing", "engineer")


def test_default_table_grows_with_size():
    vals = [tolerances.linear(x) for x in (2, 10, 50, 200, 800, 1500, 3000)]
    assert vals == sorted(vals) and vals[0] < vals[-1]
    assert tolerances.edge(1) < tolerances.edge(10)
    assert tolerances.angle(5) > tolerances.angle(500)


def test_pmi_tolerances_are_ready_with_right_gauge():
    part, geo, r, plan = plan_for(bracket)
    width = chars_of(plan, "F005")[0]  # +/-0.02 PMI
    assert (width.plus, width.minus) == (0.02, 0.02)
    assert width.gauge == "CMM" and width.critical and width.sampling.kind == "all"
    assert width.confidence.ready
    hole = chars_of(plan, "F003")[0]  # +/-0.05 PMI, 6.6 dia
    assert hole.gauge == "pin gauge" and hole.confidence.ready and hole.critical
    # non-critical, default -> first/last
    assert chars_of(plan, "F002")[0].sampling.kind == "first_last"

    part, geo, r, plan = plan_for(shaft)
    od = chars_of(plan, "F001")[0]  # +/-0.01 on a 38 OD
    assert od.gauge == "micrometer" and od.confidence.ready


def test_gauge_selection_rules():
    assert gauges.select("hole_diameter", 10, 0.4)[0] == "caliper"
    assert gauges.select("hole_diameter", 10, 0.05)[0] == "pin gauge"
    assert gauges.select("hole_diameter", 40, 0.05)[0] == "bore gauge"  # past pin-gauge range
    assert gauges.select("outside_diameter", 30, 0.03)[0] == "micrometer"
    assert gauges.select("height", 15, 0.1)[0] == "height gauge"
    assert gauges.select("position", 50, 0.04)[0] == "CMM"
    assert gauges.select("angle", 90, 2.0)[0] == "protractor"
    name, why = gauges.select("hole_diameter", 10, 0.01)
    assert why and "10:1" in why


def test_too_tight_for_any_gauge_is_flagged():
    part, geo = bracket()
    feats = [f.model_copy(update={"tolerance": pmi(0.004)}) if f.id == "F002" else f for f in geo.features]
    geo = geo.model_copy(update={"features": feats})
    plan = draft_plan(part, geo, draft_routing(part, geo, demo_shop()))
    c = chars_of(plan, "F002")[0]
    assert not c.confidence.ready and any("10:1" in x for x in c.confidence.reasons)


def test_sheet_bend_angles():
    part, geo, r, plan = plan_for(sheet_bracket)
    b7, b8 = chars_of(plan, "F007")[0], chars_of(plan, "F008")[0]
    assert b7.unit == "deg" and b7.nominal == 90.0 and b7.plus == tolerances.SHEET_BEND_DEG
    assert not b7.confidence.ready
    assert (b8.plus, b8.minus) == (0.5, 0.5) and b8.gauge == "protractor" and b8.confidence.ready
    brake = next(o for o in r.operations if o.work_center_id == "BRAKE-01")
    assert b8.operation_seq == brake.seq
    # through slot in sheet: no separate depth characteristic
    assert not any("depth" in c.description for c in chars_of(plan, "F006"))
    assert any(c.description.startswith("Sheet thickness") for c in plan.characteristics)


def test_links_to_making_operation():
    part, geo, r, plan = plan_for(bracket)
    seq_of = {}
    for o in sorted(r.operations, key=lambda o: o.seq):
        for fid in o.feature_ids:
            seq_of.setdefault(fid, o.seq)
    for c in plan.characteristics:
        assert c.operation_seq is not None
        if c.feature_id:
            assert c.operation_seq == seq_of[c.feature_id]
    side = next(o for o in r.operations if "F006" in o.feature_ids)
    assert all(c.operation_seq == side.seq for c in chars_of(plan, "F006"))
    # routing ops now carry the characteristic ids; the CMM op re-checks the pocket width
    width = chars_of(plan, "F005")[0]
    cmm = next(o for o in r.operations if o.work_center_id == "CMM-01")
    assert width.id in cmm.inspection_characteristic_ids
    s1 = next(o for o in r.operations if o.seq == width.operation_seq)
    assert width.id in s1.inspection_characteristic_ids


def test_unlinked_feature_is_flagged():
    part, geo = bracket()
    plan = draft_plan(part, geo, Routing(part_number=part.part_number, revision="A", operations=[]))
    assert all(not c.confidence.ready for c in plan.characteristics)
    assert any("no routing operation" in x for x in chars_of(plan, "F005")[0].confidence.reasons)


def test_large_lot_uses_aql_placeholder():
    part, geo, r, plan = plan_for(bracket, quantity=1000)
    c = chars_of(plan, "F002")[0]
    assert c.sampling.kind == "aql" and c.sampling.aql == 1.0
    assert any("AQL" in x for x in c.confidence.reasons)
    assert chars_of(plan, "F005")[0].sampling.kind == "all"  # critical stays 100%


def test_missing_nominal_is_flagged():
    part, geo = bracket()
    feats = [f.model_copy(update={"params": {}}) if f.id == "F002" else f for f in geo.features]
    geo = geo.model_copy(update={"features": feats})
    plan = draft_plan(part, geo, draft_routing(part, geo, demo_shop()))
    c = chars_of(plan, "F002")[0]
    assert not c.confidence.ready and any("nominal" in x for x in c.confidence.reasons)


def test_compound_axis_hole_gets_true_position():
    part, geo, r, plan = plan_for(compound_block)
    cs = chars_of(plan, "F009")
    assert any("true position" in c.description and c.gauge == "CMM" for c in cs)


def test_rotational_center_hole_has_no_radial_position():
    part, geo, r, plan = plan_for(shaft)
    assert not any("position" in c.description for c in chars_of(plan, "F004"))
    assert any("position X" in c.description for c in chars_of(plan, "F005"))  # cross hole along the axis


def test_chamfer_nominal_from_geometry_width():
    """Geometry reports the chamfer leg as "width"; the plan must not fall back to 0."""
    from mfgr.model import Feature, FeatureKind
    part, geo = bracket()
    geo = geo.model_copy(update={"features": [
        f if f.kind != FeatureKind.chamfer else Feature(id=f.id, kind=f.kind, params={"width": 1.5, "angle": 45.0})
        for f in geo.features]})
    plan = draft_plan(part, geo, draft_routing(part, geo, demo_shop()))
    ch = [c for c in plan.characteristics if "chamfer" in c.description]
    assert ch and all(c.nominal == 1.5 for c in ch)
    assert not any("nominal not available" in x for c in ch for x in c.confidence.reasons)


def test_engineer_tolerances_override_defaults():
    part, geo = bracket()
    r = draft_routing(part, geo, demo_shop())
    entries = [
        {"feature": "Hole dia", "nominal": 6.6, "plus": 0.012, "minus": 0.0, "critical": True, "note": "H7"},
        {"feature": "Bore centre distance", "nominal": 50.0, "plus": 0.02, "minus": 0.02, "critical": True},
        {"feature": "Face flatness", "nominal": 0.0, "plus": 0.01, "minus": 0.0, "note": "flatness 0.01"},
    ]
    base = draft_plan(part, geo, r)
    plan = draft_plan(part, geo, draft_routing(part, geo, demo_shop()), engineer_tolerances=entries)
    hole = next(c for c in plan.characteristics if c.description.startswith("F002 hole dia"))
    assert (hole.plus, hole.minus) == (0.012, 0.0) and hole.description.endswith("H7")
    assert hole.critical and hole.sampling.kind == "all"
    assert not any("default general tolerance" in x for x in hole.confidence.reasons)
    # drafted characteristics keep their ids; unmatched entries are appended
    assert [c.id for c in plan.characteristics[:len(base.characteristics)]] == [c.id for c in base.characteristics]
    added = plan.characteristics[len(base.characteristics):]
    assert [c.description for c in added] == ["Bore centre distance", "Face flatness (flatness 0.01)"]
    assert added[0].nominal == 50.0 and added[0].plus == 0.02 and added[0].operation_seq is not None
