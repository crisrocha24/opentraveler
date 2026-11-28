import sqlite3

import pytest

from api_fakes import FakeBackend, fake_stages, make_client, upload
from mfgr.api import auth

U = {"X-User": "j.engineer"}


@pytest.fixture
def ctx(tmp_path):
    client, svc, backend = make_client(tmp_path)
    with client:
        yield client, svc, backend


def refs(draft):
    return sorted(f["ref"] for f in draft["flags"])


def test_full_flow_upload_draft_edit_approve_release(ctx, tmp_path):
    client, svc, backend = ctx
    did = upload(client, tmp_path)

    d = client.get(f"/drafts/{did}").json()
    assert d["status"] == "drafted"
    assert refs(d) == ["char:C002", "op:20", "question:0", "question:1"]

    # answers re-draft routing, inspection and drawing
    r = client.post(f"/drafts/{did}/answers", json={"answers": {"material": "6061-T6", "quantity": 25}},
                    headers=U)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["part"]["material"] == "6061-T6" and d["part"]["quantity"] == 25
    assert d["routing"]["questions"] == []
    assert d["routing"]["operations"][1]["run_min_per_part"] == 9.5
    assert refs(d) == ["char:C002", "op:20"]

    # edits make the line ready with reason "engineer confirmed"
    r = client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 60, "run_min_per_part": 11},
                     headers=U)
    assert r.status_code == 200, r.text
    op = r.json()["routing"]["operations"][1]
    assert (op["setup_min"], op["run_min_per_part"]) == (60, 11)
    assert op["confidence"]["ready"] is True and op["confidence"]["reasons"] == ["engineer confirmed"]
    r = client.patch(f"/drafts/{did}/inspection/C002", json={"plus": 0.3, "minus": 0.1}, headers=U)
    assert r.status_code == 200, r.text
    d = r.json()
    ch = d["inspection"]["characteristics"][1]
    assert ch["confidence"] == {**ch["confidence"], "ready": True, "reasons": ["engineer confirmed"]}
    assert d["flags"] == [] and d["status"] == "in_review"

    r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "approved" and d["approved_by"] == "j.engineer" and d["approved_at"]
    assert len(d["approval"]["content_sha256"]) == 64

    r = client.post(f"/drafts/{did}/release", json={"user": "j.engineer"})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    job = client.get(f"/jobs/{job_id}").json()
    assert job["state"] == "done", job
    assert job["result"]["ok"] is True and job["result"]["readback_diff"] == []
    assert len(job["result"]["carbon_operation_ids"]) == 3
    assert backend.calls == ["ensure_shop", "upsert_part", "draft_make_method", "replace_operations",
                             "replace_inspection_plan", "activate", "read_back"]
    assert client.get(f"/drafts/{did}").json()["status"] == "released"

    # files
    for name, body in (("glb", b"glTF-fake"), ("model.glb", b"glTF-fake")):
        f = client.get(f"/files/{did}/{name}")
        assert f.status_code == 200 and f.content == body
    for kind in ("svg", "pdf", "dxf"):
        f = client.get(f"/files/{did}/drawing.{kind}")
        assert f.status_code == 200 and f.content.startswith(kind.encode())
    assert client.get(f"/files/{did}/svg").status_code == 200
    assert client.get(f"/files/{did}/..%2Fdb.sqlite3").status_code == 404
    assert client.get(f"/files/{did}/routing.json").json()["part_number"] == "BRK-100"


def test_pipeline_writes_stage_json(tmp_path):
    from mfgr import pipeline
    from mfgr.model import PartInput

    step = tmp_path / "p.step"
    step.write_text("x")
    d = pipeline.run(PartInput(part_number="P1", step_path=str(step)), tmp_path / "out", fake_stages(),
                     draft_id="abc")
    assert d.id == "abc"
    for name in ("geometry", "routing", "inspection", "drawing"):
        assert pipeline.load_stage(tmp_path / "out", name)
    assert (tmp_path / "out" / "draft.json").is_file()

    def boom(*a):
        raise ValueError("bad solid")

    with pytest.raises(pipeline.PipelineError) as e:
        pipeline.run(PartInput(part_number="P1", step_path=str(step)), tmp_path / "o2",
                     fake_stages(analyze=boom))
    assert e.value.stage == "geometry"


