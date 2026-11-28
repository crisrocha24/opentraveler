"""Shop setup from CSV, history import from actuals and review edits."""

import json

import pytest

from mfgr.model import DraftStatus
from mfgr.shopio import (ShopCsvError, load_history, load_shop_csv, rows_from_actuals, rows_from_edits,
                         write_history)
from test_exports import SHOP, make_draft

WC = """id,name,kind,process_id,process_name,env_x_in,env_y_in,env_z_in,labor_rate_per_hr,machine_rate_per_hr,default_setup_min,spindle_kw,fixture_min
VF2,Haas VF-2,mill_3ax,MILL,CNC milling,30,16,20,42,65,45,22.4,20
SAW,Bandsaw,saw,SAW,Saw,12,12,1000,30,10,10,,
INSP,Inspection bench,inspect,INSP,Inspect,40,30,20,38,5,15,,
"""
MAT = """code,name,density_g_cm3,machinability
AL6061,6061-T6,2.70,1.0
SS304,304 stainless,8.0,0.35
"""


def test_shop_csv_inches_and_physics(tmp_path):
    shop = load_shop_csv(WC, MAT, "Test shop")
    vf2 = shop.work_centers[0]
    assert vf2.max_envelope_mm == pytest.approx((762.0, 406.4, 508.0))
    assert vf2.physics == {"spindle_kw": 22.4, "fixture_min": 20.0}
    assert shop.work_centers[1].physics is None
    assert [m.code for m in shop.materials] == ["AL6061", "SS304"]


def test_shop_csv_collects_every_problem():
    bad_wc = WC.replace("mill_3ax", "mill3").replace(",42,65,", ",forty,65,") + "VF2,dup,lathe,TURN,T,10,10,10,1,1,1,,\n"
    bad_mat = MAT + "TI,Ti-6Al-4V,0.16,20\n"
    with pytest.raises(ShopCsvError) as e:
        load_shop_csv(bad_wc, bad_mat)
    msg = "\n".join(e.value.problems)
    assert "kind 'mill3'" in msg and "'forty' is not a number" in msg
    assert "duplicate work center id 'VF2'" in msg and "give spindle_kw" in msg
    assert "lb/in3" in msg and "not a percent" in msg


def _features(d, shop):
    return {10: {"work_center_id": "SAW-01", "physics_setup_min": 9.0, "physics_run_min": 1.0, "quantity": 25},
            20: {"work_center_id": "VMC-01", "physics_setup_min": 55.0, "physics_run_min": 7.0, "quantity": 25}}


def test_history_from_actuals_joins_by_seq_and_work_center():
    d = make_draft(DraftStatus.released)
    csv_text = """part_number,revision,op_seq,work_center_id,actual_setup_min,actual_run_min,qty,date
P-1,B,20,VMC-01,70,8.5,10,2026-03-02
P-1,B,10,SAW-01,12,1.4,10,2026-03-01
P-1,B,20,VMC-02,70,9,10,2026-03-03
P-1,B,90,VMC-01,70,9,10,2026-03-03
P-9,A,10,SAW-01,12,1.4,10,2026-03-01
P-1,B,20,VMC-01,,,,
"""
    imp = rows_from_actuals(csv_text, {("P-1", "B"): d}, SHOP, features=_features)
    assert [r["work_center_id"] for r in imp.rows] == ["SAW-01", "VMC-01"]  # time-ordered
    vmc = imp.rows[1]
    assert vmc["actual_setup_min"] == 70 and vmc["actual_run_min"] == 8.5
    assert vmc["features"]["quantity"] == 10 and "work_center_id" not in vmc["features"]
    reasons = "\n".join(imp.skipped)
    assert "drafted at VMC-01, actual is at VMC-02" in reasons
    assert "no drafted op 90" in reasons and "no draft for P-9 rev A" in reasons
    assert "needs actual setup and run times" in reasons
    assert imp.summary().startswith("2 rows imported")


def test_history_total_run_and_hours():
    d = make_draft(DraftStatus.released)
    csv_text = "part_number,revision,op_seq,work_center_id,actual_setup_hr,actual_run_total_min,qty\nP-1,B,20,VMC-01,1.5,90,10\n"
    imp = rows_from_actuals(csv_text, {("P-1", "B"): d}, SHOP, features=_features)
    assert imp.rows[0]["actual_setup_min"] == 90 and imp.rows[0]["actual_run_min"] == 9


def test_edits_become_opt_in_rows(tmp_path):
    d = make_draft(DraftStatus.released)
    d = d.model_copy(update={"edits": [
        {"at": "t1", "by": "e", "field": "routing.operations[20].setup_min", "old": 60, "new": 50},
        {"at": "t2", "by": "e", "field": "routing.operations[20].setup_min", "old": 50, "new": 45},
        {"at": "t3", "by": "e", "field": "inspection.characteristics[C001].plus", "old": 0.1, "new": 0.2},
    ]})
    rows = rows_from_edits(d, SHOP, features=_features)
    assert len(rows) == 1 and rows[0]["actual_setup_min"] == 45 and rows[0]["actual_run_min"] == 8.0
    assert rows[0]["source"] == "engineer_edit"
    p = write_history(rows + [{"work_center_id": "SAW-01", "features": {}, "actual_setup_min": 1,
                               "actual_run_min": 1, "source": "actual"}], tmp_path / "h.jsonl")
    assert [r["source"] for r in load_history(p)] == ["actual"]
    assert len(load_history(p, include_edits=True)) == 2
    assert json.loads(p.read_text().splitlines()[0])["source"] == "engineer_edit"


def test_pipeline_reads_history_env(tmp_path, monkeypatch):
    from mfgr import pipeline

    p = write_history([{"work_center_id": "SAW-01", "features": {}, "actual_setup_min": 1, "actual_run_min": 1,
                        "source": "actual"}], tmp_path / "h.jsonl")
    monkeypatch.delenv("MFGR_HISTORY_FILE", raising=False)
    assert pipeline.load_history() is None
    monkeypatch.setenv("MFGR_HISTORY_FILE", str(p))
    assert len(pipeline.load_history()) == 1
