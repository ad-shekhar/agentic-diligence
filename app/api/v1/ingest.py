"""Telemetry Ingestion, Task Segmentation, and Metrics Computation routes."""

import json
import uuid
from typing import Any, Dict

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.analysis.metrics_engine import compute_diligence_metrics
from app.analysis.task_segmentation import segment_trace
from app.api.v1.shared import resolve_scoped_company_id, resolve_scoped_project
from app.config import settings
from app.db.models import Claim, Company, Tenant
from app.db.session import get_db
from app.ingestion.normalizer import normalize_span_payload
from app.ingestion.otel import process_otlp_payload
from app.ingestion.rate_limit import check_ingest_rate_limit
from app.ingestion.redaction import compute_raw_payload_sha256, sanitize_for_logging
from app.ingestion.service import (
    MAX_FILE_SIZE_BYTES,
    get_ingestion_job_status,
    ingest_project_telemetry,
    list_project_ingestion_jobs,
)
from app.ingestion.worker import default_ingestion_queue, should_process_async
from app.reporting.builder import build_due_diligence_report
from app.security.audit import record_audit_log
from app.security.auth import (
    AuthenticatedContext,
    Role,
    ensure_organization,
    require_roles,
)

router = APIRouter(tags=["ingest"])


@router.post("/ingestion/otel")
def ingest_otel_trace(
    company_id: str,
    payload: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST_KEY)),
    db: Session = Depends(get_db),
):
    """Ingests OpenTelemetry trace payload adhering to GenAI semantic conventions."""
    check_ingest_rate_limit(ctx)
    scoped_company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        trace = process_otlp_payload(db, scoped_company_id, payload, org_id=ctx.org_id)
        red_summary = getattr(
            trace,
            "_redaction_summary",
            {"redacted_field_count": 0, "redaction_categories": []},
        )
        record_audit_log(
            db,
            ctx,
            action="INGEST_TELEMETRY",
            resource_type="trace",
            resource_id=trace.id,
            payload_sha256=trace.provenance_hash,
            details={
                "company_id": scoped_company_id,
                "spans_count": len(trace.spans),
                "redacted_field_count": red_summary.get("redacted_field_count", 0),
            },
        )
        return {
            "status": "success",
            "trace_id": trace.id,
            "spans_count": len(trace.spans),
            "total_cost_usd": trace.total_cost,
            "provenance_hash": trace.provenance_hash,
            "raw_payload_sha256": trace.provenance_hash,
            "redaction_summary": red_summary,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=sanitize_for_logging(str(e)))


@router.post("/projects/{project_id}/ingest")
async def ingest_project_telemetry_route(
    project_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST_KEY)),
    db: Session = Depends(get_db),
):
    """
    Ingests telemetry traces from an uploaded file (.json, .jsonl) or direct JSON body.
    Applies pre-redaction SHA-256 anchoring, PII/secret redaction, rate limiting, and
    returns 202 Accepted queued jobs when exceeding async thresholds.
    """
    check_ingest_rate_limit(ctx)
    project = resolve_scoped_project(db, project_id, ctx)
    try:
        content_type = request.headers.get("content-type", "").lower()
        if "multipart/form-data" in content_type:
            form = await request.form()
            file_field = form.get("file")
            if not file_field:
                raise HTTPException(
                    status_code=400, detail="Missing 'file' field in multipart form upload."
                )
            raw_bytes = await file_field.read()
            filename = getattr(file_field, "filename", "telemetry.json") or "telemetry.json"
        else:
            raw_bytes = await request.body()
            filename = "direct_payload.json"

        if not raw_bytes:
            raise HTTPException(
                status_code=400, detail="Must provide either an uploaded file or JSON payload."
            )

        max_bytes = min(MAX_FILE_SIZE_BYTES, settings.MAX_UPLOAD_BYTES)
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=400,
                detail=f"Payload exceeds maximum allowable size of {max_bytes} bytes.",
            )

        if should_process_async(raw_bytes, filename=filename):
            queued = default_ingestion_queue.enqueue_ingestion(
                background_tasks=background_tasks,
                engine=db.get_bind(),
                db=db,
                raw_bytes=raw_bytes,
                content_type="application/json",
                org_id=ctx.org_id,
                company_id=project.company_id,
                project_id=project.id,
                filename=filename,
                actor_ctx=ctx,
            )
            return JSONResponse(status_code=202, content=queued)

        res = ingest_project_telemetry(
            db=db,
            project_identifier=project.id,
            raw_bytes=raw_bytes,
            filename=filename,
            org_id=ctx.org_id,
        )
        record_audit_log(
            db,
            ctx,
            action="INGEST_TELEMETRY",
            resource_type="ingestion_job",
            resource_id=str(res.get("job_id") or project.id),
            payload_sha256=res.get("payload_hash"),
            details={
                "project_id": project.id,
                "status": res.get("status"),
                "redacted_field_count": (res.get("redaction_summary") or {}).get("redacted_field_count", 0),
            },
        )
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=sanitize_for_logging(str(e)))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=sanitize_for_logging(str(e)))


