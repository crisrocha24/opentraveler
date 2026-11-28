"""Approval integrity (identity, roles, reasons, critical lines) and edits kept across re-drafts."""

import sqlite3

import pytest

from api_fakes import draft_plan, draft_routing, fake_stages, make_client, upload
from mfgr.api import auth
from mfgr.api.auth import AuthConfig, parse_roles
from mfgr.api.service import needs_line_confirmation
from mfgr.api.store import Store

U = {"X-User": "j.engineer"}


@pytest.fixture
def ctx(tmp_path):
    client, svc, backend = make_client(tmp_path)
    with client:
        yield client, svc, backend


@pytest.fixture
def proxy():
    auth.configure(AuthConfig(header="X-Forwarded-User",
                              static_roles=parse_roles("rev=reviewer,boss=approver")))
    yield
    auth.configure(None)


def audit(client, did, action=None):
    rows = client.get(f"/drafts/{did}/audit", headers=U).json()["audit"]
    return [a for a in rows if action is None or a["action"] == action]


# ---------- confirm unchanged needs a reason ----------

def test_confirm_unchanged_needs_reason(ctx, tmp_path):
    client, _, _ = ctx
    did = upload(client, tmp_path, material="6061-T6", quantity="10")
    r = client.patch(f"/drafts/{did}/routing/operations/20", json={}, headers=U)
    assert r.status_code == 422 and "reason" in r.json()["detail"]
    r = client.patch(f"/drafts/{did}/routing/operations/20", json={"reason": "ok"}, headers=U)
    assert r.status_code == 422  # too short to say anything
    # the same values as drafted are not an edit either
    r = client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 45}, headers=U)
    assert r.status_code == 422
    r = client.patch(f"/drafts/{did}/routing/operations/20", json={"reason": "timed on the last batch"},
                     headers=U)
    assert r.status_code == 200, r.text
    op = r.json()["routing"]["operations"][1]
    assert op["confidence"]["ready"] is True
    conf = audit(client, did, "confirm")[-1]
    assert conf["reason"] == "timed on the last batch" and conf["actor"] == "j.engineer"
    assert conf["auth"]["mode"] == "local" and "approver" in conf["auth"]["roles"]
    # a real edit needs no reason, but keeps one when given
    r = client.patch(f"/drafts/{did}/inspection/C002", json={"plus": 0.3, "reason": "per print note 4"},
                     headers=U)
    assert r.status_code == 200
    e = [a for a in audit(client, did, "edit") if a["field"].endswith(".plus")][-1]
    assert e["reason"] == "per print note 4"


# ---------- identity and roles ----------

def test_local_mode_is_labelled(ctx):
    client, _, _ = ctx
    me = client.get("/me", headers=U).json()
    assert me["mode"] == "local" and me["user"] == "j.engineer"
    assert set(me["roles"]) == {"reviewer", "approver"} and "no sign-in" in me["label"]
    assert client.get("/health").json()["auth"] == "local"


def test_proxy_mode_identity_and_roles(ctx, tmp_path, proxy):
    client, _, _ = ctx
    assert client.get("/health").status_code == 200  # load balancer checks stay open
    assert client.get("/drafts").status_code == 401
    assert client.get("/me", headers={"X-User": "rev"}).status_code == 401  # X-User means nothing here
    REV, BOSS = {"X-Forwarded-User": "rev"}, {"X-Forwarded-User": "boss"}
    assert client.get("/me", headers=REV).json() == {"user": "rev", "roles": ["reviewer"], "mode": "proxy",
                                                     "label": None}
    assert client.get("/me", headers=BOSS).json()["roles"] == ["approver", "reviewer"]
    # someone signed in but not listed is a reviewer
    assert client.get("/me", headers={"X-Forwarded-User": "temp"}).json()["roles"] == ["reviewer"]

    r = client.post("/parts", data={"part_number": "P", "material": "6061-T6", "quantity": "5"},
                    files={"file": ("p.step", b"ISO", "application/step")}, headers=REV)
    did = r.json()["draft_id"]
    # the body's user field is ignored: the proxy's identity is recorded
    r = client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 50, "user": "boss"},
                     headers=REV)
    assert r.status_code == 200
    e = [a for a in client.get(f"/drafts/{did}/audit", headers=REV).json()["audit"] if a["action"] == "edit"][-1]
    assert e["actor"] == "rev" and e["auth"] == {"mode": "proxy", "roles": ["reviewer"]}
    client.patch(f"/drafts/{did}/inspection/C002", json={"reason": "general tolerance fine"}, headers=REV)
    # a reviewer cannot approve or release
    r = client.post(f"/drafts/{did}/approve", json={"user": "boss"}, headers=REV)
    assert r.status_code == 403 and "approver" in r.json()["detail"]
    r = client.post(f"/drafts/{did}/approve", json={}, headers=BOSS)
    assert r.status_code == 200 and r.json()["approved_by"] == "boss"
    assert client.post(f"/drafts/{did}/release", json={}, headers=REV).status_code == 403
    assert client.post(f"/drafts/{did}/release", json={}, headers=BOSS).status_code == 202


