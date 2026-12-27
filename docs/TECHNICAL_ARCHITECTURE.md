# Agentic Diligence (AGD) v1.0.0 — Technical Architecture Specification

**Status:** Production Baseline (`v1.0.0`, live at `https://agentic-diligence.onrender.com/`)  
**Scope:** End-to-End System Architecture (HLD), Low-Level Engine & Data Design (LLD), Surface Contracts, and v1.1 Scale Roadmap.

---

## 1. Executive Product Overview (CPO Lens)

> **"Don't Trust the Claim. Verify the Reality."**  
> *"Absence of evidence is not evidence of absence."*

Agentic Diligence (AGD) is an evidence-first technical due diligence platform and cryptographic audit engine for AI agents. Where conventional observability tools (*Langfuse, Arize, LangSmith*) answer **"Is my agent broken?"**, AGD answers **"Does runtime evidence substantiate what the vendor or team claims about autonomy, unit economics, blast radius, and defensibility?"**

### Target Buyer Personas

| Persona | Primary Decision | Core AGD Surfaces |
| :--- | :--- | :--- |
| **PE / VC Deal Teams** | Verify vendor autonomy claims, unit-cost margins, provider concentration (HHI), and moat before writing a term sheet. | Web Workspace (`/app`), IC Memo PDF, Multi-Target Comparison |
| **CISOs & AppSec** | Quantify unconstrained tool-execution blast radius, secret hygiene, and OWASP / EU AI Act readiness. | Tool Risk Engine, Security/Evidence Views, `agd gate`, VS Code (`AGD001`–`AGD003`) |
| **Enterprise Procurement** | Receive reproducible, tamper-evident proof packages and dual SBOM/AI-BOM artifacts during vendor onboarding. | Ed25519 Signed `.zip` Bundles, `agd verify`, CycloneDX 1.6 & SPDX 3.0.1 |
| **Platform & AI Engineers** | Catch retry cascades, CPT regressions, and unconstrained tools continuously in IDE and PR CI before merge. | `agd gate` + GitHub Action, `agd-mcp` FastMCP Server, OTLP `/v1/traces` |

### Non-Negotiable Epistemic Invariants

Enforced across [app/epistemic/tags.py](../app/epistemic/tags.py), [app/epistemic/claim_dsl.py](../app/epistemic/claim_dsl.py), and [app/analysis/compliance.py](../app/analysis/compliance.py):

1. **Epistemic Source Taxonomy (`EpistemicTag`):** Every metric carries an explicit provenance tag: `[OBSERVED]` (raw telemetry spans), `[CALCULATED]` (deterministic formulas), `[INFERRED]` (heuristic classification, e.g. latency gaps), or `[UNKNOWN]` (uninstrumented intervals — never coerced to `0` or `VERIFIED`).
2. **Evidence Trust Ladder (`TrustLevel`):**
   - `T0`: Self-reported claims (pitch decks / questionnaires — cannot independently verify)
   - `T1`: In-process OpenTelemetry SDK traces
   - `T2`: Independent out-of-band proxy / MCP telemetry
   - `T3`: Billing-reconciled records
3. **Verdict Integrity (`VerificationVerdict`):** Claims evaluate deterministically to `VERIFIED`, `PARTIALLY_VERIFIED`, `CONTRADICTED`, `INSUFFICIENT_EVIDENCE` (returned as `INCONCLUSIVE` when evidence or sample size is insufficient), or `UNVERIFIED`.
4. **Confidence Bound Widening (`ConfidenceBounds`) & Cost Attribution (`CostStatus`):** Unpriced spans (`CostStatus.UNKNOWN` / `NOT_ESTABLISHED`) widen uncertainty intervals rather than silently defaulting cost to `$0.00`.

---

## 2. End-to-End System Architecture (HLD)

### 2.1 Component Architecture

