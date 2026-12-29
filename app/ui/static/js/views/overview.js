// View Controller: Workspace Overview (/app) & Project Overview (/app/projects/{id})

import { ensureProjectLoaded, loadCompaniesList } from "../core/api.js";
import { appState } from "../core/state.js";
import { escapeHtml, extractErrorDetail, showToast, updateTargetSwitcher } from "../core/ui.js";

export function renderOverviewView(container, navigateTo) {
  const companiesList = appState.companiesList;
  const totalProjects = companiesList.length;
  const totalTraces = companiesList.reduce((acc, c) => acc + (c.trace_count || 0), 0);

  container.innerHTML = `
    <div style="margin-bottom: var(--space-8);">
      <div style="display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: var(--space-4);">
        <div>
          <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Workspace Overview</h1>
          <p style="margin: 0; color: var(--text-secondary);">Enterprise technical diligence cockpit for autonomous AI agent systems.</p>
        </div>
        <div style="display: flex; gap: var(--space-3);">
          <button id="btn-quick-ingest" class="btn btn-secondary"><span>↑</span> Ingest Telemetry</button>
          <a href="/app/projects/new" class="btn btn-primary"><span>+</span> New Evaluation Audit</a>
        </div>
      </div>
    </div>

    <div class="metric-grid">
      <div class="kpi-card">
        <div class="kpi-label">Diligence Projects</div>
        <div class="kpi-value">${totalProjects}</div>
        <div class="kpi-sub">${totalProjects} targets audited in catalog</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Telemetry Traces</div>
        <div class="kpi-value">${totalTraces}</div>
        <div class="kpi-sub">Normalized OTel v1.28.0 spans</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Active Collector</div>
        <div class="kpi-value" style="color: var(--color-success); font-size: 1.25rem;">ONLINE</div>
        <div class="kpi-sub">POST /v1/traces (SHA-256 enabled)</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Pricing Rate Card</div>
        <div class="kpi-value" style="font-size: 1.25rem;">v2026_09</div>
        <div class="kpi-sub">Standardized Sep 2026 LLM pricing</div>
      </div>
    </div>

    <div style="display: grid; grid-template-columns: 2fr 1fr; gap: var(--space-6); margin-bottom: var(--space-8);">
      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-4);">
          <h3>Recent Diligence Evaluations</h3>
          <a href="/app/projects" style="font-size: 0.8rem;">View All Projects →</a>
        </div>
        <div class="table-container" style="border: none;">
          <table class="data-table">
            <thead>
              <tr>
                <th>Target Company</th>
                <th>Traces</th>
                <th>Created</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              ${companiesList.length === 0 ? '<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 30px;">No evaluations created yet. Launch one below!</td></tr>' :
                companiesList.slice(0, 5).map(c => `
                  <tr>
                    <td><strong>${escapeHtml(c.name)}</strong></td>
                    <td><span class="badge badge-info font-mono">${c.trace_count} traces</span></td>
                    <td style="color: var(--text-muted);">${c.created_at ? new Date(c.created_at).toLocaleDateString() : "Recent"}</td>
                    <td><span class="badge ${c.status === "COMPLETED" ? "badge-success" : "badge-warning"}">${escapeHtml(c.status)}</span></td>
                    <td><a href="/app/projects/${encodeURIComponent(c.id)}" class="btn btn-sm btn-outline">Open Audit →</a></td>
                  </tr>
                `).join("")
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel-card">
        <h3 style="margin-bottom: var(--space-3);">Run Benchmark Preset</h3>
        <p style="font-size: 0.825rem; margin-bottom: var(--space-4);">Instantly launch an audit against a seeded ground-truth benchmark target:</p>
        <div style="display: flex; flex-direction: column; gap: var(--space-3);">
          <button class="btn btn-secondary btn-sm btn-quick-scenario" data-scenario="scenario_a" style="justify-content: flex-start; text-align: left;">
            <div>
              <div style="font-weight: 600;">AcmeAI (Scenario A)</div>
              <div style="font-size: 0.75rem; color: var(--text-muted);">Realistic benchmark with 26% human intervention</div>
            </div>
          </button>
          <button class="btn btn-secondary btn-sm btn-quick-scenario" data-scenario="scenario_b" style="justify-content: flex-start; text-align: left;">
            <div>
              <div style="font-weight: 600;">Company B (Scenario B)</div>
              <div style="font-size: 0.75rem; color: var(--text-muted);">Verified high automation (96% AI execution)</div>
            </div>
          </button>
          <button class="btn btn-secondary btn-sm btn-quick-scenario" data-scenario="scenario_c" style="justify-content: flex-start; text-align: left;">
            <div>
              <div style="font-weight: 600;">Company C (Scenario C)</div>
              <div style="font-size: 0.75rem; color: var(--text-muted);">Falsified pitch deck claims (80% human labor)</div>
            </div>
          </button>
        </div>
      </div>
    </div>
  `;

  container.querySelectorAll(".btn-quick-scenario").forEach(btn => {
    btn.addEventListener("click", async () => {
      const scenario = btn.getAttribute("data-scenario");
      const origHtml = btn.innerHTML;
      btn.innerText = "Running benchmark...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/v1/scenarios/${scenario}/run?sample_size=100`);
        if (!res.ok) throw new Error(await extractErrorDetail(res, `HTTP ${res.status}`));
        const data = await res.json();
        showToast(`Audit for ${data.company?.name || scenario} loaded!`, "success");
        await loadCompaniesList(() => updateTargetSwitcher(navigateTo));
        navigateTo(`/app/projects/${data.company?.id}`);
      } catch (err) {
        showToast("Error running benchmark: " + err.message, "error");
        btn.innerHTML = origHtml;
        btn.disabled = false;
      }
    });
  });

  const quickIngest = container.querySelector("#btn-quick-ingest");
  if (quickIngest) {
    quickIngest.addEventListener("click", () => {
      document.getElementById("modal-upload")?.classList.add("open");
    });
  }
}

