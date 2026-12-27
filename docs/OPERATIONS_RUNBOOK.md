# Agentic Diligence (AGD) v1.0.0 — Production Operations Runbook

**Live Production URL:** `https://agentic-diligence.onrender.com/`  
**Deployment Model:** Render Free Docker Web Service (`render.yaml`) + Neon Serverless PostgreSQL (`postgresql+psycopg://`)  
**Container Portability:** Drop-in compatible with GCP Cloud Run (non-root UID `10001`, `$PORT`, `--proxy-headers`).

---

## 1. Production Topology & Resource Envelope

```mermaid
flowchart LR
    User["Visitor / Browser / API Client"] -->|"HTTPS (TLS terminated by Render)"| RenderProxy["Render Edge Proxy (--proxy-headers)"]
    RenderProxy -->|"HTTP :10000"| Container["Docker Container (python:3.12-slim, UID 10001 agd)"]
    subgraph Container["Container Envelope (512 MB RAM / 1 Uvicorn Worker)"]
        Entry["scripts/entrypoint.sh (alembic upgrade head)"]
        App["FastAPI + Uvicorn (--workers 1)"]
        Tmp["/tmp/agd-artifacts (PDFs, Bundles, Samples)"]
        Entry --> App
        App --> Tmp
    end
    App -->|"postgresql+psycopg:// (?sslmode=require, pool_pre_ping=True, pool_size=5)"| Neon["Neon Free PostgreSQL (0.5 GB Storage, Auto-Suspend)"]
    CI["GitHub Actions (.github/workflows/ci.yml)"] -->|"PR / Push to main"| AutoDeploy["Render Blueprint Auto-Deploy"]
```

### Resource Envelope & Guardrails

| Component | Tier Limit / Spec | AGD Configuration |
| :--- | :--- | :--- |
| **Web Compute (Render Free)** | `512 MB` RAM, shared CPU, sleeps after ~15 min idle | Single Uvicorn process (`--workers 1`), `MAX_UPLOAD_BYTES=2097152` (2 MB), non-root `agd` (`UID 10001`). |
| **Filesystem** | Ephemeral container filesystem | `HOME=/tmp`, `AGD_DEFAULT_OUTPUT_DIR=/tmp/agd-artifacts` (app dir `/app` stays read-only safe). |
| **Database (Neon Free)** | `0.5 GB` storage, auto-suspend on idle | [app/db/url.py](../app/db/url.py) normalizes `postgres://` → `postgresql+psycopg://` + `sslmode=require`; [session.py](../app/db/session.py) sets `pool_pre_ping=True`, `pool_recycle=300`, `pool_size=5`, `max_overflow=5`. |
| **Public Write Protection** | Open internet endpoint | `PUBLIC_DEMO_READONLY=true` + `INGEST_RATE_LIMIT_REQUESTS=30` / `60s` protects Neon storage & Render RAM. |

---

## 2. Environment Variable Matrix

All defaults and parsing logic live in [app/config.py](../app/config.py), [render.yaml](../render.yaml), and [scripts/entrypoint.sh](../scripts/entrypoint.sh).

