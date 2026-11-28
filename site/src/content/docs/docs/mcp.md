---
title: MCP setup
description: Use OpenTraveler from an MCP client.
---

:::caution[Work in progress]
The MCP server (`mfgr.mcp.server`) is being built. Tool names may change.
:::

OpenTraveler exposes its pipeline as a [Model Context Protocol](https://modelcontextprotocol.io) server, so an MCP client can draft, inspect and release parts.

## Run

```sh
uv run python -m mfgr.mcp.server
```

## Client configuration

```json
{
  "mcpServers": {
    "opentraveler": {
      "command": "uv",
      "args": ["run", "python", "-m", "mfgr.mcp.server"],
      "cwd": "/path/to/opentraveler"
    }
  }
}
```

## Rules the server enforces

- Numbers in a draft come from the pipeline code. A client cannot write times, dimensions or tolerances directly; edits go through the same checks as edits in the review UI.
- Release requires an approved draft. Approval records who approved it and when.
