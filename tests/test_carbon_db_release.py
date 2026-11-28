"""Release into the live self-hosted Carbon test instance (testbench/carbon).

Runs on jeranaias: ``bash scripts/jtest.sh carbon-db tests/test_carbon_db_release.py -s``.
Skips cleanly when the instance is not reachable.

Connection: ``CARBON_DSN`` (and optional ``CARBON_COMPANY_ID`` / ``CARBON_USER_ID``)
from the environment, else from ``~/.mfgr-carbon/.env`` that ``testbench/carbon/up.sh``
writes (or a gitignored ``testbench/carbon/.env``).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

import pytest

from mfgr.model import (
    BBox, Characteristic, Confidence, Draft, DraftStatus, Drawing, InspectionPlan, Material,
    Operation, PartGeometry, PartInput, Routing, SamplingRule, ShopConfig, StockKind, Vec3, WorkCenter,
)

ROOT = Path(__file__).resolve().parents[1]
RUN = uuid.uuid4().hex[:6].upper()  # unique part numbers per test run


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.startswith("CARBON_")}
    state = Path(os.environ.get("MFGR_CARBON_STATE", Path.home() / ".mfgr-carbon"))
    for f in (state / ".env", ROOT / "testbench" / "carbon" / ".env"):
        if "CARBON_DSN" in env or not f.exists():
            continue
        for line in f.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"'))
    return env


@pytest.fixture(scope="module")
def backend():
    env = _env()
    dsn = env.get("CARBON_DSN")
    if not dsn:
        pytest.skip("Carbon test instance not configured (no CARBON_DSN / testbench/carbon/.env)")
    from mfgr.carbon.db_backend import connect

    try:
        c = connect(dsn, timeout=5)
        try:
            ok = c.run("SELECT to_regclass('public.\"makeMethod\"') IS NOT NULL")[0][0]
        finally:
            c.close()
    except Exception as e:
        pytest.skip(f"Carbon Postgres not reachable: {e}")
    if not ok:
        pytest.skip("Carbon migrations not applied on this database")
    from mfgr.carbon.db_backend import CarbonReleaseError, DbBackend

    try:
        b = DbBackend(dsn, env.get("CARBON_COMPANY_ID") or None, env.get("CARBON_USER_ID") or None)
    except CarbonReleaseError as e:  # no company onboarded yet
        pytest.skip(f"Carbon instance has no usable company/user: {e}")
    yield b
    b.close()


# ---------- a small hand-built shop and draft ----------

def _wc(id_, name, pid, pname, kind, labor=55.0, machine=0.0, setup=15.0):
    return WorkCenter(id=id_, name=name, process_id=pid, process_name=pname, kind=kind,
                      max_envelope_mm=(1000.0, 500.0, 500.0), labor_rate_per_hr=labor,
                      machine_rate_per_hr=machine, default_setup_min=setup)


SHOP = ShopConfig(
    name="Test job shop",
    work_centers=[
        _wc("T-SAW", "Test Saw", "T-P-SAW", "Test Sawing", "saw", 45.0, 10.0, 5.0),
        _wc("T-VMC", "Test VMC", "T-P-MILL", "Test Milling", "mill_3ax", 65.0, 85.0, 30.0),
        _wc("T-DEB", "Test Deburr", "T-P-DEB", "Test Deburr", "deburr", 40.0),
        _wc("T-INS", "Test Inspect", "T-P-INS", "Test Inspection", "inspect", 60.0),
    ],
    materials=[Material(code="AL6061", name="6061-T6", density_g_cm3=2.70, machinability=1.0)],
)

CONF = Confidence(score=0.95, ready=True)


def _op(seq, wc, desc, setup, run, mach, chars=()):
    pid = next(w.process_id for w in SHOP.work_centers if w.id == wc)
    return Operation(seq=seq, work_center_id=wc, process_id=pid, description=desc, setup_min=setup,
                     run_min_per_part=run, machine_min_per_part=mach,
                     inspection_characteristic_ids=list(chars), confidence=CONF)


ROUTING_A = [
    _op(10, "T-SAW", "Saw blank 110 x 60 x 25", 5.0, 1.5, 1.5),
    _op(20, "T-VMC", "Mill op 1: face, profile, drill 4x 6.6", 30.0, 4.25, 3.8),
    _op(30, "T-DEB", "Deburr all edges", 0.0, 1.0, 0.0),
    _op(40, "T-INS", "Inspect per plan", 5.0, 2.0, 0.0, ["C001", "C002", "C003"]),
]
ROUTING_B = [
    _op(10, "T-SAW", "Saw blank 110 x 60 x 25", 5.0, 1.5, 1.5),
    _op(20, "T-VMC", "Mill op 1: face, profile", 30.0, 3.0, 2.6),
    _op(25, "T-VMC", "Mill op 2: drill 4x 6.6, chamfer", 20.0, 1.75, 1.5),
    _op(40, "T-INS", "Final inspect per plan", 5.0, 2.5, 0.0, ["C001", "C002"]),
]

CHARS_A = [
    Characteristic(id="C001", description="Length 100.00", nominal=100.0, plus=0.1, minus=0.1,
                   gauge="caliper", sampling=SamplingRule(kind="first_last"), confidence=CONF),
    Characteristic(id="C002", description="Hole dia 6.60", nominal=6.6, plus=0.05, minus=0.0,
                   gauge="pin gauge", sampling=SamplingRule(kind="every_n", n=5), confidence=CONF),
    Characteristic(id="C003", description="Chamfer angle 45", nominal=45.0, plus=1.0, minus=1.0, unit="deg",
                   gauge="CMM", sampling=SamplingRule(kind="aql", aql=1.0), confidence=CONF),
]
CHARS_B = [
    CHARS_A[0].model_copy(update={"plus": 0.05, "minus": 0.05, "sampling": SamplingRule(kind="all")}),
    CHARS_A[1],
]


def make_draft(pn: str, ops=ROUTING_A, chars=CHARS_A, rev="A") -> Draft:
    part = PartInput(part_number=pn, revision=rev, description=f"Test bracket {pn}", material="AL6061",
                     quantity=25, step_path="testbench/parts/bracket.step")
    geo = PartGeometry(source_file=part.step_path,
                       bbox=BBox(min=Vec3(x=0, y=0, z=0), max=Vec3(x=100, y=50, z=20)),
                       volume_mm3=80000.0, surface_area_mm2=17000.0, face_count=30, is_rotational=False,
                       is_sheet_metal=False, stock=StockKind.plate, stock_size_mm=(110.0, 60.0, 25.0),
                       removed_volume_mm3=85000.0, features=[])
    drawing = Drawing(part_number=pn, revision=rev, views=["front", "top"], dimensions=[],
                      svg_path="d.svg", pdf_path="d.pdf", dxf_path="d.dxf", confidence=CONF)
    return Draft(id=f"draft-{pn}", part=part, geometry=geo,
                 routing=Routing(part_number=pn, revision=rev, operations=list(ops)),
                 inspection=InspectionPlan(part_number=pn, revision=rev, characteristics=list(chars)),
                 drawing=drawing, status=DraftStatus.approved)


# ---------- row counting straight from Carbon's tables ----------

def counts(b, item_id: str) -> dict[str, int]:
    q = b._q
    with b.tx():
        return {
            "items": q('SELECT count(*) AS n FROM "item" i JOIN "item" j ON j."readableId" = i."readableId" '
                       'AND j."revision" = i."revision" AND j."companyId" = i."companyId" AND j."type" = i."type" '
                       'WHERE i."id" = %s', (item_id,))[0]["n"],
            "methods": q('SELECT count(*) AS n FROM "makeMethod" WHERE "itemId" = %s', (item_id,))[0]["n"],
            "active_methods": q('SELECT count(*) AS n FROM "makeMethod" WHERE "itemId" = %s '
                                'AND "status" = \'Active\'', (item_id,))[0]["n"],
            "operations": q('SELECT count(*) AS n FROM "methodOperation" o JOIN "makeMethod" m '
                            'ON m."id" = o."makeMethodId" WHERE m."itemId" = %s', (item_id,))[0]["n"],
            "plans": q('SELECT count(*) AS n FROM "inspectionDocument" WHERE "partId" = %s', (item_id,))[0]["n"],
            "active_plans": q('SELECT count(*) AS n FROM "inspectionDocument" WHERE "partId" = %s '
                              'AND "status" = \'Active\'', (item_id,))[0]["n"],
            "features": q('SELECT count(*) AS n FROM "inspectionFeature" f JOIN "inspectionDocument" d '
                          'ON d."id" = f."inspectionDocumentId" WHERE d."partId" = %s', (item_id,))[0]["n"],
            "work_centers": q('SELECT count(*) AS n FROM "workCenter" WHERE "companyId" = %s '
                              "AND \"customFields\"->'mfgr'->>'id' LIKE 'T-%%'", (b.company_id,))[0]["n"],
            "processes": q('SELECT count(*) AS n FROM "process" WHERE "companyId" = %s '
                           "AND \"customFields\"->'mfgr'->>'id' LIKE 'T-P-%%'", (b.company_id,))[0]["n"],
        }


def _release(draft, b):
    from mfgr.carbon.release import release

    return release(draft, b, shop=SHOP)


# ---------- tests ----------

def test_release_creates_active_records_and_empty_diff(backend):
    r = _release(make_draft(f"TB-{RUN}-001"), backend)
    assert r.ok, (r.error, r.readback_diff)
    assert r.readback_diff == []
    assert len(r.carbon_operation_ids) == len(ROUTING_A)
    rb = backend.read_back(r.carbon_item_id)
    assert rb["make_method_id"] == r.carbon_make_method_id
    assert [o["seq"] for o in rb["operations"]] == [10, 20, 30, 40]
    assert [o["mfgr_work_center_id"] for o in rb["operations"]] == ["T-SAW", "T-VMC", "T-DEB", "T-INS"]
    assert rb["operations"][3]["operation_type"] == "Inspection"
    assert rb["operations"][3]["inspection_document_id"] == r.carbon_inspection_plan_id
    assert [c["id"] for c in rb["characteristics"]] == ["C001", "C002", "C003"]
    # Gauges reuse Carbon's existing gauge types by name, case-insensitively ("Pin Gauge").
    assert [c["gauge"].lower() for c in rb["characteristics"]] == ["caliper", "pin gauge", "cmm"]
    assert rb["characteristics"][0]["sampling"]["samplingPlanType"] == "First"
    assert rb["characteristics"][1]["sampling"]["samplingPercentage"] == pytest.approx(20.0)
    json.dumps(rb)  # the queue stores read-backs as JSON
    c = counts(backend, r.carbon_item_id)
    assert c["items"] == 1 and c["active_methods"] == 1 and c["active_plans"] == 1
    assert c["work_centers"] == 4 and c["processes"] == 4


def test_rerelease_is_a_no_op_with_no_duplicates(backend):
    d = make_draft(f"TB-{RUN}-002")
    r1 = _release(d, backend)
    assert r1.ok, (r1.error, r1.readback_diff)
    c1 = counts(backend, r1.carbon_item_id)
    r2 = _release(d, backend)
    assert r2.ok, (r2.error, r2.readback_diff)
    assert counts(backend, r1.carbon_item_id) == c1
    assert (r2.carbon_item_id, r2.carbon_make_method_id, r2.carbon_operation_ids, r2.carbon_inspection_plan_id) == (
        r1.carbon_item_id, r1.carbon_make_method_id, r1.carbon_operation_ids, r1.carbon_inspection_plan_id)
    assert c1["methods"] == 1 and c1["operations"] == len(ROUTING_A) and c1["features"] == len(CHARS_A)


def test_backend_steps_are_idempotent_on_a_draft(backend):
    """Each step twice against the same Draft version leaves the same rows and ids."""
    d = make_draft(f"TB-{RUN}-003")
    wc = backend.ensure_shop(SHOP)
    assert backend.ensure_shop(SHOP) == wc
    item = backend.upsert_part(d.part)
    assert backend.upsert_part(d.part) == item
    mm = backend.draft_make_method(item)
    assert backend.draft_make_method(item) == mm
    ops1 = backend.replace_operations(mm, ROUTING_A, wc)
    assert backend.replace_operations(mm, ROUTING_A, wc) == ops1
    p1 = backend.replace_inspection_plan(item, CHARS_A)
    assert backend.replace_inspection_plan(item, CHARS_A) == p1
    c = counts(backend, item)
    assert c["operations"] == len(ROUTING_A) and c["features"] == len(CHARS_A) and c["plans"] == 1


def test_changed_routing_replaces_the_old_one(backend):
    pn = f"TB-{RUN}-004"
    r1 = _release(make_draft(pn), backend)
    assert r1.ok, (r1.error, r1.readback_diff)
    r2 = _release(make_draft(pn, ROUTING_B, CHARS_B), backend)
    assert r2.ok, (r2.error, r2.readback_diff)
    assert r2.carbon_item_id == r1.carbon_item_id
    assert r2.carbon_make_method_id != r1.carbon_make_method_id  # new version, old one untouched
    rb = backend.read_back(r2.carbon_item_id)
    assert [o["seq"] for o in rb["operations"]] == [10, 20, 25, 40]
    assert [c["id"] for c in rb["characteristics"]] == ["C001", "C002"]
    assert rb["characteristics"][0]["plus"] == pytest.approx(0.05)
    assert rb["characteristics"][0]["sampling"]["samplingPlanType"] == "All"
    c = counts(backend, r2.carbon_item_id)
    assert c["methods"] == 2 and c["active_methods"] == 1
    assert c["plans"] == 2 and c["active_plans"] == 1
    with backend.tx():
        old = backend._q('SELECT "status" FROM "makeMethod" WHERE "id" = %s', (r1.carbon_make_method_id,))
        old_ops = backend._q('SELECT count(*) AS n FROM "methodOperation" WHERE "makeMethodId" = %s',
                             (r1.carbon_make_method_id,))
    assert old[0]["status"] == "Archived"
    assert old_ops[0]["n"] == len(ROUTING_A)  # archived version kept as it was released

    # Releasing B again changes nothing; releasing A again makes a third version.
    r3 = _release(make_draft(pn, ROUTING_B, CHARS_B), backend)
    assert r3.ok and counts(backend, r2.carbon_item_id) == c
    r4 = _release(make_draft(pn), backend)
    assert r4.ok, (r4.error, r4.readback_diff)
    assert counts(backend, r2.carbon_item_id)["methods"] == 3


def test_unapproved_draft_is_refused_and_writes_nothing(backend):
    d = make_draft(f"TB-{RUN}-005").model_copy(update={"status": DraftStatus.in_review})
    r = _release(d, backend)
    assert not r.ok and r.calls == 0 and "approved" in (r.error or "")


def test_100_releases(backend):
    """100 releases: new parts, identical re-releases and routing flips. Every one must read back exactly."""
    passed, failures = 0, []
    plan = []
    for i in range(100):
        pn = f"TB-{RUN}-L{i // 4:02d}"
        variant = (ROUTING_A, CHARS_A) if i % 4 in (0, 1) else (ROUTING_B, CHARS_B)
        plan.append((pn, *variant))
    items: dict[str, str] = {}
    times: list[float] = []
    t_all = time.perf_counter()
    for pn, ops, chars in plan:
        t0 = time.perf_counter()
        r = _release(make_draft(pn, ops, chars), backend)
        times.append(time.perf_counter() - t0)
        if r.ok and not r.readback_diff:
            passed += 1
            items[pn] = r.carbon_item_id
        else:
            failures.append((pn, r.error, r.readback_diff[:5]))
    total_s = time.perf_counter() - t_all
    times.sort()
    print(f"\nCARBON_DB_100: {passed}/100 releases passed")
    # One machine-readable line; docs/status/carbon_db.json is written from it.
    print("CARBON_DB_100_JSON " + json.dumps({
        "passed": passed, "total": len(plan), "seconds_total": round(total_s, 2),
        "ms_median": round(1000 * times[len(times) // 2], 1),
        "ms_p95": round(1000 * times[int(len(times) * 0.95) - 1], 1),
        "ms_max": round(1000 * times[-1], 1),
        "mix": "25 parts x (new, identical re-release, routing change, identical re-release)",
    }))
    assert passed == 100, failures[:5]
    # Each part: A, A (no-op), B, B (no-op) -> exactly 2 versions, one Active, no duplicate rows.
    for pn, item in items.items():
        c = counts(backend, item)
        assert c["items"] == 1 and c["methods"] == 2 and c["active_methods"] == 1, (pn, c)
        assert c["operations"] == len(ROUTING_A) + len(ROUTING_B), (pn, c)
        assert c["plans"] == 2 and c["active_plans"] == 1, (pn, c)


def test_queue_release_with_db_backend(backend, tmp_path):
    """The durable queue drives DbBackend the same way it drives HttpBackend."""
    from mfgr.carbon.queue import ReleaseQueue, release_via_queue

    q = ReleaseQueue(str(tmp_path / "q.sqlite"))
    d = make_draft(f"TB-{RUN}-006")
    r1 = release_via_queue(q, backend, d, SHOP)
    assert r1.ok, (r1.error, r1.readback_diff)
    c1 = counts(backend, r1.carbon_item_id)
    r2 = _release(d, backend)  # synchronous path sees it as already released
    assert r2.ok and counts(backend, r1.carbon_item_id) == c1
    assert r2.carbon_make_method_id == r1.carbon_make_method_id
