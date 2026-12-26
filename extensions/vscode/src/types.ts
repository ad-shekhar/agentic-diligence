export type ClaimVerdict = "VERIFIED" | "PARTIAL" | "CONTRADICTED" | "INCONCLUSIVE";

export interface AgdConfiguration {
  cliPath: string;
  mcpPath: string;
  tracesPath: string;
  claimsPath: string;
}

export interface GateRuleResult {
  claim_id: string;
  target_dimension: string;
  target_operator: string;
  target_threshold: number;
  target_units: string;
  verdict: ClaimVerdict;
  verdict_reason: string;
  observed_epistemic_value?: {
    value: number | null;
    tag: string;
    trust_level: string;
  };
}

export interface GateEvaluationOutput {
  overall_verdict: "PASS" | "CONDITIONAL" | "FAIL";
  passed: boolean;
  exit_code: number;
  spec_format: string;
  spec_sha256: string;
  summary: {
    total_claims: number;
    verified: number;
    partial: number;
    contradicted: number;
    inconclusive: number;
    overall_verdict: "PASS" | "CONDITIONAL" | "FAIL";
  };
  metrics: {
    total_traces: number;
    autonomy_point_pct: number;
    autonomy_lower_pct: number;
    autonomy_upper_pct: number;
    cpt_usd: number;
    hhi_score: number;
    cascade_multiplier: number;
    tool_risk_score: number;
    tool_risk_level: string;
    unconstrained_write_tools: number;
  };
  results: GateRuleResult[];
}

export interface CachedScorecard {
  configured: boolean;
  verdict: ClaimVerdict | "PASS" | "CONDITIONAL" | "FAIL";
  statusLabel: string;
  autonomyPct: number | null;
  cptUsd: number | null;
  hhiScore: number | null;
  toolRiskScore: number | null;
  toolRiskLevel: string;
  unconstrainedTools: number | null;
  claimsSummary: {
    verified: number;
    partial: number;
    contradicted: number;
    inconclusive: number;
  };
  rules: GateRuleResult[];
  updatedAt: string | null;
}

export type FindingSeverity = "error" | "warning";

export interface StaticFinding {
  code: "AGD001" | "AGD002" | "AGD003";
  line: number;
  startColumn: number;
  endColumn: number;
  severity: FindingSeverity;
  message: string;
}
