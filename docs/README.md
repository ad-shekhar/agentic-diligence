# Agentic Diligence Documentation Hub

Central index for **Agentic Diligence (AGD) v1.0.0** architecture, operations, deployment, integrations, and historical phase audits.

---

## Core Architecture & Operations (v1.0.0)

| Document | Audience | Summary |
| :--- | :--- | :--- |
| [TECHNICAL_ARCHITECTURE.md](./TECHNICAL_ARCHITECTURE.md) | CPO, Solutions Architects, Engineers | End-to-end HLD & LLD specification, 5 delivery surfaces, Mermaid architecture & ER diagrams, 10-engine matrix, RBAC/multi-tenancy, Ed25519 signing, and v1.1 roadmap. |
| [OPERATIONS_RUNBOOK.md](./OPERATIONS_RUNBOOK.md) | SRE, DevOps, Release Engineers | Production topology (Render + Neon PostgreSQL), env var matrix, boot/smoke verification scripts, P1–P6 incident playbooks, rollback, and DR. |
| [deployment-free-tier.md](./deployment-free-tier.md) | Cloud / DevOps | $0/month setup guide for Neon Free PostgreSQL, Render Blueprint (`render.yaml`), and GCP Cloud Run portability. |

---

## Integration & Surface Guides

| Document | Surface | Summary |
| :--- | :--- | :--- |
| [mcp-server.md](./mcp-server.md) | `agd-mcp` FastMCP Server | Running `agd-mcp` (`stdio` & `streamable-http`), the 5 read-only diligence tools, and Cursor / Claude Code / VS Code snippets. |
| [github-action-diligence-gate.md](./github-action-diligence-gate.md) | CI/CD Gate (`agd gate`) | Composite GitHub Action setup, Claim-as-Code YAML thresholds, baseline CPT/blast-radius diffs, and sticky PR comments. |
| [VS Code / Cursor Extension README](../extensions/vscode/README.md) | IDE Extension | Static rules (`AGD001`–`AGD003`), CodeLens/sidebar scorecards, and one-click bundle export/verification. |

---

## Sample Artifacts

- [AcmeAI Diligence Report JSON](./samples/acme_ai_diligence_report.json)
- [AcmeAI Diligence IC Memo PDF](./samples/acme_ai_diligence_report.pdf)

---

## Engineering Phase History & Audit Archive

- **Phase 4 — Claim Verification, AI-BOM & Custody:** [Data Contracts](./phase-4/data-contracts.md) · [CycloneDX Decision](./phase-4/cyclonedx-decision.md) · [Manifest Spec](./phase-4/manifest-spec.md) · [Implementation Report](./phase-4/phase-4-implementation-report.md)
- **Phase 5 — Evidence Adapters:** [Adapter Architecture](./phase-5/evidence-adapter-architecture.md) · [Implementation Report](./phase-5/phase-5-implementation-report.md)
- **Phase 6 — Unified Evidence Pipeline:** [Unified Architecture](./phase-6/unified-evidence-architecture.md) · [Implementation Report](./phase-6/phase-6-implementation-report.md)
- **Phase 7 / 7.1 — Security, Persistence & Concurrency:** [Readiness Assessment](./phase-7/phase-7-readiness-assessment.md) · [Implementation Report](./phase-7/phase-7.1-implementation-report.md)
- **Phase 8 — Enterprise SaaS Experience:** [Architecture & Plan](./phase-8/architecture-and-implementation-plan.md) · [Implementation Report](./phase-8/phase-8-implementation-report.md)
- **Phase 9 — Full Product Workflows:** [Architecture Audit](./phase-09/architecture-audit.md) · [Implementation Plan](./phase-09/implementation-plan.md) · [API Contracts](./phase-09/api-contracts.md) · [Data Model](./phase-09/data-model.md) · [Ingestion Workflow](./phase-09/ingestion-workflow.md) · [Assessment Workflow](./phase-09/assessment-workflow.md) · [Reporting](./phase-09/reporting.md) · [Testing Strategy](./phase-09/testing-strategy.md) · [Implementation Report](./phase-09/phase-9-implementation-report.md)
- **Adversarial & Independent Audits:** [Phase 1–3 Findings](./audit/phase-1-3-findings.md) · [Phase 1–3 Report](./audit/phase-1-3-audit-report.md) · [Phase 4 Findings](./audit/phase-4-adversarial-findings.md) · [Phase 4 Report](./audit/phase-4-adversarial-audit-report.md)