export function renderProjectOverviewView(container, compId) {
  const p = appState.currentPackageData;
  if (!p) {
    container.innerHTML = '<div class="panel-card" style="text-align: center; padding: 40px;"><p>Target evaluation data not found.</p><a href="/app/projects" class="btn btn-secondary">Return to Catalog</a></div>';
    return;
  }

  const comp = p.company || {};
  const intv = p.interventions || {};
  const econ = p.economics || {};
  const casc = p.cascades || {};
  const memo = p.memo || {};

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6); display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: var(--space-4);">
      <div>
        <div style="display: flex; align-items: center; gap: var(--space-3); margin-bottom: var(--space-1);">
          <h1 style="font-size: 1.75rem; margin: 0;">${escapeHtml(comp.name)}</h1>
          <span class="badge badge-success font-mono">${intv.total_traces || 0} Traces Audited</span>
        </div>
        <p style="margin: 0; color: var(--text-secondary);">Observation Window: ${p.observation_window || "Last 30 Days"} | Rate Card: ${p.report_metadata?.pricing_version || "v2026_09"}</p>
      </div>
      <div style="display: flex; gap: var(--space-2); align-items: center;">
        <button class="btn btn-primary btn-sm" id="btn-run-assessment-overview">
          <span>▶</span> Run Diligence Assessment
        </button>
        <a href="/app/projects/${compId}/findings" class="btn btn-secondary btn-sm">🚩 Findings Register</a>
        <a href="/app/projects/${compId}/reports" class="btn btn-secondary btn-sm">📄 Downloads & Memo</a>
      </div>
    </div>

    <div class="metric-grid">
      <div class="kpi-card">
        <div class="kpi-label">True Autonomy Rate</div>
        <div class="kpi-value" style="color: ${intv.autonomous_rate_pct < 80 ? "var(--color-warning)" : "var(--color-success)"};">${intv.autonomous_rate_pct ?? "--"}%</div>
        <div class="kpi-sub">${intv.human_intervention_rate_pct ?? "--"}% Human Help Rate (HIR)</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Cost Per Task (CPT)</div>
        <div class="kpi-value">$${Number(econ.telemetry_attributable_cost_per_task_usd || 0).toFixed(4)}</div>
        <div class="kpi-sub">Cost Status: ${econ.overall_cost_status || "MEASURED"}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Cascade Overrun</div>
        <div class="kpi-value">${casc.avg_cost_multiplier_on_failure || 1.0}x</div>
        <div class="kpi-sub">${casc.cascade_frequency_pct || 0}% tasks in retry loops</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Diligence Risk Score</div>
        <div class="kpi-value" style="color: ${memo.diligence_risk_score > 50 ? "var(--color-danger)" : "var(--color-success)"};">${memo.diligence_risk_score ?? "--"} / 100</div>
        <div class="kpi-sub">${memo.risk_classification || "MODERATE"} RISK (${memo.deal_verdict || "CONDITIONAL"})</div>
      </div>
    </div>

    <div class="panel-card" style="margin-bottom: var(--space-6); display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: var(--space-4);">
      <div>
        <div style="display: flex; align-items: center; gap: var(--space-2); margin-bottom: 2px;">
          <h4 style="margin: 0;">Automated Diligence Engine Status</h4>
          <span class="badge badge-success">Orchestrator Ready</span>
        </div>
        <p style="margin: 0; font-size: 0.8rem; color: var(--text-secondary);">10 analytical engines ready to verify pitch deck claims against execution traces.</p>
      </div>
      <div style="display: flex; gap: var(--space-2);">
        <a href="/app/projects/${compId}/evidence" class="btn btn-outline btn-sm">Ingest Traces</a>
        <a href="/app/projects/${compId}/findings" class="btn btn-secondary btn-sm">View Risk Register</a>
      </div>
    </div>

    <div style="margin-bottom: var(--space-8);">
      <h3 style="margin-bottom: var(--space-4);">Analytical Diligence Modules</h3>
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: var(--space-4);">
        <a href="/app/projects/${compId}/claims" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">1. Claim Verification</h4>
            <span class="badge badge-info">${(p.claims || []).length} Claims</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Compares founder pitch statements against mathematical facts in software flight recorder logs.</p>
        </a>

        <a href="/app/projects/${compId}/autonomy" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">2. Autonomy & Intervention</h4>
            <span class="badge badge-warning">${intv.autonomous_rate_pct}% Autonomous</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Task segmentation, assisted task counts, and human latency delay heuristics.</p>
        </a>

        <a href="/app/projects/${compId}/economics" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">3. Unit Economics</h4>
            <span class="badge badge-info">$${Number(econ.telemetry_attributable_cost_per_task_usd || 0).toFixed(4)}/task</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Cost per task, token efficiency ratios, and automated evaluation Trust Tax overhead.</p>
        </a>

        <a href="/app/projects/${compId}/dependencies" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">4. Dependencies & SPOF</h4>
            <span class="badge badge-warning">HHI: ${p.dependencies?.hhi_score || "--"}</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Single points of failure, provider lock-in, and failure cascade multipliers.</p>
        </a>

        <a href="/app/projects/${compId}/aibom" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">5. AIBOM (CycloneDX)</h4>
            <span class="badge badge-success">OWASP 1.6</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Itemized supply chain inventory of foundation models, external tools, vector stores, and checkpoints.</p>
        </a>

        <a href="/app/projects/${compId}/evidence" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">6. Proof & Evidence Graph</h4>
            <span class="badge badge-success">SHA-256 Provenance</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Cryptographic chain of custody connecting high-level conclusions directly to raw telemetry spans.</p>
        </a>

        <a href="/app/projects/${compId}/security" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">7. Tool Safety & Blast Radius</h4>
            <span class="badge badge-danger">Risk: ${p.tool_risk?.risk_level || "LOW"}</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Privilege level classification auditing write actions, bash execution, and unconstrained access.</p>
        </a>

        <a href="/app/projects/${compId}/defensibility" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">8. Moat & Defensibility</h4>
            <span class="badge badge-info">Moat: ${p.defensibility?.moat_score || "--"}/100</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Proprietary scaffolding complexity, model weight sovereignty, and estimated replication cost.</p>
        </a>

        <a href="/app/projects/${compId}/stress-test" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">9. Stress Simulator</h4>
            <span class="badge badge-warning">What-If Financials</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Simulates volume surges (5x-10x), provider token price shocks (+25%), and human operator wages.</p>
        </a>

        <a href="/app/projects/${compId}/reports" class="card" style="text-decoration: none;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-2);">
            <h4 style="margin: 0; color: var(--text-primary);">10. Deal Memo & Exports</h4>
            <span class="badge badge-primary">IC Memo & ZIP</span>
          </div>
          <p style="font-size: 0.8rem; margin: 0; color: var(--text-secondary);">Executive Investment Committee memo, PDF report, JSON package, and signed evidence bundle.</p>
        </a>
      </div>
    </div>
  `;

  const runBtn = container.querySelector("#btn-run-assessment-overview");
  if (runBtn) {
    runBtn.addEventListener("click", async () => {
      runBtn.disabled = true;
      runBtn.innerText = "Executing Engines...";
      showToast("Running full assessment across all 10 analytical engines...", "info");
      try {
        const res = await fetch(`/api/v1/projects/${compId}/assessments`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ trigger_type: "MANUAL" }),
        });
        if (res.ok) {
          const data = await res.json();
          showToast(
            `Assessment Complete! Status: ${data.status} (${(data.findings || []).length} findings, verdict: ${data.summary_verdict})`,
            "success"
          );
          appState.currentPackageData = null;
          await ensureProjectLoaded(compId);
          renderProjectOverviewView(container, compId);
        } else {
          const err = await res.json();
          throw new Error(err.detail || "Assessment failed");
        }
      } catch (e) {
        showToast("Assessment Error: " + e.message, "danger");
      } finally {
        runBtn.disabled = false;
        runBtn.innerText = "▶ Run Diligence Assessment";
      }
    });
  }
}
