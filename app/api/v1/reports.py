"""Reports, Executive IC Memos, Diligence Bundles, Cryptographic Verification & Sample Deliverables."""

import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from sqlalchemy.orm import Session

from app.analysis.memo import generate_investment_committee_memo
from app.api.v1.shared import (
    ensure_acmeai_sample_company_id,
    resolve_company_id,
    validate_safe_path,
)
from app.db.models import Assessment, Company, Report
from app.db.session import get_db
from app.projects.service import get_project_by_id_or_company
from app.reporting.builder import build_due_diligence_report
from app.reporting.bundle import verify_diligence_bundle
from app.reporting.manifest import verify_bundle_integrity
from app.reporting.service import (
    assemble_canonical_diligence_report_package,
    compile_diligence_bundle_on_disk,
    generate_project_report,
    get_report_download_artifact,
    list_project_reports,
)

router = APIRouter(tags=["reports"])


@router.post("/projects/{project_id}/reports")
def generate_project_report_route(
    project_id: str,
    assessment_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Generates and persists an immutable due diligence report snapshot with deliverables."""
    try:
        return generate_project_report(db, project_id, assessment_id=assessment_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/assessments/{assessment_id}/report")
def generate_assessment_report_route(assessment_id: str, db: Session = Depends(get_db)):
    """Generates a persisted diligence report snapshot linked directly to a completed assessment."""
    ass = db.query(Assessment).filter(Assessment.id == assessment_id).first()
    if not ass:
        raise HTTPException(status_code=404, detail=f"Assessment '{assessment_id}' not found.")
    try:
        return generate_project_report(db, ass.project_id, assessment_id=assessment_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/projects/{project_id}/reports")
def list_project_reports_route(project_id: str, db: Session = Depends(get_db)):
    """Lists all historical report snapshots for a project."""
    return list_project_reports(db, project_id)


@router.get("/reports/{report_id}/download")
def download_report_artifact_route(
    report_id: str,
    format: str = Query("pdf", pattern="^(pdf|json|bundle|manifest)$"),
    db: Session = Depends(get_db),
):
    """Downloads or exports report deliverables (pdf, json, bundle, manifest)."""
    try:
        artifact = get_report_download_artifact(db, report_id, format=format)
        if artifact["type"] == "file":
            return FileResponse(
                artifact["path"],
                media_type=artifact["media_type"],
                filename=artifact["filename"],
            )
        if artifact["type"] == "json":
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
def get_diligence_package(company_id: str, db: Session = Depends(get_db)):
    """Returns standardized diligence package for a company or project."""
    try:
        proj = get_project_by_id_or_company(db, company_id)
        target_comp_id = proj.company_id if proj else company_id

        report = (
            db.query(Report)
            .filter(Report.company_id == target_comp_id)
            .order_by(Report.created_at.desc())
            .first()
        )
        if report and report.summary_json:
            pkg_data = dict(report.summary_json)
        else:
            pkg_data = build_due_diligence_report(db, target_comp_id)

        if isinstance(pkg_data, dict):
            pkg_data["project_id"] = proj.id if proj else None
        return pkg_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/manifest")
def get_chain_of_custody_manifest(company_id: str, db: Session = Depends(get_db)):
    """Returns the cryptographic chain-of-custody manifest."""
    try:
        company_id = resolve_company_id(db, company_id)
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
def get_diligence_pdf(company_id: str, db: Session = Depends(get_db)):
    """Downloads or previews the compiled PDF due diligence report."""
    company_id = resolve_company_id(db, company_id)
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
            filename=os.path.basename(str(report.pdf_path)),
        )
    package = build_due_diligence_report(db, company_id)
    pdf_path = package.get("pdf_path")
    if pdf_path and os.path.exists(pdf_path):
        return FileResponse(
            pdf_path, media_type="application/pdf", filename=os.path.basename(pdf_path)
        )
    raise HTTPException(status_code=404, detail="PDF report not found")


@router.get("/companies/{company_id}/memo")
def get_company_memo(company_id: str, db: Session = Depends(get_db)):
    """Returns Investment Committee Executive Diligence Memo, Red Flags, and Deal Verdict."""
    try:
        company_id = resolve_company_id(db, company_id)
        return generate_investment_committee_memo(db, company_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/companies/{company_id}/bundle")
def download_diligence_bundle(company_id: str, db: Session = Depends(get_db)):
    """Downloads the complete cryptographically verifiable .zip diligence bundle."""
    company_id = resolve_company_id(db, company_id)
    package = build_due_diligence_report(db, company_id)
    pkg_files = package.get("package_files", {})
    bundle_path = pkg_files.get("diligence_bundle_zip")

    if bundle_path and os.path.exists(bundle_path):
        return FileResponse(
            bundle_path,
            media_type="application/zip",
            filename=os.path.basename(bundle_path),
        )
    raise HTTPException(status_code=404, detail="Diligence package bundle not found.")


@router.post("/packages/verify")
def verify_diligence_package_endpoint(payload: Dict[str, Any] = Body(...)):
    """
    Verifies the integrity, authenticity, and SHA-256 chain-of-custody seal
    of a diligence bundle .zip given its file path.
    """
    bundle_path = payload.get("bundle_path")
    if not bundle_path:
        raise HTTPException(status_code=400, detail="Missing required 'bundle_path' parameter.")
    safe_path = validate_safe_path(bundle_path, param_name="bundle_path")
    return verify_diligence_bundle(safe_path)


@router.get("/companies/{company_id}/claim-matrix")
def get_company_claim_matrix(company_id: str, db: Session = Depends(get_db)):
    """
    Returns the formal Phase 4 Claim Verification Matrix adhering to docs/phase-4/data-contracts.md.
    """
    try:
        company_id = resolve_company_id(db, company_id)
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
    db: Session = Depends(get_db),
):
    """Returns the Phase 4 Canonical Diligence Report in JSON or Markdown format."""
    try:
        company_id = resolve_company_id(db, company_id)
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail=f"Company {company_id} not found")
        rep_json, rep_md, _ = assemble_canonical_diligence_report_package(
            db, company_id, is_synthetic=is_synthetic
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
    db: Session = Depends(get_db),
):
    """Compiles an evidence bundle and cryptographic manifest on disk."""
    try:
        company_id = resolve_company_id(db, company_id)
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail=f"Company {company_id} not found")
        raw_out_dir = payload.get("output_dir")
        if raw_out_dir:
            out_dir = validate_safe_path(raw_out_dir, param_name="output_dir")
        else:
            out_dir = os.path.join(".", "bundles", company_id)

        is_synth = payload.get("is_synthetic", False)
        return compile_diligence_bundle_on_disk(db, company_id, out_dir, is_synthetic=is_synth)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/bundles/verify")
def verify_evidence_bundle_endpoint(payload: Dict[str, Any] = Body(...)):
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

    sample_dir = os.path.join(".", "artifacts", "samples", "acmeai")
    package = build_due_diligence_report(db, company_id, output_dir=sample_dir)
    pdf_path = package.get("pdf_path")
    if pdf_path and os.path.exists(str(pdf_path)):
        return FileResponse(
            str(pdf_path),
            media_type="application/pdf",
            filename="acmeai_ic_memo_sample.pdf",
        )
    raise HTTPException(status_code=500, detail="Failed to compile AcmeAI sample IC Memo PDF.")
