// Workspace Client-Side Route Dispatcher

import { ensureProjectLoaded } from "./api.js";
import { appState } from "./state.js";
import {
  highlightSidebar,
  updateBreadcrumbs,
  updateSidebarProjectContext,
  updateTargetSwitcher,
} from "./ui.js";
import {
  renderAIBOMView,
  renderAutonomyView,
  renderClaimsView,
  renderComparisonView,
  renderDefensibilityView,
  renderDependenciesView,
  renderEconomicsView,
  renderSecurityView,
  renderStressTestView,
} from "../views/engines.js";
import { renderEvidenceView } from "../views/evidence.js";
import { renderFindingsRegisterView } from "../views/findings.js";
import { renderOverviewView, renderProjectOverviewView } from "../views/overview.js";
import { renderProjectsCatalogView } from "../views/projects.js";
import { renderReportsView } from "../views/reports.js";
import { renderIntegrationsView, renderSettingsView } from "../views/system.js";
import { renderNewProjectView } from "../views/wizard.js";

export function navigateTo(url) {
  if (window.location.pathname !== url) {
    window.history.pushState({}, "", url);
  }
  handleRoute(url);
}

export function setupGlobalLinkInterceptor() {
  document.addEventListener("click", (e) => {
    const link = e.target.closest("a");
    if (!link) return;
    const href = link.getAttribute("href");
    if (
      !href ||
      href.startsWith("http") ||
      href.startsWith("#") ||
      href.startsWith("mailto") ||
      link.getAttribute("target") === "_blank"
    ) {
      return;
    }
    if (href.startsWith("/app")) {
      e.preventDefault();
      navigateTo(href);
    }
  });
}

export async function handleRoute(path) {
  const container = document.getElementById("app-view-container");
  if (!container) return;

  const segments = path.split("/").filter(Boolean);

  if (segments.length === 1 && segments[0] === "app") {
    highlightSidebar("overview");
    updateBreadcrumbs([{ label: "Overview" }]);
    renderOverviewView(container, navigateTo);
    return;
  }

  if (segments.length === 2 && segments[1] === "projects") {
    highlightSidebar("projects");
    updateBreadcrumbs([{ label: "Projects" }]);
    renderProjectsCatalogView(container, navigateTo);
    return;
  }

  if (segments.length === 3 && segments[1] === "projects" && segments[2] === "new") {
    highlightSidebar("new-project");
    updateBreadcrumbs([{ label: "Projects", url: "/app/projects" }, { label: "New Evaluation" }]);
    renderNewProjectView(container, navigateTo);
    return;
  }

  if (segments.length === 2 && segments[1] === "integrations") {
    highlightSidebar("integrations");
    updateBreadcrumbs([{ label: "Integrations & Adapters" }]);
    renderIntegrationsView(container);
    return;
  }

  if (segments.length === 2 && segments[1] === "settings") {
    highlightSidebar("settings");
    updateBreadcrumbs([{ label: "Settings" }]);
    renderSettingsView(container);
    return;
  }

  if (segments.length >= 3 && segments[1] === "projects") {
    const compId = segments[2];
    const subroute = segments[3] || "overview";

    appState.currentCompanyId = compId;
    container.innerHTML =
      '<div style="padding: 40px; text-align: center;"><div class="badge badge-info">Loading target evaluation data...</div></div>';

    await ensureProjectLoaded(compId);
    const compName = appState.currentPackageData?.company?.name || "Target Evaluation";
    updateSidebarProjectContext(compId, compName);
    updateTargetSwitcher(navigateTo);

    const baseProjUrl = `/app/projects/${compId}`;
    const routeTable = {
      overview: ["project-overview", "Overview", renderProjectOverviewView],
      findings: ["findings", "Findings & Risk Register", renderFindingsRegisterView],
      claims: ["claims", "1. Claim Matrix", renderClaimsView],
      autonomy: ["autonomy", "2. Autonomy & HIR", renderAutonomyView],
      economics: ["economics", "3. Unit Economics", renderEconomicsView],
      dependencies: ["dependencies", "4. Dependencies & Cascades", renderDependenciesView],
      aibom: ["aibom", "5. AIBOM (CycloneDX)", renderAIBOMView],
      evidence: ["evidence", "6. Proof & Evidence Graph", renderEvidenceView],
      security: ["security", "7. Tool Risk & Security", renderSecurityView],
      defensibility: ["defensibility", "8. Moat & Defensibility", renderDefensibilityView],
      "stress-test": ["stress-test", "9. Stress Simulator", renderStressTestView],
      comparison: ["comparison", "10. Comparison", renderComparisonView],
      reports: ["reports", "11. Deal Memo & Reports", renderReportsView],
    };

    const match = routeTable[subroute] || routeTable.overview;
    highlightSidebar(match[0]);
    updateBreadcrumbs([
      { label: "Projects", url: "/app/projects" },
      { label: compName, url: baseProjUrl },
      { label: match[1] },
    ]);
    match[2](container, compId);
    return;
  }

  navigateTo("/app");
}
