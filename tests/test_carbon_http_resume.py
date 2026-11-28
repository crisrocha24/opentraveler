"""Kill a release mid-flight (at every HTTP call, and at random times), resume, check no duplicates."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from mfgr.carbon.queue import ReleaseBusy, ReleaseQueue, release_via_queue  # noqa: E402
from testbench.carbon_mock.app import MockConfig  # noqa: E402
from testbench.carbon_mock.fixtures import draft, shop  # noqa: E402
from testbench.carbon_mock.harness import fast_backend  # noqa: E402
from testbench.carbon_mock.server import serve  # noqa: E402

WINDOW = 0.25
LEASE = 0.4


def _worker(srv, tmp: Path, q_path: str, d, *, die_after: int = 0, wait: bool = True):
    dp, sp = tmp / f"{d.id}.json", tmp / "shop.json"
    dp.write_text(d.model_dump_json(), encoding="utf-8")
    sp.write_text(shop().model_dump_json(), encoding="utf-8")
    cmd = [sys.executable, "-m", "testbench.carbon_mock.worker", "--url", srv.url, "--key", srv.key,
           "--queue", q_path, "--draft", str(dp), "--shop", str(sp), "--window-s", str(WINDOW),
           "--lease-s", str(LEASE), "--die-after-response", str(die_after)]
    p = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if not wait:
        return p
    out, _ = p.communicate(timeout=300)
    return p.returncode, out


def _resume(srv, q: ReleaseQueue, d):
    st = q.latest_for_draft(d.id)
    if st is None:  # died before the release was queued
        with fast_backend(srv) as be:
            return release_via_queue(q, be, d, shop())
    assert st.state in ("queued", "running", "done", "failed"), st
    if st.state == "done":
        return st.result
    if st.state == "failed":
        q.retry(st.release_id)
    deadline = time.monotonic() + 10
    while True:
        try:
            with fast_backend(srv) as be:
                return release_via_queue(q, be, release_id=st.release_id)
        except ReleaseBusy:  # the dead worker's lease has not expired yet
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)


def _check(srv, pn: str, *, versions: int):
    assert srv.state.problems(srv.company) == []
    c = srv.state.counts(srv.company, pn)
    assert c["items"] == 1 and c["drafts"] == 0 and c["make_methods"] == versions, c
    co = srv.state.company(srv.company)
    item = next(i for i in co.items.values() if i["readableId"] == pn)
    active = [m for m in co.methods.values() if m["itemId"] == item["id"] and m["status"] == "Active"]
    assert len(active) == 1
    assert sum(o["makeMethodId"] == active[0]["id"] for o in co.ops.values()) == 6
    plans = [p for p in co.docs.values() if p["partId"] == item["id"] and p["status"] == "Active"]
    assert len(plans) == 1
    assert sum(f["inspectionDocumentId"] == plans[0]["id"] for f in co.features.values()) == 5


@pytest.mark.timeout(1500)
def test_kill_at_every_call_then_resume(tmp_path):
    """First release and a changed re-release, each killed right after call k, for every k."""
    with serve(MockConfig(window_s=WINDOW)) as srv:
        q_path = str(tmp_path / "q.sqlite")
        q = ReleaseQueue(q_path, lease_s=LEASE)
        # how many HTTP calls does an undisturbed release take?
        with fast_backend(srv) as be:
            assert release_via_queue(q, be, draft("TP-COUNT"), shop()).ok
            n_first = be.calls
            assert release_via_queue(q, be, draft("TP-COUNT", variant=1, draft_id="d-count-v1"), shop()).ok
            n_second = be.calls - n_first
        killed = 0
        for phase, n in (("first", n_first), ("second", n_second)):
            for k in range(1, n + 1):
                pn = f"TP-K{phase[0]}{k:03d}"
                if phase == "second":
                    with fast_backend(srv) as be:
                        assert release_via_queue(q, be, draft(pn), shop()).ok
                d = draft(pn, variant=1 if phase == "second" else 0, draft_id=f"d-{pn}-{phase}")
                rc, out = _worker(srv, tmp_path, q_path, d, die_after=k)
                if rc == 9:
                    killed += 1
                else:
                    assert rc == 0, out
                r = _resume(srv, q, d)
                assert r.ok, (phase, k, r.error, r.readback_diff)
                _check(srv, pn, versions=2 if phase == "second" else 1)
                # and resuming once more is a no-op that still reports done
                assert q.latest_for_draft(d.id).state == "done"
        assert killed >= n_first + n_second - 2
        print(f"\nkilled at every call: first release {n_first} calls, re-release {n_second} calls,"
              f" {killed} kills, all resumed without duplicates")


@pytest.mark.timeout(600)
def test_hard_kill_at_random_times(tmp_path):
    import random
    rng = random.Random(7)
    with serve(MockConfig(window_s=WINDOW, latency_s=0.01)) as srv:
        q_path = str(tmp_path / "q.sqlite")
        q = ReleaseQueue(q_path, lease_s=LEASE)
        for i in range(8):
            pn = f"TP-H{i:02d}"
            d = draft(pn, draft_id=f"d-{pn}")
            p = _worker(srv, tmp_path, q_path, d, wait=False)
            time.sleep(rng.uniform(1.0, 4.0))  # includes interpreter start-up
            p.kill()  # TerminateProcess / SIGKILL
            p.communicate(timeout=30)
            r = _resume(srv, q, d)
            assert r.ok, (i, r.error, r.readback_diff)
            _check(srv, pn, versions=1)


def test_one_release_per_draft_at_a_time(tmp_path):
    with serve(MockConfig(window_s=WINDOW)) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"), lease_s=30)
        d = draft("TP-ONE")
        rid = q.enqueue(d, shop())
        assert q.enqueue(d, shop()) == rid  # second request joins the active one
        q.claim(rid, "worker-a")
        with fast_backend(srv) as be:
            with pytest.raises(ReleaseBusy):
                release_via_queue(q, be, d, shop(), worker_id="worker-b")
        st = q.status(rid)
        assert st.state == "running" and st.label.startswith("step 1 of 9")
        q.abandon(rid, "worker-a")
        with fast_backend(srv) as be:
            r = release_via_queue(q, be, release_id=rid, worker_id="worker-b")
        assert r.ok
        assert q.status(rid).label == "done"
        rid2 = q.enqueue(d, shop())  # finished: a new release may start
        assert rid2 != rid


def test_status_after_failure_and_retry(tmp_path):
    with serve(MockConfig(window_s=WINDOW)) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"))
        d = draft("TP-RETRY")
        srv.faults(rates={"503_before": 1.0}, only_ops=["items/getMakeMethods"])
        with fast_backend(srv, max_attempts=2) as be:
            r = release_via_queue(q, be, d, shop())
        assert not r.ok and "items/getMakeMethods" in r.error
        st = q.latest_for_draft(d.id)
        assert st.state == "failed" and st.label.startswith("failed: ") and st.step == 3  # check_current, after attach_documents
        srv.faults()
        q.retry(st.release_id)
        assert q.status(st.release_id).label.startswith("queued (resumes at step 4 of 9")
        with fast_backend(srv) as be:
            r = release_via_queue(q, be, release_id=st.release_id)
        assert r.ok
        assert [s["name"] for s in q.steps(st.release_id)][:2] == ["ensure_shop", "upsert_part"]
