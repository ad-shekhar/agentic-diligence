// View Controllers: Integrations (/app/integrations) & Settings (/app/settings)

export function renderIntegrationsView(container) {
  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">OpenTelemetry & Multi-Source Ingestion</h1>
      <p style="margin: 0; color: var(--text-secondary);">Direct trace ingestion gateways, MCP observer proxies, and browser extension bridges.</p>
    </div>

    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: var(--space-6); margin-bottom: var(--space-8);">
      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-3);">
          <h3>OpenTelemetry HTTP/JSON</h3>
          <span class="badge badge-success">Active</span>
        </div>
        <p style="font-size: 0.85rem; margin-bottom: var(--space-3);">Direct ingestion endpoint adhering to OpenTelemetry GenAI Semantic Conventions v1.28.0.</p>
        <div style="background: var(--bg-surface-2); padding: var(--space-3); border-radius: var(--radius-md); font-family: var(--font-mono); font-size: 0.775rem; color: var(--accent-primary);">
          POST /v1/traces
        </div>
      </div>

      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-3);">
          <h3>Model Context Protocol (MCP)</h3>
          <span class="badge badge-success">Active</span>
        </div>
        <p style="font-size: 0.85rem; margin-bottom: var(--space-3);">Stdio and HTTP SSE proxy observer intercepting tool schemas, requests, and returned results.</p>
        <div style="background: var(--bg-surface-2); padding: var(--space-3); border-radius: var(--radius-md); font-family: var(--font-mono); font-size: 0.775rem; color: var(--accent-secondary);">
          agd-proxy --observe-stdio
        </div>
      </div>

      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-3);">
          <h3>Browser Agent Extension</h3>
          <span class="badge badge-info">Bridge Ready</span>
        </div>
        <p style="font-size: 0.85rem; margin-bottom: var(--space-3);">DOM action auditor capturing human approval dialogs, DOM write events, and navigation hops.</p>
        <div style="background: var(--bg-surface-2); padding: var(--space-3); border-radius: var(--radius-md); font-family: var(--font-mono); font-size: 0.775rem; color: var(--color-warning);">
          POST /api/v1/evidence/ingest?source_type=browser
        </div>
      </div>
    </div>
  `;
}

export function renderSettingsView(container) {
  container.innerHTML = `
    <div style="max-width: 800px;">
      <div style="margin-bottom: var(--space-6);">
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Workspace Settings & Diagnostic Status</h1>
        <p style="margin: 0; color: var(--text-secondary);">System environment, rate cards, and storage diagnostics.</p>
      </div>

      <div class="panel-card" style="margin-bottom: var(--space-6);">
        <h3 style="margin-bottom: var(--space-4);">System Diagnostics</h3>
        <div style="display: flex; flex-direction: column; gap: var(--space-3); font-size: 0.85rem;">
          <div style="display: flex; justify-content: space-between; padding-bottom: var(--space-2); border-bottom: 1px solid var(--border-subtle);">
            <span style="color: var(--text-secondary);">Application Version:</span>
            <span class="font-mono">v0.1.0 Enterprise</span>
          </div>
          <div style="display: flex; justify-content: space-between; padding-bottom: var(--space-2); border-bottom: 1px solid var(--border-subtle);">
            <span style="color: var(--text-secondary);">Database Storage:</span>
            <span class="font-mono">SQLite WAL Mode (Durable Evidence Enabled)</span>
          </div>
          <div style="display: flex; justify-content: space-between; padding-bottom: var(--space-2); border-bottom: 1px solid var(--border-subtle);">
            <span style="color: var(--text-secondary);">Pricing Version:</span>
            <span class="font-mono">v2026_09 (Standardized Sep 2026 Rate Cards)</span>
          </div>
          <div style="display: flex; justify-content: space-between;">
            <span style="color: var(--text-secondary);">CycloneDX Specification:</span>
            <span class="font-mono">CycloneDX JSON 1.6 & 1.5</span>
          </div>
        </div>
      </div>
    </div>
  `;
}