@router.get("/projects/{project_id}/ingestion-jobs")
def get_project_ingestion_jobs_route(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Retrieves ingestion job history for a project."""
    project = resolve_scoped_project(db, project_id, ctx)
    return list_project_ingestion_jobs(db, project.id, org_id=ctx.org_id)


@router.get("/ingestion/jobs/{job_id}")
def get_ingestion_job_status_route(
    job_id: str,
    ctx: AuthenticatedContext = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER, Role.INGEST_KEY)
    ),
    db: Session = Depends(get_db),
):
    """Returns org-scoped async ingestion job status, counts, SHA-256 anchor, and redaction summary."""
    try:
        job = get_ingestion_job_status(db, job_id, org_id=ctx.org_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not job:
        raise HTTPException(status_code=404, detail=f"Ingestion job '{job_id}' not found.")
    return job


@router.post("/telemetry/upload")
def upload_telemetry(
    payload_wrapper: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST_KEY)),
    db: Session = Depends(get_db),
):
    """
    Uploads custom telemetry traces (OTel or Native format), applies rate limiting & redaction,
    instantiates a company audit, runs analysis engines, and returns the standardized package.
    """
    check_ingest_rate_limit(ctx)
    try:
        ensure_organization(db, ctx.org_id)
        company_name = payload_wrapper.get("company_name", "Uploaded AI Target")
        data = payload_wrapper.get("payload", {})
        payload_sha256 = compute_raw_payload_sha256(
            json.dumps(payload_wrapper, sort_keys=True, default=str).encode("utf-8")
        )

        tenant = Tenant(name=f"Tenant for {company_name}")
        db.add(tenant)
        db.flush()

        company = Company(
            org_id=ctx.org_id,
            tenant_id=tenant.id,
            name=company_name,
            domain="custom-target.internal",
        )
        db.add(company)
        db.flush()

        claim1 = Claim(
            org_id=ctx.org_id,
            company_id=company.id,
            category="autonomy",
            claim_text="90.0% Autonomous Agent Operations",
            source="Due Diligence Questionnaire",
            target_value="90.0%",
        )
        claim2 = Claim(
            org_id=ctx.org_id,
            company_id=company.id,
            category="economics",
            claim_text="Telemetry-attributable cost under $0.0020 per task",
            source="Pitch Deck",
            target_value="$0.0020",
        )
        claim3 = Claim(
            org_id=ctx.org_id,
            company_id=company.id,
            category="dependency",
            claim_text="Resilient multi-model orchestration with low vendor lock-in",
            source="Architecture Whitepaper",
            target_value="Multi-Cloud",
        )
        db.add_all([claim1, claim2, claim3])
        db.flush()

        traces_to_process = []
        if isinstance(data, list):
            traces_to_process = data
        elif isinstance(data, dict):
            if "traces" in data and isinstance(data["traces"], list):
                traces_to_process = data["traces"]
            elif "spans" in data:
                traces_to_process = [data]
            else:
                traces_to_process = [{"trace_id": str(uuid.uuid4()), "spans": data.get("spans", [])}]

        for t_data in traces_to_process:
            if not t_data.get("trace_id") and not t_data.get("traceId"):
                t_data["trace_id"] = str(uuid.uuid4())
            process_otlp_payload(db, company.id, t_data, org_id=ctx.org_id)

        record_audit_log(
            db,
            ctx,
            action="INGEST_TELEMETRY",
            resource_type="company",
            resource_id=company.id,
            payload_sha256=payload_sha256,
            details={"company_name": company_name, "traces_count": len(traces_to_process)},
            commit=False,
        )
        db.commit()

        return build_due_diligence_report(db, company.id)

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=400, detail=f"Failed to process custom telemetry: {sanitize_for_logging(str(e))}"
        )


@router.post("/traces/segment")
def segment_trace_endpoint(
    payload: Dict[str, Any] = Body(...),
    _ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
):
    """
    Segments a list of normalized spans from a single trace into discrete tasks,
    classifying each as AUTONOMOUS / HUMAN_EXPLICIT / HUMAN_INFERRED / UNKNOWN.
    """
    try:
        trace_id = payload.get("trace_id", "unspecified_trace")
        workflow_name = payload.get("workflow_name", "unknown_workflow")
        gap_ms = float(payload.get("gap_heuristic_ms", 30_000))
        raw_spans = payload.get("spans", [])

        normalized = [normalize_span_payload(s) for s in raw_spans]
        result = segment_trace(
            normalized, trace_id=trace_id, workflow_name=workflow_name, gap_heuristic_ms=gap_ms
        )
        return result.to_dict()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/traces/metrics")
def compute_metrics_endpoint(
    payload: Dict[str, Any] = Body(...),
    _ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
):
    """
    Computes all 8 epistemically-tagged diligence signals from a list of
    pre-segmented traces and their spans.
    """
    try:
        raw_spans = payload.get("spans", [])
        normalized_spans = [normalize_span_payload(s) for s in raw_spans]

        all_results = []
        spans_by_trace: Dict[str, list] = {}
        for s in normalized_spans:
            spans_by_trace.setdefault(s.trace_id, []).append(s)

        for tid, t_spans in spans_by_trace.items():
            all_results.append(segment_trace(t_spans, trace_id=tid))

        metrics = compute_diligence_metrics(all_results, normalized_spans)
        return metrics.to_dict()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
