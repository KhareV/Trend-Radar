import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

// The fixture is validated by the backend response model and the browser adapter.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json;
let root = "";
test.beforeAll(async () => {
  root = await mkdtemp(join(tmpdir(), "tr-p12-browser-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_research_fixture.py", root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  fx = JSON.parse(await readFile(join(root, "p12.json"), "utf8"));
});
test.afterAll(async () => { if (root) await rm(root, { recursive: true, force: true }); });
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
interface Options { research?: (url: URL) => Json; researchStatus?: (url: URL) => number; offline?: () => boolean; evidenceStatus?: () => number; hold?: Promise<void> }
async function routes(page: Page, options: Options = {}) {
  const requests: URL[] = [];
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/stocks/**", route => {
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split("/stocks/")[1].replace("/evidence", ""));
    return options.evidenceStatus?.() ? json(route, {}, options.evidenceStatus()) : json(route, fx.evidence[id]);
  });
  await page.route("**/api/v2/compare?**", route => json(route, new URL(route.request().url()).searchParams.get("listing_ids") === "NSE:AAA,NSE:BBB" ? fx.compare_shared : fx.compare_distinct));
  await page.route("**/api/v2/issuers/*/research?**", async route => {
    const url = new URL(route.request().url()); requests.push(url);
    if (options.hold) await options.hold;
    if (options.offline?.()) return route.abort();
    const status = options.researchStatus?.(url) ?? 200;
    if (status !== 200) return json(route, { detail: { schema_version: "P12_V1", code: status === 403 ? "CONTEXT_DISABLED" : "RESEARCH_CHANGED_RETRY" } }, status);
    return json(route, options.research?.(url) ?? (url.searchParams.get("consolidation") === "STANDALONE" ? fx.standalone : url.searchParams.has("as_known_at") && url.searchParams.get("as_known_at") === fx.later_cutoff ? fx.later : fx.research[url.searchParams.get("listing_id")!]));
  });
  return requests;
}
const stock = (page: Page) => page.goto("/stock/NSE%3AAAA");
const panel = (page: Page, name: string) => page.getByRole("tabpanel", { name, exact: true });
const ready = (page: Page) => expect(page.getByText(/^Issuer research ready;/)).toBeVisible();
const comparison = (page: Page) => page.getByRole("region", { name: "Company research comparison (synthetic fixture)" });
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth > innerWidth);

for (const width of [390, 1440]) {
  test(`six stock tabs expose source-backed research and accessible local tables at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 }); await routes(page); await stock(page); await ready(page);
    await expect(page.getByRole("tab")).toHaveCount(6);
    const sections = ["Technical", "Financials", "Events", "Governance / Ownership", "Risk", "Evidence"];
    for (const name of sections) {
      await page.getByRole("tab", { name, exact: true }).click();
      await expect(page.getByRole("tab", { name, exact: true })).toHaveAttribute("aria-selected", "true");
      await expect(panel(page, name)).toBeVisible();
      expect(await overflow(page)).toBe(false);
      const result = await new AxeBuilder({ page }).analyze();
      expect(result.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => v.id)).toEqual([]);
    }
    await expect(panel(page, "Evidence")).toContainText("Source evidence and revisions");
    await expect(panel(page, "Evidence")).toContainText("ins_iss_a");
    await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText(fx.leaderboard.scan_run_id);
  });
}

test("tab keyboard wraps, Home/End work, and selected panels are labelled", async ({ page }) => {
  await routes(page); await stock(page); await ready(page);
  const technical = page.getByRole("tab", { name: "Technical", exact: true });
  await technical.focus(); await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("tab", { name: "Evidence", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowRight"); await expect(technical).toBeFocused();
  await page.keyboard.press("ArrowRight"); await expect(page.getByRole("tab", { name: "Financials", exact: true })).toBeFocused();
  await page.keyboard.press("End"); await expect(panel(page, "Evidence")).toBeVisible();
  await page.keyboard.press("Home"); await expect(technical).toBeFocused();
  await expect(page.locator('[role="tab"][tabindex="0"]')).toHaveCount(1);
  await page.keyboard.press("Tab"); await expect(panel(page, "Technical")).toBeFocused();
});

test("financial periods and scopes stay separate and missing measures have reasons", async ({ page }) => {
  const requests = await routes(page); await stock(page); await ready(page);
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  const financials = panel(page, "Financials");
  await expect(financials.getByRole("region", { name: "Income statement table, scroll for columns", exact: true })).toContainText("120 crores INR");
  await expect(financials).toContainText("0.15 fraction");
  await expect(financials).toContainText("shares");
  await financials.getByLabel("Fiscal period type").selectOption("QUARTER");
  await expect(financials.getByRole("region", { name: "Income statement table, scroll for columns", exact: true })).toContainText("31 crores INR");
  await expect(financials.getByRole("region", { name: "Income statement table, scroll for columns", exact: true })).not.toContainText("120 crores INR");
  await page.getByLabel("Statement scope").selectOption("STANDALONE"); await ready(page);
  await expect(financials).toContainText("standalone scope");
  await expect(financials).toContainText("No source-backed income statement observation is available");
  await financials.getByLabel("Fiscal period type").selectOption("QUARTER");
  await expect(financials.getByRole("region", { name: "Income statement table, scroll for columns", exact: true })).toContainText("19 crores INR");
  expect(requests.at(-1)?.searchParams.get("consolidation")).toBe("STANDALONE");
});

test("event occurrence, publication and availability are distinct; later evidence cannot explain pinned prices", async ({ page }) => {
  const requests = await routes(page); await stock(page); await ready(page);
  await page.getByRole("tab", { name: "Events", exact: true }).click();
  const events = panel(page, "Events");
  await expect(events.getByRole("list", { name: "Company events in availability order" }).getByRole("listitem").first()).toContainText("Occurred");
  await expect(events).toContainText("2026-10-30"); await expect(events).toContainText("First available");
  const before = fx.research["NSE:AAA"].events.length;
  await expect(events.getByRole("heading", { level: 3 })).toHaveCount(before);
  await page.getByLabel("Context known as of (UTC)").fill("2026-11-02T15:00"); await ready(page);
  expect(requests.at(-1)?.searchParams.get("as_known_at")).toBe(fx.later_cutoff);
  await expect(events.getByRole("heading", { level: 3 })).toHaveCount(fx.later.events.length);
  await expect(events.getByText(/became available after the pinned generation/)).toBeVisible();
  await expect(events).toContainText("does not mean the event caused a price change");
  await page.getByRole("button", { name: "Use generation publication" }).click(); await ready(page);
  await expect(events.getByRole("heading", { level: 3 })).toHaveCount(before);
});

test("event cards support Up/Down/Home/End navigation without stealing focus from source links", async ({ page }) => {
  await routes(page); await stock(page); await ready(page);
  await page.getByRole("tab", { name: "Events", exact: true }).click();
  const events = panel(page, "Events");
  const timeline = events.getByRole("list", { name: "Company events in availability order" });
  const cards = timeline.locator(":scope > li");
  const count = await cards.count();
  expect(count).toBeGreaterThan(1);
  await expect(events).toContainText("Focus an event and use Up/Down or Home/End");
  for (const card of await cards.all()) {
    await expect(card).toHaveAttribute("tabindex", "0");
    await expect(card).toHaveRole("listitem");
  }
  await events.focus(); await page.keyboard.press("Tab");
  await expect(cards.first()).toBeFocused();
  await page.keyboard.press("ArrowDown"); await expect(cards.nth(1)).toBeFocused();
  await page.keyboard.press("ArrowUp"); await expect(cards.first()).toBeFocused();
  await page.keyboard.press("ArrowUp"); await expect(cards.first()).toBeFocused();
  await page.keyboard.press("End"); await expect(cards.last()).toBeFocused();
  await page.keyboard.press("ArrowDown"); await expect(cards.last()).toBeFocused();
  await page.keyboard.press("Home"); await expect(cards.first()).toBeFocused();
  await page.keyboard.press("Tab");
  const source = cards.first().getByRole("link", { name: "Open source" });
  await expect(source).toBeFocused();
  await page.keyboard.press("ArrowDown"); await expect(source).toBeFocused();
  await page.keyboard.press("End"); await expect(source).toBeFocused();
});

test("refresh clears old passages when current rights withhold facts", async ({ page }) => {
  let revoked = false;
  await routes(page, { research: () => revoked ? fx.revoked : fx.research["NSE:AAA"] }); await stock(page); await ready(page);
  await page.getByRole("tab", { name: "Evidence", exact: true }).click();
  await expect(panel(page, "Evidence").locator("summary").first()).toContainText("Revenue");
  revoked = true; await page.getByRole("button", { name: "Refresh context and rights" }).click(); await ready(page);
  await expect(panel(page, "Evidence").locator("summary")).toHaveCount(0);
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  await expect(panel(page, "Financials")).toContainText("withheld");
  await expect(panel(page, "Financials").getByRole("table")).toHaveCount(0);
});

test("403 and network failure remove company context, preserve technical evidence and recover", async ({ page }) => {
  let status = 200, offline = false;
  await routes(page, { researchStatus: () => status, offline: () => offline }); await stock(page); await ready(page);
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  status = 403; await page.getByRole("button", { name: "Refresh context and rights" }).click();
  await expect(panel(page, "Financials")).toContainText("Context rights or fixture access are blocked");
  await expect(panel(page, "Financials").getByRole("table")).toHaveCount(0);
  status = 200; offline = true; await page.getByRole("button", { name: "Refresh context and rights" }).click();
  await expect(panel(page, "Financials")).toContainText("Company context unavailable");
  await expect(panel(page, "Financials").getByRole("table")).toHaveCount(0);
  await page.getByRole("tab", { name: "Technical", exact: true }).click();
  await expect(panel(page, "Technical").getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  offline = false; await page.getByRole("button", { name: "Refresh context and rights" }).click(); await ready(page);
});

test("offline technical cache never makes company research available", async ({ page }) => {
  let evidenceStatus = 0;
  const requests = await routes(page, { evidenceStatus: () => evidenceStatus }); await stock(page); await ready(page);
  const count = requests.length; evidenceStatus = 503;
  await page.getByRole("button", { name: "Retry live evidence" }).first().click();
  await expect(page.getByRole("status").first()).toContainText("Offline");
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  await expect(panel(page, "Financials")).toContainText("absent from offline snapshots");
  await expect(panel(page, "Financials").getByRole("table")).toHaveCount(0);
  expect(requests.length).toBe(count);
});

for (const mismatch of ["issuer", "generation"]) {
  test(`unrelated ${mismatch} responses fail closed`, async ({ page }) => {
    const wrong = clone(fx.research["NSE:AAA"]);
    if (mismatch === "issuer") wrong.issuer_id = "iss_b";
    else wrong.technical.scan_run_id = "wrong-generation";
    await routes(page, { research: () => wrong }); await stock(page);
    await page.getByRole("tab", { name: "Financials", exact: true }).click();
    await expect(panel(page, "Financials")).toContainText("Research identity or generation mismatch");
    await expect(panel(page, "Financials").getByRole("table")).toHaveCount(0);
  });
}

test("640px with 200% text and spacing overrides preserves every tab and control", async ({ page }) => {
  await page.setViewportSize({ width: 640, height: 512 }); await routes(page); await stock(page); await ready(page);
  await page.addStyleTag({ content: "html{font-size:200% !important} *{line-height:1.5 !important;letter-spacing:0.12em !important;word-spacing:0.16em !important} p{margin-bottom:2em !important}" });
  for (const name of ["Technical", "Financials", "Events", "Governance / Ownership", "Risk", "Evidence"]) {
    await page.getByRole("tab", { name, exact: true }).click();
    await expect(panel(page, name)).toBeVisible();
    const outliers = await page.evaluate(() => Array.from(document.querySelectorAll("body *")).filter(element => {
      const rect = element.getBoundingClientRect();
      return (rect.right > innerWidth || element.scrollWidth > element.clientWidth + 1) && rect.width > 0 && !element.closest('[class*="overflow-x-auto"]');
    }).map(element => ({ tag: element.tagName, text: element.textContent?.slice(0, 180), className: element.className, right: element.getBoundingClientRect().right, width: element.clientWidth, scroll: element.scrollWidth })).slice(-12));
    const dimensions = await page.evaluate(() => ({ width: innerWidth, scroll: document.documentElement.scrollWidth }));
    expect(await overflow(page), `${name}: ${JSON.stringify(dimensions)} ${JSON.stringify(outliers)}`).toBe(false);
  }
  await expect(page.getByLabel("Context known as of (UTC)")).toBeVisible();
  await expect(page.getByRole("button", { name: "Refresh context and rights" })).toBeVisible();
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => v.id)).toEqual([]);
});

test("two listings share one issuer column and one research request", async ({ page }) => {
  const requests = await routes(page); await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(comparison(page).getByRole("status")).toContainText("Live · synthetic company research");
  const table = comparison(page).getByRole("region", { name: "Company financial comparison table" });
  await expect(table.getByRole("columnheader")).toHaveCount(2);
  await expect(table).toContainText("AAA / BBB"); await expect(table).toContainText("shared financial disclosures");
  await expect(table).toContainText("at least two issuers required");
  expect(requests).toHaveLength(1);
});

test("distinct issuers preserve unavailable and mismatched financial evidence at 390px", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 }); const requests = await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ACCC");
  await expect(comparison(page).getByRole("status")).toContainText("Live · synthetic company research");
  const table = comparison(page).getByRole("region", { name: "Company financial comparison table" });
  await expect(table.getByRole("columnheader")).toHaveCount(3);
  await expect(table).toContainText("Issuer iss_a"); await expect(table).toContainText("Issuer iss_b");
  await expect(table).toContainText("Not comparable");
  await expect(comparison(page).getByRole("region", { name: "Company event comparison table" })).toContainText("first available");
  expect(new Set(requests.map(url => url.pathname.split("/")[4])).size).toBe(2);
  expect(await overflow(page)).toBe(false);
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => v.id)).toEqual([]);
});

test("comparison refresh denies all company passages when either issuer returns 403", async ({ page }) => {
  let denied = false;
  await routes(page, { researchStatus: url => denied && url.pathname.includes("iss_b") ? 403 : 200 });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ACCC");
  await expect(comparison(page).getByRole("status")).toContainText("Live · synthetic company research");
  denied = true; await comparison(page).getByRole("button", { name: "Refresh company research" }).click();
  await expect(comparison(page).getByRole("status")).toContainText("all company research withheld");
  await expect(comparison(page).getByRole("table")).toHaveCount(0);
});

test("the technical tab links to the issuer relationship explorer with the pinned generation and no data request", async ({ page }) => {
  await routes(page); await stock(page); await ready(page);
  const relationshipCalls: string[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/relationships")) relationshipCalls.push(request.url()); });
  const link = panel(page, "Technical").getByRole("link", { name: "Explore macro and sector relationships" });
  await expect(link).toBeVisible();
  const href = new URL((await link.getAttribute("href")) ?? "", "http://x");
  expect(href.pathname).toBe("/relationships");
  expect(href.searchParams.get("entity_id")).toMatch(/^issuer:/);
  expect(href.searchParams.get("scan_run_id")).toBe(fx.leaderboard.scan_run_id);
  expect(href.searchParams.get("manifest_sha256")).toBe(fx.leaderboard.manifest_sha256);
  await expect(panel(page, "Technical")).toContainText("legacy_v1 is unchanged");
  expect(relationshipCalls).toEqual([]);                                                       // a link, never a prefetched context request
});