def test_proxy_roles_header_and_secret(ctx):
    client, _, _ = ctx
    auth.configure(AuthConfig(header="X-Forwarded-User", roles_header="X-Forwarded-Groups",
                              approver_group="mfg-approvers", proxy_secret="s3cret"))
    try:
        h = {"X-Forwarded-User": "ann", "X-Forwarded-Groups": "staff, mfg-approvers"}
        assert client.get("/me", headers=h).status_code == 401  # no proxy secret
        me = client.get("/me", headers={**h, "X-Proxy-Secret": "s3cret"}).json()
        assert me["roles"] == ["approver", "reviewer"]
        me = client.get("/me", headers={"X-Forwarded-User": "bo", "X-Forwarded-Groups": "staff",
                                        "X-Proxy-Secret": "s3cret"}).json()
        assert me["roles"] == []
    finally:
        auth.configure(None)


def test_auth_config_from_env(tmp_path):
    f = tmp_path / "roles.json"
    f.write_text('{"ann": ["approver"], "bo": "reviewer"}')
    cfg = AuthConfig.from_env({"MFGR_AUTH_HEADER": "X-Remote-User", "MFGR_AUTH_ROLES": str(f)})
    assert cfg.mode == "proxy" and cfg.static_roles["ann"] == {"approver", "reviewer"}
    assert AuthConfig.from_env({}).mode == "local"
    assert parse_roles("a=reviewer+approver; b=reviewer")["a"] == {"reviewer", "approver"}


# ---------- accepting flagged lines ----------

def critical_plan(part, geo, routing):
    plan = draft_plan(part, geo, routing)
    chars = [c.model_copy(update={"critical": True}) if c.id == "C002" else c for c in plan.characteristics]
    return plan.model_copy(update={"characteristics": chars})


def test_critical_lines_need_their_own_confirmation(tmp_path):
    client, svc, _ = make_client(tmp_path, stages=fake_stages(draft_plan=critical_plan))
    with client:
        did = upload(client, tmp_path, material="6061-T6", quantity="10")
        fl = {f["ref"]: f for f in client.get(f"/drafts/{did}/flags").json()["flags"]}
        assert fl["char:C002"]["confirm_each"] is True and fl["op:20"]["confirm_each"] is False
        body = {"user": "j.engineer", "reason": "accepted for first article", "accept": ["op:20", "char:C002"]}
        # one shared reason covers the ordinary line, not the critical one
        r = client.post(f"/drafts/{did}/approve", json=body)
        assert r.status_code == 422 and r.json()["detail"]["needs_confirmation"] == ["char:C002"]
        # confirming without a reason of its own is not enough
        body["accept"] = ["op:20", {"ref": "char:C002", "confirm": True}]
        r = client.post(f"/drafts/{did}/approve", json=body)
        assert r.status_code == 422 and r.json()["detail"]["needs_confirmation"] == ["char:C002"]
        body["accept"][1]["reason"] = "length checked against customer print rev C"
        r = client.post(f"/drafts/{did}/approve", json=body)
        assert r.status_code == 200, r.text
        acc = {a["field"]: a for a in audit(client, did, "accept")}
        assert acc["char:C002"]["new"] == "confirmed as drafted"
        assert acc["char:C002"]["reason"] == "length checked against customer print rev C"
        assert acc["op:20"]["reason"] == "accepted for first article"
        assert r.json()["approval"]["accepted"][1] == {
            "ref": "char:C002", "reason": "length checked against customer print rev C", "confirmed": True}
        appr = audit(client, did, "approve")[-1]
        assert appr["reason"] == "accepted for first article"


def test_needs_line_confirmation_covers_the_drawing(ctx, tmp_path):
    client, svc, _ = ctx
    did = upload(client, tmp_path, material="6061-T6", quantity="10")
    d = svc.store.get_draft(did)
    assert needs_line_confirmation(d, "drawing") is True
    assert needs_line_confirmation(d, "op:20") is False
    r = client.post(f"/drafts/{did}/approve", json={"user": "x", "accept": [{"nope": 1}]})
    assert r.status_code == 422


# ---------- edits survive a re-draft ----------

