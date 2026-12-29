// Shared UI Chrome, Toast Notifications, Navigation Context, and Upload Modal

import { loadCompaniesList } from "./api.js";
import { appState } from "./state.js";

export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export async function extractErrorDetail(res, fallback) {
  try {
    const body = await res.json();
    return body?.detail || body?.error || fallback;
  } catch (_err) {
    return fallback;
  }
}

export function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  const icon = type === "success" ? "✓" : type === "error" || type === "danger" ? "✕" : "ℹ";
  toast.innerHTML = `<span>${icon}</span> <span>${escapeHtml(message)}</span>`;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateY(10px)";
    setTimeout(() => toast.remove(), 200);
  }, 3500);
}

export function setupSidebarToggle() {
  const btn = document.getElementById("btn-toggle-sidebar");
  const sidebar = document.getElementById("sidebar");
  if (btn && sidebar) {
    btn.addEventListener("click", () => {
      sidebar.classList.toggle("collapsed");
      sidebar.style.width = sidebar.style.width === "68px" ? "250px" : "68px";
    });
  }
}

export function updateTargetSwitcher(navigateTo) {
  const select = document.getElementById("topbar-target-select");
  if (!select) return;
  select.innerHTML = "";
  if (appState.companiesList.length === 0) {
    select.innerHTML = '<option value="" disabled selected>No evaluations found</option>';
    return;
  }
  const pkg = appState.currentPackageData;
  appState.companiesList.forEach(c => {
    const opt = document.createElement("option");
    opt.value = c.id;
    opt.innerText = `${c.name} (${c.trace_count} traces)`;
    if (
      c.id === appState.currentCompanyId ||
      (pkg && (pkg.company?.id === c.id || (pkg.project_id === appState.currentCompanyId && pkg.company?.id === c.id)))
    ) {
      opt.selected = true;
    }
    select.appendChild(opt);
  });

  select.onchange = () => {
    const newId = select.value;
    if (newId && newId !== appState.currentCompanyId) {
      const parts = window.location.pathname.split("/").filter(Boolean);
      let subroute = "overview";
      if (parts.length >= 4) subroute = parts[3];
      navigateTo(`/app/projects/${newId}/${subroute === "overview" ? "" : subroute}`);
    }
  };
}

export function updateSidebarProjectContext(companyId, companyName) {
  const section = document.getElementById("sidebar-active-project-section");
  const targetLabel = document.getElementById("sidebar-target-name");
  if (!section) return;

  if (!companyId) {
    section.style.display = "none";
    return;
  }

  section.style.display = "block";
  if (targetLabel) {
    targetLabel.innerText = (companyName || "TARGET AUDIT").toUpperCase();
  }

  const base = `/app/projects/${companyId}`;
  const links = {
    "nav-proj-overview": base,
    "nav-proj-findings": `${base}/findings`,
    "nav-proj-claims": `${base}/claims`,
    "nav-proj-autonomy": `${base}/autonomy`,
    "nav-proj-economics": `${base}/economics`,
    "nav-proj-dependencies": `${base}/dependencies`,
    "nav-proj-aibom": `${base}/aibom`,
    "nav-proj-evidence": `${base}/evidence`,
    "nav-proj-security": `${base}/security`,
    "nav-proj-defensibility": `${base}/defensibility`,
    "nav-proj-stress": `${base}/stress-test`,
    "nav-proj-comparison": `${base}/comparison`,
    "nav-proj-reports": `${base}/reports`,
  };
  Object.entries(links).forEach(([id, href]) => {
    const el = document.getElementById(id);
    if (el) el.href = href;
  });
}

export function highlightSidebar(routeKey) {
  document.querySelectorAll(".sidebar-item").forEach(item => {
    item.classList.remove("active");
    if (item.getAttribute("data-route") === routeKey) {
      item.classList.add("active");
    }
  });
}

export function updateBreadcrumbs(crumbs) {
  const bc = document.getElementById("topbar-breadcrumbs");
  if (!bc) return;
  let html = '<a href="/app">Workspace</a>';
  crumbs.forEach((c, idx) => {
    html += ' <span class="divider">/</span> ';
    if (idx === crumbs.length - 1) {
      html += `<span class="current">${c.label}</span>`;
    } else {
      html += `<a href="${c.url}">${c.label}</a>`;
    }
  });
  bc.innerHTML = html;
}

