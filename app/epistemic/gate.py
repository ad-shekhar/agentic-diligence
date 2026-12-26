"""
CI/CD Claim-as-Code Diligence Gate Engine (Step 8).

Runs Claim-as-Code policy verification (`app/epistemic/claim_dsl.py`) against
telemetry trace files in an isolated ephemeral SQLite database, computes optional
baseline diffs (CPT delta & tool blast-radius diff), and formats Markdown/JSON
verdicts for PR comments and CI exit gating.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict, List, Optional
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.analysis.cascade import analyze_failure_cascades
from app.analysis.dependency import analyze_provider_dependencies
from app.analysis.tool_risk import analyze_tool_execution_risk
from app.db.session import Base, ensure_default_organization
from app.epistemic.claim_dsl import evaluate_claim_spec_for_project
from app.ingestion.otlp_handler import process_otlp_http_bytes
from app.projects.service import create_project
from app.reporting.service import assemble_company_evidence


def _load_trace_payloads(path: str) -> List[bytes]:
    """Reads a trace fixture file (JSON object, list of traces/spans, or JSONL) into OTLP JSON byte chunks."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Trace file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        text = f.read().strip()

    if not text:
        return []

    if path.lower().endswith(".jsonl") or (
        "\n" in text and not text.startswith("{") and not text.startswith("[")
    ):
        spans = [json.loads(line.strip()) for line in text.splitlines() if line.strip()]
        return [json.dumps({"spans": spans}).encode("utf-8")]

    parsed = json.loads(text)
    if isinstance(parsed, dict):
        return [json.dumps(parsed).encode("utf-8")]
    if isinstance(parsed, list):
        if not parsed:
            return []
        # Could be list of trace objects (`{"trace_id": ..., "spans": [...]}`) or list of raw spans
        if isinstance(parsed[0], dict) and ("spans" in parsed[0] or "resourceSpans" in parsed[0]):
            return [json.dumps(item).encode("utf-8") for item in parsed]
        return [json.dumps({"spans": parsed}).encode("utf-8")]
    raise ValueError(f"Unsupported trace JSON structure in '{path}'.")


def _analyze_trace_bundle(
    db: Session,
    trace_path: str,
    claims_text: str,
    claims_format: Optional[str],
    label: str,
) -> Dict[str, Any]:
    """Ingests trace file into an ephemeral project and computes Claim-as-Code + engine metrics."""
    project = create_project(
        db=db,
        name=f"CI Gate ({label})",
        target_name=f"Gate Target ({label})",
        target_system=label,
        org_id="org-default",
    )

    chunks = _load_trace_payloads(trace_path)
    for chunk in chunks:
        process_otlp_http_bytes(
            db=db,
            raw_bytes=chunk,
            content_type="application/json",
            company_id=project.company_id,
            org_id="org-default",
        )

    eval_res = evaluate_claim_spec_for_project(
        db=db,
        project_identifier=project.id,
        raw_spec=claims_text,
        spec_format=claims_format,
        org_id="org-default",
    )

    _, scope, _, metrics = assemble_company_evidence(db, project.company_id)
    dep = analyze_provider_dependencies(db, project.company_id)
    casc = analyze_failure_cascades(db, project.company_id)
    tool_risk = analyze_tool_execution_risk(db, project.company_id)

    ar = metrics.autonomy_rate
    ar_bounds = ar.bounds
    high_risk_tools = sorted(
        {
            str(item.get("tool_name"))
            for item in tool_risk.get("tool_inventory", [])
            if item.get("privilege_level") in ("CRITICAL", "HIGH") and item.get("tool_name")
        }
    )

    return {
        "eval": eval_res,
        "metrics": {
            "total_traces": int(scope.get("total_traces_analyzed", 0)),
            "autonomy_point_pct": round(float(ar.value or 0.0), 2),
            "autonomy_lower_pct": round(float(ar_bounds.lower if ar_bounds else (ar.value or 0.0)), 2),
            "autonomy_upper_pct": round(float(ar_bounds.upper if ar_bounds else (ar.value or 0.0)), 2),
            "unknown_fraction_pct": round(float(ar.unknown_fraction or 0.0) * 100.0, 2),
            "cpt_usd": round(float(metrics.cost_per_task.value or 0.0), 6),
            "hhi_score": round(float(dep.get("hhi_score", dep.get("hhi_index", 0.0))), 1),
            "cascade_multiplier": round(float(casc.get("avg_cost_multiplier_on_failure", 1.0)), 2),
            "tool_risk_score": round(float(tool_risk.get("tool_risk_score", 0.0)), 1),
            "tool_risk_level": str(tool_risk.get("risk_level", "LOW")).upper(),
            "unconstrained_write_tools": int(tool_risk.get("unconstrained_execution_traces_count", 0)),
            "high_risk_tools": high_risk_tools,
        },
    }


