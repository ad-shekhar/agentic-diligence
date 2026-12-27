"""Tests for Free-Tier Deployment Readiness (PostgreSQL URLs, Health, Idempotent Seed, Read-Only Demo)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.config import Settings, get_cors_origins, resolve_output_subdir, settings
from app.db.models import Base, Company
from app.db.reset import seed_demo_if_empty
from app.db.session import get_db, get_engine_kwargs
from app.db.url import is_postgres_url, is_sqlite_url, normalize_database_url
from app.main import app
from app.security.auth import Role, create_test_api_key


def test_normalize_database_url_preserves_sqlite_and_neon_params():
    assert normalize_database_url("sqlite:///./agentic_diligence.db") == "sqlite:///./agentic_diligence.db"
    assert is_sqlite_url("sqlite:///./agentic_diligence.db")

    neon_postgres_scheme = "postgres://u:p@ep-cool-123.us-east-2.aws.neon.tech/neondb"
    normalized = normalize_database_url(neon_postgres_scheme)
    assert normalized == (
        "postgresql+psycopg://u:p@ep-cool-123.us-east-2.aws.neon.tech/neondb?sslmode=require"
    )
    assert is_postgres_url(normalized)

    neon_with_params = (
        "postgresql://u:p@ep-cool-123.us-east-2.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    normalized_params = normalize_database_url(neon_with_params)
    assert normalized_params == (
        "postgresql+psycopg://u:p@ep-cool-123.us-east-2.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert normalized_params.count("sslmode=") == 1

    local_pg = normalize_database_url("postgres://agd:agd@localhost:5432/agentic_diligence")
    assert local_pg == "postgresql+psycopg://agd:agd@localhost:5432/agentic_diligence"


def test_postgres_engine_kwargs_and_cors_parsing(monkeypatch):
    pg_kwargs = get_engine_kwargs("postgres://u:p@ep-neon.tech/neondb")
    assert pg_kwargs["pool_pre_ping"] is True
    assert pg_kwargs["pool_recycle"] == 300
    assert pg_kwargs["pool_size"] == 5
    assert "connect_args" not in pg_kwargs

    sqlite_kwargs = get_engine_kwargs("sqlite:///./local.db")
    assert sqlite_kwargs["connect_args"]["check_same_thread"] is False

    monkeypatch.setattr(settings, "CORS_ALLOW_ORIGINS", "")
    assert get_cors_origins() == []

    monkeypatch.setattr(settings, "CORS_ALLOW_ORIGINS", "https://a.example.com, https://b.example.com")
    assert get_cors_origins() == ["https://a.example.com", "https://b.example.com"]


def test_resolve_output_subdir_honors_env_override(monkeypatch, tmp_path):
    target_root = str(tmp_path / "agd-artifacts")
    monkeypatch.setenv("AGD_DEFAULT_OUTPUT_DIR", target_root)
    resolved = resolve_output_subdir("samples", "acmeai")
    assert resolved == os.path.join(target_root, "samples", "acmeai")


def test_health_endpoint_ok_and_db_failure():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database"] == "ok"

    broken_db = MagicMock()
    broken_db.execute.side_effect = SQLAlchemyError("connection dropped")

    def _override_broken():
        yield broken_db

    app.dependency_overrides[get_db] = _override_broken
    try:
        fail_resp = client.get("/health")
        assert fail_resp.status_code == 503
        assert fail_resp.json()["database"] == "unavailable"
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_seed_demo_if_empty_is_strictly_idempotent(tmp_path):
    db_file = tmp_path / "seed_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    with TestSession() as db:
        first = seed_demo_if_empty(db=db, sample_size=20)
        assert first["status"] == "SEEDED_ON_EMPTY"
        assert first["seeded_count"] == 3
        assert db.query(Company).count() == 3

        second = seed_demo_if_empty(db=db, sample_size=20)
        assert second["status"] == "SKIPPED_NON_EMPTY"
        assert second["seeded_count"] == 0
        assert db.query(Company).count() == 3

    test_engine.dispose()


def test_public_demo_readonly_guard_and_upload_cap(monkeypatch, tmp_path):
    db_file = tmp_path / "readonly_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    with TestSession() as setup_db:
        viewer_key, _ = create_test_api_key(
            setup_db, company_id="comp-ro-1", org_id="org-ro", role=Role.VIEWER.value
        )
        admin_key, _ = create_test_api_key(
            setup_db, company_id="comp-ro-2", org_id="org-ro", role=Role.ADMIN.value
        )

    def _override_db():
        with TestSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    monkeypatch.setattr(settings, "PUBLIC_DEMO_READONLY", True)

    client = TestClient(app)
    try:
        # Read-only endpoints work without auth
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/projects").status_code == 200

        # Stateless trace segmentation POST allowed
        seg_resp = client.post(
            "/api/v1/traces/segment",
            json={"trace_id": "t1", "spans": []},
        )
        assert seg_resp.status_code == 200

        # Anonymous state-mutating POST rejected with 403
        anon_create = client.post(
            "/api/v1/projects",
            json={"name": "Blocked Public Write", "target_system": "TestBot"},
        )
        assert anon_create.status_code == 403
        assert anon_create.json()["mode"] == "PUBLIC_DEMO_READONLY"

        # Viewer credential also rejected for mutating write
        viewer_create = client.post(
            "/api/v1/projects",
            headers={"X-API-Key": viewer_key},
            json={"name": "Viewer Write", "target_system": "TestBot"},
        )
        assert viewer_create.status_code == 403

        # Admin credential IS allowed to write
        admin_create = client.post(
            "/api/v1/projects",
            headers={"X-API-Key": admin_key},
            json={"name": "Authorized Admin Project", "target_system": "AdminBot"},
        )
        assert admin_create.status_code == 201
        assert admin_create.json()["name"] == "Authorized Admin Project"

        # MAX_UPLOAD_BYTES cap is enforced on /v1/traces
        monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 64)
        oversized = client.post(
            "/v1/traces",
            headers={"X-API-Key": admin_key, "Content-Type": "application/json"},
            content=b'{"resourceSpans": [' + b" " * 128 + b"]}",
        )
        assert oversized.status_code == 413
    finally:
        app.dependency_overrides.pop(get_db, None)
        test_engine.dispose()


def test_settings_normalizes_postgres_database_url():
    cfg = Settings(DATABASE_URL="postgres://u:p@ep-test.neon.tech/db")
    assert cfg.DATABASE_URL == "postgresql+psycopg://u:p@ep-test.neon.tech/db?sslmode=require"
