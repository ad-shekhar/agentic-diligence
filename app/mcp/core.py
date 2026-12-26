"""
MCP Input Hygiene, Pre-Redaction SHA-256 Anchoring & Ephemeral Diligence Sandbox (Step 9).

Enforces path-traversal protection, boundary checks, secret/PII redaction after
raw SHA-256 computation, and ephemeral DB isolation so MCP tool calls stay 100%
read-only with zero persistent state mutation or raw secret leakage.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
import tempfile
from typing import Any, Dict, Iterator, List, Optional, Tuple
import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Company, Project
from app.db.session import Base, ensure_default_organization
from app.ingestion.otlp_handler import process_otlp_http_bytes
from app.ingestion.redaction import (
    RedactionSummary,
    compute_raw_payload_sha256,
    redact_payload_dict,
)
from app.projects.service import create_project


def _allowed_roots() -> List[str]:
    roots = [os.path.realpath(os.getcwd()), os.path.realpath(tempfile.gettempdir())]
    extra = os.getenv("AGD_MCP_ALLOWED_DIRS", "")
    for part in extra.split(os.pathsep):
        cleaned = part.strip()
        if cleaned:
            roots.append(os.path.realpath(cleaned))
    return roots


def validate_safe_file_path(raw_path: str) -> str:
    """
    Validates a local file path against directory traversal (`..`) and restricts
    reads strictly within allowed workspace / temp / configured roots.
    """
    if not raw_path or not isinstance(raw_path, str):
        raise ValueError("File path must be a non-empty string.")

    norm = os.path.normpath(raw_path)
    if ".." in norm.split(os.sep):
        raise ValueError(f"Path traversal ('..') forbidden in MCP path: {raw_path}")

    real_target = os.path.realpath(norm)
    allowed = _allowed_roots()
    in_allowed = False
    for root in allowed:
        try:
            if os.path.commonpath([root, real_target]) == root:
                in_allowed = True
                break
        except ValueError:
            continue

    if not in_allowed:
        raise ValueError(
            f"Access denied: path '{raw_path}' is outside allowed workspace/temp directories."
        )
    if not os.path.exists(real_target) or not os.path.isfile(real_target):
        raise FileNotFoundError(f"File not found: {raw_path}")
    return real_target


def read_text_or_inline(input_value: str) -> Tuple[bytes, str, bool]:
    """
    Reads either inline JSON/YAML content OR a safely validated local file.
    Returns `(raw_bytes, decoded_text, is_file)`.
    """
    if not isinstance(input_value, str):
        raw = json.dumps(input_value, sort_keys=True, default=str)
        return raw.encode("utf-8"), raw, False

    stripped = input_value.strip()
    looks_like_inline = (
        not stripped
        or stripped.startswith("{")
        or stripped.startswith("[")
        or "\n" in stripped
    )
    if looks_like_inline:
        return input_value.encode("utf-8"), input_value, False

    # Might be inline single-line scalar or file path
    if any(sep in stripped for sep in ("/", "\\")) or stripped.endswith((".json", ".jsonl", ".yaml", ".yml")):
        safe_path = validate_safe_file_path(stripped)
        with open(safe_path, "rb") as f:
            raw_bytes = f.read()
        return raw_bytes, raw_bytes.decode("utf-8"), True

    if os.path.exists(stripped):
        safe_path = validate_safe_file_path(stripped)
        with open(safe_path, "rb") as f:
            raw_bytes = f.read()
        return raw_bytes, raw_bytes.decode("utf-8"), True

    raise ValueError(f"Input is neither valid inline JSON/YAML nor an existing file path: '{stripped}'")


def _aggregate_redaction_summary(summaries: List[RedactionSummary]) -> Dict[str, Any]:
    total = sum(s.redacted_field_count for s in summaries)
    cats = sorted({c for s in summaries for c in s.redaction_categories})
    return {"redacted_field_count": total, "redaction_categories": cats}


def parse_and_redact_trace_chunks(traces_path_or_json: str) -> Tuple[List[bytes], str, Dict[str, Any]]:
    """
    1. Reads inline JSON/JSONL or safely validated file bytes.
    2. Computes pre-redaction `raw_payload_sha256` on exact raw incoming bytes.
    3. Scrubs secrets/PII via `redact_payload_dict` BEFORE normalization or storage.
    """
    raw_bytes, decoded, is_file = read_text_or_inline(traces_path_or_json)
    raw_sha256 = compute_raw_payload_sha256(raw_bytes)
    stripped = decoded.strip()

    if not stripped:
        return [], raw_sha256, {"redacted_field_count": 0, "redaction_categories": []}

    summaries: List[RedactionSummary] = []
    chunks: List[bytes] = []

    if (
        (is_file and str(traces_path_or_json).lower().endswith(".jsonl"))
        or ("\n" in stripped and not stripped.startswith("{") and not stripped.startswith("["))
    ):
        spans = []
        for line in decoded.splitlines():
            ln = line.strip()
            if ln:
                obj = json.loads(ln)
                scrubbed, s_sum = redact_payload_dict(obj)
                summaries.append(s_sum)
                spans.append(scrubbed)
        if spans:
            chunks.append(json.dumps({"spans": spans}).encode("utf-8"))
        return chunks, raw_sha256, _aggregate_redaction_summary(summaries)

    parsed = json.loads(stripped)
    scrubbed_root, root_sum = redact_payload_dict(parsed)
    summaries.append(root_sum)

    if isinstance(scrubbed_root, dict):
        if "resourceSpans" in scrubbed_root:
            if scrubbed_root.get("resourceSpans"):
                chunks.append(json.dumps(scrubbed_root).encode("utf-8"))
        elif "spans" in scrubbed_root:
            if scrubbed_root.get("spans"):
                chunks.append(json.dumps(scrubbed_root).encode("utf-8"))
        elif scrubbed_root:
            chunks.append(json.dumps(scrubbed_root).encode("utf-8"))
    elif isinstance(scrubbed_root, list):
        if scrubbed_root:
            if isinstance(scrubbed_root[0], dict) and (
                "spans" in scrubbed_root[0] or "resourceSpans" in scrubbed_root[0]
            ):
                for item in scrubbed_root:
                    if isinstance(item, dict) and (item.get("spans") or item.get("resourceSpans")):
                        chunks.append(json.dumps(item).encode("utf-8"))
            else:
                chunks.append(json.dumps({"spans": scrubbed_root}).encode("utf-8"))
    else:
        raise ValueError("Unsupported trace JSON structure.")

    return chunks, raw_sha256, _aggregate_redaction_summary(summaries)


def load_claim_spec_text(claim_spec_yaml_or_json: str) -> Tuple[str, Optional[str]]:
    """Loads inline YAML/JSON claim spec or safely validated file content."""
    if not isinstance(claim_spec_yaml_or_json, str):
        return json.dumps(claim_spec_yaml_or_json), "json"

    stripped = claim_spec_yaml_or_json.strip()
    if not stripped:
        raise ValueError("Claim specification cannot be empty.")

    if not stripped.startswith("{") and not stripped.startswith("[") and "\n" not in stripped:
        if any(sep in stripped for sep in ("/", "\\")) or stripped.endswith((".yaml", ".yml", ".json")):
            safe_path = validate_safe_file_path(stripped)
            with open(safe_path, "r", encoding="utf-8") as f:
                text = f.read()
            ext = os.path.splitext(safe_path)[1].lower()
            fmt = "yaml" if ext in (".yml", ".yaml") else ("json" if ext == ".json" else None)
            return text, fmt
    return claim_spec_yaml_or_json, None


def parse_tool_defs_or_traces(raw_input: str) -> Tuple[str, Any, str, Dict[str, Any]]:
    """
    Distinguishes static tool/MCP definitions (`tools` list or tool definition schema objects)
    from OTLP telemetry traces, anchoring raw SHA-256 and redacting secrets/PII first.
    Returns `("tool_defs"|"traces", payload_or_raw_str, raw_sha256, redaction_summary)`.
    """
    raw_bytes, decoded, is_file = read_text_or_inline(raw_input)
    raw_sha256 = compute_raw_payload_sha256(raw_bytes)
    stripped = decoded.strip()

    try:
        parsed = json.loads(stripped) if stripped.startswith(("{", "[")) else yaml.safe_load(stripped)
    except Exception:
        return "traces", raw_input, raw_sha256, {"redacted_field_count": 0, "redaction_categories": []}

    scrubbed, summary = redact_payload_dict(parsed)

    is_tool_defs = False
    if isinstance(scrubbed, dict):
        if "tools" in scrubbed and "spans" not in scrubbed and "resourceSpans" not in scrubbed:
            is_tool_defs = True
        elif ("name" in scrubbed and ("inputSchema" in scrubbed or "parameters" in scrubbed or "requires_approval" in scrubbed)) and "spans" not in scrubbed:
            is_tool_defs = True
    elif isinstance(scrubbed, list) and scrubbed and isinstance(scrubbed[0], dict):
        first = scrubbed[0]
        if (
            "spans" not in first
            and "resourceSpans" not in first
            and "spanId" not in first
            and "span_id" not in first
            and ("name" in first or "tool_name" in first or "inputSchema" in first)
        ):
            is_tool_defs = True

    if is_tool_defs:
        return "tool_defs", scrubbed, raw_sha256, summary.to_dict()

    return "traces", raw_input, raw_sha256, summary.to_dict()


@contextmanager
def ephemeral_diligence_session(
    traces_path_or_json: str,
    label: str = "mcp-audit",
) -> Iterator[Tuple[Session, Project, Company, Dict[str, Any]]]:
    """
    Spins up an isolated ephemeral SQLite database, ingests redacted traces with
    pre-redaction SHA-256 preserved, yields `(db, project, company, ingestion_meta)`,
    and cleans up cleanly without touching workspace/production databases.
    """
    chunks, raw_sha256, redaction_summary = parse_and_redact_trace_chunks(traces_path_or_json)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "agd_mcp.db")
        engine = create_engine(
            f"sqlite:///{db_path.replace(os.sep, '/')}",
            connect_args={"check_same_thread": False},
        )
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        Base.metadata.create_all(bind=engine)
        db = SessionLocal()
        try:
            ensure_default_organization(db)
            db.commit()

            project = create_project(
                db=db,
                name=f"MCP Audit ({label})",
                target_name=f"MCP Target ({label})",
                target_system=label,
                org_id="org-default",
            )
            company = db.query(Company).filter(Company.id == project.company_id).first()

            total_traces = 0
            total_spans = 0
            for idx, chunk in enumerate(chunks):
                res = process_otlp_http_bytes(
                    db=db,
                    raw_bytes=chunk,
                    content_type="application/json",
                    company_id=project.company_id,
                    org_id="org-default",
                    raw_payload_hash_override=raw_sha256 if idx == 0 else None,
                )
                total_traces += res.traces_count
                total_spans += res.spans_count

            meta = {
                "raw_payload_sha256": raw_sha256,
                "redaction_summary": redaction_summary,
                "ingested_traces": total_traces,
                "ingested_spans": total_spans,
            }
            yield db, project, company, meta
        finally:
            db.close()
            engine.dispose()
