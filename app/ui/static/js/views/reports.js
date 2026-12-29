// View Controller: Investment Committee Memo & Reports (/app/projects/{id}/reports)

import { appState } from "../core/state.js";
import { escapeHtml, extractErrorDetail, showToast } from "../core/ui.js";

export async function renderReportsView(container, compId) {
  const p = appState.currentPackageData || {};
  const memo = p.memo || {};

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6); display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: var(--space-4);">
      <div>
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Investment Committee Memo & Deliverables</h1>
        <p style="margin: 0; color: var(--text-secondary);">Executive diligence recommendation, red flag taxonomy, and verifiable bundle exports.</p>
      </div>
      <div style="display: flex; gap: var(--space-2);">
        <button class="btn btn-primary btn-sm" id="btn-generate-report-snapshot">
          <span>📄</span> Generate New Report Snapshot
        </button>
      </div>
    </div>

    <div class="card" style="margin-bottom: var(--space-6); border-left: 5px solid ${memo.deal_verdict === "BUY" ? "var(--color-success)" : "var(--color-warning)"}; background: var(--bg-surface-2);">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
        <h3 style="margin: 0;">Deal Recommendation: ${memo.deal_verdict || "CONDITIONAL"}</h3>
        <span class="badge badge-info">Risk Score: ${memo.diligence_risk_score || 50} / 100</span>
      </div>
      <p style="margin-bottom: var(--space-3); color: var(--text-primary); font-size: 0.95rem;">${memo.executive_verdict_summary || "Automated evaluation completed with findings."}</p>
    </div>

    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-6); margin-bottom: var(--space-8);">
      <div class="panel-card">
        <h4 style="color: var(--color-danger); margin-bottom: var(--space-3);">Critical Red Flags (${(memo.red_flags || []).length})</h4>
        <div style="display: flex; flex-direction: column; gap: var(--space-3);">
          ${(memo.red_flags || []).length === 0 ? '<p style="color: var(--text-muted); font-size: 0.85rem;">No critical red flags identified.</p>' :
            (memo.red_flags || []).map(rf => `
              <div style="padding: var(--space-3); background: var(--color-danger-bg); border-left: 3px solid var(--color-danger); border-radius: var(--radius-sm);">
                <div style="font-weight: 600; color: var(--color-danger); font-size: 0.85rem;">${rf.title}</div>
                <div style="font-size: 0.775rem; color: var(--text-secondary); margin-top: 2px;">${rf.detail}</div>
              </div>
            `).join("")
          }
        </div>
      </div>

      <div class="panel-card">
        <h4 style="color: var(--color-warning); margin-bottom: var(--space-3);">Operational Yellow Flags (${(memo.yellow_flags || []).length})</h4>
        <div style="display: flex; flex-direction: column; gap: var(--space-3);">
          ${(memo.yellow_flags || []).length === 0 ? '<p style="color: var(--text-muted); font-size: 0.85rem;">No operational warnings identified.</p>' :
            (memo.yellow_flags || []).map(yf => `
              <div style="padding: var(--space-3); background: var(--color-warning-bg); border-left: 3px solid var(--color-warning); border-radius: var(--radius-sm);">
                <div style="font-weight: 600; color: var(--color-warning); font-size: 0.85rem;">${yf.title}</div>
              </div>
            `).join("")
          }
        </div>
      </div>
    </div>

    <div class="panel-card">
      <h3 style="margin-bottom: var(--space-3);">Persisted Diligence Deliverables & Snapshots</h3>
      <div class="table-container">
        <table class="data-table" id="table-reports-history">
          <thead>
            <tr>
              <th>Deliverable Title</th>
              <th>Verdict</th>
              <th>Risk Score</th>
              <th>Generated At</th>
              <th style="text-align: right;">Download Formats</th>
            </tr>
          </thead>
          <tbody id="tbody-reports-history">
            <tr><td colspan="5" style="text-align: center; padding: 24px; color: var(--text-muted);">Loading report history...</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  `;

  async function loadReportsHistory() {
    const tbody = document.getElementById("tbody-reports-history");
    if (!tbody) return;

    try {
      const res = await fetch(`/api/v1/projects/${compId}/reports`);
      if (!res.ok) throw new Error("Failed to load reports");
      const reports = await res.json();

      if (!reports || reports.length === 0) {
        tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; padding: 30px; color: var(--text-muted);">No reports compiled yet. Click "Generate New Report Snapshot" above.</td></tr>';
      } else {
        tbody.innerHTML = reports.map(r => `
          <tr>
            <td><strong>${escapeHtml(r.title || "Technical Diligence Report")}</strong></td>
            <td><span class="badge ${r.deal_verdict === "BUY" ? "badge-success" : "badge-warning"}">${r.deal_verdict || "CONDITIONAL"}</span></td>
            <td class="font-mono">${r.risk_score != null ? r.risk_score + " / 100" : "--"}</td>
            <td style="font-size: 0.8rem; color: var(--text-secondary);">${r.created_at ? new Date(r.created_at).toLocaleString() : "--"}</td>
            <td style="text-align: right; white-space: nowrap;">
              <a href="${r.pdf_download_url}" target="_blank" class="btn btn-outline btn-sm" style="margin-left: 4px;">PDF</a>
              <a href="${r.json_download_url}" target="_blank" class="btn btn-outline btn-sm" style="margin-left: 4px;">JSON</a>
              <a href="${r.bundle_download_url}" target="_blank" class="btn btn-primary btn-sm" style="margin-left: 4px;">ZIP Bundle</a>
              <a href="${r.manifest_download_url}" target="_blank" class="btn btn-outline btn-sm" style="margin-left: 4px;">Manifest</a>
            </td>
          </tr>
        `).join("");
      }
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--color-danger); padding: 20px;">Error loading reports: ${err.message}</td></tr>`;
    }
  }

  const genBtn = document.getElementById("btn-generate-report-snapshot");
  if (genBtn) {
    genBtn.addEventListener("click", async () => {
      genBtn.disabled = true;
      genBtn.innerText = "Compiling Deliverables...";
      showToast("Compiling board-ready PDF, CycloneDX AIBOM, and verifiable signed bundle...", "info");
      try {
        const res = await fetch(`/api/v1/projects/${compId}/reports`, { method: "POST" });
        if (!res.ok) throw new Error(await extractErrorDetail(res, "Compilation failed"));
        const rep = await res.json();
        showToast(`Report compiled successfully! ID: ${rep.report_id.substring(0, 8)}...`, "success");
        await loadReportsHistory();
      } catch (err) {
        showToast("Error generating report: " + err.message, "danger");
      } finally {
        genBtn.disabled = false;
        genBtn.innerText = "📄 Generate New Report Snapshot";
      }
    });
  }

  await loadReportsHistory();
}
