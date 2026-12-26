import { expect, test } from "@playwright/test";
import { attachErrorMonitors } from "./helpers";

const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
];

test.describe("Visual Regression Baselines (/ and /app)", () => {
  for (const vp of VIEWPORTS) {
    test(`landing page visual baseline (${vp.name} ${vp.width}x${vp.height})`, async ({ page }) => {
      const monitor = attachErrorMonitors(page);
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto("/", { waitUntil: "networkidle" });

      await expect(page).toHaveScreenshot(`landing-${vp.name}.png`, {
        fullPage: false,
      });

      monitor.assertClean();
    });

    test(`workspace overview visual baseline (${vp.name} ${vp.width}x${vp.height})`, async ({ page }) => {
      const monitor = attachErrorMonitors(page);
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto("/app", { waitUntil: "networkidle" });

      await expect(page.locator("#app-view-container h1")).toContainText("Workspace Overview");

      // Mask dynamic target counts/dates so workspace baseline validates shell, typography & layout
      await expect(page).toHaveScreenshot(`app-${vp.name}.png`, {
        fullPage: false,
        mask: [
          page.locator("#topbar-target-select"),
          page.locator("#app-view-container .kpi-value"),
          page.locator("#app-view-container .kpi-sub"),
          page.locator("#app-view-container table tbody"),
        ],
      });

      monitor.assertClean();
    });
  }
});
