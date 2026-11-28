"""Separation of duties (G047): with MFGR_INDEPENDENT_APPROVAL=1 an approver cannot
approve a revision they edited, confirmed or answered in."""

import pytest

from api_fakes import STEP_BYTES, make_client
from mfgr.api import auth
from mfgr.api.auth import AuthConfig, parse_roles
from mfgr.api.service import independent_approval_from_env

ACCEPT = {"accept": ["op:20", "char:C002"], "reason": "first article checks both"}


@pytest.fixture
def proxy():
    auth.configure(AuthConfig(header="X-Forwarded-User",
                              static_roles=parse_roles("ed=approver,boss=approver,rev=reviewer")))
    yield
    auth.configure(None)


def _client(tmp_path, monkeypatch, on: bool):
    if on:
        monkeypatch.setenv("MFGR_INDEPENDENT_APPROVAL", "1")
    else:
        monkeypatch.delenv("MFGR_INDEPENDENT_APPROVAL", raising=False)
    return make_client(tmp_path)


def H(user):
    return {"X-Forwarded-User": user}


def upload(client, user, **form):
    data = {"part_number": "BRK-100", "revision": "A", "description": "Bracket", **form}
    r = client.post("/parts", data=data, files={"file": ("b.step", STEP_BYTES, "application/step")},
                    headers=H(user))
    assert r.status_code == 202, r.text
    return r.json()["draft_id"]


def test_env_flag_parsing():
    assert independent_approval_from_env({}) is False
    assert independent_approval_from_env({"MFGR_INDEPENDENT_APPROVAL": "0"}) is False
    for v in ("1", "true", "YES", "on"):
        assert independent_approval_from_env({"MFGR_INDEPENDENT_APPROVAL": v}) is True


def test_default_off_author_may_approve(tmp_path, monkeypatch, proxy):
    client, svc, _ = _client(tmp_path, monkeypatch, on=False)
    with client:
        assert svc.independent_approval is False
        did = upload(client, "ed", material="6061-T6", quantity="10")
        assert client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 50},
                            headers=H("ed")).status_code == 200
        v = client.get(f"/drafts/{did}", headers=H("ed")).json()
        assert v["independent_approval"] is False and v["authors"] == []
        r = client.post(f"/drafts/{did}/approve", json={"accept": ["char:C002"], "reason": "checked it"},
                        headers=H("ed"))
        assert r.status_code == 200, r.text


def test_author_refused_other_approver_allowed(tmp_path, monkeypatch, proxy):
    client, svc, _ = _client(tmp_path, monkeypatch, on=True)
    with client:
        assert svc.independent_approval is True
        assert client.get("/health").json()["independent_approval"] is True
        did = upload(client, "ed", material="6061-T6", quantity="10")
        # a reviewer's edit and the approver's own confirmation
        assert client.patch(f"/drafts/{did}/inspection/C001", json={"plus": 0.2},
                            headers=H("rev")).status_code == 200
        assert client.patch(f"/drafts/{did}/routing/operations/10", json={"reason": "saw cut is standard"},
                            headers=H("ed")).status_code == 200
        v = client.get(f"/drafts/{did}", headers=H("boss")).json()
        assert v["independent_approval"] is True and v["authors"] == ["ed", "rev"]

        r = client.post(f"/drafts/{did}/approve", json=ACCEPT, headers=H("ed"))
        assert r.status_code == 409
        det = r.json()["detail"]
        assert det["independent_approval"] is True and "independent approval" in det["message"]
        assert "routing.operations[10].confidence" in det["authored"]
        assert client.get(f"/drafts/{did}", headers=H("ed")).json()["status"] == "in_review"
        rows = client.get(f"/drafts/{did}/audit", headers=H("ed")).json()["audit"]
        refused = [a for a in rows if a["action"] == "approval_refused"]
        assert len(refused) == 1 and refused[0]["actor"] == "ed"
        assert "independent approval" in refused[0]["reason"] and refused[0]["auth"]["mode"] == "proxy"

        # someone who touched nothing in this revision approves
        r = client.post(f"/drafts/{did}/approve", json=ACCEPT, headers=H("boss"))
        assert r.status_code == 200, r.text
        assert r.json()["approved_by"] == "boss"


def test_answering_a_question_is_authorship(tmp_path, monkeypatch, proxy):
    client, _, _ = _client(tmp_path, monkeypatch, on=True)
    with client:
        did = upload(client, "rev")
        assert client.post(f"/drafts/{did}/answers", json={"answers": {"material": "6061-T6", "quantity": 10}},
                           headers=H("boss")).status_code == 200
        r = client.post(f"/drafts/{did}/approve", json=ACCEPT, headers=H("boss"))
        assert r.status_code == 409 and r.json()["detail"]["independent_approval"] is True
        assert client.post(f"/drafts/{did}/approve", json=ACCEPT, headers=H("ed")).status_code == 200


def test_new_revision_starts_clean(tmp_path, monkeypatch, proxy):
    """Authorship counts per revision: an edit to a released draft makes a new revision,
    and only what was done in that revision counts."""
    client, _, _ = _client(tmp_path, monkeypatch, on=True)
    with client:
        did = upload(client, "rev", material="6061-T6", quantity="10")
        assert client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 50},
                            headers=H("ed")).status_code == 200
        assert client.post(f"/drafts/{did}/approve", json={"accept": ["char:C002"], "reason": "checked it"},
                           headers=H("boss")).status_code == 200
        job = client.post(f"/drafts/{did}/release", json={}, headers=H("boss")).json()["job_id"]
        assert client.get(f"/jobs/{job}", headers=H("boss")).json()["state"] in ("done", "succeeded")
        r = client.patch(f"/drafts/{did}/inspection/C002", json={"plus": 0.3}, headers=H("boss"))
        assert r.status_code == 200, r.text
        new_id = r.json()["id"]
        assert new_id != did
        # ed edited the old revision only; boss edited this one
        assert client.get(f"/drafts/{new_id}", headers=H("ed")).json()["authors"] == ["boss"]
        assert client.post(f"/drafts/{new_id}/approve", json={}, headers=H("boss")).status_code == 409
        assert client.post(f"/drafts/{new_id}/approve", json={}, headers=H("ed")).status_code == 200