```mermaid
flowchart TB
    subgraph Surfaces["5 Delivery Surfaces (v1.0.0)"]
        WebUI["Public Site & Modular /app UI (Jinja2 + ES Modules)"]
        RestAPI["FastAPI REST API (/api/v1/* + /v1/traces + /health)"]
        CLIGate["agd CLI & GitHub Action Gate (.github/actions/diligence-gate)"]
        MCPServer["agd-mcp Server (FastMCP: stdio & streamable-http)"]
        VSCodeExt["VS Code / Cursor Extension (extensions/vscode)"]
    end

    subgraph Guardrails["Security, Ingestion & Provenance Boundary"]
        AuthRBAC["RBAC & Tenant Isolation (Admin, Auditor, Viewer, IngestKey + PUBLIC_DEMO_READONLY)"]
        RateLimit["Sliding-Window Rate Limiter (app/ingestion/rate_limit.py)"]
        PreHash["Pre-Redaction SHA-256 Anchor (raw_payload_sha256)"]
        Redact["PII & Secret Redaction (app/ingestion/redaction.py)"]
        AsyncQueue["IngestionQueueBackend (Sync or 202 BackgroundTasks Worker)"]
    end

    subgraph Core["Shared Analytical, Epistemic & Reporting Core"]
        Adapters["Evidence Adapters (OTLP v1.28.0, MCP, Browser, Pilot, Benchmarks)"]
        Orchestrator["Unified 10-Engine Orchestrator (app/assessment/orchestrator.py)"]
        ClaimDSL["Claim-as-Code DSL Evaluator (YAML / JSON)"]
        Compliance["Compliance Mapper (EU AI Act, NIST AI RMF 1.0, OWASP Agentic)"]
        BOM["Dual AI-BOM Engine (CycloneDX 1.6 + SPDX 3.0.1 JSON-LD)"]
        Custody["PDF IC Memo + Ed25519 Manifest Signing + .zip Bundle"]
    end

    subgraph Storage["Persistence & Artifact Storage"]
        DB["PostgreSQL (Neon + psycopg3) or SQLite (Local / Pytest)"]
        Artifacts["Writable Artifact Dir (AGD_DEFAULT_OUTPUT_DIR=/tmp/agd-artifacts)"]
    end

    WebUI --> RestAPI
    CLIGate --> Orchestrator
    CLIGate --> ClaimDSL
    CLIGate --> Custody
    MCPServer --> PreHash
    MCPServer --> Redact
    MCPServer --> Orchestrator
    MCPServer --> ClaimDSL
    MCPServer --> BOM
    VSCodeExt -->|"Static rules AGD001-AGD003"| VSCodeExt
    VSCodeExt -->|"Shells out to agd / agd-mcp"| CLIGate

    RestAPI --> AuthRBAC
    AuthRBAC --> RateLimit
    RateLimit --> PreHash
    PreHash --> Redact
    Redact --> AsyncQueue
    AsyncQueue --> Adapters
    Adapters --> Orchestrator
    Orchestrator --> ClaimDSL
    Orchestrator --> Compliance
    Orchestrator --> BOM
    Orchestrator --> Custody

    Adapters --> DB
    Orchestrator --> DB
    AuthRBAC --> DB
    Custody --> Artifacts
    Custody --> DB
```

### 2.2 End-to-End Ingestion, Verification & Signing Sequence