def evaluate_traces_gate(
    *,
    traces_path: str,
    claims_path: str,
    baseline_path: Optional[str] = None,
    fail_on: str = "fail",
) -> Dict[str, Any]:
    """
    Executes the full CI/CD Diligence Gate inside an isolated ephemeral SQLite database.
    Returns structured gate result including `overall_verdict`, `passed`, `exit_code`,
    measured metrics, optional baseline CPT/blast-radius diffs, and Claim-as-Code rules.
    """
    if not os.path.exists(claims_path):
        raise FileNotFoundError(f"Claim-as-Code specification not found: {claims_path}")

    with open(claims_path, "r", encoding="utf-8") as f:
        claims_text = f.read()

    ext = os.path.splitext(claims_path)[1].lower()
    claims_format = "yaml" if ext in (".yml", ".yaml") else ("json" if ext == ".json" else None)

    fail_mode = (fail_on or "fail").strip().lower()
    if fail_mode not in ("fail", "conditional"):
        raise ValueError(f"Unsupported --fail-on mode '{fail_on}'. Expected 'fail' or 'conditional'.")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "agd_gate.db")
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

            candidate = _analyze_trace_bundle(db, traces_path, claims_text, claims_format, label="candidate")
            baseline = (
                _analyze_trace_bundle(db, baseline_path, claims_text, claims_format, label="baseline")
                if baseline_path
                else None
            )
        finally:
            db.close()
            engine.dispose()

    cand_eval = candidate["eval"]
    cand_m = candidate["metrics"]
    overall_verdict = str(cand_eval["summary"]["overall_verdict"]).upper()

    diff: Optional[Dict[str, Any]] = None
    if baseline is not None:
        base_m = baseline["metrics"]
        cpt_delta = round(cand_m["cpt_usd"] - base_m["cpt_usd"], 6)
        cpt_delta_pct = (
            round((cpt_delta / base_m["cpt_usd"]) * 100.0, 2)
            if base_m["cpt_usd"] > 0
            else None
        )
        new_hr_tools = sorted(set(cand_m["high_risk_tools"]) - set(base_m["high_risk_tools"]))
        removed_hr_tools = sorted(set(base_m["high_risk_tools"]) - set(cand_m["high_risk_tools"]))
        diff = {
            "baseline_cpt_usd": base_m["cpt_usd"],
            "cpt_delta_usd": cpt_delta,
            "cpt_delta_pct": cpt_delta_pct,
            "autonomy_delta_pct": round(cand_m["autonomy_point_pct"] - base_m["autonomy_point_pct"], 2),
            "hhi_delta": round(cand_m["hhi_score"] - base_m["hhi_score"], 1),
            "baseline_tool_risk_score": base_m["tool_risk_score"],
            "tool_risk_score_delta": round(cand_m["tool_risk_score"] - base_m["tool_risk_score"], 1),
            "baseline_unconstrained_write_tools": base_m["unconstrained_write_tools"],
            "unconstrained_write_tools_delta": cand_m["unconstrained_write_tools"] - base_m["unconstrained_write_tools"],
            "new_high_risk_tools": new_hr_tools,
            "removed_high_risk_tools": removed_hr_tools,
        }

    passed = (overall_verdict != "FAIL") if fail_mode == "fail" else (overall_verdict == "PASS")
    exit_code = 0 if passed else 1

    return {
        "overall_verdict": overall_verdict,
        "fail_on": fail_mode,
        "passed": passed,
        "exit_code": exit_code,
        "spec_format": cand_eval["spec_format"],
        "spec_sha256": cand_eval["spec_sha256"],
        "summary": cand_eval["summary"],
        "metrics": cand_m,
        "baseline_diff": diff,
        "results": cand_eval["results"],
    }


