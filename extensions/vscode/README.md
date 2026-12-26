# Agentic Diligence — VS Code & Cursor Extension

IDE integration for **Agentic Diligence (AGD)** wrapping `agd` and `agd-mcp`.

## Capabilities

- **Inline Static Diagnostics:** Flags unconstrained shell/DB/filesystem tools (`AGD001`), missing retry/timeout caps in LLM loops (`AGD002`), and single-provider model lock-in (`AGD003`) across Python, TypeScript, and JavaScript files.
- **CodeLens & Hover Scorecards:** Displays live **Verdict**, **Autonomy %**, and **Cost Per Task (CPT)** above agent/tool definitions (explicitly showing `INCONCLUSIVE — no trace configured` until telemetry is configured).
- **Activity Bar Diligence Panel:** View active Claim-as-Code results (`VERIFIED`, `PARTIAL`, `CONTRADICTED`, `INCONCLUSIVE`) and run:
  - `AGD: Run Diligence Gate`
  - `AGD: Verify Evidence Bundle`
  - `AGD: Export Signed Evidence Bundle`
  - `AGD: Copy MCP Config (Cursor / Claude Code / VS Code)`

## Settings

| Setting | Default | Description |
| :--- | :--- | :--- |
| `agd.cliPath` | `"agd"` | Path to `agd` CLI binary |
| `agd.mcpPath` | `"agd-mcp"` | Path to `agd-mcp` MCP server binary |
| `agd.tracesPath` | `""` | Default OTLP/MCP telemetry trace file |
| `agd.claimsPath` | `""` | Default Claim-as-Code YAML/JSON file |

## Development

```bash
cd extensions/vscode
npm install
npm run compile
npm run test:unit
```
