import { expect, test } from "@playwright/test";
import { attachErrorMonitors } from "./helpers";

test.describe("Full-Platform E2E Crawl, Interactive Engines & XSS Safety", () => {
  test("navigates all 13 project sub-views, exercises interactive engines, and blocks stored XSS", async ({ page }) => {
    const monitor = attachErrorMonitors(page);

    // 1. Seed a target via Workspace Overview quick benchmark card
    await page.goto("/app", { waitUntil: "domcontentloaded" });
    const scenarioBtn = page.locator('.btn-quick-scenario[data-scenario="scenario_a"]');
    await expect(scenarioBtn).toBeVisible();
    await scenarioBtn.click();

    await expect(page).toHaveURL(/\/app\/projects\/[a-zA-Z0-9-]+$/);
    const projectId = page.url().split("/").pop()!;
    await expect(page.locator("h1")).toContainText(/AcmeAI/i);

    // 2. Execute live 10-engine Assessment right from Overview
    const runAssBtn = page.locator("#btn-run-assessment-overview");
    await expect(runAssBtn).toBeVisible();
    await runAssBtn.click();
    await expect(page.locator(".toast", { hasText: /Assessment Complete/i })).toBeVisible({
      timeout: 20_000,
    });

    // 3. Visit every single sub-route inside /app/projects/{id}
    const subRoutes = [
      { path: `/app/projects/${projectId}/findings`, text: "Diligence Findings & Risk Register" },
      { path: `/app/projects/${projectId}/claims`, text: "Claim Verification Matrix" },
      { path: `/app/projects/${projectId}/autonomy`, text: "Autonomy & Human Intervention Analysis" },
      { path: `/app/projects/${projectId}/economics`, text: "Unit Economics & Cost Attribution" },
      { path: `/app/projects/${projectId}/dependencies`, text: "Provider Dependencies & Cascades" },
      { path: `/app/projects/${projectId}/aibom`, text: "AI Bill of Materials" },
      { path: `/app/projects/${projectId}/evidence`, text: "Proof & Evidence Graph" },
      { path: `/app/projects/${projectId}/security`, text: "Tool Execution Risk & Blast Radius" },
      { path: `/app/projects/${projectId}/defensibility`, text: "AI Moat & Defensibility Audit" },
    ];

    for (const sr of subRoutes) {
      await page.goto(sr.path, { waitUntil: "domcontentloaded" });
      await expect(page.locator("h1")).toContainText(sr.text);
      const visibleText = await page.locator("body").innerText();
      expect(visibleText).not.toContain("NaN");
      expect(visibleText).not.toContain("undefined");
    }

    // Verify dual AI-BOM links (CycloneDX 1.6 + SPDX 3.0.1) on /aibom
    await page.goto(`/app/projects/${projectId}/aibom`, { waitUntil: "domcontentloaded" });
    await expect(page.locator(`a[href*="/aibom/cyclonedx"]`)).toBeVisible();
    await expect(page.locator(`a[href*="/aibom/spdx"]`)).toBeVisible();

    // 4. Interactive Stress Test simulator sliders (no NaN)
    await page.goto(`/app/projects/${projectId}/stress-test`, { waitUntil: "domcontentloaded" });
    await page.locator("#sim-vol").fill("5");
    await page.locator("#sim-vol").dispatchEvent("input");
    await page.locator("#sim-price").fill("25");
    await page.locator("#sim-price").dispatchEvent("input");
    await expect(page.locator("#val-vol")).toContainText("5.0x");
    await expect(page.locator("#val-price")).toContainText("+25%");
    const marginText = await page.locator("#out-margin").innerText();
    expect(marginText).toMatch(/^\d+\.\d%$/);

    // 5. Interactive Comparison Matrix (Target A vs scenario_b)
    await page.goto(`/app/projects/${projectId}/comparison`, { waitUntil: "domcontentloaded" });
    await page.locator("#select-comp-b").selectOption("scenario_b");
    await page.locator("#btn-run-compare").click();
    await expect(page.locator("#compare-results-container table")).toBeVisible({ timeout: 20_000 });
    await expect(page.locator("#compare-results-container")).toContainText("True Autonomy Rate");

    // 6. Reports generation & download links
    await page.goto(`/app/projects/${projectId}/reports`, { waitUntil: "domcontentloaded" });
    await page.locator("#btn-generate-report-snapshot").click();
    await expect(page.locator('#tbody-reports-history a:has-text("ZIP Bundle")').first()).toBeVisible({
      timeout: 25_000,
    });

    // 7. System routes (/app/projects, /app/projects/new, /app/integrations, /app/settings, /cockpit)
    for (const sysPath of [
      "/app/projects",
      "/app/projects/new",
      "/app/integrations",
      "/app/settings",
      "/cockpit",
    ]) {
      await page.goto(sysPath, { waitUntil: "domcontentloaded" });
      await expect(page.locator("body")).not.toBeEmpty();
    }

    // 8. Stored XSS regression check on Project Catalog
    const xssRes = await page.request.post("/api/v1/projects", {
      data: {
        name: '<img src=x onerror="window.__xss=1">',
        target_name: '<script>window.__xss=2</script>',
        target_system: "XSS Probe",
      },
    });
    expect(xssRes.status()).toBe(201);
    await page.goto("/app/projects", { waitUntil: "domcontentloaded" });
    await expect(page.locator("#table-catalog")).toContainText('<img src=x onerror="window.__xss=1">');
    const xssTriggered = await page.evaluate(() => (window as unknown as { __xss?: number }).__xss);
    expect(xssTriggered).toBeUndefined();

    monitor.assertClean();
  });
});
