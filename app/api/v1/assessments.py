"""Assessment Orchestration, Findings, Benchmark Scenarios, and Comparison routes."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.analysis.comparison import compare_diligence_targets, get_or_build_report
from app.api.v1.shared import resolve_scoped_company_id, resolve_scoped_project
from app.assessment.orchestrator import (
    AssessmentOrchestrator,
    get_assessment_details,
    list_project_assessments,
    list_project_findings,
)
from app.config import settings
from app.db.models import Assessment, Company
from app.db.reset import DEMO_SCENARIOS
from app.db.session import get_db
from app.ingestion.synthetic import generate_synthetic_scenario
from app.reporting.builder import build_due_diligence_report
from app.security.audit import record_audit_log
from app.security.auth import AuthenticatedContext, Role, require_roles

router = APIRouter(tags=["assessments"])


class AssessmentRunRequest(BaseModel):
    selected_engines: Optional[List[str]] = None
    trigger_type: Optional[str] = "MANUAL"
    config: Optional[Dict[str, Any]] = None


@router.post("/projects/{project_id}/assessments")
def run_project_assessment_route(
    project_id: str,
    payload: Optional[AssessmentRunRequest] = Body(None),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """
    Executes a comprehensive diligence assessment run across analytical engines.
    Isolates engine failures, extracts structured findings, and records execution audit trail.
    """
    project = resolve_scoped_project(db, project_id, ctx)
    selected_engines = payload.selected_engines if payload else None
    trigger_type = payload.trigger_type if payload and payload.trigger_type else "MANUAL"
    config = payload.config if payload else None
    try:
        assessment = AssessmentOrchestrator.execute_assessment(
            db=db,
            project_identifier=project.id,
            selected_engines=selected_engines,
            trigger_type=trigger_type,
            config=config,
        )
        record_audit_log(
            db,
            ctx,
            action="ASSESSMENT_RUN",
            resource_type="assessment",
            resource_id=assessment.id,
            details={"project_id": project.id, "status": assessment.status},
        )
        return get_assessment_details(db, assessment.id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/projects/{project_id}/assessments")
def list_project_assessments_route(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Lists historical assessment execution runs for a project."""
    project = resolve_scoped_project(db, project_id, ctx)
    return list_project_assessments(db, project.id)


@router.get("/assessments/{assessment_id}")
def get_assessment_details_route(
    assessment_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Retrieves full details for a specific assessment run, including engine executions and findings."""
    ass = db.query(Assessment).filter(Assessment.id == assessment_id).first()
    if not ass:
        raise HTTPException(status_code=404, detail=f"Assessment '{assessment_id}' not found.")
    if not ctx.can_access_org(ass.org_id):
        raise HTTPException(status_code=403, detail="Forbidden: Assessment belongs to another organization.")
    details = get_assessment_details(db, assessment_id)
    if not details:
        raise HTTPException(status_code=404, detail=f"Assessment '{assessment_id}' not found.")
    return details


@router.get("/projects/{project_id}/findings")
def list_project_findings_route(
    project_id: str,
    severity: Optional[str] = Query(None),
    engine_key: Optional[str] = Query(None),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Lists findings across assessments for a project with optional severity and engine filters."""
    project = resolve_scoped_project(db, project_id, ctx)
    return list_project_findings(db, project.id, severity=severity, engine_key=engine_key)


_SCENARIO_NAME_MAP = {sc: name for sc, name, _ in DEMO_SCENARIOS}


def _find_existing_scenario_company(db: Session, scenario_name: str, org_id: str) -> Optional[Company]:
    sc = scenario_name.strip().lower()
    candidates = [f"AcmeAI Target ({sc.upper()})"]
    if sc in _SCENARIO_NAME_MAP:
        candidates.append(_SCENARIO_NAME_MAP[sc])
    return (
        db.query(Company)
        .filter(Company.org_id == org_id, Company.name.in_(candidates))
        .order_by(Company.created_at.desc())
        .first()
    )


@router.get("/scenarios/{scenario_name}/run")
def run_benchmark_scenario(
    scenario_name: str = "scenario_a",
    sample_size: int = 500,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns a pre-seeded benchmark scenario in read-only demo mode or runs it on demand."""
    sc = scenario_name.lower()
    existing = _find_existing_scenario_company(db, sc, ctx.org_id)
    if existing is not None and settings.PUBLIC_DEMO_READONLY:
        return get_or_build_report(db, existing.id)

    if settings.PUBLIC_DEMO_READONLY and not ctx.is_authenticated:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Benchmark '{scenario_name}' is not pre-seeded in public demo read-only mode. "
                "Select one of the pre-seeded AcmeAI targets or authenticate with an Admin/Auditor key."
            ),
        )

    if not ctx.has_role(Role.ADMIN, Role.AUDITOR):
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Role '{ctx.role}' cannot generate new synthetic scenarios.",
        )

    try:
        synth_res = generate_synthetic_scenario(
            db, scenario_name=sc, sample_size=sample_size, seed=42
        )
        company_id = synth_res["company_id"]
        return build_due_diligence_report(db, company_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/comparison")
def compare_companies_endpoint(
    company_a_id: Optional[str] = Query(None),
    company_b_id: Optional[str] = Query(None),
    target_a: Optional[str] = Query(None),
    target_b: Optional[str] = Query(None),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Generates side-by-side comparative technical diligence matrix between two targets or scenario presets."""
    try:
        id_a = company_a_id or target_a
        id_b = company_b_id or target_b
        if not id_a or not id_b:
            raise HTTPException(
                status_code=400,
                detail="Both targets are required for comparison (e.g. target_a and target_b or company_a_id and company_b_id).",
            )

        def _resolve_or_scenario(raw_id: str) -> str:
            scoped = resolve_scoped_company_id(db, raw_id, ctx)
            exists = db.query(Company.id).filter(Company.id == scoped).first()
            if exists:
                return scoped
            if raw_id.lower().startswith("scenario_"):
                seeded = _find_existing_scenario_company(db, raw_id, ctx.org_id)
                if seeded:
                    return seeded.id
                if settings.PUBLIC_DEMO_READONLY and not ctx.is_authenticated:
                    raise HTTPException(
                        status_code=403,
                        detail=f"Benchmark '{raw_id}' is not pre-seeded in public read-only mode; compare against a seeded workspace project instead.",
                    )
                synth = generate_synthetic_scenario(db, scenario_name=raw_id.lower(), sample_size=100, seed=42)
                return str(synth["company_id"])
            raise HTTPException(status_code=404, detail=f"Target '{raw_id}' not found.")

        resolved_a = _resolve_or_scenario(id_a)
        resolved_b = _resolve_or_scenario(id_b)
        return compare_diligence_targets(db, resolved_a, resolved_b)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/comparison/scenarios")
def compare_scenarios_endpoint(
    payload: Dict[str, Any] = Body(...),
    _ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """
    Runs two synthetic benchmark scenarios and compares them side-by-side.
    E.g. payload: {"scenario_a": "scenario_a", "scenario_b": "scenario_c", "sample_size": 300}
    """
    try:
        sc_a = payload.get("scenario_a", "scenario_a").lower()
        sc_b = payload.get("scenario_b", "scenario_c").lower()
        sample_size = payload.get("sample_size", 300)

        target_a_res = generate_synthetic_scenario(
            db, scenario_name=sc_a, sample_size=sample_size, seed=42
        )
        target_b_res = generate_synthetic_scenario(
            db, scenario_name=sc_b, sample_size=sample_size, seed=99
        )

        return compare_diligence_targets(
            db, target_a_res["company_id"], target_b_res["company_id"]
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
