// View Controller: Proof & Evidence Graph (/app/projects/{id}/evidence)

import { appState } from "../core/state.js";
import { escapeHtml } from "../core/ui.js";

export async function renderEvidenceView(container, compId) {
  const p = appState.currentPackageData || {};
  const records = p.evidence_records || [];

  container.innerHTML = `
    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: var(--space-6);">
      <div>
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Proof & Evidence Graph</h1>
        <p style="margin: 0; color: var(--text-secondary);">Verifiable chain of custody connecting diligence verdicts directly to raw trace IDs, OpenTelemetry spans, and SHA-256 digests.</p>
      </div>
      <button class="btn btn-primary" id="btn-evidence-open-upload">
        <span>↑</span> Ingest Evidence / Traces
      </button>
    </div>

    <div class="metric-grid" style="margin-bottom: var(--space-6);" id="evidence-kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Anchored Traces</div>
        <div class="kpi-value font-mono" id="ev-kpi-traces">--</div>
        <div class="kpi-sub">Total validated telemetry traces</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Normalized Spans</div>
        <div class="kpi-value font-mono" id="ev-kpi-spans">--</div>
        <div class="kpi-sub">OpenTelemetry GenAI conventions v1.28</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Evidence Records</div>
        <div class="kpi-value font-mono">${records.length}</div>
        <div class="kpi-sub">Claim verification data points</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Provenance Digests</div>
        <div class="kpi-value font-mono" id="ev-kpi-digests">--</div>
        <div class="kpi-sub">SHA-256 verified payloads</div>
      </div>
    </div>

    <div class="panel-card" style="margin-bottom: var(--space-6);">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-4);">
        <div>
          <h3 style="margin-bottom: 2px;">Telemetry Ingestion History</h3>
          <p style="margin: 0; font-size: 0.8rem; color: var(--text-secondary);">Cryptographic batch ingestion log with duplicate detection and SHA-256 fingerprints.</p>
        </div>
      </div>
      <div class="table-container">
        <table class="data-table" id="table-ingestion-jobs">
          <thead>
            <tr>
              <th>File / Source</th>
              <th>Size</th>
              <th>SHA-256 Digest</th>
              <th>Status</th>
              <th>Spans</th>
              <th>Ingested At</th>
            </tr>
          </thead>
          <tbody id="tbody-ingestion-jobs">
            <tr><td colspan="6" style="text-align: center; padding: 24px; color: var(--text-muted);">Loading ingestion history...</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel-card">
      <h3 style="margin-bottom: var(--space-3);">Auditable Claim Evidence Records</h3>
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr>
              <th>Record ID</th>
              <th>Dimension</th>
              <th>Observed Value</th>
              <th>Trust Level</th>
              <th>Sample Size</th>
              <th>Provenance Digest</th>
            </tr>
          </thead>
          <tbody>
            ${records.length === 0 ? '<tr><td colspan="6" style="text-align: center; padding: 40px; color: var(--text-muted);">No evidence records anchored. Ingest traces to run verification engines.</td></tr>' :
              records.map(r => `
                <tr>
                  <td class="font-mono"><strong>${escapeHtml(r.record_id)}</strong></td>
                  <td><span class="badge badge-info">${escapeHtml(r.claim_category)}</span></td>
                  <td><strong>${escapeHtml(r.observed_value)}</strong></td>
                  <td><span class="badge badge-success">${escapeHtml(r.epistemic_trust_level)}</span></td>
                  <td class="font-mono">n=${r.sample_size}</td>
                  <td class="font-mono" style="font-size: 0.725rem; color: var(--text-muted);">${escapeHtml((r.raw_payload_hash || "").substring(0, 20))}...</td>
                </tr>
              `).join("")
            }
          </tbody>
        </table>
      </div>
    </div>
  `;

  document.getElementById("btn-evidence-open-upload")?.addEventListener("click", () => {
    document.getElementById("modal-upload")?.classList.add("open");
  });

  try {
    const [evRes, jobsRes] = await Promise.all([
      fetch(`/api/v1/projects/${compId}/evidence`),
      fetch(`/api/v1/projects/${compId}/ingestion-jobs`),
    ]);

    if (evRes.ok) {
      const evData = await evRes.json();
      const traceElem = document.getElementById("ev-kpi-traces");
      const spanElem = document.getElementById("ev-kpi-spans");
      const digestElem = document.getElementById("ev-kpi-digests");
      if (traceElem) traceElem.innerText = evData.total_traces ?? 0;
      if (spanElem) spanElem.innerText = evData.total_spans ?? 0;
      if (digestElem) digestElem.innerText = (evData.provenance_digests || []).length;
    }

    if (jobsRes.ok) {
      const jobs = await jobsRes.json();
      const tbody = document.getElementById("tbody-ingestion-jobs");
      if (tbody) {
        if (!jobs || jobs.length === 0) {
          tbody.innerHTML = '<tr><td colspan="6" style="text-align: center; padding: 30px; color: var(--text-muted);">No telemetry files uploaded yet. Click "Ingest Evidence / Traces" above.</td></tr>';
        } else {
          tbody.innerHTML = jobs.map(j => {
            let statusBadge = `<span class="badge badge-success">${j.status}</span>`;
            if (j.status === "FAILED") statusBadge = `<span class="badge badge-danger">${escapeHtml(j.status)}</span>`;
            else if (j.status === "DUPLICATE") statusBadge = `<span class="badge badge-warning" title="${escapeHtml(j.error_message || "")}">DUPLICATE</span>`;

            const sizeKb = j.file_size_bytes ? (j.file_size_bytes / 1024).toFixed(1) + " KB" : "--";
            const dateStr = j.created_at ? new Date(j.created_at).toLocaleString() : "--";
            const hashShort = j.payload_hash ? j.payload_hash.substring(0, 16) + "..." : "--";

            return `
              <tr>
                <td><strong>${escapeHtml(j.filename || "payload.json")}</strong></td>
                <td class="font-mono" style="font-size: 0.8rem;">${sizeKb}</td>
                <td class="font-mono" style="font-size: 0.75rem; color: var(--text-muted);" title="${escapeHtml(j.payload_hash || "")}">${escapeHtml(hashShort)}</td>
                <td>${statusBadge}</td>
                <td class="font-mono">${j.spans_count || 0}</td>
                <td style="font-size: 0.8rem; color: var(--text-secondary);">${dateStr}</td>
              </tr>
            `;
          }).join("");
        }
      }
    }
  } catch (err) {
    console.error("Failed to load evidence details:", err);
  }
}
