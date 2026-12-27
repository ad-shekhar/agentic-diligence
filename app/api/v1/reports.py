"""Reports, Executive IC Memos, Diligence Bundles, Cryptographic Verification & Sample Deliverables."""

import hashlib
import json
import os
from typing import Any, Dict, Optional, cast

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from sqlalchemy.orm import Session

from app.analysis.memo import generate_investment_committee_memo
from app.config import resolve_output_subdir
from app.api.v1.shared import (
    ensure_acmeai_sample_company_id,
    resolve_scoped_company_id,
    resolve_scoped_project,
    validate_safe_path,
)
from app.db.models import Assessment, Company, Report
from app.db.session import get_db
from app.projects.service import get_project_by_id_or_company
from app.reporting.builder import build_due_diligence_report
from app.reporting.bundle import create_diligence_bundle, verify_diligence_bundle
from app.reporting.manifest import verify_bundle_integrity
from app.reporting.service import (
    assemble_canonical_diligence_report_package,
    compile_diligence_bundle_on_disk,
    generate_project_report,
    get_report_download_artifact,
    list_project_reports,
)
from app.security.audit import record_audit_log
from app.security.auth import AuthenticatedContext, Role, require_roles

router = APIRouter(tags=["reports"])


def _sha256_file(path: str) -> Optional[str]:
    if not path or not os.path.exists(path):
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


