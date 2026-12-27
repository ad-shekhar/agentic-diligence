"""
Authentication, Multi-Tenant Organization Isolation & RBAC (Phase 7.1 + Step 4).

Provides API key authentication, role-based access control (Admin, Auditor, Viewer, IngestKey),
organization + tenant isolation, and cryptographically hashed credential verification.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import enum
import hashlib
import logging
import re
import secrets
from typing import Callable, List, Optional, Tuple, Union

from fastapi import Depends, HTTPException, Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import DEFAULT_ORG_ID, Company, Organization, Tenant, TenantApiKey
from app.db.session import ensure_default_organization, get_db

logger = logging.getLogger(__name__)

API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
HTTP_BEARER = HTTPBearer(auto_error=False)


class Role(str, enum.Enum):
    ADMIN = "Admin"
    AUDITOR = "Auditor"
    VIEWER = "Viewer"
    INGEST_KEY = "IngestKey"


VALID_ROLES = {r.value for r in Role}

_STATELESS_DEMO_POST_PATHS = {
    "/api/v1/packages/verify",
    "/api/v1/bundles/verify",
    "/api/v1/traces/segment",
    "/api/v1/traces/metrics",
}
_STATELESS_DEMO_POST_RE = re.compile(r"^/api/v1/companies/[^/]+/stress-test$")


def is_stateless_demo_post(path: str) -> bool:
    """Returns True for stateless POST endpoints safe to execute in public demo read-only mode."""
    clean = path.rstrip("/") or "/"
    return clean in _STATELESS_DEMO_POST_PATHS or bool(_STATELESS_DEMO_POST_RE.match(clean))


def check_public_demo_write_access(request: Request, db: Session) -> Optional[JSONResponse]:
    """
    Enforces PUBLIC_DEMO_READONLY mode on state-mutating HTTP requests.
    Allows read-only verbs, stateless verification/stress-test POSTs, and authenticated
    Admin/Auditor credentials; rejects unauthenticated or Viewer/IngestKey writes with 403 JSON.
    """
    if not settings.PUBLIC_DEMO_READONLY:
        return None

    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None

    if request.method == "POST" and is_stateless_demo_post(request.url.path):
        return None

    raw_key = request.headers.get("x-api-key")
    if not raw_key:
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            raw_key = auth_header[7:].strip()

    if raw_key:
        try:
            ctx = _authenticate_raw_key(raw_key, db)
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail, "mode": "PUBLIC_DEMO_READONLY"},
                headers=dict(exc.headers or {}),
            )

        if ctx.role in {Role.ADMIN.value, Role.AUDITOR.value}:
            return None

        return JSONResponse(
            status_code=403,
            content={
                "detail": (
                    f"Forbidden: Role '{ctx.role}' cannot perform mutating operations "
                    "while PUBLIC_DEMO_READONLY=true."
                ),
                "mode": "PUBLIC_DEMO_READONLY",
            },
        )

    return JSONResponse(
        status_code=403,
        content={
            "detail": (
                "Public demo is running in read-only mode. State-mutating requests require "
                "an authenticated Admin or Auditor API key."
            ),
            "mode": "PUBLIC_DEMO_READONLY",
        },
    )


def hash_api_key(raw_key: str) -> str:
    """Computes SHA-256 digest of plaintext API key."""
    return hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()


def generate_raw_key() -> str:
    """Generates an unguessable high-entropy service API key."""
    return f"agd_live_{secrets.token_hex(24)}"


@dataclass(frozen=True)
class AuthenticatedContext:
    """Security context establishing authenticated caller identity, org boundary, and role."""

    tenant_id: str
    company_id: Optional[str]
    api_key_id: str
    key_prefix: str
    scopes: List[str]
    org_id: str = DEFAULT_ORG_ID
    role: str = Role.ADMIN.value
    is_authenticated: bool = True

    def has_scope(self, required_scope: str) -> bool:
        """Checks if key possesses the requested scope or explicit admin scope wildcard."""
        return required_scope in self.scopes or "admin" in self.scopes

    def has_role(self, *allowed_roles: Union[Role, str]) -> bool:
        """Returns True if caller role is in the permitted set."""
        allowed = {r.value if isinstance(r, Role) else str(r) for r in allowed_roles}
        return self.role in allowed

    def can_access_org(self, target_org_id: Optional[str]) -> bool:
        """Enforces strict Organization isolation boundary."""
        effective_target = target_org_id or DEFAULT_ORG_ID
        return self.org_id == effective_target

    def can_access_company(self, target_company_id: str, db: Session) -> bool:
        """
        Enforces organization and tenant/company isolation boundaries.
        Returns True only if the credential belongs to the company's org and tenant/company scope.
        """
        if not target_company_id:
            return False

        company = db.query(Company).filter(Company.id == target_company_id).first()
        if company is not None:
            if not self.can_access_org(company.org_id):
                return False
            if self.company_id is not None:
                return self.company_id == target_company_id
            return company.tenant_id == self.tenant_id

        if self.company_id is not None:
            return self.company_id == target_company_id

        return False


def _extract_raw_key(
    api_key_header: Optional[str],
    bearer_token: Optional[HTTPAuthorizationCredentials],
) -> Optional[str]:
    if api_key_header:
        return api_key_header.strip()
    if bearer_token and bearer_token.credentials:
        return bearer_token.credentials.strip()
    return None


def _authenticate_raw_key(raw_key: str, db: Session) -> AuthenticatedContext:
    key_hash = hash_api_key(raw_key)
    api_key_record = (
        db.query(TenantApiKey)
        .filter(TenantApiKey.key_hash == key_hash, TenantApiKey.is_active.is_(True))
        .first()
    )

    if not api_key_record:
        raise HTTPException(
            status_code=401,
            detail="Invalid or revoked API key.",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    now_utc = datetime.now(timezone.utc)
    if api_key_record.expires_at is not None:
        exp = api_key_record.expires_at
        if not exp.tzinfo:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < now_utc:
            raise HTTPException(
                status_code=401,
                detail="API key has expired.",
                headers={"WWW-Authenticate": "ApiKey"},
            )

    try:
        api_key_record.last_used_at = now_utc
        db.commit()
    except SQLAlchemyError as exc:
        logger.debug("Non-blocking last_used_at update skipped: %s", exc)
        db.rollback()

    raw_scopes = api_key_record.allowed_scopes or "evidence:read,evidence:write"
    scopes = [s.strip() for s in raw_scopes.split(",") if s.strip()]
    role_val = api_key_record.role or Role.ADMIN.value
    org_val = api_key_record.org_id or DEFAULT_ORG_ID

    return AuthenticatedContext(
        tenant_id=api_key_record.tenant_id,
        company_id=api_key_record.company_id,
        api_key_id=api_key_record.id,
        key_prefix=api_key_record.key_prefix,
        scopes=scopes,
        org_id=org_val,
        role=role_val,
        is_authenticated=True,
    )


def get_authenticated_context(
    request: Request,
    api_key_header: Optional[str] = Security(API_KEY_HEADER),
    bearer_token: Optional[HTTPAuthorizationCredentials] = Security(HTTP_BEARER),
    db: Session = Depends(get_db),
) -> AuthenticatedContext:
    """
    FastAPI dependency always requiring valid API key credentials.
    Raises 401 Unauthorized on missing, invalid, expired, or revoked keys.
    """
    raw_key = _extract_raw_key(api_key_header, bearer_token)
    if not raw_key:
        raise HTTPException(
            status_code=401,
            detail="Authentication credentials missing. Provide 'X-API-Key' or 'Authorization: Bearer <key>' header.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    return _authenticate_raw_key(raw_key, db)


def get_workspace_context(
    request: Request,
    api_key_header: Optional[str] = Security(API_KEY_HEADER),
    bearer_token: Optional[HTTPAuthorizationCredentials] = Security(HTTP_BEARER),
    db: Session = Depends(get_db),
) -> AuthenticatedContext:
    """
    Workspace RBAC context resolver:
    - Always authenticates & enforces role/org_id when credentials are provided.
    - When no credentials are provided and AUTH_REQUIRED=true, raises 401 Unauthorized.
    - When no credentials are provided and AUTH_REQUIRED=false (local dev), uses local default org Admin context.
    """
    raw_key = _extract_raw_key(api_key_header, bearer_token)
    if raw_key:
        return _authenticate_raw_key(raw_key, db)

    if settings.AUTH_REQUIRED:
        raise HTTPException(
            status_code=401,
            detail="Authentication credentials required. Provide 'X-API-Key' or 'Authorization: Bearer <key>' header.",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    return AuthenticatedContext(
        tenant_id="local-dev-tenant",
        company_id=None,
        api_key_id="local-workspace",
        key_prefix="local",
        scopes=["admin", "evidence:read", "evidence:write"],
        org_id=DEFAULT_ORG_ID,
        role=Role.ADMIN.value,
        is_authenticated=False,
    )


def require_roles(*allowed_roles: Union[Role, str]) -> Callable[..., AuthenticatedContext]:
    """FastAPI dependency enforcing RBAC role membership."""
    allowed_set = {r.value if isinstance(r, Role) else str(r) for r in allowed_roles}

    def _role_guard(ctx: AuthenticatedContext = Depends(get_workspace_context)) -> AuthenticatedContext:
        if ctx.role not in allowed_set:
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: Role '{ctx.role}' is not authorized for this endpoint.",
            )
        return ctx

    return _role_guard


def ensure_organization(
    db: Session,
    org_id: str,
    name: Optional[str] = None,
) -> Organization:
    """Retrieves an Organization row or creates it if provisioning a test/new org."""
    ensure_default_organization(db)
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        slug_base = (name or org_id).lower().replace(" ", "-")
        org = Organization(
            id=org_id,
            name=name or f"Organization {org_id}",
            slug=f"{slug_base[:80]}-{secrets.token_hex(3)}",
        )
        db.add(org)
        db.flush()
    return org


def generate_api_key(
    db: Session,
    tenant_id: str,
    company_id: Optional[str] = None,
    name: str = "Production API Key",
    scopes: str = "evidence:read,evidence:write",
    expires_at: Optional[datetime] = None,
    org_id: str = DEFAULT_ORG_ID,
    role: str = Role.ADMIN.value,
) -> Tuple[str, TenantApiKey]:
    """
    Creates a new TenantApiKey record scoped to an Organization and Role.
    Returns plaintext raw key (displayed once) and ORM record.
    """
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role '{role}'. Must be one of {sorted(VALID_ROLES)}.")

    ensure_organization(db, org_id)

    raw_key = generate_raw_key()
    key_hash = hash_api_key(raw_key)
    prefix = raw_key[:12]

    key_record = TenantApiKey(
        key_hash=key_hash,
        key_prefix=prefix,
        org_id=org_id,
        tenant_id=tenant_id,
        company_id=company_id,
        name=name,
        role=role,
        is_active=True,
        allowed_scopes=scopes,
        expires_at=expires_at,
    )
    db.add(key_record)
    db.commit()
    db.refresh(key_record)
    return raw_key, key_record


def create_test_api_key(
    db: Session,
    company_id: str,
    tenant_id: Optional[str] = None,
    scopes: str = "evidence:read,evidence:write",
    name: str = "Test API Key",
    org_id: str = DEFAULT_ORG_ID,
    role: str = Role.ADMIN.value,
) -> Tuple[str, TenantApiKey]:
    """
    Test helper ensuring Organization, Tenant, and Company exist before provisioning an API key.
    """
    ensure_organization(db, org_id)

    t_id = tenant_id or f"tenant-for-{company_id}"
    tenant = db.query(Tenant).filter(Tenant.id == t_id).first()
    if not tenant:
        tenant = Tenant(id=t_id, name=f"Tenant for {company_id}")
        db.add(tenant)
        db.flush()

    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        company = Company(
            id=company_id,
            org_id=org_id,
            tenant_id=tenant.id,
            name=f"Company {company_id}",
        )
        db.add(company)
        db.flush()
    else:
        changed = False
        if company.tenant_id != tenant.id:
            company.tenant_id = tenant.id
            changed = True
        if company.org_id != org_id:
            company.org_id = org_id
            changed = True
        if changed:
            db.flush()

    return generate_api_key(
        db=db,
        tenant_id=tenant.id,
        company_id=company_id,
        name=name,
        scopes=scopes,
        org_id=org_id,
        role=role,
    )
