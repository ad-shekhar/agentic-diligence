"""
Step 4 Verification Suite:
- Alembic PostgreSQL/SQLite migrations (`upgrade head` + `alembic check` on ephemeral DB)
- Multi-tenant `org_id` isolation across projects, companies, assessments, findings, reports, & audit logs
- RBAC role enforcement (`Admin`, `Auditor`, `Viewer`, `IngestKey`) under `AUTH_REQUIRED=true`
- Append-only immutable `AuditLog` enforcement and event coverage
"""

import os
import sqlite3
import subprocess
import sys
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import DEFAULT_ORG_ID, AuditLog, Claim, Company, Tenant
from app.db.session import Base, ensure_default_organization, get_db
from app.main import app
from app.security.auth import Role, create_test_api_key, ensure_organization


@pytest.fixture()
def isolated_ctx(tmp_path, monkeypatch):
    """Provides an isolated SQLite DB, TestClient with AUTH_REQUIRED=true, and restored overrides."""
    db_file = tmp_path / "step4_test.db"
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


def _sample_trace_payload(trace_id: str, span_id: str):
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "step4-agent"}}]},
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": trace_id,
                                "spanId": span_id,
                                "name": "agent.step",
                                "startTimeUnixNano": 1700000000000000000,
                                "endTimeUnixNano": 1700000001000000000,
                                "attributes": [
                                    {"key": "gen_ai.system", "value": {"stringValue": "openai"}},
                                    {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}},
                                    {"key": "gen_ai.usage.input_tokens", "value": {"intValue": 120}},
                                    {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 45}},
                                ],
                            }
                        ]
                    }
                ],
            }
        ]
    }


def _seed_org_roles(db, org_id: str):
    """Creates an Organization, Tenant, placeholder Company scope, and all 4 RBAC role API keys."""
    ensure_organization(db, org_id, name=f"Org {org_id}")
    tenant = Tenant(name=f"Tenant {org_id}")
    db.add(tenant)
    db.flush()

    seed_company = Company(org_id=org_id, tenant_id=tenant.id, name=f"Primary Co {org_id}")
    db.add(seed_company)
    db.commit()
    db.refresh(seed_company)

    # Tenant-wide keys (company_id=None so caller can manage multiple projects inside org_id)
    from app.security.auth import generate_api_key

    admin_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.ADMIN.value, name=f"{org_id}-admin")
    auditor_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.AUDITOR.value, name=f"{org_id}-auditor")
    viewer_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.VIEWER.value, name=f"{org_id}-viewer")
    ingest_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.INGEST_KEY.value, name=f"{org_id}-ingest")

    return {
        "org_id": org_id,
        "tenant_id": tenant.id,
        "company_id": seed_company.id,
        Role.ADMIN.value: admin_key,
        Role.AUDITOR.value: auditor_key,
        Role.VIEWER.value: viewer_key,
        Role.INGEST_KEY.value: ingest_key,
    }


def test_alembic_upgrade_head_and_check_ephemeral_db(tmp_path):
    """Verifies Alembic upgrades cleanly on a fresh database, seeds org-default, and has zero schema drift."""
    db_path = tmp_path / "alembic_ci.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

    up = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert up.returncode == 0, f"alembic upgrade head failed: {up.stderr}\n{up.stdout}"

    chk = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert chk.returncode == 0, f"alembic check detected drift: {chk.stderr}\n{chk.stdout}"

    conn = sqlite3.connect(str(db_path))
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for expected in ("organizations", "projects", "companies", "assessments", "reports", "audit_logs", "tenant_api_keys"):
            assert expected in tables, f"Expected table '{expected}' missing after alembic upgrade head"

        org_ids = {row[0] for row in conn.execute("SELECT id FROM organizations").fetchall()}
        assert DEFAULT_ORG_ID in org_ids
    finally:
        conn.close()