@router.post("/projects/{project_id}/reports")
def generate_project_report_route(
    project_id: str,
    assessment_id: Optional[str] = Query(None),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Generates and persists an immutable due diligence report snapshot with deliverables."""
    project = resolve_scoped_project(db, project_id, ctx)
    try:
        res = generate_project_report(db, project.id, assessment_id=assessment_id)
        record_audit_log(
            db,
            ctx,
            action="REPORT_EXPORT",
            resource_type="report",
            resource_id=str(res.get("report_id") or project.id),
            details={"project_id": project.id, "assessment_id": assessment_id, "mode": "generate"},
        )
        return res
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/assessments/{assessment_id}/report")
def generate_assessment_report_route(
    assessment_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Generates a persisted diligence report snapshot linked directly to a completed assessment."""
    ass = db.query(Assessment).filter(Assessment.id == assessment_id).first()
    if not ass:
        raise HTTPException(status_code=404, detail=f"Assessment '{assessment_id}' not found.")
    if not ctx.can_access_org(ass.org_id):
        raise HTTPException(status_code=403, detail="Forbidden: Assessment belongs to another organization.")
    try:
        res = generate_project_report(db, ass.project_id, assessment_id=assessment_id)
        record_audit_log(
            db,
            ctx,
            action="REPORT_EXPORT",
            resource_type="report",
            resource_id=str(res.get("report_id") or ass.project_id),
            details={"project_id": ass.project_id, "assessment_id": assessment_id, "mode": "generate"},
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/projects/{project_id}/reports")
def list_project_reports_route(
    project_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Lists all historical report snapshots for a project."""
    project = resolve_scoped_project(db, project_id, ctx)
    return list_project_reports(db, project.id)


@router.get("/reports/{report_id}/download")
def download_report_artifact_route(
    report_id: str,
    format: str = Query("pdf", pattern="^(pdf|json|bundle|manifest)$"),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Downloads or exports report deliverables (pdf, json, bundle, manifest)."""
    report = db.query(Report).filter(Report.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail=f"Report '{report_id}' not found.")
    if not ctx.can_access_org(report.org_id):
        raise HTTPException(status_code=403, detail="Forbidden: Report belongs to another organization.")

    try:
        artifact = get_report_download_artifact(db, report_id, format=format)
        if artifact["type"] == "file":
            digest = _sha256_file(artifact["path"])
            record_audit_log(
                db,
                ctx,
                action="REPORT_EXPORT",
                resource_type="report",
                resource_id=report.id,
                payload_sha256=digest,
                details={"format": format, "filename": artifact["filename"]},
            )
            return FileResponse(
                artifact["path"],
                media_type=artifact["media_type"],
                filename=artifact["filename"],
            )
        if artifact["type"] == "json":
            digest = hashlib.sha256(
                json.dumps(artifact["data"], sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
            record_audit_log(
                db,
                ctx,
                action="REPORT_EXPORT",
                resource_type="report",
                resource_id=report.id,
                payload_sha256=digest,
                details={"format": format, "filename": artifact["filename"]},
            )
            return JSONResponse(
                content=artifact["data"],
                headers={"Content-Disposition": f'attachment; filename="{artifact["filename"]}"'},
            )
        raise HTTPException(status_code=500, detail="Unsupported report artifact type.")
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/package")
def get_diligence_package(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns standardized diligence package for a company or project."""
    target_comp_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        proj = get_project_by_id_or_company(db, company_id, org_id=ctx.org_id)

        report = (
            db.query(Report)
            .filter(Report.company_id == target_comp_id)
            .order_by(Report.created_at.desc())
            .first()
        )
        summary = cast(Optional[Dict[str, Any]], report.summary_json) if report else None
        if isinstance(summary, dict):
            pkg_data = dict(summary)
        else:
            pkg_data = build_due_diligence_report(db, target_comp_id)

        if isinstance(pkg_data, dict):
            pkg_data["project_id"] = proj.id if proj else None
        return pkg_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/manifest")
def get_chain_of_custody_manifest(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns the cryptographic chain-of-custody manifest."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        report = (
            db.query(Report)
            .filter(Report.company_id == company_id)
            .order_by(Report.created_at.desc())
            .first()
        )
        if report and report.summary_json and "audit_manifest" in report.summary_json:
            return report.summary_json["audit_manifest"]
        package = build_due_diligence_report(db, company_id)
        return package.get("audit_manifest", {})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/pdf")
def get_diligence_pdf(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Downloads or previews the compiled PDF due diligence report."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    report = (
        db.query(Report)
        .filter(Report.company_id == company_id)
        .order_by(Report.created_at.desc())
        .first()
    )
    if report and report.pdf_path and os.path.exists(str(report.pdf_path)):
        pdf_file = str(report.pdf_path)
        record_audit_log(
            db,
            ctx,
            action="REPORT_EXPORT",
            resource_type="report",
            resource_id=report.id,
            payload_sha256=_sha256_file(pdf_file),
            details={"format": "pdf", "company_id": company_id},
        )
        return FileResponse(
            pdf_file,
            media_type="application/pdf",
            filename=os.path.basename(pdf_file),
        )
    package = build_due_diligence_report(db, company_id)
    pdf_path = package.get("pdf_path")
    if pdf_path and os.path.exists(pdf_path):
        record_audit_log(
            db,
            ctx,
            action="REPORT_EXPORT",
            resource_type="report",
            resource_id=str(package.get("report_id") or company_id),
            payload_sha256=_sha256_file(pdf_path),
            details={"format": "pdf", "company_id": company_id},
        )
        return FileResponse(
            pdf_path, media_type="application/pdf", filename=os.path.basename(pdf_path)
        )
    raise HTTPException(status_code=404, detail="PDF report not found")


@router.get("/companies/{company_id}/memo")
def get_company_memo(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns Investment Committee Executive Diligence Memo, Red Flags, and Deal Verdict."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        return generate_investment_committee_memo(db, company_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/bundle")
def download_diligence_bundle(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Downloads the complete cryptographically verifiable .zip diligence bundle."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    package = build_due_diligence_report(db, company_id)
    pkg_files = package.get("package_files", {})
    bundle_path = pkg_files.get("diligence_bundle_zip")

    if bundle_path and os.path.exists(bundle_path):
        record_audit_log(
            db,
            ctx,
            action="REPORT_EXPORT",
            resource_type="bundle",
            resource_id=company_id,
            payload_sha256=_sha256_file(bundle_path),
            details={"format": "bundle", "filename": os.path.basename(bundle_path)},
        )
        return FileResponse(
            bundle_path,
            media_type="application/zip",
            filename=os.path.basename(bundle_path),
        )
    raise HTTPException(status_code=404, detail="Diligence package bundle not found.")


@router.post("/packages/verify")
def verify_diligence_package_endpoint(
    payload: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """
    Verifies the integrity, authenticity, Ed25519 signature, and SHA-256 chain-of-custody
    of a diligence bundle .zip given its file path.
    """
    bundle_path = payload.get("bundle_path")
    if not bundle_path:
        raise HTTPException(status_code=400, detail="Missing required 'bundle_path' parameter.")
    safe_path = validate_safe_path(bundle_path, param_name="bundle_path")
    pubkey_pem = payload.get("public_key_pem")
    if not pubkey_pem and payload.get("public_key_path"):
        pubkey_pem = validate_safe_path(str(payload["public_key_path"]), param_name="public_key_path")
    res = verify_diligence_bundle(safe_path, public_key=pubkey_pem)
    record_audit_log(
        db,
        ctx,
        action="BUNDLE_VERIFY",
        resource_type="bundle",
        resource_id=safe_path,
        payload_sha256=_sha256_file(safe_path),
    )
    return res


@router.post("/reports/bundle")
def build_and_sign_diligence_bundle_route(
    payload: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """
    Builds a complete due diligence package archive and seals/signs its manifest
    with Ed25519 (`sign=True` by default), recording BUNDLE_SIGN in AuditLog.
    """
    identifier = payload.get("project_id") or payload.get("company_id")
    if not identifier:
        raise HTTPException(status_code=400, detail="Either 'project_id' or 'company_id' is required.")
    company_id = resolve_scoped_company_id(db, str(identifier), ctx)
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        raise HTTPException(status_code=404, detail=f"Company '{company_id}' not found.")

    sign_bundle = bool(payload.get("sign", True))
    private_key_pem = payload.get("private_key_pem")
    raw_out_dir = payload.get("output_dir")
    out_dir = (
        validate_safe_path(str(raw_out_dir), param_name="output_dir")
        if raw_out_dir
        else resolve_output_subdir("bundles", company_id)
    )
    os.makedirs(out_dir, exist_ok=True)

    package = build_due_diligence_report(db, company_id, output_dir=out_dir)
    zip_path = os.path.join(out_dir, f"diligence_package_{company_id}.zip")
    abs_zip = create_diligence_bundle(
        package,
        output_zip_path=zip_path,
        sign=sign_bundle,
        private_key=private_key_pem,
    )
    sig_meta = (package.get("audit_manifest") or {}).get("signature") or {}
    bundle_sha = _sha256_file(abs_zip)

    record_audit_log(
        db,
        ctx,
        action="BUNDLE_SIGN" if sign_bundle else "BUNDLE_SEAL",
        resource_type="bundle",
        resource_id=company_id,
        payload_sha256=bundle_sha,
        details={
            "bundle_path": abs_zip,
            "signed": sign_bundle,
            "signature_alg": sig_meta.get("signature_alg"),
            "public_key_fingerprint": sig_meta.get("public_key_fingerprint"),
        },
    )

    return {
        "company_id": company_id,
        "bundle_path": abs_zip,
        "bundle_sha256": bundle_sha,
        "signed": bool(sig_meta),
        "signature": {
            "signature_alg": sig_meta.get("signature_alg"),
            "public_key_fingerprint": sig_meta.get("public_key_fingerprint"),
            "signed_at": sig_meta.get("signed_at"),
            "signature_b64": sig_meta.get("signature_b64"),
        }
        if sig_meta
        else None,
        "public_key_pem": sig_meta.get("public_key_pem"),
    }


@router.get("/companies/{company_id}/claim-matrix")
def get_company_claim_matrix(
    company_id: str,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """
    Returns the formal Phase 4 Claim Verification Matrix adhering to docs/phase-4/data-contracts.md.
    """
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail=f"Company {company_id} not found")
        _, _, matrix = assemble_canonical_diligence_report_package(db, company_id)
        return matrix.to_dict()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/diligence-report")
def get_company_diligence_report(
    company_id: str,
    format: str = Query("json", pattern="^(json|markdown)$"),
    is_synthetic: bool = Query(False),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """Returns the Phase 4 Canonical Diligence Report in JSON or Markdown format."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail=f"Company {company_id} not found")
        rep_json, rep_md, _ = assemble_canonical_diligence_report_package(
            db, company_id, is_synthetic=is_synthetic
        )
        content_bytes = (
            rep_md.encode("utf-8")
            if format == "markdown"
            else json.dumps(rep_json, sort_keys=True, default=str).encode("utf-8")
        )
        record_audit_log(
            db,
            ctx,
            action="REPORT_EXPORT",
            resource_type="diligence_report",
            resource_id=company_id,
            payload_sha256=hashlib.sha256(content_bytes).hexdigest(),
            details={"format": format, "is_synthetic": is_synthetic},
        )
        if format == "markdown":
            return PlainTextResponse(content=rep_md, media_type="text/markdown")
        return rep_json
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/companies/{company_id}/bundle")
def create_company_bundle(
    company_id: str,
    payload: Dict[str, Any] = Body(default={}),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
):
    """Compiles an evidence bundle and cryptographic manifest on disk."""
    company_id = resolve_scoped_company_id(db, company_id, ctx)
    try:
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail=f"Company {company_id} not found")
        raw_out_dir = payload.get("output_dir")
        if raw_out_dir:
            out_dir = validate_safe_path(raw_out_dir, param_name="output_dir")
        else:
            out_dir = resolve_output_subdir("bundles", company_id)

        is_synth = payload.get("is_synthetic", False)
        res = compile_diligence_bundle_on_disk(db, company_id, out_dir, is_synthetic=is_synth)
        manifest_sha = None
        manifest_path = res.get("manifest_path") if isinstance(res, dict) else None
        if manifest_path:
            manifest_sha = _sha256_file(str(manifest_path))
        if not manifest_sha and isinstance(res, dict):
            manifest_sha = hashlib.sha256(
                json.dumps(res, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
        record_audit_log(
            db,
            ctx,
            action="BUNDLE_SEAL",
            resource_type="bundle",
            resource_id=company_id,
            payload_sha256=manifest_sha,
            details={"output_dir": out_dir, "is_synthetic": is_synth},
        )
        return res
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/bundles/verify")
def verify_evidence_bundle_endpoint(
    payload: Dict[str, Any] = Body(...),
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
):
    """
    Verifies the cryptographic integrity and completeness of an evidence bundle directory.
    """
    try:
        bundle_dir = payload.get("bundle_dir")
        norm_dir = validate_safe_path(bundle_dir, param_name="bundle_dir")
        if not os.path.exists(norm_dir) or not os.path.isdir(norm_dir):
            raise HTTPException(
                status_code=400,
                detail=f"Bundle directory '{bundle_dir}' not found or is not a directory",
            )
        result = verify_bundle_integrity(norm_dir)
        record_audit_log(
            db,
            ctx,
            action="BUNDLE_VERIFY",
            resource_type="bundle_dir",
            resource_id=norm_dir,
        )
        return result.to_dict()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/samples/acmeai/ic-memo.pdf")
def download_acmeai_sample_ic_memo_pdf(db: Session = Depends(get_db)):
    """
    Public Live Audit Preview sample download: returns the real engine-compiled
    AcmeAI (Scenario A) Investment Committee / Technical Due Diligence PDF.
    """
    company_id = ensure_acmeai_sample_company_id(db)
    report = (
        db.query(Report)
        .filter(Report.company_id == company_id)
        .order_by(Report.created_at.desc())
        .first()
    )
    if report and report.pdf_path and os.path.exists(str(report.pdf_path)):
        return FileResponse(
            str(report.pdf_path),
            media_type="application/pdf",
            filename="acmeai_ic_memo_sample.pdf",
        )

    sample_dir = resolve_output_subdir("artifacts", "samples", "acmeai")
    package = build_due_diligence_report(db, company_id, output_dir=sample_dir)
    pdf_path = package.get("pdf_path")
    if pdf_path and os.path.exists(str(pdf_path)):
        return FileResponse(
            str(pdf_path),
            media_type="application/pdf",
            filename="acmeai_ic_memo_sample.pdf",
        )
    raise HTTPException(status_code=500, detail="Failed to compile AcmeAI sample IC Memo PDF.")
