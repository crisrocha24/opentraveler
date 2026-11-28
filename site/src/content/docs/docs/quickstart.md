---
title: Quickstart
description: Run OpenTraveler locally with the mock Carbon backend.
---

:::caution[Work in progress]
The compose file and the review UI are still being built. The commands below are the intended interface; the [status table](https://github.com/jeranaias/opentraveler#status) shows what works today.
:::

## With Docker

```sh
git clone https://github.com/jeranaias/opentraveler && cd opentraveler
docker compose up                      # API on :8000, review UI on :5173, mock Carbon
python examples/hero/make_all.py       # writes 8 example STEP files to examples/hero/out/
```

Open http://localhost:5173, upload a STEP file, review the draft, approve it and release it to the mock backend.

## Without Docker

```sh
uv sync --python 3.12
uv run uvicorn mfgr.api.app:app --port 8000
cd web && npm install && npm run dev
```

The Python package is named `mfgr` for now and will be renamed.

## What a draft contains

| Part | Contents |
|---|---|
| Geometry | Features, stock size, setups (access directions) |
| Routing | Operations, work centers, setup minutes, run minutes per part |
| Inspection plan | Characteristics with nominal, tolerance, gauge, sampling |
| Drawing | Sheet with views, dimensions and balloons as SVG, PDF and DXF |

Every line carries a `ready` flag and, when it is not ready, a reason.
