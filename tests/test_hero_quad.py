"""The quad motor mount hero part: its split 16 H8 clamp bore is a feature, carries the
bore requirement, and is the datum for the motor-seat perpendicularity note. The round
plate's outside edge chamfer is not a countersink."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("build123d")

from build123d import export_step  # noqa: E402

from mfgr.geometry import analyze  # noqa: E402
from mfgr.inspection import draft_plan  # noqa: E402
from mfgr.model import FeatureKind as K, PartInput, Requirement  # noqa: E402
from mfgr.routing import draft_routing  # noqa: E402
from mfgr.routing.shop import demo_shop  # noqa: E402

HERO = Path(__file__).resolve().parents[1] / "examples" / "hero"


@pytest.fixture(scope="module")
def quad(tmp_path_factory):
    sys.path.insert(0, str(HERO))
    try:
        import quad_motor_mount
    finally:
        sys.path.remove(str(HERO))
    tmp = tmp_path_factory.mktemp("quad")
    step = tmp / "quad.step"
    export_step(quad_motor_mount.build(), str(step))
    meta = json.loads((HERO / "quad_motor_mount.meta.json").read_text(encoding="utf-8"))
    part = PartInput(part_number=meta["part_number"], material="AL7075-T6", quantity=meta["quantity"],
                     step_path=str(step), notes=meta["notes"],
                     requirements=[Requirement(**{k: t[k] for k in ("feature", "nominal", "plus", "minus", "unit",
                                                                    "critical")}, note=t.get("note"))
                                   for t in meta["tolerances"]])
    return part, analyze(str(step), str(tmp / "out"))


def test_split_clamp_bore_is_a_feature(quad):
    _, geo = quad
    (bore,) = [f for f in geo.features if f.params.get("split")]
    assert bore.kind == K.through_hole and bore.params["diameter"] == pytest.approx(16.0, abs=1e-3)
    assert abs(bore.axis.x) == pytest.approx(1.0)
    assert bore.params["depth"] == pytest.approx(26.0, abs=0.01)


def test_bore_carries_its_fit_and_is_the_perpendicularity_datum(quad):
    part, geo = quad
    plan = draft_plan(part, geo, draft_routing(part, geo, demo_shop()))
    bore = next(f for f in geo.features if f.params.get("split"))
    fit = next(c for c in plan.characteristics if c.requirement == "Arm tube bore dia")
    assert fit.feature_id == bore.id and fit.nominal == 16.0 and fit.plus == 0.027 and fit.critical
    perp = next(c for c in plan.characteristics if "perpendicularity" in c.description)
    d = next(x for x in plan.datums if x.feature_id == bore.id)
    assert perp.datum_refs == [d.letter] and perp.plus == 0.1 and d.kind == "axis"
    assert not any("countersink" in c.description for c in plan.characteristics)  # outside plate chamfer
