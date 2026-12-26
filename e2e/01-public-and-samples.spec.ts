import fs from "fs";
import { expect, test } from "@playwright/test";
import { attachErrorMonitors } from "./helpers";

const PUBLIC_PAGES = [
  { path: "/", heading: "Don't Trust the Claim." },
  { path: "/product", heading: "The Standardized Technical Diligence Operating System for AI" },
  { path: "/capabilities", heading: "Ten Specialized Diligence Engines" },
  { path: "/how-it-works", heading: "From Raw Telemetry to Verifiable Investment Verdicts" },
  { path: "/trust", heading: "Engineered for Verifiable Mathematical Trust" },
  { path: "/docs-hub", heading: "Agentic Diligence Documentation" },
  { path: "/get-started", heading: "Start an Agent Diligence Audit" },
];

test.describe("Public Navigation & Live Audit Preview Sample Deliverables", () => {
  test("all public routes load cleanly with working sticky navigation and zero console/HTTP errors", async ({ page }) => {
    const monitor = attachErrorMonitors(page);

    for (const pg of PUBLIC_PAGES) {
      await page.goto(pg.path, { waitUntil: "domcontentloaded" });
      await expect(page.locator("body")).toContainText(pg.heading);
      await expect(page.locator("header.public-nav")).toBeVisible();
    }

    // Verify interactive sticky navigation links traverse public pages
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await page.locator('.public-nav-links a[href="/product"]').click();
    await expect(page).toHaveURL(/\/product$/);

    await page.locator('.public-nav-links a[href="/capabilities"]').click();
    await expect(page).toHaveURL(/\/capabilities$/);

    await page.locator('.public-nav-links a[href="/how-it-works"]').click();
    await expect(page).toHaveURL(/\/how-it-works$/);

    await page.locator('.public-nav-links a[href="/trust"]').click();
    await expect(page).toHaveURL(/\/trust$/);

    await page.locator('.public-nav-links a[href="/docs"]').click();
    await expect(page).toHaveURL(/\/docs$/);

    await page.locator('header.public-nav a[href="/get-started"]').click();
    await expect(page).toHaveURL(/\/get-started$/);

    monitor.assertClean();
  });

  test("landing page Live Audit Preview displays all verdict pills and downloads genuine PDF & CycloneDX 1.6 JSON", async ({ page }) => {
    const monitor = attachErrorMonitors(page);

    await page.goto("/", { waitUntil: "domcontentloaded" });

    // Confirm high-contrast semantic pills exist in Live Audit Preview
    await expect(page.locator(".pill-contradicted").first()).toBeVisible();
    await expect(page.locator(".pill-partial").first()).toBeVisible();
    await expect(page.locator(".pill-verified").first()).toBeVisible();

    // 1. Trigger AcmeAI IC Memo PDF download via visible UI link
    const pdfHref = "/api/v1/samples/acmeai/ic-memo.pdf";
    const [pdfDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.locator(`a[href="${pdfHref}"]`).first().click(),
    ]);

    expect(pdfDownload.suggestedFilename()).toContain(".pdf");
    const pdfFile = await pdfDownload.path();
    expect(pdfFile).toBeTruthy();
    const pdfBytes = fs.readFileSync(pdfFile!);
    expect(pdfBytes.subarray(0, 5).toString("utf8")).toBe("%PDF-");
    expect(pdfBytes.length).toBeGreaterThan(500);

    const pdfHeadRes = await page.request.get(pdfHref);
    expect(pdfHeadRes.status()).toBe(200);
    expect(pdfHeadRes.headers()["content-type"]).toContain("application/pdf");

    // 2. Verify CycloneDX 1.6 AI-BOM JSON endpoint triggered from Live Audit Preview link
    const cdxHref = "/api/v1/samples/acmeai/cyclonedx-aibom.json";
    const cdxLink = page.locator(`a[href="${cdxHref}"]`).first();
    await expect(cdxLink).toBeVisible();

    const cdxRes = await page.request.get(cdxHref);
    expect(cdxRes.status()).toBe(200);
    expect(cdxRes.headers()["content-type"]).toContain("application/json");
    expect(cdxRes.headers()["x-cyclonedx-specversion"]).toBe("1.6");
    expect(cdxRes.headers()["x-cyclonedx-valid"]).toBe("true");
    const bom = await cdxRes.json();
    expect(bom.bomFormat).toBe("CycloneDX");
    expect(bom.specVersion).toBe("1.6");

    monitor.assertClean();
  });
});
