import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from testbench import metrics as M  # noqa: E402
from testbench.synth import FAMILY_ORDER, generate_one, load_truths  # noqa: E402


pytestmark = pytest.mark.timeout(60, method="thread")


def _truth(tmp_path, i=0):
    return generate_one(i, 3, tmp_path)


def test_features_perfect_and_missing(tmp_path):
    t = _truth(tmp_path)
    geo = {"features": [dict(f, params=dict(f["params"], cbore_diameter=f["params"].get("cb_diameter")))
                        for f in t["features"]], "stock": "plate", "is_sheet_metal": False}
    s = M.score_features(t, geo)
    assert s["recall"] == 1.0 and s["precision"] == 1.0
    geo["features"] = geo["features"][1:] + [{"kind": "through_hole", "params": {"diameter": 99.0}}]
    s = M.score_features(t, geo)
    assert s["recall"] < 1.0 and s["precision"] < 1.0 and s["missed"] and s["extra"]


def test_routing_escape_and_sequence(tmp_path):
    t = _truth(tmp_path)
    rows = [{"seq": o["seq"], "kind": o["kind"], "description": o["description"], "ready": True,
             "setup_min": 10, "run_min": 1, "machine_min": 1} for o in t["operations_expected"]]
    qs = ["material?"] if "material" in t["expected_questions"] else []
    qs += ["finish?"] if "finish" in t["expected_questions"] else []
    s = M.score_routing(t, rows, qs)
    assert s["sequence_match"] and not s["escapes"] and not s["missing_questions"]
    rows.append({"seq": 999, "kind": "lathe", "description": "Turn", "ready": True, "setup_min": 1, "run_min": 1,
                 "machine_min": 1})
    s = M.score_routing(t, rows, qs)
    assert not s["sequence_match"] and len(s["escapes"]) == 1


def test_inspection_coverage_and_escape(tmp_path):
    t = _truth(tmp_path)
    ok = {"score": 1, "ready": True}
    chars = [{"id": f"C{i}", "description": c["description"], "nominal": c["nominal"], "unit": c["unit"],
              "confidence": ok} for i, c in enumerate(t["characteristics_expected"])]
    s = M.score_inspection(t, {"characteristics": chars})
    assert s["coverage"] == 1.0 and not s["escapes"]
    chars.append({"id": "CX", "description": "bogus", "nominal": 1234.5, "unit": "mm", "confidence": ok})
    assert len(M.score_inspection(t, {"characteristics": chars})["escapes"]) == 1


def test_reference_minutes_positive(tmp_path):
    for i in range(len(FAMILY_ORDER)):
        t = generate_one(i, 3, tmp_path)
        assert M.reference_minutes(t)["per_part_min"] > 0


# thread method: fails even if the main thread is stuck in a C call or a pool join
@pytest.mark.timeout(150, method="thread")
def test_e2e_mock_release_and_gallery(tmp_path):
    from testbench.e2e import main

    synth = tmp_path / "synth"
    for i in range(len(FAMILY_ORDER)):
        generate_one(i, 5, synth)
    run = tmp_path / "run"
    rc = main(["--parts", str(synth), "--out", str(run), "--workers", "2", "--kill-mid-release", "--dup-webhooks",
               "--history", "synthetic", "--history-parts", "20", "--deadline-s", "110"])
    s = json.loads((run / "e2e_summary.json").read_text())
    assert s["n"] == len(FAMILY_ORDER)
    res = [json.loads(p.read_text()) for p in (run / "results").glob("*.json")]
    assert len(res) == len(FAMILY_ORDER)
    print("\nSUMMARY", json.dumps({k: v for k, v in s.items() if k not in ("time_rel_error",)}, indent=1))
    for r in res:
        print(r["part_id"], r["verdict"]["status"], r["verdict"]["chips"], r.get("errors"), r.get("escapes"),
              (r.get("release") or {}).get("error"))
    html = (run / "gallery" / "index.html").read_text(encoding="utf-8")
    assert "Testbench results" in html and len(list((run / "gallery" / "assets" / "thumbs").glob("*.png"))) == 7
    released = [r for r in res if r.get("release")]
    for r in released:
        assert r["release"]["ok"], r["release"]
        assert r["verdict"]["chips"]["no_duplicates"], r["release"]
    assert all(r["webhooks"]["ok"] for r in res if "webhooks" in r)
    st = json.loads((run / "testbench_status.json").read_text())
    assert st["parts"] == len(FAMILY_ORDER) and {"passed", "escaped_errors", "flagged", "timing"} <= set(st)
    assert rc in (0, 1)
    assert load_truths(synth)
