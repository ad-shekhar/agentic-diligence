"""Full-platform Pitch QA Integrity Suite (Strict FK=ON, Empty Projects, Demo Modes, Concurrency & Secrets)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import Base, Company, Trace
from app.db.reset import seed_demo_if_empty
from app.db.session import get_db
from app.main import app


@pytest.fixture()
def strict_fk_session_factory(tmp_path):
    """Creates an isolated SQLite DB with PRAGMA foreign_keys=ON (matching PostgreSQL FK enforcement)."""
    db_file = tmp_path / "strict_fk.db"
    eng = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(eng, "connect")
    def _enable_fk(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=eng)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    yield factory, eng
    eng.dispose()


def test_strict_foreign_keys_seed_empty_project_ingest_assess_and_report(strict_fk_session_factory):
    """
    Reproduces strict PostgreSQL FK enforcement locally across:
    - seed_demo_if_empty()
    - unauthenticated create_project (tenant_id='local-dev-tenant')
    - zero-trace empty project across all 10 engines & reports
    - OTLP MCP ingestion + 11-step orchestration + scenario comparison
    """
    SessionFactory, _ = strict_fk_session_factory

    with SessionFactory() as db:
        seeded = seed_demo_if_empty(db=db, sample_size=15)
        assert seeded["status"] == "SEEDED_ON_EMPTY"
        assert seeded["seeded_count"] == 3
        assert db.query(Company).count() == 3

    def _override():
        with SessionFactory() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    client = TestClient(app)
    try:
        # 1. Empty project creation under unauthenticated local-dev-tenant
        create_res = client.post(
            "/api/v1/projects",
            json={
                "name": "Pitch Validation Target",
                "target_name": "PitchAgent",
                "target_system": "PitchAgent v1",
            },
        )
        assert create_res.status_code == 201, create_res.text
        pid = create_res.json()["id"]
        cid = create_res.json()["company_id"]

        # 2. All empty-project GET views & reports succeed without ZeroDivision / 500
        for ep in [
            f"/api/v1/projects/{pid}",
            f"/api/v1/projects/{pid}/findings",
            f"/api/v1/projects/{pid}/evidence",
            f"/api/v1/projects/{pid}/aibom/spdx",
            f"/api/v1/companies/{cid}/autonomy",
            f"/api/v1/companies/{cid}/economics",
            f"/api/v1/companies/{cid}/dependencies",
            f"/api/v1/companies/{cid}/cascades",
            f"/api/v1/companies/{cid}/tool-risk",
            f"/api/v1/companies/{cid}/defensibility",
            f"/api/v1/companies/{cid}/claim-matrix",
            f"/api/v1/companies/{cid}/aibom/cyclonedx",
        ]:
            res = client.get(ep)
            assert res.status_code == 200, f"GET {ep} returned {res.status_code}: {res.text}"

        # 3. Comparison against scenario_b resolves pre-seeded scenario cleanly
        cmp_res = client.get(f"/api/v1/comparison?target_a={cid}&target_b=scenario_b")
        assert cmp_res.status_code == 200, cmp_res.text
        assert len(cmp_res.json()["matrix"]) > 0

        # 4. Ingest OTLP trace with embedded secrets & verify redaction + pre-redaction SHA-256
        secret_tok = "sk-proj-UltraSecretDemoKey1234567890"
        email_pii = "pitch.founder@stealthcorp.ai"
        payload = {
            "resourceSpans": [
                {
                    "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "pitch-agent"}}]},
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": "abcdef0123456789abcdef0123456789",
                                    "spanId": "1111222233334444",
                                    "name": "mcp.tool_call.read_file",
                                    "kind": 3,
                                    "startTimeUnixNano": "1726999300000000000",
                                    "endTimeUnixNano": "1726999300500000000",
                                    "attributes": [
                                        {"key": "gen_ai.provider.name", "value": {"stringValue": "openai"}},
                                        {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}},
                                        {"key": "gen_ai.tool.name", "value": {"stringValue": "read_file"}},
                                        {"key": "gen_ai.operation.name", "value": {"stringValue": "execute_tool"}},
                                        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": 300}},
                                        {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 100}},
                                        {"key": "auth_header", "value": {"stringValue": f"Bearer {secret_tok}"}},
                                        {"key": "user_email", "value": {"stringValue": email_pii}},
                                    ],
                                    "status": {"code": 1},
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        raw_bytes = json.dumps(payload).encode("utf-8")
        expected_sha = hashlib.sha256(raw_bytes).hexdigest()

        ing_res = client.post(
            f"/api/v1/projects/{pid}/ingest",
            content=raw_bytes,
            headers={"Content-Type": "application/json"},
        )
        assert ing_res.status_code == 200, ing_res.text
        ing_data = ing_res.json()
        assert ing_data["raw_payload_sha256"] == expected_sha
        assert ing_data["redaction_summary"]["redacted_field_count"] >= 2

        # Assert zero raw secret/PII exists in persisted spans or evidence endpoints
        ev_res = client.get(f"/api/v1/projects/{pid}/evidence")
        assert secret_tok not in ev_res.text
        assert email_pii not in ev_res.text

        # 5. Execute assessment & generate report snapshot
        ass_res = client.post(f"/api/v1/projects/{pid}/assessments", json={})
        assert ass_res.status_code == 200, ass_res.text
        assert ass_res.json()["status"] == "COMPLETED"

        rep_res = client.post(f"/api/v1/projects/{pid}/reports")
        assert rep_res.status_code == 200, rep_res.text

        # 6. Public sample endpoints work cleanly
        pdf_res = client.get("/api/v1/samples/acmeai/ic-memo.pdf")
        assert pdf_res.status_code == 200
        assert pdf_res.content[:4] == b"%PDF"

        cdx_res = client.get("/api/v1/samples/acmeai/cyclonedx-aibom.json")
        assert cdx_res.status_code == 200
        assert cdx_res.json()["bomFormat"] == "CycloneDX"
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_public_demo_readonly_scenario_and_concurrent_reads(strict_fk_session_factory, monkeypatch):
    """
    Verifies PUBLIC_DEMO_READONLY serves pre-seeded scenarios on GET without mutating DB row counts,
    blocks non-seeded scenario synthesis on GET, and handles parallel read bursts cleanly.
    """
    SessionFactory, _ = strict_fk_session_factory
    with SessionFactory() as db:
        seed_demo_if_empty(db=db, sample_size=12)
        initial_companies = db.query(Company).count()
        initial_traces = db.query(Trace).count()

    def _override():
        with SessionFactory() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    monkeypatch.setattr(settings, "PUBLIC_DEMO_READONLY", True)
    client = TestClient(app)
    try:
        # Pre-seeded scenario_a succeeds without inserting duplicate companies or traces
        sc_ok = client.get("/api/v1/scenarios/scenario_a/run?sample_size=100")
        assert sc_ok.status_code == 200, sc_ok.text

        with SessionFactory() as db:
            assert db.query(Company).count() == initial_companies
            assert db.query(Trace).count() == initial_traces

        # Non-seeded scenario_f returns 403 rather than writing synthetic rows in read-only mode
        sc_blocked = client.get("/api/v1/scenarios/scenario_f/run?sample_size=100")
        assert sc_blocked.status_code == 403

        # Concurrent burst across health + catalog + sample JSON
        def _hit(path: str) -> int:
            return client.get(path).status_code

        paths = ["/health", "/api/v1/companies", "/api/v1/samples/acmeai/cyclonedx-aibom.json"] * 4
        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(_hit, paths))
        assert all(s == 200 for s in statuses), f"Concurrent read failure: {statuses}"
    finally:
        app.dependency_overrides.pop(get_db, None)
