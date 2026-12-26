"""
Declarative Claim-as-Code DSL & Evaluator (Step 6).

Supports YAML and JSON claim specifications defining quantitative and security
thresholds:
  - autonomy.lower_bound / autonomy.upper_bound
  - economics.cpt_upper_bound
  - resilience.hhi_provider_index / resilience.cascade_multiplier_max
  - security.max_tool_risk_tier / security.max_unconstrained_write_tools
  - custom claims/rules array

Preserves strict epistemic invariants:
Absence of evidence widens bounds / produces INCONCLUSIVE (INSUFFICIENT_EVIDENCE)
or PARTIAL (PARTIALLY_VERIFIED) — never silently coerces to VERIFIED.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Dict, List, Optional, Tuple
import yaml
from sqlalchemy.orm import Session

from app.analysis.cascade import analyze_failure_cascades
from app.analysis.tool_risk import analyze_tool_execution_risk
from app.epistemic.claims import ClaimDimension, ClaimSchema, ComparisonOperator
from app.epistemic.tags import (
    ConfidenceBounds,
    EpistemicTag,
    EpistemicValue,
    TrustLevel,
    VerificationVerdict,
)
from app.evidence.claim_matrix import (
    ClaimVerificationMatrixEntry,
    EvidenceReference,
    evaluate_single_claim,
)
from app.projects.service import get_project_by_id_or_company

RISK_TIER_ORDINALS: Dict[str, float] = {
    "LOW": 1.0,
    "MODERATE": 2.0,
    "MEDIUM": 2.0,
    "ELEVATED": 3.0,
    "HIGH": 3.0,
    "CRITICAL": 4.0,
}


class ClaimSpecValidationError(ValueError):
    """Raised when a Claim-as-Code YAML or JSON specification is malformed."""


@dataclass
class ClaimDSLRule:
    """Normalized rule compiled from Claim-as-Code YAML/JSON."""

    schema: ClaimSchema
    metric_key: str
    disable_tolerance: bool = False


@dataclass
class ParsedClaimSpec:
    """Validated Claim-as-Code specification ready for deterministic evaluation."""

    spec_version: str
    target_name: Optional[str]
    spec_format: str
    spec_sha256: str
    min_sample_size: int
    rules: List[ClaimDSLRule] = field(default_factory=list)


def _as_float(val: Any, field_name: str) -> float:
    if isinstance(val, bool) or val is None:
        raise ClaimSpecValidationError(f"Field '{field_name}' must be numeric, got {val!r}.")
    try:
        return float(val)
    except (TypeError, ValueError) as exc:
        raise ClaimSpecValidationError(f"Field '{field_name}' must be numeric, got {val!r}.") from exc


def _parse_trust_level(val: Any, default: TrustLevel = TrustLevel.T1) -> TrustLevel:
    if val is None:
        return default
    try:
        return TrustLevel(str(val).strip().upper())
    except ValueError as exc:
        raise ClaimSpecValidationError(f"Unsupported trust_minimum '{val}'. Expected T0, T1, T2, or T3.") from exc


def parse_claim_spec(raw_spec: Any, spec_format: Optional[str] = None) -> ParsedClaimSpec:
    """
    Parses and validates a YAML string, JSON string, or already-parsed dictionary
    into a normalized `ParsedClaimSpec`.
    """
    detected_format = (spec_format or "").strip().lower() or "json"

    if isinstance(raw_spec, dict):
        data = raw_spec
        raw_bytes = json.dumps(raw_spec, sort_keys=True, default=str).encode("utf-8")
        if not spec_format:
            detected_format = "json"
    elif isinstance(raw_spec, str):
        text = raw_spec.strip()
        if not text:
            raise ClaimSpecValidationError("Claim-as-Code specification cannot be empty.")
        raw_bytes = raw_spec.encode("utf-8")
        if detected_format == "json" or (not spec_format and (text.startswith("{") or text.startswith("["))):
            try:
                data = json.loads(text)
                detected_format = "json"
            except json.JSONDecodeError as exc:
                if spec_format == "json":
                    raise ClaimSpecValidationError(f"Malformed JSON claim specification: {exc}") from exc
                data = None
        else:
            data = None

        if data is None:
            try:
                data = yaml.safe_load(text)
                detected_format = "yaml"
            except yaml.YAMLError as exc:
                raise ClaimSpecValidationError(f"Malformed YAML claim specification: {exc}") from exc
    else:
        raise ClaimSpecValidationError("Claim-as-Code payload must be a YAML/JSON string or JSON object.")

    if not isinstance(data, dict):
        raise ClaimSpecValidationError("Claim-as-Code root must be a mapping/object.")

    spec_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    spec_version = str(data.get("version", "1.0"))
    target_name = data.get("target") or data.get("target_name")
    min_sample_size = int(data.get("min_sample_size", 15))
    if min_sample_size < 1:
        raise ClaimSpecValidationError("Field 'min_sample_size' must be >= 1.")

    claims_block = data.get("claims") if "claims" in data else data.get("rules")
    if claims_block is None:
        # Allow top-level section keys when 'claims' wrapper is omitted
        section_keys = {"autonomy", "economics", "resilience", "security"}
        if any(k in data for k in section_keys):
            claims_block = {k: data[k] for k in section_keys if k in data}
        else:
            raise ClaimSpecValidationError("Claim specification must include 'claims' (mapping or list).")

    rules: List[ClaimDSLRule] = []

    # Format A: Structured Domain Mapping (`autonomy`, `economics`, `resilience`, `security`)
    if isinstance(claims_block, dict):
        supported_sections = {"autonomy", "economics", "resilience", "security"}
        unknown_sections = set(claims_block.keys()) - supported_sections
        if unknown_sections:
            raise ClaimSpecValidationError(
                f"Unknown Claim-as-Code sections: {sorted(unknown_sections)}."
            )

        # 1. Autonomy
        auto = claims_block.get("autonomy")
        if auto is not None:
            if not isinstance(auto, dict):
                raise ClaimSpecValidationError("'claims.autonomy' must be an object.")
            tol = _as_float(auto.get("tolerance_pct", 5.0), "claims.autonomy.tolerance_pct")
            tmin = _parse_trust_level(auto.get("trust_minimum"), TrustLevel.T1)
            src = str(auto.get("source", "Claim-as-Code DSL (autonomy)"))
            lb = auto.get("lower_bound")
            ub = auto.get("upper_bound")
            if lb is None and ub is None:
                raise ClaimSpecValidationError("'claims.autonomy' must define lower_bound or upper_bound.")
            if lb is not None and ub is not None and _as_float(lb, "lower_bound") > _as_float(ub, "upper_bound"):
                raise ClaimSpecValidationError("'claims.autonomy.lower_bound' cannot exceed 'upper_bound'.")
            if lb is not None:
                lb_val = _as_float(lb, "claims.autonomy.lower_bound")
                rules.append(
                    ClaimDSLRule(
                        metric_key="autonomy",
                        schema=ClaimSchema(
                            claim_id="DSL-AUTONOMY-LOWER",
                            dimension=ClaimDimension.AUTONOMY,
                            stated_claim_text=f"Measured autonomous execution rate >= {lb_val:.1f}%",
                            target_operator=ComparisonOperator.GREATER_EQUAL,
                            target_value=lb_val,
                            unit="%",
                            evidence_trust_minimum=tmin,
                            source_document=src,
                            tolerance_pct=tol,
                        ),
                    )
                )
            if ub is not None:
                ub_val = _as_float(ub, "claims.autonomy.upper_bound")
                rules.append(
                    ClaimDSLRule(
                        metric_key="autonomy",
                        schema=ClaimSchema(
                            claim_id="DSL-AUTONOMY-UPPER",
                            dimension=ClaimDimension.AUTONOMY,
                            stated_claim_text=f"Measured autonomous execution rate <= {ub_val:.1f}%",
                            target_operator=ComparisonOperator.LESS_EQUAL,
                            target_value=ub_val,
                            unit="%",
                            evidence_trust_minimum=tmin,
                            source_document=src,
                            tolerance_pct=tol,
                        ),
                    )
                )

        # 2. Economics
        econ = claims_block.get("economics")
        if econ is not None:
            if not isinstance(econ, dict):
                raise ClaimSpecValidationError("'claims.economics' must be an object.")
            tol = _as_float(econ.get("tolerance_pct", 5.0), "claims.economics.tolerance_pct")
            tmin = _parse_trust_level(econ.get("trust_minimum"), TrustLevel.T1)
            src = str(econ.get("source", "Claim-as-Code DSL (economics)"))
            cpt_ub = econ.get("cpt_upper_bound")
            if cpt_ub is None:
                raise ClaimSpecValidationError("'claims.economics' must define 'cpt_upper_bound'.")
            cpt_val = _as_float(cpt_ub, "claims.economics.cpt_upper_bound")
            if cpt_val < 0:
                raise ClaimSpecValidationError("'claims.economics.cpt_upper_bound' must be >= 0.")
            rules.append(
                ClaimDSLRule(
                    metric_key="unit_cost",
                    schema=ClaimSchema(
                        claim_id="DSL-ECON-CPT",
                        dimension=ClaimDimension.UNIT_COST,
                        stated_claim_text=f"Cost per completed task <= ${cpt_val:.4f} USD",
                        target_operator=ComparisonOperator.LESS_EQUAL,
                        target_value=cpt_val,
                        unit="USD",
                        evidence_trust_minimum=tmin,
                        source_document=src,
                        tolerance_pct=tol,
                    ),
                )
            )

        # 3. Resilience
        resil = claims_block.get("resilience")
        if resil is not None:
            if not isinstance(resil, dict):
                raise ClaimSpecValidationError("'claims.resilience' must be an object.")
            tol = _as_float(resil.get("tolerance_pct", 5.0), "claims.resilience.tolerance_pct")
            tmin = _parse_trust_level(resil.get("trust_minimum"), TrustLevel.T1)
            src = str(resil.get("source", "Claim-as-Code DSL (resilience)"))
            hhi = resil.get("hhi_provider_index")
            casc = resil.get("cascade_multiplier_max")
            if hhi is None and casc is None:
                raise ClaimSpecValidationError(
                    "'claims.resilience' must define 'hhi_provider_index' or 'cascade_multiplier_max'."
                )
            if hhi is not None:
                hhi_val = _as_float(hhi, "claims.resilience.hhi_provider_index")
                if not (0.0 <= hhi_val <= 10000.0):
                    raise ClaimSpecValidationError("'claims.resilience.hhi_provider_index' must be within [0, 10000].")
                rules.append(
                    ClaimDSLRule(
                        metric_key="provider_concentration",
                        schema=ClaimSchema(
                            claim_id="DSL-RESIL-HHI",
                            dimension=ClaimDimension.PROVIDER_SPREAD,
                            stated_claim_text=f"Provider concentration HHI <= {hhi_val:.0f}",
                            target_operator=ComparisonOperator.LESS_EQUAL,
                            target_value=hhi_val,
                            unit="HHI",
                            evidence_trust_minimum=tmin,
                            source_document=src,
                            tolerance_pct=tol,
                        ),
                    )
                )
            if casc is not None:
                casc_val = _as_float(casc, "claims.resilience.cascade_multiplier_max")
                if casc_val < 1.0:
                    raise ClaimSpecValidationError("'claims.resilience.cascade_multiplier_max' must be >= 1.0.")
                rules.append(
                    ClaimDSLRule(
                        metric_key="cascade_multiplier",
                        schema=ClaimSchema(
                            claim_id="DSL-RESIL-CASCADE",
                            dimension=ClaimDimension.RELIABILITY,
                            stated_claim_text=f"Failure cascade cost multiplier <= {casc_val:.2f}x",
                            target_operator=ComparisonOperator.LESS_EQUAL,
                            target_value=casc_val,
                            unit="x",
                            evidence_trust_minimum=tmin,
                            source_document=src,
                            tolerance_pct=tol,
                        ),
                    )
                )

        # 4. Security
        sec = claims_block.get("security")
        if sec is not None:
            if not isinstance(sec, dict):
                raise ClaimSpecValidationError("'claims.security' must be an object.")
            tmin = _parse_trust_level(sec.get("trust_minimum"), TrustLevel.T1)
            src = str(sec.get("source", "Claim-as-Code DSL (security)"))
            max_tier = sec.get("max_tool_risk_tier")
            max_unconstrained = sec.get("max_unconstrained_write_tools")
            if max_tier is None and max_unconstrained is None:
                raise ClaimSpecValidationError(
                    "'claims.security' must define 'max_tool_risk_tier' or 'max_unconstrained_write_tools'."
                )
            if max_tier is not None:
                tier_key = str(max_tier).strip().upper()
                if tier_key not in RISK_TIER_ORDINALS:
                    raise ClaimSpecValidationError(
                        f"Unsupported max_tool_risk_tier '{max_tier}'. Must be one of LOW, MEDIUM, HIGH, CRITICAL."
                    )
                rules.append(
                    ClaimDSLRule(
                        metric_key="tool_risk_tier",
                        disable_tolerance=True,
                        schema=ClaimSchema(
                            claim_id="DSL-SEC-TOOL-TIER",
                            dimension=ClaimDimension.LEAST_PRIVILEGE,
                            stated_claim_text=f"Maximum observed tool risk tier <= {tier_key}",
                            target_operator=ComparisonOperator.LESS_EQUAL,
                            target_value=RISK_TIER_ORDINALS[tier_key],
                            unit="tier",
                            evidence_trust_minimum=tmin,
                            source_document=src,
                            tolerance_pct=0.0,
                        ),
                    )
                )
            if max_unconstrained is not None:
                uc_val = _as_float(max_unconstrained, "claims.security.max_unconstrained_write_tools")
                if uc_val < 0:
                    raise ClaimSpecValidationError("'claims.security.max_unconstrained_write_tools' must be >= 0.")
                rules.append(
                    ClaimDSLRule(
                        metric_key="unconstrained_write_tools",
                        disable_tolerance=True,
                        schema=ClaimSchema(
                            claim_id="DSL-SEC-UNCONSTRAINED",
                            dimension=ClaimDimension.LEAST_PRIVILEGE,
                            stated_claim_text=f"Unconstrained high-risk tool invocations <= {int(uc_val)}",
                            target_operator=ComparisonOperator.LESS_EQUAL,
                            target_value=uc_val,
                            unit="calls",
                            evidence_trust_minimum=tmin,
                            source_document=src,
                            tolerance_pct=0.0,
                        ),
                    )
                )

    # Format B: Explicit list of claim rule objects
    elif isinstance(claims_block, list):
        for idx, item in enumerate(claims_block):
            if not isinstance(item, dict):
                raise ClaimSpecValidationError(f"Claim entry at index {idx} must be an object.")
            dim_raw = str(item.get("dimension", "")).strip().lower()
            try:
                dim = ClaimDimension(dim_raw)
            except ValueError as exc:
                raise ClaimSpecValidationError(f"Unsupported dimension '{dim_raw}' at index {idx}.") from exc
            op_raw = str(item.get("operator") or item.get("target_operator") or ">=").strip()
            try:
                op = ComparisonOperator(op_raw)
            except ValueError as exc:
                raise ClaimSpecValidationError(f"Unsupported operator '{op_raw}' at index {idx}.") from exc
            target_val = _as_float(item.get("target") if "target" in item else item.get("target_value"), f"claims[{idx}].target")
            rules.append(
                ClaimDSLRule(
                    metric_key=dim.value,
                    schema=ClaimSchema(
                        claim_id=str(item.get("claim_id") or f"DSL-RULE-{idx + 1}"),
                        dimension=dim,
                        stated_claim_text=str(item.get("stated_claim_text") or item.get("description") or f"{dim.value} {op.value} {target_val}"),
                        target_operator=op,
                        target_value=target_val,
                        unit=str(item.get("unit", "")),
                        evidence_trust_minimum=_parse_trust_level(item.get("trust_minimum"), TrustLevel.T1),
                        source_document=str(item.get("source", "Claim-as-Code DSL")),
                        tolerance_pct=_as_float(item.get("tolerance_pct", 5.0), f"claims[{idx}].tolerance_pct"),
                    ),
                )
            )
    else:
        raise ClaimSpecValidationError("'claims' must be an object of domain sections or a list of claim rules.")

    if not rules:
        raise ClaimSpecValidationError("Claim specification declared zero verifiable claim rules.")

    return ParsedClaimSpec(
        spec_version=spec_version,
        target_name=str(target_name) if target_name else None,
        spec_format=detected_format,
        spec_sha256=spec_sha256,
        min_sample_size=min_sample_size,
        rules=rules,
    )


def _map_matrix_verdict_to_dsl(verdict: VerificationVerdict) -> str:
    if verdict == VerificationVerdict.VERIFIED:
        return "VERIFIED"
    if verdict == VerificationVerdict.PARTIALLY_VERIFIED:
        return "PARTIAL"
    if verdict == VerificationVerdict.CONTRADICTED:
        return "CONTRADICTED"
    return "INCONCLUSIVE"


def _evaluate_rule_with_epistemic_guards(
    rule: ClaimDSLRule,
    evidence: Optional[EpistemicValue],
    refs: List[EvidenceReference],
    min_sample_size: int,
) -> Tuple[ClaimVerificationMatrixEntry, str]:
    """
    Evaluates a single DSL rule via `evaluate_single_claim`, tightening epistemic invariants:
    when partial unknowns widen confidence bounds across the threshold boundary, never coerce to VERIFIED.
    """
    entry = evaluate_single_claim(
        claim=rule.schema,
        evidence=evidence,
        evidence_refs=refs,
        min_sample_size=min_sample_size,
    )
    dsl_verdict = _map_matrix_verdict_to_dsl(entry.verification_verdict)

    # Extra epistemic safeguard: if unknown telemetry fraction > 0 widens bounds so worst-case
    # bound breaches target even when point estimate looks compliant, downgrade to PARTIAL / INCONCLUSIVE.
    obs = entry.observed_epistemic_value
    if (
        entry.verification_verdict == VerificationVerdict.CONTRADICTED
        and obs.unknown_fraction > 0
        and obs.bounds is not None
    ):
        pt = obs.bounds.point_estimate
        t = rule.schema.target_value
        op = rule.schema.target_operator
        point_compliant = (pt >= t) if op == ComparisonOperator.GREATER_EQUAL else (pt <= t if op == ComparisonOperator.LESS_EQUAL else False)
        if point_compliant:
            entry.verification_verdict = VerificationVerdict.PARTIALLY_VERIFIED
            entry.verdict_reason = (
                f"Point estimate ({pt:.2f}) appears compliant, but uninstrumented unknowns "
                f"({obs.unknown_fraction * 100:.1f}%) widen bounds to "
                f"[{obs.bounds.lower:.2f}, {obs.bounds.upper:.2f}]; conclusive proof requires lower unknowns."
            )
            dsl_verdict = "PARTIAL"

    return entry, dsl_verdict


def evaluate_claim_spec_for_project(
    db: Session,
    project_identifier: str,
    raw_spec: Any,
    spec_format: Optional[str] = None,
    min_sample_size_override: Optional[int] = None,
    org_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Parses a YAML/JSON Claim-as-Code spec and evaluates all declared thresholds against
    measured runtime telemetry and risk engines for a project.
    """
    from app.reporting.service import assemble_company_evidence

    project = get_project_by_id_or_company(db, project_identifier, org_id=org_id)
    if not project:
        raise ValueError(f"Project '{project_identifier}' not found.")

    parsed = parse_claim_spec(raw_spec, spec_format=spec_format)
    effective_min_samples = min_sample_size_override or parsed.min_sample_size
    company_id = project.company_id

    evidence_by_dim, scope, trace_hashes, metrics = assemble_company_evidence(db, company_id)
    total_traces = int(scope.get("total_traces_analyzed", 0))

    # Gather Cascade & Tool Risk signals with strict empty-telemetry checks
    cascade_res = analyze_failure_cascades(db, company_id)
    tool_risk_res = analyze_tool_execution_risk(db, company_id)

    evidence_pool: Dict[str, Optional[EpistemicValue]] = dict(evidence_by_dim)
    if total_traces == 0:
        # Preserve epistemic rule: zero telemetry => None / sample_size 0 => INCONCLUSIVE across ALL dimensions
        evidence_pool = {k: None for k in evidence_by_dim}
        evidence_pool["cascade_multiplier"] = None
        evidence_pool["tool_risk_tier"] = None
        evidence_pool["unconstrained_write_tools"] = None
    else:
        casc_mult = float(cascade_res.get("avg_cost_multiplier_on_failure", 1.0))
        evidence_pool["cascade_multiplier"] = EpistemicValue(
            value=casc_mult,
            tag=EpistemicTag.CALCULATED,
            trust_level=TrustLevel.T1,
            bounds=ConfidenceBounds(lower=casc_mult, point_estimate=casc_mult, upper=casc_mult),
            sample_size=total_traces,
            unknown_fraction=0.0,
            notes=f"Failure cascades observed in {cascade_res.get('traces_with_cascades', 0)}/{total_traces} traces.",
        )

        risk_label = str(tool_risk_res.get("risk_level", "LOW")).upper()
        tier_score = RISK_TIER_ORDINALS.get(risk_label, 1.0)
        evidence_pool["tool_risk_tier"] = EpistemicValue(
            value=tier_score,
            tag=EpistemicTag.CALCULATED,
            trust_level=TrustLevel.T1,
            bounds=ConfidenceBounds(lower=tier_score, point_estimate=tier_score, upper=tier_score),
            sample_size=total_traces,
            unknown_fraction=0.0,
            notes=f"Tool risk classification: {risk_label} (score {tool_risk_res.get('tool_risk_score', 0)}/100).",
        )

        unconstrained_calls = float(tool_risk_res.get("unconstrained_execution_traces_count", 0))
        evidence_pool["unconstrained_write_tools"] = EpistemicValue(
            value=unconstrained_calls,
            tag=EpistemicTag.OBSERVED,
            trust_level=TrustLevel.T1,
            bounds=ConfidenceBounds(lower=unconstrained_calls, point_estimate=unconstrained_calls, upper=unconstrained_calls),
            sample_size=total_traces,
            unknown_fraction=0.0,
            notes=f"{int(unconstrained_calls)} unconstrained CRITICAL/HIGH tool execution traces detected.",
        )

    from app.db.models import CostStatus, Span, Trace

    trace_ids = [t.id for t in db.query(Trace.id).filter(Trace.company_id == company_id).limit(20).all()]
    if total_traces > 0:
        total_span_rows = (
            db.query(Span)
            .join(Trace, Span.trace_id == Trace.id)
            .filter(Trace.company_id == company_id)
            .all()
        )
        unk_cost_cnt = sum(1 for sp in total_span_rows if sp.cost_status != CostStatus.MEASURED)
        if total_span_rows and unk_cost_cnt > 0 and evidence_pool.get("unit_cost") is not None:
            orig_cpt = evidence_pool["unit_cost"]
            unk_frac = unk_cost_cnt / float(len(total_span_rows))
            pt_val = float(orig_cpt.value or 0.0)
            evidence_pool["unit_cost"] = EpistemicValue(
                value=orig_cpt.value,
                tag=EpistemicTag.INFERRED,
                trust_level=orig_cpt.trust_level,
                bounds=ConfidenceBounds(
                    lower=pt_val,
                    point_estimate=pt_val,
                    upper=pt_val / max(1e-6, 1.0 - unk_frac) if unk_frac < 1.0 else pt_val * 2.0,
                ),
                sample_size=orig_cpt.sample_size,
                unknown_fraction=unk_frac,
                notes=f"{unk_cost_cnt}/{len(total_span_rows)} spans have unpriced UNKNOWN cost; upper bound widened.",
            )
            evidence_pool["unit_economics"] = evidence_pool["unit_cost"]
    refs = [
        EvidenceReference(
            artifact_name="telemetry_provenance",
            artifact_sha256=trace_hashes[0] if trace_hashes else "none",
            trace_ids=trace_ids,
        )
    ]

    counts = {"VERIFIED": 0, "PARTIAL": 0, "CONTRADICTED": 0, "INCONCLUSIVE": 0}
    evaluated_results: List[Dict[str, Any]] = []

    for rule in parsed.rules:
        ev = evidence_pool.get(rule.metric_key)
        entry, dsl_verdict = _evaluate_rule_with_epistemic_guards(
            rule=rule,
            evidence=ev,
            refs=refs,
            min_sample_size=effective_min_samples,
        )
        counts[dsl_verdict] = counts.get(dsl_verdict, 0) + 1
        entry_dict = entry.to_dict()
        entry_dict["verdict"] = dsl_verdict
        entry_dict["matrix_verdict"] = entry.verification_verdict.value
        entry_dict["metric_key"] = rule.metric_key
        evaluated_results.append(entry_dict)

    if counts["CONTRADICTED"] > 0:
        overall = "FAIL"
    elif counts["INCONCLUSIVE"] > 0 or counts["PARTIAL"] > 0:
        overall = "CONDITIONAL"
    else:
        overall = "PASS"

    return {
        "project_id": project.id,
        "company_id": company_id,
        "spec_version": parsed.spec_version,
        "spec_format": parsed.spec_format,
        "spec_sha256": parsed.spec_sha256,
        "min_sample_size": effective_min_samples,
        "scope": scope,
        "summary": {
            "total_claims": len(evaluated_results),
            "verified": counts["VERIFIED"],
            "partial": counts["PARTIAL"],
            "contradicted": counts["CONTRADICTED"],
            "inconclusive": counts["INCONCLUSIVE"],
            "overall_verdict": overall,
        },
        "results": evaluated_results,
    }
