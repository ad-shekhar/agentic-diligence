// View Controllers: Analytical Engines (Claims, Autonomy, Economics, Dependencies, AIBOM, Security, Defensibility, Stress, Comparison)

import { appState } from "../core/state.js";
import { escapeHtml, extractErrorDetail, showToast } from "../core/ui.js";

export async function renderClaimsView(container, compId) {
  let matrix = null;
  try {
    const res = await fetch(`/api/v1/companies/${compId}/claim-matrix`);
    if (res.ok) matrix = await res.json();
  } catch (err) {
    console.error(err);
  }

  const entries = matrix?.entries || [];
  const summary = matrix?.summary || {
    total_claims: 0,
    verified_count: 0,
    partially_verified_count: 0,
    contradicted_count: 0,
    insufficient_evidence_count: 0,
  };

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6); display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: var(--space-4);">
      <div>
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Claim Verification Matrix</h1>
        <p style="margin: 0; color: var(--text-secondary);">Mathematical verification comparing founder pitch assertions against statistical lower/upper bounds in software logs.</p>
      </div>
      <div style="display: flex; gap: var(--space-2);" id="claim-filter-pills">
        <button class="btn btn-sm btn-outline active-filter" data-verdict="all">All (${summary.total_claims})</button>
        <button class="btn btn-sm btn-outline pill-verified" data-verdict="VERIFIED">Verified (${summary.verified_count})</button>
        <button class="btn btn-sm btn-outline pill-partial" data-verdict="PARTIALLY_VERIFIED">Partial (${summary.partially_verified_count})</button>
        <button class="btn btn-sm btn-outline pill-contradicted" data-verdict="CONTRADICTED">Contradicted (${summary.contradicted_count})</button>
      </div>
    </div>

    <div class="table-container">
      <table class="data-table" id="claims-view-table">
        <thead>
          <tr>
            <th style="width: 110px;">Claim ID</th>
            <th style="width: 140px;">Dimension</th>
            <th>Stated Founder Pitch Claim</th>
            <th style="width: 180px;">Audit Verdict</th>
            <th>Mathematical Verification Reason</th>
          </tr>
        </thead>
        <tbody>
          ${entries.length === 0 ? '<tr><td colspan="5" style="text-align: center; padding: 40px; color: var(--text-muted);">No claim matrix entries evaluated.</td></tr>' :
            entries.map(e => `
              <tr data-verdict="${e.verification_verdict}">
                <td class="font-mono"><strong>${e.claim_id}</strong></td>
                <td><span class="badge badge-info">${e.target_dimension}</span></td>
                <td><strong>${e.verbatim_claim_text}</strong></td>
                <td>
                  <span class="badge ${e.verification_verdict === "VERIFIED" ? "pill-verified" : e.verification_verdict === "CONTRADICTED" ? "pill-contradicted" : "pill-partial"}">
                    ${e.verification_verdict}
                  </span>
                </td>
                <td style="font-size: 0.8rem; color: var(--text-secondary);">${e.verdict_reason}</td>
              </tr>
            `).join("")
          }
        </tbody>
      </table>
    </div>
  `;

  const filterBtns = container.querySelectorAll("#claim-filter-pills button");
  filterBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      filterBtns.forEach(b => b.classList.remove("active-filter"));
      btn.classList.add("active-filter");
      const v = btn.getAttribute("data-verdict");
      container.querySelectorAll("#claims-view-table tbody tr").forEach(r => {
        r.style.display = v === "all" || r.getAttribute("data-verdict") === v ? "" : "none";
      });
    });
  });
}

export function renderAutonomyView(container, _compId) {
  const p = appState.currentPackageData || {};
  const intv = p.interventions || {};

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Autonomy & Human Intervention Analysis</h1>
      <p style="margin: 0; color: var(--text-secondary);">Task segmentation, intervention classification, and reaction latency heuristic analysis.</p>
    </div>

    <div class="metric-grid">
      <div class="kpi-card">
        <div class="kpi-label">Measured Autonomy Rate</div>
        <div class="kpi-value" style="color: ${intv.autonomous_rate_pct < 80 ? "var(--color-warning)" : "var(--color-success)"};">${intv.autonomous_rate_pct ?? "--"}%</div>
        <div class="kpi-sub">Bounded lower estimate (honest baseline)</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Human Intervention Rate (HIR)</div>
        <div class="kpi-value">${intv.human_intervention_rate_pct ?? "--"}%</div>
        <div class="kpi-sub">${intv.human_interventions || 0} assisted tasks observed</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Total Tasks Segmented</div>
        <div class="kpi-value">${intv.total_traces || 0}</div>
        <div class="kpi-sub">From ${intv.total_traces || 0} trace executions</div>
      </div>
    </div>

    <div class="panel-card" style="margin-bottom: var(--space-6);">
      <h3 style="margin-bottom: var(--space-3);">Task Segmentation Breakdown</h3>
      <p style="font-size: 0.85rem; margin-bottom: var(--space-4);">
        Agentic Diligence divides runtime traces into atomic tasks using inter-span gap analysis. If a gap exceeds the reaction threshold without telemetry, it is marked <code>[UNKNOWN]</code> rather than falsely assumed to be autonomous.
      </p>
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr>
              <th>Task Classification</th>
              <th>Observed Evidence Standard</th>
              <th>Task Count</th>
              <th>Percentage Share</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><span class="badge badge-success">AUTONOMOUS</span></td>
              <td>Completed end-to-end with no human signal in telemetry spans.</td>
              <td class="font-mono">${(intv.total_traces || 0) - (intv.human_interventions || 0)}</td>
              <td><strong>${intv.autonomous_rate_pct ?? 0}%</strong></td>
            </tr>
            <tr>
              <td><span class="badge badge-danger">HUMAN EXPLICIT / INFERRED</span></td>
              <td>Human intervention recorded directly in spans or flagged by latency heuristic.</td>
              <td class="font-mono">${intv.human_interventions || 0}</td>
              <td><strong>${intv.human_intervention_rate_pct ?? 0}%</strong></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `;
}