export function setupUploadModal({ onSuccessReload, navigateTo }) {
  const modal = document.getElementById("modal-upload");
  const openBtn = document.getElementById("btn-upload-traces-topbar");
  const closeBtn = document.getElementById("btn-close-upload-modal");
  const cancelBtn = document.getElementById("btn-cancel-upload");
  const submitBtn = document.getElementById("btn-submit-upload");
  const textarea = document.getElementById("textarea-traces");
  const feedback = document.getElementById("upload-feedback");
  const dropzone = document.getElementById("dropzone-upload");
  const fileInput = document.getElementById("file-input-upload");
  const fileNameDisplay = document.getElementById("dropzone-file-name");

  let selectedFile = null;
  if (!modal) return;

  if (openBtn) {
    openBtn.addEventListener("click", () => {
      modal.classList.add("open");
      if (feedback) feedback.style.display = "none";
    });
  }

  const close = () => {
    modal.classList.remove("open");
    selectedFile = null;
    if (fileInput) fileInput.value = "";
    if (fileNameDisplay) {
      fileNameDisplay.style.display = "none";
      fileNameDisplay.innerText = "";
    }
  };
  if (closeBtn) closeBtn.addEventListener("click", close);
  if (cancelBtn) cancelBtn.addEventListener("click", close);

  function handleFileSelect(file) {
    selectedFile = file;
    if (fileNameDisplay) {
      const sizeKb = (file.size / 1024).toFixed(1);
      fileNameDisplay.innerText = `Selected: ${file.name} (${sizeKb} KB)`;
      fileNameDisplay.style.display = "block";
    }
    if (textarea) textarea.value = "";
  }

  if (dropzone && fileInput) {
    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.style.borderColor = "var(--color-primary)";
      dropzone.style.background = "var(--bg-surface-3)";
    });
    dropzone.addEventListener("dragleave", () => {
      dropzone.style.borderColor = "var(--border-default)";
      dropzone.style.background = "var(--bg-surface-2)";
    });
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.style.borderColor = "var(--border-default)";
      dropzone.style.background = "var(--bg-surface-2)";
      if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
        handleFileSelect(e.dataTransfer.files[0]);
      }
    });
    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files.length > 0) {
        handleFileSelect(fileInput.files[0]);
      }
    });
  }

  if (submitBtn) {
    submitBtn.addEventListener("click", async () => {
      const rawText = textarea ? textarea.value.trim() : "";
      if (!selectedFile && !rawText) {
        alert("Please choose a JSON/JSONL telemetry file or paste raw JSON trace payload.");
        return;
      }

      const targetSelect = document.getElementById("topbar-target-select");
      const targetId =
        appState.currentCompanyId ||
        (targetSelect ? targetSelect.value : null) ||
        appState.companiesList[0]?.id;
      if (!targetId || targetId === "default") {
        alert("Please select a target company or create a diligence evaluation first.");
        return;
      }
      const ingestUrl = `/api/v1/projects/${targetId}/ingest`;

      submitBtn.innerText = "Ingesting & Verifying...";
      submitBtn.disabled = true;
      if (feedback) feedback.style.display = "none";

      try {
        let res;
        if (selectedFile) {
          const formData = new FormData();
          formData.append("file", selectedFile);
          res = await fetch(ingestUrl, { method: "POST", body: formData });
        } else {
          let parsed;
          try {
            parsed = JSON.parse(rawText);
          } catch (_e) {
            throw new Error("Invalid JSON: Please ensure pasted text is valid JSON syntax.");
          }
          res = await fetch(ingestUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(parsed),
          });
        }

        const data = await res.json();
        if (res.ok) {
          if (data.status === "DUPLICATE") {
            showToast(
              `Duplicate Payload: SHA-256 fingerprint already indexed (${data.payload_hash.substring(0, 8)}...).`,
              "warning"
            );
          } else {
            showToast(
              `Ingestion Success! Ingested ${data.spans_count || 1} spans across ${data.traces_count || 1} traces.`,
              "success"
            );
          }
          close();
          if (textarea) textarea.value = "";
          await loadCompaniesList(() => updateTargetSwitcher(navigateTo));
          if (appState.currentCompanyId) {
            appState.currentPackageData = null;
            onSuccessReload(window.location.pathname);
          }
        } else {
          throw new Error(data.detail || data.error || "Ingestion rejected by server");
        }
      } catch (err) {
        if (feedback) {
          feedback.style.display = "block";
          feedback.style.background = "var(--color-danger-bg)";
          feedback.style.color = "var(--color-danger)";
          feedback.innerText = "Ingestion Error: " + err.message;
        }
      } finally {
        submitBtn.innerText = "Submit & Ingest Telemetry";
        submitBtn.disabled = false;
      }
    });
  }
}