def render_gate_markdown(gate_result: Dict[str, Any]) -> str:
    """Formats gate evaluation result and optional baseline diff into a PR-ready Markdown report."""
    verdict = gate_result["overall_verdict"]
    badge = "PASS" if verdict == "PASS" else ("CONDITIONAL" if verdict == "CONDITIONAL" else "FAIL")
    m = gate_result["metrics"]
    diff = gate_result.get("baseline_diff")
    summary = gate_result["summary"]

    lines: List[str] = [
        "<!-- agentic-diligence-gate -->",
        f"## Agentic Diligence Gate — Verdict: **{badge}**",
        "",
        (
            f"- **Traces Analyzed:** `{m['total_traces']}` | "
            f"**Claims:** `{summary['verified']}` Verified, `{summary['partial']}` Partial, "
            f"`{summary['contradicted']}` Contradicted, `{summary['inconclusive']}` Inconclusive"
        ),
        f"- **Gate Policy (`--fail-on {gate_result['fail_on']}`):** `{'PASSED' if gate_result['passed'] else 'BLOCKED'}` | **Spec SHA-256:** `{gate_result['spec_sha256'][:16]}...`",
        "",
        "### Operational & Blast-Radius Telemetry",
        "",
    ]

    if diff:
        cpt_sign = "+" if diff["cpt_delta_usd"] >= 0 else ""
        pct_str = f" ({cpt_sign}{diff['cpt_delta_pct']}%)" if diff["cpt_delta_pct"] is not None else ""
        auto_sign = "+" if diff["autonomy_delta_pct"] >= 0 else ""
        hhi_sign = "+" if diff["hhi_delta"] >= 0 else ""
        tr_sign = "+" if diff["tool_risk_score_delta"] >= 0 else ""
        uc_sign = "+" if diff["unconstrained_write_tools_delta"] >= 0 else ""
        lines.extend([
            "| Metric | Candidate | Baseline | Diff |",
            "| :--- | :--- | :--- | :--- |",
            f"| **Autonomy Rate** | {m['autonomy_point_pct']}% (`[{m['autonomy_lower_pct']}%, {m['autonomy_upper_pct']}%]`) | — | {auto_sign}{diff['autonomy_delta_pct']} pp |",
            f"| **Cost Per Task (CPT)** | ${m['cpt_usd']:.4f} | ${diff['baseline_cpt_usd']:.4f} | {cpt_sign}${diff['cpt_delta_usd']:.4f}{pct_str} |",
            f"| **Provider HHI** | {m['hhi_score']:.1f} | — | {hhi_sign}{diff['hhi_delta']:.1f} |",
            f"| **Tool Risk Score** | {m['tool_risk_score']:.1f}/100 ({m['tool_risk_level']}) | {diff['baseline_tool_risk_score']:.1f}/100 | {tr_sign}{diff['tool_risk_score_delta']:.1f} |",
            f"| **Unconstrained High-Risk Tools** | {m['unconstrained_write_tools']} | {diff['baseline_unconstrained_write_tools']} | {uc_sign}{diff['unconstrained_write_tools_delta']} |",
            f"| **Cascade Cost Multiplier** | {m['cascade_multiplier']:.2f}x | — | — |",
        ])
        if diff["new_high_risk_tools"]:
            lines.append("")
            lines.append(f"- **New High/Critical Tools Introduced:** `{', '.join(diff['new_high_risk_tools'])}`")
    else:
        lines.extend([
            "| Metric | Measured Value |",
            "| :--- | :--- |",
            f"| **Autonomy Bounds** | {m['autonomy_point_pct']}% (`[{m['autonomy_lower_pct']}%, {m['autonomy_upper_pct']}%]`) |",
            f"| **Cost Per Task (CPT)** | ${m['cpt_usd']:.4f} USD |",
            f"| **Provider HHI** | {m['hhi_score']:.1f} |",
            f"| **Tool Risk / Blast Radius** | {m['tool_risk_level']} ({m['tool_risk_score']:.1f}/100) — `{m['unconstrained_write_tools']}` unconstrained write/exec calls |",
            f"| **Cascade Cost Multiplier** | {m['cascade_multiplier']:.2f}x |",
        ])

    lines.extend([
        "",
        "### Claim-as-Code Rule Verdicts",
        "",
        "| Rule ID | Dimension | Target | Observed | Verdict | Reason |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ])

    for r in gate_result["results"]:
        obs_val = r.get("observed_epistemic_value", {}).get("value")
        obs_str = f"{obs_val} {r.get('target_units', '')}".strip() if obs_val is not None else "UNKNOWN"
        target_str = f"{r.get('target_operator', '')} {r.get('target_threshold', '')} {r.get('target_units', '')}".strip()
        lines.append(
            f"| `{r['claim_id']}` | {r['target_dimension']} | {target_str} | {obs_str} | **{r['verdict']}** | {r['verdict_reason']} |"
        )

    lines.append("")
    return "\n".join(lines)
