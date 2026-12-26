// Centralized API client for Agentic Diligence Workspace

import { appState } from "./state.js";

export async function fetchJson(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) {
    let detail = `Server returned HTTP ${res.status}`;
    try {
      const errBody = await res.json();
      detail = errBody.detail || errBody.error || detail;
    } catch (_err) {
      // Keep HTTP status fallback when body is not JSON
    }
    throw new Error(detail);
  }
  return res.json();
}

export async function loadCompaniesList(onLoaded) {
  try {
    const res = await fetch("/api/v1/companies");
    appState.companiesList = res.ok ? await res.json() : [];
  } catch (err) {
    console.warn("Could not load company catalog:", err);
    appState.companiesList = [];
  }
  if (typeof onLoaded === "function") {
    onLoaded();
  }
}

export async function ensureProjectLoaded(compId) {
  const pkg = appState.currentPackageData;
  if (
    pkg &&
    (pkg.company?.id === compId ||
      pkg.project_id === compId ||
      pkg._loaded_id === compId)
  ) {
    return;
  }
  try {
    const res = await fetch(`/api/v1/companies/${compId}/package`);
    if (res.ok) {
      const data = await res.json();
      data._loaded_id = compId;
      appState.currentPackageData = data;
    } else {
      appState.currentPackageData = null;
    }
  } catch (err) {
    console.error("Failed to fetch project package:", err);
    appState.currentPackageData = null;
  }
}
