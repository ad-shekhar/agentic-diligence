"""
Idempotent Dev / Demo Database Reset & Clean Benchmark Seeding Utility.

Wipes polluted test records from the active workspace database and seeds
clean, deduplicated demo evaluation projects.
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.db.models import Company
from app.db.session import Base, SessionLocal, ensure_default_organization, engine, init_db
from app.ingestion.synthetic import generate_synthetic_scenario
from app.projects.service import get_or_create_project_for_company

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
            ensure_default_organization(db)
            db.commit()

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
        finally:
            db.close()

    return {
        "status": "RESET_COMPLETE",
        "seed_demo": seed_demo,
        "seeded_count": len(seeded),
        "projects": seeded,
    }