def test_auth_required_blocks_unauthenticated_and_enforces_cross_org_isolation(isolated_ctx):
    """Verifies AUTH_REQUIRED=true rejects anonymous calls (401) and isolates organizations (403)."""
    client, db, _ = isolated_ctx

    # Unauthenticated calls must be rejected with 401 when AUTH_REQUIRED=true
    for method, url in [
        ("GET", "/api/v1/projects"),
        ("GET", "/api/v1/companies"),
        ("GET", "/api/v1/audit-logs"),
        ("POST", "/api/v1/projects"),
    ]:
        r = client.request(method, url, json={} if method == "POST" else None)
        assert r.status_code == 401, f"{method} {url} should return 401 when unauthenticated, got {r.status_code}"

    # Public landing sample routes stay accessible
    assert client.get("/api/v1/samples/acmeai/cyclonedx-aibom.json").status_code == 200

    org_a = _seed_org_roles(db, f"org-alpha-{uuid.uuid4().hex[:6]}")
    org_b = _seed_org_roles(db, f"org-beta-{uuid.uuid4().hex[:6]}")

    headers_a = {"X-API-Key": org_a[Role.ADMIN.value]}
    headers_b = {"X-API-Key": org_b[Role.ADMIN.value]}

    # Org Alpha creates a project & ingests telemetry
    proj_res = client.post(
        "/api/v1/projects",
        json={"name": "Alpha Bot Eval", "target_system": "AlphaAgent v1"},
        headers=headers_a,
    )
    assert proj_res.status_code == 201, proj_res.text
    proj_alpha = proj_res.json()
    assert proj_alpha["org_id"] == org_a["org_id"]
    proj_id = proj_alpha["id"]
    comp_id = proj_alpha["company_id"]

    ingest_res = client.post(
        f"/api/v1/projects/{proj_id}/ingest",
        json=_sample_trace_payload("4" * 32, "5" * 16),
        headers=headers_a,
    )
    assert ingest_res.status_code == 200, ingest_res.text

    ass_res = client.post(f"/api/v1/projects/{proj_id}/assessments", json={"selected_engines": ["autonomy"]}, headers=headers_a)
    assert ass_res.status_code == 200, ass_res.text
    ass_id = ass_res.json()["id"]

    rep_res = client.post(f"/api/v1/projects/{proj_id}/reports?assessment_id={ass_id}", headers=headers_a)
    assert rep_res.status_code == 200, rep_res.text
    rep_id = rep_res.json()["report_id"]

    # Org Beta lists projects & companies -> ZERO Org Alpha records leaked
    list_proj_b = client.get("/api/v1/projects", headers=headers_b)
    assert list_proj_b.status_code == 200
    assert all(p["id"] != proj_id for p in list_proj_b.json())

    list_comp_b = client.get("/api/v1/companies", headers=headers_b)
    assert list_comp_b.status_code == 200
    assert all(c["id"] != comp_id for c in list_comp_b.json())

    # Org Beta attempts direct cross-org read/write on every tenant-scoped endpoint -> 403 Forbidden
    forbidden_probes = [
        ("GET", f"/api/v1/projects/{proj_id}", None),
        ("PATCH", f"/api/v1/projects/{proj_id}", {"name": "Hijack"}),
        ("POST", f"/api/v1/projects/{proj_id}/archive", None),
        ("POST", f"/api/v1/projects/{proj_id}/ingest", _sample_trace_payload("6" * 32, "7" * 16)),
        ("GET", f"/api/v1/projects/{proj_id}/evidence", None),
        ("POST", f"/api/v1/projects/{proj_id}/assessments", {}),
        ("GET", f"/api/v1/projects/{proj_id}/assessments", None),
        ("GET", f"/api/v1/assessments/{ass_id}", None),
        ("GET", f"/api/v1/projects/{proj_id}/findings", None),
        ("POST", f"/api/v1/projects/{proj_id}/reports", None),
        ("GET", f"/api/v1/projects/{proj_id}/reports", None),
        ("GET", f"/api/v1/reports/{rep_id}/download?format=json", None),
        ("GET", f"/api/v1/companies/{comp_id}/autonomy", None),
        ("GET", f"/api/v1/companies/{comp_id}/aibom", None),
        ("GET", f"/api/v1/companies/{comp_id}/memo", None),
        ("POST", f"/api/v1/companies/{comp_id}/bundle", {}),
    ]
    for method, url, body in forbidden_probes:
        resp = client.request(method, url, json=body, headers=headers_b)
        assert resp.status_code == 403, f"Cross-org {method} {url} returned {resp.status_code} instead of 403: {resp.text}"

    # Org Beta attempts /v1/traces with X-Company-Id pointing to Org Alpha's company -> 403
    otlp_cross = client.post(
        "/v1/traces",
        json=_sample_trace_payload("8" * 32, "9" * 16),
        headers={**headers_b, "X-Company-Id": comp_id},
    )
    assert otlp_cross.status_code == 403


