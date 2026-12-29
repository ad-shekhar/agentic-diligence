// View Controller: Diligence Projects Catalog (/app/projects)

import { loadCompaniesList } from "../core/api.js";
import { escapeHtml, extractErrorDetail, showToast, updateTargetSwitcher } from "../core/ui.js";

export async function renderProjectsCatalogView(container, navigateTo) {
  container.innerHTML = '<div style="padding: 40px; text-align: center;"><div class="badge badge-info">Loading diligence projects...</div></div>';

  let projects = [];
  try {
    const res = await fetch("/api/v1/projects?status=ALL");
    if (res.ok) {
      projects = await res.json();
    } else {
      throw new Error(`Server returned HTTP ${res.status}`);
    }
  } catch (err) {
    console.error("Failed to load projects:", err);
    container.innerHTML = `
      <div class="panel-card" style="text-align: center; padding: 40px;">
        <h3 style="color: var(--color-danger); margin-bottom: var(--space-2);">Error Loading Projects</h3>
        <p style="color: var(--text-secondary); margin-bottom: var(--space-4);">${err.message}</p>
        <button class="btn btn-primary" id="btn-retry-catalog">Retry</button>
      </div>
    `;
    container.querySelector("#btn-retry-catalog")?.addEventListener("click", () => {
      renderProjectsCatalogView(container, navigateTo);
    });
    return;
  }

  const activeCount = projects.filter(p => p.status === "ACTIVE").length;
  const archivedCount = projects.filter(p => p.status === "ARCHIVED").length;
  const totalCount = projects.length;

  container.innerHTML = `
    <div style="margin-bottom: var(--space-6); display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: var(--space-4);">
      <div>
        <h1 style="font-size: 1.75rem; margin-bottom: var(--space-1);">Diligence Projects Catalog</h1>
        <p style="margin: 0; color: var(--text-secondary);">Manage and audit target AI companies, evaluation runs, and evidence archives.</p>
      </div>
      <a href="/app/projects/new" class="btn btn-primary"><span>+</span> New Evaluation</a>
    </div>

    <div class="panel-card" style="margin-bottom: var(--space-6);">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: var(--space-4); flex-wrap: wrap; margin-bottom: var(--space-4);">
        <input type="text" id="input-catalog-search" class="form-control" placeholder="Search target companies or systems..." style="width: 320px;">
        <div style="display: flex; gap: var(--space-2);" id="catalog-filter-group">
          <button class="btn btn-sm btn-outline active-filter" data-filter="ACTIVE">Active (${activeCount})</button>
          <button class="btn btn-sm btn-outline" data-filter="ALL">All (${totalCount})</button>
          <button class="btn btn-sm btn-outline" data-filter="ARCHIVED">Archived (${archivedCount})</button>
        </div>
      </div>

      <div class="table-container">
        <table class="data-table" id="table-catalog">
          <thead>
            <tr>
              <th>Diligence Project / Target</th>
              <th>Target System / Role</th>
              <th>Framework</th>
              <th>Ingested Traces</th>
              <th>Status</th>
              <th>Created Date</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody id="catalog-tbody">
            ${projects.length === 0 ? '<tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 40px;">No diligence projects found. Click "+ New Evaluation" to begin.</td></tr>' :
              projects.map(p => `
                <tr data-status="${escapeHtml(p.status)}" ${p.status === "ACTIVE" ? "" : 'style="display: none;"'}>
                  <td>
                    <strong>${escapeHtml(p.name)}</strong>
                    <div style="font-size: 0.75rem; color: var(--text-muted);">${escapeHtml(p.target_name || "")}</div>
                  </td>
                  <td style="font-size: 0.85rem;">${escapeHtml(p.target_system || "--")}</td>
                  <td><span class="badge badge-info" style="font-size: 0.75rem;">${escapeHtml(p.framework || "OTel GenAI")}</span></td>
                  <td><span class="badge ${p.trace_count > 0 ? "badge-success" : "badge-warning"} font-mono">${p.trace_count} traces</span></td>
                  <td><span class="badge ${p.status === "ACTIVE" ? "badge-primary" : "badge-outline"}">${escapeHtml(p.status)}</span></td>
                  <td style="color: var(--text-muted); font-size: 0.825rem;">${p.created_at ? new Date(p.created_at).toLocaleDateString() : "Recent"}</td>
                  <td style="display: flex; gap: var(--space-2); align-items: center;">
                    <a href="/app/projects/${encodeURIComponent(p.id)}" class="btn btn-sm btn-primary">Open →</a>
                    <button class="btn btn-sm btn-outline btn-archive-proj" data-id="${escapeHtml(p.id)}" title="Archive Project" style="padding: var(--space-1) var(--space-2); color: var(--text-muted);">🗑</button>
                  </td>
                </tr>
              `).join("")
            }
          </tbody>
        </table>
      </div>
    </div>
  `;

  const searchInput = container.querySelector("#input-catalog-search");
  const filterBtns = container.querySelectorAll("#catalog-filter-group button");

  function applyFilters() {
    const q = searchInput ? searchInput.value.toLowerCase() : "";
    const activeBtn = container.querySelector("#catalog-filter-group button.active-filter");
    const currentFilter = activeBtn ? activeBtn.getAttribute("data-filter") : "ALL";
    container.querySelectorAll("#catalog-tbody tr").forEach(r => {
      const st = r.getAttribute("data-status");
      const matchesFilter = currentFilter === "ALL" || !currentFilter || st === currentFilter;
      const matchesSearch = !q || r.innerText.toLowerCase().includes(q);
      r.style.display = matchesFilter && matchesSearch ? "" : "none";
    });
  }

  if (searchInput) searchInput.addEventListener("input", applyFilters);
  filterBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      filterBtns.forEach(b => b.classList.remove("active-filter"));
      btn.classList.add("active-filter");
      applyFilters();
    });
  });

  container.querySelectorAll(".btn-archive-proj").forEach(btn => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const pId = btn.getAttribute("data-id");
      if (confirm("Are you sure you want to archive this diligence project?")) {
        try {
          const res = await fetch(`/api/v1/projects/${pId}/archive`, { method: "POST" });
          if (!res.ok) throw new Error(await extractErrorDetail(res, "Archival failed"));
          showToast("Project archived successfully", "info");
          await loadCompaniesList(() => updateTargetSwitcher(navigateTo));
          renderProjectsCatalogView(container, navigateTo);
        } catch (err) {
          showToast(err.message, "error");
        }
      }
    });
  });
}
