import assert from "node:assert/strict";
import test from "node:test";
import { analyzeAgentSource } from "./analyzer";
import { buildMcpClientConfigJson, createInconclusiveScorecard } from "./agdClient";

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

test("default scorecard preserves INCONCLUSIVE invariant and MCP configs render cleanly", () => {
  const card = createInconclusiveScorecard();
  assert.equal(card.configured, false);
  assert.equal(card.verdict, "INCONCLUSIVE");
  assert.match(card.statusLabel, /INCONCLUSIVE/i);
  assert.equal(card.autonomyPct, null);
  assert.equal(card.cptUsd, null);

  const cursorCfg = JSON.parse(buildMcpClientConfigJson("agd-mcp", "cursor"));
  assert.equal(cursorCfg.mcpServers["agentic-diligence"].command, "agd-mcp");

  const vscodeCfg = JSON.parse(buildMcpClientConfigJson("agd-mcp", "vscode"));
  assert.equal(vscodeCfg.servers["agentic-diligence"].command, "agd-mcp");
  assert.equal(vscodeCfg.servers["agentic-diligence"].type, "stdio");
});
