import json

import anyio
import pytest

from api_fakes import STEP_BYTES, make_client
from mfgr.mcp.server import build_server

TOOLS = {"draft_part", "get_draft", "list_flags", "answer_question", "approve_draft", "release_draft",
         "release_status"}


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
        yield build_server(client=client, poll_interval=0.01), backend


def test_tools_listed_with_human_confirmation(mcp_ctx):
    server, _ = mcp_ctx
    tools = {t.name: t for t in anyio.run(server.list_tools)}
    assert TOOLS <= set(tools)
    assert "HUMAN MUST CONFIRM" in tools["approve_draft"].description
    assert "approved_by" in tools["approve_draft"].inputSchema["required"]


def test_mcp_flow(mcp_ctx, tmp_path):
    server, backend = mcp_ctx
    step = tmp_path / "plate.step"
    step.write_bytes(STEP_BYTES)

    d = call(server, "draft_part", step_path=str(step), part_number="PLT-7", description="Plate")
    did = d["id"]
    assert d["status"] == "drafted" and d["questions"]

    flags = call(server, "list_flags", draft_id=did)["flags"]
    assert {f["ref"] for f in flags} == {"question:0", "question:1", "op:20", "char:C002"}

    call(server, "answer_question", draft_id=did, field="material", value="6061-T6", user="j.engineer")
    d = call(server, "answer_question", draft_id=did, field="quantity", value="40", user="j.engineer")
    assert d["questions"] == [] and d["part"]["quantity"] == 40

    # approval is refused while lines are flagged
    with pytest.raises(Exception, match="409"):
        call(server, "approve_draft", draft_id=did, approved_by="j.engineer")
    # release is refused unless approved
    with pytest.raises(Exception, match="409"):
        call(server, "release_draft", draft_id=did, user="j.engineer")
    assert backend.calls == []

    d = call(server, "approve_draft", draft_id=did, approved_by="j.engineer", accept=["op:20", "char:C002"])
    assert d["status"] == "approved" and d["approved_by"] == "j.engineer"
    job = call(server, "release_draft", draft_id=did, user="j.engineer")
    st = call(server, "release_status", job_id=job["job_id"])
    assert st["state"] == "done" and st["result"]["ok"] is True
    assert call(server, "get_draft", draft_id=did)["status"] == "released"
    assert "geometry" in call(server, "get_draft", draft_id=did, full=True)


def test_draft_part_missing_file(mcp_ctx, tmp_path):
    server, _ = mcp_ctx
    with pytest.raises(Exception, match="no such file"):
        call(server, "draft_part", step_path=str(tmp_path / "nope.step"))
    with pytest.raises(Exception, match="engineer"):
        call(server, "approve_draft", draft_id="x", approved_by="  ")
