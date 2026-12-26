import logging

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)

# SQLite specific connect args: disable same-thread restriction and configure 30s lock timeout
connect_args = {"check_same_thread": False, "timeout": 30.0} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    from app.db import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    # Ensure SQLite backward compatibility with dynamic column migrations and WAL mode
    with engine.connect() as conn:
        try:
            from sqlalchemy import text
            if settings.DATABASE_URL.startswith("sqlite") and ":memory:" not in settings.DATABASE_URL:
                conn.execute(text("PRAGMA journal_mode=WAL;"))
                conn.execute(text("PRAGMA synchronous=NORMAL;"))
                conn.commit()
            result = conn.execute(text("PRAGMA table_info(traces)")).fetchall()
            cols = [r[1] for r in result]
            if cols and "provenance_hash" not in cols:
                conn.execute(text("ALTER TABLE traces ADD COLUMN provenance_hash VARCHAR(64)"))
                conn.commit()

            result_rep = conn.execute(text("PRAGMA table_info(reports)")).fetchall()
            cols_rep = [r[1] for r in result_rep]
            if cols_rep and "assessment_id" not in cols_rep:
                conn.execute(text("ALTER TABLE reports ADD COLUMN assessment_id VARCHAR(36)"))
                conn.commit()

            result_ass = conn.execute(text("PRAGMA table_info(assessments)")).fetchall()
            cols_ass = [r[1] for r in result_ass]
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
        except SQLAlchemyError as exc:
            logger.warning("Database compatibility migration check failed: %s", exc)
