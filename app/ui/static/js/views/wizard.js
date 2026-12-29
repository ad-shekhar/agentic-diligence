// View Controller: New Evaluation Wizard (/app/projects/new)

import { loadCompaniesList } from "../core/api.js";
import { extractErrorDetail, showToast, updateTargetSwitcher } from "../core/ui.js";

export function renderNewProjectView(container, navigateTo) {
  container.innerHTML = `
    <div style="max-width: 800px; margin: 0 auto;">
      <div style="margin-bottom: var(--space-6);">
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Start a New Diligence Evaluation</h1>
        <p style="color: var(--text-secondary); margin: 0;">Configure a genuine custom target evaluation or run a calibrated ground-truth benchmark.</p>
      </div>

      <div class="panel-card" style="box-shadow: var(--shadow-lg);">
        <div style="margin-bottom: var(--space-6);">
          <label class="form-label">Step 1: Choose Evaluation Type</label>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-4); margin-top: var(--space-2);">
            <label class="card" style="cursor: pointer; border: 2px solid var(--accent-primary); background: var(--bg-surface-2);" id="wiz-card-bench">
              <input type="radio" name="wiz_type" value="benchmark" checked style="margin-bottom: var(--space-2);">
              <h4 style="color: var(--accent-primary);">Ground-Truth Benchmark</h4>
              <p style="font-size: 0.8rem; margin: 0;">Evaluate against pre-seeded scenarios with known ground-truth outcomes.</p>
            </label>
            <label class="card" style="cursor: pointer; border: 1px solid var(--border-default);" id="wiz-card-custom">
              <input type="radio" name="wiz_type" value="custom" style="margin-bottom: var(--space-2);">
              <h4>Live OTel Ingestion Target</h4>
              <p style="font-size: 0.8rem; margin: 0;">Create a clean diligence container ready to receive live OpenTelemetry or MCP traces.</p>
            </label>
          </div>
        </div>

        <div id="wiz-sec-bench" style="margin-bottom: var(--space-6);">
          <div class="card" style="background: rgba(99, 133, 245, 0.08); border-color: rgba(99, 133, 245, 0.25); margin-bottom: var(--space-4); padding: var(--space-3) var(--space-4);">
            <span style="font-size: 0.8rem; color: var(--accent-primary); font-weight: 600;">ℹ️ SAMPLE BENCHMARK DATA DISCLOSURE:</span>
            <p style="font-size: 0.775rem; color: var(--text-secondary); margin: var(--space-1) 0 0 0;">
              Benchmark scenarios run against synthetic software flight recorder traces with calibrated ground-truth behavior.
            </p>
          </div>
          <div class="form-group">
            <label class="form-label" for="wiz-select-scenario">Select Benchmark Preset:</label>
            <select id="wiz-select-scenario" class="form-control">
              <option value="scenario_a" selected>AcmeAI Target (Scenario A — Realistic Overruns & 26% Human Intervention)</option>
              <option value="scenario_b">Company B (Scenario B — Verified High Automation 96% AI Execution)</option>
              <option value="scenario_c">Company C (Scenario C — Falsified Pitch Claims, 80% Human Dependency)</option>
              <option value="scenario_f">Company F (Scenario F — 98% Single-Provider OpenAI Vendor Lock-in)</option>
              <option value="scenario_i">Company I (Scenario I — Multi-Cloud Resilient Provider Distribution)</option>
              <option value="scenario_j">Company J (Scenario J — 90% Self-Hosted Local Weights & Defensible Moat)</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label" for="wiz-sample-size">Trace Sample Size:</label>
            <input type="number" id="wiz-sample-size" class="form-control" value="100" min="20" max="500">
          </div>
        </div>

        <div id="wiz-sec-custom" style="display: none; margin-bottom: var(--space-6);">
          <div class="card" style="background: rgba(57, 185, 165, 0.08); border-color: rgba(57, 185, 165, 0.25); margin-bottom: var(--space-4); padding: var(--space-3) var(--space-4);">
            <span style="font-size: 0.8rem; color: var(--accent-secondary); font-weight: 600;">🛡️ VERIFIABLE RUNTIME AUDIT CONTAINER:</span>
            <p style="font-size: 0.775rem; color: var(--text-secondary); margin: var(--space-1) 0 0 0;">
              Zero mock data will be injected. Create a clean project container ready for trace ingestion via OTel collector or file upload.
            </p>
          </div>
          <div class="form-group">
            <label class="form-label" for="wiz-custom-name">Target Company / Project Name:</label>
            <input type="text" id="wiz-custom-name" class="form-control" placeholder="e.g. NexusFlow AI">
          </div>
          <div class="form-group">
            <label class="form-label" for="wiz-custom-role">Agent System / Workload Description:</label>
            <input type="text" id="wiz-custom-role" class="form-control" placeholder="e.g. Autonomous Customer Support Tier-1">
          </div>
          <div class="form-group">
            <label class="form-label" for="wiz-custom-framework">Primary Agent Framework:</label>
            <select id="wiz-custom-framework" class="form-control">
              <option value="LangGraph / LangChain">LangGraph / LangChain</option>
              <option value="CrewAI Hierarchical">CrewAI Hierarchical Agent</option>
              <option value="Claude MCP Observer">Claude Desktop / MCP Observer</option>
              <option value="Custom OpenTelemetry">Custom In-House Python Loop</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label" for="wiz-custom-scope">Assessment Scope / Stated Objectives:</label>
            <input type="text" id="wiz-custom-scope" class="form-control" placeholder="e.g. Verify stated 90% autonomy claim and unit economics">
          </div>
        </div>

        <div style="display: flex; justify-content: flex-end; gap: var(--space-3); border-top: 1px solid var(--border-default); padding-top: var(--space-5);">
          <a href="/app/projects" class="btn btn-secondary">Cancel</a>
          <button id="wiz-btn-submit" class="btn btn-primary btn-lg">Launch Evaluation Workspace →</button>
        </div>
      </div>
    </div>
  `;

  const rBench = container.querySelector('input[value="benchmark"]');
  const rCustom = container.querySelector('input[value="custom"]');
  const sBench = container.querySelector("#wiz-sec-bench");
  const sCustom = container.querySelector("#wiz-sec-custom");
  const cBench = container.querySelector("#wiz-card-bench");
  const cCustom = container.querySelector("#wiz-card-custom");

  rBench.addEventListener("change", () => {
    sBench.style.display = "block";
    sCustom.style.display = "none";
    cBench.style.borderColor = "var(--accent-primary)";
    cCustom.style.borderColor = "var(--border-default)";
  });

  rCustom.addEventListener("change", () => {
    sBench.style.display = "none";
    sCustom.style.display = "block";
    cCustom.style.borderColor = "var(--accent-primary)";
    cBench.style.borderColor = "var(--border-default)";
  });

  const submitBtn = container.querySelector("#wiz-btn-submit");
  submitBtn.addEventListener("click", async () => {
    submitBtn.innerText = "Initializing project...";
    submitBtn.disabled = true;

    try {
      if (rBench.checked) {
        const sc = container.querySelector("#wiz-select-scenario").value;
        const size = container.querySelector("#wiz-sample-size").value || 100;
        const res = await fetch(`/api/v1/scenarios/${sc}/run?sample_size=${size}`);
        if (!res.ok) throw new Error(await extractErrorDetail(res, "Benchmark scenario run failed with status " + res.status));
        const data = await res.json();
        showToast("Benchmark evaluation successfully compiled!", "success");
        await loadCompaniesList(() => updateTargetSwitcher(navigateTo));
        navigateTo(`/app/projects/${data.company?.id}`);
      } else {
        const targetName = container.querySelector("#wiz-custom-name").value.trim() || "Custom AI Target";
        const role = container.querySelector("#wiz-custom-role").value.trim() || targetName;
        const framework = container.querySelector("#wiz-custom-framework").value;
        const scope = container.querySelector("#wiz-custom-scope").value.trim();

        const res = await fetch("/api/v1/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: `${targetName} Diligence`,
            target_name: targetName,
            target_system: role,
            framework,
            target_type: "autonomous_agent",
            description: `Diligence audit container for ${targetName}.`,
            assessment_scope: scope,
          }),
        });

        if (!res.ok) {
          const errData = await res.json();
          throw new Error(errData.detail || "Failed to create project");
        }

        const proj = await res.json();
        showToast(`Project '${proj.name}' initialized!`, "success");
        await loadCompaniesList(() => updateTargetSwitcher(navigateTo));
        navigateTo(`/app/projects/${proj.id}`);
      }
    } catch (err) {
      showToast("Error creating evaluation: " + err.message, "error");
      submitBtn.innerText = "Launch Evaluation Workspace →";
      submitBtn.disabled = false;
    }
  });
}