def test_approve_refused_while_lines_flagged(ctx, tmp_path):
    client, svc, _ = ctx
    did = upload(client, tmp_path, material="6061-T6", quantity="10")
    r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer"})
    assert r.status_code == 409
    assert sorted(f["ref"] for f in r.json()["detail"]["flags"]) == ["char:C002", "op:20"]
    assert client.get(f"/drafts/{did}").json()["status"] == "drafted"

    # accepting only one line is not enough
    r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer", "accept": ["op:20"]})
    assert r.status_code == 409
    # refs must be real flags
    r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer", "accept": ["op:99"]})
    assert r.status_code == 422
    # approval needs a name
    r = client.post(f"/drafts/{did}/approve", json={"accept": ["op:20", "char:C002"]})
    assert r.status_code == 422
    # accepting every flagged line still needs a reason
    r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer", "accept": ["op:20", "char:C002"]})
    assert r.status_code == 422
    assert sorted(r.json()["detail"]["missing_reason"]) == ["char:C002", "op:20"]
    # explicit acceptance of every flagged line with a shared reason is allowed and audited
    r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer", "accept": ["op:20", "char:C002"],
                                                    "reason": "first article will verify"})
    assert r.status_code == 200, r.text
    accepts = [a for a in client.get(f"/drafts/{did}/audit").json()["audit"] if a["action"] == "accept"]
    assert sorted(a["field"] for a in accepts) == ["char:C002", "op:20"]
    assert all(a["actor"] == "j.engineer" and a["reason"] == "first article will verify" for a in accepts)
    assert {a["ref"]: a["reason"] for a in r.json()["approval"]["accepted"]} == {
        "op:20": "first article will verify", "char:C002": "first article will verify"}


def test_open_questions_cannot_be_accepted(ctx, tmp_path):
    client, _, _ = ctx
    did = upload(client, tmp_path)
    for ref in ("op:20", "char:C002"):
        kind, key = ref.split(":")
        path = f"routing/operations/{key}" if kind == "op" else f"inspection/{key}"
        assert client.patch(f"/drafts/{did}/{path}", json={"reason": "checked against the model"},
                            headers=U).status_code == 200
    r = client.post(f"/drafts/{did}/approve", json={"user": "j.engineer", "accept": ["question:0", "question:1"]})
    assert r.status_code == 409
    assert {f["kind"] for f in r.json()["detail"]["flags"]} == {"question"}


def test_release_refused_unless_approved(ctx, tmp_path):
    client, svc, backend = ctx
    did = upload(client, tmp_path, material="6061-T6", quantity="10")
    assert client.post(f"/drafts/{did}/release", json={"user": "x"}).status_code == 409
    client.patch(f"/drafts/{did}/routing/operations/20", json={"reason": "times match the shop"}, headers=U)
    assert client.post(f"/drafts/{did}/release", json={"user": "x"}).status_code == 409
    client.patch(f"/drafts/{did}/inspection/C002", json={"reason": "general tolerance ok"}, headers=U)
    assert client.post(f"/drafts/{did}/approve", json={"user": "j.engineer"}).status_code == 200

    # an edit after approval revokes it
    client.patch(f"/drafts/{did}/routing/operations/10", json={"setup_min": 12}, headers=U)
    d = client.get(f"/drafts/{did}").json()
    assert d["status"] == "in_review" and d["approved_by"] is None and d["approval"] is None
    assert client.post(f"/drafts/{did}/release", json={"user": "x"}).status_code == 409
    assert backend.calls == []

    # content changed behind the API after approval -> the signature no longer matches
    assert client.post(f"/drafts/{did}/approve", json={"user": "j.engineer"}).status_code == 200
    draft = svc.store.get_draft(did)
    ops = [o.model_copy(update={"setup_min": 1.0}) if o.seq == 10 else o for o in draft.routing.operations]
    svc.store.save_draft(draft.model_copy(update={"routing": draft.routing.model_copy(update={"operations": ops})}))
    r = client.post(f"/drafts/{did}/release", json={"user": "x"})
    assert r.status_code == 409 and "signed approval" in r.json()["detail"]
    assert backend.calls == []


