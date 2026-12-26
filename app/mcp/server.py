"""
Agentic Diligence MCP Server (`agd-mcp`) supporting stdio & Streamable HTTP transports (Step 9).
"""

from __future__ import annotations

import click
from mcp.server.fastmcp import FastMCP

from app.mcp.tools import (
    agd_audit_tool_risk as _tool_audit_tool_risk,
    agd_estimate_cpt as _tool_estimate_cpt,
    agd_explain_verdict as _tool_explain_verdict,
    agd_generate_aibom as _tool_generate_aibom,
    agd_verify_claims as _tool_verify_claims,
)

mcp_server = FastMCP(
    name="Agentic Diligence",
    instructions=(
        "Read-only epistemic technical due diligence server for verifying AI agent claims, "
        "auditing tool/MCP blast radius, estimating Cost Per Task (CPT), exporting CycloneDX 1.6 "
        "and SPDX 3.0.1 AI-BOMs, and explaining cryptographic evidence provenance."
    ),
)

# Register all 5 read-only, secret-scrubbed MCP tools
mcp_server.tool()( _tool_verify_claims )
mcp_server.tool()( _tool_audit_tool_risk )
mcp_server.tool()( _tool_estimate_cpt )
mcp_server.tool()( _tool_generate_aibom )
mcp_server.tool()( _tool_explain_verdict )


@click.command()
@click.option(
    "--transport",
    type=click.Choice(["stdio", "streamable-http"], case_sensitive=False),
    default="stdio",
    show_default=True,
    help="MCP transport protocol ('stdio' for IDE clients, 'streamable-http' for remote/local HTTP).",
)
@click.option("--host", default="127.0.0.1", show_default=True, help="Bind host when using streamable-http transport.")
@click.option("--port", default=8081, type=int, show_default=True, help="Bind port when using streamable-http transport.")
def main(transport: str, host: str, port: int) -> None:
    """Start the Agentic Diligence MCP server (`agd-mcp`)."""
    t = transport.lower()
    if t == "streamable-http":
        mcp_server.settings.host = host
        mcp_server.settings.port = port
    mcp_server.run(transport=t)  # type: ignore[arg-type]


if __name__ == "__main__":
    main()
