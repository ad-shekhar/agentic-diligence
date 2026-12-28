import { execFile } from "child_process";
import * as os from "os";
import * as path from "path";
import { promisify } from "util";
import { AgdConfiguration, CachedScorecard, GateEvaluationOutput } from "./types";

const execFileAsync = promisify(execFile);

export function resolveSettingPath(
  rawPath: string,
  workspaceRoot?: string,
  homeDir?: string
): string {
  const trimmed = (rawPath || "").trim();
  if (!trimmed) {
    return "";
  }

  // Keep bare command names (e.g. "agd", "agd-mcp") untouched for PATH lookup
  if (
    !trimmed.includes("${") &&
    !trimmed.startsWith("~") &&
    !trimmed.includes("/") &&
    !trimmed.includes("\\")
  ) {
    return trimmed;
  }

  let resolved = trimmed;
  if (workspaceRoot) {
    resolved = resolved
      .replace(/\$\{workspaceFolder\}/g, workspaceRoot)
      .replace(/\$\{workspaceRoot\}/g, workspaceRoot);
  }

  if (resolved === "~" || resolved.startsWith("~/") || resolved.startsWith("~\\")) {
    const home = homeDir || os.homedir();
    resolved = path.join(home, resolved.slice(1));
  }

  return path.normalize(resolved);
}

export function createInconclusiveScorecard(): CachedScorecard {
  return {
    configured: false,
    verdict: "INCONCLUSIVE",
    statusLabel: "INCONCLUSIVE — no trace configured",
    autonomyPct: null,
    cptUsd: null,
    hhiScore: null,
    toolRiskScore: null,
    toolRiskLevel: "UNKNOWN",
    unconstrainedTools: null,
    claimsSummary: {
      verified: 0,
      partial: 0,
      contradicted: 0,
      inconclusive: 0,
    },
    rules: [],
    updatedAt: null,
  };
}

export async function runAgdGate(
  config: AgdConfiguration,
  tracesPath: string,
  claimsPath: string,
  cwd?: string
): Promise<CachedScorecard> {
  if (!tracesPath.trim()) {
    return createInconclusiveScorecard();
  }

  const args = [
    "gate",
    "--traces",
    tracesPath,
    "--claims",
    claimsPath,
    "--format",
    "json",
  ];

  let stdout = "";
  try {
    const res = await execFileAsync(config.cliPath || "agd", args, {
      cwd: cwd || path.dirname(tracesPath),
      maxBuffer: 10 * 1024 * 1024,
    });
    stdout = res.stdout;
  } catch (err: unknown) {
    // `agd gate` exits with code 1 when verdict is FAIL while emitting valid JSON on stdout.
    const execErr = err as { stdout?: string; stderr?: string; message?: string };
    if (execErr && typeof execErr.stdout === "string" && execErr.stdout.trim().startsWith("{")) {
      stdout = execErr.stdout;
    } else {
      throw new Error(execErr?.stderr || execErr?.message || "Failed to execute `agd gate`.");
    }
  }

  const parsed = JSON.parse(stdout) as GateEvaluationOutput;
  const verdict = parsed.overall_verdict;
  const statusLabel =
    verdict === "PASS"
      ? "VERIFIED (PASS)"
      : verdict === "CONDITIONAL"
        ? "PARTIAL / INCONCLUSIVE (CONDITIONAL)"
        : "CONTRADICTED (FAIL)";

  return {
    configured: true,
    verdict,
    statusLabel,
    autonomyPct: parsed.metrics.autonomy_point_pct,
    cptUsd: parsed.metrics.cpt_usd,
    hhiScore: parsed.metrics.hhi_score,
    toolRiskScore: parsed.metrics.tool_risk_score,
    toolRiskLevel: parsed.metrics.tool_risk_level,
    unconstrainedTools: parsed.metrics.unconstrained_write_tools,
    claimsSummary: {
      verified: parsed.summary.verified,
      partial: parsed.summary.partial,
      contradicted: parsed.summary.contradicted,
      inconclusive: parsed.summary.inconclusive,
    },
    rules: parsed.results || [],
    updatedAt: new Date().toISOString(),
  };
}

export async function runAgdVerifyBundle(
  config: AgdConfiguration,
  bundlePath: string,
  pubkeyPath?: string,
  cwd?: string
): Promise<{ valid: boolean; output: string }> {
  const args = ["verify", bundlePath];
  if (pubkeyPath && pubkeyPath.trim()) {
    args.push("--pubkey", pubkeyPath.trim());
  }

  try {
    const res = await execFileAsync(config.cliPath || "agd", args, {
      cwd: cwd || path.dirname(bundlePath),
      maxBuffer: 5 * 1024 * 1024,
    });
    return { valid: true, output: res.stdout };
  } catch (err: unknown) {
    const execErr = err as { stdout?: string; stderr?: string; message?: string };
    return {
      valid: false,
      output: execErr?.stdout || execErr?.stderr || execErr?.message || "Verification failed.",
    };
  }
}

export async function runAgdExportSignedBundle(
  config: AgdConfiguration,
  tracesPath: string,
  outputDir: string,
  cwd?: string
): Promise<{ bundlePath: string; signatureAlg: string | null; fingerprint: string | null }> {
  const args = [
    "bundle",
    "export",
    "--traces",
    tracesPath,
    "--output-dir",
    outputDir,
  ];
  const res = await execFileAsync(config.cliPath || "agd", args, {
    cwd: cwd || outputDir,
    maxBuffer: 5 * 1024 * 1024,
  });
  const parsed = JSON.parse(res.stdout) as {
    bundle_path: string;
    signature_alg?: string | null;
    public_key_fingerprint?: string | null;
  };
  return {
    bundlePath: parsed.bundle_path,
    signatureAlg: parsed.signature_alg ?? null,
    fingerprint: parsed.public_key_fingerprint ?? null,
  };
}

export function buildMcpClientConfigJson(
  mcpPath: string,
  target: "cursor" | "claude-code" | "vscode" | "antigravity"
): string {
  const cmd = mcpPath || "agd-mcp";
  if (target === "vscode") {
    return JSON.stringify(
      {
        servers: {
          "agentic-diligence": {
            type: "stdio",
            command: cmd,
            args: ["--transport", "stdio"],
          },
        },
      },
      null,
      2
    );
  }

  return JSON.stringify(
    {
      mcpServers: {
        "agentic-diligence": {
          command: cmd,
          args: ["--transport", "stdio"],
        },
      },
    },
    null,
    2
  );
}
