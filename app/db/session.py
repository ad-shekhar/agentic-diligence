import logging
from typing import Any, Dict

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings
from app.db.url import is_postgres_url, is_sqlite_url, normalize_database_url

logger = logging.getLogger(__name__)

DATABASE_URL = normalize_database_url(settings.DATABASE_URL)


def get_engine_kwargs(db_url: str) -> Dict[str, Any]:
    """Builds backend-appropriate SQLAlchemy engine arguments for SQLite vs. PostgreSQL (Neon)."""
    normalized = normalize_database_url(db_url)
    if is_sqlite_url(normalized):
        return {
            "connect_args": {"check_same_thread": False, "timeout": 30.0},
            "echo": False,
        }
    if is_postgres_url(normalized):
        return {
            "pool_pre_ping": True,
            "pool_recycle": 300,
            "pool_size": 5,
            "max_overflow": 5,
            "echo": False,
        }
    return {"echo": False}


engine = create_engine(
    DATABASE_URL,
    **get_engine_kwargs(DATABASE_URL),
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_default_organization(db) -> None:
    """Ensures the backward-compatible default Organization row exists."""
    from app.db.models import DEFAULT_ORG_ID, Organization

    existing = db.query(Organization).filter(Organization.id == DEFAULT_ORG_ID).first()
    if not existing:
        db.add(
            Organization(
                id=DEFAULT_ORG_ID,
                name="Default Organization",
                slug="default",
            )
        )
        db.flush()


def init_db():
    from app.db import models  # noqa: F401
    from app.db.models import DEFAULT_ORG_ID, Organization

    if settings.AUTO_CREATE_TABLES:
        Base.metadata.create_all(bind=engine)

    # Seed default organization row for local/demo compatibility
    seed_db = SessionLocal()
    try:
        if not seed_db.query(Organization).filter(Organization.id == DEFAULT_ORG_ID).first():
            seed_db.add(
                Organization(
                    id=DEFAULT_ORG_ID,
                    name="Default Organization",
                    slug="default",
                )
            )
            seed_db.commit()
    except SQLAlchemyError as exc:
        seed_db.rollback()
        logger.warning("Default organization bootstrap check skipped: %s", exc)
    finally:
        seed_db.close()

    # Ensure SQLite backward compatibility with dynamic column migrations and WAL mode
    if not is_sqlite_url(DATABASE_URL):
        return

    with engine.connect() as conn:
        try:
            if ":memory:" not in settings.DATABASE_URL:
                conn.execute(text("PRAGMA journal_mode=WAL;"))
                conn.execute(text("PRAGMA synchronous=NORMAL;"))
                conn.commit()

            org_scoped_tables = [
                "companies",
                "traces",
                "claims",
                "reports",
                "payload_provenance",
                "tenant_api_keys",
                "projects",
                "assessments",
                "ingestion_jobs",
            ]
            for tbl in org_scoped_tables:
                cols = [r[1] for r in conn.execute(text(f"PRAGMA table_info({tbl})")).fetchall()]
                if cols and "org_id" not in cols:
                    conn.execute(
                        text(f"ALTER TABLE {tbl} ADD COLUMN org_id VARCHAR(36) NOT NULL DEFAULT '{DEFAULT_ORG_ID}'")
                    )
                    conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl}_org_id ON {tbl} (org_id)"))
                    conn.commit()

            cols_keys = [r[1] for r in conn.execute(text("PRAGMA table_info(tenant_api_keys)")).fetchall()]
            if cols_keys and "role" not in cols_keys:
                conn.execute(
                    text("ALTER TABLE tenant_api_keys ADD COLUMN role VARCHAR(32) NOT NULL DEFAULT 'Admin'")
                )
                conn.commit()

            cols_traces = [r[1] for r in conn.execute(text("PRAGMA table_info(traces)")).fetchall()]
            if cols_traces and "provenance_hash" not in cols_traces:
                conn.execute(text("ALTER TABLE traces ADD COLUMN provenance_hash VARCHAR(64)"))
                conn.commit()

            cols_rep = [r[1] for r in conn.execute(text("PRAGMA table_info(reports)")).fetchall()]
            if cols_rep and "assessment_id" not in cols_rep:
                conn.execute(text("ALTER TABLE reports ADD COLUMN assessment_id VARCHAR(36)"))
                conn.commit()

            cols_ass = [r[1] for r in conn.execute(text("PRAGMA table_info(assessments)")).fetchall()]
            if cols_ass:
                if "trigger_type" not in cols_ass:
                    conn.execute(text("ALTER TABLE assessments ADD COLUMN trigger_type VARCHAR(50) DEFAULT 'MANUAL'"))
                if "overall_risk_score" not in cols_ass:
                    conn.execute(text("ALTER TABLE assessments ADD COLUMN overall_risk_score FLOAT"))
                if "autonomy_score" not in cols_ass:
                    conn.execute(text("ALTER TABLE assessments ADD COLUMN autonomy_score FLOAT"))
                if "summary_verdict" not in cols_ass:
                    conn.execute(text("ALTER TABLE assessments ADD COLUMN summary_verdict VARCHAR(50)"))
                if "engines_executed" not in cols_ass:
                    conn.execute(text("ALTER TABLE assessments ADD COLUMN engines_executed JSON"))
                conn.commit()

            cols_prov = [r[1] for r in conn.execute(text("PRAGMA table_info(payload_provenance)")).fetchall()]
            if cols_prov:
                if "redacted_field_count" not in cols_prov:
                    conn.execute(text("ALTER TABLE payload_provenance ADD COLUMN redacted_field_count INTEGER NOT NULL DEFAULT 0"))
                if "redaction_categories" not in cols_prov:
                    conn.execute(text("ALTER TABLE payload_provenance ADD COLUMN redaction_categories JSON"))
                conn.commit()

            cols_jobs = [r[1] for r in conn.execute(text("PRAGMA table_info(ingestion_jobs)")).fetchall()]
            if cols_jobs:
                if "redacted_field_count" not in cols_jobs:
                    conn.execute(text("ALTER TABLE ingestion_jobs ADD COLUMN redacted_field_count INTEGER NOT NULL DEFAULT 0"))
                if "redaction_categories" not in cols_jobs:
                    conn.execute(text("ALTER TABLE ingestion_jobs ADD COLUMN redaction_categories JSON"))
                if "completed_at" not in cols_jobs:
                    conn.execute(text("ALTER TABLE ingestion_jobs ADD COLUMN completed_at DATETIME"))
                conn.commit()
        except SQLAlchemyError as exc:
            logger.warning("Database compatibility migration check failed: %s", exc)
