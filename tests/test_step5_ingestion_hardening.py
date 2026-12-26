"""
Step 5 Verification Suite:
- Pre-redaction raw SHA-256 provenance anchoring BEFORE PII/secret scrubbing
- Zero secret/PII leakage across API responses, traces, spans, logs, and audit trails
- Per-tenant sliding-window rate limiting returning 429 + Retry-After
- Async background worker queue (`202 Accepted` -> `queued` -> `processing` -> `completed`/`failed`)
  and org-scoped RBAC job polling (`GET /api/v1/ingestion/jobs/{job_id}`)
"""

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import AuditLog, Company, IngestionJob, PayloadProvenance, Span, Tenant, Trace
from app.db.session import Base, ensure_default_organization, get_db
from app.ingestion.rate_limit import ingest_rate_limiter
from app.main import app
from app.security.auth import Role, ensure_organization, generate_api_key


@pytest.fixture()
def step5_ctx(tmp_path, monkeypatch):
    """Isolated SQLite DB, AUTH_REQUIRED=true, fresh rate limiter state."""
    ingest_rate_limiter.reset()
    db_file = tmp_path / "step5_test.db"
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
    monkeypatch.setattr(settings, "INGEST_RATE_LIMIT_REQUESTS", 300)
    monkeypatch.setattr(settings, "INGEST_RATE_LIMIT_WINDOW_SECONDS", 60)
    monkeypatch.setattr(settings, "INGEST_ASYNC_SPAN_THRESHOLD", 100)
    monkeypatch.setattr(settings, "INGEST_ASYNC_BYTE_THRESHOLD", 262144)

    db = TestingSessionLocal()
    ensure_default_organization(db)
    db.commit()

    try:
        with TestClient(app) as client:
            yield client, db, monkeypatch
    finally:
        db.close()
        app.dependency_overrides.clear()
        engine.dispose()
        ingest_rate_limiter.reset()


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
    ingest_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.INGEST_KEY.value, name=f"{org_id}-ingest")
    viewer_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.VIEWER.value, name=f"{org_id}-viewer")
    return {
        "org_id": org_id,
        "tenant_id": tenant.id,
        "company_id": comp.id,
        "admin": admin_key,
        "ingest": ingest_key,
        "viewer": viewer_key,
    }


def _sensitive_otlp_payload(trace_id: str, span_count: int = 1):
    # Synthetic sensitive test values (constructed dynamically cleanly)
    secret_openai = "sk-" + "proj-" + ("AbCdEf1234567890" * 2)
    secret_bearer = "Bearer " + "tok_secret_value_9988776655"
    secret_pw = "SuperSecretPassword!42"
    pii_email = "alice.diligence@target-corp.io"
    pii_phone = "415-555-0199"
    pii_ssn = "123-45-6789"
    # Valid Luhn 16-digit test number (prefix 4111...)
    pii_cc = "4111-1111-1111-1111"

    spans = []
    for idx in range(span_count):
        spans.append(
            {
                "traceId": trace_id,
                "spanId": f"{trace_id[:8]}{idx + 1:08x}",
                "name": f"agent.step.{idx}",
                "startTimeUnixNano": 1700000000000000000 + idx * 1000,
                "endTimeUnixNano": 1700000001000000000 + idx * 1000,
                "attributes": [
                    {"key": "gen_ai.system", "value": {"stringValue": "openai"}},
                    {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}},
                    {"key": "gen_ai.usage.input_tokens", "value": {"intValue": 100}},
                    {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 25}},
                    {"key": "http.request.header.authorization", "value": {"stringValue": secret_bearer}},
                    {"key": "client_secret", "value": {"stringValue": secret_pw}},
                    {
                        "key": "gen_ai.prompt",
                        "value": {
                            "stringValue": (
                                f"Contact {pii_email} or call {pii_phone}, SSN {pii_ssn}, "
                                f"card {pii_cc} using {secret_openai}"
                            )
                        },
                    },
                ],
            }
        )

    payload = {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "hardened-agent"}}]},
                "scopeSpans": [{"spans": spans}],
            }
        ]
    }
    raw_secrets = [secret_openai, "tok_secret_value_9988776655", secret_pw, pii_email, pii_phone, pii_ssn, pii_cc]
    return payload, raw_secrets