export function renderEconomicsView(container, _compId) {
  const p = appState.currentPackageData || {};
  const econ = p.economics || {};

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Unit Economics & Cost Attribution</h1>
      <p style="margin: 0; color: var(--text-secondary);">Direct model expenditure, token efficiency ratios, and evaluation Trust Tax analysis.</p>
    </div>

    <div class="metric-grid">
      <div class="kpi-card">
        <div class="kpi-label">Cost Per Task (CPT)</div>
        <div class="kpi-value">$${Number(econ.telemetry_attributable_cost_per_task_usd || 0).toFixed(4)}</div>
        <div class="kpi-sub">Status: ${econ.overall_cost_status || "MEASURED"}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Monthly Run-Rate (Estimated)</div>
        <div class="kpi-value">$${Number(econ.estimated_monthly_spend_usd || 0).toLocaleString()}</div>
        <div class="kpi-sub">Based on observed trace volume</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Quality Check Trust Tax</div>
        <div class="kpi-value">${p.evaluation?.trust_tax_rate_pct ?? "--"}%</div>
        <div class="kpi-sub">Overhead spent on automated LLM judges</div>
      </div>
    </div>

    <div class="panel-card">
      <h3 style="margin-bottom: var(--space-3);">Token Economics & Model Expenditure</h3>
      <p style="font-size: 0.85rem; margin-bottom: var(--space-4);">Detailed pricing calculations using standardized v2026_09 provider rate cards:</p>
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr>
              <th>Provider / Model</th>
              <th>Prompt Tokens</th>
              <th>Completion Tokens</th>
              <th>Attributable Cost</th>
            </tr>
          </thead>
          <tbody>
            ${(p.dependencies?.providers || []).map(pr => `
              <tr>
                <td><strong>${pr.provider_name}</strong></td>
                <td class="font-mono">Observed in traces</td>
                <td class="font-mono">Observed in traces</td>
                <td class="font-mono" style="color: var(--accent-primary); font-weight: 600;">${pr.share_pct}% of Total Spend</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

export function renderDependenciesView(container, _compId) {
  const p = appState.currentPackageData || {};
  const dep = p.dependencies || {};
  const casc = p.cascades || {};

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Provider Dependencies & Cascades</h1>
      <p style="margin: 0; color: var(--text-secondary);">Vendor concentration index (HHI), single points of failure (SPOF), and retry loop cost multipliers.</p>
    </div>

    <div class="metric-grid">
      <div class="kpi-card">
        <div class="kpi-label">Vendor Concentration (HHI)</div>
        <div class="kpi-value" style="color: ${dep.hhi_score > 6000 ? "var(--color-danger)" : "var(--color-success)"};">${dep.hhi_score ?? "--"}</div>
        <div class="kpi-sub">${dep.concentration_level || "MODERATE"} Concentration</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Cascade Overrun Multiplier</div>
        <div class="kpi-value">${casc.avg_cost_multiplier_on_failure || 1.0}x</div>
        <div class="kpi-sub">${casc.cascade_frequency_pct || 0}% tasks trapped in retry loops</div>
      </div>
    </div>

    <div class="panel-card">
      <h3 style="margin-bottom: var(--space-3);">Cloud & Model Providers Inventory</h3>
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr>
              <th>Provider</th>
              <th>Share of Workload</th>
              <th>Risk Classification</th>
            </tr>
          </thead>
          <tbody>
            ${(dep.providers || []).map(pr => `
              <tr>
                <td><strong>${pr.provider_name}</strong></td>
                <td><strong>${pr.share_pct}%</strong></td>
                <td><span class="badge ${pr.share_pct > 70 ? "badge-danger" : "badge-info"}">${pr.share_pct > 70 ? "HIGH CONCENTRATION" : "BALANCED"}</span></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

export function renderAIBOMView(container, compId) {
  const p = appState.currentPackageData || {};
  const aibom = p.aibom || {};
  const models = aibom.models || [];
  const tools = aibom.tools || [];

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6); display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: var(--space-4);">
      <div>
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">AI Bill of Materials (AIBOM)</h1>
        <p style="margin: 0; color: var(--text-secondary);">Itemized software supply chain inventory exported to official OWASP CycloneDX 1.6.</p>
      </div>
      <div style="display: flex; gap: var(--space-3); flex-wrap: wrap;">
        <a href="/api/v1/companies/${compId}/aibom/cyclonedx?spec_version=1.6" target="_blank" class="btn btn-outline btn-sm">
          <span>↓</span> Download CycloneDX 1.6 JSON
        </a>
        <a href="/api/v1/projects/${compId}/aibom/spdx" target="_blank" class="btn btn-outline btn-sm">
          <span>↓</span> Download SPDX 3.0.1 JSON-LD
        </a>
      </div>
    </div>

    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-6);">
      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-3);">
          <h3>Foundation Models</h3>
          <span class="badge badge-info">${models.length} Models</span>
        </div>
        <div class="table-container">
          <table class="data-table">
            <thead><tr><th>Model</th><th>Provider</th><th>Calls</th></tr></thead>
            <tbody>
              ${models.length === 0 ? '<tr><td colspan="3" style="text-align: center; color: var(--text-muted);">No models detected.</td></tr>' :
                models.map(m => `<tr><td><strong>${m.model_name}</strong></td><td>${m.provider_name}</td><td class="font-mono">${m.call_count}</td></tr>`).join("")
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--space-3);">
          <h3>External Tools & Sandboxes</h3>
          <span class="badge badge-warning">${tools.length} Tools</span>
        </div>
        <div class="table-container">
          <table class="data-table">
            <thead><tr><th>Tool Name</th><th>Type</th><th>Failure Rate</th></tr></thead>
            <tbody>
              ${tools.length === 0 ? '<tr><td colspan="3" style="text-align: center; color: var(--text-muted);">No tools detected.</td></tr>' :
                tools.map(t => `<tr><td><strong>${t.tool_name}</strong></td><td><span class="badge badge-info">${t.tool_type}</span></td><td class="font-mono">${t.failure_rate_pct}%</td></tr>`).join("")
              }
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;
}

