import { defineConfig, devices } from "@playwright/test";

const PYTHON_BIN = process.env.PYTHON_BIN || "python";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI
    ? [["github"], ["html", { open: "never" }]]
    : [["list"], ["html", { open: "never" }]],
  snapshotPathTemplate: "{testDir}/snapshots/{testFileName}/{arg}{ext}",
  expect: {
    timeout: 15000,
    toHaveScreenshot: {
      maxDiffPixelRatio: 0.08,
      animations: "disabled",
    },
  },
  use: {
    baseURL: "http://127.0.0.1:8109",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: {
    command: `${PYTHON_BIN} e2e/start_test_server.py`,
    url: "http://127.0.0.1:8109/api/info",
    reuseExistingServer: !process.env.CI,
    timeout: 60000,
  },
});