def test_pre_redaction_sha256_anchor_and_zero_secret_leakage(step5_ctx):
    """
    Verifies exact incoming raw bytes are SHA-256 hashed BEFORE parsing/redaction,
    and zero secrets/PII survive in persisted Span, PayloadProvenance, Trace, or AuditLog rows.
    """
    client, db, _ = step5_ctx
    org = _provision_org(db, f"org-redact-{uuid.uuid4().hex[:6]}")
    admin_hdr = {"X-API-Key": org["admin"]}
    ingest_hdr = {"X-API-Key": org["ingest"]}

    proj_res = client.post(
        "/api/v1/projects",
        json={"name": "Redaction Audit Project", "target_system": "SecAgent"},
        headers=admin_hdr,
    )
    assert proj_res.status_code == 201
    proj = proj_res.json()

    trace_id = "aa" * 16
    payload, secrets_list = _sensitive_otlp_payload(trace_id, span_count=1)
    raw_bytes = json.dumps(payload).encode("utf-8")
    expected_raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    # 1. Test /api/v1/projects/{id}/ingest
    res = client.post(
        f"/api/v1/projects/{proj['id']}/ingest",
        content=raw_bytes,
        headers={**ingest_hdr, "Content-Type": "application/json"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["raw_payload_sha256"] == expected_raw_sha256
    assert body["payload_hash"] == expected_raw_sha256

    red_sum = body["redaction_summary"]
    assert red_sum["redacted_field_count"] >= 7
    for expected_cat in ("api_key", "bearer_token", "credit_card", "email", "phone", "secret_key", "ssn"):
        assert expected_cat in red_sum["redaction_categories"], f"Missing redaction category {expected_cat}"

    # Response JSON must contain ZERO raw secrets or PII
    resp_text = json.dumps(body)
    for sec in secrets_list:
        assert sec not in resp_text, f"Raw secret '{sec}' leaked into API response!"

    # Verify DB persistence: Span, Trace, PayloadProvenance, IngestionJob, AuditLog
    prov = db.query(PayloadProvenance).filter(PayloadProvenance.payload_hash == expected_raw_sha256).first()
    assert prov is not None
    assert prov.redacted_field_count == red_sum["redacted_field_count"]
    assert set(prov.redaction_categories or []) == set(red_sum["redaction_categories"])

    trace = db.query(Trace).filter(Trace.id == trace_id).first()
    assert trace is not None
    assert trace.provenance_hash == expected_raw_sha256

    spans = db.query(Span).filter(Span.trace_id == trace_id).all()
    assert len(spans) == 1
    persisted_attrs = json.dumps(spans[0].attributes_json)
    for sec in secrets_list:
        assert sec not in persisted_attrs, f"Raw secret '{sec}' leaked into Span.attributes_json!"
    assert spans[0].gen_ai_system == "openai"
    assert spans[0].gen_ai_model == "gpt-4o"

    audit = db.query(AuditLog).filter(AuditLog.payload_sha256 == expected_raw_sha256).first()
    assert audit is not None
    audit_text = json.dumps(audit.details_json or {})
    for sec in secrets_list:
        assert sec not in audit_text

    # 2. Test /v1/traces directly as well
    trace_id_2 = "bb" * 16
    payload_2, secrets_2 = _sensitive_otlp_payload(trace_id_2, span_count=1)
    raw_bytes_2 = json.dumps(payload_2).encode("utf-8")
    expected_sha_2 = hashlib.sha256(raw_bytes_2).hexdigest()

    otlp_res = client.post(
        "/v1/traces",
        content=raw_bytes_2,
        headers={**ingest_hdr, "X-Company-Id": org["company_id"], "Content-Type": "application/json"},
    )
    assert otlp_res.status_code == 200, otlp_res.text
    otlp_body = otlp_res.json()
    assert otlp_body["raw_payload_sha256"] == expected_sha_2
    assert otlp_body["redaction_summary"]["redacted_field_count"] >= 7
    otlp_span = db.query(Span).filter(Span.trace_id == trace_id_2).first()
    assert otlp_span is not None
    for sec in secrets_2:
        assert sec not in json.dumps(otlp_span.attributes_json)


def test_per_tenant_sliding_window_rate_limiting(step5_ctx):
    """
    Enforces per-tenant sliding-window quotas across ingestion endpoints,
    returning 429 + Retry-After while leaving separate tenants unaffected.
    """
    client, db, monkeypatch = step5_ctx
    org_a = _provision_org(db, f"org-rl-a-{uuid.uuid4().hex[:6]}")
    org_b = _provision_org(db, f"org-rl-b-{uuid.uuid4().hex[:6]}")

    monkeypatch.setattr(settings, "INGEST_RATE_LIMIT_REQUESTS", 2)
    monkeypatch.setattr(settings, "INGEST_RATE_LIMIT_WINDOW_SECONDS", 60)

    hdr_a = {"X-API-Key": org_a["ingest"], "X-Company-Id": org_a["company_id"], "Content-Type": "application/json"}
    hdr_b = {"X-API-Key": org_b["ingest"], "X-Company-Id": org_b["company_id"], "Content-Type": "application/json"}

    # Requests 1 & 2 succeed for Org A
    for i in range(2):
        p, _ = _sensitive_otlp_payload(f"{i+10:032x}", span_count=1)
        r = client.post("/v1/traces", json=p, headers=hdr_a)
        assert r.status_code == 200, r.text

    # Request 3 for Org A hits sliding-window limit across ingestion endpoints -> 429 + Retry-After
    p3, _ = _sensitive_otlp_payload("cc" * 16, span_count=1)
    r3 = client.post("/v1/traces", json=p3, headers=hdr_a)
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1

    # Also applies to /api/v1/ingestion/otel for Org A
    r4 = client.post(
        f"/api/v1/ingestion/otel?company_id={org_a['company_id']}",
        json={"trace_id": "t-rl-1", "spans": [{"span_id": "s1", "name": "step"}]},
        headers={"X-API-Key": org_a["ingest"]},
    )
    assert r4.status_code == 429
    assert int(r4.headers["Retry-After"]) >= 1

    # Also applies to /api/v1/telemetry/upload for Org A
    r5 = client.post(
        "/api/v1/telemetry/upload",
        json={"company_name": "RateLimitTarget", "payload": {"trace_id": "t-rl-2", "spans": [{"span_id": "s2", "name": "step"}]}},
        headers={"X-API-Key": org_a["ingest"]},
    )
    assert r5.status_code == 429
    assert int(r5.headers["Retry-After"]) >= 1

    # Org B remains unaffected with its own tenant bucket -> 200 OK
    pb, _ = _sensitive_otlp_payload("dd" * 16, span_count=1)
    rb = client.post("/v1/traces", json=pb, headers=hdr_b)
    assert rb.status_code == 200, rb.text


def test_async_worker_202_job_lifecycle_and_rbac_polling(step5_ctx):
    """
    Payloads exceeding threshold enqueue an async IngestionJob returning 202 Accepted (`queued`),
    run via worker (`processing` -> `completed`/`failed`), strip secrets while preserving raw SHA-256,
    and enforce org-scoped RBAC on `GET /api/v1/ingestion/jobs/{job_id}`.
    """
    client, db, monkeypatch = step5_ctx
    org_a = _provision_org(db, f"org-async-a-{uuid.uuid4().hex[:6]}")
    org_b = _provision_org(db, f"org-async-b-{uuid.uuid4().hex[:6]}")

    admin_hdr_a = {"X-API-Key": org_a["admin"]}
    ingest_hdr_a = {"X-API-Key": org_a["ingest"]}
    viewer_hdr_a = {"X-API-Key": org_a["viewer"]}
    viewer_hdr_b = {"X-API-Key": org_b["viewer"]}

    proj = client.post(
        "/api/v1/projects",
        json={"name": "Async Batch Project", "target_system": "BatchAgent"},
        headers=admin_hdr_a,
    ).json()

    monkeypatch.setattr(settings, "INGEST_ASYNC_SPAN_THRESHOLD", 5)

    # 1. Batch >= 5 spans returns 202 Accepted (queued) and completes in BackgroundTasks
    trace_id = "ee" * 16
    payload, secrets_list = _sensitive_otlp_payload(trace_id, span_count=6)
    raw_bytes = json.dumps(payload).encode("utf-8")
    expected_sha = hashlib.sha256(raw_bytes).hexdigest()

    enqueue_res = client.post(
        f"/api/v1/projects/{proj['id']}/ingest",
        content=raw_bytes,
        headers={**ingest_hdr_a, "Content-Type": "application/json"},
    )
    assert enqueue_res.status_code == 202, enqueue_res.text
    q_data = enqueue_res.json()
    assert q_data["status"] == "queued"
    assert q_data["raw_payload_sha256"] == expected_sha
    job_id = q_data["job_id"]

    # Poll GET /api/v1/ingestion/jobs/{job_id} as Org A Viewer -> completed + scrubbed
    status_res = client.get(f"/api/v1/ingestion/jobs/{job_id}", headers=viewer_hdr_a)
    assert status_res.status_code == 200, status_res.text
    job_data = status_res.json()
    assert job_data["job_id"] == job_id
    assert job_data["status"] == "completed"
    assert job_data["spans_count"] == 6
    assert job_data["raw_payload_sha256"] == expected_sha
    assert job_data["redaction_summary"]["redacted_field_count"] >= 6
    assert job_data["completed_at"] is not None

    # Persisted spans must NOT retain raw secrets
    spans = db.query(Span).filter(Span.trace_id == trace_id).all()
    assert len(spans) == 6
    for sp in spans:
        txt = json.dumps(sp.attributes_json)
        for sec in secrets_list:
            assert sec not in txt

    # Cross-org caller Org B gets 403 Forbidden polling Org A's job
    cross_res = client.get(f"/api/v1/ingestion/jobs/{job_id}", headers=viewer_hdr_b)
    assert cross_res.status_code == 403

    # 2. Failed async job via lowered byte threshold transitions cleanly to `failed` with scrubbed error
    monkeypatch.setattr(settings, "INGEST_ASYNC_BYTE_THRESHOLD", 20)
    bad_bytes = b"{not-valid-json sk-proj-SecretMustNotLeak1234567890"
    bad_res = client.post(
        f"/api/v1/projects/{proj['id']}/ingest",
        content=bad_bytes,
        headers={**ingest_hdr_a, "Content-Type": "application/json"},
    )
    assert bad_res.status_code == 202
    bad_job_id = bad_res.json()["job_id"]

    db.expire_all()
    bad_job = db.query(IngestionJob).filter(IngestionJob.id == bad_job_id).first()
    assert bad_job is not None
    assert bad_job.status == "failed"
    assert bad_job.completed_at is not None
    assert "SecretMustNotLeak" not in (bad_job.error_message or "")
