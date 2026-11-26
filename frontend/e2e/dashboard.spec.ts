import { expect, test, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";

const captureDir = process.env.BLACKBOX_CAPTURE_DIR;
const demo = process.env.BLACKBOX_BROWSER_DEMO === "1";

async function capture(page: Page, name: string) {
  if (captureDir) {
    await mkdir(captureDir, { recursive: true });
    await page.screenshot({ path: path.join(captureDir, `${name}.png`), animations: "disabled", fullPage: true });
  }
}

test("landing renders a real waterfall and adapts to mobile", async ({ page }) => {
  const request = await page.request.post("/api/blackbox/requests", { data: { scenario: "valid" } });
  expect((await request.json()).status).toBe(202);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /See where\s*systems break/ })).toBeVisible();
  await expect(page.getByText("Recorded trace")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("link", { name: "Inspect trace" })).toHaveAttribute("href", /trace=[a-f0-9]{32}/);
  await capture(page, "landing");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("heading", { name: "Request waterfall" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await capture(page, "mobile");
});

test("overview sends an order and links its trace and logs", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/dashboard");
  const navigation = page.getByRole("navigation", { name: "Dashboard navigation" });
  await expect(navigation.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("Ready services", { exact: true })).toBeVisible();
  await expect(page.getByText("4/4", { exact: true })).toBeVisible();
  await expect(page.locator(".data-chart").first()).toBeVisible();
  await capture(page, "overview");
  await page.getByRole("button", { name: "Send demo order", exact: true }).first().click();
  await expect(page.getByRole("status")).toContainText("HTTP 202");
  await page.getByRole("link", { name: "Open request trace" }).click();
  await expect(page.getByRole("heading", { name: "Trace waterfall" })).toBeVisible();
  await expect(page.getByText("kafka.publish", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("worker.fulfill", { exact: true }).first()).toBeVisible();
  await capture(page, "trace");
  await page.getByRole("button", { name: "View correlated logs" }).click();
  await expect(page.getByText("Order fulfilled", { exact: true })).toBeVisible();
  await expect(page.getByText("Order accepted", { exact: true })).toBeVisible();
  const grafana = await page.getByRole("link", { name: /Open in Grafana/ }).getAttribute("href");
  expect(new URL(grafana!).searchParams.get("panes")).toContain("trace_id");
  expect((await page.request.get(grafana!, { maxRedirects: 0 })).status()).toBe(200);
  expect(errors).toEqual([]);
});

test("topology, infrastructure, and metrics use live signals", async ({ page }) => {
  await page.goto("/dashboard/topology");
  await expect(page.getByRole("heading", { name: "Service Topology" })).toBeVisible();
  await expect(page.locator(".react-flow__node")).toHaveCount(4);
  await expect(page.locator(".topology-dot-good")).toHaveCount(4);
  await page.getByRole("button", { name: "Inspect Kafka", exact: true }).click();
  await expect(page.getByText("Consumer lag", { exact: true }).first()).toBeVisible();
  await capture(page, "topology");
  await page.getByRole("link", { name: "Infrastructure", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Telemetry targets" })).toBeVisible();
  await expect(page.getByText("blackbox-metrics", { exact: true })).toBeVisible();
  await capture(page, "infrastructure");
  await page.getByRole("link", { name: "Telemetry Explorer", exact: true }).click();
  await page.getByRole("combobox", { name: "Metric" }).selectOption("memory");
  await expect(page.getByRole("heading", { name: "Memory usage" })).toBeVisible();
  await expect(page.getByText("sum by(service) (blackbox_process_memory_bytes) / 1048576")).toBeVisible();
  await expect(page.getByText("Kafka & Worker Performance")).toHaveAttribute("href", /blackbox-kafka/);
});

test("chaos runs a measured experiment and saves history", async ({ page }) => {
  test.skip(!demo, "Enable local demo mode and BLACKBOX_BROWSER_DEMO=1 to run an experiment");
  await page.goto("/dashboard/chaos");
  await expect(page.getByRole("heading", { name: "Chaos Lab" })).toBeVisible();
  const profile = page.getByRole("combobox", { name: "Traffic profile" });
  await expect(profile).toBeEnabled();
  const previousProfile = await profile.inputValue();
  await profile.selectOption("steady");
  const experimentState = async () => (await page.request.get("/api/blackbox/experiments")).json();
  let experimentId: string | undefined;
  try {
    const start = page.getByRole("button", { name: "Start experiment" });
    await expect(start).toBeEnabled();
    await page.getByRole("spinbutton", { name: "Duration (seconds)" }).fill("40");
    await start.click();
    await expect(page.getByText("Experiment started")).toBeVisible();
    const started = (await experimentState()).entries[0];
    experimentId = started.id;
    await expect.poll(async () => (await experimentState()).entries.find((row: { id: string }) => row.id === experimentId)?.peak?.p95_ms ?? 0,
      { timeout: 30_000 }).toBeGreaterThan(750);
    await expect.poll(async () => {
      const data = await (await page.request.get("/api/blackbox/overview?window=5m")).json();
      return data.series.latency.some((sample: { time: number; orders?: number }) => sample.time > started.started_at && (sample.orders ?? 0) > 750);
    }, { timeout: 30_000 }).toBe(true);
    await expect(page.getByText(/1,\d{3}(\.\d)? ms/).first()).toBeVisible();
    await capture(page, "chaos");
    await page.getByRole("button", { name: "Stop experiment" }).click();
    await expect(page.getByText("Stopped by the operator")).toBeVisible();
    await page.getByRole("link", { name: "Experiment History", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Experiment History" })).toBeVisible();
    await expect(page.getByRole("row").nth(1)).toContainText("Recovered", { timeout: 60_000 });
    await capture(page, "history");
  } finally {
    if (experimentId) await page.request.post(`/api/blackbox/experiments/${experimentId}/stop`, { data: {} });
    await page.request.post("/api/blackbox/traffic", { data: { profile: previousProfile } });
  }
});

test("the provisioned Grafana overview loads", async ({ page }) => {
  const grafana = process.env.BLACKBOX_TEST_GRAFANA_URL ?? "http://127.0.0.1:3001";
  await page.goto(`${grafana}/d/blackbox-services`);
  await expect(page.getByText("Requests per second", { exact: true }).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Order latency distribution", { exact: true }).first()).toBeVisible();
  await capture(page, "grafana");
});
