# Free-Tier Deployment Guide (Render + Neon PostgreSQL, Portable to GCP Cloud Run)

Agentic Diligence (AGD) ships with a hardened, non-root multi-stage `Dockerfile` (`python:3.12-slim`) that runs cleanly on **$0/month** infrastructure (**Render Free Docker Web Service** + **Neon Free Serverless PostgreSQL**) and deploys directly to **GCP Cloud Run** with zero code changes.

---

## 1. Provision Neon Free Serverless PostgreSQL

1. Create a free project in [Neon](https://neon.tech) (0.5 GB storage, auto-suspend enabled).
2. Copy the **Pooled** or **Direct** connection string from the Neon dashboard (e.g., `postgresql://user:pass@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require`).
3. **URL Normalization & Resilience:** AGD automatically:
   - Converts `postgres://` and `postgresql://` schemes to `postgresql+psycopg://` (`psycopg[binary]` v3) via `app/db/url.py` using `urllib.parse`.
   - Preserves existing Neon query parameters (`sslmode`, `channel_binding`, etc.) without duplication, and adds `sslmode=require` automatically if omitted on remote hosts.
   - Enables SQLAlchemy `pool_pre_ping=True`, `pool_recycle=300`, `pool_size=5`, `max_overflow=5` for graceful recovery after Neon scale-to-zero suspends.

---

## 2. Deploy on Render (Free Docker Tier via `render.yaml`)

1. Fork or connect this repository in the **Render Dashboard** → **New** → **Blueprint** (`render.yaml`).
2. When prompted for `DATABASE_URL`, paste your Neon PostgreSQL connection string.
3. On first boot, `scripts/entrypoint.sh` automatically:
   - Creates `/tmp/agd-artifacts` for writable report/PDF/bundle generation under non-root user `agd` (`UID 10001`).
   - Runs `alembic upgrade head` (`RUN_MIGRATIONS=true`, `AUTO_CREATE_TABLES=false`).
   - Idempotently seeds the 3 AcmeAI benchmark scenarios **only when `companies` is empty** (`SEED_DEMO_ON_EMPTY=true`), preserving all data across container restarts.
4. Render verifies readiness via `GET /health` (read-only `SELECT 1` database check).

### CORS Configuration

In `render.yaml`, `CORS_ALLOW_ORIGINS` is set to `""` (empty string) because FastAPI serves both the web UI and `/api/v1/*` on the same origin. An empty value disables wildcard `Access-Control-Allow-Origin: *` headers completely.

If you later host a separate frontend domain, set `CORS_ALLOW_ORIGINS` to a comma-separated allowlist:

```text
CORS_ALLOW_ORIGINS=https://app.example.com,https://admin.example.com
```

### Public Demo Security Posture (`PUBLIC_DEMO_READONLY=true`)

The public blueprint enables `PUBLIC_DEMO_READONLY=true` to protect Neon's 0.5 GB quota and Render's 512 MB RAM tier:
- **Allowed anonymously:** All UI pages, `GET` explorer/report endpoints, `/health`, `/api/v1/samples/acmeai/*`, and stateless verification/simulation POSTs (`/api/v1/packages/verify`, `/api/v1/bundles/verify`, `/api/v1/traces/segment`, `/api/v1/traces/metrics`, `/api/v1/companies/{id}/stress-test`).
- **Blocked anonymously (`403`):** State-mutating `POST`/`PATCH`/`DELETE` routes (project creation, trace upload, report generation) unless a valid `Admin` or `Auditor` `X-API-Key` / `Authorization: Bearer` header is supplied.

For private/enterprise interactive workspaces, set:
- `PUBLIC_DEMO_READONLY=false`
- `AUTH_REQUIRED=true`
- `SEED_DEMO_ON_EMPTY=false` (optional)
- `MAX_UPLOAD_BYTES=10485760` (10 MB)

---

## 3. Portable Deployment to GCP Cloud Run

The exact same container image runs on Cloud Run (using `$PORT=8080`, `--proxy-headers`, and non-root `/tmp/agd-artifacts`):

```bash
gcloud builds submit --tag gcr.io/<PROJECT_ID>/agentic-diligence .

gcloud run deploy agentic-diligence \
  --image gcr.io/<PROJECT_ID>/agentic-diligence \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 512Mi \
  --set-env-vars "RUN_MIGRATIONS=true,AUTO_CREATE_TABLES=false,SEED_DEMO_ON_EMPTY=true,PUBLIC_DEMO_READONLY=true,CORS_ALLOW_ORIGINS=,AGD_DEFAULT_OUTPUT_DIR=/tmp/agd-artifacts,MAX_UPLOAD_BYTES=2097152" \
  --set-secrets "DATABASE_URL=agd-neon-database-url:latest"
```

---

## 4. Post-Deploy Smoke Checks

```bash
curl -f https://<YOUR_HOST>/health
curl -f https://<YOUR_HOST>/
curl -f https://<YOUR_HOST>/app
curl -f https://<YOUR_HOST>/api/v1/samples/acmeai/ic-memo.pdf -o /tmp/sample.pdf
curl -f https://<YOUR_HOST>/api/v1/samples/acmeai/cyclonedx-aibom.json | head -c 300
# Expect 403 in PUBLIC_DEMO_READONLY=true mode:
curl -i -X POST https://<YOUR_HOST>/api/v1/projects -H "Content-Type: application/json" -d '{"name":"test"}'
```