def _approved(client, tmp_path):
    did = upload(client, tmp_path, material="6061-T6", quantity="10")
    client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 50}, headers=U)
    client.patch(f"/drafts/{did}/inspection/C002", json={"gauge": "height gauge"}, headers=U)
    assert client.post(f"/drafts/{did}/approve", json={"user": "j.engineer"}).status_code == 200
    return did


def test_audit_trail_complete(ctx, tmp_path):
    client, svc, _ = ctx
    did = _approved(client, tmp_path)
    job = client.post(f"/drafts/{did}/release", json={"user": "j.engineer"}).json()["job_id"]
    assert client.get(f"/jobs/{job}").json()["state"] == "done"
    trail = client.get(f"/drafts/{did}/audit").json()["audit"]
    actions = [a["action"] for a in trail]
    assert actions[0] == "drafted"
    for a in ("edit", "confirm", "redraw", "approve", "sign", "release_requested", "released"):
        assert a in actions, a
    edits = {a["field"]: a for a in trail if a["action"] == "edit"}
    e = edits["routing.operations[20].setup_min"]
    assert (e["old"], e["new"], e["actor"]) == (45.0, 50, "j.engineer") and e["at"]
    e = edits["inspection.characteristics[C002].gauge"]
    assert (e["old"], e["new"]) == ("caliper", "height gauge")
    # the draft keeps the edits as training data too
    d = client.get(f"/drafts/{did}").json()
    assert {x["field"] for x in d["edits"]} == set(edits)
    # seq strictly increasing, timestamps present
    assert [a["seq"] for a in trail] == sorted(a["seq"] for a in trail)
    # append-only: the database refuses changes to the audit table
    with pytest.raises(sqlite3.DatabaseError):
        svc.store._db.execute("UPDATE audit SET actor='someone else'")
    with pytest.raises(sqlite3.DatabaseError):
        svc.store._db.execute("DELETE FROM audit")


def test_released_draft_is_frozen_and_changes_make_a_revision(ctx, tmp_path):
    client, svc, _ = ctx
    did = _approved(client, tmp_path)
    client.post(f"/drafts/{did}/release", json={"user": "j.engineer"})
    before = client.get(f"/drafts/{did}").json()
    assert before["status"] == "released"

    r = client.patch(f"/drafts/{did}/routing/operations/10", json={"setup_min": 15}, headers=U)
    assert r.status_code == 200
    new = r.json()
    assert new["id"] != did and new["lineage"]["parent_id"] == did and new["lineage"]["revision"] == 2
    assert new["status"] == "in_review" and new["approved_by"] is None
    assert new["routing"]["operations"][0]["setup_min"] == 15
    # the released one is untouched
    after = client.get(f"/drafts/{did}").json()
    assert after["routing"] == before["routing"] and after["status"] == "released"
    assert after["lineage"]["superseded_by"] == [new["id"]]
    # the old revision can no longer be edited; the store refuses to overwrite it
    assert client.patch(f"/drafts/{did}/routing/operations/10", json={"setup_min": 1}, headers=U).status_code == 409
    from mfgr.api.store import FrozenDraft

    with pytest.raises(FrozenDraft):
        svc.store.save_draft(svc.store.get_draft(did))
    # files came along to the new revision
    assert client.get(f"/files/{new['id']}/glb").status_code == 200
    listed = {x["id"] for x in client.get("/drafts").json()["drafts"]}
    assert {did, new["id"]} <= listed


def test_release_failure_is_reported_and_can_be_retried(tmp_path):
    backend = FakeBackend(fail="activate")
    client, svc, _ = make_client(tmp_path, backend=backend)
    with client:
        did = _approved(client, tmp_path)
        job = client.post(f"/drafts/{did}/release", json={"user": "j.engineer"}).json()["job_id"]
        j = client.get(f"/jobs/{job}").json()
        assert j["state"] == "failed" and "activate exploded" in j["error"]
        assert client.get(f"/drafts/{did}").json()["status"] == "failed"
        backend.fail = None
        job2 = client.post(f"/drafts/{did}/release", json={"user": "j.engineer"}).json()["job_id"]
        assert client.get(f"/jobs/{job2}").json()["state"] == "done"
        assert client.get(f"/drafts/{did}").json()["status"] == "released"
        # idempotent: one item in Carbon after two attempts
        assert len(backend.items) == 1


