import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const url = "**/api/v2/ops/health";
async function ready(page: Page) { await page.goto("/ops"); await expect(page.getByTestId("ops-live")).toHaveText("Current local fixture health received.", { timeout: 30_000 }); }
async function checkAxe(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map(v => v.id)).toEqual([]);
  const width = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(width).toBeLessThanOrEqual(1);
}

test("actual fixture health is private, read-only, responsive and keyboard reachable", async ({ page }) => {
  const external: string[] = [], mutations: string[] = [];
  page.on("request", r => { if (!r.url().startsWith("http://127.0.0.1:")) external.push(r.url()); if (r.url().includes("/api/v2/ops") && r.method() !== "GET") mutations.push(r.url()); });
  for (const width of [390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 }); await ready(page);
    await expect(page.getByTestId("ops-api")).toBeVisible();
    await expect(page.getByText(/Production authorization: blocked/)).toBeVisible();
    await checkAxe(page);
  }
  const button = page.getByRole("button", { name: "Refresh health" });
  await button.focus(); await expect(button).toBeFocused(); await page.keyboard.press("Enter");
  await expect(page.getByTestId("ops-live")).toHaveText("Current local fixture health received.");
  expect(external).toEqual([]); expect(mutations).toEqual([]);
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length, document.cookie])).toEqual([0, 0, ""]);
  expect((await page.content()).includes("fixture.cap")).toBe(false);
});

test("failed refresh withdraws prior health for denied, unavailable, malformed, and offline", async ({ page }) => {
  await ready(page);
  for (const [status, expected] of [[403, "Access denied. Current health is unknown."], [503, "Health service unavailable. Current health is unknown."]] as const) {
    await page.route(url, async route => route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ detail: { schema_version: "P20_V1", code: "DENIED" } }) }));
    await page.getByRole("button", { name: "Refresh health" }).click();
    await expect(page.getByTestId("ops-live")).toHaveText(expected); await expect(page.getByTestId("ops-api")).toHaveCount(0);
    await checkAxe(page); await page.unroute(url); await ready(page);
  }
  await page.route(url, async route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ schema_version: "P20_V1", production_authorization: "APPROVED" }) }));
  await page.getByRole("button", { name: "Refresh health" }).click();
  await expect(page.getByTestId("ops-live")).toHaveText("Health response was invalid. Current health is unknown."); await expect(page.getByTestId("ops-api")).toHaveCount(0);
  await page.unroute(url); await ready(page);
  await page.evaluate(() => window.dispatchEvent(new Event("offline")));
  await expect(page.getByTestId("ops-live")).toHaveText("Offline. Current health is unknown."); await expect(page.getByTestId("ops-api")).toHaveCount(0);
});

test("an older response cannot replace the newer result after a refresh race", async ({ page }) => {
  await ready(page);
  let release: (() => void) | undefined;
  await page.route(url, async route => { await new Promise<void>(resolve => { release = resolve; }); await route.fulfill({ status: 503, contentType: "application/json", body: "{}" }).catch(() => undefined); });
  await page.getByRole("button", { name: "Refresh health" }).click();
  await expect(page.getByTestId("ops-live")).toContainText("Earlier results are withdrawn");
  await expect(page.getByTestId("ops-api")).toHaveCount(0);
  await page.evaluate(() => window.dispatchEvent(new Event("offline")));
  release?.();
  await expect(page.getByTestId("ops-live")).toContainText("Offline");
  await expect(page.getByTestId("ops-api")).toHaveCount(0);
});

test("rights denial and optional AI off are rendered as blocked/disabled from a backend-produced health shape", async ({ page }) => {
  await page.route(url, async route => {
    const actual = await route.fetch();
    expect(actual.status()).toBe(200);
    const body = await actual.json();
    const rights = body.components.find((c: { component: string }) => c.component === "source_rights");
    const assistant = body.components.find((c: { component: string }) => c.component === "assistant");
    Object.assign(rights, { status: "BLOCKED", rights_mode: "BLOCKED", reason: "RIGHTS_REVOKED", alert_level: "CRITICAL", last_success: null });
    Object.assign(assistant, { status: "DISABLED", rights_mode: "SYNTHETIC_ONLY", reason: "ASSISTANT_DISABLED", alert_level: "INFO", last_success: null, latency: null, coverage: {} });
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  });
  await ready(page);
  await expect(page.getByTestId("ops-source_rights")).toContainText("blocked · critical alert");
  await expect(page.getByTestId("ops-source_rights")).toContainText("rights revoked");
  await expect(page.getByTestId("ops-assistant")).toContainText("disabled · info alert");
  await checkAxe(page);
});
