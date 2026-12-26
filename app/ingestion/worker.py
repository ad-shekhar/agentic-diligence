"""
Async Background Worker Queue Interface for Large Trace Batches (Step 5).

Decouples HTTP ingestion admission (`202 Accepted` + `queued` job creation)
from asynchronous parsing/redaction/DB persistence behind `IngestionQueueBackend`,
allowing drop-in replacement with Redis/ARQ/Celery without changing API contracts.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import json
import logging
from typing import Any, Dict, Optional

from fastapi import BackgroundTasks
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import IngestionJob, PayloadProvenance, utc_now
from app.ingestion.otlp_handler import process_otlp_http_bytes
from app.ingestion.redaction import compute_raw_payload_sha256, sanitize_for_logging
from app.ingestion.service import sanitize_filename
from app.projects.service import log_project_activity
from app.security.audit import record_audit_log
from app.security.auth import AuthenticatedContext

logger = logging.getLogger(__name__)


def estimate_span_count(raw_bytes: bytes, filename: Optional[str] = None) -> int:
    """Best-effort span count estimate to determine sync vs async queue routing."""
    try:
        text = raw_bytes.decode("utf-8").strip()
    except UnicodeDecodeError:
        return 0
    if not text:
        return 0

    clean_name = (filename or "").lower()
    if clean_name.endswith(".jsonl") or (
        "\n" in text and not text.startswith("{") and not text.startswith("[")
    ):
        return sum(1 for ln in text.splitlines() if ln.strip())

    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return 0

    if isinstance(obj, list):
        return len(obj)
    if isinstance(obj, dict):
        if isinstance(obj.get("spans"), list):
            return len(obj["spans"])
        if isinstance(obj.get("resourceSpans"), list):
            total = 0
            for rs in obj["resourceSpans"]:
                if isinstance(rs, dict):
                    for ss in rs.get("scopeSpans", []):
                        if isinstance(ss, dict) and isinstance(ss.get("spans"), list):
                            total += len(ss["spans"])
            return total
    return 0


def should_process_async(raw_bytes: bytes, filename: Optional[str] = None) -> bool:
    """Returns True when payload size or span count meets async worker thresholds."""
    if len(raw_bytes) >= settings.INGEST_ASYNC_BYTE_THRESHOLD:
        return True
    return estimate_span_count(raw_bytes, filename=filename) >= settings.INGEST_ASYNC_SPAN_THRESHOLD


def _run_async_ingestion_job(
    *,
    engine: Engine,
    job_id: str,
    raw_bytes: bytes,
    raw_sha256: str,
    content_type: str,
    company_id: Optional[str],
    project_id: Optional[str],
    org_id: str,
    filename: str,
    actor_ctx: Optional[AuthenticatedContext],
) -> None:
    """Background worker executing `queued -> processing -> completed/failed` state transitions."""
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionFactory()
    try:
        job = db.query(IngestionJob).filter(IngestionJob.id == job_id).first()
        if not job:
            return
        job.status = "processing"
        db.commit()

        # Check duplicate payload in company scope when company_id is known
        if company_id:
            existing_prov = (
                db.query(PayloadProvenance)
                .filter(
                    PayloadProvenance.payload_hash == raw_sha256,
                    PayloadProvenance.company_id == company_id,
                )
                .first()
            )
            if existing_prov:
                job.status = "completed"
                job.traces_count = existing_prov.trace_count or 0
                job.spans_count = existing_prov.span_count or 0
                job.redacted_field_count = existing_prov.redacted_field_count or 0
                job.redaction_categories = existing_prov.redaction_categories or []
                job.error_message = "Duplicate payload already recorded; spans preserved."
                job.completed_at = utc_now()
                db.commit()
                return

        # Support JSONL / list wrapper normalization cleanly
        ingest_bytes = raw_bytes
        decoded = raw_bytes.decode("utf-8")
        clean_name = sanitize_filename(filename)
        if clean_name.endswith(".jsonl") or (
            "\n" in decoded.strip()
            and not decoded.strip().startswith("{")
            and not decoded.strip().startswith("[")
        ):
            spans_list = [json.loads(ln.strip()) for ln in decoded.splitlines() if ln.strip()]
            ingest_bytes = json.dumps({"spans": spans_list}).encode("utf-8")
        else:
            parsed = json.loads(decoded)
            if isinstance(parsed, list):
                ingest_bytes = json.dumps({"spans": parsed}).encode("utf-8")

        result = process_otlp_http_bytes(
            db=db,
            raw_bytes=ingest_bytes,
            content_type=content_type,
            company_id=company_id,
            org_id=org_id,
            raw_payload_hash_override=raw_sha256,
        )
        red_summary = result.redaction_summary or {
            "redacted_field_count": 0,
            "redaction_categories": [],
        }

        job.status = "completed" if result.status == "SUCCESS" else result.status.lower()
        job.traces_count = result.traces_count
        job.spans_count = result.spans_count
        job.redacted_field_count = int(red_summary.get("redacted_field_count", 0))
        job.redaction_categories = list(red_summary.get("redaction_categories", []))
        job.error_message = "; ".join(result.errors) if result.errors else None
        job.completed_at = utc_now()

        if project_id:
            log_project_activity(
                db,
                project_id,
                activity_type="TELEMETRY_INGESTED",
                description=(
                    f"Async ingested {result.spans_count} spans across {result.traces_count} traces "
                    f"from '{clean_name}' (SHA-256: {raw_sha256[:8]}...)."
                ),
                metadata_json={
                    "job_id": job.id,
                    "payload_hash": raw_sha256,
                    "spans_count": result.spans_count,
                    "traces_count": result.traces_count,
                    "redacted_field_count": job.redacted_field_count,
                },
            )

        record_audit_log(
            db,
            actor_ctx,
            action="INGEST_TELEMETRY",
            resource_type="ingestion_job",
            resource_id=job.id,
            payload_sha256=raw_sha256,
            details={
                "async": True,
                "status": job.status,
                "project_id": project_id,
                "company_id": company_id,
                "redacted_field_count": job.redacted_field_count,
            },
            org_id=org_id,
            commit=False,
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        safe_err = sanitize_for_logging(str(exc))
        logger.warning("Async ingestion job %s failed: %s", job_id, safe_err)
        job = db.query(IngestionJob).filter(IngestionJob.id == job_id).first()
        if job:
            job.status = "failed"
            job.error_message = safe_err
            job.completed_at = utc_now()
            db.commit()
    finally:
        db.close()


class IngestionQueueBackend(ABC):
    """Queue abstraction allowing seamless replacement with Redis/ARQ/Celery."""

    @abstractmethod
    def enqueue_ingestion(
        self,
        *,
        background_tasks: BackgroundTasks,
        engine: Engine,
        db: Any,
        raw_bytes: bytes,
        content_type: str,
        org_id: str,
        company_id: Optional[str],
        project_id: Optional[str],
        filename: str,
        actor_ctx: Optional[AuthenticatedContext],
    ) -> Dict[str, Any]:
        """Creates queued IngestionJob and schedules background execution."""


class FastAPIBackgroundQueue(IngestionQueueBackend):
    """Default lightweight background queue backed by FastAPI `BackgroundTasks`."""

    def enqueue_ingestion(
        self,
        *,
        background_tasks: BackgroundTasks,
        engine: Engine,
        db: Any,
        raw_bytes: bytes,
        content_type: str,
        org_id: str,
        company_id: Optional[str],
        project_id: Optional[str],
        filename: str,
        actor_ctx: Optional[AuthenticatedContext],
    ) -> Dict[str, Any]:
        raw_sha256 = compute_raw_payload_sha256(raw_bytes)
        clean_name = sanitize_filename(filename)

        job = IngestionJob(
            org_id=org_id,
            project_id=project_id,
            company_id=company_id or "default_target",
            filename=clean_name,
            file_size_bytes=len(raw_bytes),
            format="otlp_json",
            payload_hash=raw_sha256,
            status="queued",
            traces_count=0,
            spans_count=0,
        )
        db.add(job)
        db.commit()
        db.refresh(job)

        background_tasks.add_task(
            _run_async_ingestion_job,
            engine=engine,
            job_id=job.id,
            raw_bytes=raw_bytes,
            raw_sha256=raw_sha256,
            content_type=content_type,
            company_id=company_id,
            project_id=project_id,
            org_id=org_id,
            filename=clean_name,
            actor_ctx=actor_ctx,
        )

        return {
            "job_id": job.id,
            "status": "queued",
            "payload_hash": raw_sha256,
            "raw_payload_sha256": raw_sha256,
            "byte_size": len(raw_bytes),
            "status_url": f"/api/v1/ingestion/jobs/{job.id}",
        }


default_ingestion_queue: IngestionQueueBackend = FastAPIBackgroundQueue()
