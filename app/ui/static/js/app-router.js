// Agentic Diligence (AGD) - Enterprise Application Workspace ES Module Entrypoint
// Delegates state, API, chrome, routing, and views to modular files under ./core/ and ./views/

import { loadCompaniesList } from "./core/api.js";
import { handleRoute, navigateTo, setupGlobalLinkInterceptor } from "./core/router.js";
import { setupSidebarToggle, setupUploadModal, updateTargetSwitcher } from "./core/ui.js";

document.addEventListener("DOMContentLoaded", () => {
  setupSidebarToggle();
  setupGlobalLinkInterceptor();
  setupUploadModal({
    onSuccessReload: handleRoute,
    navigateTo,
  });

  loadCompaniesList(() => {
    updateTargetSwitcher(navigateTo);
    const currentPath = window.location.pathname.replace(/\/+$/, "") || "/";
    if (currentPath === "/app") {
      handleRoute("/app");
    }
  });
  handleRoute(window.location.pathname);

  window.addEventListener("popstate", () => {
    handleRoute(window.location.pathname);
  });
});

// Expose navigation hooks for debugging / HTML interoperability
window.handleRoute = handleRoute;
window.navigateTo = navigateTo;
