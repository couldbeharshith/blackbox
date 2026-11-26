import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 12_000 },
  use: {
    baseURL: process.env.BLACKBOX_BROWSER_URL ?? "http://127.0.0.1:3000",
    viewport: { width: 1440, height: 1050 },
    browserName: "chromium",
    launchOptions: { executablePath: process.env.BLACKBOX_CHROMIUM },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