```mermaid
sequenceDiagram
    autonumber
    actor Client as Agent / SDK / Deal Analyst
    participant API as FastAPI (/v1/traces or /api/v1/projects/{id}/ingest)
    participant Auth as Auth & PUBLIC_DEMO_READONLY
    participant Limiter as SlidingWindowRateLimiter
    participant Redact as Hash & Redaction Pipeline
    participant Worker as Async IngestionQueueBackend
    participant Orch as 10-Engine Orchestrator + Claim DSL
    participant Signer as Builder + Ed25519 Signer
    participant CLI as Offline agd verify

    Client->>API: POST OTLP/JSON or multipart trace payload
    API->>Auth: Verify Role (Admin / Auditor / IngestKey) & org_id
    Auth->>Limiter: Check (org_id, api_key_id) quota -> 429 on breach
    Limiter->>Redact: Enforce MAX_UPLOAD_BYTES -> 413/400 on breach
    Note over Redact: Compute raw_payload_sha256 BEFORE parsing or stripping secrets
    Redact->>Redact: Parse JSON & strip API keys, tokens, PII (emails/phones/SSN/CC)
    alt Exceeds INGEST_ASYNC_BYTE_THRESHOLD (256 KB) or INGEST_ASYNC_SPAN_THRESHOLD (100)
        Redact->>Worker: Enqueue IngestionJob (status=queued) + AuditLog
        API-->>Client: 202 Accepted (job_id, raw_payload_sha256, redaction_summary)
    else Inline sync batch
        Redact->>Worker: Persist Trace, Span, CostEvent, PayloadProvenance, AuditLog
        API-->>Client: 200 OK (payload_hash, traces_count, spans_count)
    end
    Client->>API: POST /api/v1/projects/{id}/assessments & /claims/evaluate
    API->>Orch: Execute 10 deterministic engines + Claim-as-Code YAML/JSON rules
    Orch-->>Client: Findings, Verdicts (VERIFIED/CONTRADICTED/INCONCLUSIVE), Compliance Matrix
    Client->>API: POST /api/v1/reports/bundle (sign=true)
    API->>Signer: Compile PDF Memo + CycloneDX 1.6 + SPDX 3.0.1 + manifest.json + Ed25519 sig
    Signer-->>Client: diligence_package_<id>.zip + public_key_pem + AuditLog(BUNDLE_SIGN)
    Client->>CLI: agd verify diligence_package_<id>.zip
    CLI-->>Client: Offline SHA-256 file check + Ed25519 signature verification (exit 0 or 1)
```

---

## 3. End-to-End User & System Flows

### Flow A — Public Demo Explorer (`https://agentic-diligence.onrender.com/`)
1. Visitor lands on the Jinja2-rendered marketing experience (`/`, `/product`, `/capabilities`, `/how-it-works`, `/trust`, `/docs`, `/get-started`) built on [app/ui/templates/base_public.html](../app/ui/templates/base_public.html) and [design-system.css](../app/ui/static/css/design-system.css).
2. Clicking **Download Sample IC Memo PDF** or **CycloneDX 1.6 JSON** invokes `GET /api/v1/samples/acmeai/ic-memo.pdf` or `GET /api/v1/samples/acmeai/cyclonedx-aibom.json`, compiled dynamically from the seeded AcmeAI benchmark in Neon PostgreSQL (`SEED_DEMO_ON_EMPTY=true`).
3. Navigating to `/app` loads the single-page ES-module workspace shell ([app.html](../app/ui/templates/app.html), [app-router.js](../app/ui/static/js/app-router.js)) where visitors inspect projects, claims, autonomy, unit economics, dependencies, AI-BOM, evidence provenance, security, defensibility, stress simulations (`POST /api/v1/companies/{id}/stress-test`), and reports.
4. Under `PUBLIC_DEMO_READONLY=true`, unauthenticated state-mutating `POST`/`PUT`/`PATCH`/`DELETE` requests are blocked at the HTTP middleware boundary (`403`) to protect free-tier storage and compute.

### Flow B — Enterprise Diligence Audit (`AUTH_REQUIRED=true`, `PUBLIC_DEMO_READONLY=false`)
1. Admin provisions org-scoped API keys (`TenantApiKey`) and creates a project via `POST /api/v1/projects` (or `/get-started` custom wizard).
2. Target agents emit OpenTelemetry GenAI spans to `POST /v1/traces` (`IngestKey` or `Auditor`/`Admin`), or auditors upload `.json`/`.jsonl` files via `POST /api/v1/projects/{project_id}/ingest`.
3. Auditor runs `POST /api/v1/projects/{project_id}/assessments` (executing all 10 engines via [app/assessment/orchestrator.py](../app/assessment/orchestrator.py)) and optionally evaluates a formal Claim-as-Code YAML/JSON contract via `POST /api/v1/projects/{project_id}/claims/evaluate`.
4. Auditor seals deliverables via `POST /api/v1/reports/bundle` (or `/projects/{id}/reports`), producing PDF IC Memo, CycloneDX 1.6, SPDX 3.0.1, `manifest.json`, and an Ed25519 signature recorded in `audit_logs`.

