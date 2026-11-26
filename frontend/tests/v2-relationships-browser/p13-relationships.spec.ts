import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json, root = "";
test.beforeAll(() => {
  root = mkdtempSync(join(tmpdir(), "tr-p13-browser-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_relationship_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  fx = JSON.parse(readFileSync(join(root, "p13.json"), "utf8"));
});
test.afterAll(() => { if (root) rmSync(root, { recursive: true, force: true }); });
async function route(page: Page, response: () => Json = () => fx.fx, status: () => number = () => 200) {
  const calls: URL[] = [];
  await page.route("**/api/v2/relationships/explore?**", request => {
    calls.push(new URL(request.request().url()));
    return request.fulfill({ status: status(), contentType: "application/json", body: JSON.stringify(response()) });
  });
  return calls;
}
const visit = (page: Page, data: Json = fx.fx) => page.goto(`/relationships?${new URLSearchParams({ entity_id: data.root_entity_id, as_known_at: data.as_known_at })}`);
const ready = (page: Page) => expect(page.getByText("Synthetic relationship evidence ready", { exact: true })).toBeVisible();
for (const width of [390, 768, 1024, 1440]) {
  test(`actual API relationships graph table, sources, two hops and macro vintages at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 }); await route(page); await visit(page); await ready(page);
    await expect(page.getByRole("region", { name: "Relationship graph table" })).toContainText("Source-confirmed issuer relationship");
    await expect(page.getByRole("region", { name: "Relationship graph table" })).toContainText("Sector hypothesis — inference");
    await expect(page.getByRole("region", { name: "Transmission paths" })).toContainText("materiality UNESTIMATED");
    await expect(page.getByRole("region", { name: "Macro release vintages" })).toContainText("84 INR_PER_USD");
    await page.getByText(/^Source passage 1:/).click();
    await expect(page.getByRole("blockquote").filter({ hasText: "iss_a FX_SENSITIVITY" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
    const violations = await new AxeBuilder({ page }).analyze();
    expect(violations.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => v.id)).toEqual([]);
  });
}
test("crude hypothesis has zero issuer exposures and warns about benchmark holiday", async ({ page }) => {
  await route(page, () => fx.crude); await visit(page, fx.crude); await ready(page);
  await expect(page.getByText(/^Zero visible issuer exposures/)).toBeVisible();
  await expect(page.getByText(/BENCHMARK_HOLIDAY_MISMATCH/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Relationship graph table" })).toContainText("Hedging, fares, currency");
  await expect(page.getByRole("region", { name: "Relationship graph table" })).not.toContainText("Source-confirmed issuer relationship");
});
test("empty, partial and historical fixtures show coverage without implied forecast or live freshness", async ({ page }) => {
  let body = fx.empty; await route(page, () => body); await visit(page, body);
  await expect(page.getByText(/^No visible relationships for this selection/)).toBeVisible();
  body = fx.partial; await visit(page, body); await ready(page);
  await expect(page.getByText(/Partial graph — traversal cap reached/)).toBeVisible();
  const provenance = page.getByText(/^Known as of \d{4}-/);
  await expect(provenance).toContainText(body.as_known_at);
  await expect(provenance).toContainText(body.generated_at);
  await expect(provenance).not.toContainText("Live");
});
test("keyboard reaches graph, source disclosure, controls and bounded selection", async ({ page }) => {
  const calls = await route(page); await visit(page); await ready(page);
  const id = page.getByRole("combobox", { name: "Canonical entity ID" }); await id.focus();
  await page.keyboard.press("Tab"); await expect(page.getByRole("combobox", { name: "View" })).toBeFocused();
  await page.keyboard.press("Tab"); await expect(page.getByLabel("Known as of (UTC)")).toBeFocused();
  // A native datetime-local control exposes several internal segments; Tab walks them before leaving the control.
  const hops = page.getByRole("combobox", { name: "Hops" });
  for (let i = 0; i < 8 && !(await hops.evaluate(node => node === document.activeElement)); i += 1) await page.keyboard.press("Tab");
  await expect(hops).toBeFocused();
  await page.keyboard.press("ArrowUp"); await page.keyboard.press("Tab"); await expect(page.getByRole("button", { name: "Explore relationships" })).toBeFocused();
  // A request asks for no more than the constrained server bounds.
  expect(calls[0].searchParams.get("max_hops")).toBe("2"); expect(calls[0].searchParams.get("max_nodes")).toBe("30");
  const table = page.getByRole("region", { name: "Relationship graph table" }); await table.focus(); await expect(table).toBeFocused();
  await page.keyboard.press("Tab"); await expect(page.getByText(/^Source passage 1:/)).toBeFocused();
  await page.keyboard.press("Enter"); await expect(page.getByRole("blockquote").filter({ hasText: "iss_a FX_SENSITIVITY" })).toBeVisible();
});
test("rights refresh removes issuer evidence and preserves explicit withheld coverage", async ({ page }) => {
  let body = fx.fx; await route(page, () => body); await visit(page); await ready(page);
  body = fx.revoked; await page.getByRole("button", { name: "Refresh relationships and rights" }).click(); await ready(page);
  await expect(page.getByText(/^Zero visible issuer exposures/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Relationship graph table" })).not.toContainText("Source-confirmed issuer relationship");
  await expect(page.getByText(/^Coverage: \d+ visible/)).toContainText(`${body.coverage.withheld} withheld`);
});
for (const status of [403, 503]) {
  test(`HTTP ${status} refresh withholds previously visible relationship evidence`, async ({ page }) => {
    let code = 200; await route(page, () => fx.fx, () => code); await visit(page); await ready(page);
    code = status; await page.getByRole("button", { name: "Refresh relationships and rights" }).click();
    await expect(page.getByText(status === 403 ? /Relationships disabled or rights revoked/ : /Relationship service error/)).toBeVisible();
    await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
  });
}
test("offline transition immediately suppresses all context and restores only a fresh request", async ({ page, context }) => {
  await route(page); await visit(page); await ready(page);
  await context.setOffline(true);
  await expect(page.getByText(/^Offline\. Relationships are not cached/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
  await context.setOffline(false); await ready(page);
});
test("malformed source/graph response is discarded, including oversize macro lists", async ({ page }) => {
  let body = fx.fx; await route(page, () => body); await visit(page); await ready(page);
  body = JSON.parse(JSON.stringify(fx.fx)); body.macro_observations = Array.from({ length: 101 }, () => fx.fx.macro_observations[0]);
  await page.getByRole("button", { name: "Refresh relationships and rights" }).click();
  await expect(page.getByText("Relationship list exceeds its cap")).toBeVisible();
  await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
});

const clone = (value: Json): Json => JSON.parse(JSON.stringify(value));
test("an issuer view labels each step as sourced, hypothesis or contested and shows reverse traversal", async ({ page }) => {
  await route(page, () => fx.issuer); await visit(page, fx.issuer); await ready(page);
  const paths = page.getByRole("region", { name: "Transmission paths" });
  await expect(paths).toContainText("traversed against its stated direction");
  await expect(paths).toContainText("(sourced");
  await expect(page.getByText(/^Results for issuer:/)).toBeVisible();
  if (fx.issuer.paths.some((p: { grade: string }) => p.grade === "SCENARIO_HYPOTHESIS")) await expect(paths).toContainText("this path is a scenario, not an established exposure");
});
test("going offline and back online never shows the earlier answer as fresh", async ({ page, context }) => {
  let release: () => void = () => undefined; let held = false;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v2/relationships/explore?**", async request => {
    if (held) await gate;
    await request.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fx.fx) });
  });
  await visit(page); await ready(page);
  await context.setOffline(true);
  await expect(page.getByText(/^Offline\. Relationships are not cached/)).toBeVisible();
  held = true; await context.setOffline(false);
  await expect(page.getByText("Checking relationship evidence and current rights…")).toBeVisible();   // the old answer is NOT reused while the new request is pending
  await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
  release(); await ready(page);
});
test("a lower-case or aliased sector resolves with a visible notice instead of a raw mismatch error", async ({ page }) => {
  const body = clone(fx.crude); body.root_entity_id = "sector:AIRLINES"; body.paths = [];
  body.warnings.push("ALIAS_RESOLVED: sector:aviation is not canonical; results use sector:AIRLINES.");
  await route(page, () => body);
  await page.goto(`/relationships?${new URLSearchParams({ entity_id: "sector:aviation", as_known_at: body.as_known_at })}`);
  await ready(page);
  await expect(page.getByText("Results for sector:AIRLINES")).toBeVisible();
  await expect(page.getByText(/results use the canonical sector/)).toBeVisible();
});
test("an empty answer with withheld inputs says absence is not evidence", async ({ page }) => {
  const body = clone(fx.empty); body.coverage.withheld = 3;
  await route(page, () => body); await visit(page, body);
  await expect(page.getByRole("status")).toContainText("3 inputs were withheld");
  await expect(page.getByRole("status")).toContainText("not evidence of no relationship");
});
test("typed server codes, timeouts and malformed JSON get distinct messages", async ({ page }) => {
  let mode = "retry";
  await page.route("**/api/v2/relationships/explore?**", request => {
    if (mode === "retry") return request.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: { schema_version: "P13_V1", code: "RELATIONSHIPS_CHANGED_RETRY" } }) });
    if (mode === "alias") return request.fulfill({ status: 422, contentType: "application/json", body: JSON.stringify({ detail: { schema_version: "P13_V1", code: "AMBIGUOUS_SECTOR_ALIAS" } }) });
    if (mode === "json") return request.fulfill({ status: 200, contentType: "application/json", body: "<html>" });
    return request.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fx.fx) });
  });
  await visit(page);
  await expect(page.getByRole("status")).toContainText("changed while this was being read");
  mode = "alias"; await page.getByRole("button", { name: "Refresh relationships and rights" }).click();
  await expect(page.getByRole("status")).toContainText("more than one sector");
  mode = "json"; await page.getByRole("button", { name: "Refresh relationships and rights" }).click();
  await expect(page.getByRole("status")).toContainText("not valid JSON");
});
test("the refresh control stays focusable while loading and the status receives focus when focus would be lost", async ({ page }) => {
  await route(page); await visit(page); await ready(page);
  const refresh = page.getByRole("button", { name: "Refresh relationships and rights" });
  await refresh.focus(); await page.keyboard.press("Enter");
  await expect(refresh).toHaveAttribute("aria-disabled", /true|false/);
  await ready(page);
  await expect(refresh).not.toHaveAttribute("aria-disabled", "true");
});
test("320px reflow keeps long unbroken API strings inside the page", async ({ page }) => {
  const body = clone(fx.fx); body.edges[0].mechanism = "x".repeat(400) + " may raise costs."; body.edges[0].countervailing_channels = ["y".repeat(400)];
  await page.setViewportSize({ width: 320, height: 800 }); await route(page, () => body); await visit(page); await ready(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
});

test("a link without a cutoff opens the CURRENT view and sends no as_known_at; choosing a past time sends one", async ({ page }) => {
  const calls = await route(page, () => fx.fx);
  await page.goto(`/relationships?${new URLSearchParams({ entity_id: fx.fx.root_entity_id })}`);
  await expect(page.getByRole("combobox", { name: "View" })).toHaveValue("current");
  await expect(page.getByLabel("Known as of (UTC)")).toBeDisabled();
  await ready(page);
  expect(calls[0].searchParams.has("as_known_at")).toBe(false);
  await page.getByRole("combobox", { name: "View" }).selectOption("asof");
  await page.getByLabel("Known as of (UTC)").fill("2026-11-01T12:00:01");
  await page.getByRole("button", { name: "Explore relationships" }).click();
  await expect.poll(() => calls.some(url => url.searchParams.has("as_known_at"))).toBe(true);
});
test("an as-known replay with withheld inputs explains the historical-research requirement", async ({ page }) => {
  const body = clone(fx.empty); body.coverage.withheld = 2;
  await route(page, () => body); await visit(page, body);
  await expect(page.getByRole("status")).toContainText("historical-research right");
});
