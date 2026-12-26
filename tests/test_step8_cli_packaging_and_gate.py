"""
Step 8 Verification Suite:
- PEP 621 `pyproject.toml` metadata (`agd = "cli:main"`) & CLI invocation
- `agd gate` Claim-as-Code CI gate: PASS (`exit 0`), FAIL (`exit 1`), CONDITIONAL / INCONCLUSIVE
  (`--fail-on fail` vs `--fail-on conditional`), and Markdown/JSON formatting with CPT & tool blast-radius diffs
- `.github/actions/diligence-gate/action.yml` YAML validity & input/output contracts
"""

import json
import os
import tomllib
import yaml

from click.testing import CliRunner

from cli import cli


def _make_traces_file(path, *, count: int = 20, model: str = "gpt-4o", cost_prompt: int = 100, with_shell_tool: bool = False):
    """Writes valid OTLP HTTP/JSON traces array cleanly."""
    traces = []
    for i in range(count):
        tid = f"{i + 1:032x}"
        spans = [
            {
                "traceId": tid,
                "spanId": f"{i + 1:016x}",
                "name": "openai.chat",
                "kind": "llm",
                "startTimeUnixNano": 1700000000000000000 + i * 5000000000,
                "endTimeUnixNano": 1700000001000000000 + i * 5000000000,
                "attributes": [
                    {"key": "gen_ai.system", "value": {"stringValue": "openai"}},
                    {"key": "gen_ai.request.model", "value": {"stringValue": model}},
                    {"key": "gen_ai.usage.input_tokens", "value": {"intValue": cost_prompt}},
                    {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 50}},
                ],
            }
        ]
        if with_shell_tool:
            spans.append(
                {
                    "traceId": tid,
                    "spanId": f"{1000 + i:016x}",
                    "name": "bash_shell_exec",
                    "kind": "tool",
                    "startTimeUnixNano": 1700000001000000000 + i * 5000000000,
                    "endTimeUnixNano": 1700000002000000000 + i * 5000000000,
                    "attributes": [
                        {"key": "gen_ai.tool.name", "value": {"stringValue": "bash_shell_exec"}},
                    ],
                }
            )
        traces.append(
            {
                "resourceSpans": [
                    {
                        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "gate-agent"}}]},
                        "scopeSpans": [{"spans": spans}],
                    }
                ]
            }
        )
    path.write_text(json.dumps(traces), encoding="utf-8")
    return str(path)


def test_agd_gate_pass_fail_conditional_and_baseline_diffs(tmp_path):
    """
    Tests `agd gate` across PASS (exit 0), FAIL (exit 1), CONDITIONAL (`--fail-on`),
    and Markdown/JSON PR summary formatting with CPT and tool blast-radius diffs.
    """
    baseline_traces = _make_traces_file(tmp_path / "baseline.json", count=20, cost_prompt=100, with_shell_tool=False)
    passing_traces = _make_traces_file(tmp_path / "passing.json", count=20, cost_prompt=120, with_shell_tool=False)
    risky_traces = _make_traces_file(tmp_path / "risky.json", count=20, cost_prompt=2000, with_shell_tool=True)
    small_traces = _make_traces_file(tmp_path / "small.json", count=4, cost_prompt=100, with_shell_tool=False)

    claims_yaml = tmp_path / "claims.yaml"
    claims_yaml.write_text(
        """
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
""",
        encoding="utf-8",
    )

    runner = CliRunner()

    # 1. Passing candidate -> exit 0, JSON & Markdown PASS
    res_pass = runner.invoke(
        cli,
        ["gate", "--traces", passing_traces, "--claims", str(claims_yaml), "--format", "json"],
    )
    assert res_pass.exit_code == 0, res_pass.output
    pass_json = json.loads(res_pass.output)
    assert pass_json["overall_verdict"] == "PASS"
    assert pass_json["passed"] is True

    # 2. Breached candidate with baseline diff -> exit 1, CPT delta + blast radius diff reported
    res_fail_json = runner.invoke(
        cli,
        [
            "gate",
            "--traces",
            risky_traces,
            "--baseline",
            baseline_traces,
            "--claims",
            str(claims_yaml),
            "--format",
            "json",
        ],
    )
    assert res_fail_json.exit_code == 1, res_fail_json.output
    fail_json = json.loads(res_fail_json.output)
    assert fail_json["overall_verdict"] == "FAIL"
    assert fail_json["passed"] is False
    diff = fail_json["baseline_diff"]
    assert diff["cpt_delta_usd"] > 0
    assert diff["unconstrained_write_tools_delta"] > 0
    assert "bash_shell_exec" in diff["new_high_risk_tools"]

    res_fail_md = runner.invoke(
        cli,
        [
            "gate",
            "--traces",
            risky_traces,
            "--baseline",
            baseline_traces,
            "--claims",
            str(claims_yaml),
            "--format",
            "markdown",
        ],
    )
    assert res_fail_md.exit_code == 1
    assert "## Agentic Diligence Gate — Verdict: **FAIL**" in res_fail_md.output
    assert "Cost Per Task (CPT)" in res_fail_md.output
    assert "Unconstrained High-Risk Tools" in res_fail_md.output
    assert "bash_shell_exec" in res_fail_md.output

    # 3. Low-sample Conditional/Inconclusive behavior:
    # `--fail-on fail` permits CONDITIONAL (exit 0), `--fail-on conditional` blocks it (exit 1)
    res_cond_allow = runner.invoke(
        cli,
        [
            "gate",
            "--traces",
            small_traces,
            "--claims",
            str(claims_yaml),
            "--format",
            "json",
            "--fail-on",
            "fail",
        ],
    )
    assert res_cond_allow.exit_code == 0, res_cond_allow.output
    assert json.loads(res_cond_allow.output)["overall_verdict"] == "CONDITIONAL"

    res_cond_block = runner.invoke(
        cli,
        [
            "gate",
            "--traces",
            small_traces,
            "--claims",
            str(claims_yaml),
            "--format",
            "markdown",
            "--fail-on",
            "conditional",
        ],
    )
    assert res_cond_block.exit_code == 1
    assert "## Agentic Diligence Gate — Verdict: **CONDITIONAL**" in res_cond_block.output


def test_pyproject_packaging_and_github_action_yaml_valid():
    """Validates pyproject.toml console script & .github/actions/diligence-gate/action.yml contract."""
    root = os.path.dirname(os.path.dirname(__file__))

    with open(os.path.join(root, "pyproject.toml"), "rb") as f:
        pyproject = tomllib.load(f)
    assert pyproject["project"]["name"] == "agentic-diligence"
    assert pyproject["project"]["scripts"]["agd"] == "cli:main"

    action_path = os.path.join(root, ".github", "actions", "diligence-gate", "action.yml")
    assert os.path.exists(action_path)
    with open(action_path, "r", encoding="utf-8") as f:
        action = yaml.safe_load(f)

    assert action["runs"]["using"] == "composite"
    for inp in ("traces-path", "claims-path", "baseline-path", "fail-on", "post-pr-comment"):
        assert inp in action["inputs"], f"Missing required action input '{inp}'"
    assert "verdict" in action["outputs"]
    assert "report-markdown" in action["outputs"]
