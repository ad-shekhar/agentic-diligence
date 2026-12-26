"""
Append-Only Immutable Audit Log Service (Step 4).

Records actor, role, organization, action, resource, and SHA-256 digest for
report exports, evidence bundle seals, claim overrides, and ingestion events.
"""

from typing import Any, Dict, List, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import DEFAULT_ORG_ID, AuditLog
from app.db.session import ensure_default_organization
from app.security.auth import AuthenticatedContext


def record_audit_log(
    db: Session,
    ctx: Optional[AuthenticatedContext],
    *,
    action: str,
    resource_type: str,
    resource_id: str,
    payload_sha256: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    org_id: Optional[str] = None,
    commit: bool = True,
) -> AuditLog:
    """Appends an immutable AuditLog entry."""
    effective_org = org_id or (ctx.org_id if ctx else DEFAULT_ORG_ID)
    ensure_default_organization(db)

    entry = AuditLog(
        org_id=effective_org,
        actor_id=ctx.api_key_id if ctx else "system",
        role=ctx.role if ctx else "Admin",
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        payload_sha256=payload_sha256,
        details_json=details,
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    else:
        db.flush()
    return entry


def list_audit_logs(
    db: Session,
    org_id: str,
    action: Optional[str] = None,
    resource_type: Optional[str] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """Queries append-only audit logs scoped strictly to the caller's organization."""
    query = db.query(AuditLog).filter(AuditLog.org_id == org_id)
    if action:
        query = query.filter(AuditLog.action == action)
    if resource_type:
        query = query.filter(AuditLog.resource_type == resource_type)

    rows = query.order_by(desc(AuditLog.timestamp)).limit(limit).all()
    return [
        {
            "id": r.id,
            "org_id": r.org_id,
            "actor_id": r.actor_id,
            "role": r.role,
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "payload_sha256": r.payload_sha256,
            "details": r.details_json,
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
        }
        for r in rows
    ]