def test_upload_validation_and_pipeline_failure(tmp_path):
    def boom(*a):
        raise ValueError("not a solid")

    client, _, _ = make_client(tmp_path, stages=fake_stages(analyze=boom))
    with client:
        r = client.post("/parts", data={"part_number": "X"}, files={"file": ("x.txt", b"abc", "text/plain")})
        assert r.status_code == 422
        r = client.post("/parts", data={"quantity": "many"}, files={"file": ("x.step", b"abc", "application/step")})
        assert r.status_code == 422
        did = upload(client, tmp_path)
        r = client.get(f"/drafts/{did}")
        assert r.json()["state"] == "failed" and "not a solid" in r.json()["error"]
        assert client.get(f"/parts/{did}").json()["state"] == "failed"
        assert client.get("/drafts/nope").status_code == 404


def test_user_required_and_auth_hook(ctx, tmp_path):
    client, _, _ = ctx
    did = upload(client, tmp_path)
    assert client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 5}).status_code == 422
    assert client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": -1}, headers=U).status_code == 422
    assert client.patch(f"/drafts/{did}/routing/operations/20", json={"seq": 5}, headers=U).status_code == 422
    assert client.patch(f"/drafts/{did}/routing/operations/99", json={}, headers=U).status_code == 404
    assert client.post(f"/drafts/{did}/answers", json={"answers": {"colour": "red"}}, headers=U).status_code == 422
    try:
        auth.set_authenticator(lambda req: "verified.user")
        r = client.patch(f"/drafts/{did}/routing/operations/20", json={"setup_min": 5, "user": "spoofed"})
        assert r.status_code == 200
        trail = client.get(f"/drafts/{did}/audit").json()["audit"]
        assert trail[-1]["actor"] == "verified.user"
    finally:
        auth.set_authenticator(None)


def test_work_center_change_sets_process(ctx, tmp_path):
    client, _, _ = ctx
    did = upload(client, tmp_path)
    op = client.patch(f"/drafts/{did}/routing/operations/20", json={"work_center_id": "vmc2"},
                      headers=U).json()["routing"]["operations"][1]
    assert (op["work_center_id"], op["process_id"]) == ("vmc2", "p_mill2")


def test_health_and_api_prefix(ctx, tmp_path):
    client, _, _ = ctx
    assert client.get("/health").json()["ok"] is True
    assert client.get("/api/health").json()["carbon"]["backend"] == "mock"
    did = upload(client, tmp_path)
    assert client.get(f"/api/drafts/{did}").json()["id"] == did


def test_web_ui_served_when_built(tmp_path):
    from fastapi.testclient import TestClient

    from mfgr.api.app import create_app
    from mfgr.api.carbon import CarbonConfig
    from mfgr.api.service import Service
    from mfgr.api.store import Store

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>review</html>")
    svc = Service(store=Store(tmp_path / "db"), data_dir=tmp_path / "d", stages=fake_stages(),
                  carbon=CarbonConfig())
    with TestClient(create_app(svc, web_dist=dist)) as c:
        assert "review" in c.get("/").text
        assert "review" in c.get("/some/client/route").text
        assert c.get("/health").json()["ok"] is True


def test_default_mock_backend_runs_without_carbon_module(tmp_path):
    from mfgr.api.carbon import CarbonConfig, InMemoryBackend, basic_release, make_backend

    be = make_backend(CarbonConfig(backend="mock"))
    assert hasattr(be, "upsert_part")
    with pytest.raises(ValueError):
        make_backend(CarbonConfig(backend="ftp"))
    client, svc, _ = make_client(tmp_path, backend=InMemoryBackend())
    with client:
        did = _approved(client, tmp_path)
        job = client.post(f"/drafts/{did}/release", json={"user": "j.engineer"}).json()["job_id"]
        assert client.get(f"/jobs/{job}").json()["state"] == "done"
    assert basic_release  # imported for coverage of the fallback path
