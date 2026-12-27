"""
Phase 9: Telemetry and Evidence Ingestion Service.

Provides secure file ingestion, drag-and-drop batch processing,
duplicate payload detection, and persistent IngestionJob history.
"""

import json
import os
import re
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc

from app.config import settings
from app.db.models import IngestionJob, PayloadProvenance, utc_now
from app.ingestion.otlp_handler import process_otlp_http_bytes
from app.ingestion.redaction import compute_raw_payload_sha256, sanitize_for_logging
from app.projects.service import log_project_activity, get_project_by_id_or_company

MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB max batch upload


def sanitize_filename(filename: str) -> str:
    """Removes path traversal components and normalizes filename."""
    base = os.path.basename(filename or "telemetry.json")
    clean = re.sub(r"[^a-zA-Z0-9_.-]", "_", base)
    return clean[:128]


def ingest_project_telemetry(
    db: Session,
    project_identifier: str,
    raw_bytes: bytes,
    filename: Optional[str] = None,
    org_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Ingests telemetry payload file or bytes into a diligence project scope.
    Computes pre-parsing SHA-256 fingerprint, performs duplicate detection,
    normalizes spans against GenAI conventions, and logs IngestionJob record.
    """
    project = get_project_by_id_or_company(db, project_identifier, org_id=org_id)
    if not project:
        raise ValueError(f"Project '{project_identifier}' not found.")

    company_id = project.company_id
    clean_filename = sanitize_filename(filename or "telemetry_payload.json")
    file_size = len(raw_bytes)

    if file_size == 0:
        raise ValueError("Cannot ingest empty payload.")

    max_bytes = min(MAX_FILE_SIZE_BYTES, settings.MAX_UPLOAD_BYTES)
    if file_size > max_bytes:
        raise ValueError(f"Payload exceeds maximum allowable size of {max_bytes} bytes.")

    # 1. Pre-parsing & Pre-redaction SHA-256 Provenance Fingerprint
    payload_hash = compute_raw_payload_sha256(raw_bytes)

    # 2. Check for duplicate payload within company scope
    existing_prov = (
        db.query(PayloadProvenance)
        .filter(PayloadProvenance.payload_hash == payload_hash, PayloadProvenance.company_id == company_id)
        .first()
    )
    if existing_prov:
        job = IngestionJob(
            org_id=project.org_id,
            project_id=project.id,
            company_id=company_id,
            filename=clean_filename,
            file_size_bytes=file_size,
            format="otlp_json",
            payload_hash=payload_hash,
            status="DUPLICATE",
            traces_count=existing_prov.trace_count or 0,
            spans_count=existing_prov.span_count or 0,
            error_message="Payload previously ingested. Duplicate detection prevented re-insertion.",
        )
        db.add(job)
        db.commit()
        return {
            "job_id": job.id,
            "status": "DUPLICATE",
            "message": "Payload previously ingested. Duplicate spans preserved.",
            "payload_hash": payload_hash,
            "raw_payload_sha256": payload_hash,
            "traces_count": job.traces_count,
            "spans_count": job.spans_count,
            "redaction_summary": {"redacted_field_count": 0, "redaction_categories": []},
        }

    # 3. Parse JSON / JSONL
    try:
        decoded_str = raw_bytes.decode("utf-8")
        if clean_filename.endswith(".jsonl") or ("\n" in decoded_str and not decoded_str.strip().startswith("{") and not decoded_str.strip().startswith("[")):
            # Line-delimited JSON
            spans_list = []
            for line in decoded_str.splitlines():
                line = line.strip()
                if line:
                    spans_list.append(json.loads(line))
            payload_dict = {"spans": spans_list}
        else:
            payload_dict = json.loads(decoded_str)
            if isinstance(payload_dict, list):
                payload_dict = {"spans": payload_dict}
    except Exception as e:
        safe_err = sanitize_for_logging(str(e))
        job = IngestionJob(
            org_id=project.org_id,
            project_id=project.id,
            company_id=company_id,
            filename=clean_filename,
            file_size_bytes=file_size,
            format="unknown",
            payload_hash=payload_hash,
            status="FAILED",
            error_message=f"JSON deserialization failed: {safe_err}",
            completed_at=utc_now(),
        )
        db.add(job)
        db.commit()
        raise ValueError(f"Malformed JSON telemetry file: {safe_err}")

    # 4. Ingest spans into database (otlp_handler handles PII/secret redaction BEFORE storage)
    try:
        ingest_bytes = raw_bytes if (isinstance(payload_dict, dict) and not clean_filename.endswith(".jsonl")) else json.dumps(payload_dict).encode("utf-8")
        result = process_otlp_http_bytes(
            db=db,
            raw_bytes=ingest_bytes,
            content_type="application/json",
            company_id=company_id,
            org_id=project.org_id,
            raw_payload_hash_override=payload_hash,
        )

        red_summary = result.redaction_summary or {"redacted_field_count": 0, "redaction_categories": []}

        # Record IngestionJob
        job = IngestionJob(
            org_id=project.org_id,
            project_id=project.id,
            company_id=company_id,
            filename=clean_filename,
            file_size_bytes=file_size,
            format="otlp_json",
            payload_hash=payload_hash,
            status=result.status,
            traces_count=result.traces_count,
            spans_count=result.spans_count,
            redacted_field_count=int(red_summary.get("redacted_field_count", 0)),
            redaction_categories=list(red_summary.get("redaction_categories", [])),
            error_message="; ".join(result.errors) if result.errors else None,
            completed_at=utc_now(),
        )
        db.add(job)

        # Log Activity on project
        log_project_activity(
            db,
            project.id,
            activity_type="TELEMETRY_INGESTED",
            description=f"Ingested {result.spans_count} spans across {result.traces_count} traces from '{clean_filename}' (SHA-256: {payload_hash[:8]}...).",
            metadata_json={
                "payload_hash": payload_hash,
                "spans_count": result.spans_count,
                "traces_count": result.traces_count,
                "redacted_field_count": red_summary.get("redacted_field_count", 0),
            },
        )
        db.commit()

        return {
            "job_id": job.id,
            "status": result.status,
            "payload_hash": payload_hash,
            "raw_payload_sha256": payload_hash,
            "traces_count": result.traces_count,
            "spans_count": result.spans_count,
            "trace_ids": result.trace_ids,
            "redaction_summary": red_summary,
        }
    except Exception as e:
        safe_err = sanitize_for_logging(str(e))
        db.rollback()
        job = IngestionJob(
            org_id=project.org_id,
            project_id=project.id,
            company_id=company_id,
            filename=clean_filename,
            file_size_bytes=file_size,
            format="otlp_json",
            payload_hash=payload_hash,
            status="FAILED",
            error_message=safe_err,
            completed_at=utc_now(),
        )
        db.add(job)
        db.commit()
        raise ValueError(f"Telemetry normalization failed: {safe_err}")


def _serialize_ingestion_job(j: IngestionJob) -> Dict[str, Any]:
    return {
        "id": j.id,
        "job_id": j.id,
        "org_id": j.org_id,
        "project_id": j.project_id,
        "company_id": j.company_id,
        "filename": j.filename,
        "file_size_bytes": j.file_size_bytes,
        "format": j.format,
        "payload_hash": j.payload_hash,
        "raw_payload_sha256": j.payload_hash,
        "status": j.status,
        "traces_count": j.traces_count,
        "spans_count": j.spans_count,
        "redaction_summary": {
            "redacted_field_count": j.redacted_field_count or 0,
            "redaction_categories": j.redaction_categories or [],
        },
        "error_message": j.error_message,
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
    }


def list_project_ingestion_jobs(
    db: Session, project_identifier: str, org_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Retrieves ingestion job history for a project."""
    project = get_project_by_id_or_company(db, project_identifier, org_id=org_id)
    if not project:
        return []

    jobs = (
        db.query(IngestionJob)
        .filter(IngestionJob.company_id == project.company_id)
        .order_by(desc(IngestionJob.created_at))
        .all()
    )
    return [_serialize_ingestion_job(j) for j in jobs]


def get_ingestion_job_status(
    db: Session, job_id: str, org_id: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Retrieves a single IngestionJob status record enforcing `org_id` isolation."""
    job = db.query(IngestionJob).filter(IngestionJob.id == job_id).first()
    if not job:
        return None
    if org_id and job.org_id != org_id:
        raise PermissionError(f"Forbidden: Ingestion job '{job_id}' belongs to another organization.")
    return _serialize_ingestion_job(job)


def list_project_evidence_records(
    db: Session, project_identifier: str, org_id: Optional[str] = None
) -> Dict[str, Any]:
    """Retrieves evidence records and provenance digests for a project."""
    project = get_project_by_id_or_company(db, project_identifier, org_id=org_id)
    if not project:
        return {"total_spans": 0, "total_traces": 0, "provenance_digests": [], "evidence_records": []}

    comp = project.company
    traces = comp.traces if comp else []
    total_spans = sum(len(t.spans) for t in traces)

    provs = (
        db.query(PayloadProvenance)
        .filter(PayloadProvenance.company_id == project.company_id)
        .order_by(desc(PayloadProvenance.received_at))
        .all()
    )
    return {
        "project_id": project.id,
        "company_id": project.company_id,
        "total_traces": len(traces),
        "total_spans": total_spans,
        "provenance_digests": [
            {
                "hash": p.payload_hash,
                "byte_size": p.byte_size,
                "spans_count": p.span_count,
                "received_at": p.received_at.isoformat() if p.received_at else None,
            }
            for p in provs
        ]
    }
