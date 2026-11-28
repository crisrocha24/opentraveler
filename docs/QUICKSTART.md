# Quickstart

STEP in, drafted routing with times, inspection plan and drawing out. An engineer
reviews, edits and approves; Release writes the approved draft into Carbon ERP.
Nothing is released without a named approval.

## Run it (Docker, one command)

```sh
docker compose up --build
```

Open http://localhost:8000. The review UI is served at `/` when it is built into
the image, the API at `/` and `/api`, and the OpenAPI docs at `/docs`. Data
(SQLite database, uploads, generated files) lives in the `mfgr-data` volume.

By default releases go to the in-process mock Carbon. To write into a real
Carbon, set the backend in the environment or in a `.env` file next to
`docker-compose.yml`:

| Variable | Meaning |
|---|---|
| `CARBON_BACKEND` | `mock` (default), `http` (official Carbon API) or `db` (direct Postgres, self-hosted test instance only) |
| `CARBON_API_URL` | Carbon API base URL (`http`) |
| `CARBON_API_KEY` | Carbon API key, `crbn_...` (`http`) |
| `CARBON_DB_URL` | Postgres DSN (`db`) |
| `MFGR_SHOP_CONFIG` | Path to a ShopConfig JSON (work centers, rates, materials); default is the demo shop |
| `MFGR_DATA_DIR` | Where the database and files go (`/data` in the container) |
| `MFGR_MAX_UPLOAD_MB` | Upload limit, default 200 |

```sh
CARBON_BACKEND=http CARBON_API_URL=https://carbon.example.com CARBON_API_KEY=crbn_xxx docker compose up
```

`docker compose --profile mcp up` also starts the MCP server on
http://localhost:8765/mcp (see [mcp.md](mcp.md)).

## Run it (local, for development)

```sh
uv sync
uv run uvicorn mfgr.api.app:app --reload --port 8000
# UI: (cd web && npm install && npm run build)  -> served from web/dist
```

## The flow over HTTP

```sh
# 1. upload a STEP file; drafting runs in the background
curl -F file=@bracket.step -F part_number=BRK-100 -F revision=A localhost:8000/parts
#  -> {"draft_id": "3f2a...", "state": "pending"}

# 2. poll until drafted (202 while drafting), then see what needs the engineer
curl localhost:8000/drafts/3f2a...
curl localhost:8000/drafts/3f2a.../flags

# 3. answer questions (re-drafts routing, inspection and drawing)
curl -X POST localhost:8000/drafts/3f2a.../answers -H 'X-User: j.smith' \
  -H 'content-type: application/json' -d '{"answers": {"material": "6061-T6", "quantity": 25}}'

# 4. edit or confirm lines; an edited line becomes ready ("engineer confirmed")
curl -X PATCH localhost:8000/drafts/3f2a.../routing/operations/20 -H 'X-User: j.smith' \
  -H 'content-type: application/json' -d '{"setup_min": 60}'
curl -X PATCH localhost:8000/drafts/3f2a.../inspection/C002 -H 'X-User: j.smith' \
  -H 'content-type: application/json' -d '{}'          # confirm as drafted

# 5. approve (refused while a line is flagged, unless listed in "accept")
curl -X POST localhost:8000/drafts/3f2a.../approve -H 'content-type: application/json' \
  -d '{"user": "j.smith", "accept": []}'

# 6. release (approved drafts only) and follow the job
curl -X POST localhost:8000/drafts/3f2a.../release -H 'content-type: application/json' -d '{"user": "j.smith"}'
curl localhost:8000/jobs/job_...
```

## API

| Method | Path | Notes |
|---|---|---|
| GET | `/health` | Also shows which Carbon backend is configured |
| POST | `/parts` | multipart: `file` (.step/.stp), `part_number`, `revision`, `description`, `material`, `quantity`, `finish`, `user`. Returns `draft_id`; 202 |
| GET | `/parts/{id}` | Drafting state: pending, running, done, failed (+ error) |
| GET | `/drafts` | `{"drafts": [...], "pending": [...]}` |
| GET | `/drafts/{id}` | The Draft plus `flags`, `lineage` (revision, parent, superseded_by) and `approval`. 202 `{state}` while drafting |
| GET | `/drafts/{id}/flags` | Open questions and lines not ready, with reasons and refs (`question:<n>`, `op:<seq>`, `char:<id>`, `drawing`) |
| GET | `/drafts/{id}/audit` | The append-only audit trail |
| PATCH | `/drafts/{id}/routing/operations/{seq}` | Editable: work_center_id, process_id, description, setup_min, run_min_per_part, machine_min_per_part, feature_ids, inspection_characteristic_ids |
| PATCH | `/drafts/{id}/inspection/{char_id}` | Editable: feature_id, description, nominal, plus, minus, unit, gauge, sampling, operation_seq, critical. The drawing is regenerated |
| POST | `/drafts/{id}/answers` | `{"answers": {"material"\|"quantity"\|"finish"\|"description"\|"revision": value}}` |
| POST | `/drafts/{id}/approve` | `{"user", "accept": [refs]}`; 409 with the open flags when refused |
| POST | `/drafts/{id}/release` | `{"user"}`; approved drafts only; 202 with `job_id` |
| GET | `/jobs/{id}` | queued, running, done, failed, with the Carbon ReleaseResult |
| GET | `/files/{draft_id}/{name}` | `glb`, `svg`, `pdf`, `dxf` (or the file name), and the stage JSON files |

Every route is also served under `/api`.

## Review rules

- Every change records who, when, the field, the old and the new value in an
  append-only audit table (the database rejects UPDATE and DELETE on it).
- Changes need a user: `X-User` header or a `user` field. The demo has no auth;
  `mfgr.api.auth.set_authenticator()` is the hook for real authentication, and an
  authenticated name overrides whatever the client claims.
- Approval is signed with the user, a timestamp and a SHA-256 of the approved
  content. A change after approval revokes it; release checks the hash.
- A released draft is frozen. Editing it creates a new revision (`<id>-r2`, ...)
  and the old one points to it in `lineage.superseded_by`.
- Answering a question re-drafts routing, inspection and drawing from the
  stored geometry; line edits made before the answer are replaced by the new
  draft (they stay in the audit trail).