### Flow C — CI/CD Pull Request Diligence Gate (`agd gate` + GitHub Action)
1. A PR workflow uses [.github/actions/diligence-gate/action.yml](../.github/actions/diligence-gate/action.yml) with `traces-path`, `claims-path`, optional `baseline-path`, and `fail-on` (`fail` or `conditional`).
2. `agd gate` ([cli.py](../cli.py) + [app/epistemic/gate.py](../app/epistemic/gate.py)) spins up an ephemeral SQLite session, ingests candidate (and optional baseline) traces, evaluates the Claim-as-Code YAML/JSON spec, computes CPT and unconstrained tool blast-radius deltas, prints Markdown/JSON, posts a sticky PR comment, and exits `1` on threshold breach.

### Flow D — IDE + Live MCP Audit (`extensions/vscode` + `agd-mcp`)
1. As an engineer edits Python/TypeScript/JavaScript agent code in VS Code or Cursor, [extensions/vscode/src/analyzer.ts](../extensions/vscode/src/analyzer.ts) runs instant static diagnostics (`AGD001` unconstrained shell/SQL/FS ops, `AGD002` missing retry/timeout caps, `AGD003` single-provider lock-in) and renders CodeLens/sidebar scorecards (`INCONCLUSIVE` until a trace file is configured).
2. AI coding assistants connect to `agd-mcp` (`stdio` or `streamable-http` in [app/mcp/server.py](../app/mcp/server.py)) to invoke the 5 read-only, secret-scrubbed MCP tools against local traces and claim specs.

---

## 4. Low-Level Engine & Data Architecture (LLD)

### 4.1 The 10 Analytical & Compliance Engines