| Variable | Local Default | Render Public Demo (`render.yaml`) | Private Enterprise Setting | Security / Operational Impact |
| :--- | :--- | :--- | :--- | :--- |
| `DATABASE_URL` | `sqlite:///./agentic_diligence.db` | Neon secret (`sync: false`) | Managed Postgres secret | Normalized via `urllib.parse` to `postgresql+psycopg://` with `sslmode=require` on remote hosts. |
| `PORT` | `8000` | `10000` | `8080` (Cloud Run) / `8000` | HTTP bind port consumed by `scripts/entrypoint.sh` and `Dockerfile` `HEALTHCHECK`. |
| `RUN_MIGRATIONS` | `true` *(in entrypoint)* | `true` | `true` *(or `false` in pre-deploy job)* | Executes `alembic upgrade head` in `scripts/entrypoint.sh` prior to Uvicorn startup. |
| `AUTO_CREATE_TABLES` | `True` | `false` | `false` | Disables `Base.metadata.create_all()` at startup so Alembic owns PostgreSQL DDL cleanly. |
| `SEED_DEMO_ON_EMPTY` | `False` | `true` | `false` | Runs `seed_demo_if_empty()` at startup **only when `companies` row count is `0`**. |
| `PUBLIC_DEMO_READONLY` | `False` | `true` | `false` | Rejects unauthenticated or `Viewer`/`IngestKey` mutating writes (`POST/PUT/PATCH/DELETE`) with `403`, while permitting `GET`, `/health`, `/api/v1/samples/acmeai/*`, and stateless verification/stress-test POSTs. |
| `AUTH_REQUIRED` | `False` | `false` | `true` | Requires `X-API-Key` or `Authorization: Bearer` across all authenticated endpoints. |
| `CORS_ALLOW_ORIGINS` | `"*"` | `""` | Explicit UI origins CSV | Empty string `""` disables `CORSMiddleware` completely for same-origin security. |
| `AGD_DEFAULT_OUTPUT_DIR` | `"."` | `"/tmp/agd-artifacts"` | `"/tmp/agd-artifacts"` or mounted volume | Base writable directory for PDF reports, ZIP bundles, and compiled sample memos. |
| `MAX_UPLOAD_BYTES` | `26214400` (`25 MB`) | `2097152` (`2 MB`) | `10485760` (`10 MB`) | Caps raw JSON/OTLP ingestion payloads before parsing to prevent container OOM. |
| `INGEST_RATE_LIMIT_REQUESTS` | `300` | `30` | `300` | Per-`(org_id, api_key_id)` sliding-window ingestion quota (`429 Retry-After`). |
| `INGEST_RATE_LIMIT_WINDOW_SECONDS` | `60` | `60` | `60` | Sliding-window duration in seconds (`app/ingestion/rate_limit.py`). |
| `INGEST_ASYNC_BYTE_THRESHOLD` | `262144` (`256 KB`) | `262144` | `262144` | Payloads larger than threshold queue asynchronously via `202 Accepted`. |
| `INGEST_ASYNC_SPAN_THRESHOLD` | `100` | `100` | `100` | Trace batches with `>100` spans queue asynchronously via `202 Accepted`. |
| `DEMO_VIDEO_URL` / `DEMO_AUDIO_URL` | `None` | Unset | Optional CDN URL | External media URLs without bundling binary `.mp4`/`.wav` assets into Git/Docker. |

---

## 3. Boot Sequence, Verification & Local Dev Maintenance

### 3.1 Production Boot Chain
1. [Dockerfile](../Dockerfile) builds a two-stage `python:3.12-slim` image, installs runtime dependencies from `pyproject.toml` into `/opt/venv` (excluding dev-only `pytest`/`ruff`), creates `/tmp/agd-artifacts` owned by non-root `agd:agd` (`UID 10001`), and sets `ENTRYPOINT ["/app/scripts/entrypoint.sh"]`.
2. [scripts/entrypoint.sh](../scripts/entrypoint.sh) ensures `${AGD_DEFAULT_OUTPUT_DIR:-/tmp/agd-artifacts}` exists, runs `alembic upgrade head` (when `RUN_MIGRATIONS=true`), and `exec`s `uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 --proxy-headers --forwarded-allow-ips='*'`.
3. FastAPI `lifespan` ([app/main.py](../app/main.py)) calls `init_db()` (ensuring `DEFAULT_ORG_ID = "org-default"` exists without re-creating Alembic-managed tables) and `seed_demo_if_empty()` (seeding 3 deduplicated AcmeAI scenarios when `companies` is empty).
4. Render's `healthCheckPath: /health` probes `GET /health`, executing `SELECT 1` against Neon.

### 3.2 Post-Deploy Smoke Verification Script

Run after every Render deploy or rollback:

```bash
BASE_URL="https://agentic-diligence.onrender.com"

# 1. Health & Neon DB connectivity (expect HTTP 200 {"status":"ok","database":"ok",...})
curl -fsS "${BASE_URL}/health"
echo ""

# 2. Public Marketing Site & Workspace Shell (expect HTTP 200)
curl -fsS -o /dev/null -w "landing:%{http_code}\n" "${BASE_URL}/"
curl -fsS -o /dev/null -w "app:%{http_code}\n" "${BASE_URL}/app"
curl -fsS -o /dev/null -w "docs:%{http_code}\n" "${BASE_URL}/api/docs"

# 3. Genuine Sample Deliverables (PDF + CycloneDX 1.6 AI-BOM)
curl -fsS "${BASE_URL}/api/v1/samples/acmeai/ic-memo.pdf" -o /tmp/acmeai_sample.pdf
head -c 8 /tmp/acmeai_sample.pdf
curl -fsS "${BASE_URL}/api/v1/samples/acmeai/cyclonedx-aibom.json" | python -m json.tool | head -n 20

# 4. Confirm Public Read-Only Write Guard (expect HTTP 403 + mode=PUBLIC_DEMO_READONLY)
curl -s -o /dev/stderr -w "\nwrite_guard_http:%{http_code}\n" \
  -X POST "${BASE_URL}/api/v1/projects" \
  -H "Content-Type: application/json" \
  -d '{"name":"unauthorized-write-check"}'

# 5. Confirm Stateless Stress Simulator Remains Accessible (expect HTTP 200)
FIRST_ID=$(curl -fsS "${BASE_URL}/api/v1/companies" | python -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")
curl -fsS -X POST "${BASE_URL}/api/v1/companies/${FIRST_ID}/stress-test" \
  -H "Content-Type: application/json" \
  -d '{"volume_multiplier":2.0}' | head -c 240
echo ""
```

