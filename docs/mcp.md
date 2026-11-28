# MCP server

`mfgr.mcp.server` exposes the review API to an MCP client (Claude Desktop, Claude
Code or any other). It talks to the REST API over HTTP, so start the API first
(see [QUICKSTART](QUICKSTART.md)) and point the server at it with `MFGR_API_URL`
(default `http://localhost:8000`).

## Tools

| Tool | What it does |
|---|---|
| `draft_part(step_path, part_number?, revision?, description?, material?, quantity?, finish?)` | Uploads a local STEP file, waits for the draft, returns its summary and flags |
| `get_draft(draft_id, full?)` | Status, operations with times, characteristics, drawing state, flags |
| `list_flags(draft_id)` | What needs the engineer: open questions and every line not marked ready, with reasons |
| `answer_question(draft_id, field, value, user)` | Passes on an answer (material, quantity, finish, description, revision) and re-drafts |
| `approve_draft(draft_id, approved_by, accept?)` | Approves, signed with the engineer's name and a timestamp |
| `release_draft(draft_id, user)` | Queues the release of an approved draft into Carbon; returns a job id |
| `release_status(job_id)` | Release job state and the Carbon result |

The assistant cannot release on its own. `approve_draft` needs the name of the
engineer, and its description tells the model that a human must have reviewed
the draft and asked for approval. The API refuses approval while a line is
flagged (unless the engineer accepts it explicitly) or a question is open, and
refuses to release anything that is not approved. Edits to lines are made by
the engineer in the review UI.

## Claude Code

```sh
claude mcp add mfg-release --env MFGR_API_URL=http://localhost:8000 \
  -- uv run --directory /path/to/mfg-release python -m mfgr.mcp.server
```

Or over HTTP, with the server running (`uv run python -m mfgr.mcp.server --transport http --port 8765`):

```sh
claude mcp add --transport http mfg-release http://127.0.0.1:8765/mcp
```

## Claude Desktop

Add to `claude_desktop_config.json` (Settings, Developer, Edit Config):

```json
{
  "mcpServers": {
    "mfg-release": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/mfg-release", "python", "-m", "mfgr.mcp.server"],
      "env": { "MFGR_API_URL": "http://localhost:8000" }
    }
  }
}
```

Restart Claude Desktop; the tools appear under the plug icon.

## Options

```
python -m mfgr.mcp.server [--transport stdio|http] [--api-url URL] [--host 127.0.0.1] [--port 8765]
```

`MFGR_API_URL`, `MFGR_MCP_HOST` and `MFGR_MCP_PORT` set the same values from the
environment. The HTTP transport serves streamable HTTP at `/mcp`; keep it on
localhost or behind your own auth, since the demo API has none.
