import { mkdir, rename } from "node:fs/promises";
import path from "node:path";
import { chromium } from "@playwright/test";

const destination = path.resolve(process.argv[2] ?? "../docs/media/demo.webm");
const baseURL = process.env.BLACKBOX_BROWSER_URL ?? "http://127.0.0.1:3000";
const browser = await chromium.launch({ executablePath: process.env.BLACKBOX_CHROMIUM });
await mkdir(path.dirname(destination), { recursive: true });
const context = await browser.newContext({
  baseURL,
  viewport: { width: 1440, height: 900 },
  recordVideo: { dir: path.dirname(destination), size: { width: 1440, height: 900 } },
});
const page = await context.newPage();
const video = page.video();

async function show(locator, ms = 1800) {
  await locator.waitFor({ state: "visible", timeout: 30_000 });
  await page.waitForTimeout(ms);
}

try {
  await page.goto("/");
  await show(page.getByText("Recorded trace"));
  await page.getByRole("link", { name: "Open dashboard" }).last().click();
  await show(page.getByText("4/4", { exact: true }));
  await page.getByRole("button", { name: "Send demo order", exact: true }).first().click();
  await show(page.getByText(/HTTP 202 ·/), 1200);
  await page.getByRole("link", { name: "Open request trace" }).click();
  await show(page.getByText("kafka.publish", { exact: true }));
  await page.getByRole("button", { name: "View correlated logs" }).click();
  await show(page.getByText("Order fulfilled", { exact: true }));
  await page.getByRole("link", { name: "Service Topology", exact: true }).click();
  await show(page.locator(".react-flow__node").last());
  await page.getByRole("link", { name: "Chaos Lab", exact: true }).click();
  await show(page.getByRole("heading", { name: "Live impact" }));
  await page.getByRole("link", { name: "Experiment History", exact: true }).click();
  await show(page.getByRole("heading", { name: "Recorded experiments" }));
  await show(page.getByRole("row").filter({ hasText: "Latency injection" }).first(), 2500);
  await context.close();
  const original = await video.path();
  if (original !== destination) await rename(original, destination);
  console.log(destination);
} finally {
  await browser.close();
}
