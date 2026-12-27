# Agentic Diligence (`agd`) v1.0.0

**Evidence-First Technical Due Diligence & Cryptographic Rating Engine for AI Agents**

> **"Don't Trust the Claim. Verify the Reality."**  
> *"Absence of evidence is not evidence of absence."*

**Live Production Demo:** https://agentic-diligence.onrender.com/ *(Read-only public sandbox backed by Neon Serverless PostgreSQL)*  
**Core Documentation:** [Technical Architecture Spec](./docs/TECHNICAL_ARCHITECTURE.md) · [Operations Runbook](./docs/OPERATIONS_RUNBOOK.md) · [Documentation Hub](./docs/README.md) · [Free-Tier Deploy Guide](./docs/deployment-free-tier.md)

---

## Why Agentic Diligence?

Observability tools (*Langfuse, Arize, LangSmith*) answer **"Is my agent broken?"**  
Agentic Diligence answers **"Does runtime telemetry prove what the vendor or team claims about autonomy, unit economics, blast radius, and defensibility?"**

- **Epistemic Integrity:** Every metric carries an explicit provenance tag (`[OBSERVED]`, `[CALCULATED]`, `[INFERRED]`, `[UNKNOWN]`), trust tier (`T0`–`T3`), and uncertainty bounds (`ConfidenceBounds`). Missing or unpriced spans (`CostStatus.UNKNOWN`) widen intervals and yield `INCONCLUSIVE` / `INSUFFICIENT_EVIDENCE` — never coerced to `VERIFIED` or `$0.00`.
- **Cryptographic Chain of Custody:** Incoming OTLP/JSON payloads receive a pre-redaction, pre-parsing SHA-256 provenance digest *before* deterministic PII/secret scrubbing. Exported `.zip` diligence packages carry SHA-256 manifests signed with **Ed25519** and verify 100% offline via `agd verify`.
- **Supply Chain & Regulatory Compliance:** Generates 1:1 synchronized **CycloneDX 1.6 ML-BOM** and **SPDX 3.0.1 AI Profile** JSON-LD alongside automated control readiness across **EU AI Act (Art. 12–15)**, **NIST AI RMF 1.0**, and **OWASP Agentic Top 10**.

---

## 5 Integrated Surfaces (`v1.0.0`)

| Surface | Entrypoint / Path | Capabilities |
| :--- | :--- | :--- |
| **1. Public Site & Enterprise `/app` UI** | [app/ui/templates/](app/ui/templates/), [app/ui/static/js/](app/ui/static/js/) | Marketing pages (`/`, `/product`, `/capabilities`, `/how-it-works`, `/trust`, `/docs`, `/get-started`), live PDF/CycloneDX sample downloads, and modular `/app` workspace across all 10 engines + legacy `/cockpit`. |
| **2. FastAPI REST & OTLP API** | `/api/v1/*`, `/v1/traces`, `/health`, `/api/docs` | Domain routers (`projects`, `ingest`, `assessments`, `evidence`, `reports`, `aibom`, `companies`), org-scoped 4-role RBAC (`Admin`, `Auditor`, `Viewer`, `IngestKey`), sliding-window rate limits, async `202` ingestion worker, and `PUBLIC_DEMO_READONLY` protection. |
| **3. Python CLI & GitHub Action Gate** | `agd` ([cli.py](cli.py)), [.github/actions/diligence-gate/action.yml](.github/actions/diligence-gate/action.yml) | Declarative Claim-as-Code YAML/JSON PR gate (`agd gate`) with baseline CPT & blast-radius diffs, signed bundle export (`agd bundle export`), and offline verification (`agd verify <bundle.zip>`). |
| **4. FastMCP Server (`agd-mcp`)** | [app/mcp/server.py](app/mcp/server.py), [docs/mcp-server.md](docs/mcp-server.md) | `stdio` and `streamable-http` MCP server exposing 5 read-only, secret-scrubbed tools: `agd_verify_claims`, `agd_audit_tool_risk`, `agd_estimate_cpt`, `agd_generate_aibom`, `agd_explain_verdict`. |
| **5. VS Code / Cursor Extension** | [extensions/vscode/](extensions/vscode/README.md) | Inline diagnostics (`AGD001` unconstrained tools, `AGD002` missing retry/timeout caps, `AGD003` single-provider lock-in), CodeLens scorecards, sidebar view, and one-click bundle/MCP actions. |

