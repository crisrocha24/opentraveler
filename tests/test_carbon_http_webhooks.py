"""Webhook signatures and exactly-once handling by eventId."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from mfgr.carbon.queue import ReleaseQueue, release_via_queue  # noqa: E402
from mfgr.carbon.webhooks import (WebhookInbox, WebhookPayloadError, WebhookSignatureError,  # noqa: E402
                                  make_router, sign, verify_signature)
from testbench.carbon_mock.app import MockConfig  # noqa: E402
from testbench.carbon_mock.fixtures import draft, shop  # noqa: E402
from testbench.carbon_mock.harness import fast_backend  # noqa: E402
from testbench.carbon_mock.server import serve  # noqa: E402

SECRET = "whsec_test_secret_for_unit_tests"


def _event(event_id="101", table="item", type_="INSERT", company="co_test", record=None) -> bytes:
    return json.dumps({"type": type_, "table": table, "companyId": company, "eventId": event_id,
                       "record": record or {"id": "item_1"}, "old": None}).encode()


def _headers(body: bytes, secret: str = SECRET, t: int | None = None) -> dict[str, str]:
    return {"Carbon-Signature": sign(secret, body, t), "Content-Type": "application/json"}


def test_known_answer_vector():
    assert sign("whsec_example", b"{}", 1760000000) == \
        "t=1760000000,v1=703d2abadc91281113b98bbc26dd6ec6ebd63072172c44b3635b575b1f1313f1"
    assert verify_signature("whsec_example", sign("whsec_example", b"{}", 1760000000), b"{}",
                            now=1760000010) == 1760000000


@pytest.mark.parametrize("mutate", ["body", "secret", "sig", "missing", "no_v1", "bad_t"])
def test_bad_signatures_rejected(mutate):
    body = _event()
    t = int(time.time())
    header = sign(SECRET, body, t)
    if mutate == "body":
        body = body.replace(b"item_1", b"item_2")
    elif mutate == "secret":
        header = sign("whsec_other", body, t)
    elif mutate == "sig":
        header = header[:-1] + ("0" if header[-1] != "0" else "1")
    elif mutate == "missing":
        header = None
    elif mutate == "no_v1":
        header = f"t={t}"
    elif mutate == "bad_t":
        header = header.replace(f"t={t}", "t=soon")
    with pytest.raises(WebhookSignatureError):
        verify_signature(SECRET, header, body)


def test_stale_and_future_timestamps_rejected():
    body = _event()
    now = 1_800_000_000
    verify_signature(SECRET, sign(SECRET, body, now - 299), body, now=now)
    with pytest.raises(WebhookSignatureError, match="off"):
        verify_signature(SECRET, sign(SECRET, body, now - 301), body, now=now)
    with pytest.raises(WebhookSignatureError):
        verify_signature(SECRET, sign(SECRET, body, now + 301), body, now=now)


def test_secret_rotation_and_multiple_v1():
    body = _event()
    t = int(time.time())
    old, new = "whsec_old", "whsec_new"
    verify_signature([new, old], sign(old, body, t), body)
    both = f"t={t},v1={sign(new, body, t).split('v1=')[1]},v1={sign(old, body, t).split('v1=')[1]}"
    verify_signature(old, both, body)
    verify_signature(new, both, body)


def test_dedupe_survives_restart(tmp_path):
    calls = []
    db = str(tmp_path / "wh.sqlite")
    inbox = WebhookInbox(db, SECRET, handlers={"item": calls.append})
    body = _event("555")
    assert inbox.handle(_headers(body), body).status == "processed"
    assert inbox.handle(_headers(body), body).status == "duplicate"
    inbox2 = WebhookInbox(db, SECRET, handlers={"item": calls.append})  # process restart
    r = inbox2.handle(_headers(body), body)
    assert r.status == "duplicate" and r.http_status == 200
    assert len(calls) == 1
    assert inbox2.seen("co_test", "555")["deliveries"] == 3
    other_company = _event("555", company="co_other")  # eventId is scoped per company
    assert inbox2.handle(_headers(other_company), other_company).status == "processed"
    assert len(calls) == 2


def test_failed_handler_runs_again_on_redelivery(tmp_path):
    attempts = []

    def flaky(ev):
        attempts.append(ev.eventId)
        if len(attempts) == 1:
            raise RuntimeError("downstream busy")

    inbox = WebhookInbox(str(tmp_path / "wh.sqlite"), SECRET, handlers={"modelUpload": flaky})
    body = _event("77", table="modelUpload", type_="UPDATE")
    with pytest.raises(RuntimeError):
        inbox.handle(_headers(body), body)
    assert inbox.seen("co_test", "77") is None
    assert inbox.handle(_headers(body), body).status == "processed"
    assert inbox.handle(_headers(body), body).status == "duplicate"
    assert attempts == ["77", "77"]


def test_in_progress_then_takeover(tmp_path):
    inbox = WebhookInbox(str(tmp_path / "wh.sqlite"), SECRET, stale_after_s=0.3)
    started = []
    body = _event("88")

    def slow(ev):
        started.append(1)
        r = inbox.handle(_headers(body), body)  # a concurrent redelivery
        assert r.status == "in_progress" and r.http_status == 409

    inbox.handlers["item"] = slow
    assert inbox.handle(_headers(body), body).status == "processed"
    assert started == [1]


def test_other_tables_ignored_and_bad_bodies(tmp_path):
    inbox = WebhookInbox(str(tmp_path / "wh.sqlite"), SECRET)
    body = _event("9", table="salesOrder")
    assert inbox.handle(_headers(body), body).status == "ignored"
    assert inbox.handle(_headers(body), body).status == "duplicate"
    bad = b'{"hello": 1}'
    with pytest.raises(WebhookPayloadError):
        inbox.handle(_headers(bad), bad)
    numeric = json.dumps({"type": "INSERT", "table": "item", "companyId": "co_test", "eventId": 12345,
                          "record": {}, "old": None}).encode()
    assert inbox.handle(_headers(numeric), numeric).event.eventId == "12345"


def test_router_status_codes(tmp_path):
    inbox = WebhookInbox(str(tmp_path / "wh.sqlite"), SECRET)
    app = FastAPI()
    app.include_router(make_router(inbox))
    c = TestClient(app)
    body = _event("1")
    assert c.post("/webhooks/carbon", content=body, headers=_headers(body)).status_code == 200
    r = c.post("/webhooks/carbon", content=body, headers=_headers(body))
    assert r.status_code == 200 and r.json()["status"] == "duplicate"
    assert c.post("/webhooks/carbon", content=body, headers=_headers(body, "whsec_x")).status_code == 401
    assert c.post("/webhooks/carbon", content=b"[]", headers=_headers(b"[]")).status_code == 400


def test_mock_events_delivered_twice_processed_once(tmp_path):
    """Item and model-upload events from the mock, each delivered twice (at-least-once)."""
    with serve(MockConfig(window_s=0.5)) as srv:
        q = ReleaseQueue(str(tmp_path / "q.sqlite"))
        with fast_backend(srv) as be:
            r = release_via_queue(q, be, draft("TP-WH", "A"), shop())
            assert r.ok
            assert release_via_queue(q, be, draft("TP-WH", "B"), shop()).ok
        srv.state.add_model_upload(srv.company, r.carbon_item_id, "TP-WH.step")
        import httpx
        events = httpx.get(f"{srv.url}/_mock/webhooks").json()
    assert [(e["table"], e["type"]) for e in events] == [("item", "INSERT"), ("item", "INSERT"),
                                                        ("modelUpload", "INSERT"), ("modelUpload", "UPDATE")]
    seen = {"item": [], "modelUpload": []}
    inbox = WebhookInbox(str(tmp_path / "wh.sqlite"), SECRET,
                         handlers={t: (lambda ev, t=t: seen[t].append(ev.eventId)) for t in seen})
    statuses = []
    for e in events + events[::-1]:
        body = json.dumps(e).encode()
        statuses.append(inbox.handle(_headers(body), body).status)
    assert statuses.count("processed") == 4 and statuses.count("duplicate") == 4
    assert len(seen["item"]) == 2 and len(seen["modelUpload"]) == 2
