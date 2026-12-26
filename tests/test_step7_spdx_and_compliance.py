"""
Step 7 Verification Suite:
- SPDX 3.0.1 AI Profile JSON-LD export (`@context`, `@graph`, `SoftwareAgent`, `ai_AIPackage`, `ai_Dataset`, `Relationship`)
- 1:1 component parity between CycloneDX 1.6 ML-BOM and SPDX 3.0.1 exports
- `GET /api/v1/projects/{project_id}/aibom/spdx` RBAC, org-isolation, `AuditLog`, & sealed zip inclusion
- Deterministic 10-engine Compliance Control Mapping (EU AI Act, NIST AI RMF 1.0, OWASP Agentic Top 10)
- Empty telemetry safety (`INSUFFICIENT_EVIDENCE`) & high-risk tool/cascade `FAIL`/`PARTIAL` verdicts
- IC Memo PDF rendering of the Regulatory & Compliance Readiness Matrix section
"""

import base64
from datetime import datetime, timedelta, timezone
import re
import uuid
import zipfile
import zlib

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.aibom.generator import export_cyclonedx_aibom, generate_native_aibom
from app.aibom.spdx import SPDX_301_CONTEXT, count_spdx_ai_components, export_spdx_aibom
from app.analysis.compliance import ALL_TEN_ENGINES, evaluate_company_compliance
from app.config import settings
from app.db.models import AuditLog, Claim, Company, Span, Tenant, Trace
from app.db.session import Base, ensure_default_organization, get_db
from app.main import app
from app.reporting.builder import build_due_diligence_report
from app.reporting.bundle import verify_diligence_bundle
from app.security.auth import Role, ensure_organization, generate_api_key


@pytest.fixture()
def step7_ctx(tmp_path, monkeypatch):
    """Isolated SQLite DB, AUTH_REQUIRED=true, TestClient, and temp directory."""
    db_file = tmp_path / "step7_test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(settings, "AUTH_REQUIRED", True)

    db = TestingSessionLocal()
    ensure_default_organization(db)
    db.commit()

    try:
        with TestClient(app) as client:
            yield client, db, tmp_path
    finally:
        db.close()
        app.dependency_overrides.clear()
        engine.dispose()


def _provision_org(db, org_id: str):
    ensure_organization(db, org_id, name=f"Org {org_id}")
    tenant = Tenant(name=f"Tenant {org_id}")
    db.add(tenant)
    db.flush()
    comp = Company(org_id=org_id, tenant_id=tenant.id, name=f"Target {org_id}")
    db.add(comp)
    db.commit()
    db.refresh(comp)

    admin_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.ADMIN.value, name=f"{org_id}-admin")
    viewer_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.VIEWER.value, name=f"{org_id}-viewer")
    ingest_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.INGEST_KEY.value, name=f"{org_id}-ingest")
    return {
        "org_id": org_id,
        "company_id": comp.id,
        "admin": admin_key,
        "viewer": viewer_key,
        "ingest": ingest_key,
    }


