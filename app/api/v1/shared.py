"""Shared helpers for versioned v1 API domain routers."""

import os
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Company, Project, Trace
from app.ingestion.synthetic import generate_synthetic_scenario
from app.projects.service import get_project_by_id_or_company
from app.security.auth import AuthenticatedContext


def resolve_company_id(db: Session, identifier: str) -> str:
    """Resolves a company ID given either a company UUID or a project UUID."""
    if not identifier:
        return identifier
    proj = get_project_by_id_or_company(db, identifier)
    return proj.company_id if proj else identifier


def resolve_scoped_project(db: Session, identifier: str, ctx: AuthenticatedContext) -> Project:
    """Resolves a Project scoped to the caller's organization, raising 403/404 as appropriate."""
    try:
        proj = get_project_by_id_or_company(db, identifier, org_id=ctx.org_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not proj:
        raise HTTPException(status_code=404, detail=f"Project '{identifier}' not found.")
    return proj


def resolve_scoped_company_id(db: Session, identifier: str, ctx: AuthenticatedContext) -> str:
    """
    Resolves a company ID from a company or project UUID while enforcing `ctx.org_id` isolation.
    Raises HTTP 403 if a matching Project or Company belongs to a different organization.
    """
    if not identifier:
        return identifier
    try:
        proj = get_project_by_id_or_company(db, identifier, org_id=ctx.org_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if proj:
        return proj.company_id

    company = db.query(Company).filter(Company.id == identifier).first()
    if company and not ctx.can_access_org(company.org_id):
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Company '{identifier}' belongs to another organization.",
        )
    return identifier


def validate_safe_path(raw_path: str, param_name: str = "path") -> str:
    """Normalizes a path and rejects directory traversal sequences ('..')."""
    if not raw_path or not isinstance(raw_path, str):
        raise HTTPException(status_code=400, detail=f"{param_name} must be a valid path string.")
    norm_path = os.path.normpath(raw_path)
    if ".." in norm_path.split(os.sep):
        raise HTTPException(status_code=400, detail=f"Path traversal forbidden in {param_name}")
    return norm_path


def ensure_acmeai_sample_company_id(db: Session) -> str:
    """Finds an existing AcmeAI Scenario A benchmark company with traces, or generates one on demand."""
    candidates = (
        db.query(Company)
        .filter(
            Company.name.in_(
                [
                    "AcmeAI Target (SCENARIO_A)",
                    "AcmeAI — Tier-1 Customer Support Agent",
                ]
            )
        )
        .order_by(Company.created_at.desc())
        .all()
    )
    for comp in candidates:
        if db.query(Trace.id).filter(Trace.company_id == comp.id).first() is not None:
            return comp.id

    synth = generate_synthetic_scenario(db, scenario_name="scenario_a", sample_size=100, seed=42)
    return str(synth["company_id"])