def test_rbac_matrix_and_immutable_audit_log_lifecycle(isolated_ctx):
    """
    Tests exact RBAC matrix across Admin, Auditor, Viewer, and IngestKey, plus
    append-only AuditLog immutability and log recording for governed actions.
    """
    client, db, tmp_path = isolated_ctx
    org = _seed_org_roles(db, f"org-rbac-{uuid.uuid4().hex[:6]}")

    admin_hdr = {"X-API-Key": org[Role.ADMIN.value]}
    auditor_hdr = {"X-API-Key": org[Role.AUDITOR.value]}
    viewer_hdr = {"X-API-Key": org[Role.VIEWER.value]}
    ingest_hdr = {"X-API-Key": org[Role.INGEST_KEY.value]}

    # 1. Admin creates project + Claim for override test
    create_res = client.post(
        "/api/v1/projects",
        json={"name": "RBAC Project", "target_system": "RBAC-Bot"},
        headers=admin_hdr,
    )
    assert create_res.status_code == 201
    proj_id = create_res.json()["id"]
    comp_id = create_res.json()["company_id"]

    claim = Claim(
        org_id=org["org_id"],
        company_id=comp_id,
        category="autonomy",
        claim_text="95% Autonomous",
        source="Deck",
        target_value="95%",
    )
    db.add(claim)
    db.commit()
    db.refresh(claim)

    # 2. IngestKey: ALLOWED on ingest endpoints, DENIED (403) on management/assessment/reporting/override
    assert (
        client.post(
            f"/api/v1/projects/{proj_id}/ingest",
            json=_sample_trace_payload("a" * 32, "b" * 16),
            headers=ingest_hdr,
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/v1/traces",
            json=_sample_trace_payload("c" * 32, "d" * 16),
            headers={**ingest_hdr, "X-Company-Id": comp_id},
        ).status_code
        == 200
    )
    # Create a scoped key tied to comp_id so /api/v1/evidence/ingest matches TenantApiKey company check cleanly
    ev_ingest_key, _ = create_test_api_key(
        db,
        company_id=comp_id,
        tenant_id=org["tenant_id"],
        org_id=org["org_id"],
        role=Role.INGEST_KEY.value,
        scopes="evidence:write",
    )
    assert (
        client.post(
            f"/api/v1/evidence/ingest?company_id={comp_id}&source_type=otlp",
            json=_sample_trace_payload("e" * 32, "f" * 16),
            headers={"X-API-Key": ev_ingest_key},
        ).status_code
        == 200
    )

    for method, url, body in [
        ("GET", "/api/v1/projects", None),
        ("POST", "/api/v1/projects", {"name": "Nope"}),
        ("POST", f"/api/v1/projects/{proj_id}/assessments", {}),
        ("GET", f"/api/v1/projects/{proj_id}/reports", None),
        ("GET", f"/api/v1/companies/{comp_id}/aibom", None),
        ("POST", f"/api/v1/companies/{comp_id}/bundle", {}),
        ("PATCH", f"/api/v1/projects/{proj_id}/claims/{claim.id}/override", {"verification_status": "VERIFIED"}),
        ("GET", "/api/v1/audit-logs", None),
    ]:
        r = client.request(method, url, json=body, headers=ingest_hdr)
        assert r.status_code == 403, f"IngestKey should be blocked (403) from {method} {url}, got {r.status_code}"

    # 3. Viewer: READ-ONLY ALLOWED, MUTATIONS/INGEST/SEAL/OVERRIDE DENIED (403)
    for url in [
        "/api/v1/projects",
        f"/api/v1/projects/{proj_id}",
        f"/api/v1/projects/{proj_id}/evidence",
        f"/api/v1/projects/{proj_id}/assessments",
        f"/api/v1/projects/{proj_id}/reports",
        f"/api/v1/companies/{comp_id}/aibom",
    ]:
        assert client.get(url, headers=viewer_hdr).status_code == 200, f"Viewer should read {url}"

    for method, url, body in [
        ("POST", "/api/v1/projects", {"name": "Viewer Fail"}),
        ("PATCH", f"/api/v1/projects/{proj_id}", {"name": "Viewer Patch"}),
        ("POST", f"/api/v1/projects/{proj_id}/archive", None),
        ("POST", f"/api/v1/projects/{proj_id}/ingest", _sample_trace_payload("1" * 32, "2" * 16)),
        ("POST", f"/api/v1/projects/{proj_id}/assessments", {}),
        ("POST", f"/api/v1/projects/{proj_id}/reports", None),
        ("PATCH", f"/api/v1/projects/{proj_id}/claims/{claim.id}/override", {"verification_status": "VERIFIED"}),
        ("POST", f"/api/v1/companies/{comp_id}/bundle", {"output_dir": str(tmp_path / "b_viewer")}),
        ("POST", "/v1/traces", _sample_trace_payload("1" * 32, "3" * 16)),
        ("GET", "/api/v1/audit-logs", None),
    ]:
        r = client.request(method, url, json=body, headers=viewer_hdr)
        assert r.status_code == 403, f"Viewer should be blocked (403) from {method} {url}, got {r.status_code}"

    # 4. Auditor: ALLOWED to run assessments, override claims, seal bundles, and export reports
    ass_r = client.post(
        f"/api/v1/projects/{proj_id}/assessments",
        json={"selected_engines": ["autonomy", "economics"]},
        headers=auditor_hdr,
    )
    assert ass_r.status_code == 200, ass_r.text
    ass_id = ass_r.json()["id"]

    ov_r = client.patch(
        f"/api/v1/projects/{proj_id}/claims/{claim.id}/override",
        json={"verification_status": "CONTRADICTED", "verification_reason": "Manual auditor review of traces"},
        headers=auditor_hdr,
    )
    assert ov_r.status_code == 200, ov_r.text
    assert ov_r.json()["verification_status"] == "CONTRADICTED"

    bundle_out = tmp_path / "sealed_bundle"
    seal_r = client.post(
        f"/api/v1/companies/{comp_id}/bundle",
        json={"output_dir": str(bundle_out)},
        headers=auditor_hdr,
    )
    assert seal_r.status_code == 200, seal_r.text

    rep_r = client.post(f"/api/v1/projects/{proj_id}/reports?assessment_id={ass_id}", headers=auditor_hdr)
    assert rep_r.status_code == 200, rep_r.text
    rep_id = rep_r.json()["report_id"]

    dl_r = client.get(f"/api/v1/reports/{rep_id}/download?format=json", headers=viewer_hdr)
    assert dl_r.status_code == 200

    # 5. Verify immutable AuditLog entries were recorded across all governed events
    logs_res = client.get("/api/v1/audit-logs", headers=auditor_hdr)
    assert logs_res.status_code == 200
    logs = logs_res.json()
    actions = {entry["action"] for entry in logs}
    for expected_action in ("PROJECT_CREATED", "INGEST_TELEMETRY", "ASSESSMENT_RUN", "CLAIM_OVERRIDE", "BUNDLE_SEAL", "REPORT_EXPORT"):
        assert expected_action in actions, f"Missing expected AuditLog action '{expected_action}' in {actions}"
    assert all(entry["org_id"] == org["org_id"] for entry in logs)

    # 6. Verify ORM append-only immutability on AuditLog (cannot UPDATE or DELETE)
    first_log = db.query(AuditLog).filter(AuditLog.org_id == org["org_id"]).first()
    assert first_log is not None

    first_log.action = "TAMPERED"
    with pytest.raises(ValueError, match="append-only"):
        db.commit()
    db.rollback()

    db.delete(first_log)
    with pytest.raises(ValueError, match="append-only"):
        db.commit()
    db.rollback()