export function renderSecurityView(container, _compId) {
  const p = appState.currentPackageData || {};
  const risk = p.tool_risk || {};

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Tool Execution Risk & Blast Radius</h1>
      <p style="margin: 0; color: var(--text-secondary);">Auditing agent write permissions, database modification rights, and unconstrained execution privileges.</p>
    </div>

    <div class="metric-grid">
      <div class="kpi-card">
        <div class="kpi-label">Tool Risk Score</div>
        <div class="kpi-value" style="color: ${risk.tool_risk_score > 40 ? "var(--color-danger)" : "var(--color-success)"};">${risk.tool_risk_score ?? "--"} / 100</div>
        <div class="kpi-sub">Overall Hazard Level: ${risk.risk_level || "LOW"}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Total Tool Invocations</div>
        <div class="kpi-value">${risk.total_tool_calls ?? 0}</div>
        <div class="kpi-sub">Observed in runtime traces</div>
      </div>
    </div>
  `;
}

export function renderDefensibilityView(container, _compId) {
  const p = appState.currentPackageData || {};
  const moat = p.defensibility || {};

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">AI Moat & Defensibility Audit</h1>
      <p style="margin: 0; color: var(--text-secondary);">Proprietary scaffolding index vs. commodity prompt wrapper analysis.</p>
    </div>

    <div class="metric-grid">
      <div class="kpi-card">
        <div class="kpi-label">Moat Defensibility Score</div>
        <div class="kpi-value">${moat.moat_score ?? "--"} / 100</div>
        <div class="kpi-sub">${moat.moat_classification || "MODERATE"} DEFENSIBILITY</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Est. Time to Replicate</div>
        <div class="kpi-value">~${moat.estimated_replication_months ?? "--"} mos</div>
        <div class="kpi-sub">Engineering effort for competing team</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Est. Replication Cost</div>
        <div class="kpi-value">$${Number(moat.estimated_replication_cost_usd || 0).toLocaleString()}</div>
        <div class="kpi-sub">Total capital required to duplicate architecture</div>
      </div>
    </div>
  `;
}

