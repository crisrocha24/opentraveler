# OpenTraveler

OpenTraveler reads a STEP file and drafts a routing with setup and run times, an inspection plan and a 2D drawing. An engineer reviews and approves the draft, and Release writes it into [Carbon ERP](https://carbon.ms) and reads it back.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![CI](https://github.com/jeranaias/opentraveler/actions/workflows/ci.yml/badge.svg)](https://github.com/jeranaias/opentraveler/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
[![Testbench](https://img.shields.io/endpoint?url=https%3A%2F%2Fjeranaias.github.io%2Fopentraveler%2Fstatus%2Ftestbench.json)](https://jeranaias.github.io/opentraveler/results/)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="examples/hero/img/robot_elbow_bracket_dark.png">
  <img alt="OT-1001, a robot arm elbow link bracket in 6061-T6, one of the eight example parts" src="examples/hero/img/robot_elbow_bracket.png" width="720">
</picture>

<img alt="Review UI: open OT-1001, step through its machining setups, select a flagged line, approve and release to a mock Carbon backend" src="docs/media/demo.gif" width="720">

<sub>The review UI in mock mode with sample data, recorded from the mock build (`web/`). Open a part, step through its setups, select a flagged line, approve, release.</sub>

> Work in progress, built in public. What works today and what does not is listed under [Status](#status).

## Measured so far

| What | Result | Source |
|---|---|---|
| Releases through the DB test backend (self-hosted Carbon, direct database) | **100 / 100** passed, empty read-back diff; median 83 ms, p95 107 ms per release | [`docs/status/carbon_db.json`](docs/status/carbon_db.json) |
| Releases through the HTTP backend against a mock validated request-by-request against Carbon's live OpenAPI spec | **31 / 31** passed | [`docs/status/carbon_http.json`](docs/status/carbon_http.json) |
| Carbon, API and MCP tests in the DB run (9 test files) | **76 / 76** passed | [`docs/status/carbon_db.json`](docs/status/carbon_db.json) |
| Example part OT-1001 released end to end (DB test backend) | item, make method and inspection plan written to self-hosted Carbon, read-back diff empty; 2 lines left flagged for the engineer (outside-processing supplier, stock material mapping) | [`docs/status/carbon_db.json`](docs/status/carbon_db.json); screenshot below |
| Example parts analyzed by the geometry module | 8 parts, 651 B-rep faces, 293 features | `examples/hero/site_assets.py` |

In the DB run, the release mix is 25 parts, each released new, re-released unchanged, re-released with a routing change and re-released unchanged again. Each release also writes a stock line, outside-processing terms and the approval record. Release writes, then reads everything back and compares it with the approved draft; any difference fails the release.

<img alt="OT-1001 bill of process in Carbon's own interface after release through the DB test backend, on a self-hosted Carbon instance" src="docs/media/carbon-ot1001-bill-of-process.jpg" width="720">

<sub>OT-1001 in Carbon's own interface: a real self-hosted Carbon instance, released through the DB test backend, 2026-11-27. The routing is that run's draft; routing times are still being calibrated.</sub>

<sub>No live HTTP run exists yet: live API keys need Carbon's API_KEYS entitlement, which the community edition lacks. HTTP numbers above come from a mock that validates each request against Carbon's live OpenAPI spec.</sub>

## The review UI

Screenshots of the review UI in mock mode with sample data (mock Carbon backend). Light versions are in [`docs/media/`](docs/media/).

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/media/ui-parts-light.png">
  <img alt="Parts list: each draft as a card with its model, status, flagged lines, cycle time, operation and check counts" src="docs/media/ui-parts-dark.png" width="900">
</picture>

<sub>Parts list. Every draft waits for review before release.</sub>

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/media/ui-review-light.png">
  <img alt="Draft review for OT-1001: 3D model coloured by setup with the approach direction, lot timeline and routing with estimate ranges and flagged lines" src="docs/media/ui-review-dark.png" width="900">
</picture>

<sub>Draft review: the model, coloured by setup, next to the lot timeline and the routing. A flagged line opens with its reason and its estimates.</sub>

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/media/ui-release-light.png">
  <img alt="Release dialog: six steps from part to read-back, ending with the Carbon ids for the part, make method, operations and inspection plan" src="docs/media/ui-release-dark.png" width="520">
</picture>

<sub>Release: six steps, then the ids the mock Carbon backend returned and the read-back result.</sub>

## Quickstart

```sh
git clone https://github.com/jeranaias/opentraveler && cd opentraveler
docker compose up --build              # API + review UI on http://localhost:8000, mock Carbon
python examples/hero/make_all.py       # 8 example STEP files in examples/hero/out/
```

Open http://localhost:8000, upload a STEP file from `examples/hero/out/`, answer the draft's questions, review the flagged lines, approve and release. Releases go to an in-process mock Carbon unless you set a backend. The first `--build` takes a few minutes; later starts take seconds.

To release into a real Carbon:

```sh
CARBON_BACKEND=http CARBON_API_URL=https://carbon.example.com CARBON_API_KEY=crbn_xxx docker compose up
```

More in [docs/QUICKSTART.md](docs/QUICKSTART.md): the HTTP flow step by step, every endpoint, local development without Docker, and the MCP server (`docker compose --profile mcp up`).

## Built for real shops

| | What it is |
|---|---|
| [Pilot playbook](docs/pilot-playbook.md) | Five parts you have already made, measured against your routings, prints and job actuals. You set the pass rule before you start. |
| [Shop setup](docs/shop-setup.md) | Work centers, rates and materials as CSV, and job history exported from your ERP. Replaces the fictional demo shop. |
| [AS9102 Forms 1-3](docs/exports.md#as9102) (.xlsx) | Form 3 has one row per characteristic, numbered by balloon. Serial, PO and signatures are left blank for you. |
| [Shop-floor traveler](docs/exports.md#traveler) (PDF) | Operations, lot hours, sign-off columns, checks by operation and a barcode. Watermarked NOT APPROVED until approval. |
| [QIF 3 characteristics](docs/exports.md#qif-3) | Seeds a CMM program's characteristic list. No product geometry or datum frame yet. |
| [Quote sheet](docs/exports.md#quote) (CSV) | Setup and run cost per operation, cost per part at 1, 5, 25 and 100. Material and outside processing are left blank. |
| [On-prem, air-gapped, ITAR / CUI](docs/on-prem-itar.md) | No telemetry, model calls or update checks. The only outbound connection is the Carbon backend you configure. Not legal advice. |
| [Revisions and ECOs](docs/revision-eco.md) | Approval is signed with a content hash. Editing a released draft creates a new revision. Lists what an ECO process still needs. |

**Units:** exports display inches today (`?units=in`; limits converted and rounded inward). Drafts, the review UI and drawings are in millimetres; full inch mode is [planned](docs/units-imperial.md).

## Pipeline

```mermaid
flowchart LR
  A[STEP file] --> B[Geometry<br/>features, stock, setups]
  B --> C[Routing<br/>operations, setup + run times]
  B --> D[Inspection plan<br/>characteristics, gauges]
  C --> D
  D --> E[Drawing<br/>views, dimensions, balloons]
  C & D & E --> F{Engineer review}
  F -- edit / answer / flag --> F
  F -- approve --> G[Release]
  G --> H[(Carbon ERP)]
  H -- read back --> I[Diff empty?]
```

## How it stays right

No error passes silently: a line marked `ready` has passed every check, and everything else carries a reason the engineer can act on.

- **Numbers come from code.** Times, dimensions and tolerances are calculated from geometry, shop data and fitted models. A language model never writes a number.
- **Every line has a reason or a pass.** If a 47 H7 bearing bore has no tolerance in the STEP file, the characteristic is flagged `tolerance from default, confirm` and not marked ready.
- **Calibrated confidence.** Run times carry a prediction interval. If the interval is wider than the shop allows, the operation is flagged.
- **Cross-checks.** Every hole on the drawing has a characteristic, every characteristic has an operation, every operation fits its work center. A missing link blocks `ready`.
- **Missing inputs become questions.** No material or lot size means the draft asks instead of guessing.
- **Nothing is released without a named approval**, and approval is refused while a line is flagged unless the engineer accepts it by name.
- **Release is read back.** Item, make method, operations and inspection plan are read back from Carbon and compared with the draft. A non-empty diff fails the release.
- **Testbench.** Parts with known answers run end to end; escaped errors (a wrong value marked `ready`) are counted and published on the [results page](https://jeranaias.github.io/opentraveler/results/).

<details>
<summary>What a reviewer sees for a flagged line (format example, not output from a run)</summary>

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
| Geometry: features, stock, setups, per-face GLB | Works on the example parts; testbench scoring in progress |
| Routing with setup and run times | Drafts routings; times being calibrated against shop history |
| Inspection plan | Drafts plans; characteristic counts being reviewed |
| 2D drawing (SVG, PDF, DXF) | In progress; sheets are published after they pass the drawing checker |
| Release to Carbon with read-back diff | DB test backend: 100/100 against self-hosted Carbon. HTTP backend: tested against a mock validated against Carbon's OpenAPI spec; no live HTTP run yet |
| API and MCP server | Works (part of the 76/76 above) |
| Review web UI | Works in mock mode with sample data (screenshots above) |
| Docker compose | Works (`docker compose up --build`) |
| Exports: AS9102 Forms 1-3, traveler PDF, QIF 3, quote CSV | Work on any draft; unapproved drafts are marked. QIF has characteristics only |
| Inch units | In exports today; full inch mode planned |
| Testbench with published results | Rerun in progress after the accuracy fixes; earlier results withdrawn |
| Sheet metal flat patterns, weldments | Planned |
| Learning from reviewer edits | Planned |

## Carbon ERP

- Three backends: `http` (the official Carbon API; needs an API key, which Carbon includes on its **Business plan**), `db` (direct Postgres, for a self-hosted test instance only) and `mock` (default; used by the tests and the demo).
- The API backend batches calls, retries throttled calls with backoff and reports the number of calls in `ReleaseResult.calls`, so it stays inside Carbon's rate limits.
- Release is idempotent: releasing the same draft twice creates no duplicates.

Works with Carbon ERP; not affiliated with Carbon Manufacturing Systems. No Carbon code is used; Carbon is AGPL and this project only uses its public interface (table, column and route names).

## Licensing

- Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
- Dependencies are permissive (MIT, BSD, Apache-2.0). The one exception is OCCT (via OCP / build123d), which is LGPL-2.1 and is used unmodified as a dynamically loaded library. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