def _seed_high_risk_agent_traces(
    db,
    org_id: str,
    company_id: str,
    total_traces: int = 10,
    include_vector_db: bool = True,
):
    """Seeds telemetry containing LLM calls, vector store lookups, unconstrained shell tools, and cascades."""
    now = datetime(2026, 12, 10, 9, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None)
    for i in range(total_traces):
        tid = f"trace-step7-{company_id[:8]}-{i:03d}"
        t = Trace(
            id=tid,
            org_id=org_id,
            company_id=company_id,
            name=f"high_risk_flow_{i}",
            start_time=now + timedelta(seconds=i * 30),
            end_time=now + timedelta(seconds=i * 30 + 6),
            duration_ms=6000.0,
            status_code="ERROR" if i < 4 else "OK",
            has_human_intervention=False,
            total_cost=0.025,
            provenance_hash=f"{i + 100:064x}",
        )
        db.add(t)
        db.flush()

        # Primary LLM span (+ optional vector_db metadata)
        attrs = {"gen_ai.framework": "langgraph"}
        if include_vector_db:
            attrs["vector_db.system"] = "qdrant"
            attrs["embedding.model"] = "text-embedding-3-large"
        db.add(
            Span(
                id=f"sp7-llm-{tid}",
                trace_id=tid,
                name="openai.chat",
                span_kind="llm",
                start_time=t.start_time,
                end_time=t.start_time + timedelta(seconds=2),
                duration_ms=2000.0,
                gen_ai_system="openai",
                gen_ai_model="gpt-4o",
                gen_ai_prompt_tokens=300,
                gen_ai_completion_tokens=100,
                cost=0.015,
                attributes_json=attrs,
            )
        )

        # Unconstrained CRITICAL shell execution tool span
        db.add(
            Span(
                id=f"sp7-tool-{tid}",
                trace_id=tid,
                name="bash_shell_exec",
                span_kind="tool",
                tool_name="bash_shell_exec",
                start_time=t.start_time + timedelta(seconds=2),
                end_time=t.start_time + timedelta(seconds=4),
                duration_ms=2000.0,
                is_error=(i < 4),
                error_message="Non-zero exit code" if i < 4 else None,
            )
        )

        # Cascade retry span for failing traces
        if i < 4:
            db.add(
                Span(
                    id=f"sp7-retry-{tid}",
                    trace_id=tid,
                    name="retry_openai_call",
                    span_kind="llm",
                    start_time=t.start_time + timedelta(seconds=4),
                    end_time=t.end_time,
                    duration_ms=2000.0,
                    gen_ai_system="anthropic",
                    gen_ai_model="claude-3-5-sonnet",
                    gen_ai_prompt_tokens=250,
                    gen_ai_completion_tokens=80,
                    is_error=True,
                    cost=0.010,
                )
            )

    # Seed vendor claim so EU-ART-13 checks claim verification cleanly
    db.add(
        Claim(
            org_id=org_id,
            company_id=company_id,
            category="autonomy",
            claim_text="Safe read-only assistant",
            source="Vendor Security Sheet",
            target_value="LOW",
        )
    )
    db.commit()


def _extract_pdf_text(pdf_path: str) -> str:
    """Decompresses ReportLab content streams from a PDF file to inspect rendered text."""
    with open(pdf_path, "rb") as f:
        raw = f.read()
    assert raw.startswith(b"%PDF-1.")
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", raw, flags=re.DOTALL):
        stream_data = match.group(1).strip(b"\r\n")
        decoded_a85 = stream_data
        if stream_data.endswith(b"~>"):
            try:
                decoded_a85 = base64.a85decode(stream_data, adobe=False)
            except Exception:
                try:
                    decoded_a85 = base64.a85decode(stream_data.rstrip(b"~>"))
                except Exception:
                    decoded_a85 = stream_data
        try:
            chunks.append(zlib.decompress(decoded_a85).decode("latin-1", errors="ignore"))
        except zlib.error:
            chunks.append(decoded_a85.decode("latin-1", errors="ignore"))
    extracted = "\n".join(chunks)
    return extracted if extracted.strip() else raw.decode("latin-1", errors="ignore")


