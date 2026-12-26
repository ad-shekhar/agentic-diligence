import { expect, Page } from "@playwright/test";

export interface ErrorMonitor {
  consoleErrors: string[];
  pageErrors: string[];
  httpErrors: string[];
  assertClean: () => void;
}

export function attachErrorMonitors(page: Page): ErrorMonitor {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  const httpErrors: string[] = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });

  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });

  page.on("response", (res) => {
    const url = res.url();
    if (url.startsWith("http://127.0.0.1:8109") && res.status() >= 400) {
      httpErrors.push(`${res.status()} ${res.url()}`);
    }
  });

  return {
    consoleErrors,
    pageErrors,
    httpErrors,
    assertClean: () => {
      expect(consoleErrors, "Console errors detected").toEqual([]);
      expect(pageErrors, "Uncaught page errors detected").toEqual([]);
      expect(httpErrors, "HTTP >= 400 responses detected").toEqual([]);
    },
  };
}
