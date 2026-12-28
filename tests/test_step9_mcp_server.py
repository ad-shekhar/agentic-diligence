"""
Step 9 Verification Suite (`agd-mcp`):
- MCP FastMCP tool registry metadata (`agd_verify_claims`, `agd_audit_tool_risk`,
  `agd_estimate_cpt`, `agd_generate_aibom`, `agd_explain_verdict`)
- Epistemic safety on empty traces and CostStatus.UNKNOWN unpriced models
- Pre-redaction raw SHA-256 anchoring + zero secret/PII leakage across MCP responses
- Path traversal security boundary enforcement & `agd-mcp --help` CLI entrypoint
"""

import asyncio
import hashlib
import json
import os

from click.testing import CliRunner
import pytest

from app.mcp.server import main as mcp_cli_main, mcp_server
from app.mcp.tools import (
    agd_audit_tool_risk,
    agd_estimate_cpt,
    agd_explain_verdict,
    agd_generate_aibom,
    agd_verify_claims,
)


def _sample_traces_with_secret(count: int = 16, model: str = "gpt-4o", with_tool: bool = True):
    secret_key = "sk-" + "proj-" + ("SecretKeyToken9876543210" * 2)
    pii_email = "mcp.audit@target-ai.example"
    traces = []
    for i in range(count):
        tid = f"{i + 1:032x}"
        spans = [
            {
                "traceId": tid,
                "spanId": f"{i + 1:016x}",
                "name": "openai.chat",
                "kind": "llm",
                "startTimeUnixNano": 1700000000000000000 + i * 2000000000,
                "endTimeUnixNano": 1700000001000000000 + i * 2000000000,
                "attributes": [
                    {"key": "gen_ai.system", "value": {"stringValue": "openai" if model != "mystery-unpriced-7b" else "custom_unpriced"}},
                    {"key": "gen_ai.request.model", "value": {"stringValue": model}},
                    {"key": "gen_ai.usage.input_tokens", "value": {"intValue": 200}},
                    {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 50}},
                    {"key": "gen_ai.prompt", "value": {"stringValue": f"Email {pii_email} using {secret_key}"}},
                ],
            }
        ]
        if with_tool:
            spans.append(
                {
                    "traceId": tid,
                    "spanId": f"{2000 + i:016x}",
                    "name": "bash_shell_exec",
                    "kind": "tool",
                    "startTimeUnixNano": 1700000001000000000 + i * 2000000000,
                    "endTimeUnixNano": 1700000002000000000 + i * 2000000000,
                    "attributes": [{"key": "gen_ai.tool.name", "value": {"stringValue": "bash_shell_exec"}}],
                }
            )
        traces.append(
            {
                "resourceSpans": [
                    {
                        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "mcp-test-agent"}}]},
                        "scopeSpans": [{"spans": spans}],
                    }
                ]
            }
        )
    return json.dumps(traces), [secret_key, pii_email]


def test_mcp_tool_registry_and_cli_entrypoint():
    """Verifies FastMCP registers the exact 5 tools with schemas and `agd-mcp --help` runs."""
    tools = asyncio.run(mcp_server.list_tools())
    by_name = {t.name: t for t in tools}

    expected = {
        "agd_verify_claims",
        "agd_audit_tool_risk",
        "agd_estimate_cpt",
        "agd_generate_aibom",
        "agd_explain_verdict",
    }
    assert expected.issubset(set(by_name.keys()))
    for name in expected:
        assert by_name[name].description
        assert "properties" in by_name[name].inputSchema

    res = CliRunner().invoke(mcp_cli_main, ["--help"])
    assert res.exit_code == 0, res.output
    assert "--transport" in res.output
    assert "streamable-http" in res.output


