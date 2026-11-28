"""Physics / standard-data times: formulas behave, totals are in a sane range."""

from __future__ import annotations

import math

from test_routing_parts import bracket, shaft, sheet_bracket

from mfgr.routing import draft_routing
from mfgr.routing.physics import drill_min, kienzle_kc, laser_speed_mm_min, power_limited_mrr_cm3_min, tap_min
from mfgr.routing.shop import CUTTING_DATA, demo_shop


MILLS = ("VMC", "5AX")


def op(r, wc_prefix, i=0):
    return [o for o in r.operations if o.work_center_id.startswith(wc_prefix)][i]


def test_drill_formula():
    al, ss = CUTTING_DATA["AL6061-T6"], CUTTING_DATA["SS304"]
    # 10 mm drill, 20 deep in 6061: n = 1000*120/(pi*10) = 3820 rpm, f = 0.2 mm/rev, 25.0 mm path
    t = drill_min(al, 10.0, 20.0)
    assert math.isclose(t, 25.0 / (3819.7 * 0.2), rel_tol=1e-3)
    assert drill_min(al, 10.0, 40.0) > 2 * t  # deeper + peck penalty
    assert drill_min(ss, 10.0, 20.0) > 2.5 * t  # stainless much slower
    assert tap_min(al, 6.0, 12.0, None) > 0


def test_kienzle_power_limit():
    al, st = CUTTING_DATA["AL6061-T6"], CUTTING_DATA["AS4140"]
    assert kienzle_kc(st, 0.1) > kienzle_kc(al, 0.1)
    assert kienzle_kc(al, 0.05) > kienzle_kc(al, 0.2)  # size effect: thinner chips cost more per mm^3
    assert power_limited_mrr_cm3_min(al, 15) > power_limited_mrr_cm3_min(st, 15)
    assert power_limited_mrr_cm3_min(al, 22) > power_limited_mrr_cm3_min(al, 15)


def test_laser_speed_falls_with_thickness():
    a36 = CUTTING_DATA["A36"]
    assert laser_speed_mm_min(a36, 1.0) > laser_speed_mm_min(a36, 3.0) > laser_speed_mm_min(a36, 10.0)
    assert 3000 < laser_speed_mm_min(a36, 3.0) < 12000


def test_bracket_times_are_sane():
    shop = demo_shop()
    shop = shop.model_copy(update={"rules": [x for x in shop.rules if x != "price_setup_plans"]})
    part, geo = bracket()
    r = draft_routing(part, geo, shop)
    for o in r.operations:
        assert o.setup_min >= 0 and o.run_min_per_part >= 0 and o.machine_min_per_part >= 0
    saw = op(r, "SAW")
    assert 5 <= saw.setup_min <= 20 and 0.5 <= saw.machine_min_per_part <= 5
    m1 = op(r, MILLS)  # op 1 on the 5-axis (top + side hole in one clamping)
    assert 30 <= m1.setup_min <= 120  # fixture job: 0.5-1 h plus tools
    assert 2 <= m1.machine_min_per_part <= 30
    assert m1.run_min_per_part <= m1.machine_min_per_part
    flip = op(r, MILLS, 1)  # op 2: face the back to thickness, one blind hole
    assert flip.machine_min_per_part < m1.machine_min_per_part
    assert "physics_back_face" in flip.confidence.estimates
    deb = op(r, "DEBURR")
    assert 0.5 <= deb.run_min_per_part <= 5
    cmm = op(r, "CMM")
    assert 30 <= cmm.setup_min <= 120 and cmm.machine_min_per_part > cmm.run_min_per_part


def test_harder_material_takes_longer():
    shop = demo_shop()
    p1, g = bracket(material="6061-T6")
    p2, _ = bracket(material="304")
    a = op(draft_routing(p1, g, shop), MILLS).machine_min_per_part
    b = op(draft_routing(p2, g, shop), MILLS).machine_min_per_part
    assert b > 2 * a


def test_turning_and_sheet_times():
    shop = demo_shop()
    part, geo = shaft()
    r = draft_routing(part, geo, shop)
    lathe = op(r, "LATHE")
    assert 30 <= lathe.setup_min <= 90 and 1 <= lathe.machine_min_per_part <= 30
    part, geo = sheet_bracket()
    r = draft_routing(part, geo, shop)
    laser = op(r, "LASER")
    assert 0.5 <= laser.machine_min_per_part <= 5
    brake = op(r, "BRAKE")
    # 2 bends: 10 min first bend + 5 min for the second; ~20 s per bend
    assert math.isclose(brake.setup_min, 15.0, abs_tol=0.01)
    assert 0.8 <= brake.run_min_per_part <= 2


def test_estimates_carry_breakdown():
    shop = demo_shop()
    part, geo = bracket()
    r = draft_routing(part, geo, shop)
    m1 = op(r, MILLS)
    keys = set(m1.confidence.estimates)
    assert {"physics_drill", "physics_tap", "physics_pocket_rough", "physics_tool_change"} <= keys


def test_small_end_mills_are_slower():
    from mfgr.model import Feature, FeatureKind
    from mfgr.routing.physics import em_feed_mm_min, em_passes, pocket_tool_dia

    al = CUTTING_DATA["AL6061-T6"]
    # 1/8" end mill in 6061: capped at 12000 rpm, fz scales with D -> about 30 ipm, like a real program
    assert 500 < em_feed_mm_min(al, 3.175) < 1000
    assert em_feed_mm_min(al, 12.0) > 3 * em_feed_mm_min(al, 3.175)
    assert em_passes(3.0, 5.0) == 4 and em_passes(12.0, 5.0) == 1
    tight = Feature(id="F1", kind=FeatureKind.pocket, params={"length": 30, "width": 20, "radius": 2.0})
    roomy = Feature(id="F2", kind=FeatureKind.pocket, params={"length": 30, "width": 20, "radius": 8.0})
    assert math.isclose(pocket_tool_dia(tight), 3.2) and pocket_tool_dia(roomy) == 12.0


def test_pocket_corner_radius_drives_time():
    shop = demo_shop()
    part, geo = bracket()

    def pocket_min(radius):
        feats = [f.model_copy(update={"params": {**f.params, "radius": radius}}) if f.id == "F005" else f
                 for f in geo.features]
        r = draft_routing(part, geo.model_copy(update={"features": feats}), shop)
        return op(r, MILLS).confidence.estimates["physics_pocket_rough"]

    assert pocket_min(1.5) > 2 * pocket_min(8.0)


def test_shop_work_center_ids_keep_physics():
    from mfgr.routing.shop import wc_data

    shop = demo_shop()
    vmc = next(w for w in shop.work_centers if w.id == "VMC-01")
    own = vmc.model_copy(update={"id": "HAAS-VF2"})
    d = wc_data(own)
    assert d.spindle_kw == wc_data(vmc).spindle_kw > 0  # same kind: power limit kept, not 0
    d = wc_data(own.model_copy(update={"physics": {"spindle_kw": 7.5, "tool_change_min": 0.2, "bogus": 1}}))
    assert d.spindle_kw == 7.5 and d.tool_change_min == 0.2 and d.fixture_min == wc_data(vmc).fixture_min
