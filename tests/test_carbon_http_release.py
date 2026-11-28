"""Full release and re-release against the Carbon mock over real HTTP."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from mfgr.carbon.http_backend import (CarbonApiError, CarbonConfigError, CreatePartArgs,  # noqa: E402
                                      HttpBackend, TokenBucket, sampling_to_carbon, to_minutes)
from mfgr.carbon.queue import ReleaseQueue, release_via_queue  # noqa: E402
from mfgr.model import SamplingRule  # noqa: E402
from testbench.carbon_mock.app import MockConfig  # noqa: E402
from testbench.carbon_mock.fixtures import draft, shop  # noqa: E402
from testbench.carbon_mock.harness import fast_backend  # noqa: E402
from testbench.carbon_mock.server import serve  # noqa: E402


@pytest.fixture
def srv():
    with serve(MockConfig(window_s=1.0)) as s:
        yield s


@pytest.fixture
def q(tmp_path):
    return ReleaseQueue(str(tmp_path / "q.sqlite"))


def test_full_release(srv, q):
    d = draft("TP-1001")
    with fast_backend(srv) as be:
        r = release_via_queue(q, be, d, shop())
    assert r.ok, (r.error, r.readback_diff)
    assert r.readback_diff == []
    assert r.carbon_item_id and r.carbon_make_method_id and r.carbon_inspection_plan_id
    assert len(r.carbon_operation_ids) == len(d.routing.operations)
    assert r.calls > 0
    assert srv.state.problems(srv.company) == []
    c = srv.state.counts(srv.company, "TP-1001")
    assert c == {"items": 1, "make_methods": 1, "drafts": 0, "operations": 6, "plans": 1, "features": 5}
    co = srv.state.company(srv.company)
    mm = co.methods[r.carbon_make_method_id]
    assert mm["status"] == "Active"
    ops = sorted((o for o in co.ops.values() if o["makeMethodId"] == mm["id"]), key=lambda o: o["order"])
    assert [o["operationType"] for o in ops] == ["Process", "Process", "Process", "Process", "Inspection",
                                                 "Outside Processing"]
    assert ops[4]["inspectionDocumentId"] == r.carbon_inspection_plan_id
    assert ops[1]["setupUnit"] == "Total Minutes" and ops[1]["setupTime"] == 35.0
    feats = [f for f in co.features.values() if f["inspectionDocumentId"] == r.carbon_inspection_plan_id]
    by = {f["label"]: f for f in feats}
    assert by["C001"]["samplingPlanType"] == "All"
    assert by["C003"]["samplingPlanType"] == "Percentage" and by["C003"]["samplingPercentage"] == 20.0
    assert by["C004"]["samplingPlanType"] == "AQL" and by["C004"]["samplingInspectionLevel"] == "II"
    assert by["C001"]["gaugeTypeId"] is not None
    assert by["C005"]["gaugeTypeId"] is None  # "protractor" is not a gauge type in this Carbon
    assert any("protractor" in w for w in be.warnings)
    st = q.latest_for_draft(d.id)
    assert st.state == "done" and st.label == "done" and st.result.ok


def test_rerelease_unchanged_makes_no_writes(srv, q):
    d = draft("TP-1002")
    with fast_backend(srv) as be:
        assert release_via_queue(q, be, d, shop()).ok
        before = dict(srv.mock.state.applied)
        r2 = release_via_queue(q, be, d, shop())
    assert r2.ok
    after = srv.mock.state.applied
    writes = {k: after.get(k, 0) - before.get(k, 0) for k in after
              if not k.split("/")[1].startswith("get") and after.get(k, 0) != before.get(k, 0)}
    assert writes == {}
    st = q.latest_for_draft(d.id)
    assert st.unchanged and st.label == "done (no changes)"
    assert srv.state.counts(srv.company, "TP-1002")["make_methods"] == 1


def test_rerelease_changed_no_duplicates(srv, q):
    with fast_backend(srv) as be:
        for v in range(4):
            d = draft("TP-1003", variant=v)
            r = release_via_queue(q, be, d, shop())
            assert r.ok, (v, r.error, r.readback_diff)
        # fewer ops and characteristics on the last one
        d = draft("TP-1003", variant=9, n_ops=4, n_chars=3)
        r = release_via_queue(q, be, d, shop())
        assert r.ok, r.readback_diff
    assert srv.state.problems(srv.company) == []
    c = srv.state.counts(srv.company, "TP-1003")
    assert c["items"] == 1 and c["drafts"] == 0 and c["make_methods"] == 5
    co = srv.state.company(srv.company)
    active = [m for m in co.methods.values() if m["status"] == "Active"]
    assert len(active) == 1
    assert sum(o["makeMethodId"] == active[0]["id"] for o in co.ops.values()) == 4
    plan = [x for x in co.docs.values() if x["status"] == "Active"]
    assert len(plan) == 1
    assert sorted(f["label"] for f in co.features.values() if f["inspectionDocumentId"] == plan[0]["id"]) \
        == ["C001", "C002", "C003"]


def test_new_revision_reuses_part(srv, q):
    with fast_backend(srv) as be:
        assert release_via_queue(q, be, draft("TP-1004", "A"), shop()).ok
        r = release_via_queue(q, be, draft("TP-1004", "B", variant=2), shop())
        assert r.ok, r.readback_diff
    co = srv.state.company(srv.company)
    items = [i for i in co.items.values() if i["readableId"] == "TP-1004"]
    assert sorted(i["revision"] for i in items) == ["A", "B"]
    assert len(co.parts) == 1
    assert srv.state.problems(srv.company) == []


def test_missing_shop_records_named(srv, q):
    s = shop()
    s.work_centers[0].name = "Waterjet 9"
    with fast_backend(srv) as be:
        r = release_via_queue(q, be, draft("TP-1005"), s)
    assert not r.ok
    assert "Waterjet 9" in r.error and "CarbonConfigError" in r.error
    assert q.latest_for_draft("d-TP-1005-A").label.startswith("failed: ")


def test_create_resources_when_allowed(tmp_path):
    with serve(MockConfig(window_s=1.0), seed_shop=False) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"))
        with fast_backend(srv, allow_create_resources=True) as be:
            r = release_via_queue(q, be, draft("TP-1006"), shop())
            assert r.ok, (r.error, r.readback_diff)
            n = len(srv.state.company(srv.company).work_centers)
            assert release_via_queue(q, be, draft("TP-1007"), shop()).ok
        assert len(srv.state.company(srv.company).work_centers) == n == 6
        assert len(srv.state.company(srv.company).processes) == 6


def test_errors_name_the_call(srv):
    with fast_backend(srv) as be:
        with pytest.raises(CarbonApiError) as ei:
            be.call("items/createPart", CreatePartArgs(
                id="TP-X", revision="A", name="x", replenishmentSystem="Make", defaultMethodType="Make to Order",
                itemTrackingType="Inventory", unitOfMeasureCode="EA"))
            be.call("items/createPart", CreatePartArgs(
                id="TP-X", revision="A", name="x", replenishmentSystem="Make", defaultMethodType="Make to Order",
                itemTrackingType="Inventory", unitOfMeasureCode="EA"))
        assert ei.value.status == 409 and ei.value.category == "conflict"
        assert "items/createPart" in str(ei.value)
        with pytest.raises(CarbonConfigError):
            be.call("items/notAnOperation")
    bad = HttpBackend(srv.url, api_key="crbn_wrong")
    with pytest.raises(CarbonApiError) as ei:
        bad.call("resources/getProcessesList")
    assert ei.value.status == 401 and "resources/getProcessesList" in str(ei.value)


def test_mock_rejects_missing_required_fields(srv):
    import httpx
    r = httpx.post(f"{srv.url}/api/v1/items/createPart", json={"args": {"id": "TP-Y"}},
                   headers={"Authorization": f"Bearer {srv.key}"})
    assert r.status_code == 400
    paths = {tuple(i["path"]) for i in r.json()["data"]["issues"]}
    assert ("revision",) in paths and ("unitOfMeasureCode",) in paths


def test_unit_helpers():
    assert to_minutes(1.5, "Hours/Piece", "Total Hours") == 90
    assert to_minutes(30, "Pieces/Hour", "Total Hours") == 2
    assert to_minutes(None, None, "Total Hours") == 0
    assert to_minutes(2, None, "Total Hours") == 120
    assert sampling_to_carbon(SamplingRule(kind="every_n", n=4))["samplingPercentage"] == 25.0
    assert sampling_to_carbon(SamplingRule(kind="first_last"))["samplingSampleSize"] == 2


def test_token_bucket_window_bound():
    t = [0.0]
    b = TokenBucket(18, 60, 1, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    stamps = []
    for _ in range(200):
        b.acquire()
        stamps.append(t[0])
    j = 0
    for i, s in enumerate(stamps):  # any 60 s window holds at most 19 (capacity + rate)
        while stamps[j] <= s - 60:
            j += 1
        assert i - j + 1 <= 19
    b.pause(30)
    start = t[0]
    b.acquire()
    assert t[0] - start >= 30
