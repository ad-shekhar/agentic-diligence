# Agentic Diligence MCP Server (`agd-mcp`)

The `agd-mcp` server exposes Agentic Diligence's read-only analytical engines via the official **Model Context Protocol (MCP)** over `stdio` and `streamable-http`.

## Exposed Tools

1. `agd_verify_claims(traces_path_or_json, claim_spec_yaml_or_json)` — Evaluate YAML/JSON Claim-as-Code rules with confidence bounds and span references.
2. `agd_audit_tool_risk(traces_or_tool_defs_json)` — Flag unconstrained shell/DB/API blast radius and missing guardrails.
3. `agd_estimate_cpt(traces_path_or_json)` — Calculate Cost Per Task (CPT), token breakdown, cascade multiplier, and `CostStatus.UNKNOWN` unpriced spans.
4. `agd_generate_aibom(traces_path_or_json, format="cyclonedx"|"spdx"|"both")` — Generate CycloneDX 1.6 ML-BOM and/or SPDX 3.0.1 AI Profile JSON-LD.
5. `agd_explain_verdict(traces_path_or_json, claim_spec_yaml_or_json, claim_id)` — Traverse the Proof & Evidence Graph down to exact spans and pre-redaction SHA-256 digests.

> Note: Every payload is hashed (`raw_payload_sha256`) prior to scrubbing PII/secrets via `app/ingestion/redaction.py`, ensuring raw credentials are never echoed in tool outputs. Local file access is restricted to workspace/temp directories (extendable via `AGD_MCP_ALLOWED_DIRS`).

## Client Configuration

### Cursor (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "agentic-diligence": {
      "command": "agd-mcp",
      "args": ["--transport", "stdio"]
    }
  }
}
```

### Claude Code (`claude mcp add` / `.mcp.json`)

```json
{
  "mcpServers": {
    "agentic-diligence": {
      "command": "agd-mcp",
      "args": ["--transport", "stdio"]
    }
  }
}
```

### VS Code (`.vscode/mcp.json`)

```json
{
  "servers": {
    "agentic-diligence": {
      "type": "stdio",
      "command": "agd-mcp",
      "args": ["--transport", "stdio"]
    }
  }
}
```

### Streamable HTTP Mode

```bash
agd-mcp --transport streamable-http --host 127.0.0.1 --port 8081
```
