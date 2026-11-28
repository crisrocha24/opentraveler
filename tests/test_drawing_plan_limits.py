"""G001: the print requirements drive the plan, and the drawing reads its limits from the
plan. A draft fails when a limit on the sheet differs from the limit of the plan
characteristic that carries the requirement. The sheet is read with the drawing
checker's requirement rule (TOL-01), fed the plan's own requirement rows."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("build123d")

from build123d import export_step  # noqa: E402

from mfgr.drawing_lint import lint  # noqa: E402
from mfgr.model import InspectionPlan  # noqa: E402
from mfgr.pipeline import part_from_meta  # noqa: E402

HERO = Path(__file__).resolve().parents[1] / "examples" / "hero"
PARTS = ["pump_hub", "spindle_shaft", "heatsink_block"]  # the checker's ship candidates


def plan_limits(plan: InspectionPlan) -> list[dict]:
    """The plan rows that carry a print requirement, as requirement entries (the shape
    the checker's TOL-01 rule reads): what the sheet must show, limit for limit."""
    out = []
    for c in plan.characteristics:
        if not c.requirement or c.kind == "thread" or c.nominal <= 0 or c.unit != "mm":
            continue
        if c.kind in ("profile", "position") and c.nominal == 0:
            continue  # a geometric tolerance is a frame, not a limit
        out.append({"feature": c.requirement, "nominal": c.nominal, "plus": c.plus, "minus": c.minus,
                    "critical": True})
    return out


def tol01(found) -> list:
    return [v for v in found if v.rule == "TOL-01"]


def _draft(name: str, tmp: Path):
    from mfgr.drawing import draft_drawing
    from mfgr.geometry import analyze
    from mfgr.inspection import draft_plan
    from mfgr.routing import draft_routing
    from mfgr.routing.shop import demo_shop

    sys.path.insert(0, str(HERO))
    try:
        shape = importlib.import_module(name).build()
    finally:
        sys.path.remove(str(HERO))
    step = tmp / f"{name}.step"
    export_step(shape, str(step))
    meta = json.loads((HERO / f"{name}.meta.json").read_text(encoding="utf-8"))
    part = part_from_meta(meta, str(step))
    geo = analyze(str(step), str(tmp))
    plan = draft_plan(part, geo, draft_routing(part, geo, demo_shop()))
    dwg = draft_drawing(part, str(step), geo, plan, str(tmp), notes=meta.get("notes"))
    return geo, plan, dwg


@pytest.mark.parametrize("name", PARTS)
def test_sheet_limits_equal_plan_limits(tmp_path, name):
    geo, plan, dwg = _draft(name, tmp_path)
    rows = plan_limits(plan)
    assert rows, "the part's print requirements reach the plan"
    found = tol01(lint(dwg.svg_path, meta={"tolerances": rows}, drawing=dwg, geometry=geo))
    assert not found, [v.message for v in found]
    # the check can fail: a plan limit the sheet does not show is caught
    bad = [dict(rows[0], plus=round(rows[0]["plus"] + 0.017, 4))]
    assert tol01(lint(dwg.svg_path, meta={"tolerances": bad}, drawing=dwg, geometry=geo))


@pytest.mark.parametrize("name", PARTS)
def test_plan_true_positions_are_frames(tmp_path, name):
    """A true-position row of the plan is a feature control frame with its zone and
    datums on the feature's callout, never a note with a plus/minus suffix."""
    geo, plan, dwg = _draft(name, tmp_path)
    pos = [c for c in plan.characteristics if c.kind == "position" and c.nominal == 0 and c.datum_refs]
    assert pos
    by_id = {d.characteristic_id: d for d in dwg.dimensions}
    for c in pos:
        d = by_id[c.id]
        zone = ("Ø" if c.zone == "diameter" else "") + f"{c.plus + c.minus:g}"
        assert d.view != "notes" and "⌖" in d.text and zone in d.text, (c.description, d.text)
        assert all(f"│ {L} │" in d.text or d.text.rstrip().endswith(f"│ {L} │") for L in c.datum_refs), d.text
    assert not any(d.view == "notes" and "/-0)" in d.text for d in dwg.dimensions)
