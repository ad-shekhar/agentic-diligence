"""Company Catalog and Analytical Engine Endpoints (`/api/v1/companies/...`)."""

from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.analysis.cascade import analyze_failure_cascades
from app.analysis.defensibility import analyze_defensibility_and_moat
from app.analysis.dependency import analyze_provider_dependencies
from app.analysis.economics import analyze_unit_economics
from app.analysis.intervention import analyze_human_intervention
from app.analysis.metrics_engine import compute_diligence_metrics
from app.analysis.stress_test import simulate_stress_test_economics
from app.analysis.task_segmentation import segment_trace
from app.analysis.tool_risk import analyze_tool_execution_risk
from app.api.v1.shared import resolve_scoped_company_id
from app.db.models import Company, Trace
from app.db.session import get_db
from app.epistemic.tags import TrustLevel
from app.ingestion.schema import NormalizedSpan as SchemaSpan
from app.security.auth import AuthenticatedContext, Role, require_roles

router = APIRouter(tags=["companies"])


@router.get("/companies")
def list_companies(
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns list of all target companies / diligence evaluations in the caller's organization."""
    trace_counts = dict(
        db.query(Trace.company_id, func.count(Trace.id))
        .filter(Trace.org_id == ctx.org_id)
        .group_by(Trace.company_id)
        .all()
    )
    companies = (
        db.query(Company)
        .filter(Company.org_id == ctx.org_id)
        .order_by(Company.created_at.desc())
        .all()
    )
    results = []
    for c in companies:
        cnt = trace_counts.get(c.id, 0)
        results.append(
            {
                "id": c.id,
                "org_id": c.org_id,
                "name": c.name,
                "domain": c.domain,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "trace_count": cnt,
                "status": "COMPLETED" if cnt > 0 else "READY",
            }
        )
    return results


@router.get("/companies/{company_id}/autonomy")
def get_company_autonomy(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns deterministic Human Intervention Rate and autonomy breakdown."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    return analyze_human_intervention(db, company_id)


@router.get("/companies/{company_id}/economics")
def get_company_economics(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns unit economics, cost per task, and latency percentiles."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    return analyze_unit_economics(db, company_id)


@router.get("/companies/{company_id}/dependencies")
def get_company_dependencies(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns provider concentration and Herfindahl-Hirschman Index (HHI)."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    return analyze_provider_dependencies(db, company_id)


@router.get("/companies/{company_id}/cascades")
def get_company_cascades(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns failure cascade and retry cost amplification metrics."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    return analyze_failure_cascades(db, company_id)


@router.get("/companies/{company_id}/tool-risk")
def get_company_tool_risk(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns tool privilege and sandbox execution risk assessment."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    return analyze_tool_execution_risk(db, company_id)


@router.get("/companies/{company_id}/defensibility")
def get_company_defensibility(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns defensibility score, proprietary scaffolding, and moat analysis."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        return analyze_defensibility_and_moat(db, company_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/companies/{company_id}/stress-test")
def run_company_stress_test(
    company_id: str,
    payload: Dict[str, Any] = Body(default={}),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """
    Runs sensitivity and operational stress testing against token inflation,
    provider price shocks, volume scaling, and fully-loaded human labor economics.
    """
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        vol = float(payload.get("volume_multiplier", 1.0))
        shock = float(payload.get("provider_price_shock_pct", 0.0))
        wage = float(payload.get("human_hourly_wage_usd", 28.0))
        price = float(payload.get("target_customer_price_per_task_usd", 0.05))
        tasks = int(payload.get("baseline_monthly_tasks", 50000))
        return simulate_stress_test_economics(
            db,
            company_id,
            volume_multiplier=vol,
            provider_price_shock_pct=shock,
            human_hourly_wage_usd=wage,
            target_customer_price_per_task_usd=price,
            baseline_monthly_tasks=tasks,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/metrics")
def get_company_metrics(
    company_id: str,
    gap_heuristic_ms: float = 30_000,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """
    Computes Phase 3 task-segmented diligence metrics for a company
    whose traces are already stored in the database.

    Returns all 8 epistemically-tagged diligence signals.
    """
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        traces = db.query(Trace).filter(Trace.company_id == company_id).all()
        if not traces:
            raise HTTPException(status_code=404, detail=f"No traces found for company {company_id}")

        all_seg_results = []
        all_norm_spans = []

        for trace in traces:
            norm_spans = []
            for sp in trace.spans:
                ns = SchemaSpan(
                    span_id=sp.id,
                    trace_id=trace.id,
                    name=sp.name,
                    span_kind=sp.span_kind,
                    start_time=sp.start_time,
                    end_time=sp.end_time,
                    duration_ms=sp.duration_ms,
                    status_code="ERROR" if sp.is_error else "OK",
                    provider_name=sp.gen_ai_system,
                    requested_model=sp.gen_ai_model,
                    input_tokens=sp.gen_ai_prompt_tokens,
                    output_tokens=sp.gen_ai_completion_tokens,
                    has_token_data=(sp.gen_ai_prompt_tokens or 0)
                    + (sp.gen_ai_completion_tokens or 0)
                    > 0,
                    tool_name=sp.tool_name,
                    is_human_intervention=sp.is_human_intervention,
                    human_action_type=sp.human_action_type,
                    intervention_detection_method=(
                        sp.detection_method.value if sp.detection_method else None
                    ),
                    cost_usd=sp.cost or 0.0,
                    cost_status=sp.cost_status.value if sp.cost_status else "MEASURED",
                    trust_level=TrustLevel.T1,
                )
                norm_spans.append(ns)
                all_norm_spans.append(ns)

            seg = segment_trace(
                norm_spans,
                trace_id=trace.id,
                workflow_name=trace.name,
                gap_heuristic_ms=gap_heuristic_ms,
            )
            all_seg_results.append(seg)

        metrics = compute_diligence_metrics(all_seg_results, all_norm_spans)
        return {
            "company_id": company_id,
            "traces_analyzed": len(traces),
            "gap_heuristic_ms": gap_heuristic_ms,
            **metrics.to_dict(),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
