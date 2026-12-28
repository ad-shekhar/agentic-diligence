import { StaticFinding } from "./types";

const GUARD_KEYWORDS =
  /\b(?:requires_approval|human_approval|approval_required|sandbox(?:ed)?|allowlist|whitelist|safe_mode|read_only|dry_run|validate_path|safe_path)\b/;

const RETRY_TIMEOUT_KEYWORDS =
  /\b(?:timeout|request_timeout|max_retries|num_retries|stop_after_attempt|max_iterations|recursion_limit|retry_limit|with_retry|backoff)\b/;

const FALLBACK_KEYWORDS =
  /\b(?:with_fallbacks|model_router|secondary_model|backup_model|fallback_model|fallback_router|litellm\.Router)\b/i;

const SHELL_OR_DESTRUCTIVE_CODE_PATTERN =
  /\b(?:subprocess\.(?:run|Popen|call|check_output|check_call)|os\.(?:system|popen)|pty\.spawn|execSync|spawnSync|child_process\.exec|shutil\.rmtree|fs\.(?:rmSync|rm))\s*\(|(?<![.\w])(?:eval|exec)\s*\(|\b(?:async\s+)?def\s+\w*(?:run_bash|run_shell|execute_shell|exec_cmd|execute_command|bash_tool|shell_tool|db_write|sql_write|file_write|delete_record|drop_table)\w*\s*\(/;

const DESTRUCTIVE_SQL_CALL_PATTERN =
  /\b(?:execute|executemany|executescript|query|raw)\s*\([^)\n;]*(?:DROP\s+TABLE|DELETE\s+FROM|TRUNCATE\s+TABLE)\b/i;

const LLM_CALL_OR_LOOP_PATTERN =
  /\b(?:chat\.completions\.create|responses\.create|messages\.create|generate_content|generate_content_async|litellm\.(?:completion|acompletion)|init_chat_model|agent\.(?:invoke|ainvoke|run)|executor\.invoke|while\s+True)\b/;

const SDK_LOCKIN_CALL_PATTERN =
  /\b(?:OpenAI|AsyncOpenAI|Anthropic|AsyncAnthropic|ChatOpenAI|ChatAnthropic)\s*\(|(?:genai\.Client)\s*\(|\b(?:chat\.completions|responses|messages)\.create\s*\(|\b(?:litellm\.a?completion|init_chat_model)\s*\(/;

const AGENT_FILE_PATTERN =
  /(?:\b(?:openai|anthropic|langchain|langgraph|llamaindex|llama_index|crewai|autogen|litellm|google\.generativeai|google\.genai|FastMCP|mcp_server|ChatOpenAI|ChatAnthropic|AsyncOpenAI|AsyncAnthropic|chat\.completions|messages\.create|generate_content)\b|^\s*@(?:tool|mcp(?:\w*)\.tool)\b)/m;

export function isLikelyAgentFile(text: string): boolean {
  return AGENT_FILE_PATTERN.test(text);
}

const DEF_HEADER_PATTERN = /^\s*(?:async\s+def|def|function|export\s+(?:async\s+)?function)\b/;
const TOP_LEVEL_DECL_PATTERN = /^(?:async\s+def|def|class|function|export\s+(?:async\s+)?(?:function|class))\b/;

const REGEX_PRECEDERS = new Set(["=", "(", "[", ",", ":", "!", "&", "|", "?", ";", "{", "}", "\n"]);

interface MaskedSource {
  uncommentedLines: string[];
  codeOnlyLines: string[];
}

function buildMaskedSource(text: string, languageId: string): MaskedSource {
  const isPython = languageId === "python";
  const uncommented: string[] = [];
  const codeOnly: string[] = [];

  const n = text.length;
  let i = 0;
  let lastSigChar = "\n";
  let lastWord = "";

  const pushBoth = (ch: string) => {
    uncommented.push(ch);
    codeOnly.push(ch);
  };

  const pushMask = (ch: string, intoUncommented: boolean) => {
    const out = ch === "\n" ? "\n" : " ";
    uncommented.push(intoUncommented ? ch : out);
    codeOnly.push(out);
  };

  while (i < n) {
    const ch = text[i];
    const next = i + 1 < n ? text[i + 1] : "";

    // Python line comments
    if (isPython && ch === "#") {
      while (i < n && text[i] !== "\n") {
        pushMask(text[i], false);
        i++;
      }
      continue;
    }

    // JS/TS line & block comments
    if (!isPython && ch === "/" && next === "/") {
      while (i < n && text[i] !== "\n") {
        pushMask(text[i], false);
        i++;
      }
      continue;
    }
    if (!isPython && ch === "/" && next === "*") {
      pushMask(text[i++], false);
      pushMask(text[i++], false);
      while (i < n && !(text[i] === "*" && text[i + 1] === "/")) {
        pushMask(text[i++], false);
      }
      if (i < n) {
        pushMask(text[i++], false);
        pushMask(text[i++], false);
      }
      continue;
    }

    // Python triple-quoted strings / docstrings (mask in both layers)
    if (isPython && (text.startsWith('"""', i) || text.startsWith("'''", i))) {
      const quote = text.slice(i, i + 3);
      pushMask(text[i++], false);
      pushMask(text[i++], false);
      pushMask(text[i++], false);
      while (i < n && !text.startsWith(quote, i)) {
        if (text[i] === "\\" && i + 1 < n) {
          pushMask(text[i++], false);
        }
        pushMask(text[i++], false);
      }
      if (i < n) {
        pushMask(text[i++], false);
        pushMask(text[i++], false);
        pushMask(text[i++], false);
      }
      lastSigChar = '"';
      lastWord = "";
      continue;
    }

    // JS/TS template literals (`...`) - mask multiline templates in both layers to avoid fixture false positives
    if (!isPython && ch === "`") {
      pushMask(text[i++], false);
      while (i < n && text[i] !== "`") {
        if (text[i] === "\\" && i + 1 < n) {
          pushMask(text[i++], false);
        }
        pushMask(text[i++], false);
      }
      if (i < n) {
        pushMask(text[i++], false);
      }
      lastSigChar = "`";
      lastWord = "";
      continue;
    }

    // JS/TS regex literals (/.../)
    if (
      !isPython &&
      ch === "/" &&
      next !== "/" &&
      next !== "*" &&
      (REGEX_PRECEDERS.has(lastSigChar) || lastWord === "return" || lastWord === "throw" || lastWord === "case")
    ) {
      pushMask(text[i++], false);
      let inClass = false;
      while (i < n && text[i] !== "\n") {
        const c = text[i];
        if (c === "\\" && i + 1 < n) {
          pushMask(text[i++], false);
          pushMask(text[i++], false);
          continue;
        }
        if (c === "[") inClass = true;
        else if (c === "]") inClass = false;
        else if (c === "/" && !inClass) {
          pushMask(text[i++], false);
          while (i < n && /[a-z]/i.test(text[i])) {
            pushMask(text[i++], false);
          }
          break;
        }
        pushMask(text[i++], false);
      }
      lastSigChar = "/";
      lastWord = "";
      continue;
    }

    // Regular single/double-quoted strings: keep inside uncommented (for SQL-in-execute), mask inside codeOnly
    if (ch === '"' || ch === "'") {
      const q = ch;
      pushMask(text[i++], true);
      while (i < n && text[i] !== q && text[i] !== "\n") {
        if (text[i] === "\\" && i + 1 < n) {
          pushMask(text[i++], true);
        }
        pushMask(text[i++], true);
      }
      if (i < n && text[i] === q) {
        pushMask(text[i++], true);
      }
      lastSigChar = q;
      lastWord = "";
      continue;
    }

    pushBoth(ch);
    if (/[A-Za-z0-9_$]/.test(ch)) {
      lastWord = (lastWord + ch).slice(-32);
      lastSigChar = ch;
    } else if (!/\s/.test(ch)) {
      lastWord = "";
      lastSigChar = ch;
    } else if (ch === "\n") {
      lastWord = "";
    }
    i++;
  }

  return {
    uncommentedLines: uncommented.join("").split(/\r?\n/),
    codeOnlyLines: codeOnly.join("").split(/\r?\n/),
  };
}

function hasPatternInEnclosingScope(lines: string[], lineIdx: number, pattern: RegExp): boolean {
  // Scan upward to enclosing function definition (including up to 3 decorator lines)
  let scopeStart = Math.max(0, lineIdx - 8);
  for (let k = lineIdx; k >= Math.max(0, lineIdx - 35); k--) {
    if (DEF_HEADER_PATTERN.test(lines[k])) {
      scopeStart = Math.max(0, k - 3);
      break;
    }
    if (k < lineIdx && TOP_LEVEL_DECL_PATTERN.test(lines[k])) {
      scopeStart = k;
      break;
    }
  }

  // Scan downward within call/block up to 12 lines or next top-level declaration
  let scopeEnd = Math.min(lines.length - 1, lineIdx + 12);
  for (let k = lineIdx + 1; k <= scopeEnd; k++) {
    if (TOP_LEVEL_DECL_PATTERN.test(lines[k])) {
      scopeEnd = k - 1;
      break;
    }
  }

  for (let k = scopeStart; k <= scopeEnd; k++) {
    if (pattern.test(lines[k])) {
      return true;
    }
  }
  return false;
}

function countDistinctProviders(codeOnlyText: string): number {
  let count = 0;
  if (/\b(?:OpenAI|AsyncOpenAI|ChatOpenAI)\b/.test(codeOnlyText)) count++;
  if (/\b(?:Anthropic|AsyncAnthropic|ChatAnthropic)\b/.test(codeOnlyText)) count++;
  if (/\b(?:genai\.Client|ChatGoogleGenerativeAI|generate_content)\b/.test(codeOnlyText)) count++;
  if (/\b(?:AzureOpenAI|AsyncAzureOpenAI|ChatBedrock|BedrockRuntime)\b/.test(codeOnlyText)) count++;
  return count;
}

/**
 * Deterministically inspects Python/TypeScript/JavaScript agent source text for
 * high-blast-radius unconstrained tools, missing retry/timeout caps, and single-provider lock-in.
 */
export function analyzeAgentSource(text: string, languageId: string = "python"): StaticFinding[] {
  const findings: StaticFinding[] = [];
  const rawLines = text.split(/\r?\n/);
  const { uncommentedLines, codeOnlyLines } = buildMaskedSource(text, languageId);

  const codeOnlyText = codeOnlyLines.join("\n");
  const hasFallbackOrMultiProvider =
    FALLBACK_KEYWORDS.test(codeOnlyText) || countDistinctProviders(codeOnlyText) >= 2;

  for (let i = 0; i < rawLines.length; i++) {
    const rawLine = rawLines[i];
    const codeLine = codeOnlyLines[i] ?? "";
    const uncommLine = uncommentedLines[i] ?? "";
    if (!uncommLine.trim() && !codeLine.trim()) {
      continue;
    }

    const startCol = Math.max(0, rawLine.search(/\S/));
    const endCol = Math.max(startCol + 1, rawLine.length);

    // AGD001: High-blast-radius shell/FS/dynamic-exec or destructive SQL execution without guard
    const shellMatch = SHELL_OR_DESTRUCTIVE_CODE_PATTERN.exec(codeLine);
    const sqlMatch = !shellMatch ? DESTRUCTIVE_SQL_CALL_PATTERN.exec(uncommLine) : null;
    const hit001 = shellMatch || sqlMatch;
    if (hit001 && !hasPatternInEnclosingScope(codeOnlyLines, i, GUARD_KEYWORDS)) {
      findings.push({
        code: "AGD001",
        line: i,
        startColumn: startCol,
        endColumn: endCol,
        severity: "error",
        message: `[AGD001] Unconstrained high-blast-radius operation ('${hit001[0].trim()}') without approval, allowlist, or sandbox guard.`,
      });
    }

    // AGD002: Missing timeout, retry, or iteration cap on LLM/agent call or infinite loop
    const loopMatch = LLM_CALL_OR_LOOP_PATTERN.exec(codeLine);
    if (loopMatch && !hasPatternInEnclosingScope(codeOnlyLines, i, RETRY_TIMEOUT_KEYWORDS)) {
      findings.push({
        code: "AGD002",
        line: i,
        startColumn: startCol,
        endColumn: endCol,
        severity: "warning",
        message: `[AGD002] Missing explicit timeout, max_retries, or iteration cap around '${loopMatch[0]}' (cascade cost risk).`,
      });
    }

    // AGD003: Single-provider SDK client or model call site without fallback routing
    const provMatch = SDK_LOCKIN_CALL_PATTERN.exec(codeLine);
    if (
      provMatch &&
      !hasFallbackOrMultiProvider &&
      !hasPatternInEnclosingScope(codeOnlyLines, i, FALLBACK_KEYWORDS)
    ) {
      findings.push({
        code: "AGD003",
        line: i,
        startColumn: startCol,
        endColumn: endCol,
        severity: "warning",
        message: `[AGD003] Single-provider SPOF / model lock-in ('${provMatch[0].trim()}'); configure a fallback model or router.`,
      });
    }
  }

  return findings;
}
