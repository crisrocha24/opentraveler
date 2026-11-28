"""scripts/gen_carbon_ops.py against the mock's OpenAPI spec."""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from mfgr.carbon.http_backend import REQUEST_MODELS  # noqa: E402
from testbench.carbon_mock.app import openapi_spec, validate, SPEC  # noqa: E402


def _gen():
    spec = importlib.util.spec_from_file_location("gen_carbon_ops", ROOT / "scripts" / "gen_carbon_ops.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_our_models_match_the_spec():
    assert _gen().check(openapi_spec()) == []


def test_drift_is_reported():
    gen = _gen()
    spec = copy.deepcopy(openapi_spec())
    args = spec["paths"]["/api/v1/items/createPart"]["post"]["requestBody"]["content"]["application/json"][
        "schema"]["properties"]["args"]
    del args["properties"]["lotSize"]
    args["required"].append("postingGroupId")
    args["properties"]["replenishmentSystem"]["enum"] = ["Buy"]
    del spec["paths"]["/api/v1/quality/getGaugeTypesList"]
    feats = spec["paths"]["/api/v1/quality/saveInspectionDocument"]["post"]["requestBody"]["content"][
        "application/json"]["schema"]["properties"]["args"]["properties"]["features"]
    del feats["properties"]["create"]["items"]["properties"]["samplingAql"]
    problems = "\n".join(gen.check(spec))
    assert "items/createPart: we send 'lotSize'" in problems
    assert "requires 'postingGroupId'" in problems
    assert "replenishmentSystem" in problems
    assert "quality/getGaugeTypesList: not in the spec" in problems
    assert "features.create: we send 'samplingAql'" in problems


def test_generated_models_load_and_agree(tmp_path):
    gen = _gen()
    out = tmp_path / "carbon_ops_gen.py"
    assert gen.main(["--spec", _write_spec(tmp_path), "--out", str(out), "--check"]) == 0
    spec = importlib.util.spec_from_file_location("carbon_ops_gen", out)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["carbon_ops_gen"] = mod
    spec.loader.exec_module(mod)
    assert set(mod.REQUEST_MODELS) == set(REQUEST_MODELS)
    m = mod.REQUEST_MODELS["items/createPart"]
    ok = m(id="P1", revision="A", name="n", replenishmentSystem="Make", defaultMethodType="Make to Order",
           itemTrackingType="Inventory", unitOfMeasureCode="EA")
    assert validate(SPEC["items/createPart"], ok.model_dump(exclude_none=True)) == []
    with pytest.raises(Exception):
        m(id="P1")  # required fields
    with pytest.raises(Exception):
        m(id="P1", revision="A", name="n", replenishmentSystem="Steal", defaultMethodType="Make to Order",
          itemTrackingType="Inventory", unitOfMeasureCode="EA")
    save = mod.REQUEST_MODELS["quality/saveInspectionDocument"]
    save(inspectionDocumentId="x", features={"create": [{"pageNumber": 1, "label": "C001", "id": "mfgr_abcdefgh"}]})
    with pytest.raises(Exception):
        save(inspectionDocumentId="x", features={"create": [{"pageNumber": 1, "label": "C001", "id": "bad id"}]})


def _write_spec(tmp_path) -> str:
    p = tmp_path / "openapi.json"
    p.write_text(json.dumps(openapi_spec()), encoding="utf-8")
    return str(p)


def test_manifest_names(tmp_path):
    gen = _gen()
    names = [op.replace("/", "_") for op in REQUEST_MODELS]
    m = tmp_path / "manifest.json"
    m.write_text(json.dumps({"tools": [{"name": n} for n in names[1:]]}), encoding="utf-8")
    assert gen.check_manifest(str(m)) == [f"{list(REQUEST_MODELS)[0]}: not in the tool manifest"]
    real = os.environ.get("CARBON_MANIFEST")
    if real and Path(real).exists():
        assert gen.check_manifest(real) == []


def test_live_spec_if_present():
    """Our request models against a live Carbon OpenAPI document (the self-hosted pin), when
    one is on this machine: $CARBON_OPENAPI, or the copy testbench/carbon/up.sh saves."""
    p = Path(os.environ.get("CARBON_OPENAPI") or Path.home() / "mfgr-runs" / "carbon-up" / "out" / "openapi.json")
    if not p.exists():
        pytest.skip("no live Carbon OpenAPI document on this machine")
    gen = _gen()
    assert gen.check(gen.load_spec(str(p))) == []


def test_mock_serves_spec():
    from testbench.carbon_mock.server import serve
    import httpx
    with serve() as srv:
        spec = httpx.get(f"{srv.url}/api/v1/openapi.json").json()
    assert _gen().check(spec) == []