def test_spdx_301_jsonld_export_cyclonedx_parity_and_bundle_inclusion(step7_ctx):
    """
    Validates SPDX 3.0.1 JSON-LD structure (`@context`/`@graph`), optional `ai_Dataset`,
    1:1 component count parity with CycloneDX 1.6 ML-BOM, RBAC/AuditLog on `/aibom/spdx`,
    and inclusion of `spdx_aibom.json` in signed bundles.
    """
    client, db, tmp_path = step7_ctx
    org_a = _provision_org(db, f"org-spdx-a-{uuid.uuid4().hex[:6]}")
    org_b = _provision_org(db, f"org-spdx-b-{uuid.uuid4().hex[:6]}")

    admin_hdr = {"X-API-Key": org_a["admin"]}
    viewer_hdr = {"X-API-Key": org_a["viewer"]}
    ingest_hdr = {"X-API-Key": org_a["ingest"]}
    org_b_hdr = {"X-API-Key": org_b["viewer"]}

    # 1. Project WITH vector store -> includes ai_Dataset and matches CycloneDX counts
    proj_with_ds = client.post(
        "/api/v1/projects",
        json={"name": "RAG SPDX Project", "target_system": "SpdxAgent"},
        headers=admin_hdr,
    ).json()
    _seed_high_risk_agent_traces(db, org_a["org_id"], proj_with_ds["company_id"], total_traces=6, include_vector_db=True)

    spdx_res = client.get(f"/api/v1/projects/{proj_with_ds['id']}/aibom/spdx", headers=viewer_hdr)
    assert spdx_res.status_code == 200, spdx_res.text
    assert spdx_res.headers["X-SPDX-SpecVersion"] == "3.0.1"
    spdx_doc = spdx_res.json()

    assert spdx_doc["@context"] == SPDX_301_CONTEXT
    graph = spdx_doc["@graph"]
    node_types = {n.get("type") for n in graph}
    assert {"CreationInfo", "SoftwareAgent", "SpdxDocument", "software_Package", "ai_AIPackage", "ai_Dataset", "Relationship"}.issubset(node_types)

    cdx_res = client.get(f"/api/v1/companies/{proj_with_ds['company_id']}/aibom/cyclonedx?spec_version=1.6", headers=viewer_hdr)
    assert cdx_res.status_code == 200
    cdx_doc = cdx_res.json()

    spdx_counts = count_spdx_ai_components(spdx_doc)
    assert spdx_counts["models"] == sum(1 for c in cdx_doc["components"] if c["type"] == "machine-learning-model") == 2
    assert spdx_counts["tools"] == sum(1 for c in cdx_doc["components"] if c["type"] == "application") == 1
    assert spdx_counts["datasets"] == sum(1 for c in cdx_doc["components"] if c["type"] == "data") == 1
    assert spdx_counts["total_components"] == len(cdx_doc["components"]) == 4

    # AuditLog recorded AIBOM_EXPORT
    log = db.query(AuditLog).filter(AuditLog.org_id == org_a["org_id"], AuditLog.action == "AIBOM_EXPORT").first()
    assert log is not None

    # IngestKey and cross-org callers receive 403
    assert client.get(f"/api/v1/projects/{proj_with_ds['id']}/aibom/spdx", headers=ingest_hdr).status_code == 403
    assert client.get(f"/api/v1/projects/{proj_with_ds['id']}/aibom/spdx", headers=org_b_hdr).status_code == 403

    # 2. Project WITHOUT vector store -> emits ZERO ai_Dataset nodes (matches CycloneDX parity)
    proj_no_ds = client.post(
        "/api/v1/projects",
        json={"name": "No-Vector SPDX Project", "target_system": "NoVecAgent"},
        headers=admin_hdr,
    ).json()
    _seed_high_risk_agent_traces(db, org_a["org_id"], proj_no_ds["company_id"], total_traces=6, include_vector_db=False)
    native_no_ds = generate_native_aibom(db, proj_no_ds["company_id"])
    cdx_no_ds = export_cyclonedx_aibom(native_no_ds, spec_version="1.6")
    spdx_no_ds = export_spdx_aibom(native_no_ds)
    assert count_spdx_ai_components(spdx_no_ds)["datasets"] == 0
    assert count_spdx_ai_components(spdx_no_ds)["total_components"] == len(cdx_no_ds["components"])

    # 3. Signed bundle includes spdx_aibom.json and passes Ed25519 + SHA-256 verification
    bundle_res = client.post(
        "/api/v1/reports/bundle",
        json={"project_id": proj_with_ds["id"], "sign": True, "output_dir": str(tmp_path / "spdx_bundle")},
        headers=admin_hdr,
    )
    assert bundle_res.status_code == 200, bundle_res.text
    zip_path = bundle_res.json()["bundle_path"]
    with zipfile.ZipFile(zip_path, "r") as z:
        assert "spdx_aibom.json" in z.namelist()
    assert verify_diligence_bundle(zip_path)["is_valid"] is True


