"""Carbon mapping helpers and the release diff's extra checks (no Carbon needed)."""

from __future__ import annotations

import math

import pytest

from mfgr.carbon.mapping import (
    STOCK_FLAG, CarbonMapping, approval_record, content_hash, load_mapping, mapping_fingerprint, stock_quantity,
    stock_spec, stock_tag,
)
from mfgr.carbon.release import _extras_diff
from mfgr.model import StockKind

from test_carbon_db_release import SHOP, make_draft


def test_mapping_defaults_create_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("MFGR_CARBON_MAPPING", raising=False)
    m = load_mapping()
    assert m.create_missing is False and m.work_centers == {} and m.location_id is None
    p = tmp_path / "map.json"
    p.write_text('{"location_id": "loc_1", "work_centers": {"VMC-01": "wc_9"}, '
                 '"outside": {"OSP-ANOD": {"supplier_process_id": "sp_1", "unit_cost": 4.5}}}')
    monkeypatch.setenv("MFGR_CARBON_MAPPING", str(p))
    m = load_mapping()
    assert m.work_centers["VMC-01"] == "wc_9" and m.outside["OSP-ANOD"].unit_cost == 4.5
    with pytest.raises(ValueError):
        CarbonMapping.model_validate({"work_center": {}})  # a typo is refused, not ignored


def test_stock_spec_and_quantity_per_unit():
    d = make_draft("U-1")  # plate 110 x 60 x 25, AL6061 at 2.70 g/cm3
    spec, flag = stock_spec(d, SHOP)
    assert flag is None and spec["material_code"] == "AL6061" and spec["size_mm"] == [110.0, 60.0, 25.0]
    assert spec["mass_kg"] == pytest.approx(110 * 60 * 25 / 1000 * 2.70 / 1000, abs=1e-4)
    assert stock_quantity(spec, "EA") == 1.0
    assert stock_quantity(spec, "mm") == 110.0
    assert stock_quantity(spec, "FT") == pytest.approx(110 / 304.8, abs=1e-4)
    assert stock_quantity(spec, "KG") == spec["mass_kg"]
    assert stock_quantity(spec, "BOX") is None  # never guessed


def test_round_bar_mass_and_unknown_material():
    d = make_draft("U-2")
    d = d.model_copy(update={"geometry": d.geometry.model_copy(
        update={"stock": StockKind.bar_round, "stock_size_mm": (200.0, 40.0, 40.0)})})
    spec, _ = stock_spec(d, SHOP)
    assert spec["mass_kg"] == pytest.approx(math.pi / 4 * 40 * 40 * 200 / 1000 * 2.70 / 1000, abs=1e-4)
    odd = d.model_copy(update={"part": d.part.model_copy(update={"material": "unobtainium"})})
    spec, flag = stock_spec(odd, SHOP)
    assert spec is None and flag.startswith(STOCK_FLAG)


def test_content_hash_ignores_paths_and_tracks_content():
    a = make_draft("U-3")
    moved = a.model_copy(update={"part": a.part.model_copy(update={"step_path": "/elsewhere/x.step"})})
    assert content_hash(a) == content_hash(moved)
    ops = list(a.routing.operations)
    ops[0] = ops[0].model_copy(update={"setup_min": ops[0].setup_min + 1})
    changed = a.model_copy(update={"routing": a.routing.model_copy(update={"operations": ops})})
    assert content_hash(a) != content_hash(changed)
    rec = approval_record(a)
    assert rec["approved_by"] == a.approved_by and len(rec["content_hash"]) == 64


def _rb(draft, **over):
    """A read-back carrying the DB backend's extra keys, consistent with ``draft``."""
    spec, _ = stock_spec(draft, SHOP)
    rb = {"operations": [], "approval": approval_record(draft), "flags": [],
          "materials": [{"quantity": 1.0, "mfgr": stock_tag(spec)}], "documents": {}}
    rb.update(over)
    return rb


def _extras(draft, rb, documents=None):
    return _extras_diff(draft, rb, SHOP, documents)


def test_diff_checks_approval_stock_line_osp_and_documents():
    d = make_draft("U-4")
    assert _extras(d, _rb(d)) == []
    other = d.model_copy(update={"approved_by": "someone else"})
    assert any(x.startswith("approval record") for x in _extras(other, _rb(d)))
    assert "no stock line and no flag saying why" in _extras(d, _rb(d, materials=[]))
    assert _extras(d, _rb(d, materials=[], flags=[f"{STOCK_FLAG} material AL6061 is not mapped"])) == []
    osp = {"seq": 35, "operation_type": "Outside Processing", "lead_time_days": 0, "supplier_process_id": None,
           "unit_cost": None}
    probs = _extras(d, _rb(d, operations=[osp]))
    assert any("lead time written as 0" in x for x in probs)
    assert any("incomplete and not flagged" in x for x in probs)
    flagged = dict(osp, lead_time_days=None)
    assert not [x for x in _extras(d, _rb(d, operations=[flagged],
                                          flags=["op 35 outside processing (T-OSP): no supplier process mapped"]))
                if "outside" in x]
    assert any("document a.pdf" in x for x in _extras(d, _rb(d, documents={}), {"a.pdf": 10}))
    assert not [x for x in _extras(d, _rb(d, documents={"a.pdf": 10}), {"a.pdf": 10}) if "document" in x]


def test_a_mapping_change_makes_the_released_version_stale():
    d = make_draft("U-6")
    before = CarbonMapping()
    after = CarbonMapping(materials={"AL6061": "AL6061-PLATE"},
                          outside={"T-OSP": {"supplier_process_id": "sp_1"}})
    rb = _rb(d, mapping=mapping_fingerprint(before, d, SHOP))
    assert _extras_diff(d, rb, SHOP, None, before) == []
    assert any("Carbon mapping" in x for x in _extras_diff(d, rb, SHOP, None, after))
    assert mapping_fingerprint(after, d, SHOP)["outside"]["T-OSP"]["supplier_process_id"] == "sp_1"


def test_backends_without_extras_are_not_held_to_them():
    d = make_draft("U-5")
    assert _extras(d, {"operations": []}) == []  # InMemoryBackend / HttpBackend read-back shape
