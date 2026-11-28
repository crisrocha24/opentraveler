import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from testbench.synth import FAMILY_ORDER, generate_one  # noqa: E402
from testbench.synth.validate import validate_part  # noqa: E402

# thread method: a hung OCCT call or pool join fails the test instead of the suite
pytestmark = pytest.mark.timeout(60, method="thread")


@pytest.mark.parametrize("index", range(2 * len(FAMILY_ORDER)))
def test_generated_part_matches_its_truth(tmp_path, index):
    truth = generate_one(index, 7, tmp_path)
    v = validate_part(str(tmp_path / "parts" / truth["step_file"]), truth)
    bad = [c for c in v["checks"] if not c["ok"]]
    assert v["ok"], (truth["part_id"], v.get("error"), bad)


def test_truth_is_reproducible(tmp_path):
    a = generate_one(3, 11, tmp_path / "a")
    b = generate_one(3, 11, tmp_path / "b")
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    c = generate_one(3, 12, tmp_path / "c")
    assert c["params"] != a["params"] or c["part_input"] != a["part_input"]


def test_truth_shape(tmp_path):
    t = generate_one(0, 1, tmp_path)
    assert t["schema"] == "mfgr-testbench-truth/1"
    assert t["characteristic_count"] == len(t["characteristics_expected"]) >= 3
    kinds = [o["kind"] for o in t["operations_expected"]]
    assert kinds[0] == "saw" and kinds[-2:] == ["inspect", "pack"]
    assert {d["label"] for d in t["drawing_required_dims"]} >= {"Overall length X", "Overall width Y"}


def test_cli_pool_spawn(tmp_path, monkeypatch):
    """The generator's process pool (spawn) finishes and validates 4 parts."""
    from testbench.synth.cli import main

    monkeypatch.setenv("MFGR_TB_DEADLINE_S", "50")
    main(["--n", "4", "--seed", "2", "--out", str(tmp_path), "--validate", "--workers", "2"])
    s = json.loads((tmp_path / "synth_summary.json").read_text())
    assert s["n"] == 4 and s["ok"] == 4