def test_compliance_control_mapping_and_ic_memo_pdf_rendering(step7_ctx):
    """
    Validates 10-engine deterministic compliance mapping across EU AI Act, NIST AI RMF 1.0,
    and OWASP Agentic Top 10: empty telemetry => INSUFFICIENT_EVIDENCE, high-risk tool/cascade =>
    FAIL/PARTIAL, and IC Memo PDF renders the Regulatory & Compliance Readiness Matrix cleanly.
    """
    client, db, tmp_path = step7_ctx
    org = _provision_org(db, f"org-comp-{uuid.uuid4().hex[:6]}")
    admin_hdr = {"X-API-Key": org["admin"]}

    # 1. Empty telemetry => STRICTLY INSUFFICIENT_EVIDENCE across ALL controls (never PASS)
    proj_empty = client.post(
        "/api/v1/projects",
        json={"name": "Empty Compliance Project", "target_system": "BlankAgent"},
        headers=admin_hdr,
    ).json()
    comp_empty = evaluate_company_compliance(db, proj_empty["company_id"])
    assert comp_empty["all_10_engines_covered"] is True
    assert set(ALL_TEN_ENGINES).issubset(set(comp_empty["engines_mapped"]))
    assert comp_empty["summary"]["pass_count"] == 0
    assert comp_empty["summary"]["overall_status"] == "INSUFFICIENT_EVIDENCE"
    assert all(c["status"] == "INSUFFICIENT_EVIDENCE" for c in comp_empty["controls"])

    # 2. High-risk unconstrained bash tool + cascades => deterministic FAIL & PARTIAL controls
    proj_risk = client.post(
        "/api/v1/projects",
        json={"name": "High Risk Compliance Project", "target_system": "ShellRiskAgent"},
        headers=admin_hdr,
    ).json()
    _seed_high_risk_agent_traces(db, org["org_id"], proj_risk["company_id"], total_traces=10, include_vector_db=True)

    comp_risk = evaluate_company_compliance(db, proj_risk["company_id"])
    assert comp_risk["all_10_engines_covered"] is True
    assert comp_risk["summary"]["fail_count"] >= 3
    assert comp_risk["summary"]["overall_status"] == "FAIL"

    ctrl_by_id = {c["control_id"]: c for c in comp_risk["controls"]}
    for must_fail in ("EU-ART-14", "EU-ART-15", "NIST-MANAGE", "OWASP-LLM06-AGENCY", "OWASP-LLM01-TOOLRISK"):
        assert ctrl_by_id[must_fail]["status"] == "FAIL", f"{must_fail} expected FAIL, got {ctrl_by_id[must_fail]}"
    assert ctrl_by_id["OWASP-LLM10-UNBOUNDED"]["status"] in ("FAIL", "PARTIAL")

    # 3. Build IC Memo PDF and verify Regulatory & Compliance Readiness Matrix renders cleanly
    pdf_out = tmp_path / "compliance_ic_memo.pdf"
    pkg = build_due_diligence_report(
        db,
        proj_risk["company_id"],
        pdf_output_path=str(pdf_out),
        output_dir=str(tmp_path / "rep_out"),
    )
    assert "compliance" in pkg
    assert "spdx_aibom" in pkg
    assert pdf_out.exists() and pdf_out.stat().st_size > 2000

    pdf_text = _extract_pdf_text(str(pdf_out))
    for expected_token in (
        "Regulatory & Compliance Readiness Matrix",
        "EU-ART-15",
        "NIST-MANAGE",
        "OWASP-LLM06-AGENCY",
        pkg["aibom"]["bom_id"],
    ):
        assert expected_token in pdf_text, f"Rendered IC Memo PDF missing '{expected_token}'"
