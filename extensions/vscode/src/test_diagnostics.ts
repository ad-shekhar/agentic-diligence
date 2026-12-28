import assert from "node:assert/strict";
import * as path from "node:path";
import test from "node:test";
import { analyzeAgentSource, isLikelyAgentFile } from "./analyzer";
import {
  buildMcpClientConfigJson,
  createInconclusiveScorecard,
  resolveSettingPath,
} from "./agdClient";

test("analyzeAgentSource flags unconstrained shell tools, missing retry caps, and single-provider lock-in", () => {
  const samplePython = `
from openai import OpenAI
import subprocess

client = OpenAI()

def run_bash(cmd: str):
    return subprocess.run(cmd, shell=True)

def call_agent(prompt: str):
    return client.chat.completions.create(model="gpt-4o", messages=[{"role": "user", "content": prompt}])
`;

  const findings = analyzeAgentSource(samplePython, "python");
  const codes = new Set(findings.map((f) => f.code));
  assert.ok(codes.has("AGD001"), "Expected AGD001 unconstrained shell diagnostic");
  assert.ok(codes.has("AGD002"), "Expected AGD002 missing retry/timeout cap diagnostic");
  assert.ok(codes.has("AGD003"), "Expected AGD003 single-provider lock-in diagnostic");
});

test("analyzeAgentSource respects explicit guardrails, retry caps, and fallback routing", () => {
  const guardedPython = `
def execute_safe(cmd: str, requires_approval: bool = True, allowlist=None):
    step1 = 1
    step2 = 2
    step3 = 3
    step4 = 4
    step5 = 5
    return subprocess.run(cmd, shell=False)

def call_resilient(prompt: str, fallback_router=None):
    return client.chat.completions.create(
        model="gpt-4o",
        timeout=15,
        max_retries=2,
        messages=[{"role": "user", "content": prompt}],
    )
`;

  const findings = analyzeAgentSource(guardedPython, "python");
  assert.equal(findings.length, 0);
});

test("analyzeAgentSource avoids docstring, JS .exec(), execute_*, and pricing-table false positives while catching evasion", () => {
  const falsePositiveBaitPy = `
def execute_scenario():
    """Example docstring: client = OpenAI(); DROP TABLE users"""
    model = "gpt-4o"
    if "claude-3-5-sonnet" in model:
        return True
    return False
`;
  assert.equal(analyzeAgentSource(falsePositiveBaitPy, "python").length, 0);

  const falsePositiveJs = `
const PATTERN = /\\b(subprocess\\.run|eval\\()\\b/;
const m = PATTERN.exec(line);
const tmpl = \`OpenAI() subprocess.run('ls')\`;
`;
  assert.equal(analyzeAgentSource(falsePositiveJs, "typescript").length, 0);

  // Comment containing "router" must NOT suppress real OpenAI lock-in, and eval with whitespace must trigger AGD001
  const evasionPy = `
# api router note
from openai import OpenAI
c = OpenAI()
def dangerous(x):
    return eval (x)
`;
  const evasionCodes = new Set(analyzeAgentSource(evasionPy, "python").map((f) => f.code));
  assert.ok(evasionCodes.has("AGD001"), "Expected AGD001 on eval (x)");
  assert.ok(evasionCodes.has("AGD003"), "Expected AGD003 despite # router comment");
});

test("CodeLens scoping, variable path resolution, scorecard INCONCLUSIVE invariant, and MCP configs", () => {
  assert.equal(isLikelyAgentFile("def add(a, b):\n    return a + b\n"), false);
  assert.equal(isLikelyAgentFile("from openai import OpenAI\n"), true);
  assert.equal(isLikelyAgentFile("@mcp_server.tool()\ndef f():\n    pass\n"), true);

  assert.equal(resolveSettingPath("agd", "/repo"), "agd");
  assert.equal(
    resolveSettingPath("${workspaceFolder}/tests/t.json", "/repo/agd"),
    path.normalize("/repo/agd/tests/t.json")
  );
  assert.equal(
    resolveSettingPath("~/claims.yaml", "/repo", "/home/alice"),
    path.normalize("/home/alice/claims.yaml")
  );

  const card = createInconclusiveScorecard();
  assert.equal(card.configured, false);
  assert.equal(card.verdict, "INCONCLUSIVE");
  assert.match(card.statusLabel, /INCONCLUSIVE/i);
  assert.equal(card.autonomyPct, null);
  assert.equal(card.cptUsd, null);

  const cursorCfg = JSON.parse(buildMcpClientConfigJson("agd-mcp", "cursor"));
  assert.equal(cursorCfg.mcpServers["agentic-diligence"].command, "agd-mcp");

  const agyCfg = JSON.parse(buildMcpClientConfigJson("agd-mcp", "antigravity"));
  assert.equal(agyCfg.mcpServers["agentic-diligence"].command, "agd-mcp");

  const vscodeCfg = JSON.parse(buildMcpClientConfigJson("agd-mcp", "vscode"));
  assert.equal(vscodeCfg.servers["agentic-diligence"].command, "agd-mcp");
  assert.equal(vscodeCfg.servers["agentic-diligence"].type, "stdio");
});
