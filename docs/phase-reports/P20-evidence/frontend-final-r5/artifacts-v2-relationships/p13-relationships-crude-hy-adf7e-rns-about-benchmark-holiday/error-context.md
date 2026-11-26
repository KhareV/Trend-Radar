# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p13-relationships.spec.ts >> crude hypothesis has zero issuer exposures and warns about benchmark holiday
- Location: tests/v2-relationships-browser/p13-relationships.spec.ts:40:5

# Error details

```
Test timeout of 45000ms exceeded.
```

```
Error: page.goto: Test timeout of 45000ms exceeded.
Call log:
  - navigating to "http://127.0.0.1:3105/relationships?entity_id=macro%3Acrude&as_known_at=2026-11-01T12%3A00%3A01Z", waiting until "load"

```

# Test source

```ts
  1   | import AxeBuilder from "@axe-core/playwright";
  2   | import { expect, test, type Page } from "@playwright/test";
  3   | import { execFileSync } from "node:child_process";
  4   | import { mkdtempSync, readFileSync, rmSync } from "node:fs";
  5   | import { tmpdir } from "node:os";
  6   | import { join } from "node:path";
  7   | // eslint-disable-next-line @typescript-eslint/no-explicit-any
  8   | type Json = any;
  9   | let fx: Json, root = "";
  10  | test.beforeAll(() => {
  11  |   root = mkdtempSync(join(tmpdir(), "tr-p13-browser-"));
  12  |   execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_relationship_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  13  |   fx = JSON.parse(readFileSync(join(root, "p13.json"), "utf8"));
  14  | });
  15  | test.afterAll(() => { if (root) rmSync(root, { recursive: true, force: true }); });
  16  | async function route(page: Page, response: () => Json = () => fx.fx, status: () => number = () => 200) {
  17  |   const calls: URL[] = [];
  18  |   await page.route("**/api/v2/relationships/explore?**", request => {
  19  |     calls.push(new URL(request.request().url()));
  20  |     return request.fulfill({ status: status(), contentType: "application/json", body: JSON.stringify(response()) });
  21  |   });
  22  |   return calls;
  23  | }
> 24  | const visit = (page: Page, data: Json = fx.fx) => page.goto(`/relationships?${new URLSearchParams({ entity_id: data.root_entity_id, as_known_at: data.as_known_at })}`);
      |                                                        ^ Error: page.goto: Test timeout of 45000ms exceeded.
  25  | const ready = (page: Page) => expect(page.getByText("Synthetic relationship evidence ready", { exact: true })).toBeVisible();
  26  | for (const width of [390, 768, 1024, 1440]) {
  27  |   test(`actual API relationships graph table, sources, two hops and macro vintages at ${width}px`, async ({ page }) => {
  28  |     await page.setViewportSize({ width, height: 900 }); await route(page); await visit(page); await ready(page);
  29  |     await expect(page.getByRole("region", { name: "Relationship graph table" })).toContainText("Source-confirmed issuer relationship");
  30  |     await expect(page.getByRole("region", { name: "Relationship graph table" })).toContainText("Sector hypothesis — inference");
  31  |     await expect(page.getByRole("region", { name: "Transmission paths" })).toContainText("materiality UNESTIMATED");
  32  |     await expect(page.getByRole("region", { name: "Macro release vintages" })).toContainText("84 INR_PER_USD");
  33  |     await page.getByText(/^Source passage 1:/).click();
  34  |     await expect(page.getByRole("blockquote").filter({ hasText: "iss_a FX_SENSITIVITY" })).toBeVisible();
  35  |     expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
  36  |     const violations = await new AxeBuilder({ page }).analyze();
  37  |     expect(violations.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => v.id)).toEqual([]);
  38  |   });
  39  | }
  40  | test("crude hypothesis has zero issuer exposures and warns about benchmark holiday", async ({ page }) => {
  41  |   await route(page, () => fx.crude); await visit(page, fx.crude); await ready(page);
  42  |   await expect(page.getByText(/^Zero visible issuer exposures/)).toBeVisible();
  43  |   await expect(page.getByText(/BENCHMARK_HOLIDAY_MISMATCH/)).toBeVisible();
  44  |   await expect(page.getByRole("region", { name: "Relationship graph table" })).toContainText("Hedging, fares, currency");
  45  |   await expect(page.getByRole("region", { name: "Relationship graph table" })).not.toContainText("Source-confirmed issuer relationship");
  46  | });
  47  | test("empty, partial and historical fixtures show coverage without implied forecast or live freshness", async ({ page }) => {
  48  |   let body = fx.empty; await route(page, () => body); await visit(page, body);
  49  |   await expect(page.getByText(/^No visible relationships for this selection/)).toBeVisible();
  50  |   body = fx.partial; await visit(page, body); await ready(page);
  51  |   await expect(page.getByText(/Partial graph — traversal cap reached/)).toBeVisible();
  52  |   const provenance = page.getByText(/^Known as of \d{4}-/);
  53  |   await expect(provenance).toContainText(body.as_known_at);
  54  |   await expect(provenance).toContainText(body.generated_at);
  55  |   await expect(provenance).not.toContainText("Live");
  56  | });
  57  | test("keyboard reaches graph, source disclosure, controls and bounded selection", async ({ page }) => {
  58  |   const calls = await route(page); await visit(page); await ready(page);
  59  |   const id = page.getByRole("combobox", { name: "Canonical entity ID" }); await id.focus();
  60  |   await page.keyboard.press("Tab"); await expect(page.getByRole("combobox", { name: "View" })).toBeFocused();
  61  |   await page.keyboard.press("Tab"); await expect(page.getByLabel("Known as of (UTC)")).toBeFocused();
  62  |   // A native datetime-local control exposes several internal segments; Tab walks them before leaving the control.
  63  |   const hops = page.getByRole("combobox", { name: "Hops" });
  64  |   for (let i = 0; i < 8 && !(await hops.evaluate(node => node === document.activeElement)); i += 1) await page.keyboard.press("Tab");
  65  |   await expect(hops).toBeFocused();
  66  |   await page.keyboard.press("ArrowUp"); await page.keyboard.press("Tab"); await expect(page.getByRole("button", { name: "Explore relationships" })).toBeFocused();
  67  |   // A request asks for no more than the constrained server bounds.
  68  |   expect(calls[0].searchParams.get("max_hops")).toBe("2"); expect(calls[0].searchParams.get("max_nodes")).toBe("30");
  69  |   const table = page.getByRole("region", { name: "Relationship graph table" }); await table.focus(); await expect(table).toBeFocused();
  70  |   await page.keyboard.press("Tab"); await expect(page.getByText(/^Source passage 1:/)).toBeFocused();
  71  |   await page.keyboard.press("Enter"); await expect(page.getByRole("blockquote").filter({ hasText: "iss_a FX_SENSITIVITY" })).toBeVisible();
  72  | });
  73  | test("rights refresh removes issuer evidence and preserves explicit withheld coverage", async ({ page }) => {
  74  |   let body = fx.fx; await route(page, () => body); await visit(page); await ready(page);
  75  |   body = fx.revoked; await page.getByRole("button", { name: "Refresh relationships and rights" }).click(); await ready(page);
  76  |   await expect(page.getByText(/^Zero visible issuer exposures/)).toBeVisible();
  77  |   await expect(page.getByRole("region", { name: "Relationship graph table" })).not.toContainText("Source-confirmed issuer relationship");
  78  |   await expect(page.getByText(/^Coverage: \d+ visible/)).toContainText(`${body.coverage.withheld} withheld`);
  79  | });
  80  | for (const status of [403, 503]) {
  81  |   test(`HTTP ${status} refresh withholds previously visible relationship evidence`, async ({ page }) => {
  82  |     let code = 200; await route(page, () => fx.fx, () => code); await visit(page); await ready(page);
  83  |     code = status; await page.getByRole("button", { name: "Refresh relationships and rights" }).click();
  84  |     await expect(page.getByText(status === 403 ? /Relationships disabled or rights revoked/ : /Relationship service error/)).toBeVisible();
  85  |     await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
  86  |   });
  87  | }
  88  | test("offline transition immediately suppresses all context and restores only a fresh request", async ({ page, context }) => {
  89  |   await route(page); await visit(page); await ready(page);
  90  |   await context.setOffline(true);
  91  |   await expect(page.getByText(/^Offline\. Relationships are not cached/)).toBeVisible();
  92  |   await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
  93  |   await context.setOffline(false); await ready(page);
  94  | });
  95  | test("malformed source/graph response is discarded, including oversize macro lists", async ({ page }) => {
  96  |   let body = fx.fx; await route(page, () => body); await visit(page); await ready(page);
  97  |   body = JSON.parse(JSON.stringify(fx.fx)); body.macro_observations = Array.from({ length: 101 }, () => fx.fx.macro_observations[0]);
  98  |   await page.getByRole("button", { name: "Refresh relationships and rights" }).click();
  99  |   await expect(page.getByText("Relationship list exceeds its cap")).toBeVisible();
  100 |   await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
  101 | });
  102 | 
  103 | const clone = (value: Json): Json => JSON.parse(JSON.stringify(value));
  104 | test("an issuer view labels each step as sourced, hypothesis or contested and shows reverse traversal", async ({ page }) => {
  105 |   await route(page, () => fx.issuer); await visit(page, fx.issuer); await ready(page);
  106 |   const paths = page.getByRole("region", { name: "Transmission paths" });
  107 |   await expect(paths).toContainText("traversed against its stated direction");
  108 |   await expect(paths).toContainText("(sourced");
  109 |   await expect(page.getByText(/^Results for issuer:/)).toBeVisible();
  110 |   if (fx.issuer.paths.some((p: { grade: string }) => p.grade === "SCENARIO_HYPOTHESIS")) await expect(paths).toContainText("this path is a scenario, not an established exposure");
  111 | });
  112 | test("going offline and back online never shows the earlier answer as fresh", async ({ page, context }) => {
  113 |   let release: () => void = () => undefined; let held = false;
  114 |   const gate = new Promise<void>(resolve => { release = resolve; });
  115 |   await page.route("**/api/v2/relationships/explore?**", async request => {
  116 |     if (held) await gate;
  117 |     await request.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fx.fx) });
  118 |   });
  119 |   await visit(page); await ready(page);
  120 |   await context.setOffline(true);
  121 |   await expect(page.getByText(/^Offline\. Relationships are not cached/)).toBeVisible();
  122 |   held = true; await context.setOffline(false);
  123 |   await expect(page.getByText("Checking relationship evidence and current rights…")).toBeVisible();   // the old answer is NOT reused while the new request is pending
  124 |   await expect(page.getByRole("region", { name: "Relationship graph table" })).toHaveCount(0);
```