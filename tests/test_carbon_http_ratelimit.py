"""Rate limits: our bucket stays under Carbon's, and 429 storms are ridden out without duplicates."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from mfgr.carbon.http_backend import CarbonRetriesExhausted  # noqa: E402
from mfgr.carbon.queue import ReleaseQueue, release_via_queue  # noqa: E402
from testbench.carbon_mock.app import MockConfig  # noqa: E402
from testbench.carbon_mock.fixtures import draft, shop  # noqa: E402
from testbench.carbon_mock.harness import fast_backend  # noqa: E402
from testbench.carbon_mock.server import serve  # noqa: E402


def test_default_ratio_never_hits_the_limit(tmp_path):
    """18 per window against 20 per window (the 18/min vs 20/min ratio, time-scaled): zero 429s."""
    with serve(MockConfig(window_s=2.0)) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"))
        with fast_backend(srv) as be:
            for i in range(2):
                assert release_via_queue(q, be, draft(f"TP-RL{i}"), shop()).ok
        assert srv.mock.limits.refused == 0
        assert be.rate_limited == 0
        assert max(srv.mock.limits.max_in_window.values()) <= 20


def test_too_fast_client_is_throttled_by_429s(tmp_path):
    with serve(MockConfig(window_s=1.0)) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"))
        with fast_backend(srv, rate=500) as be:  # misconfigured: 25x the server's limit
            r = release_via_queue(q, be, draft("TP-FAST"), shop())
        assert r.ok, (r.error, r.readback_diff)
        assert be.rate_limited > 0 and srv.mock.limits.refused > 0
        assert srv.state.problems(srv.company) == []


@pytest.mark.timeout(600)
def test_429_storm(tmp_path):
    """Hundreds of injected 429s spread over every operation, including creates."""
    with serve(MockConfig(window_s=0.5, fault_retry_after="0")) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"))
        srv.faults(rates={"429": 0.6})
        with fast_backend(srv) as be:
            for v in range(3):
                r = release_via_queue(q, be, draft("TP-STORM", variant=v), shop())
                assert r.ok, (v, r.error, r.readback_diff)
        assert srv.mock.faults.injected["429"] > 100
        assert be.rate_limited >= srv.mock.faults.injected["429"]
        assert srv.state.problems(srv.company) == []
        c = srv.state.counts(srv.company, "TP-STORM")
        assert c["items"] == 1 and c["make_methods"] == 3 and c["drafts"] == 0


def test_retry_after_is_honoured(tmp_path):
    with serve(MockConfig(window_s=0.5, fault_retry_after="1")) as srv:
        srv.faults(forced=["429", "429"])
        with fast_backend(srv) as be:
            t0 = time.monotonic()
            be.call("resources/getProcessesList")
            assert time.monotonic() - t0 >= 1.9
            assert be.rate_limited == 2


def test_endless_429_gives_up_naming_the_call():
    with serve(MockConfig(window_s=0.5, fault_retry_after="0")) as srv:
        srv.faults(rates={"429": 1.0})
        with fast_backend(srv, max_rate_limited=5) as be:
            with pytest.raises(CarbonRetriesExhausted) as ei:
                be.call("items/getParts")
        assert "items/getParts" in str(ei.value) and ei.value.status == 429


def test_company_limit_shared_by_two_keys(tmp_path):
    """Two workers on different keys of one company: the company cap (not the key cap) binds."""
    with serve(MockConfig(window_s=1.0, key_limit=20, company_limit=24)) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"))
        results = {}

        def run(key: str, pn: str) -> None:
            with fast_backend(srv, key=key) as be:
                results[pn] = (release_via_queue(q, be, draft(pn), shop()), be.rate_limited)

        ts = [threading.Thread(target=run, args=("crbn_test_key_a", "TP-CA")),
              threading.Thread(target=run, args=("crbn_test_key_b", "TP-CB"))]
        for t in ts:
            t.start()
        for t in ts:
            t.join(300)
        assert all(r.ok for r, _ in results.values()), results
        assert sum(n for _, n in results.values()) > 0
        assert srv.state.problems(srv.company) == []
