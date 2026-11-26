import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { evaluateScreen } from "../../lib/v2/screenAst";
import type { CompleteGeneration } from "../../lib/v2/contracts";

const base = { schema_version: "P05_V1", scan_run_id: "p08-browser-run", manifest_sha256: "d".repeat(64), universe_revision_id: "p08-browser-universe", as_of_session_date: "2026-10-30", published_at: "2026-10-30T12:00:00Z", method_version: "legacy_v1", provider_vintages: {}, rights_mode: "SYNTHETIC_ONLY", source: "LIVE", quality: { expected_count: 5, accounted_count: 5, eligible_count: 5 } };
const items = Array.from({ length: 5 }, (_, i) => ({ listing_id: `NSE:SCREEN-${i}`, ticker: `SCREEN-${i}`, name: `Long synthetic screening issuer name ${i}`, sector: i < 3 ? "A" : "B", last_price: i === 0 ? 0 : i * 25, rs_rank: i * 20, composite_score: i * 20, trend_template_pass: i === 0 ? false : true, vcp_detected: i === 1 ? null : false, chart: null, rights_mode: "SYNTHETIC_ONLY" }));
const serving = { ...base, data: { items, total_count: 5, limit: 1000, next_cursor: null, order: "desc" } };
const generation: CompleteGeneration = { envelope: serving as CompleteGeneration["envelope"], stocks: {}, source_fetched_at: "2026-10-30T12:01:00Z", manifest_verified: true };
async function routes(page: import("@playwright/test").Page, options: { screeningRights?: boolean; rightsDelayMs?: number; servingPartial?: boolean } = {}) {
  await page.route("**/api/v2/serving/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(options.servingPartial ? { ...serving, quality: { ...base.quality, expected_count: 6, accounted_count: 6 } } : serving) }));
  await page.route("**/api/v2/market/intelligence?**", route => route.fulfill({ status: 503, contentType: "application/json", body: "{}" }));
  await page.route("**/api/v2/screening/evaluate", async route => {
    if (options.screeningRights) { if (options.rightsDelayMs) await new Promise(resolve => setTimeout(resolve, options.rightsDelayMs)); return route.fulfill({ status: 403, contentType: "application/json", body: '{"detail":{"code":"RIGHTS_BLOCKED"}}' }); }
    const request = route.request().postDataJSON();
    const data = await evaluateScreen(generation, request.screen);
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ ...base, data }) });
  });
}

for (const width of [390, 768, 1024, 1440]) test(`screen builder, result table and saved workflow remain accessible at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 850 }); await page.emulateMedia({ reducedMotion: "reduce" });
  await routes(page); await page.goto("/");
  const panel = page.getByRole("region", { name: "Advanced screener" });
  await expect(panel).toContainText("Preview: 5 match");
  await panel.getByRole("button", { name: "Apply screen" }).click();
  await expect(panel).toContainText("Pinned live API · parity checked against local evaluator");
  await expect(panel.getByRole("region", { name: "Screen results, scroll for columns" }).getByRole("row")).toHaveCount(6);
  await panel.getByRole("button", { name: "Add nested group" }).click();
  await expect(panel.getByRole("group", { name: "Nested group" })).toBeVisible();
  await expect(panel).toContainText("Preview: 2 match");
  await panel.getByRole("button", { name: "Remove group" }).click();
  await expect(panel).toContainText("Preview: 5 match");
  await panel.getByRole("textbox", { name: "Screen name" }).fill("Saved synthetic screen");
  await panel.getByRole("button", { name: "Save", exact: true }).click();
  await expect(panel).toContainText("1 local screens");
  await page.reload();
  await expect(page.getByRole("region", { name: "Advanced screener" })).toContainText("1 local screens");
  await expect(page.getByRole("option", { name: "Saved synthetic screen" })).toHaveCount(1);
  const after = page.getByRole("region", { name: "Advanced screener" });
  await after.getByText("Import, export and share rules").click();
  await after.getByRole("button", { name: "Create share link" }).click();
  const link = await after.getByRole("textbox", { name: "Reviewable rule link" }).inputValue();
  expect(link).toContain("?screen=");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const axe = await new AxeBuilder({ page }).analyze();
  expect(axe.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, nodes: v.nodes.map(n => ({ target: n.target, html: n.html, summary: n.failureSummary })) }))).toEqual([]);
});

test("offline cache evaluates local rules, partial population and rights denial withhold results", async ({ page }) => {
  let online = true;
  await page.route("**/api/v2/serving/**", route => route.fulfill(online ? { contentType: "application/json", body: JSON.stringify(serving) } : { status: 500, body: "{}" }));
  await page.route("**/api/v2/market/intelligence?**", route => route.fulfill({ status: 503, body: "{}" }));
  await page.goto("/");
  await expect(page.getByRole("region", { name: "Advanced screener" })).toContainText("Preview: 5 match");
  online = false;
  await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("Offline · verified cached generation");
  const panel = page.getByRole("region", { name: "Advanced screener" });
  await panel.getByRole("button", { name: "Apply screen" }).click();
  await expect(panel).toContainText("Verified offline generation · local evaluator");
  await expect(panel).toContainText("original session retained");
});

test("screening rights 403 revokes P05 generation and cached results", async ({ page }) => {
  await routes(page, { screeningRights: true }); await page.goto("/");
  const panel = page.getByRole("region", { name: "Advanced screener" });
  await expect(panel).toContainText("Preview: 5 match");
  await panel.getByRole("button", { name: "Apply screen" }).click();
  await expect(page.getByRole("status")).toContainText("Data rights blocked");
  await expect(panel).toContainText("screening withheld");
  expect(await page.evaluate(() => localStorage.getItem("trendradar.serving.P05_V1.complete.v1"))).toBeNull();
});

test("late rights denial still revokes after a rule edit invalidates the pending result", async ({ page }) => {
  await routes(page, { screeningRights: true, rightsDelayMs: 400 }); await page.goto("/");
  const panel = page.getByRole("region", { name: "Advanced screener" });
  await expect(panel).toContainText("Preview: 5 match");
  await panel.getByRole("button", { name: "Apply screen" }).click();
  await panel.getByRole("button", { name: "Add condition" }).click();
  await expect(page.getByRole("status")).toContainText("Data rights blocked");
  await expect(panel).toContainText("screening withheld");
});

test("accounted but excluded listings and malicious share rule display honest coverage", async ({ page }) => {
  await routes(page, { servingPartial: true }); await page.goto("/?screen=%3Cscript%3E");
  const panel = page.getByRole("region", { name: "Advanced screener" });
  await expect(page.getByRole("status")).toContainText("6/6 listings accounted for · 5 eligible");
  await expect(panel).toContainText("1 excluded expected listings");
  await expect(panel.getByRole("alert")).toContainText("Invalid screen share link");
});