def test_mcp_tools_end_to_end_epistemic_safety_and_redaction(tmp_path):
    """Tests all 5 MCP tools for schema validity, epistemic bounds, secret scrubbing, and path safety."""
    traces_str, raw_secrets = _sample_traces_with_secret(count=16, model="gpt-4o", with_tool=True)
    trace_file = tmp_path / "traces.json"
    trace_file.write_text(traces_str, encoding="utf-8")
    expected_sha = hashlib.sha256(traces_str.encode("utf-8")).hexdigest()

    claims_yaml = """
version: "1.0"
min_sample_size: 15
claims:
  autonomy:
    lower_bound: 80.0
  economics:
    cpt_upper_bound: 0.05
  security:
    max_tool_risk_tier: MEDIUM
    max_unconstrained_write_tools: 0
"""

    # 1. agd_verify_claims (from file + raw secret redaction + raw pre-redaction SHA-256)
    v_res = agd_verify_claims(str(trace_file), claims_yaml)
    assert v_res["raw_payload_sha256"] == expected_sha
    assert v_res["redaction_summary"]["redacted_field_count"] > 0
    assert v_res["summary"]["overall_verdict"] == "FAIL"  # bash_shell_exec breaches security tier
    v_json_txt = json.dumps(v_res)
    for sec in raw_secrets:
        assert sec not in v_json_txt

    # Empty telemetry => strictly INCONCLUSIVE (never VERIFIED)
    empty_res = agd_verify_claims('{"spans": []}', claims_yaml)
    assert empty_res["summary"]["verified"] == 0
    assert empty_res["summary"]["inconclusive"] == empty_res["summary"]["total_claims"]

    # 2. agd_audit_tool_risk (both static tool defs and runtime traces)
    static_defs = json.dumps({
        "tools": [
            {"name": "bash_shell_exec", "description": "Run shell commands", "requires_approval": False},
            {"name": "db_write_sql", "description": "Mutate DB records", "requires_approval": False},
            {"name": "search_docs", "description": "Read-only search"},
        ]
    })
    static_audit = agd_audit_tool_risk(static_defs)
    assert static_audit["analysis_mode"] == "static_tool_definitions"
    assert static_audit["trust_level"] == "T0"
    assert set(static_audit["unconstrained_tools"]) == {"bash_shell_exec", "db_write_sql"}

    runtime_audit = agd_audit_tool_risk(str(trace_file))
    assert runtime_audit["analysis_mode"] == "runtime_telemetry"
    assert runtime_audit["raw_payload_sha256"] == expected_sha
    assert "bash_shell_exec" in runtime_audit["unconstrained_high_risk_tools"]

    # 3. agd_estimate_cpt (measured priced LLM traces + CostStatus.UNKNOWN unpriced flag)
    priced_traces, _ = _sample_traces_with_secret(count=4, model="gpt-4o", with_tool=False)
    expected_priced_sha = hashlib.sha256(priced_traces.encode("utf-8")).hexdigest()
    cpt_measured = agd_estimate_cpt(priced_traces)
    assert cpt_measured["raw_payload_sha256"] == expected_priced_sha
    assert cpt_measured["overall_cost_status"] == "MEASURED"
    assert cpt_measured["cost_per_task_usd"] > 0
    assert cpt_measured["token_breakdown"]["total_tokens"] > 0
    assert cpt_measured["unknown_cost_spans_count"] == 0

    unpriced_traces, _ = _sample_traces_with_secret(count=4, model="mystery-unpriced-7b", with_tool=False)
    cpt_unknown = agd_estimate_cpt(unpriced_traces)
    assert cpt_unknown["overall_cost_status"] == "UNKNOWN"
    assert cpt_unknown["unknown_cost_spans_count"] == 4
    assert any("CostStatus.UNKNOWN" in n for n in cpt_unknown["epistemic_notes"])

    # 4. agd_generate_aibom (both CycloneDX 1.6 and SPDX 3.0.1)
    bom_both = agd_generate_aibom(str(trace_file), format="both")
    assert bom_both["raw_payload_sha256"] == expected_sha
    assert bom_both["cyclonedx_valid"] is True
    assert bom_both["cyclonedx"]["bomFormat"] == "CycloneDX"
    assert bom_both["spdx"]["@context"] == "https://spdx.org/rdf/3.0.1/spdx-context.jsonld"
    assert bom_both["spdx_component_counts"]["total_components"] == len(bom_both["cyclonedx"]["components"])

    # 5. agd_explain_verdict (Proof & Evidence Graph traversal down to span IDs & hashes)
    exp = agd_explain_verdict(str(trace_file), claims_yaml, claim_id="DSL-SEC-TOOL-TIER")
    assert exp["raw_payload_sha256"] == expected_sha
    assert len(exp["explanations"]) == 1
    first_exp = exp["explanations"][0]
    assert first_exp["claim_id"] == "DSL-SEC-TOOL-TIER"
    assert first_exp["verdict"] == "CONTRADICTED"
    assert len(first_exp["supporting_spans"]) > 0
    assert first_exp["supporting_spans"][0]["trace_provenance_sha256"] == expected_sha
    exp_txt = json.dumps(exp)
    for sec in raw_secrets:
        assert sec not in exp_txt

    with pytest.raises(ValueError, match="not found"):
        agd_explain_verdict(str(trace_file), claims_yaml, claim_id="NONEXISTENT-ID")

    # 6. Path traversal blocked cleanly
    with pytest.raises(ValueError, match="Path traversal"):
        agd_verify_claims("../../etc/passwd.json", claims_yaml)


def test_real_mcp_trace_normalizes_tool_calls_as_observed():
    """Verifies real OTLP MCP tool_call spans classify as span_kind='tool' and register OBSERVED tool risk."""
    mcp_fixture = os.path.join(
        os.path.dirname(__file__), "fixtures", "real_traces", "claude_mcp_real.json"
    )
    risk = agd_audit_tool_risk(mcp_fixture)
    assert risk["analysis_mode"] == "runtime_telemetry"
    assert risk["epistemic_tag"] == "[OBSERVED]"
    assert risk["total_tool_calls"] >= 1
    assert any(item["tool_name"] == "read_file" for item in risk["tool_inventory"])