def setup_by_lot(part, geo, shop, history=None):
    """Like the fake routing, but op 20's setup depends on the lot size."""
    r = draft_routing(part, geo, shop, history)
    ops = [o.model_copy(update={"setup_min": 45.0 if part.quantity is None else 30.0}) if o.seq == 20 else o
           for o in r.operations]
    return r.model_copy(update={"operations": ops})


def test_answer_keeps_edits_and_shows_merges(tmp_path):
    client, svc, _ = make_client(tmp_path, stages=fake_stages(draft_routing=setup_by_lot))
    with client:
        did = upload(client, tmp_path)  # no material, no quantity: two questions
        # engineer edits op 20 setup, confirms op 10 unchanged, edits C002
        client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 60}, headers=U)
        client.patch(f"/drafts/{did}/routing/operations/10", json={"reason": "saw time is standard"}, headers=U)
        client.patch(f"/drafts/{did}/inspection/C002", json={"plus": 0.3}, headers=U)

        # material: run time changes (not edited), setup unchanged -> setup kept silently
        d = client.post(f"/drafts/{did}/answers", json={"answers": {"material": "6061-T6"}}, headers=U).json()
        ops = {o["seq"]: o for o in d["routing"]["operations"]}
        assert ops[20]["setup_min"] == 60 and ops[20]["run_min_per_part"] == 9.5
        assert ops[20]["confidence"]["ready"] is False  # a confirmed value changed underneath
        assert ops[10]["confidence"]["reasons"] == ["engineer confirmed"]
        ch = {c["id"]: c for c in d["inspection"]["characteristics"]}
        assert ch["C002"]["plus"] == 0.3 and ch["C002"]["confidence"]["ready"] is True
        assert d["merges"] == []

        # confirm op 20 again, then answer quantity: the re-draft moves the edited setup -> merge
        client.patch(f"/drafts/{did}/routing/operations/20", json={"reason": "run time is right"}, headers=U)
        d = client.post(f"/drafts/{did}/answers", json={"answers": {"quantity": 40}}, headers=U).json()
        ops = {o["seq"]: o for o in d["routing"]["operations"]}
        assert ops[20]["setup_min"] == 60  # the engineer's value stays until they choose
        assert [(m["ref"], m["field"], m["before"], m["engineer"], m["redrafted"]) for m in d["merges"]] == [
            ("op:20", "setup_min", 45.0, 60, 30.0)]
        f20 = next(f for f in d["flags"] if f["ref"] == "op:20")
        assert f20["acceptable"] is False and f20["merge"][0]["redrafted"] == 30.0
        assert [a["field"] for a in audit(client, did, "merge_needed")] == ["routing.operations[20].setup_min"]
        # a merge cannot be waved through at approval
        r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer", "accept": ["op:20"],
                                                        "reason": "fine as is"})
        assert r.status_code == 409

        # keep mine: send the value; no reason needed, the choice is recorded
        d = client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 60}, headers=U).json()
        assert d["merges"] == [] and d["flags"] == []
        res = audit(client, did, "merge_resolved")[-1]
        assert res["new"] == 60 and res["old"]["redrafted"] == 30.0 and res["reason"] == "kept the reviewed value"
        assert client.post(f"/drafts/{did}/approve", json={"user": "j.engineer"}).status_code == 200


def test_take_the_redraft_value(tmp_path):
    client, svc, _ = make_client(tmp_path, stages=fake_stages(draft_routing=setup_by_lot))
    with client:
        did = upload(client, tmp_path, material="6061-T6")
        client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 60}, headers=U)
        d = client.post(f"/drafts/{did}/answers", json={"answers": {"quantity": 40}}, headers=U).json()
        assert len(d["merges"]) == 1
        d = client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 30}, headers=U).json()
        op = next(o for o in d["routing"]["operations"] if o["seq"] == 20)
        assert op["setup_min"] == 30 and op["confidence"]["ready"] is True and d["merges"] == []
        assert audit(client, did, "merge_resolved")[-1]["reason"] == "kept the re-drafted value"


# ---------- storage ----------

def test_old_audit_table_gains_reason_and_auth(tmp_path):
    db = tmp_path / "old.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, draft_id TEXT NOT NULL,"
                " at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, field TEXT, old TEXT, new TEXT)")
    con.execute("INSERT INTO audit (draft_id, at, actor, action) VALUES ('d', 't', 'a', 'drafted')")
    con.commit()
    con.close()
    s = Store(db)
    s.audit("d", "b", "confirm", "x", None, None, reason="looked at it", auth={"mode": "local", "roles": []})
    rows = s.audit_trail("d")
    assert rows[0]["reason"] is None and rows[1]["reason"] == "looked at it"
    assert rows[1]["auth"] == {"mode": "local", "roles": []}
