# OpenTraveler

OpenTraveler reads a STEP file and drafts a routing with setup and run times, an inspection plan and a 2D drawing. An engineer reviews and approves the draft, and Release writes it into [Carbon ERP](https://carbon.ms).

<!--
  DEMO GIF SLOT: docs/media/demo.gif
  This will be recorded from a real run (STEP upload -> draft -> review -> release to a
  Carbon test company). Until that recording exists this slot stays empty on purpose.
  Do not replace it with a mock-up.
-->

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![CI](https://github.com/jeranaias/opentraveler/actions/workflows/ci.yml/badge.svg)](https://github.com/jeranaias/opentraveler/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
[![Testbench](https://img.shields.io/endpoint?url=https%3A%2F%2Fjeranaias.github.io%2Fopentraveler%2Fstatus%2Ftestbench.json)](https://jeranaias.github.io/opentraveler/results/)

> Work in progress. Most modules are still being built; see [Status](#status).

## What you get

<table>
<tr>
<th>Drawing</th><th>Routing</th><th>Inspection plan</th>
</tr>
<tr>
<td>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="examples/hero/img/robot_elbow_bracket_dark.png">
  <img alt="Placeholder: render of the robot elbow bracket example part" src="examples/hero/img/robot_elbow_bracket.png" width="280">
</picture>
</td>
<td>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="examples/hero/img/gearbox_housing_dark.png">
  <img alt="Placeholder: render of the gearbox housing example part" src="examples/hero/img/gearbox_housing.png" width="280">
</picture>
</td>
<td>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="examples/hero/img/spindle_shaft_dark.png">
  <img alt="Placeholder: render of the spindle shaft example part" src="examples/hero/img/spindle_shaft.png" width="280">
</picture>
</td>
</tr>
<tr>
<td>Sheet with views, dimensions and balloons (SVG, PDF, DXF)</td>
<td>Operations, work centers, setup and run minutes per part</td>
<td>Characteristics with nominal, tolerance, gauge and sampling</td>
</tr>
</table>

These images are placeholders: they show the [example parts](examples/hero/) until the pipeline produces real drawings, routings and inspection plans for them.

## Pipeline

```mermaid
flowchart LR
  A[STEP file] --> B[Geometry<br/>features, stock, setups]
  B --> C[Routing<br/>operations, setup + run times]
  B --> D[Inspection plan<br/>characteristics, gauges]
  C --> D
  D --> E[Drawing<br/>views, dimensions, balloons]
  C & D & E --> F{Engineer review}
  F -- edit / flag --> F
  F -- approve --> G[Release]
  G --> H[(Carbon ERP)]
  H -- read back --> I[Diff = empty?]
```

Every operation, characteristic and drawing has a `ready` flag. A line is `ready` only if it passed every check and its confidence score is above a threshold measured on the testbench. Anything else is shown to the reviewer with a reason.

## Quickstart

```sh
git clone https://github.com/jeranaias/opentraveler && cd opentraveler
docker compose up                      # API, review UI and a mock Carbon backend
python examples/hero/make_all.py       # writes 8 sample STEP files to examples/hero/out/
```

Open the review UI at http://localhost:5173, upload a part from `examples/hero/out/`, review and approve it, then release it to the mock Carbon backend. The compose file and the UI are still in progress; see [Status](#status).

<details>
<summary>Run without Docker</summary>

```sh
uv sync --python 3.12
uv run uvicorn mfgr.api.app:app --port 8000
cd web && npm install && npm run dev
```

The Python package is named `mfgr` for now and will be renamed.
</details>

## How it stays right

The rule is that no error passes silently: a line marked `ready` has been checked, and everything else carries a reason.

- **Numbers come from code.** Times, dimensions and tolerances are calculated from geometry, shop data and fitted models. A language model never writes a number.
- **Every line has a reason or a pass.** If a 47 H7 bearing bore has no tolerance in the STEP file, the characteristic is flagged `tolerance from default, confirm` and not marked ready.
- **Calibrated confidence.** Run times carry a conformal prediction interval. If the interval is wider than the shop allows (for example a 12 min op with a ±6 min interval), the operation is flagged.
- **Cross-checks.** Every hole on the drawing has a characteristic, every characteristic has an operation, every operation fits its work center envelope. A missing link blocks `ready`.
- **Missing inputs become questions.** No material or lot size means the draft asks for it instead of guessing.
- **Release is read back.** After writing to Carbon, the item, make method, operations and inspection plan are read back and compared with the draft. A non-empty diff fails the release.
- **Testbench.** Synthetic parts with known answers run end to end. Escaped errors (a wrong value marked `ready`) are counted and published on the [results page](https://jeranaias.github.io/opentraveler/results/).

<details>
<summary>What a reviewer sees for a flagged line</summary>

```
OP 20  VMC setup 2 (bottom)          setup 35 min   run 6.4 min   FLAGGED
       reason: 2 holes have no access direction from setup 1 or 2; check fixturing
C014   Bore dia 47.000 +0.025/-0.000  bore gauge     every part   FLAGGED
       reason: tolerance from default (no PMI in STEP)
```
</details>

## Status

| Area | State |
|---|---|
| Canonical data model and module contracts | Works |
| Example parts (8 STEP models with metadata) | Works |
| Geometry analysis (features, stock, setups) | In progress |
| Routing with setup and run times | In progress |
| Inspection plan | In progress |
| 2D drawing (SVG, PDF, DXF) | In progress |
| Carbon release with read-back diff | In progress |
| API and MCP server | In progress |
| Review web UI | In progress |
| Testbench with published results | In progress |
| Docker compose quickstart | Planned |
| Sheet metal flat patterns, weldments | Planned |
| Learning from reviewer edits | Planned |

## Carbon ERP

- Release uses the Carbon API, which requires a Carbon **Business plan** API key.
- Release respects Carbon's API rate limits: calls are batched and retried with backoff, and `ReleaseResult.calls` reports how many were made.
- Without a key you can use the mock backend, which the tests and the demo use.

Works with Carbon ERP; not affiliated with Carbon Manufacturing Systems. No Carbon code is used; Carbon is AGPL and this project only uses its public interface (table, column and route names).

## Licensing

- Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
- Dependencies are permissive (MIT, BSD, Apache-2.0). The one exception is OCCT (via OCP / build123d), which is LGPL-2.1 and is used unmodified as a dynamically loaded library. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