---

## Quick Start

### 1. Local Installation & Server

```bash
# Install runtime + CLI entrypoints (`agd` and `agd-mcp`)
pip install -e ".[dev]"

# Initialize clean demo dataset & start local workspace
agd db reset --seed-demo
agd serve --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000/** (public website), **http://127.0.0.1:8000/app** (enterprise workspace), or **http://127.0.0.1:8000/api/docs** (OpenAPI Swagger).

### 2. Ingest OpenTelemetry GenAI Traces (`POST /v1/traces`)

```bash
curl -X POST http://127.0.0.1:8000/v1/traces \
  -H "Content-Type: application/json" \
  -d '{
    "resourceSpans": [{
      "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "my-agent"}}]},
      "scopeSpans": [{"spans": [{
        "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
        "spanId": "00f067aa0ba902b7",
        "name": "ChatOpenAI.generate",
        "kind": 3,
        "startTimeUnixNano": "1726999200000000000",
        "endTimeUnixNano": "1726999201500000000",
        "attributes": [
          {"key": "gen_ai.provider.name", "value": {"stringValue": "openai"}},
          {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}},
          {"key": "gen_ai.usage.input_tokens", "value": {"intValue": 450}},
          {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 120}}
        ],
        "status": {"code": 1}
      }]}]
    }]
  }'
```

### 3. Run Claim-as-Code Gate & Offline Bundle Verification

```bash
# Evaluate traces against Claim-as-Code YAML/JSON thresholds
agd gate --traces tests/fixtures/real_traces/langgraph_trace.json --claims claims.yaml --format markdown

# Export a signed Ed25519 diligence bundle and verify it offline
agd bundle export --traces tests/fixtures/real_traces/langgraph_trace.json --output-dir ./out --sign
agd verify ./out/diligence_bundle_*.zip
```

### 4. IDE Extension (`.vsix` for VS Code & Cursor)

Download `agentic-diligence-1.1.0.vsix` from [GitHub Releases](https://github.com/ad-shekhar/agentic-diligence/releases/tag/v1.1.0) (or package locally via `npm run package` in `extensions/vscode`) and install in one command:

```bash
code --install-extension agentic-diligence-1.1.0.vsix    # VS Code
cursor --install-extension agentic-diligence-1.1.0.vsix  # Cursor
```

See [extensions/vscode/README.md](extensions/vscode/README.md) for inline rules (`AGD001`–`AGD003`), CodeLens scorecards, and MCP config copy actions.

---

## Verification & Test Suites

All test runs isolate database writes away from `agentic_diligence.db` via [tests/conftest.py](tests/conftest.py) and `e2e/start_test_server.py`:

```bash
# Static lint check
ruff check app/ tests/

# Backend, engine, security, CLI & MCP suite (322 tests)
pytest tests/ -q --tb=short

# Playwright E2E + desktop/mobile visual regression (8 specs)
npx playwright test --reporter=list

# VS Code extension compilation & unit suite (3 tests)
cd extensions/vscode && npm run compile && npm run test:unit
```

---

## Known Limitations (`v1.0.0`)

- **OTLP Protobuf Binary:** `application/x-protobuf` is deferred and explicitly returns `415 Unsupported Media Type` with instructions to export OTLP HTTP/JSON.
- **Upload Size Limits:** Enforces `MAX_UPLOAD_BYTES` (`25 MB` default local file cap / `10 MB` OTLP cap; `2 MB` on the free-tier public Render demo).
- **Single-Node Rate Limiter & Ephemeral Artifacts:** Rate limiting (`app/ingestion/rate_limit.py`) and async background workers (`app/ingestion/worker.py`) are in-process on v1.0.0; see [TECHNICAL_ARCHITECTURE.md](./docs/TECHNICAL_ARCHITECTURE.md#6-architecture-decision-records-adrs--v100-limits--v11-roadmap) for the v1.1 Redis/S3 scale roadmap.