export function renderStressTestView(container, _compId) {
  const p = appState.currentPackageData || {};
  const baseCost = Number(p.economics?.telemetry_attributable_cost_per_task_usd || 0.005);

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">What-If Financial Stress Simulator</h1>
      <p style="margin: 0; color: var(--text-secondary);">Simulate volume surges, token price shocks, and human operator wage impacts on fully-loaded gross margins.</p>
    </div>

    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-6);">
      <div class="panel-card">
        <h3 style="margin-bottom: var(--space-4);">Simulator Controls</h3>
        <div class="form-group">
          <label class="form-label">Task Volume Multiplier: <span id="val-vol" style="color: var(--accent-primary); font-weight: 700;">1.0x</span></label>
          <input type="range" id="sim-vol" min="1" max="10" step="0.5" value="1" style="width: 100%;">
        </div>
        <div class="form-group">
          <label class="form-label">Provider Token Price Shock: <span id="val-price" style="color: var(--color-warning); font-weight: 700;">0%</span></label>
          <input type="range" id="sim-price" min="-25" max="50" step="5" value="0" style="width: 100%;">
        </div>
        <div class="form-group">
          <label class="form-label">Human Operator Hourly Wage: <span id="val-wage" style="color: var(--text-primary); font-weight: 700;">$28/hr</span></label>
          <input type="range" id="sim-wage" min="15" max="60" step="1" value="28" style="width: 100%;">
        </div>
      </div>

      <div class="panel-card" style="background: var(--bg-surface-2);">
        <h3 style="margin-bottom: var(--space-4);">Projected Financial Impact</h3>
        <div style="display: flex; flex-direction: column; gap: var(--space-3);">
          <div style="display: flex; justify-content: space-between;">
            <span style="color: var(--text-secondary);">Stressed LLM Cost/Task:</span>
            <span class="font-mono" id="out-llm" style="font-weight: 700;">$${baseCost.toFixed(4)}</span>
          </div>
          <div style="display: flex; justify-content: space-between;">
            <span style="color: var(--text-secondary);">Stressed Fully-Loaded Cost:</span>
            <span class="font-mono" id="out-loaded" style="font-weight: 700; color: var(--accent-secondary);">$${(baseCost * 1.5).toFixed(4)}</span>
          </div>
          <div style="display: flex; justify-content: space-between;">
            <span style="color: var(--text-secondary);">Projected Gross Margin:</span>
            <span class="font-mono" id="out-margin" style="font-weight: 700; color: var(--color-success);">68.4%</span>
          </div>
        </div>
      </div>
    </div>
  `;

  const sVol = container.querySelector("#sim-vol");
  const sPrice = container.querySelector("#sim-price");
  const sWage = container.querySelector("#sim-wage");

  function recalc() {
    const vol = parseFloat(sVol.value);
    const priceShock = parseFloat(sPrice.value);
    const wage = parseFloat(sWage.value);

    container.querySelector("#val-vol").innerText = `${vol.toFixed(1)}x`;
    container.querySelector("#val-price").innerText = `${priceShock > 0 ? "+" : ""}${priceShock}%`;
    container.querySelector("#val-wage").innerText = `$${wage}/hr`;

    const stressedLlm = baseCost * (1 + priceShock / 100.0);
    const humanOverhead = (wage / 28.0) * 0.003;
    const fullyLoaded = stressedLlm + humanOverhead;
    const margin = Math.max(0, 100 - (fullyLoaded / 0.05) * 100);

    container.querySelector("#out-llm").innerText = `$${stressedLlm.toFixed(4)}`;
    container.querySelector("#out-loaded").innerText = `$${fullyLoaded.toFixed(4)}`;
    container.querySelector("#out-margin").innerText = `${margin.toFixed(1)}%`;
  }

  sVol.addEventListener("input", recalc);
  sPrice.addEventListener("input", recalc);
  sWage.addEventListener("input", recalc);
}

export function renderComparisonView(container, compId) {
  const peerTargets = (appState.companiesList || []).filter(
    c => c.id !== compId && c.id !== appState.currentPackageData?.company?.id
  );
  const peerOptionsHtml = peerTargets
    .map(c => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)} (${c.trace_count || 0} traces)</option>`)
    .join("");

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6);">
      <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Head-to-Head Diligence Comparison</h1>
      <p style="margin: 0; color: var(--text-secondary);">Side-by-side comparative technical diligence audit between two AI agent targets.</p>
    </div>

    <div class="panel-card" style="margin-bottom: var(--space-6);">
      <div style="display: flex; gap: var(--space-4); align-items: flex-end; margin-bottom: var(--space-4); flex-wrap: wrap;">
        <div class="form-group" style="flex: 1; margin: 0;">
          <label class="form-label">Target A (Current):</label>
          <input type="text" class="form-control" value="${escapeHtml(appState.currentPackageData?.company?.name || compId)}" disabled>
        </div>
        <div class="form-group" style="flex: 1; margin: 0;">
          <label class="form-label" for="select-comp-b">Compare Against Target B:</label>
          <select id="select-comp-b" class="form-control">
            ${peerOptionsHtml}
            <option value="scenario_b">Company B (Verified High Automation 96% AI)</option>
            <option value="scenario_c">Company C (Falsified Pitch Claims, 80% Human)</option>
            <option value="scenario_f">Company F (98% Single-Provider Lock-in)</option>
            <option value="scenario_j">Company J (90% Self-Hosted Local Models)</option>
          </select>
        </div>
        <button id="btn-run-compare" class="btn btn-primary">Compare Targets →</button>
      </div>

      <div id="compare-results-container">
        <div style="padding: 30px; text-align: center; color: var(--text-muted);">
          Click "Compare Targets" to generate side-by-side dimensional audit.
        </div>
      </div>
    </div>
  `;

  const btn = container.querySelector("#btn-run-compare");
  btn.addEventListener("click", async () => {
    const targetB = container.querySelector("#select-comp-b").value;
    btn.innerText = "Comparing...";
    btn.disabled = true;

    try {
      const res = await fetch(`/api/v1/comparison?target_a=${encodeURIComponent(compId)}&target_b=${encodeURIComponent(targetB)}`);
      if (!res.ok) throw new Error(await extractErrorDetail(res, "Comparison calculation failed"));
      const data = await res.json();

      const resContainer = container.querySelector("#compare-results-container");
      resContainer.innerHTML = `
        <div style="margin-top: var(--space-4);">
          <h3 style="margin-bottom: var(--space-3);">${escapeHtml(data.comparison_title || "Target Comparison Matrix")}</h3>
          <div class="table-container">
            <table class="data-table">
              <thead><tr><th>Dimension</th><th>Target A</th><th>Target B</th><th>Advantage</th></tr></thead>
              <tbody>
                ${(data.matrix || []).map(row => `
                  <tr>
                    <td><strong>${escapeHtml(row.dimension)}</strong></td>
                    <td class="font-mono">${escapeHtml(row.target_a_value)}</td>
                    <td class="font-mono">${escapeHtml(row.target_b_value)}</td>
                    <td><span class="badge badge-success">${escapeHtml(row.advantage)}</span></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;
    } catch (err) {
      showToast("Error comparing targets: " + err.message, "error");
    } finally {
      btn.innerText = "Compare Targets →";
      btn.disabled = false;
    }
  });
}
