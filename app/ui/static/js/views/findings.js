// View Controller: Diligence Findings & Risk Register (/app/projects/{id}/findings)

import { escapeHtml, extractErrorDetail, showToast } from "../core/ui.js";

export async function renderFindingsRegisterView(container, compId) {
  let activeSeverity = "ALL";
  let activeEngine = "ALL";

  container.innerHTML = `
    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: var(--space-6); flex-wrap: wrap; gap: var(--space-4);">
      <div>
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Diligence Findings & Risk Register</h1>
        <p style="margin: 0; color: var(--text-secondary);">Synthesized architectural risks, verification discrepancies, single points of failure, and security blast radiuses.</p>
      </div>
      <div style="display: flex; gap: var(--space-2);">
        <button class="btn btn-primary btn-sm" id="btn-findings-run-assessment">
          <span>▶</span> Run Fresh Assessment
        </button>
      </div>
    </div>

    <div class="panel-card" style="margin-bottom: var(--space-6); padding: var(--space-4);">
      <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: var(--space-4);">
        <div style="display: flex; gap: var(--space-2); align-items: center;" id="findings-severity-filters">
          <span style="font-size: 0.8rem; color: var(--text-muted); margin-right: 4px;">Severity:</span>
          <button class="btn btn-sm btn-primary filter-sev" data-sev="ALL">All</button>
          <button class="btn btn-sm btn-secondary filter-sev" data-sev="CRITICAL">Critical</button>
          <button class="btn btn-sm btn-secondary filter-sev" data-sev="HIGH">High</button>
          <button class="btn btn-sm btn-secondary filter-sev" data-sev="MEDIUM">Medium</button>
          <button class="btn btn-sm btn-secondary filter-sev" data-sev="LOW">Low</button>
        </div>
        <div style="display: flex; gap: var(--space-2); align-items: center;">
          <span style="font-size: 0.8rem; color: var(--text-muted);">Engine:</span>
          <select id="findings-engine-filter" class="form-control" style="width: 180px; font-size: 0.8rem; padding: 4px 8px;">
            <option value="ALL">All Engines</option>
            <option value="autonomy">Autonomy & HIR</option>
            <option value="economics">Unit Economics</option>
            <option value="evaluation">Evaluation Overhead</option>
            <option value="dependencies">Dependencies & SPOF</option>
            <option value="cascades">Failure Cascades</option>
            <option value="tool_risk">Tool Security</option>
            <option value="defensibility">Defensibility</option>
            <option value="memo">Investment Committee</option>
          </select>
        </div>
      </div>
    </div>

    <div id="findings-cards-container">
      <div style="text-align: center; padding: 40px; color: var(--text-muted);">Loading findings register...</div>
    </div>
  `;

  async function triggerAssessment() {
    showToast("Executing diligence assessment across all 10 analytical engines...", "info");
    try {
      const res = await fetch(`/api/v1/projects/${compId}/assessments`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ trigger_type: "MANUAL" }),
      });
      if (!res.ok) throw new Error(await extractErrorDetail(res, "Assessment failed"));
      const data = await res.json();
      showToast(
        `Assessment Complete! Status: ${data.status} (${(data.findings || []).length} findings, verdict: ${data.summary_verdict})`,
        "success"
      );
      await loadFindings();
    } catch (err) {
      showToast("Error: " + err.message, "danger");
    }
  }

  async function loadFindings() {
    const cardsContainer = document.getElementById("findings-cards-container");
    if (!cardsContainer) return;

    try {
      let url = `/api/v1/projects/${compId}/findings?`;
      if (activeSeverity !== "ALL") url += `severity=${activeSeverity}&`;
      if (activeEngine !== "ALL") url += `engine_key=${activeEngine}&`;

      const res = await fetch(url);
      if (!res.ok) throw new Error("Failed to load findings");
      const findings = await res.json();

      if (!findings || findings.length === 0) {
        cardsContainer.innerHTML = `
          <div class="panel-card" style="text-align: center; padding: 60px;">
            <div style="font-size: 2.25rem; margin-bottom: var(--space-2);">🛡️</div>
            <h3 style="margin-bottom: var(--space-2);">No Findings Matching Filter</h3>
            <p style="color: var(--text-secondary); max-width: 480px; margin: 0 auto var(--space-4);">No active risks or anomalies logged matching the selected filter criteria. Run an assessment to execute analytical engines across all traces.</p>
            <button class="btn btn-primary btn-sm" id="btn-findings-empty-run">▶ Run Diligence Assessment</button>
          </div>
        `;
        document.getElementById("btn-findings-empty-run")?.addEventListener("click", triggerAssessment);
        return;
      }

      cardsContainer.innerHTML = `
        <div style="display: flex; flex-direction: column; gap: var(--space-4);">
          ${findings.map(f => {
            let badgeClass = "badge-info";
            if (f.severity === "CRITICAL") badgeClass = "badge-danger";
            else if (f.severity === "HIGH") badgeClass = "badge-warning";

            return `
              <div class="card" style="border-left: 4px solid var(--color-${f.severity === "CRITICAL" ? "danger" : f.severity === "HIGH" ? "warning" : "primary"});">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2); flex-wrap: wrap; gap: var(--space-2);">
                  <div style="display: flex; align-items: center; gap: var(--space-2);">
                    <span class="badge ${badgeClass}">${escapeHtml(f.severity)}</span>
                    <span class="badge badge-secondary font-mono" style="font-size: 0.725rem;">${escapeHtml(f.engine_key)}</span>
                    <h3 style="margin: 0; font-size: 1.05rem;">${escapeHtml(f.title)}</h3>
                  </div>
                  <span style="font-size: 0.75rem; color: var(--text-muted); font-family: var(--font-mono);">${f.created_at ? new Date(f.created_at).toLocaleDateString() : ""}</span>
                </div>
                <p style="margin-bottom: var(--space-3); color: var(--text-primary); font-size: 0.875rem; line-height: 1.5;">${escapeHtml(f.description)}</p>
                ${f.recommendation ? `
                  <div style="padding: var(--space-3); background: var(--bg-surface-2); border-radius: var(--radius-sm); font-size: 0.8rem; color: var(--text-secondary); border: 1px solid var(--border-default);">
                    <strong style="color: var(--text-primary);">Remediation Recommendation:</strong> ${escapeHtml(f.recommendation)}
                  </div>
                ` : ""}
              </div>
            `;
          }).join("")}
        </div>
      `;
    } catch (err) {
      cardsContainer.innerHTML = `<div class="panel-card" style="color: var(--color-danger); text-align: center; padding: 40px;">Failed to load findings: ${err.message}</div>`;
    }
  }

  document.getElementById("btn-findings-run-assessment")?.addEventListener("click", triggerAssessment);

  document.querySelectorAll(".filter-sev").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter-sev").forEach(b => {
        b.classList.remove("btn-primary");
        b.classList.add("btn-secondary");
      });
      btn.classList.remove("btn-secondary");
      btn.classList.add("btn-primary");
      activeSeverity = btn.getAttribute("data-sev");
      loadFindings();
    });
  });

  document.getElementById("findings-engine-filter")?.addEventListener("change", (e) => {
    activeEngine = e.target.value;
    loadFindings();
  });

  await loadFindings();
}