### 3.3 Local Dev Quick-Start & Test Isolation Rules

- **Clean Local Demo DB Reset:**
  ```bash
  agd db reset --seed-demo
  # or: python scripts/reset_dev_db.py
  ```
  Wipes polluted rows in local `agentic_diligence.db` and seeds the 3 clean AcmeAI benchmark projects. **Never run `agd db reset` when `DATABASE_URL` points at production Neon.**
- **Pytest Isolation Invariant ([tests/conftest.py](../tests/conftest.py)):**
  - `tests/conftest.py` redirects `DATABASE_URL` and `AGD_DEFAULT_OUTPUT_DIR` to an ephemeral `TemporaryDirectory` *at import time* before `app.config` loads, ensuring `pytest` never touches `agentic_diligence.db` or repo root files.

---

## 4. Incident Response Playbooks

### P1 — `/health` Returning `503` or Neon Connection / TLS Errors
- **Symptoms:** Render health probe fails or `/health` returns `503 {"status":"degraded","database":"unavailable"}`; logs show `OperationalError` / SSL error / `server closed the connection unexpectedly`.
- **Triage:**
  ```bash
  curl -i https://agentic-diligence.onrender.com/health
  ```
  Check Render logs and Neon Console (**Compute -> Active/Suspended** & **Storage usage**).
- **Common Root Causes & Resolution:**
  1. **Neon Compute Idle Wake-up:** First request after auto-suspend can wait ~1–3s; `pool_pre_ping=True` in [app/db/session.py](../app/db/session.py) automatically discards stale sockets and retries cleanly. Retry `/health`.
  2. **Rotated / Mismatched `DATABASE_URL` Password:** Verify `DATABASE_URL` in Render **Environment** matches Neon Console (`postgresql://...` — [url.py](../app/db/url.py) appends `sslmode=require` and converts to `postgresql+psycopg://`). Restart service after updating secret.
  3. **Neon Storage Quota (0.5 GB) Exhausted:** Inspect largest tables (`spans`, `traces`, `payload_provenance`, `reports`) via Neon SQL Editor and purge obsolete synthetic/test targets.

### P2 — Render `512 MB` RAM OOM / Container Restart During Ingestion or PDF Export
- **Symptoms:** Render Events shows `Out of memory (used over 512MB)` / `SIGKILL` during bulk trace upload or report build.
- **Triage:** Check Render **Metrics -> Memory** and correlate with `POST /v1/traces`, `POST /api/v1/projects/{id}/ingest`, or `GET /api/v1/samples/acmeai/ic-memo.pdf` requests.
- **Resolution:**
  1. Confirm `MAX_UPLOAD_BYTES=2097152` (2 MB) and `--workers 1` are active in Render env & [entrypoint.sh](../scripts/entrypoint.sh).
  2. Confirm `INGEST_ASYNC_BYTE_THRESHOLD=262144` and `INGEST_ASYNC_SPAN_THRESHOLD=100` are active so medium batches defer to background processing without multiplying simultaneous in-memory parses.
  3. Lower `MAX_UPLOAD_BYTES` to `1048576` (1 MB) if heavy concurrent traffic triggers bursts on the free tier.

### P3 — Alembic Migration Failure or Schema Drift on Deploy
- **Symptoms:** Deploy exits non-zero inside `scripts/entrypoint.sh` during `alembic upgrade head`.
- **Triage (against target DB URL in safe staging/local shell):**
  ```bash
  alembic current
  alembic heads
  alembic check
  alembic upgrade head --sql   # Inspect exact DDL before applying
  ```
- **Resolution:**
  1. Verify `AUTO_CREATE_TABLES=false` on Postgres so `init_db()` never creates unversioned tables ahead of Alembic.
  2. If a failed migration left a half-applied DDL change in dev/staging, restore from Neon's instant branch point-in-time recovery before retrying deploy; on production, fix forward with a new Alembic revision tested against PostgreSQL offline DDL (`alembic upgrade head --sql`).

### P4 — Polluted / Missing Demo Projects in Public Workspace
- **Symptoms:** `/app` or target switcher shows missing projects on a fresh DB, or duplicate targets in local dev.
- **Triage:**
  ```bash
  curl -fsS https://agentic-diligence.onrender.com/api/v1/companies | python -m json.tool
  ```
