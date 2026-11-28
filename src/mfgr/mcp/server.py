"""MCP server for mfg-release. It wraps the REST API; it never touches the database.

    python -m mfgr.mcp.server                       # stdio (Claude Desktop / Claude Code)
    python -m mfgr.mcp.server --transport http      # streamable HTTP on :8765/mcp

The API base URL comes from ``--api-url`` or ``MFGR_API_URL`` (default
http://localhost:8000). The assistant can draft parts, read drafts and flags and
pass on answers, but approval needs a named human, and the API only releases an
approved draft.
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

DEFAULT_API = "http://localhost:8000"

INSTRUCTIONS = (
    "mfg-release drafts a routing (operations with times), an inspection plan and a drawing from a "
    "STEP file, for an engineer to review. Flagged lines need the engineer. Never approve or release "
    "on your own initiative: approval must come from a named human who has reviewed the draft and "
    "asked for it in this conversation."
)


def _check(resp: httpx.Response) -> Any:
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        raise ToolError(f"HTTP {resp.status_code}: {detail}")
    return resp.json()


def _summary(d: dict) -> dict:
    """The parts of a draft an assistant needs, without the full geometry."""
    if "routing" not in d:  # still drafting, or failed
        return d
    return {
        "id": d["id"],
        "status": d["status"],
        "part": d["part"],
        "approved_by": d.get("approved_by"),
        "approved_at": d.get("approved_at"),
        "questions": d["routing"]["questions"],
        "operations": [{"seq": o["seq"], "work_center_id": o["work_center_id"],
                        "description": o["description"], "setup_min": o["setup_min"],
                        "run_min_per_part": o["run_min_per_part"],
                        "machine_min_per_part": o["machine_min_per_part"],
                        "ready": o["confidence"]["ready"], "reasons": o["confidence"]["reasons"]}
                       for o in d["routing"]["operations"]],
        "characteristics": [{"id": c["id"], "description": c["description"], "nominal": c["nominal"],
                             "plus": c["plus"], "minus": c["minus"], "gauge": c["gauge"],
                             "ready": c["confidence"]["ready"], "reasons": c["confidence"]["reasons"]}
                            for c in d["inspection"]["characteristics"]],
        "drawing": {"ready": d["drawing"]["confidence"]["ready"],
                    "reasons": d["drawing"]["confidence"]["reasons"],
                    "files": {k: f"/files/{d['id']}/{k}" for k in ("svg", "pdf", "dxf", "glb")}},
        "flags": d.get("flags", []),
        "lineage": d.get("lineage"),
    }


def build_server(client: httpx.Client | None = None, api_url: str | None = None,
                 poll_interval: float = 1.0) -> FastMCP:
    api = client or httpx.Client(base_url=api_url or os.environ.get("MFGR_API_URL", DEFAULT_API),
                                 timeout=60.0)
    mcp = FastMCP("mfg-release", instructions=INSTRUCTIONS)

    @mcp.tool()
    def draft_part(step_path: str, part_number: str | None = None, revision: str = "A",
                   description: str = "", material: str | None = None, quantity: int | None = None,
                   finish: str | None = None, wait_seconds: float = 300) -> dict:
        """Upload a local STEP file and draft its routing, inspection plan and drawing.
        Waits up to wait_seconds for the draft, then returns its summary and flags."""
        p = Path(step_path).expanduser()
        if not p.is_file():
            raise ToolError(f"no such file: {p}")
        data = {"part_number": part_number or p.stem, "revision": revision, "description": description}
        for k, v in (("material", material), ("quantity", quantity), ("finish", finish)):
            if v is not None:
                data[k] = str(v)
        with p.open("rb") as fh:
            sub = _check(api.post("/parts", data=data, files={"file": (p.name, fh, "application/step")}))
        draft_id = sub["draft_id"]
        deadline = time.monotonic() + max(0.0, wait_seconds)
        while True:
            state = _check(api.get(f"/parts/{draft_id}"))
            if state["state"] == "done":
                return _summary(_check(api.get(f"/drafts/{draft_id}")))
            if state["state"] == "failed":
                raise ToolError(f"drafting failed: {state.get('error')}")
            if time.monotonic() >= deadline:
                return {"id": draft_id, "state": state["state"],
                        "note": "still drafting; call get_draft later"}
            time.sleep(poll_interval)

    @mcp.tool()
    def get_draft(draft_id: str, full: bool = False) -> dict:
        """A draft: status, operations with times, inspection characteristics, drawing state
        and flags. full=True returns the complete record including geometry."""
        resp = api.get(f"/drafts/{draft_id}")
        d = _check(resp)
        return d if full else _summary(d)

    @mcp.tool()
    def list_flags(draft_id: str) -> dict:
        """What needs the engineer before approval: open questions and every line not marked
        ready, with the reasons. Questions must be answered; other lines can be edited in the
        review UI or explicitly accepted by the approver."""
        return _check(api.get(f"/drafts/{draft_id}/flags"))

    @mcp.tool()
    def answer_question(draft_id: str, field: str, value: str, user: str) -> dict:
        """Pass on the engineer's answer to a draft question, then re-draft. field is one of
        material, quantity, finish, description, revision. user is the person who answered."""
        val: Any = value
        if field == "quantity":
            try:
                val = int(value)
            except ValueError:
                raise ToolError("quantity must be an integer") from None
        return _summary(_check(api.post(f"/drafts/{draft_id}/answers",
                                        json={"user": user, "answers": {field: val}})))

    @mcp.tool()
    def approve_draft(draft_id: str, approved_by: str, accept: list[str] | None = None) -> dict:
        """Approve a draft, signed with approved_by and a timestamp.
        A HUMAN MUST CONFIRM: only call this when the named engineer has reviewed the draft and
        explicitly told you, in this conversation, to approve it. Never approve on your own.
        approved_by is that engineer's name. accept lists flag refs (op:<seq>, char:<id>,
        drawing) the engineer explicitly accepts as drafted; the API refuses approval while
        any other line is flagged or any question is open."""
        if not approved_by or not approved_by.strip():
            raise ToolError("approved_by must be the reviewing engineer's name")
        return _summary(_check(api.post(f"/drafts/{draft_id}/approve",
                                        json={"user": approved_by, "accept": accept or []})))

    @mcp.tool()
    def release_draft(draft_id: str, user: str) -> dict:
        """Release an APPROVED draft into Carbon ERP. Only approved drafts are accepted; the
        engineer must have asked for the release. Returns a job id for release_status."""
        return _check(api.post(f"/drafts/{draft_id}/release", json={"user": user}))

    @mcp.tool()
    def release_status(job_id: str) -> dict:
        """State of a release job (queued, running, done, failed) and the Carbon result."""
        return _check(api.get(f"/jobs/{job_id}"))

    return mcp


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="mfg-release MCP server")
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    ap.add_argument("--api-url", default=os.environ.get("MFGR_API_URL", DEFAULT_API))
    ap.add_argument("--host", default=os.environ.get("MFGR_MCP_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("MFGR_MCP_PORT", "8765")))
    args = ap.parse_args(argv)
    server = build_server(api_url=args.api_url)
    if args.transport == "stdio":
        server.run(transport="stdio")
    else:
        server.settings.host = args.host
        server.settings.port = args.port
        server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
