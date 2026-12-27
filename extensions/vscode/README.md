# Agentic Diligence — VS Code & Cursor Extension (`v1.1.0`)

Epistemic technical due diligence directly inside your editor, powered by `agd` and `agd-mcp`.

- **Live Platform:** https://agentic-diligence.onrender.com
- **Repository:** https://github.com/ad-shekhar/agentic-diligence
- **v1.1.0 Release Assets:** https://github.com/ad-shekhar/agentic-diligence/releases/tag/v1.1.0

---

## Install Locally (`.vsix`)

Download `agentic-diligence-1.1.0.vsix` from the [v1.1.0 GitHub Release](https://github.com/ad-shekhar/agentic-diligence/releases/tag/v1.1.0) (or build it locally via `npm run package`), then run:

### VS Code
```bash
code --install-extension agentic-diligence-1.1.0.vsix
```

### Cursor
```bash
cursor --install-extension agentic-diligence-1.1.0.vsix
```

*(Prerequisites for live Claim-as-Code & bundle commands: `pip install agentic-diligence` or `pip install -e .` so `agd` and `agd-mcp` are on your `PATH`, or configure `agd.cliPath` / `agd.mcpPath`.)*

---

## Capabilities

- **Inline Static Diagnostics (`AGD001`–`AGD003`):** Deterministic real-time analysis across Python, TypeScript, and JavaScript files:
  - `AGD001` (**Error**): Flags unconstrained high-blast-radius shell, SQL, or filesystem mutations (`subprocess.run`, `os.system`, `DROP TABLE`, `fs.rmSync`, etc.) lacking an approval, allowlist, or sandbox guard.
  - `AGD002` (**Warning**): Flags LLM / agent calls (`chat.completions.create`, `messages.create`, `generate_content`, `while True`, etc.) missing explicit `timeout`, `max_retries`, or iteration limits (cascade cost risk).
  - `AGD003` (**Warning**): Flags hardcoded single-provider clients or model IDs without fallback model / router configuration (SPOF & provider lock-in).
- **Epistemic CodeLens & Hover Scorecards:** Displays **Verdict**, **Autonomy %**, and **Cost Per Task (CPT)** above agent/tool definitions. When no trace file is configured, explicitly displays `INCONCLUSIVE — no trace configured` (*never coerces missing telemetry to PASS*).
- **Activity Bar Diligence Panel (`Agentic Diligence` → `Diligence Scorecard`):** View active Claim-as-Code verdicts (`VERIFIED`, `PARTIAL`, `CONTRADICTED`, `INCONCLUSIVE`) and trigger one-click actions:
  - `AGD: Run Diligence Gate` (`agd.runDiligenceGate`)
  - `AGD: Verify Evidence Bundle` (`agd.verifyEvidenceBundle`)
  - `AGD: Export Signed Evidence Bundle` (`agd.exportSignedBundle`)
  - `AGD: Copy MCP Config (Cursor / Claude Code / VS Code)` (`agd.copyMcpConfig`)

---

## Extension Settings

| Setting | Default | Description |
| :--- | :--- | :--- |
| `agd.cliPath` | `"agd"` | Path to the Agentic Diligence CLI executable (`agd`). |
| `agd.mcpPath` | `"agd-mcp"` | Path to the Agentic Diligence MCP server executable (`agd-mcp`). |
| `agd.tracesPath` | `""` | Optional default path to OTLP/MCP telemetry trace JSON/JSONL file. |
| `agd.claimsPath` | `""` | Optional default path to Claim-as-Code YAML or JSON specification. |

---

## Local Build & Packaging

```bash
cd extensions/vscode
npm ci
npm run compile
npm run test:unit
npx tsc --noEmit
npm run package   # produces agentic-diligence-1.1.0.vsix
```

---

## Maintainer Publishing

### Upload `.vsix` to GitHub Release `v1.1.0`
```bash
gh release upload v1.1.0 extensions/vscode/agentic-diligence-1.1.0.vsix docs/samples/acme_ai_diligence_report.pdf --clobber
```

### Publish to Open VSX Registry (Cursor / VSCodium)
```bash
cd extensions/vscode
npx ovsx publish agentic-diligence-1.1.0.vsix -p "$OVSX_TOKEN"
```

### Publish to Visual Studio Code Marketplace
```bash
cd extensions/vscode
npx @vscode/vsce publish
```
