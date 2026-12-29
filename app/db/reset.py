"""
Idempotent Dev / Demo Database Reset & Clean Benchmark Seeding Utility.

Provides:
- `reset_and_seed_dev_db()`: wipes workspace database and seeds 3 AcmeAI benchmark projects.
- `seed_demo_if_empty()`: non-destructive cold-start bootstrap for empty deployments
  (e.g. Render + Neon Postgres with `SEED_DEMO_ON_EMPTY=true`).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Company
from app.db.session import Base, SessionLocal, ensure_default_organization, engine, init_db
from app.ingestion.synthetic import generate_synthetic_scenario
from app.projects.service import get_or_create_project_for_company

logger = logging.getLogger(__name__)

DEMO_SCENARIOS = [
    (
        "scenario_a",
        "AcmeAI — Tier-1 Customer Support Agent",
        "Baseline claim-verification target (claimed 92% autonomy, mixed reality)",
    ),
    (
        "scenario_b",
        "AcmeAI — Verified Reference Agent",
        "Verified autonomy & measured unit economics benchmark",
    ),
    (
        "scenario_c",
        "AcmeAI — Contradicted High-Risk Agent",
        "Contradicted autonomy claim with high intervention & cost overrun",
    ),
]


def _seed_demo_scenarios(db: Session, sample_size: int = 80) -> List[Dict[str, Any]]:
    """Seeds the 3 clean AcmeAI benchmark scenarios into the given session."""
    ensure_default_organization(db)
    db.commit()

    seeded: List[Dict[str, Any]] = []
    for idx, (sc_key, proj_name, desc) in enumerate(DEMO_SCENARIOS):
        res = generate_synthetic_scenario(
            db,
            scenario_name=sc_key,
            sample_size=sample_size,
            seed=42 + idx,
        )
        comp_id = str(res["company_id"])
        company_obj = db.query(Company).filter(Company.id == comp_id).first()
        proj = get_or_create_project_for_company(db, company_obj) if company_obj else None
        if proj:
            proj.name = proj_name
            proj.description = desc
            if company_obj:
                company_obj.name = proj_name
            db.commit()
            db.refresh(proj)
        seeded.append(
            {
                "scenario": sc_key,
                "project_id": proj.id if proj else None,
                "company_id": comp_id,
                "name": proj_name,
            }
        )
    return seeded


def seed_demo_if_empty(db: Optional[Session] = None, sample_size: int = 80) -> Dict[str, Any]:
    """
    Idempotently seeds the 3 AcmeAI benchmark projects ONLY when the `companies` table
    is completely empty. Safe across container restarts and horizontal scale-up.
    """
    from app.db import models  # noqa: F401

    owns_session = db is None
    session = db or SessionLocal()
    try:
        ensure_default_organization(session)
        session.commit()

        existing_count = session.query(Company).count()
        if existing_count > 0:
            return {
                "status": "SKIPPED_NON_EMPTY",
                "existing_companies": existing_count,
                "seeded_count": 0,
                "projects": [],
            }

        seeded = _seed_demo_scenarios(session, sample_size=sample_size)
        return {
            "status": "SEEDED_ON_EMPTY",
            "existing_companies": 0,
            "seeded_count": len(seeded),
            "projects": seeded,
        }
    except IntegrityError as exc:
        session.rollback()
        if session.query(Company).count() > 0:
            logger.info("Concurrent seed skipped cleanly: %s", exc)
            return {
                "status": "SKIPPED_CONCURRENT",
                "seeded_count": 0,
                "projects": [],
            }
        logger.error("Demo seeding failed with IntegrityError on empty database: %s", exc)
        raise
    finally:
        if owns_session:
            session.close()


def reset_and_seed_dev_db(seed_demo: bool = True, sample_size: int = 80) -> Dict[str, Any]:
    """
    Drops all tables and recreates a crisp schema in the configured DATABASE_URL,
    then optionally seeds 3 deduplicated AcmeAI benchmark projects.
    """
    from app.db import models  # noqa: F401

    Base.metadata.drop_all(bind=engine)
    init_db()

    seeded: List[Dict[str, Any]] = []
    if seed_demo:
        db: Session = SessionLocal()
        try:
            seeded = _seed_demo_scenarios(db, sample_size=sample_size)
        finally:
            db.close()

    return {
        "status": "RESET_COMPLETE",
        "seed_demo": seed_demo,
        "seeded_count": len(seeded),
        "projects": seeded,
    }
