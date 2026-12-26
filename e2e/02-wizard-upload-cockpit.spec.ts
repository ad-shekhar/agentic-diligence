import crypto from "crypto";
import fs from "fs";
import path from "path";
import { expect, test } from "@playwright/test";
import { attachErrorMonitors } from "./helpers";

test.describe("Critical App Workflows: Wizard, Trace Upload (SHA-256) & Cockpit Parity", () => {
  test("New Evaluation Wizard creates project, uploads OTLP fixture with SHA-256 provenance, and matches API state", async ({ page }) => {
    const monitor = attachErrorMonitors(page);
    const uniqueTarget = `E2E NexusFlow ${Date.now()}`;

    // 1. New Evaluation Wizard (/get-started)
    await page.goto("/get-started", { waitUntil: "domcontentloaded" });
    await page.locator("#label-opt-custom").click();
    await page.locator("#input-target-name").fill(uniqueTarget);
    await page.locator("#input-agent-system").fill("Tier-1 LangGraph Support Router");
    await page.locator("#select-framework").selectOption("LangGraph / LangChain");
    await page.locator("#input-scope").fill("Verify autonomy bounds and token CPT");

    await page.locator("#btn-launch-evaluation").click();
    await page.waitForURL(/\/app\/projects\/[0-9a-f-]+$/i);

    const projectUrl = new URL(page.url());
    const projectId = projectUrl.pathname.split("/").pop()!;
    await expect(page.locator("#app-view-container h1")).toContainText(uniqueTarget);

    // Confirm project exists in backend /api/v1/projects
    const projectsRes = await page.request.get("/api/v1/projects");
    expect(projectsRes.status()).toBe(200);
    const projects = await projectsRes.json();
    const created = projects.find((p: { id: string }) => p.id === projectId);
    expect(created).toBeTruthy();
    expect(created.target_name).toBe(uniqueTarget);

    // 2. OTLP Trace Upload & Deterministic SHA-256 Verification
    await page.locator("#nav-proj-evidence").click();
    await expect(page).toHaveURL(new RegExp(`/app/projects/${projectId}/evidence$`));
    await expect(page.locator("#app-view-container h1")).toContainText("Proof & Evidence Graph");

    const fixturePath = path.resolve(
      process.cwd(),
      "tests",
      "fixtures",
      "real_traces",
      "langchain_openai_real.json"
    );
    const rawFixtureBytes = fs.readFileSync(fixturePath);
    const expectedSha256Prefix = crypto
      .createHash("sha256")
      .update(rawFixtureBytes)
      .digest("hex")
      .slice(0, 16);

    await page.locator("#btn-evidence-open-upload").click();
    await expect(page.locator("#modal-upload")).toHaveClass(/open/);
    await page.locator("#file-input-upload").setInputFiles(fixturePath);
    await expect(page.locator("#dropzone-file-name")).toContainText("langchain_openai_real.json");

    const ingestResPromise = page.waitForResponse(
      (r) => r.url().includes(`/api/v1/projects/${projectId}/ingest`) && r.request().method() === "POST"
    );
    await page.locator("#btn-submit-upload").click();
    const ingestRes = await ingestResPromise;
    expect(ingestRes.status()).toBe(200);
    const ingestBody = await ingestRes.json();
    expect(ingestBody.payload_hash.startsWith(expectedSha256Prefix)).toBe(true);

    // Confirm Evidence UI displays deterministic trace/span counts and SHA-256 prefix
    await expect(page.locator("#ev-kpi-traces")).toHaveText("1");
    await expect(page.locator("#ev-kpi-spans")).toHaveText("4");
    await expect(page.locator("#tbody-ingestion-jobs")).toContainText("langchain_openai_real.json");
    await expect(page.locator("#tbody-ingestion-jobs")).toContainText(expectedSha256Prefix);

    monitor.assertClean();
  });

  test("Audit Cockpit (/app and /cockpit) rendered tables and KPIs match /api/v1 JSON responses", async ({ page }) => {
    const monitor = attachErrorMonitors(page);

    // 1. /app Overview parity with GET /api/v1/companies
    const companiesPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/companies") && r.status() === 200
    );
    await page.goto("/app", { waitUntil: "domcontentloaded" });
    const companiesRes = await companiesPromise;
    const companies: Array<{ name: string; trace_count: number }> = await companiesRes.json();

    const expectedTotalProjects = String(companies.length);
    const expectedTotalTraces = String(
      companies.reduce((sum, c) => sum + (c.trace_count || 0), 0)
    );

    const kpiValues = page.locator("#app-view-container .kpi-value");
    await expect(kpiValues.nth(0)).toHaveText(expectedTotalProjects);
    await expect(kpiValues.nth(1)).toHaveText(expectedTotalTraces);

    if (companies.length > 0) {
      const renderedRows = page.locator("#app-view-container table tbody tr");
      await expect(renderedRows).toHaveCount(Math.min(5, companies.length));
      await expect(renderedRows.first()).toContainText(companies[0].name);
    }

    // 2. /cockpit parity with GET /api/v1/scenarios/scenario_a/run
    const scenarioPromise = page.waitForResponse(
      (r) => r.url().includes("/api/v1/scenarios/scenario_a/run") && r.status() === 200
    );
    await page.goto("/cockpit", { waitUntil: "domcontentloaded" });
    const scenarioRes = await scenarioPromise;
    const scenarioData = await scenarioRes.json();

    await expect(page.locator("#target-name-badge")).toContainText(scenarioData.company.name);
    await expect(page.locator("#kpi-autonomy")).toHaveText(
      `${scenarioData.interventions.autonomous_rate_pct}%`
    );
    await expect(page.locator("#claims-tbody tr")).toHaveCount(scenarioData.claims.length);

    monitor.assertClean();
  });
});
