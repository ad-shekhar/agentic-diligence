"""Phase 9 Project Lifecycle Management endpoints (`/api/v1/projects`)."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.v1.shared import resolve_scoped_project
from app.db.models import Claim, VerificationStatus
from app.db.session import get_db
from app.projects.service import (
    archive_project,
    create_project,
    get_project_activities,
    list_projects,
    log_project_activity,
    update_project,
)
from app.security.audit import list_audit_logs, record_audit_log
from app.security.auth import AuthenticatedContext, Role, require_roles

router = APIRouter(tags=["projects"])


@router.post("/projects", status_code=201)
def create_project_route(
    payload: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Creates a new diligence project for a target system."""
    try:
        name = payload.get("name")
        target_name = payload.get("target_name") or payload.get("target_system") or name
        if not name:
            raise HTTPException(status_code=400, detail="Project 'name' is required.")
        project = create_project(
            db=db,
            name=name,
            target_name=target_name,
            target_system=payload.get("target_system"),
            target_type=payload.get("target_type", "autonomous_agent"),
            framework=payload.get("framework"),
            description=payload.get("description"),
            assessment_scope=payload.get("assessment_scope"),
            evaluation_objective=payload.get("evaluation_objective"),
            tenant_id=payload.get("tenant_id") or ctx.tenant_id,
            org_id=ctx.org_id,
        )
        record_audit_log(
            db,
            ctx,
            action="PROJECT_CREATED",
            resource_type="project",
            resource_id=project.id,
            details={"name": project.name, "company_id": project.company_id},
        )
        return {
            "id": project.id,
            "org_id": project.org_id,
            "company_id": project.company_id,
            "name": project.name,
            "target_system": project.target_system,
            "status": project.status,
            "created_at": project.created_at.isoformat() if project.created_at else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/projects")
def list_projects_route(
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Lists all diligence projects in the caller's organization workspace."""
    return list_projects(db, status=status, search=search, org_id=ctx.org_id)


@router.get("/projects/{project_id}")
def get_project_route(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Retrieves single project details with target metadata and stats."""
    project = resolve_scoped_project(db, project_id, ctx)

    comp = project.company
    trace_count = len(comp.traces) if comp and comp.traces else 0
    return {
        "id": project.id,
        "org_id": project.org_id,
        "company_id": project.company_id,
        "name": project.name,
        "target_name": comp.name if comp else project.target_system,
        "target_system": project.target_system,
        "target_type": project.target_type,
        "framework": project.framework,
        "description": project.description,
        "assessment_scope": project.assessment_scope,
        "evaluation_objective": project.evaluation_objective,
        "status": project.status,
        "trace_count": trace_count,
        "created_at": project.created_at.isoformat() if project.created_at else None,
        "updated_at": project.updated_at.isoformat() if project.updated_at else None,
    }


@router.patch("/projects/{project_id}")
def update_project_route(
    project_id: str,
    payload: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Updates editable project metadata."""
    project = resolve_scoped_project(db, project_id, ctx)
    try:
        updated = update_project(db, project.id, payload)
        record_audit_log(
            db,
            ctx,
            action="PROJECT_UPDATED",
            resource_type="project",
            resource_id=updated.id,
            details={"fields": sorted(payload.keys())},
        )
        return {
            "id": updated.id,
            "org_id": updated.org_id,
            "name": updated.name,
            "target_system": updated.target_system,
            "status": updated.status,
            "updated_at": updated.updated_at.isoformat() if updated.updated_at else None,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/projects/{project_id}/archive")
def archive_project_route(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Soft-archives a diligence project."""
    project = resolve_scoped_project(db, project_id, ctx)
    try:
        archived = archive_project(db, project.id)
        record_audit_log(
            db,
            ctx,
            action="PROJECT_ARCHIVED",
            resource_type="project",
            resource_id=archived.id,
        )
        return {
            "id": archived.id,
            "status": archived.status,
            "message": "Project archived successfully",
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/projects/{project_id}/activity")
def get_project_activity_route(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Retrieves chronological activity timeline for a project."""
    project = resolve_scoped_project(db, project_id, ctx)
    return get_project_activities(db, project.id)


@router.patch("/projects/{project_id}/claims/{claim_id}/override")
def override_project_claim_route(
    project_id: str,
    claim_id: str,
    payload: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Records an auditor/admin manual verification override for a claim with immutable AuditLog."""
    project = resolve_scoped_project(db, project_id, ctx)
    claim = (
        db.query(Claim)
        .filter(Claim.id == claim_id, Claim.company_id == project.company_id)
        .first()
    )
    if not claim:
        raise HTTPException(status_code=404, detail=f"Claim '{claim_id}' not found in project.")
    if not ctx.can_access_org(claim.org_id):
        raise HTTPException(status_code=403, detail="Forbidden: Cross-organization claim override denied.")

    status_raw = payload.get("verification_status") or payload.get("status")
    reason = payload.get("verification_reason") or payload.get("reason")
    if not status_raw:
        raise HTTPException(status_code=400, detail="Missing 'verification_status' override value.")

    try:
        new_status = VerificationStatus(str(status_raw).upper())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Unsupported verification status '{status_raw}'.") from exc

    previous_status = claim.verification_status.value if claim.verification_status else None
    claim.verification_status = new_status
    if reason:
        claim.verification_reason = str(reason)

    log_project_activity(
        db,
        project.id,
        activity_type="CLAIM_OVERRIDE",
        description=f"Claim '{claim.id}' status overridden from {previous_status} to {new_status.value}.",
        metadata_json={"claim_id": claim.id, "previous_status": previous_status, "new_status": new_status.value},
    )
    record_audit_log(
        db,
        ctx,
        action="CLAIM_OVERRIDE",
        resource_type="claim",
        resource_id=claim.id,
        details={
            "project_id": project.id,
            "previous_status": previous_status,
            "new_status": new_status.value,
            "reason": reason,
        },
        commit=False,
    )
    db.commit()
    db.refresh(claim)
    return {
        "id": claim.id,
        "project_id": project.id,
        "company_id": claim.company_id,
        "verification_status": claim.verification_status.value,
        "verification_reason": claim.verification_reason,
    }


@router.get("/audit-logs")
def get_audit_logs_route(
    action: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Returns immutable organization-scoped governance audit logs for Admins and Auditors."""
    return list_audit_logs(
        db,
        org_id=ctx.org_id,
        action=action,
        resource_type=resource_type,
        limit=limit,
    )
