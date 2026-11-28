import json

import anyio
import pytest

from api_fakes import STEP_BYTES, make_client
from mfgr.api import auth
from mfgr.api.auth import AuthConfig, parse_roles
from mfgr.mcp.server import IdentitySource, build_server

TOOLS = {"whoami", "draft_part", "get_draft", "list_flags", "answer_question", "approve_draft",
         "release_draft", "release_status"}


def _result(res):
    """FastMCP.call_tool returns content blocks, or (content, structured) on newer SDKs."""
    if isinstance(res, tuple):
        content, structured = res
        if isinstance(structured, dict):
            return structured.get("result", structured) if set(structured) == {"result"} else structured
        res = content
    if isinstance(res, dict):
        return res
    return json.loads(res[0].text)


def call(server, name, **args):
    return _result(anyio.run(lambda: server.call_tool(name, args)))


@pytest.fixture
def mcp_ctx(tmp_path):
    client, svc, backend = make_client(tmp_path)
    with client:
        yield build_server(client=client, poll_interval=0.01,
                           identity=IdentitySource(env={}, user="j.engineer")), backend


def test_tools_listed_with_human_confirmation_and_no_name_strings(mcp_ctx):
    server, _ = mcp_ctx
    tools = {t.name: t for t in anyio.run(server.list_tools)}
    assert TOOLS <= set(tools)
    assert "HUMAN MUST CONFIRM" in tools["approve_draft"].description
    for t in tools.values():  # identity comes from the session, never from a name argument
        props = set(t.inputSchema.get("properties", {}))
        assert not props & {"user", "approved_by", "ctx"}, (t.name, props)


def test_mcp_flow(mcp_ctx, tmp_path):
    server, backend = mcp_ctx
    assert call(server, "whoami")["user"] == "j.engineer"
    step = tmp_path / "plate.step"
    step.write_bytes(STEP_BYTES)

    d = call(server, "draft_part", step_path=str(step), part_number="PLT-7", description="Plate")
    did = d["id"]
    assert d["status"] == "drafted" and d["questions"]

    flags = call(server, "list_flags", draft_id=did)["flags"]
    assert {f["ref"] for f in flags} == {"question:0", "question:1", "op:20", "char:C002"}

    call(server, "answer_question", draft_id=did, field="material", value="6061-T6")
    d = call(server, "answer_question", draft_id=did, field="quantity", value="40")
    assert d["questions"] == [] and d["part"]["quantity"] == 40

    # approval is refused while lines are flagged
    with pytest.raises(Exception, match="409"):
        call(server, "approve_draft", draft_id=did)
    # accepting flagged lines needs the engineer's reason
    with pytest.raises(Exception, match="422"):
        call(server, "approve_draft", draft_id=did, accept=[{"ref": "op:20"}, {"ref": "char:C002"}])
    # release is refused unless approved
    with pytest.raises(Exception, match="409"):
        call(server, "release_draft", draft_id=did)
    assert backend.calls == []

    d = call(server, "approve_draft", draft_id=did, reason="engineer: accept both, first article checks",
             accept=[{"ref": "op:20"}, {"ref": "char:C002"}])
    assert d["status"] == "approved" and d["approved_by"] == "j.engineer"
    job = call(server, "release_draft", draft_id=did)
    st = call(server, "release_status", job_id=job["job_id"])
    assert st["state"] == "done" and st["result"]["ok"] is True
    assert call(server, "get_draft", draft_id=did)["status"] == "released"
    assert "geometry" in call(server, "get_draft", draft_id=did, full=True)


def test_draft_part_missing_file(mcp_ctx, tmp_path):
    server, _ = mcp_ctx
    with pytest.raises(Exception, match="no such file"):
        call(server, "draft_part", step_path=str(tmp_path / "nope.step"))


def test_without_identity_the_api_refuses(tmp_path):
    client, _, _ = make_client(tmp_path)
    with client:
        server = build_server(client=client, identity=IdentitySource(env={}, user=""))
        with pytest.raises(Exception, match="422"):
            call(server, "approve_draft", draft_id="x")


def test_proxy_mode_roles_apply_to_the_assistant(tmp_path):
    """Behind the proxy the MCP server passes on the signed-in identity, so a reviewer's
    assistant cannot approve."""
    client, _, _ = make_client(tmp_path)
    auth.configure(AuthConfig(header="X-Forwarded-User", static_roles=parse_roles("boss=approver"),
                              proxy_secret="k"))
    env = {"MFGR_AUTH_HEADER": "X-Forwarded-User", "MFGR_AUTH_PROXY_SECRET": "k"}
    try:
        with client:
            src = IdentitySource(env=env)
            # stdio with no configured identity: the API sees nobody
            server = build_server(client=client, identity=src)
            with pytest.raises(Exception, match="401"):
                call(server, "whoami")
            # the headers the proxy put on an MCP request are forwarded with the secret
            fwd = src.headers({"X-Forwarded-User": "rev"})
            assert fwd == {"X-Forwarded-User": "rev", "X-Proxy-Secret": "k"}
            assert client.get("/me", headers=fwd).json()["roles"] == ["reviewer"]
            r = client.post("/drafts/x/approve", json={}, headers=fwd)
            assert r.status_code == 403
            boss = src.headers({"X-Forwarded-User": "boss"})
            assert client.get("/me", headers=boss).json()["roles"] == ["approver", "reviewer"]
            # a client cannot claim an identity to the MCP server over stdio
            assert IdentitySource(env=env).headers(None) == {}
            assert IdentitySource(env={}, bearer="tok").headers(None) == {"Authorization": "Bearer tok"}
    finally:
        auth.configure(None)
