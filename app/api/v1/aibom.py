"""AI Bill of Materials (Native & CycloneDX 1.5/1.6) endpoints."""

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

import app.aibom.generator as aibom_generator
from app.aibom.spdx import count_spdx_ai_components, export_spdx_aibom
from app.api.v1.shared import (
    ensure_acmeai_sample_company_id,
    resolve_scoped_company_id,
    resolve_scoped_project,
)
from app.db.session import get_db
from app.security.audit import record_audit_log
from app.security.auth import AuthenticatedContext, Role, require_roles

router = APIRouter(tags=["aibom"])


@router.get("/projects/{project_id}/aibom/spdx")
def get_project_spdx_aibom(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """
    Exports canonical SPDX 3.0.1 AI Profile JSON-LD derived from the exact same
    evidence graph as CycloneDX 1.6 ML-BOM (`@context`, `@graph`, `ai_AIPackage`, `Relationship`).
    """
    project = resolve_scoped_project(db, project_id, ctx)
    native_bom = aibom_generator.generate_native_aibom(db, project.company_id)
    spdx_doc = export_spdx_aibom(native_bom)
    spdx_sha = hashlib.sha256(
        json.dumps(spdx_doc, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    counts = count_spdx_ai_components(spdx_doc)

    record_audit_log(
        db,
        ctx,
        action="AIBOM_EXPORT",
        resource_type="project",
        resource_id=project.id,
        payload_sha256=spdx_sha,
        details={"format": "spdx_3_0_1", **counts},
    )
    return JSONResponse(
        content=spdx_doc,
        media_type="application/ld+json",
        headers={
            "X-SPDX-SpecVersion": "3.0.1",
            "X-SPDX-SHA256": spdx_sha,
            "Content-Disposition": f'attachment; filename="aibom_spdx_3_0_1_{project.id}.json"',
        },
    )


@router.get("/companies/{company_id}/aibom")
def get_company_aibom(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns native AIBOM for a company."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    return aibom_generator.generate_native_aibom(db, company_id)


@router.get("/companies/{company_id}/aibom/cyclonedx")
def get_cyclonedx_aibom(
    company_id: str,
    spec_version: str = Query("1.6", pattern="^(1.5|1.6)$"),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Exports CycloneDX 1.6 or 1.5-compatible AIBOM JSON with schema validation status."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        native_bom = aibom_generator.generate_native_aibom(db, company_id)
        cdx = aibom_generator.export_cyclonedx_aibom(native_bom, spec_version=spec_version)
        is_valid, errors = aibom_generator.validate_cyclonedx_schema(cdx, spec_version=spec_version)
        headers = {
            "X-CycloneDX-SpecVersion": spec_version,
            "X-CycloneDX-Valid": "true" if is_valid else "false",
        }
        if not is_valid:
            headers["X-CycloneDX-Validation-Error"] = "; ".join(errors)
            return JSONResponse(
                status_code=422,
                content={
                    "detail": f"CycloneDX schema validation failed: {'; '.join(errors)}",
                    "errors": errors,
                    "bom": cdx,
                },
                headers=headers,
            )
        return JSONResponse(content=cdx, headers=headers)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/samples/acmeai/cyclonedx-aibom.json")
def download_acmeai_sample_cyclonedx_json(db: Session = Depends(get_db)):
    """
    Public Live Audit Preview sample download: returns schema-validated
    CycloneDX 1.6 AI-BOM JSON generated from the AcmeAI Scenario A benchmark.
    """
    company_id = ensure_acmeai_sample_company_id(db)
    native_bom = aibom_generator.generate_native_aibom(db, company_id)
    cdx = aibom_generator.export_cyclonedx_aibom(native_bom, spec_version="1.6")
    is_valid, errors = aibom_generator.validate_cyclonedx_schema(cdx, spec_version="1.6")
    if not is_valid:
        raise HTTPException(
            status_code=500,
            detail=f"Sample CycloneDX 1.6 validation failed: {'; '.join(errors)}",
        )

    return JSONResponse(
        content=cdx,
        headers={
            "Content-Disposition": 'attachment; filename="acmeai_aibom_cyclonedx_1_6.json"',
            "X-CycloneDX-SpecVersion": "1.6",
            "X-CycloneDX-Valid": "true",
        },
    )
