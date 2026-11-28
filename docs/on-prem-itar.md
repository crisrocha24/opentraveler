# On-prem, air-gapped and ITAR / CUI deployment notes

This page is for shops whose parts are export-controlled (ITAR/EAR) or Controlled Unclassified Information, and who must meet NIST SP 800-171 / CMMC Level 2. It covers deployment practice. It is not legal advice, and it does not make anyone compliant on its own: your System Security Plan decides.

## What leaves the building: nothing, if you configure it so

Verified in the code as of round 1:
- **No model calls, telemetry, analytics, CDN fonts or update checks** in `src/` or `web/src`. Every number is computed locally. The review UI is a static bundle served by the API.
- The **only outbound connection** is the configured Carbon backend:
  - `CARBON_BACKEND=mock` (the default) keeps everything in-process;
  - `http` talks to `CARBON_API_URL`;
  - `db` talks to `CARBON_DB_URL`.
- **For CUI, Carbon must be self-hosted inside the same boundary.** A hosted ERP outside your enclave is an outbound CUI flow and needs its own authorization (FedRAMP Moderate equivalency, a DFARS 252.204-7012 flow-down).

### Verify it yourself

Run the container on a network with no route out, then draft and release a part:

```sh
docker network create --internal mfgr-isolated
docker run --rm --network mfgr-isolated -p 127.0.0.1:8000:8000 -v mfgr-data:/data mfg-release:local
```

Upload, draft, approve and release (to the mock). Every step works. Anything that tried to reach the internet would fail loudly.

## Air-gapped install

The Dockerfile downloads node, npm packages, PyPI wheels and the uv binary at **build** time. Build outside the enclave, then move the image across with a hash:

```sh
# connected build machine
docker compose build
docker save mfg-release:local | gzip > mfg-release.tar.gz
sha256sum mfg-release.tar.gz > mfg-release.tar.gz.sha256

# transfer by your approved media procedure; inside the enclave:
sha256sum -c mfg-release.tar.gz.sha256
docker load < mfg-release.tar.gz
docker compose up -d          # no build step: the image is already present
```

Do the same for the Carbon images if you self-host Carbon. Record the image digest in your SSP's software inventory. Signed release images and an SBOM per release are on the gap list (G008).

## Access control and identity (800-171 3.1, 3.5)

Out of the box the API runs in **local mode**: no sign-in, and the acting user is whatever name the client sends. That is only acceptable for one person on their own machine. `/me`, the review UI and every audit row say `mode: local`. Since round 1, compose binds the API to `127.0.0.1` only. To serve the shop LAN, use **proxy mode** (built in, `src/mfgr/api/auth.py`):

1. Put a reverse proxy in front: Caddy, nginx, Traefik or IIS ARR.
   - Terminate **TLS** there (FIPS-validated modules if your SSP requires them).
   - Authenticate there against your IdP (AD/LDAP, Entra ID, Okta, Keycloak) with OIDC or forward-auth.
2. The proxy sets the verified user name in a header and **strips any copy that arrives from the client**.
3. Configure the API:

   | Variable | Example | Effect |
   |---|---|---|
   | `MFGR_AUTH_HEADER` | `X-Forwarded-User` | Turns on proxy mode. Requests without the header get 401; `X-User` and body `user` fields are ignored. |
   | `MFGR_AUTH_PROXY_SECRET` | a long random value | The proxy must also send it as `X-Proxy-Secret`, so a client that reaches the API around the proxy cannot claim an identity. Set it. |
   | `MFGR_AUTH_ROLES_HEADER` | `X-Forwarded-Groups` | Group list from the IdP. |
   | `MFGR_ROLE_REVIEWER_GROUP`, `MFGR_ROLE_APPROVER_GROUP` | `mfg-review`, `mfg-approve` | Which groups are reviewers (edit, confirm, answer, upload) and approvers (also approve and release). |
   | `MFGR_AUTH_ROLES` | `ann=approver,bo=reviewer` or a JSON file path | A static role map, when there is no group header. Without either, signed-in users are reviewers only. |

Every route requires the identity in proxy mode, read-only ones included. Each audit row records the user, how they were identified (mode and roles), the field, old and new values, and the reason.

Approvals are not rubber stamps:
- Confirming a line unchanged needs a reason.
- Accepting a flagged line needs a reason.
- Critical characteristics, print-required lines and the drawing each need their own explicit confirmation.
- A re-draft conflict (merge) cannot be accepted.

Not built yet (panel round 2, G047): separation of duties. An approver may approve a draft they edited themselves. If your quality system needs independence, enforce it procedurally, or split the reviewer and approver groups so nobody holds both.

The **MCP server** (`--profile mcp`) acts as the session identity, with no name arguments. In a CUI environment, either don't run it, or run it only with a local, approved model client inside the boundary, behind the same proxy.

## Data at rest

- Everything lives in the `mfgr-data` volume:
  - the SQLite database (drafts, audit, jobs);
  - the uploaded STEP files;
  - the generated drawings and exports.
- Put the volume on an encrypted disk (BitLocker, LUKS) inside the boundary.
- Back it up with your other CUI data. The audit table is append-only: SQLite triggers abort UPDATE and DELETE.
- Retention: the audit trail is needed for as long as your quality records are (often 10 years or more in aerospace). Export it with `GET /drafts/{id}/audit`.

## Secrets

- `CARBON_API_KEY` and `CARBON_DB_URL` are read from the environment.
  - Keep them out of `docker-compose.yml`: use an `.env` file with mode 600, or your orchestrator's secret store.
  - Don't paste them into support tickets.
  - `*_FILE` variables for Docker secrets are on the gap list (G038).
- Give the Carbon API key the smallest scope Carbon allows for items, methods and quality documents, and rotate it on staff changes.
- Document upload (drawing and STEP into the item's Files) uses Carbon's storage API. On the test instance it runs with the storage **service-role key**, which bypasses row-level security. Never configure that key on a production install. Keep the secrets file outside the repository and the data volume, readable only by the service account.
- The `db` backend is for a self-hosted **test** instance only. It connects with a role that bypasses Carbon's row-level security; never point it at production.

## Logs and audit (800-171 3.3)

- The application audit trail lives in the database. Container logs (`docker logs`) carry request lines.
- Ship both to your SIEM. A JSONL/syslog exporter for the audit table is on the gap list (G039).
- Uploaded file names are sanitised before they touch the disk; part numbers and descriptions appear in logs and in Carbon, so treat logs as CUI.

## Markings

Drawings, travelers and AS9102 forms carry part data. Today they have no field for:
- an export-control statement;
- a distribution statement;
- a CUI banner.

That is panel gap G029. Until it is closed, mark printed and exported documents per your marking procedure.

## Checklist

- [ ] Image built outside, digest recorded, loaded inside.
- [ ] API reachable only through the TLS proxy; the proxy authenticates against the IdP.
- [ ] Proxy mode on (`MFGR_AUTH_HEADER`, `MFGR_AUTH_PROXY_SECRET`); roles from IdP groups; `/me` shows `mode: proxy`.
- [ ] Carbon self-hosted inside the boundary (or the mock); no other outbound route.
- [ ] `mfgr-data` on encrypted storage, backed up, with retention set.
- [ ] Secrets out of compose files; Carbon key least-privilege.
- [ ] MCP server not running, or approved.
- [ ] Container and audit logs to the SIEM.
