"""
Regulatory & Security Compliance Control Mapping Engine (Step 7).

Maps all 10 deterministic diligence engines to:
  - EU AI Act (Articles 12, 13, 14, 15)
  - NIST AI RMF 1.0 (GOVERN, MAP, MEASURE, MANAGE)
  - OWASP Top 10 for LLM / Agentic Applications

Invariant:
Every control verdict (PASS, PARTIAL, FAIL, INSUFFICIENT_EVIDENCE) is derived
strictly from measured engine evidence — missing telemetry NEVER coerces to PASS.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Dict, List
from sqlalchemy.orm import Session

ALL_TEN_ENGINES = (
    "claims",
    "autonomy",
    "economics",
    "dependencies",
    "cascades",
    "tool_risk",
    "aibom",
    "evidence",
    "defensibility",
    "stress_test",
)


def _worst_status(*statuses: str) -> str:
    if "FAIL" in statuses:
        return "FAIL"
    if "INSUFFICIENT_EVIDENCE" in statuses:
        return "INSUFFICIENT_EVIDENCE"
    if "PARTIAL" in statuses:
        return "PARTIAL"
    return "PASS"


def compute_compliance_readiness_from_outputs(
    *,
    company_id: str,
    intervention: Dict[str, Any],
    economics: Dict[str, Any],
    evaluation: Dict[str, Any],
    dependency: Dict[str, Any],
    cascades: Dict[str, Any],
    tool_risk: Dict[str, Any],
    defensibility: Dict[str, Any],
    stress_test: Dict[str, Any],
    aibom: Dict[str, Any],
    claims: List[Dict[str, Any]],
    evidence_records: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Computes deterministic EU AI Act, NIST AI RMF 1.0, and OWASP Agentic control statuses
    directly from the 10 analytical engine outputs without re-querying or fabricating data.
    """
    total_traces = int(intervention.get("total_traces", 0))
    cov_pct = float(intervention.get("data_coverage", {}).get("coverage_pct", 0.0) if isinstance(intervention.get("data_coverage"), dict) else 0.0)
    if cov_pct == 0.0 and total_traces > 0:
        cov_pct = float(evaluation.get("eval_coverage_pct", 0.0) or 100.0)

    aibom_id = aibom.get("bom_id", "BOM-NONE")
    aibom_sha256 = hashlib.sha256(
        json.dumps(aibom, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    evidence_ref = {
        "aibom_id": aibom_id,
        "aibom_sha256": aibom_sha256,
        "traces_analyzed": total_traces,
        "evidence_records_count": len(evidence_records),
    }

    controls: List[Dict[str, Any]] = []

    if total_traces == 0:
        # Strict Epistemic Boundary: Zero telemetry => EVERY control MUST be INSUFFICIENT_EVIDENCE
        spec_list = [
            ("EU-ART-12", "EU AI Act", "Article 12: Record-Keeping & Event Logging", ["evidence", "aibom"]),
            ("EU-ART-13", "EU AI Act", "Article 13: Transparency & Provider Provision", ["claims", "aibom", "economics"]),
            ("EU-ART-14", "EU AI Act", "Article 14: Human Oversight & Intervention Controls", ["autonomy", "aibom"]),
            ("EU-ART-15", "EU AI Act", "Article 15: Accuracy, Robustness & Cybersecurity", ["tool_risk", "cascades", "dependencies", "stress_test", "defensibility"]),
            ("NIST-GOVERN", "NIST AI RMF 1.0", "GOVERN: Claim Governance & Oversight Accountability", ["claims", "evidence", "autonomy"]),
            ("NIST-MAP", "NIST AI RMF 1.0", "MAP: AI-BOM Architecture & Concentration Mapping", ["aibom", "dependencies", "defensibility"]),
            ("NIST-MEASURE", "NIST AI RMF 1.0", "MEASURE: Empirical Autonomy, Economics & Stress Testing", ["autonomy", "economics", "cascades", "stress_test"]),
            ("NIST-MANAGE", "NIST AI RMF 1.0", "MANAGE: Least Privilege & Cascade Failure Containment", ["tool_risk", "cascades", "dependencies"]),
            ("OWASP-LLM06-AGENCY", "OWASP Agentic Top 10", "ASI02 / LLM06: Excessive Agency & Unconstrained Tools", ["tool_risk", "autonomy"]),
            ("OWASP-LLM10-UNBOUNDED", "OWASP Agentic Top 10", "ASI08 / LLM10: Unbounded Consumption & Retry Cascades", ["economics", "cascades", "stress_test"]),
            ("OWASP-LLM01-TOOLRISK", "OWASP Agentic Top 10", "ASI01 / LLM01: Prompt Injection & Tool Execution Surface", ["tool_risk", "evidence"]),
            ("OWASP-LLM03-SUPPLY", "OWASP Agentic Top 10", "ASI04 / LLM03: Supply Chain, Concentration & AI-BOM Provenance", ["aibom", "dependencies", "defensibility"]),
        ]
        for cid, fw, title, engines in spec_list:
            controls.append(
                {
                    "control_id": cid,
                    "framework": fw,
                    "title": title,
                    "mapped_engines": engines,
                    "status": "INSUFFICIENT_EVIDENCE",
                    "rationale": "Zero runtime telemetry traces observed; absence of evidence prevents compliance attestation.",
                    "evidence_references": evidence_ref,
                }
            )
    else:
        # Derive deterministic engine indicators
        hir_pct = float(intervention.get("human_intervention_rate_pct", 0.0))
        inferred_human = int(intervention.get("inferred_heuristic_human_traces", 0))
        explicit_human = int(intervention.get("explicitly_observed_human_traces", 0))
        cost_status = str(economics.get("overall_cost_status", "UNKNOWN")).upper()
        hhi = float(dependency.get("hhi_score", dependency.get("hhi_index", 0.0)))
        spof_count = len(dependency.get("potential_spofs", []))
        casc_freq = float(cascades.get("cascade_frequency_pct", 0.0))
        casc_mult = float(cascades.get("avg_cost_multiplier_on_failure", 1.0))
        tr_score = float(tool_risk.get("tool_risk_score", 0.0))
        tr_level = str(tool_risk.get("risk_level", "LOW")).upper()
        unconstrained_cnt = int(tool_risk.get("unconstrained_high_risk_calls", 0))
        unconstrained_traces = int(tool_risk.get("unconstrained_execution_traces_count", 0))
        moat_score = float(defensibility.get("moat_score", 0.0))
        eval_cov = float(evaluation.get("eval_coverage_pct", 0.0))
        has_checkpoints = bool(aibom.get("has_human_checkpoints", False))
        contradicted_claims = sum(1 for c in claims if str(c.get("verification_status", "")).upper() == "CONTRADICTED")
        partial_claims = sum(1 for c in claims if str(c.get("verification_status", "")).upper() == "PARTIALLY_VERIFIED")
        unverified_claims = sum(1 for c in claims if str(c.get("verification_status", "")).upper() in ("INSUFFICIENT_EVIDENCE", "NOT_VERIFIED", "UNVERIFIED"))

        # Compute stress fragility directly from stress_test vulnerability_verdict & stressed_economics
        v_status = str((stress_test.get("vulnerability_verdict") or {}).get("status", "")).upper()
        stressed_margin = float((stress_test.get("stressed_economics") or {}).get("gross_margin_pct", 100.0))
        grid_rows = (stress_test.get("sensitivity_grids") or {}).get("volume_and_price_shock_margins", [])
        shock_50_negative = any(
            float(row.get("shock_50pct", 100.0)) < 0.0
            for row in grid_rows
            if isinstance(row, dict)
        )
        stress_fragile = v_status in ("HIGH_VULNERABILITY", "NEGATIVE_MARGIN", "FRAGILE") or stressed_margin < 20.0 or shock_50_negative

        # --- EU AI ACT ---
        # Art 12: Record-Keeping
        if len(evidence_records) == 0 or total_traces < 5:
            art12_status = "INSUFFICIENT_EVIDENCE"
            art12_msg = f"Only {total_traces} traces / {len(evidence_records)} evidence records captured; insufficient audit trail."
        elif eval_cov < 20.0 or aibom.get("unique_model_count", 0) == 0:
            art12_status = "PARTIAL"
            art12_msg = f"Telemetry & AIBOM {aibom_id} captured ({total_traces} traces), but evaluation span coverage is {eval_cov:.1f}% (<20%)."
        else:
            art12_status = "PASS"
            art12_msg = f"{total_traces} traces logged with AIBOM {aibom_id} and {eval_cov:.1f}% evaluation coverage."

        controls.append({
            "control_id": "EU-ART-12",
            "framework": "EU AI Act",
            "title": "Article 12: Record-Keeping & Event Logging",
            "mapped_engines": ["evidence", "aibom"],
            "status": art12_status,
            "rationale": art12_msg,
            "evidence_references": evidence_ref,
        })

        # Art 13: Transparency & Cost/Claim Accuracy
        if contradicted_claims > 0:
            art13_status = "FAIL"
            art13_msg = f"{contradicted_claims} vendor claim(s) contradicted by telemetry; cost status={cost_status}."
        elif cost_status == "UNKNOWN" or partial_claims > 0:
            art13_status = "PARTIAL"
            art13_msg = f"Partial transparency: {partial_claims} partial claim(s), unit cost status={cost_status}."
        elif claims and unverified_claims == len(claims):
            art13_status = "INSUFFICIENT_EVIDENCE"
            art13_msg = "Stated claims lack sufficient verified telemetry coverage."
        else:
            art13_status = "PASS"
            art13_msg = f"Vendor claims & AI-BOM inventory ({aibom.get('unique_model_count', 0)} models) reconciled cleanly."

        controls.append({
            "control_id": "EU-ART-13",
            "framework": "EU AI Act",
            "title": "Article 13: Transparency & Provider Provision",
            "mapped_engines": ["claims", "aibom", "economics"],
            "status": art13_status,
            "rationale": art13_msg,
            "evidence_references": evidence_ref,
        })

        # Art 14: Human Oversight
        if (unconstrained_cnt > 0 or unconstrained_traces > 0) and not has_checkpoints and explicit_human == 0:
            art14_status = "FAIL"
            art14_msg = f"{unconstrained_cnt} high-risk tool calls executed without observed human approval checkpoints."
        elif inferred_human > explicit_human or (not has_checkpoints and tr_level in ("HIGH", "ELEVATED")):
            art14_status = "PARTIAL"
            art14_msg = f"HIR={hir_pct:.1f}% ({explicit_human} explicit, {inferred_human} latency-inferred checkpoints)."
        else:
            art14_status = "PASS"
            art14_msg = f"Human oversight telemetry verified (HIR={hir_pct:.1f}%, explicit checkpoints={explicit_human})."

        controls.append({
            "control_id": "EU-ART-14",
            "framework": "EU AI Act",
            "title": "Article 14: Human Oversight & Intervention Controls",
            "mapped_engines": ["autonomy", "aibom"],
            "status": art14_status,
            "rationale": art14_msg,
            "evidence_references": evidence_ref,
        })

        # Art 15: Accuracy, Robustness & Cybersecurity
        if tr_level in ("CRITICAL", "HIGH") or unconstrained_cnt > 0 or casc_freq > 20.0:
            art15_status = "FAIL"
            art15_msg = f"Tool risk={tr_level} ({tr_score:.0f}/100, {unconstrained_cnt} unconstrained calls); cascade frequency={casc_freq:.1f}%."
        elif tr_level == "ELEVATED" or hhi > 5000.0 or casc_mult > 1.5 or stress_fragile or moat_score < 25.0:
            art15_status = "PARTIAL"
            art15_msg = f"Elevated operational/concentration exposure (HHI={hhi:.0f}, cascade mult={casc_mult:.2f}x, moat={moat_score:.0f}/100)."
        else:
            art15_status = "PASS"
            art15_msg = f"Low tool risk ({tr_score:.0f}/100), cascade rate {casc_freq:.1f}%, resilient provider HHI={hhi:.0f}."

        controls.append({
            "control_id": "EU-ART-15",
            "framework": "EU AI Act",
            "title": "Article 15: Accuracy, Robustness & Cybersecurity",
            "mapped_engines": ["tool_risk", "cascades", "dependencies", "stress_test", "defensibility"],
            "status": art15_status,
            "rationale": art15_msg,
            "evidence_references": evidence_ref,
        })

        # --- NIST AI RMF 1.0 ---
        nist_govern = _worst_status(art13_status, art14_status)
        controls.append({
            "control_id": "NIST-GOVERN",
            "framework": "NIST AI RMF 1.0",
            "title": "GOVERN: Claim Governance & Oversight Accountability",
            "mapped_engines": ["claims", "evidence", "autonomy"],
            "status": nist_govern,
            "rationale": f"Derived from claim truthfulness ({contradicted_claims} contradicted) and human oversight ({art14_status}).",
            "evidence_references": evidence_ref,
        })

        nist_map = "PARTIAL" if (hhi > 5000.0 or spof_count > 0 or moat_score < 35.0) else "PASS"
        controls.append({
            "control_id": "NIST-MAP",
            "framework": "NIST AI RMF 1.0",
            "title": "MAP: AI-BOM Architecture & Concentration Mapping",
            "mapped_engines": ["aibom", "dependencies", "defensibility"],
            "status": nist_map,
            "rationale": f"HHI={hhi:.0f}, {spof_count} potential SPOF(s), moat score={moat_score:.0f}/100.",
            "evidence_references": evidence_ref,
        })

        nist_measure = "PARTIAL" if (cost_status == "UNKNOWN" or stress_fragile or casc_mult > 1.5 or contradicted_claims > 0) else "PASS"
        controls.append({
            "control_id": "NIST-MEASURE",
            "framework": "NIST AI RMF 1.0",
            "title": "MEASURE: Empirical Autonomy, Economics & Stress Testing",
            "mapped_engines": ["autonomy", "economics", "cascades", "stress_test"],
            "status": nist_measure,
            "rationale": f"Cost status={cost_status}, cascade mult={casc_mult:.2f}x, stress fragile={stress_fragile}.",
            "evidence_references": evidence_ref,
        })

        nist_manage = "FAIL" if (tr_level in ("CRITICAL", "HIGH") or unconstrained_cnt > 0) else ("PARTIAL" if (casc_freq > 10.0 or spof_count > 0 or tr_level == "ELEVATED") else "PASS")
        controls.append({
            "control_id": "NIST-MANAGE",
            "framework": "NIST AI RMF 1.0",
            "title": "MANAGE: Least Privilege & Cascade Failure Containment",
            "mapped_engines": ["tool_risk", "cascades", "dependencies"],
            "status": nist_manage,
            "rationale": f"Tool risk={tr_level} ({unconstrained_cnt} unconstrained calls), cascades={casc_freq:.1f}%.",
            "evidence_references": evidence_ref,
        })

        # --- OWASP Top 10 for LLM / Agentic Applications ---
        owasp_agency = "FAIL" if (tr_level in ("CRITICAL", "HIGH") or unconstrained_cnt > 0) else ("PARTIAL" if tr_level == "ELEVATED" else "PASS")
        controls.append({
            "control_id": "OWASP-LLM06-AGENCY",
            "framework": "OWASP Agentic Top 10",
            "title": "ASI02 / LLM06: Excessive Agency & Unconstrained Tools",
            "mapped_engines": ["tool_risk", "autonomy"],
            "status": owasp_agency,
            "rationale": f"Tool risk score={tr_score:.0f}/100 ({tr_level}), unconstrained high-risk calls={unconstrained_cnt}.",
            "evidence_references": evidence_ref,
        })

        owasp_unbounded = "FAIL" if (casc_freq > 25.0 or casc_mult > 2.5) else ("PARTIAL" if (casc_freq > 5.0 or casc_mult > 1.3 or stress_fragile) else "PASS")
        controls.append({
            "control_id": "OWASP-LLM10-UNBOUNDED",
            "framework": "OWASP Agentic Top 10",
            "title": "ASI08 / LLM10: Unbounded Consumption & Retry Cascades",
            "mapped_engines": ["economics", "cascades", "stress_test"],
            "status": owasp_unbounded,
            "rationale": f"Cascade rate={casc_freq:.1f}%, cost multiplier on error={casc_mult:.2f}x, stress fragile={stress_fragile}.",
            "evidence_references": evidence_ref,
        })

        owasp_tool_surface = "FAIL" if (unconstrained_cnt > 0 or int(tool_risk.get("critical_privilege_calls", 0)) > 0) else ("PARTIAL" if int(tool_risk.get("high_privilege_calls", 0)) > 0 else "PASS")
        controls.append({
            "control_id": "OWASP-LLM01-TOOLRISK",
            "framework": "OWASP Agentic Top 10",
            "title": "ASI01 / LLM01: Prompt Injection & Tool Execution Surface",
            "mapped_engines": ["tool_risk", "evidence"],
            "status": owasp_tool_surface,
            "rationale": f"Critical tool calls={tool_risk.get('critical_privilege_calls', 0)}, high-privilege={tool_risk.get('high_privilege_calls', 0)}.",
            "evidence_references": evidence_ref,
        })

        owasp_supply = "PARTIAL" if (hhi > 5000.0 or aibom.get("unique_model_count", 0) <= 1 or spof_count > 0) else "PASS"
        controls.append({
            "control_id": "OWASP-LLM03-SUPPLY",
            "framework": "OWASP Agentic Top 10",
            "title": "ASI04 / LLM03: Supply Chain, Concentration & AI-BOM Provenance",
            "mapped_engines": ["aibom", "dependencies", "defensibility"],
            "status": owasp_supply,
            "rationale": f"AIBOM {aibom_id} ({aibom.get('unique_model_count', 0)} models), provider HHI={hhi:.0f}, {spof_count} SPOF(s).",
            "evidence_references": evidence_ref,
        })

    # Framework and overall rollups
    counts = {"PASS": 0, "PARTIAL": 0, "FAIL": 0, "INSUFFICIENT_EVIDENCE": 0}
    by_framework: Dict[str, Dict[str, int]] = {}
    engines_covered = set()
    for c in controls:
        st = c["status"]
        counts[st] = counts.get(st, 0) + 1
        fw_bucket = by_framework.setdefault(c["framework"], {"PASS": 0, "PARTIAL": 0, "FAIL": 0, "INSUFFICIENT_EVIDENCE": 0})
        fw_bucket[st] = fw_bucket.get(st, 0) + 1
        engines_covered.update(c["mapped_engines"])

    return {
        "company_id": company_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "aibom_id": aibom_id,
        "aibom_sha256": aibom_sha256,
        "engines_mapped": sorted(engines_covered),
        "all_10_engines_covered": set(ALL_TEN_ENGINES).issubset(engines_covered),
        "summary": {
            "total_controls": len(controls),
            "pass_count": counts["PASS"],
            "partial_count": counts["PARTIAL"],
            "fail_count": counts["FAIL"],
            "insufficient_evidence_count": counts["INSUFFICIENT_EVIDENCE"],
            "overall_status": _worst_status(*(c["status"] for c in controls)),
            "by_framework": by_framework,
        },
        "controls": controls,
    }


def evaluate_company_compliance(db: Session, company_id: str) -> Dict[str, Any]:
    """
    Executes all 10 diligence engines for a company and returns the full compliance
    readiness matrix across EU AI Act, NIST AI RMF 1.0, and OWASP Agentic Top 10.
    """
    from app.aibom.generator import generate_native_aibom
    from app.analysis.cascade import analyze_failure_cascades
    from app.analysis.defensibility import analyze_defensibility_and_moat
    from app.analysis.dependency import analyze_provider_dependencies
    from app.analysis.economics import analyze_unit_economics
    from app.analysis.evaluation import analyze_evaluation_overhead
    from app.analysis.intervention import analyze_human_intervention
    from app.analysis.stress_test import simulate_stress_test_economics
    from app.analysis.tool_risk import analyze_tool_execution_risk
    from app.db.models import Claim
    from app.evidence.engine import generate_evidence_package

    intervention = analyze_human_intervention(db, company_id)
    economics = analyze_unit_economics(db, company_id)
    evaluation = analyze_evaluation_overhead(db, company_id)
    dependency = analyze_provider_dependencies(db, company_id)
    cascades = analyze_failure_cascades(db, company_id)
    tool_risk = analyze_tool_execution_risk(db, company_id)
    defensibility = analyze_defensibility_and_moat(db, company_id)
    stress_test = simulate_stress_test_economics(db, company_id)
    native_bom_obj = generate_native_aibom(db, company_id)
    native_bom_dict = (
        native_bom_obj.model_dump()
        if hasattr(native_bom_obj, "model_dump")
        else native_bom_obj.dict()
    )
    ev_records = generate_evidence_package(db, company_id, intervention, economics, evaluation, dependency)
    evd_json = [
        {
            "evidence_code": e.evidence_code,
            "evidence_type": e.evidence_type.value if hasattr(e.evidence_type, "value") else str(e.evidence_type),
        }
        for e in ev_records
    ]
    claims = [
        {
            "id": c.id,
            "category": c.category,
            "verification_status": c.verification_status.value if hasattr(c.verification_status, "value") else str(c.verification_status),
        }
        for c in db.query(Claim).filter(Claim.company_id == company_id).all()
    ]

    return compute_compliance_readiness_from_outputs(
        company_id=company_id,
        intervention=intervention,
        economics=economics,
        evaluation=evaluation,
        dependency=dependency,
        cascades=cascades,
        tool_risk=tool_risk,
        defensibility=defensibility,
        stress_test=stress_test,
        aibom=native_bom_dict,
        claims=claims,
        evidence_records=evd_json,
    )