- **Resolution:**
  - **Fresh Empty Neon DB (`0` rows):** Confirm `SEED_DEMO_ON_EMPTY=true` in Render Environment and trigger a manual restart (`seed_demo_if_empty()` runs once safely when `companies` count is `0`).
  - **Local Dev DB Polluted:** Run `agd db reset --seed-demo` locally.

### P5 — Rate-Limit `429` Bursts or Public Demo Abuse
- **Symptoms:** Ingestion callers receive `429 Too Many Requests` with `Retry-After` header, or public visitors attempt unauthorized writes.
- **Triage:**
  - Inspect `audit_logs` (`GET /api/v1/audit-logs` with an `Admin`/`Auditor` key) for spikes in `INGEST_TELEMETRY` / `REPORT_EXPORT`.
- **Resolution:**
  1. Verify `PUBLIC_DEMO_READONLY=true` and `CORS_ALLOW_ORIGINS=""` are set on the public Render service.
  2. Adjust `INGEST_RATE_LIMIT_REQUESTS` / `INGEST_RATE_LIMIT_WINDOW_SECONDS` in Render env (remember `SlidingWindowRateLimiter` is in-memory per process; restarting resets buckets).
  3. Revoke any compromised `TenantApiKey` (`is_active = False` in `tenant_api_keys`).

### P6 — `agd verify <bundle.zip>` Returns Non-Zero Exit (`exit 1`)
- **Symptoms:** Offline verification reports `INVALID`, tampered SHA-256 checksum, missing file, or invalid Ed25519 signature.
- **Triage:**
  ```bash
  agd verify path/to/diligence_bundle.zip
  agd verify path/to/diligence_bundle.zip --pubkey path/to/expected_public_key.pem
  ```
- **Resolution:**
  1. **Altered/Missing Files in JSON Output:** One or more ZIP entries do not match `audit_manifest.json` file digests — treat bundle as tampered and re-export from an immutable `Report` (`POST /api/v1/reports/bundle`).
  2. **Signature Mismatch with `--pubkey`:** Compare `public_key_fingerprint` in `audit_manifest.json` against the expected auditor key (`AUDIT_LOG` `BUNDLE_SIGN` event stores `public_key_fingerprint`) to distinguish key rotation/wrong PEM from payload tampering.

---

## 5. Release Management, Rollback & Disaster Recovery

### 5.1 Standard Release Workflow
1. Develop on a feature branch off `main`.
2. Run local release gates before pushing:
   ```bash
   ruff check app/ tests/
   pytest tests/ -q --tb=short
   npx playwright test --reporter=list
   cd extensions/vscode && npm run compile && npm run test:unit
   ```
3. Open a PR targeting `main`. `.github/workflows/ci.yml` enforces two blocking jobs:
   - `backend-lint-and-pytest`: `ruff check app/` + `pytest tests/ -q --tb=short`
   - `playwright-e2e`: `npx playwright test` (8 browser + visual regression checks; uploads `playwright-report/` & `test-results/` on failure)
4. Merge to `main` → Render Blueprint (`autoDeploy: true` in [render.yaml](../render.yaml)) builds the new container and switches traffic only after `GET /health` passes.

### 5.2 Application Rollback (Render)
1. In **Render Dashboard -> `agentic-diligence` -> Deploys**, select the last known-good commit deploy and click **Rollback to this deploy** (note: code rollback works immediately as long as no destructive Alembic downgrade was introduced; follow expand/contract schema migrations so old code stays compatible with newer columns).

### 5.3 Database Backup & Point-in-Time Restore (Neon)
- Neon automatically retains branch history (Free plan window per Neon project settings).
- Before running risky maintenance or schema changes against production, create a safety snapshot branch using the Neon CLI or Console:
  ```bash
  neon branches create --name pre-release-backup-$(date +%Y%m%d) --project-id round-star-60549372
  ```
- To inspect or recover historical state without affecting live traffic, create a read/test branch at an earlier timestamp in Neon Console and point a local shell (`DATABASE_URL=...`) at the recovery branch.

### 5.4 Optional Free-Tier Keep-Warm Monitor
- Render's free web service spins down after ~15 minutes of zero inbound HTTP traffic (~30–50s cold start on next hit).
- For demo sessions requiring instant response, configure an external HTTP monitor (e.g., UptimeRobot) on `GET https://agentic-diligence.onrender.com/health` every 10–14 minutes. Note that each `/health` ping executes `SELECT 1` and briefly wakes Neon compute if suspended; pause the monitor when continuous availability is not needed to conserve Neon free compute-hour quota.
