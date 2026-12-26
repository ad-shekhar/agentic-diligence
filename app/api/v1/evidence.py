"""Unified Evidence Registry, Provenance, and Claim Verification routes."""

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.adapters.pipeline import default_pipeline
from app.adapters.registry import SourceType
from app.api.v1.shared import resolve_scoped_company_id, resolve_scoped_project
from app.db.session import get_db
from app.epistemic.claims import ClaimDimension, ClaimSchema, ComparisonOperator
from app.epistemic.tags import TrustLevel
from app.ingestion.service import list_project_evidence_records
from app.security.audit import record_audit_log
from app.security.auth import AuthenticatedContext, Role, get_authenticated_context, require_roles

router = APIRouter(tags=["evidence"])


@router.get("/projects/{project_id}/evidence")
def get_project_evidence_route(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns evidence records and cryptographic provenance digests for a project."""
    project = resolve_scoped_project(db, project_id, ctx)
    return list_project_evidence_records(db, project.id, org_id=ctx.org_id)


@router.post("/evidence/ingest")
def ingest_unified_evidence(
    payload: Dict[str, Any] = Body(...),
    source_type: Optional[str] = Query(
        None, description="Optional adapter hint: 'otlp', 'mcp', or 'browser'"
    ),
    company_id: Optional[str] = Query(None, description="Target company identifier"),
    content_type: str = Query("application/json"),
    auth_context: AuthenticatedContext = Depends(get_authenticated_context),
    db: Session = Depends(get_db),
):
    """
    Ingests telemetry evidence from OTLP, MCP, or Browser sources into the Unified Evidence Registry.
    Protected by service-to-service API key authentication, role check, and strict tenant authorization.
    """
    if auth_context.role not in {Role.ADMIN.value, Role.AUDITOR.value, Role.INGEST_KEY.value}:
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Role '{auth_context.role}' cannot ingest evidence.",
        )

    target_company = company_id or auth_context.company_id
    if not target_company:
        raise HTTPException(status_code=400, detail="Target company_id must be specified.")
    target_company = resolve_scoped_company_id(db, target_company, auth_context)

    if not auth_context.can_access_company(target_company, db):
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Authenticated credential is not authorized for company '{target_company}'.",
        )

    if not auth_context.has_scope("evidence:write"):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: API key does not possess 'evidence:write' permission.",
        )

    try:
        raw_bytes = json.dumps(payload).encode("utf-8")
        receipt = default_pipeline.ingest_evidence(
            raw_bytes=raw_bytes,
            source_type=source_type,
            company_id=target_company,
            content_type=content_type,
            db=db,
        )
        record_audit_log(
            db,
            auth_context,
            action="INGEST_TELEMETRY",
            resource_type="evidence_registry",
            resource_id=target_company,
            payload_sha256=getattr(receipt, "provenance_hash", None),
            details={"source_type": source_type or "auto"},
        )
        return receipt.to_dict()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/evidence/verify")
def verify_unified_claims(
    payload: Dict[str, Any] = Body(...),
    auth_context: AuthenticatedContext = Depends(get_authenticated_context),
    db: Session = Depends(get_db),
):
    """
    Executes claim verification over multi-source correlated telemetry in the unified registry.
    Protected by service-to-service API key authentication, role check, and strict tenant authorization.
    """
    if auth_context.role not in {Role.ADMIN.value, Role.AUDITOR.value}:
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Role '{auth_context.role}' cannot execute claim verification.",
        )

    target_company = payload.get("company_id") or auth_context.company_id
    if not target_company:
        raise HTTPException(status_code=400, detail="Target company_id must be specified.")
    target_company = resolve_scoped_company_id(db, target_company, auth_context)

    if not auth_context.can_access_company(target_company, db):
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Authenticated credential is not authorized for company '{target_company}'.",
        )

    if not auth_context.has_scope("evidence:read"):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: API key does not possess 'evidence:read' permission.",
        )

    try:
        raw_claims = payload.get("claims", [])
        min_sample_size = int(payload.get("min_sample_size", 15))

        claims: List[ClaimSchema] = []
        for rc in raw_claims:
            claims.append(
                ClaimSchema(
                    claim_id=rc.get("claim_id", f"claim-{len(claims) + 1}"),
                    dimension=ClaimDimension(rc.get("dimension", "autonomy")),
                    stated_claim_text=rc.get("stated_claim_text", ""),
                    target_operator=ComparisonOperator(rc.get("target_operator", ">=")),
                    target_value=float(rc.get("target_value", 0.0)),
                    unit=rc.get("unit", "%"),
                    evidence_trust_minimum=TrustLevel(rc.get("evidence_trust_minimum", "T1")),
                    source_document=rc.get("source_document", "Pitch Deck"),
                    tolerance_pct=float(rc.get("tolerance_pct", 5.0)),
                )
            )

        result = default_pipeline.verify_claims(
            claims=claims,
            company_id=target_company,
            min_sample_size=min_sample_size,
            db=db,
        )
        return result.to_dict()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/evidence/records")
def list_evidence_records(
    company_id: Optional[str] = Query(None),
    trace_id: Optional[str] = Query(None),
    source_type: Optional[str] = Query(None),
    include_duplicates: bool = Query(False),
    auth_context: AuthenticatedContext = Depends(get_authenticated_context),
    db: Session = Depends(get_db),
):
    """
    Lists registered evidence records matching filters.
    Protected by service-to-service API key authentication, role check, and strict tenant authorization.
    """
    if auth_context.role not in {Role.ADMIN.value, Role.AUDITOR.value, Role.VIEWER.value}:
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Role '{auth_context.role}' cannot read evidence records.",
        )

    target_company = company_id or auth_context.company_id
    if not target_company:
        raise HTTPException(status_code=400, detail="Target company_id must be specified.")
    target_company = resolve_scoped_company_id(db, target_company, auth_context)

    if not auth_context.can_access_company(target_company, db):
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Authenticated credential is not authorized for company '{target_company}'.",
        )

    if not auth_context.has_scope("evidence:read"):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: API key does not possess 'evidence:read' permission.",
        )

    try:
        st = SourceType(source_type) if source_type else None
        records = default_pipeline.registry.get_records(
            company_id=target_company,
            trace_id=trace_id,
            source_type=st,
            include_duplicates=include_duplicates,
            db=db,
        )
        return [r.to_dict() for r in records]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/evidence/provenance")
def get_provenance_envelopes(
    company_id: Optional[str] = Query(None),
    auth_context: AuthenticatedContext = Depends(get_authenticated_context),
    db: Session = Depends(get_db),
):
    """
    Returns cryptographic provenance envelopes registered for diligence scope.
    Protected by service-to-service API key authentication, role check, and strict tenant authorization.
    """
    if auth_context.role not in {Role.ADMIN.value, Role.AUDITOR.value, Role.VIEWER.value}:
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Role '{auth_context.role}' cannot inspect provenance envelopes.",
        )

    target_company = company_id or auth_context.company_id
    if not target_company:
        raise HTTPException(status_code=400, detail="Target company_id must be specified.")
    target_company = resolve_scoped_company_id(db, target_company, auth_context)

    if not auth_context.can_access_company(target_company, db):
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: Authenticated credential is not authorized for company '{target_company}'.",
        )

    if not auth_context.has_scope("evidence:read"):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: API key does not possess 'evidence:read' permission.",
        )

    try:
        envelopes = default_pipeline.registry.get_provenance_envelopes(
            company_id=target_company, db=db
        )
        return [e.to_dict() for e in envelopes]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
