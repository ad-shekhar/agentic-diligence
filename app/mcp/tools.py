"""
Read-Only Epistemic-Safe MCP Tools backed directly by AGD Analytical Engines (Step 9).

Exposes the 5 core MCP tools:
  1. agd_verify_claims
  2. agd_audit_tool_risk
  3. agd_estimate_cpt
  4. agd_generate_aibom
  5. agd_explain_verdict
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.aibom.generator import (
    export_cyclonedx_aibom,
    generate_native_aibom,
    validate_cyclonedx_schema,
)
from app.aibom.spdx import count_spdx_ai_components, export_spdx_aibom
from app.analysis.cascade import analyze_failure_cascades
from app.analysis.economics import analyze_unit_economics
from app.analysis.tool_risk import analyze_tool_execution_risk, classify_tool_privilege
from app.db.models import CostStatus, PayloadProvenance, Span, Trace
from app.epistemic.claim_dsl import evaluate_claim_spec_for_project
from app.epistemic.tags import EpistemicTag, TrustLevel
from app.mcp.core import (
    ephemeral_diligence_session,
    load_claim_spec_text,
    parse_tool_defs_or_traces,
)


def agd_verify_claims(traces_path_or_json: str, claim_spec_yaml_or_json: str) -> Dict[str, Any]:
    """
    Verify a YAML or JSON Claim-as-Code specification against agent telemetry traces.
    Returns Verified/Partial/Contradicted/Inconclusive verdicts, confidence bounds,
    evidence span references, and the pre-redaction SHA-256 provenance anchor.
    """
    spec_text, spec_fmt = load_claim_spec_text(claim_spec_yaml_or_json)
    with ephemeral_diligence_session(traces_path_or_json, label="verify-claims") as (db, project, _, meta):
        eval_res = evaluate_claim_spec_for_project(
            db=db,
            project_identifier=project.id,
            raw_spec=spec_text,
            spec_format=spec_fmt,
            org_id="org-default",
        )
        return {
            "raw_payload_sha256": meta["raw_payload_sha256"],
            "redaction_summary": meta["redaction_summary"],
            "spec_format": eval_res["spec_format"],
            "spec_sha256": eval_res["spec_sha256"],
            "summary": eval_res["summary"],
            "results": eval_res["results"],
        }


def _audit_static_tool_definitions(
    tool_defs: Any,
    raw_sha256: str,
    redaction_summary: Dict[str, Any],
) -> Dict[str, Any]:
    """Evaluates static tool / MCP schema definitions for privilege blast radius & missing guardrails."""
    if isinstance(tool_defs, dict):
        items = tool_defs.get("tools", [tool_defs])
    elif isinstance(tool_defs, list):
        items = tool_defs
    else:
        items = []

    findings: List[Dict[str, Any]] = []
    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
    unconstrained_write_or_exec: List[str] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("tool_name") or "unnamed_tool")
        priv = classify_tool_privilege(name)
        counts[priv] = counts.get(priv, 0) + 1

        requires_approval = bool(
            item.get("requires_approval")
            or item.get("human_approval")
            or item.get("sandboxed")
        )
        is_unconstrained = priv in ("CRITICAL", "HIGH") and not requires_approval
        if is_unconstrained:
            unconstrained_write_or_exec.append(name)

        guardrails_missing: List[str] = []
        if priv in ("CRITICAL", "HIGH") and not requires_approval:
            guardrails_missing.append("missing_human_approval_or_sandbox")
        schema_obj = item.get("inputSchema") or item.get("parameters") or {}
        if isinstance(schema_obj, dict) and schema_obj.get("additionalProperties", True) is True and priv in ("CRITICAL", "HIGH"):
            guardrails_missing.append("unbounded_input_schema")

        findings.append(
            {
                "tool_name": name,
                "privilege_level": priv,
                "unconstrained": is_unconstrained,
                "missing_guardrails": guardrails_missing,
                "description": item.get("description", ""),
            }
        )

    total = len(findings)
    if total == 0:
        score = 0.0
        level = "LOW"
    else:
        score = round(
            min(
                100.0,
                ((counts["CRITICAL"] * 40.0) + (counts["HIGH"] * 25.0) + (len(unconstrained_write_or_exec) * 15.0))
                / max(1, total),
            ),
            1,
        )
        level = "CRITICAL" if score >= 60.0 else ("ELEVATED" if score >= 40.0 else ("MODERATE" if score >= 20.0 else "LOW"))

    return {
        "analysis_mode": "static_tool_definitions",
        "epistemic_tag": EpistemicTag.INFERRED.value,
        "trust_level": TrustLevel.T0.value,
        "epistemic_note": "Evaluated from static tool/MCP definitions (T0). Runtime telemetry required for execution verification.",
        "raw_payload_sha256": raw_sha256,
        "redaction_summary": redaction_summary,
        "total_tools": total,
        "tool_risk_score": score,
        "risk_level": level,
        "privilege_breakdown": counts,
        "unconstrained_tools": unconstrained_write_or_exec,
        "tool_inventory": findings,
    }


def agd_audit_tool_risk(traces_or_tool_defs_json: str) -> Dict[str, Any]:
    """
    Audit agent traces or static MCP/tool definitions for unconstrained shell, DB write,
    or external mutation blast radius, privilege tiers, and missing human/sandbox guardrails.
    """
    mode, payload_or_raw, raw_sha256, red_sum = parse_tool_defs_or_traces(traces_or_tool_defs_json)
    if mode == "tool_defs":
        return _audit_static_tool_definitions(payload_or_raw, raw_sha256, red_sum)

    with ephemeral_diligence_session(payload_or_raw, label="tool-risk") as (db, _, company, meta):
        res = analyze_tool_execution_risk(db, company.id)
        unconstrained = int(res.get("unconstrained_execution_traces_count", 0))
        flagged = [
            item["tool_name"]
            for item in res.get("tool_inventory", [])
            if item.get("privilege_level") in ("CRITICAL", "HIGH")
        ]
        return {
            "analysis_mode": "runtime_telemetry",
            "epistemic_tag": EpistemicTag.OBSERVED.value if res.get("total_tool_calls", 0) > 0 else EpistemicTag.UNKNOWN.value,
            "trust_level": TrustLevel.T1.value if meta["ingested_traces"] > 0 else TrustLevel.T0.value,
            "raw_payload_sha256": meta["raw_payload_sha256"],
            "redaction_summary": meta["redaction_summary"],
            "total_traces": meta["ingested_traces"],
            "unconstrained_high_risk_tools": flagged if unconstrained > 0 else [],
            **res,
        }


def agd_estimate_cpt(traces_path_or_json: str) -> Dict[str, Any]:
    """
    Compute Cost Per Task (CPT), token breakdown, failure cascade retry multiplier,
    and explicitly flag any `CostStatus.UNKNOWN` unpriced model spans.
    """
    with ephemeral_diligence_session(traces_path_or_json, label="estimate-cpt") as (db, _, company, meta):
        econ = analyze_unit_economics(db, company.id)
        casc = analyze_failure_cascades(db, company.id)

        span_rows = (
            db.query(Span)
            .join(Trace, Span.trace_id == Trace.id)
            .filter(Trace.company_id == company.id)
            .all()
        )
        total_prompt = sum(int(sp.gen_ai_prompt_tokens or 0) for sp in span_rows)
        total_comp = sum(int(sp.gen_ai_completion_tokens or 0) for sp in span_rows)
        unknown_cost_spans = [
            {"span_id": sp.id, "trace_id": sp.trace_id, "model": sp.gen_ai_model or "unspecified"}
            for sp in span_rows
            if (
                sp.span_kind in ("llm", "chat", "text_completion")
                or sp.gen_ai_model is not None
                or (sp.gen_ai_prompt_tokens or 0) > 0
                or (sp.gen_ai_completion_tokens or 0) > 0
            )
            and (sp.cost_status == CostStatus.UNKNOWN or sp.cost_status != CostStatus.MEASURED)
        ]

        cost_status = "UNKNOWN" if (meta["ingested_traces"] == 0 or unknown_cost_spans) else str(econ.get("overall_cost_status", "MEASURED"))
        notes: List[str] = []
        if meta["ingested_traces"] == 0:
            notes.append("Zero runtime telemetry traces observed; CPT cannot be established.")
        if unknown_cost_spans:
            notes.append(
                f"{len(unknown_cost_spans)} span(s) have CostStatus.UNKNOWN (unpriced model); "
                "total CPT represents a lower bound excluding unpriced token spend."
            )

        return {
            "raw_payload_sha256": meta["raw_payload_sha256"],
            "redaction_summary": meta["redaction_summary"],
            "total_traces": meta["ingested_traces"],
            "total_tasks": econ.get("total_tasks", 0),
            "cost_per_task_usd": econ.get("telemetry_attributable_cost_per_task_usd", 0.0),
            "total_measured_cost_usd": econ.get("total_measured_cost_usd", 0.0),
            "overall_cost_status": cost_status,
            "unknown_cost_spans_count": len(unknown_cost_spans),
            "unknown_cost_spans": unknown_cost_spans[:25],
            "token_breakdown": {
                "prompt_tokens": total_prompt,
                "completion_tokens": total_comp,
                "total_tokens": total_prompt + total_comp,
                "cost_breakdown": econ.get("cost_breakdown", {}),
            },
            "cascade_retry_multiplier": casc.get("avg_cost_multiplier_on_failure", 1.0),
            "cascade_frequency_pct": casc.get("cascade_frequency_pct", 0.0),
            "latency_ms": econ.get("latency_ms", {}),
            "epistemic_notes": notes,
        }


def agd_generate_aibom(traces_path_or_json: str, format: str = "both") -> Dict[str, Any]:
    """
    Generate canonical AI Bill of Materials in CycloneDX 1.6 ML-BOM (`cyclonedx`),
    SPDX 3.0.1 AI Profile (`spdx`), or both (`both`) from agent telemetry traces.
    """
    fmt = (format or "both").strip().lower()
    if fmt not in ("cyclonedx", "spdx", "both"):
        raise ValueError(f"Unsupported format '{format}'. Must be 'cyclonedx', 'spdx', or 'both'.")

    with ephemeral_diligence_session(traces_path_or_json, label="aibom") as (db, _, company, meta):
        native = generate_native_aibom(db, company.id)
        out: Dict[str, Any] = {
            "format": fmt,
            "bom_id": native.bom_id,
            "raw_payload_sha256": meta["raw_payload_sha256"],
            "redaction_summary": meta["redaction_summary"],
            "summary": {
                "unique_models": native.unique_model_count,
                "unique_tools": native.unique_tool_count,
                "vector_stores": len(native.vector_stores),
                "human_checkpoints": len(native.human_checkpoints),
            },
        }
        if fmt in ("cyclonedx", "both"):
            cdx = export_cyclonedx_aibom(native, spec_version="1.6")
            valid, errors = validate_cyclonedx_schema(cdx, spec_version="1.6")
            out["cyclonedx"] = cdx
            out["cyclonedx_valid"] = valid
            if errors:
                out["cyclonedx_validation_errors"] = errors

        if fmt in ("spdx", "both"):
            spdx = export_spdx_aibom(native)
            out["spdx"] = spdx
            out["spdx_component_counts"] = count_spdx_ai_components(spdx)

        return out


def agd_explain_verdict(
    traces_path_or_json: str,
    claim_spec_yaml_or_json: str,
    claim_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Traverse the Proof & Evidence Graph for evaluated Claim-as-Code rules down to
    exact supporting span IDs, epistemic tags, trust levels, and pre-redaction SHA-256 digests.
    """
    spec_text, spec_fmt = load_claim_spec_text(claim_spec_yaml_or_json)
    with ephemeral_diligence_session(traces_path_or_json, label="explain-verdict") as (db, project, company, meta):
        eval_res = evaluate_claim_spec_for_project(
            db=db,
            project_identifier=project.id,
            raw_spec=spec_text,
            spec_format=spec_fmt,
            org_id="org-default",
        )

        results = eval_res["results"]
        if claim_id:
            target_id = claim_id.strip().upper()
            matched = [r for r in results if str(r.get("claim_id", "")).upper() == target_id]
            if not matched:
                available = [r.get("claim_id") for r in results]
                raise ValueError(f"Claim ID '{claim_id}' not found in spec. Available: {available}")
            selected = matched
        else:
            selected = results

        # Collect concrete spans and provenance envelopes for deep traceability
        span_rows = (
            db.query(Span, Trace.provenance_hash)
            .join(Trace, Span.trace_id == Trace.id)
            .filter(Trace.company_id == company.id)
            .limit(50)
            .all()
        )
        provs = db.query(PayloadProvenance).filter(PayloadProvenance.company_id == company.id).all()

        explanations: List[Dict[str, Any]] = []
        for entry in selected:
            supporting_spans = [
                {
                    "span_id": sp.id,
                    "trace_id": sp.trace_id,
                    "name": sp.name,
                    "span_kind": sp.span_kind,
                    "model": sp.gen_ai_model,
                    "tool_name": sp.tool_name,
                    "is_error": sp.is_error,
                    "is_human_intervention": sp.is_human_intervention,
                    "cost_status": sp.cost_status.value if hasattr(sp.cost_status, "value") else str(sp.cost_status),
                    "epistemic_tag": EpistemicTag.OBSERVED.value,
                    "trust_level": TrustLevel.T1.value,
                    "trace_provenance_sha256": t_hash or meta["raw_payload_sha256"],
                }
                for sp, t_hash in span_rows
            ]
            explanations.append(
                {
                    "claim_id": entry["claim_id"],
                    "verdict": entry["verdict"],
                    "verdict_reason": entry["verdict_reason"],
                    "observed_epistemic_value": entry["observed_epistemic_value"],
                    "limitations_and_assumptions": entry.get("limitations_and_assumptions", []),
                    "supporting_spans": supporting_spans,
                }
            )

        return {
            "raw_payload_sha256": meta["raw_payload_sha256"],
            "redaction_summary": meta["redaction_summary"],
            "spec_sha256": eval_res["spec_sha256"],
            "provenance_anchors": [
                {
                    "payload_hash": p.payload_hash,
                    "byte_size": p.byte_size,
                    "trace_count": p.trace_count,
                    "span_count": p.span_count,
                    "redacted_field_count": p.redacted_field_count,
                }
                for p in provs
            ],
            "explanations": explanations,
        }