| # | Engine Key | Module Path | Primary Algorithm / Metric | Output Highlights |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `autonomy` | [app/analysis/intervention.py](../app/analysis/intervention.py) | Segments traces ([task_segmentation.py](../app/analysis/task_segmentation.py)), separates explicit human spans from inferred latency-gap interventions, computes autonomous % & coverage bounds. | `autonomous_rate_pct`, `human_intervention_rate`, explicit vs. inferred counts |
| **2** | `economics` | [app/analysis/economics.py](../app/analysis/economics.py) | Aggregates `CostEvent` records into Cost Per Task (CPT), inference/eval breakdown, p50/p95 latency, preserving `CostStatus.UNKNOWN`. | `cost_per_task_usd`, `overall_cost_status`, token & latency stats |
| **3** | `evaluation` | [app/analysis/evaluation.py](../app/analysis/evaluation.py) | Computes evaluation trace coverage % and "Trust Tax" ratio (`evaluation_cost / inference_cost`); flags `< 20%` eval coverage. | `eval_coverage_pct`, `trust_tax_rate_pct`, `insufficient_coverage_flag` |
| **4** | `dependencies` | [app/analysis/dependency.py](../app/analysis/dependency.py) | Calculates Herfindahl-Hirschman Index (`hhi_score`) across model/provider usage and detects Single Points of Failure (`potential_spofs`). | `hhi_score`, concentration risk tier, provider distribution, SPOFs |
| **5** | `cascades` | [app/analysis/cascade.py](../app/analysis/cascade.py) | Detects error-retry amplification loops across span trees and computes cascade cost/latency multipliers. | `cascade_frequency_pct`, `retry_amplification_factor`, impacted traces |
| **6** | `tool_risk` | [app/analysis/tool_risk.py](../app/analysis/tool_risk.py) | Classifies tool invocations into privilege tiers (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`) via `classify_tool_privilege()` and flags unconstrained write/exec calls. | `risk_tier`, `unconstrained_write_tools`, privilege breakdown |
| **7** | `aibom` | [app/aibom/generator.py](../app/aibom/generator.py), [app/aibom/spdx.py](../app/aibom/spdx.py) | Extracts models, providers, tools, MCP endpoints, and vector stores into canonical `NativeAIBOM`, exported 1:1 as CycloneDX 1.6 & SPDX 3.0.1 JSON-LD. | Validated `CycloneDX 1.6` JSON, `SPDX 3.0.1` JSON-LD |
| **8** | `evidence` | [app/evidence/engine.py](../app/evidence/engine.py), [verifier.py](../app/evidence/verifier.py), [claim_matrix.py](../app/evidence/claim_matrix.py) | Correlates multi-source telemetry (`T0`–`T3`), binds claims to observed evidence codes (`EVD-*`), and evaluates `Claim-as-Code` YAML/JSON specs. | `VerificationStatus`, confidence bounds, span/evidence provenance links |
| **9** | `defensibility` | [app/analysis/defensibility.py](../app/analysis/defensibility.py) | Evaluates proprietary orchestration complexity, domain tool depth, and custom routing vs. thin single-prompt wrapper scaffolding. | Defensibility score, moat classification, fragility indicators |
| **10** | `stress_test` | [app/analysis/stress_test.py](../app/analysis/stress_test.py) | Simulates unit economics under volume scaling (`volume_multiplier`), provider price shocks (`provider_price_shock_pct`), and human fallback labor wages. | Gross margin sensitivity curve, break-even CPT, labor-fallback cost |

*Orchestration & Executive Synthesis:* [app/assessment/orchestrator.py](../app/assessment/orchestrator.py) coordinates all engines (`ALL_ENGINE_KEYS`), records per-engine timing and failure isolation in `assessment_engine_executions`, extracts `Finding` rows, computes compliance control readiness ([app/analysis/compliance.py](../app/analysis/compliance.py)), and builds the Investment Committee Memo ([app/analysis/memo.py](../app/analysis/memo.py)).

### 4.2 Database Schema, Multi-Tenancy & RBAC

Defined in [app/db/models.py](../app/db/models.py) and managed across two Alembic migrations in [alembic/versions/](../alembic/versions/):
- `146a8bfa48ac_initial_multi_tenant_rbac_schema.py` — Baseline 27-table schema with `organizations`, `org_id` foreign keys, RBAC `role`, `projects`, `assessments`, `audit_logs`, and evidence tables.
- `2fa93f0b5e11_step5_redaction_and_async_jobs.py` — Adds `redacted_field_count` & `redaction_categories` to `payload_provenance` and `ingestion_jobs`, plus `completed_at` on `ingestion_jobs`.

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ COMPANIES : owns
    ORGANIZATIONS ||--o{ PROJECTS : scopes
    ORGANIZATIONS ||--o{ TENANT_API_KEYS : issues
    ORGANIZATIONS ||--o{ AUDIT_LOGS : records
    TENANTS ||--o{ COMPANIES : groups
    COMPANIES ||--o| PROJECTS : backs
    COMPANIES ||--o{ TRACES : ingests
    COMPANIES ||--o{ CLAIMS : declares
    COMPANIES ||--o{ PAYLOAD_PROVENANCE : anchors
    TRACES ||--o{ SPANS : contains
    TRACES ||--o{ COST_EVENTS : attributes
    TRACES ||--o{ HUMAN_INTERVENTIONS : detects
    CLAIMS ||--o{ EVIDENCE_RECORDS : links
    PROJECTS ||--o{ INGESTION_JOBS : tracks
    PROJECTS ||--o{ ASSESSMENTS : executes
    PROJECTS ||--o{ PROJECT_ACTIVITIES : logs
    ASSESSMENTS ||--o{ ASSESSMENT_ENGINE_EXECUTIONS : runs
    ASSESSMENTS ||--o{ FINDINGS : produces
    ASSESSMENTS ||--o{ REPORTS : snapshots
```

Additional lookup/catalog and unified-adapter tables in [app/db/models.py](../app/db/models.py): `data_sources`, `services`, `model_providers`, `models`, `agents`, `workflows`, `dependency_risks`, `durable_evidence_records`.

**Multi-Tenancy & RBAC Matrix ([app/security/auth.py](../app/security/auth.py)):**
- Every tenant-scoped query passes through `resolve_scoped_project()` or `resolve_scoped_company_id()` checking `ctx.can_access_org()` (`403` on cross-org access) and `ctx.can_access_company()`.
- **4 Roles (`Role`):** `Admin` (full access), `Auditor` (assessments, claim overrides, evaluations, bundle sealing/signing), `Viewer` (read-only metrics/evidence/reports/audit verification), `IngestKey` (restricted to `/v1/traces`, `/api/v1/ingestion/otel`, `/api/v1/projects/{id}/ingest`, `/api/v1/telemetry/upload`, `/api/v1/evidence/ingest`).
- **Audit Trail (`AuditLog` / [app/security/audit.py](../app/security/audit.py)):** Records `actor_id`, `role`, `org_id`, `action` (`INGEST_TELEMETRY`, `PROJECT_CREATE`, `CLAIM_EVALUATE`, `REPORT_EXPORT`, `BUNDLE_SEAL`, `BUNDLE_SIGN`, `BUNDLE_VERIFY`, `AIBOM_EXPORT`, etc.), `resource_type`, `resource_id`, `payload_sha256`, and UTC timestamp.

### 4.3 Cryptographic Custody, Dual AI-BOM & Compliance Mapping

- **Canonical Manifest & Ed25519 Signing ([app/reporting/manifest.py](../app/reporting/manifest.py), [signing.py](../app/reporting/signing.py), [bundle.py](../app/reporting/bundle.py)):**
  - Every artifact in a diligence bundle (`diligence_package.json`, `aibom_native.json`, `aibom_cyclonedx.json`, `aibom_spdx.json` when present, `diligence_memo.json`, `diligence_report.pdf`, `evidence_graph.json`) is SHA-256 hashed before archiving.
  - `sign_manifest_ed25519()` signs the canonical UTF-8 JSON representation (keys sorted, excluding the `signature` envelope) and embeds `signature_alg` (`Ed25519`), `public_key_fingerprint`, `signed_at`, `signature_b64`, and optionally `public_key_pem` inside `audit_manifest.json`.
  - `agd verify <bundle.zip> [--pubkey <pem>]` performs 100% offline verification of both file digests and Ed25519 signatures.
- **Dual AI-BOM Parity:** CycloneDX 1.6 ML-BOM (validated against [app/aibom/bom-1.6.schema.json](../app/aibom/bom-1.6.schema.json)) and SPDX 3.0.1 JSON-LD ([app/aibom/spdx.py](../app/aibom/spdx.py)) derive from the exact same `NativeAIBOM` graph, ensuring identical model, tool, and datastore counts.
- **Compliance Readiness ([app/analysis/compliance.py](../app/analysis/compliance.py)):** Maps all 10 engines across **EU AI Act** (`EU-ART-12`..`15`), **NIST AI RMF 1.0** (`NIST-GOVERN`, `MAP`, `MEASURE`, `MANAGE`), and **OWASP Agentic Top 10** (`OWASP-LLM06-AGENCY`, `LLM10-UNBOUNDED`, `LLM01-TOOLRISK`, `LLM03-SUPPLY`), enforcing `INSUFFICIENT_EVIDENCE` whenever telemetry count is `0` and rendering the matrix into the IC Memo PDF ([app/reporting/pdf.py](../app/reporting/pdf.py)).

---

## 5. Surface Contracts Inventory

### 5.1 REST API (`app/main.py` & `app/api/v1/`)

| Group / Router | File | Key Endpoints | Auth / `PUBLIC_DEMO_READONLY` Behavior |
| :--- | :--- | :--- | :--- |
| **Root & OTLP** | [app/main.py](../app/main.py) | `GET /health`, `GET /v1/compatibility`, `POST /v1/traces`, public & `/app/*` pages | `/health` & UI pages open; `POST /v1/traces` requires `Admin/Auditor/IngestKey` & rate limit (blocked anonymously under `PUBLIC_DEMO_READONLY=true`). |
| **Projects & Audit** | [projects.py](../app/api/v1/projects.py) | `POST/GET /api/v1/projects`, `GET/PATCH /projects/{id}`, `POST /projects/{id}/archive`, `GET /projects/{id}/activity`, `PATCH /projects/{id}/claims/{claim_id}/override`, `POST /projects/{id}/claims/evaluate`, `GET /api/v1/audit-logs` | Org-scoped RBAC (`Admin`/`Auditor`/`Viewer`); mutations blocked without `Admin`/`Auditor` key in `PUBLIC_DEMO_READONLY`. |
| **Ingestion** | [ingest.py](../app/api/v1/ingest.py) | `POST /ingestion/otel`, `POST /projects/{id}/ingest`, `GET /projects/{id}/ingestion-jobs`, `GET /ingestion/jobs/{job_id}`, `POST /telemetry/upload`, `POST /traces/segment`, `POST /traces/metrics` | Uploads enforce `MAX_UPLOAD_BYTES` + `SlidingWindowRateLimiter`. `traces/segment` & `traces/metrics` are stateless allowlisted POSTs in public demo mode. |
| **Assessments** | [assessments.py](../app/api/v1/assessments.py) | `POST/GET /projects/{id}/assessments`, `GET /assessments/{id}`, `GET /projects/{id}/findings`, `GET /scenarios/{name}/run`, `GET /comparison`, `POST /comparison/scenarios` | Executes 10-engine orchestrator (`Auditor`/`Admin`); read endpoints open to `Viewer`. |
| **Companies & Engines** | [companies.py](../app/api/v1/companies.py) | `GET /companies`, `GET /companies/{id}/{autonomy,economics,dependencies,cascades,tool-risk,defensibility,metrics}`, `POST /companies/{id}/stress-test` | `stress-test` is stateless and allowlisted in `PUBLIC_DEMO_READONLY`. |
| **Evidence** | [evidence.py](../app/api/v1/evidence.py) | `GET /projects/{id}/evidence`, `POST /evidence/ingest`, `POST /evidence/verify`, `GET /evidence/records`, `GET /evidence/provenance` | Multi-source correlation & SHA-256 provenance registry. |
| **AI-BOM** | [aibom.py](../app/api/v1/aibom.py) | `GET /projects/{id}/aibom/spdx`, `GET /companies/{id}/aibom`, `GET /companies/{id}/aibom/cyclonedx`, `GET /samples/acmeai/cyclonedx-aibom.json` | Sample CycloneDX 1.6 endpoint is publicly accessible without auth. |
| **Reports & Custody** | [reports.py](../app/api/v1/reports.py) | `POST/GET /projects/{id}/reports`, `POST /assessments/{id}/report`, `GET /reports/{id}/download`, `GET /companies/{id}/{package,manifest,pdf,memo,bundle,claim-matrix,diligence-report}`, `POST /reports/bundle`, `POST /companies/{id}/bundle`, `POST /packages/verify`, `POST /bundles/verify`, `GET /samples/acmeai/ic-memo.pdf` | `packages/verify` & `bundles/verify` allowlisted in `PUBLIC_DEMO_READONLY`; sample IC Memo PDF publicly accessible. |

### 5.2 CLI (`agd`), GitHub Action, `agd-mcp`, and VS Code Extension

- **CLI (`agd` entrypoint in [cli.py](../cli.py) / [pyproject.toml](../pyproject.toml)):**
  - `generate-demo-report`, `serve`, `compute-metrics`, `compare-targets`, `analyze-defensibility`, `stress-test`, `diligence-memo`, `claim-matrix`, `report`, `aibom`
  - `bundle create` / `bundle export --traces ... --output-dir ... --sign/--no-sign` / `bundle verify --dir ...`
  - `verify <bundle_path> [--pubkey <pem>]` (offline SHA-256 + Ed25519 `.zip` verification)
  - `evidence ingest` / `evidence verify` / `evidence provenance`
  - `gate --traces ... --claims ... [--baseline ...] [--format markdown|json] [--fail-on fail|conditional]`
  - `db reset [--seed-demo|--no-seed-demo]`
- **GitHub Action ([.github/actions/diligence-gate/action.yml](../.github/actions/diligence-gate/action.yml)):**
  - Inputs: `traces-path`, `claims-path`, `baseline-path`, `fail-on`, `post-pr-comment`, `working-directory`.
  - Outputs: `verdict` (`PASS`, `CONDITIONAL`, `FAIL`), `report-markdown`. See [github-action-diligence-gate.md](./github-action-diligence-gate.md).
- **MCP Server (`agd-mcp` in [app/mcp/server.py](../app/mcp/server.py) & [tools.py](../app/mcp/tools.py)):**
  - Transports: `stdio` (default) and `streamable-http` (`--host`, `--port`).
  - 5 read-only, pre-redacted tools: `agd_verify_claims`, `agd_audit_tool_risk`, `agd_estimate_cpt`, `agd_generate_aibom`, `agd_explain_verdict`. See [mcp-server.md](./mcp-server.md).
- **VS Code / Cursor Extension ([extensions/vscode/](../extensions/vscode/README.md)):**
  - Rules in [analyzer.ts](../extensions/vscode/src/analyzer.ts): `AGD001` (`error`: unconstrained shell/SQL/FS mutation), `AGD002` (`warning`: missing retry/timeout/iteration cap), `AGD003` (`warning`: single-provider model lock-in without fallback router).
  - Commands: `agd.runDiligenceGate`, `agd.verifyEvidenceBundle`, `agd.exportSignedBundle`, `agd.copyMcpConfig`.
  - Settings: `agd.cliPath`, `agd.mcpPath`, `agd.tracesPath`, `agd.claimsPath`.

---

## 6. Architecture Decision Records (ADRs) & v1.0.0 Limits → v1.1 Roadmap

| Decision / Trade-Off | Choice Made in v1.0.0 | Rationale & Known Limitation | Planned v1.1 Scale Hardening |
| :--- | :--- | :--- | :--- |
| **ADR-01: Frontend Stack** | Jinja2 + ES Modules (`app/ui/static/js/`) | Zero bundler/Node runtime required in production container; instant parity with FastAPI routes. Legacy `/cockpit` (`index.html`, `app.js`, `style.css`) retained for backward compatibility. | Deprecate legacy `/cockpit` after confirming customer migration to `/app`. |
| **ADR-02: Rate Limiter** | In-process `SlidingWindowRateLimiter` (`app/ingestion/rate_limit.py`) | Zero external Redis dependency on $0/mo tier; thread-safe under `--workers 1`. Resets on container restart and does not share state across multiple replicas. | Redis-backed sliding window (`docker-compose.yml` already includes `redis:7-alpine`). |
| **ADR-03: Async Ingestion** | `IngestionQueueBackend` backed by FastAPI `BackgroundTasks` (`app/ingestion/worker.py`) | Satisfies `202 Accepted` async job lifecycle cleanly inside one process (`<= 512 MB` RAM). Long jobs would be interrupted if the container restarts mid-flight. | Swap `IngestionQueueBackend` implementation to Redis + ARQ/Celery workers. |
| **ADR-04: Artifact Storage** | Ephemeral local filesystem (`AGD_DEFAULT_OUTPUT_DIR=/tmp/agd-artifacts`) | Zero object-store cost and non-root safe (`UID 10001`). Generated PDFs/bundles in `/tmp` do not persist across Render cold starts (re-compilable from DB `Report.summary_json`). | Pluggable S3 / GCS / Cloudflare R2 artifact store with presigned downloads. |
| **ADR-05: IDE Static Checks** | Regex/window analyzer in [analyzer.ts](../extensions/vscode/src/analyzer.ts) | Instant sub-millisecond squigglies (`AGD001`–`AGD003`) without a language server; subject to lexical heuristic boundaries. | Tree-sitter AST + live `agd-mcp` streamable-HTTP correlation. |
| **ADR-06: Telemetry Connectors** | OTLP HTTP/JSON v1.28.0 + MCP + Browser/Pilot adapters | Standards-first ingestion with pre-redaction SHA-256 provenance; OTLP Protobuf (`application/x-protobuf`) explicitly returns `415`. | Protobuf OTLP decoder plus pull connectors for Langfuse, Arize Phoenix, and LangSmith. |
