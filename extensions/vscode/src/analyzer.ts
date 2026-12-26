import { StaticFinding } from "./types";

const GUARD_KEYWORDS =
  /(?:requires_approval|human_approval|approval_required|sandbox(?:ed)?|allowlist|whitelist|safe_mode|read_only|dry_run)/i;

const RETRY_TIMEOUT_KEYWORDS =
  /(?:timeout|max_retries|num_retries|stop_after_attempt|max_iterations|recursion_limit|retry_limit|with_retry|backoff)/i;

const FALLBACK_KEYWORDS =
  /(?:fallback|model_router|litellm|secondary_model|backup_model|with_fallbacks|\brouter\b)/i;

const SHELL_OR_DESTRUCTIVE_PATTERN =
  /\b(subprocess\.(?:run|Popen|call|check_output)|os\.system|execSync|spawnSync|child_process\.exec|shutil\.rmtree|fs\.rmSync|eval\(|exec\()\b|\bdef\s+\w*(?:bash|shell|exec|terminal|db_write|sql_write|file_write|drop_table)\w*\b|\b(?:DROP\s+TABLE|DELETE\s+FROM|TRUNCATE\s+TABLE)\b/i;

const LLM_CALL_OR_LOOP_PATTERN =
  /\b(?:chat\.completions\.create|messages\.create|generate_content|agent\.(?:invoke|ainvoke|run)|executor\.invoke|while\s+True)\b/i;

const SINGLE_PROVIDER_PATTERN =
  /\b(OpenAI|AsyncOpenAI|Anthropic|AsyncAnthropic|ChatOpenAI|ChatAnthropic)\s*\(|["'](gpt-4o|gpt-4-turbo|gpt-4|claude-3-5-sonnet|claude-3-opus|gemini-1\.5-pro)[^"']*["']/i;

function windowHasPattern(lines: string[], index: number, radius: number, pattern: RegExp): boolean {
  const start = Math.max(0, index - radius);
  const end = Math.min(lines.length - 1, index + radius);
  for (let i = start; i <= end; i++) {
    if (pattern.test(lines[i])) {
      return true;
    }
  }
  return false;
}

/**
 * Deterministically inspects Python/TypeScript/JavaScript agent source text for
 * high-blast-radius unconstrained tools, missing retry/timeout caps, and single-provider lock-in.
 */
export function analyzeAgentSource(text: string, _languageId: string = "python"): StaticFinding[] {
  const findings: StaticFinding[] = [];
  const lines = text.split(/\r?\n/);
  const fileHasFallback = FALLBACK_KEYWORDS.test(text);

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || trimmed.startsWith("//")) {
      continue;
    }

    const startCol = Math.max(0, line.search(/\S/));
    const endCol = Math.max(startCol + 1, line.length);

    // AGD001: High-blast-radius / unconstrained shell, SQL, or FS mutation without approval/allowlist guard
    const shellMatch = SHELL_OR_DESTRUCTIVE_PATTERN.exec(line);
    if (shellMatch && !windowHasPattern(lines, i, 4, GUARD_KEYWORDS)) {
      findings.push({
        code: "AGD001",
        line: i,
        startColumn: startCol,
        endColumn: endCol,
        severity: "error",
        message:
          `[AGD001] Unconstrained high-blast-radius operation ('${shellMatch[0]}') without approval, allowlist, or sandbox guard.`,
      });
    }

    // AGD002: Missing retry or timeout cap in LLM / agent loop
    const loopMatch = LLM_CALL_OR_LOOP_PATTERN.exec(line);
    if (loopMatch && !windowHasPattern(lines, i, 4, RETRY_TIMEOUT_KEYWORDS)) {
      findings.push({
        code: "AGD002",
        line: i,
        startColumn: startCol,
        endColumn: endCol,
        severity: "warning",
        message:
          `[AGD002] Missing explicit timeout, max_retries, or iteration cap around '${loopMatch[0]}' (cascade cost risk).`,
      });
    }

    // AGD003: Single-provider hardcoded model or client lock-in without fallback routing
    const provMatch = SINGLE_PROVIDER_PATTERN.exec(line);
    if (provMatch && !fileHasFallback && !windowHasPattern(lines, i, 5, FALLBACK_KEYWORDS)) {
      findings.push({
        code: "AGD003",
        line: i,
        startColumn: startCol,
        endColumn: endCol,
        severity: "warning",
        message:
          `[AGD003] Single-provider SPOF / model lock-in ('${provMatch[1] || provMatch[2]}'); configure a fallback model or router.`,
      });
    }
  }

  return findings;
}
