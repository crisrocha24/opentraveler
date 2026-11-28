"""The welded clevis bracket hero part (one fused solid): its two gussets are gusset
plates with a thickness and legs, never a step located at the slanted face."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("build123d")

from build123d import export_step  # noqa: E402

from mfgr.geometry import analyze  # noqa: E402
from mfgr.inspection import draft_plan  # noqa: E402
from mfgr.model import FeatureKind as K, PartInput  # noqa: E402
from mfgr.routing import draft_routing  # noqa: E402
from mfgr.routing.shop import demo_shop  # noqa: E402

HERO = Path(__file__).resolve().parents[1] / "examples" / "hero"


@pytest.fixture(scope="module")
def welded(tmp_path_factory):
    sys.path.insert(0, str(HERO))
    try:
        import welded_bracket
    finally:
        sys.path.remove(str(HERO))
    tmp = tmp_path_factory.mktemp("welded")
    step = tmp / "welded_bracket.step"
    export_step(welded_bracket.build(), str(step))
    return step, analyze(str(step), str(tmp / "out"))


def test_gussets_are_plates_not_steps(welded):
    _, geo = welded
    gus = [f for f in geo.features if f.kind == K.gusset]
    assert len(gus) == 2
    for g in gus:
        assert g.params["thickness"] == pytest.approx(8.0, abs=1e-3)
        assert g.params["leg_x"] == pytest.approx(80.0, abs=0.5)  # along the base, front of upright to x 30
        assert g.params["leg_z"] == pytest.approx(66.0, abs=0.5)  # up the upright
        # dimension geometry the drawing places: heel to each leg end, plate face to face
        for ax in "xz":
            assert abs(g.params[f"leg_{ax}_end"] - g.params[f"heel_{ax}"]) == pytest.approx(g.params[f"leg_{ax}"],
                                                                                          abs=1e-3)
        assert g.params["face_hi"] - g.params["face_lo"] == pytest.approx(8.0, abs=1e-3)
        # the heel is where the upright's front face (x -50) meets the base top (z 10)
        assert (g.params["heel_x"], g.params["heel_z"]) == (pytest.approx(-50.0, abs=0.5), pytest.approx(10.0, abs=0.5))
        assert abs(g.axis.y) == pytest.approx(1.0)
    # the two 11 x 20 fixing slots through the 10 mm base (not the part's thinnest direction)
    slots = [f for f in geo.features if f.kind == K.slot]
    assert len(slots) == 2 and all(abs(f.axis.z) == pytest.approx(1.0) for f in slots)
    assert all(f.params["width"] == pytest.approx(11.0, abs=1e-3) for f in slots)
    # the slanted face is not a step at its centroid (the old misread: z 33.889)
    assert not any(f.kind == K.step and f.location is not None and abs(f.location.z - 33.889) < 0.01
                   for f in geo.features)


def test_gusset_rows_and_routing_are_flagged(welded):
    step, geo = welded
    part = PartInput(part_number="OT-1008", material="S355", quantity=10, step_path=str(step))
    r = draft_routing(part, geo, demo_shop())
    assert not any(o.confidence.ready for o in r.operations)
    assert any("gusset plate(s)" in x for o in r.operations for x in o.confidence.reasons)
    plan = draft_plan(part, geo, r)
    rows = [c for c in plan.characteristics if "gusset" in c.description]
    assert rows and not any("true position" in c.description for c in rows)
    assert all(not c.confidence.ready for c in rows)
