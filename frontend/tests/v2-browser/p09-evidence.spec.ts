import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json;
let root = "";
test.beforeAll(async () => {
  root = await mkdtemp(join(tmpdir(), "tr-p09-browser-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_evidence_fixture.py", root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  fx = JSON.parse(await readFile(join(root, "p09.json"), "utf8"));
});
test.afterAll(async () => { if (root) await rm(root, { recursive: true, force: true }); });

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const NOT_FOUND = { detail: { schema_version: "P05_V1", code: "LISTING_NOT_FOUND" } };
const FIVE = ["NSE:AAA", "NSE:BBB", "NSE:CCC", "NSE:DDD", "NSE:EEE"];

interface Options { leaderboard?: Json; evidence?: (id: string, url: URL) => Json | null; compare?: (url: URL) => Json | null; status?: { evidence?: number; compare?: number; serving?: number }; hold?: Promise<void> }
async function routes(page: Page, options: Options = {}) {
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => options.status?.serving ? json(route, {}, options.status.serving) : json(route, options.leaderboard ?? fx.leaderboard));
  await page.route("**/api/v2/stocks/**", async route => {
    if (options.hold) await options.hold;
    const url = new URL(route.request().url());
    if (options.status?.evidence) return json(route, options.status.evidence === 403 ? { detail: { schema_version: "P05_V1", code: "RIGHTS_BLOCKED" } } : {}, options.status.evidence);
    const id = decodeURIComponent(url.pathname.split("/stocks/")[1].replace("/evidence", ""));
    const body = options.evidence ? options.evidence(id, url) : fx.evidence[id];
    return body ? json(route, body) : json(route, NOT_FOUND, 404);
  });
  await page.route("**/api/v2/compare**", async route => {
    if (options.hold) await options.hold;
    const url = new URL(route.request().url());
    if (options.status?.compare) return json(route, options.status.compare === 403 ? { detail: { schema_version: "P05_V1", code: "RIGHTS_BLOCKED" } } : {}, options.status.compare);
    const key = `${url.searchParams.get("listing_ids")}|${url.searchParams.get("sessions")}`;
    const table: Record<string, Json> = { "NSE:AAA,NSE:BBB|126": fx.compare2, [`${FIVE.join(",")}|126`]: fx.compare5, "NSE:AAA,NSE:CCC|63": fx.compare_mixed };
    const body = options.compare ? options.compare(url) : table[key];
    return body ? json(route, body) : json(route, NOT_FOUND, 404);
  });
}
async function axeSerious(page: Page) {
  const result = await new AxeBuilder({ page }).analyze();
  return result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }));
}
// The persistent sr-only live region mirrors visible messages; assertions about what a sighted user sees target the visible element only.
const seen = (page: Page, text: RegExp) => page.locator("main p:not(.sr-only)").filter({ hasText: text });
const noOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

for (const width of [390, 768, 1024, 1440]) {
  test(`stock evidence page is complete, honest and accessible at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 }); await page.emulateMedia({ reducedMotion: "reduce" });
    await routes(page);
    await page.goto("/stock/NSE%3AEEE");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("EEE");
    await expect(page.getByRole("status").first()).toContainText("Live API · synthetic fixture");
    await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
    const table = page.getByRole("table", { name: /Ten factors/ });
    await expect(table.getByRole("row")).toHaveCount(12);                                     // header + ten factors + total
    await expect(table.getByRole("rowheader", { name: "Volatility contraction pattern" })).toBeVisible();
    await expect(page.getByText(/default stand-in/i).first()).toBeVisible();                 // missing legacy factor is never a clean positive, and never called "neutral"
    await expect(page.getByText("50.0 (stand-in)")).toBeVisible();
    await expect(page.getByRole("table", { name: /Each metric with value/ })).toBeVisible();
    await expect(page.getByText(/no “safe” rating/i)).toBeVisible();
    await expect(page.getByText("Financial statements and ratios — not connected (NOT_CONNECTED), planned for P12")).toBeVisible();
    await expect(page.getByText(/From .* to .* · lowest plotted .* · highest plotted/)).toBeVisible();      // chart range is readable without the table
    await expect(page.getByText(/not a forecast, price target, stop-loss, position size or recommendation/)).toBeVisible();
    await page.getByText("View chart values as a table").click();
    await expect(page.getByRole("region", { name: /close, last \d+ sessions values/ })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText(fx.pin.scan_run_id);
    expect(await noOverflow(page)).toBe(true);
    expect(await axeSerious(page)).toEqual([]);
  });
}

test("a published composite that does not reproduce is disclosed, and a reproducing one is not alarmed", async ({ page }) => {
  await routes(page);
  await page.goto("/stock/NSE%3AAAA");
  const notices = page.getByRole("group", { name: "Data quality notices" });
  await expect(notices).toContainText("Score evidence mismatch");
  await expect(notices).toContainText("does not reproduce from its factor rows");
  await expect(notices).toContainText("Published composite 90.00");
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("EEE");
  await expect(page.getByText("Score evidence mismatch")).toHaveCount(0);
});

test("existing ticker URLs resolve by alias; ambiguity and unknown tickers never guess", async ({ page }) => {
  await routes(page);
  await page.goto("/stock/eee");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("EEE");
  await page.goto("/stock/NOPE");
  await expect(page.getByText(/No listing matches “NOPE”/)).toBeVisible();
  const ambiguous = clone(fx.leaderboard);
  ambiguous.data.items[1].ticker = ambiguous.data.items[0].ticker;
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { leaderboard: ambiguous });
  await page.goto(`/stock/${ambiguous.data.items[0].ticker}`);
  await expect(seen(page, /matches 2 listings/)).toBeVisible();
  await expect(page.getByRole("link", { name: new RegExp(ambiguous.data.items[1].listing_id) })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toHaveCount(0);            // nothing is chosen for the user
});

test("transitions show membership, rank with cohort size, and a basis-aware close without stitching", async ({ page }) => {
  await routes(page, { evidence: id => id === "NSE:AAA" ? fx.evidence_with_prior : fx.evidence[id] });
  await page.goto("/stock/NSE%3AAAA");
  const section = page.getByRole("region", { name: "What changed since the earlier generation?" });
  await expect(section).toContainText("1 listings added, 0 removed");
  await expect(section).toContainText("4 of 4 → 1 of 5");
  await expect(section).toContainText("Price movement, factor change and membership change are shown separately");
});

test("stale chart, mismatched headline price and impossible-jump states are explicit, not silent", async ({ page }) => {
  const stale = clone(fx.evidence["NSE:EEE"]);
  stale.data.price_series.state = "STALE"; stale.data.price_series.reason = "CHART_ENDS_BEFORE_AS_OF_SESSION";
  stale.data.price_series.last_bar_date = "2025-02-19"; stale.data.price_series.last_price_matches_chart_close = false;
  for (const metric of stale.data.risk.metrics) { metric.status = "UNAVAILABLE"; metric.value = null; metric.reason = "CHART_ENDS_BEFORE_AS_OF_SESSION"; metric.detail = {}; }
  await routes(page, { evidence: () => stale });
  await page.goto("/stock/NSE%3AEEE");
  const notices = page.getByRole("group", { name: "Data quality notices" });
  await expect(notices).toContainText("Stale chart: the last bar is 2025-02-19");
  await expect(notices).toContainText("does not equal the chart");
  await expect(page.getByText("N/A").first()).toBeVisible();
  await expect(page.getByText(/chart ends before the generation session/).first()).toBeVisible();
});

test("evidence from another generation or contradicting the leaderboard is rejected, never stitched", async ({ page }) => {
  const other = clone(fx.evidence["NSE:EEE"]); other.scan_run_id = "another-generation";
  await routes(page, { evidence: () => other });
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("status").first()).toContainText("Evidence unavailable");
  await expect(seen(page, /Evidence generation mismatch/)).toBeVisible();
  await expect(ribbon(page)).toContainText("Evidence: Unavailable");                          // the ribbon agrees: no live evidence under a live generation
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toHaveCount(0);
  await expect(page.getByText("Stock summary only")).toBeVisible();                     // the pinned headline row remains, clearly labelled
  const contradicted = clone(fx.evidence["NSE:EEE"]); contradicted.data.legacy_score.published_composite = 3;
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { evidence: () => contradicted });
  await page.goto("/stock/NSE%3AEEE");
  await expect(seen(page, /Evidence contradicts the leaderboard score/)).toBeVisible();
});

test("offline recovery uses only verified cached evidence and says so; rights denial removes it", async ({ page }) => {
  let evidenceStatus = 0;
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/stocks/**", route => evidenceStatus === 403 ? json(route, { detail: { schema_version: "P05_V1", code: "RIGHTS_BLOCKED" } }, 403) : evidenceStatus ? json(route, {}, evidenceStatus) : json(route, fx.evidence["NSE:EEE"]));
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  evidenceStatus = 500;
  await page.getByRole("button", { name: "Retry live evidence" }).click();
  await expect(page.getByRole("status").first()).toContainText("Offline · verified cached evidence (not current)");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  evidenceStatus = 403;
  await page.getByRole("button", { name: "Retry live evidence" }).click();
  await expect(page.getByRole("status").first()).toContainText("Data rights blocked");
  await expect(page.getByRole("table")).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("trendradar.serving.P09_V1.evidence.v1"))).toBeNull();
});

test("a rights denial recorded in another tab stops this tab immediately", async ({ page }) => {
  await routes(page);
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new StorageEvent("storage", { key: "trendradar.serving.P05_V1.rights-revoked.v1", newValue: "{}" })));
  await expect(page.getByRole("status").first()).toContainText("Data rights blocked");
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("a late evidence response cannot appear after a retry replaced the generation view", async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await routes(page, { hold });
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByText("Checking generation…")).toBeVisible();                 // nothing is shown for a half-loaded generation
  release();
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
});

for (const width of [390, 768, 1024, 1440]) {
  test(`two-listing comparison is aligned, labelled and accessible at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 }); await page.emulateMedia({ reducedMotion: "reduce" });
    await routes(page);
    await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
    await expect(page.getByText(/Aligned period .* 126 common sessions of 126 requested/)).toBeVisible();
    const table = page.getByRole("region", { name: "Comparison table, scroll for all listings" }).getByRole("table");
    await expect(table.getByRole("columnheader", { name: /AAA/ })).toBeVisible();
    await expect(table.getByRole("columnheader", { name: /BBB/ })).toBeVisible();
    await expect(table.getByText(/Not comparable across listings: absolute price levels not comparable/)).toBeVisible();
    await expect(page.getByText(/ranked as better/)).toBeVisible();
    await expect(page.locator(".bg-bull\\/5")).toHaveCount(0);                                 // no winner highlighting
    await page.getByText("View chart values as a table").click();
    await expect(page.getByRole("region", { name: /Indexed close, first common session = 100 values/ })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText(fx.pin.scan_run_id);
    expect(await noOverflow(page)).toBe(true);
    expect(await axeSerious(page)).toEqual([]);
  });
}

test("five listings can be built by keyboard alone, limits are explained, and the window is selectable", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 });
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  const input = page.getByRole("combobox", { name: "Add a listing" });
  for (const ticker of ["CCC", "DDD", "EEE"]) { await input.fill(ticker); await input.press("Enter"); }
  await expect(page.getByRole("list", { name: "Selected listings" }).getByRole("listitem")).toHaveCount(5);
  await expect(page.getByRole("region", { name: "Comparison table, scroll for all listings" }).getByRole("columnheader")).toHaveCount(7);   // metric + unit + 5 listings
  await input.fill("FFF"); await input.press("Enter");
  await expect(page.getByText("“FFF” is not in this generation.")).toBeVisible();
  await expect(page.getByText(/belong to different pinned sectors/)).toBeVisible();
  expect(await noOverflow(page)).toBe(true);
  expect(await axeSerious(page)).toEqual([]);
  await page.getByRole("button", { name: "Remove EEE" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("list", { name: "Selected listings" }).getByRole("listitem")).toHaveCount(4);
  await page.getByRole("combobox", { name: "Window" }).selectOption("63");
  await expect(page).toHaveURL(/sessions=63/);
});

test("a sixth listing is refused with an explanation a keyboard user can hear", async ({ page }) => {
  const six = clone(fx.leaderboard);
  six.data.items.push({ ...six.data.items[0], listing_id: "NSE:FFF", ticker: "FFF" });
  six.data.total_count = 6; six.quality = { expected_count: 6, accounted_count: 6, eligible_count: 6 };
  await routes(page, { leaderboard: six });
  await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);
  await expect(page.getByRole("list", { name: "Selected listings" }).getByRole("listitem")).toHaveCount(5);
  const input = page.getByRole("combobox", { name: "Add a listing" });
  await input.fill("FFF"); await input.press("Enter");
  await expect(page.getByText("At most 5 listings can be compared. Remove one to add FFF.")).toBeVisible();
  await expect(page.getByRole("list", { name: "Selected listings" }).getByRole("listitem")).toHaveCount(5);
});

test("fewer than two listings never shows a comparison and a stale selection cannot overwrite a newer one", async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await routes(page, { hold });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText("Loading comparison…")).toBeVisible();
  await page.getByRole("button", { name: "Remove BBB" }).click();
  await expect(page.getByText(/Select at least 2 listings/)).toBeVisible();
  release();
  await page.waitForTimeout(300);
  await expect(page.getByRole("table")).toHaveCount(0);                                         // the late two-listing response was discarded
  await expect(page.getByText(/Select at least 2 listings/)).toBeVisible();
});

test("comparison API errors, rights denial and unusable windows are distinct and never estimated", async ({ page }) => {
  await routes(page, { status: { compare: 500 } });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Comparison evidence is unavailable/)).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { status: { compare: 403 } });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText("Data rights blocked", { exact: true })).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
  await page.evaluate(() => localStorage.clear());                 // authorized recovery of the recorded denial, as in the P05 suite
  const unavailable = clone(fx.compare2);
  unavailable.data.aligned_period = { ...unavailable.data.aligned_period, state: "UNAVAILABLE", reason: "CHART_ENDS_BEFORE_AS_OF_SESSION", sessions: 0, start: null, end: null };
  unavailable.data.series = { index_base: 100, dates: [], values: {}, benchmark_id: null, benchmark_values: null };
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { compare: () => unavailable });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText("No aligned period: the chart ends before the generation session, so it is stale and not used as current").first()).toBeVisible();
  await expect(page.locator("figure")).toHaveCount(0);                                          // no chart without an aligned period
});

test("the leaderboard links into the evidence page and compare without a second data stack", async ({ page }) => {
  await routes(page);
  await page.route("**/api/v2/serving/stocks/**", route => json(route, { ...fx.leaderboard, data: fx.leaderboard.data.items[0] }));
  await page.goto("/");
  await page.getByRole("button", { name: "AAA", exact: true }).click();
  await expect(page.getByRole("link", { name: "Open full evidence" })).toHaveAttribute("href", "/stock/NSE%3AAAA");
  await expect(page.getByRole("region", { name: "Generation serving" }).getByRole("link", { name: "Compare", exact: true })).toHaveAttribute("href", "/compare?ids=NSE%3AAAA");
});

test("private snapshot offline: the stock page shows the pinned summary and states that evidence is not in the snapshot", async ({ page }) => {
  test.skip(!process.env.TR_P05_BROWSER_SNAPSHOT_ROOT, "Run with a disposable backend-built TR_P05_BROWSER_SNAPSHOT_ROOT");
  await page.route("**/api/v2/**", route => route.abort());
  await page.goto("/stock/NSE%3A0001");
  await expect(page.getByText("Stock summary only")).toBeVisible();
  await expect(page.getByText(/never estimated from the summary/)).toBeVisible();
  await expect(page.getByRole("status").first()).toContainText("Evidence unavailable");
});

// ---- review regressions: focus, reflow, live regions, races, contrast, malformed input -------------------
test("keyboard focus is never dropped to the page body after Retry or Remove", async ({ page }) => {
  await routes(page);
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  const retry = page.getByRole("button", { name: "Retry live evidence" });
  await retry.focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();     // the view stayed mounted
  await expect(retry).toBeFocused();
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByRole("list", { name: "Selected listings" }).getByRole("listitem")).toHaveCount(2);
  await page.getByRole("button", { name: "Remove BBB" }).focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("combobox", { name: "Add a listing" })).toBeFocused();
});

test("at 390px the five-listing table keeps its metric labels in view while scrolling sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 });
  await routes(page);
  await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);
  const region = page.getByRole("region", { name: "Comparison table, scroll for all listings" });
  await expect(region.getByRole("columnheader")).toHaveCount(7);
  await region.evaluate(node => { node.scrollLeft = node.scrollWidth; });
  const box = await region.boundingBox(), label = await region.getByRole("rowheader", { name: /Composite score/ }).boundingBox();
  expect(label!.x).toBeGreaterThanOrEqual(box!.x - 1);
  expect(label!.x + label!.width).toBeLessThanOrEqual(box!.x + box!.width + 1);
  const header = await region.getByRole("columnheader", { name: "Metric" }).boundingBox();
  expect(header!.x).toBeGreaterThanOrEqual(box!.x - 1);
  expect(header!.x + header!.width).toBeLessThanOrEqual(box!.x + box!.width + 1);
  await expect(page.getByText(/metric names stay in view/)).toBeVisible();
});

test("an unavailable value explains itself inside its own cell", async ({ page }) => {
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  const row = page.getByRole("row", { name: /Composite score \(legacy_v1\)/ });
  await expect(row).toContainText("N/A");
  await expect(row).toContainText("does not reproduce from its factor rows");                 // the AAA cell: published composite not reproduced
});

test("few live regions are mounted on load, on both pages", async ({ page }) => {
  await routes(page);
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  expect(await page.locator("main [role=status], main [role=alert], main [aria-live]").count()).toBeLessThanOrEqual(2);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  expect(await page.locator("main [role=status], main [role=alert], main [aria-live]").count()).toBeLessThanOrEqual(2);
});

test("a repeated identical message is cleared and announced again", async ({ page }) => {
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  const input = page.getByRole("combobox", { name: "Add a listing" });
  const status = page.locator("main p[role=status]");
  await input.fill("ZZZ"); await input.press("Enter");
  await expect(status).toHaveText("“ZZZ” is not in this generation.");
  await status.evaluate(node => { const seen: string[] = []; new MutationObserver(() => seen.push(node.textContent ?? "")).observe(node, { childList: true, characterData: true, subtree: true }); (window as unknown as { __seen: string[] }).__seen = seen; });
  await input.press("Enter");
  await expect.poll(() => page.evaluate(() => (window as unknown as { __seen: string[] }).__seen.includes("") )).toBe(true);
  await expect(status).toHaveText("“ZZZ” is not in this generation.");
});

test("malformed evidence JSON and a malformed leaderboard both leave a working Retry", async ({ page }) => {
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/stocks/**", route => route.fulfill({ status: 200, contentType: "application/json", body: "{not json" }));
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByText("Evidence unavailable", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry live evidence" })).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.evaluate(() => localStorage.clear());          // otherwise the verified cached generation (correctly) takes over
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => route.fulfill({ status: 200, contentType: "application/json", body: "{not json" }));
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByText("Data unavailable", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry live source" })).toBeVisible();
});

test("out-of-order comparison responses never replace the newest selection", async ({ page }) => {
  let release126!: () => void;
  const hold126 = new Promise<void>(resolve => { release126 = resolve; });
  const sixtyThree = clone(fx.compare2); sixtyThree.data.aligned_period.sessions_requested = 63;
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/compare**", async route => {
    const sessions = new URL(route.request().url()).searchParams.get("sessions");
    if (sessions === "126") { await hold126; return json(route, fx.compare2); }
    return json(route, sixtyThree);
  });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await page.getByRole("combobox", { name: "Window" }).selectOption("63");
  await expect(page.getByText(/of 63 requested/)).toBeVisible();
  release126();
  await page.waitForTimeout(300);
  await expect(page.getByText(/of 63 requested/)).toBeVisible();
  await expect(page.getByText(/of 126 requested/)).toHaveCount(0);
});

test("form controls meet the 3:1 non-text contrast requirement", async ({ page }) => {
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByRole("combobox", { name: "Window" })).toBeVisible();
  const ratios = await page.evaluate(() => {
    const channel = (value: number) => { const v = value / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    const luminance = (css: string) => { const [r, g, b] = css.match(/\d+(\.\d+)?/g)!.map(Number); return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b); };
    const background = (node: Element | null): string => { for (let n = node; n; n = n.parentElement) { const c = getComputedStyle(n).backgroundColor; if (c && !c.startsWith("rgba(0, 0, 0, 0")) return c; } return "rgb(8, 10, 15)"; };
    return Array.from(document.querySelectorAll("main input, main select, main button[type=submit]")).map(node => {
      const a = luminance(getComputedStyle(node).borderTopColor), b = luminance(background(node.parentElement));
      return { control: node.tagName, ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) };
    });
  });
  expect(ratios.length).toBeGreaterThanOrEqual(3);
  for (const item of ratios) expect(item.ratio, item.control).toBeGreaterThanOrEqual(3);
});

test("malformed and look-alike URLs neither crash the page nor guess a listing", async ({ page }) => {
  await routes(page);
  await page.goto("/stock/100%25");
  await expect(page.getByText(/No listing matches “100%”/)).toBeVisible();
  await page.goto("/stock/%EF%BC%A5EE");                                                        // fullwidth E: not an ASCII ticker
  await expect(seen(page, /No listing matches/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toHaveCount(0);
});

// ---- second UX pass ------------------------------------------------------------------------------------
test("no ancestor of a live status region is aria-busy while it announces", async ({ page }) => {
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  const input = page.getByRole("combobox", { name: "Add a listing" });
  await input.fill("AAA"); await input.press("Enter");
  const status = page.locator("main p[role=status]");
  await expect(status).toContainText("AAA is already selected.");
  expect(await status.evaluate(node => { for (let n: Element | null = node; n; n = n.parentElement) if (n.getAttribute("aria-busy") === "true") return true; return false; })).toBe(false);
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  expect(await page.evaluate(() => Array.from(document.querySelectorAll("[aria-busy=true]")).length)).toBe(0);
});

test("an empty Add and a rights revocation are both announced", async ({ page }) => {
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  const status = page.locator("main p[role=status]");
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  await page.getByRole("combobox", { name: "Add a listing" }).press("Enter");
  await expect(status).toHaveText("Enter a ticker or listing ID.");
  await page.evaluate(() => window.dispatchEvent(new StorageEvent("storage", { key: "trendradar.serving.P05_V1.rights-revoked.v1", newValue: "{}" })));
  await expect(status).toContainText("Data rights blocked");
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("the sticky metric column cannot take over a 390px screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 });
  await routes(page);
  await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);
  const region = page.getByRole("region", { name: "Comparison table, scroll for all listings" });
  await expect(region.getByRole("columnheader")).toHaveCount(7);
  const widest = await region.getByRole("rowheader").evaluateAll(nodes => Math.max(...nodes.map(node => node.getBoundingClientRect().width)));
  const regionWidth = (await region.boundingBox())!.width;
  expect(widest).toBeLessThanOrEqual(regionWidth * 0.45);
});

test("moving between aliases by clicking an in-app link never shows a mixed or error state, and the ribbon follows", async ({ page }) => {
  // Two listings share the ticker DUP, so /stock/DUP is an ambiguity list whose links change the alias client-side.
  const dup = clone(fx.leaderboard);
  for (const item of dup.data.items) if (item.listing_id === "NSE:AAA" || item.listing_id === "NSE:BBB") item.ticker = "DUP";
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, dup));
  await page.route("**/api/v2/stocks/**", async route => {
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split("/stocks/")[1].replace("/evidence", ""));
    if (id === "NSE:BBB") await hold;
    const body = clone(fx.evidence[id]);
    if (id === "NSE:AAA" || id === "NSE:BBB") body.data.identity.ticker = "DUP";
    return json(route, body);
  });
  await page.goto("/stock/DUP");
  await expect(seen(page, /matches 2 listings/)).toBeVisible();
  await expect(ribbon(page)).toContainText("Evidence: Not requested — listing not resolved");
  await page.getByRole("link", { name: /DUP · NSE:BBB/ }).click();
  await page.waitForTimeout(400);
  await expect(page.getByText(/No listing matches/)).toHaveCount(0);                          // no blank "not found" flash while loading
  await expect(page.getByText("Synthetic NSE:BBB")).toHaveCount(0);                           // nor the second stock's evidence before it exists
  await expect(ribbon(page)).not.toContainText("Evidence: Live");                              // the ribbon never claims live evidence that is not on screen
  release();
  await expect(page.getByText("Synthetic NSE:BBB").first()).toBeVisible();
  await expect(ribbon(page)).toContainText("Evidence: Live · synthetic fixture");
});

// ---- P09 acceptance gate: the page-level provenance ribbon must never imply live evidence it does not have ----
const ribbon = (page: Page) => page.getByRole("complementary", { name: "Data provenance" });

test("ribbon, banner and notices agree for live evidence, evidence failure, cached, stale, mismatch and rights-blocked states", async ({ page }) => {
  // 1. live evidence
  await routes(page);
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  await expect(ribbon(page)).toContainText("Generation source: LIVE");
  await expect(ribbon(page)).toContainText("Evidence: Live · synthetic fixture");
  await expect(page.getByText("Live API · synthetic fixture", { exact: true })).toBeVisible();

  // 2. leaderboard succeeds but the evidence request fails: the ribbon must not say the evidence is live
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { status: { evidence: 500 } });
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByText("Evidence unavailable", { exact: true })).toBeVisible();
  await expect(ribbon(page)).toContainText("Generation source: LIVE");
  await expect(ribbon(page)).toContainText("Evidence: Unavailable");
  await expect(ribbon(page)).not.toContainText("Evidence: Live");
  await expect(page.getByText("Stock summary only")).toBeVisible();

  // 3. offline: verified cached evidence is labelled as not current in both places
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  let failing = false;
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/stocks/**", route => failing ? json(route, {}, 500) : json(route, fx.evidence["NSE:EEE"]));
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  failing = true;
  await page.getByRole("button", { name: "Retry live evidence" }).click();
  await expect(page.getByText("Offline · verified cached evidence (not current)", { exact: true })).toBeVisible();
  await expect(ribbon(page)).toContainText("Evidence: Offline cached copy — not current");
  await expect(ribbon(page)).not.toContainText("Evidence: Live");

  // 4. live evidence with a stale chart and a mismatched composite is flagged in the ribbon too
  const stale = clone(fx.evidence["NSE:AAA"]);
  stale.data.price_series.state = "STALE"; stale.data.price_series.reason = "CHART_ENDS_BEFORE_AS_OF_SESSION"; stale.data.price_series.last_bar_date = "2025-02-19";
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { evidence: () => stale });
  await page.goto("/stock/NSE%3AAAA");
  await expect(page.getByRole("group", { name: "Data quality notices" })).toContainText("Stale chart");
  await expect(ribbon(page)).toContainText("2 data-quality notices");
  await expect(ribbon(page)).toContainText("chart stale");
  await expect(ribbon(page)).toContainText("score evidence mismatch");                          // AAA's overridden composite does not reproduce

  // 5. rights-blocked evidence: ribbon, banner and page agree and nothing is left on screen
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { status: { evidence: 403 } });
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByText("Data rights blocked", { exact: true })).toBeVisible();
  await expect(ribbon(page)).toContainText("Generation source: RIGHTS_BLOCKED");
  await expect(ribbon(page)).toContainText("Evidence: Blocked — data rights");
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("the comparison ribbon distinguishes not requested, live, unavailable, cached and blocked", async ({ page }) => {
  await routes(page);
  await page.goto("/compare");
  await expect(ribbon(page)).toContainText("Generation source: LIVE");
  await expect(ribbon(page)).toContainText("Comparison: Not requested — select at least 2 listings");
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  await expect(ribbon(page)).toContainText("Comparison: Live · synthetic fixture");
  // unavailable (server error, no cache)
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { status: { compare: 500 } });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Comparison evidence is unavailable/)).toBeVisible();
  await expect(ribbon(page)).toContainText("Comparison: Unavailable");
  await expect(ribbon(page)).not.toContainText("Comparison: Live");
  // cached after a failure
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  let failing = false;
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/compare**", route => failing ? json(route, {}, 500) : json(route, fx.compare2));
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  failing = true;
  await page.getByRole("combobox", { name: "Window" }).selectOption("63");
  await page.getByRole("combobox", { name: "Window" }).selectOption("126");
  await expect(page.getByText(/Offline · verified cached comparison/)).toBeVisible();
  await expect(ribbon(page)).toContainText("Comparison: Offline cached copy — not current");
  // blocked
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { status: { compare: 403 } });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText("Data rights blocked", { exact: true })).toBeVisible();
  await expect(ribbon(page)).toContainText("Comparison: Blocked — data rights");
});

// ---- P09 acceptance gate: 200% zoom and 400% reflow equivalents -------------------------------------------
for (const [label, width] of [["200% zoom (640 CSS px)", 640], ["400% reflow (320 CSS px)", 320]] as const) {
  test(`stock evidence and the five-listing comparison reflow without page-level horizontal scrolling at ${label}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 560 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await routes(page);
    await page.goto("/stock/NSE%3AEEE");
    await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
    expect(await noOverflow(page)).toBe(true);
    await expect(page.getByRole("button", { name: "Retry live evidence" })).toBeVisible();
    expect(await axeSerious(page)).toEqual([]);
    // wide tables remain reachable by keyboard inside named scroll regions instead of overflowing the page
    const factors = page.getByRole("region", { name: "Factor decomposition, scroll for columns" });
    await factors.focus(); await expect(factors).toBeFocused();
    await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);
    const region = page.getByRole("region", { name: "Comparison table, scroll for all listings" });
    await expect(region.getByRole("columnheader")).toHaveCount(7);
    expect(await noOverflow(page)).toBe(true);
    await region.evaluate(node => { node.scrollLeft = node.scrollWidth; });
    const box = await region.boundingBox(), label2 = await region.getByRole("rowheader", { name: /Composite score/ }).boundingBox();
    expect(label2!.x).toBeGreaterThanOrEqual(box!.x - 1);
    expect(label2!.width).toBeLessThanOrEqual(box!.width * 0.5);
    await page.getByText("View chart values as a table").click();
    await expect(page.getByRole("region", { name: /Indexed close, first common session = 100 values/ })).toBeVisible();
    expect(await noOverflow(page)).toBe(true);
    expect(await axeSerious(page)).toEqual([]);
  });
}

test("CSS zoom of 200% on a desktop viewport keeps the essential comparison actions visible and operable", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  await page.evaluate(() => { document.body.style.zoom = "2"; });
  await expect(page.getByRole("combobox", { name: "Add a listing" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Window" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove BBB" })).toBeVisible();
  await page.getByRole("button", { name: "Remove BBB" }).focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("combobox", { name: "Add a listing" })).toBeFocused();
  expect(await axeSerious(page)).toEqual([]);
});

test("a baseline with a different method version is displayed as not compared (backend-generated)", async ({ page }) => {
  await routes(page, { evidence: id => id === "NSE:AAA" ? fx.evidence_method_changed : fx.evidence[id] });
  await page.goto("/stock/NSE%3AAAA");
  const section = page.getByRole("region", { name: "What changed since the earlier generation?" });
  await expect(section).toContainText("method synthetic_method_v2");
  await expect(section.getByText("Composite rank:").locator("..")).toContainText("N/A (the method version differs, so scores are not compared)");
  await expect(section.getByText("Composite score:").locator("..")).toContainText("N/A (the method version differs, so scores are not compared)");
  await expect(section.getByText("Composite rank:").locator("..")).not.toContainText("→");        // no rank or score movement is drawn across methods
  await expect(section.getByText("Composite score:").locator("..")).not.toContainText("→");
  await expect(section.getByText("Membership:").locator("..")).toContainText("4 → 5");           // membership change is method-independent and still reported
  // an empty change list must not read as "no change" when nothing was compared
  await expect(section).toContainText("Factor changes are not compared: the method version differs");
  await expect(section).toContainText("Setup rule changes are not compared: the method version differs");
  await expect(section).not.toContainText("No legacy factor sub-score changed");
  await expect(section).not.toContainText("No declared setup rule changed state");
  await expect(page.getByRole("group", { name: "Data quality notices" })).toContainText("different method version");
  await expect(ribbon(page)).toContainText("method version changed");
});

test("a listing absent from the earlier generation is not reported as 'no change'", async ({ page }) => {
  await routes(page, { evidence: id => id === "NSE:EEE" ? fx.evidence_not_in_baseline : fx.evidence[id] });
  await page.goto("/stock/NSE%3AEEE");
  const section = page.getByRole("region", { name: "What changed since the earlier generation?" });
  await expect(section).toContainText("Factor changes are not compared: the listing was not in the earlier generation");
  await expect(section).not.toContainText("No legacy factor sub-score changed");
  await expect(section).toContainText("Composite rank: N/A");
});

test("a genuinely compared, unchanged factor set still says so", async ({ page }) => {
  const calm = clone(fx.evidence_with_prior);
  calm.data.transitions.factor_changes = []; calm.data.transitions.rule_transitions = [];
  await routes(page, { evidence: id => id === "NSE:AAA" ? calm : fx.evidence[id] });
  await page.goto("/stock/NSE%3AAAA");
  await expect(page.getByText("No legacy factor sub-score changed.")).toBeVisible();
  await expect(page.getByText("No declared setup rule changed state.")).toBeVisible();
});

// ---- ribbon summarises exactly the notices the body renders ---------------------------------------------
test("every kind of data-quality notice on the stock page is also summarised in the ribbon", async ({ page }) => {
  const cases: Array<[string, (v: Json) => void, string]> = [
    ["artifact message", v => { v.data.evidence_state.messages = ["A note from the evidence artifact."]; }, "evidence artifact note"],
    ["last price disagrees", v => { v.data.price_series.last_price_matches_chart_close = false; }, "last price disagrees with chart"],
    ["contributions do not add up", v => { v.data.factors[0].legacy.contribution += 1; }, "contributions do not add up"],
    ["price basis undeclared", v => { v.data.price_series.price_basis = null; }, "price basis undeclared"],
    ["score mismatch", v => { v.data.legacy_score.status = "MISMATCH"; v.data.legacy_score.reason = "PUBLISHED_COMPOSITE_NOT_REPRODUCED"; }, "score evidence mismatch"],
  ];
  for (const [name, mutate, short] of cases) {
    const body = clone(fx.evidence["NSE:EEE"]); mutate(body);
    await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear()).catch(() => undefined);
    await routes(page, { evidence: () => body });
    await page.goto("/stock/NSE%3AEEE");
    await expect(page.getByRole("heading", { name: "Score decomposition" }), name).toBeVisible();
    const notices = page.getByRole("group", { name: "Data quality notices" });
    expect(await notices.locator("p").count(), name).toBeGreaterThanOrEqual(1);
    await expect(ribbon(page), name).toContainText("data-quality notice");
    await expect(ribbon(page), name).toContainText(short);
    // the ribbon's count equals the number of notices the body shows
    const count = await notices.locator("p").count();
    await expect(ribbon(page), name).toContainText(`${count} data-quality notice${count > 1 ? "s" : ""}`);
  }
  // and a clean response carries no notice anywhere
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page);
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  await expect(page.getByRole("group", { name: "Data quality notices" }).locator("p")).toHaveCount(0);
  await expect(ribbon(page)).not.toContainText("data-quality notice");
});

test("comparison notices (missing listing, mixed sectors, no aligned period, coded notes) appear in the ribbon too", async ({ page }) => {
  await routes(page);
  await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);                         // five listings across two sectors
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  await expect(ribbon(page)).toContainText("Comparison: Live · synthetic fixture · 1 data-quality notice: mixed sectors");
  await expect(page.getByRole("group", { name: "Data quality notices" }).locator("p")).toHaveCount(1);
  const missing = clone(fx.compare2);
  const gone = missing.data.listings.pop();
  missing.data.missing.push({ listing_id: gone.listing_id, reason: "NOT_IN_PINNED_GENERATION" });
  delete missing.data.series.values[gone.listing_id];
  for (const row of missing.data.rows) delete row.values[gone.listing_id];
  missing.data.sector_mix = "UNVERIFIED";
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { compare: () => missing });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByRole("group", { name: "Data quality notices" })).toContainText("Not compared");
  await expect(ribbon(page)).toContainText("1 listing not compared");
  await expect(ribbon(page)).toContainText("sector membership unverified");
  const none = clone(fx.compare2);
  none.data.aligned_period = { ...none.data.aligned_period, state: "UNAVAILABLE", reason: "CHART_ENDS_BEFORE_AS_OF_SESSION", sessions: 0, start: null, end: null };
  none.data.series = { index_base: 100, dates: [], values: {}, benchmark_id: null, benchmark_values: null };
  none.data.notes.push("STALE_CHART_BEFORE_ASOF: the latest common session is 2025-02-19, not the generation session 2025-02-24.");
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { compare: () => none });
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(ribbon(page)).toContainText("no aligned period");
  await expect(ribbon(page)).toContainText("stale chart before asof");
  await expect(page.getByRole("group", { name: "Data quality notices" }).locator("p")).toHaveCount(2);
});

test("a retry in flight and a revocation recorded elsewhere are reflected in the ribbon", async ({ page }) => {
  let release!: () => void;
  let hold: Promise<void> | null = null;
  await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/stocks/**", async route => {
    if (hold) await hold;
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split("/stocks/")[1].replace("/evidence", ""));
    return json(route, fx.evidence[id]);
  });
  await page.goto("/stock/NSE%3AEEE");
  await expect(ribbon(page)).toContainText("Evidence: Live · synthetic fixture");
  hold = new Promise<void>(resolve => { release = resolve; });
  await page.getByRole("button", { name: "Retry live evidence" }).click();
  await expect(ribbon(page)).toContainText("refreshing…");                                       // the in-flight state is visible, not stale reassurance
  release(); hold = null;
  await expect(ribbon(page)).not.toContainText("refreshing…");
  await page.evaluate(() => window.dispatchEvent(new StorageEvent("storage", { key: "trendradar.serving.P05_V1.rights-revoked.v1", newValue: "{}" })));
  await expect(ribbon(page)).toContainText("Evidence: Blocked — data rights");
  await expect(ribbon(page)).toContainText("Generation source: RIGHTS_BLOCKED");
});

// ---- WCAG 1.4.4 / 1.4.10 / 1.4.12 ------------------------------------------------------------------------
async function clippedOrOffscreen(page: Page) {
  return page.evaluate(() => {
    const scrollers = (node: Element | null) => { for (let n = node; n && n !== document.body; n = n.parentElement) { const o = getComputedStyle(n).overflowX; if (o === "auto" || o === "scroll") return true; } return false; };
    const selector = "main h1, main h2, main h3, main p, main button, main label, main a, main li, main summary, main input, main select, aside[aria-label='Data provenance'] span, nav[aria-label='Primary'] a, nav[aria-label='Primary'] button";
    const nodes = Array.from(document.querySelectorAll(selector)).filter(node => {
      const style = getComputedStyle(node);
      if (node.closest(".sr-only") || style.visibility === "hidden" || style.display === "none") return false;
      const panel = node.closest("details");
      if (panel && !panel.open && !node.closest("summary")) return false;                 // collapsed content is laid out but not rendered
      const box = node.getBoundingClientRect();
      return box.width > 0 && box.height > 0 && !scrollers(node);
    });
    const bad: string[] = [];
    const name = (node: Element) => `${node.tagName}:${(node.textContent ?? "").trim().slice(0, 40)}`;
    for (const node of nodes) {
      const box = node.getBoundingClientRect(), style = getComputedStyle(node);
      if (box.right > window.innerWidth + 1 || box.left < -1) bad.push(`${name(node)} offscreen`);
      if ((style.overflowX === "hidden" || style.overflow === "hidden") && node.scrollWidth > node.clientWidth + 1) bad.push(`${name(node)} clipped`);
      if ((style.overflowY === "hidden" || style.overflow === "hidden") && node.scrollHeight > node.clientHeight + 1 && style.display !== "inline") bad.push(`${name(node)} clipped-vertically`);
    }
    // Text-spacing overrides must not make blocks of text overlap each other.
    const blocks = nodes.filter(node => !node.matches("a, span, label, summary") || node.matches("li a"));
    for (let a = 0; a < blocks.length; a++) for (let b = a + 1; b < blocks.length; b++) {
      const x = blocks[a], y = blocks[b];
      if (x.contains(y) || y.contains(x)) continue;
      const p = x.getBoundingClientRect(), q = y.getBoundingClientRect();
      const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
      if (w > 2 && h > 2) bad.push(`${name(x)} [${Math.round(p.left)},${Math.round(p.top)},${Math.round(p.width)}x${Math.round(p.height)}] overlaps ${name(y)} [${Math.round(q.left)},${Math.round(q.top)},${Math.round(q.width)}x${Math.round(q.height)}]`);
    }
    return bad;
  });
}

test("1.4.10 reflow at 320 x 256 CSS px keeps every control and heading visible, with no clipped or off-screen text", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 256 });
  await routes(page);
  await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  for (const control of [page.getByRole("combobox", { name: "Add a listing" }), page.getByRole("combobox", { name: "Window" }), page.getByRole("button", { name: "Add", exact: true }), page.getByRole("button", { name: "Remove EEE" })]) {
    await control.scrollIntoViewIfNeeded();
    const box = (await control.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0); expect(box.x + box.width).toBeLessThanOrEqual(321);
  }
  for (const summary of await page.locator("main details > summary").all()) await summary.click();       // the chart table too
  expect(await clippedOrOffscreen(page)).toEqual([]);
  expect(await noOverflow(page)).toBe(true);
  await expect(ribbon(page)).toBeVisible();
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  for (const summary of await page.locator("main details > summary").all()) await summary.click();       // open the collapsed panels too
  expect(await clippedOrOffscreen(page)).toEqual([]);
  expect(await noOverflow(page)).toBe(true);
});

test("1.4.4 text-only resize to 200% and 1.4.12 text-spacing overrides lose no content or function", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 800 });
  await routes(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByText(/Aligned period/)).toBeVisible();
  await page.addStyleTag({ content: "html{font-size:200% !important} *{line-height:1.5 !important;letter-spacing:.12em !important;word-spacing:.16em !important} p{margin-bottom:2em !important}" });
  await expect(page.getByRole("combobox", { name: "Add a listing" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove BBB" })).toBeVisible();
  expect(await clippedOrOffscreen(page)).toEqual([]);
  expect(await noOverflow(page)).toBe(true);
  await page.goto("/stock/NSE%3AEEE");
  await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  await page.addStyleTag({ content: "html{font-size:200% !important} *{line-height:1.5 !important;letter-spacing:.12em !important;word-spacing:.16em !important} p{margin-bottom:2em !important}" });
  await expect(page.getByRole("button", { name: "Retry live evidence" })).toBeVisible();
  for (const summary of await page.locator("main details > summary").all()) await summary.click();
  expect(await clippedOrOffscreen(page)).toEqual([]);
  expect(await noOverflow(page)).toBe(true);
  expect(await axeSerious(page)).toEqual([]);
});

test("the clipping detector itself reports clipped and off-screen content (guard against a vacuous reflow test)", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 256 });
  await page.setContent(`<main>
    <p id="a" style="position:absolute;left:-500px;top:10px">off-screen text</p>
    <p id="b" style="position:absolute;left:300px;top:40px;width:200px">runs past the right edge</p>
    <p id="c" style="overflow:hidden;white-space:nowrap;width:30px">this long sentence is clipped by its own box</p>
    <p id="d" style="overflow-x:auto;width:30px;white-space:nowrap">this one scrolls and is fine</p>
    <p id="e">ordinary visible text</p>
    <details style="position:absolute;left:10px;top:150px;width:120px"><summary>closed panel</summary><p id="h">hidden words that would overlap if counted</p></details>
    <p id="f" style="position:absolute;left:10px;top:150px;width:120px">first paragraph that overlaps</p>
    <p id="g" style="position:absolute;left:20px;top:152px;width:120px">second paragraph on top</p></main>`);
  const bad = await clippedOrOffscreen(page);
  expect(bad.some(item => item.includes("off-screen text") && item.includes("offscreen"))).toBe(true);
  expect(bad.some(item => item.includes("runs past the right edge") && item.includes("offscreen"))).toBe(true);
  expect(bad.some(item => item.includes("this long sentence") && item.includes("clipped"))).toBe(true);
  expect(bad.some(item => item.includes("scrolls and is fine"))).toBe(false);
  expect(bad.some(item => item.includes("ordinary visible text"))).toBe(false);
  expect(bad.some(item => item.includes("first paragraph") && item.includes("overlaps"))).toBe(true);
  expect(bad.some(item => item.includes("hidden words"))).toBe(false);                      // collapsed <details> content is not a finding
});

test("body states that are mostly N/A are also summarised in the ribbon, and partial rule coverage is stated", async ({ page }) => {
  const sparse = clone(fx.evidence["NSE:EEE"]);
  sparse.data.legacy_score = { ...sparse.data.legacy_score, status: "UNAVAILABLE", reason: "LEGACY_FACTORS_NOT_EXPORTED", recomputed_total: null, contribution_sum: null, residual: null, reproduces_published: null };
  sparse.data.price_series = { ...sparse.data.price_series, state: "UNAVAILABLE", reason: "NO_CHART_BARS", bars: [], last_bar_date: null, last_price_matches_chart_close: null };
  sparse.data.candidate_score = { ...sparse.data.candidate_score, status: "INVALID_EVIDENCE", reason: "CANDIDATE_EVIDENCE_REJECTED", total_score: null };
  sparse.data.risk.status = "UNAVAILABLE";
  for (const metric of sparse.data.risk.metrics) { metric.status = "UNAVAILABLE"; metric.value = null; metric.reason = "PRICE_BASIS_UNDECLARED"; metric.detail = {}; }
  await routes(page, { evidence: () => sparse });
  await page.goto("/stock/NSE%3AEEE");
  const notices = page.getByRole("group", { name: "Data quality notices" });
  for (const short of ["factor rows not exported", "no chart bars", "risk metrics unavailable", "shadow evidence rejected"]) await expect(ribbon(page)).toContainText(short);
  expect(await notices.locator("p").count()).toBe(4);
  await expect(ribbon(page)).toContainText("4 data-quality notices");
  const partial = clone(fx.evidence_with_prior);
  partial.data.transitions.rule_comparison = { status: "PARTIAL", reason: "RULE_EVIDENCE_UNKNOWN_FOR_SOME", compared_ids: ["trend_template", "vcp"], skipped_ids: ["above_ma50", "above_ma200"] };
  partial.data.transitions.rule_transitions = [];
  await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  await routes(page, { evidence: id => id === "NSE:AAA" ? partial : fx.evidence[id] });
  await page.goto("/stock/NSE%3AAAA");
  const section = page.getByRole("region", { name: "What changed since the earlier generation?" });
  await expect(section).toContainText("Compared 2 rules; some rules could not be evaluated on both sides. Not evaluated: above ma50, above ma200.");
  await expect(section).toContainText("No change among the rules that were compared.");
  await expect(section).not.toContainText("No declared setup rule changed state.");
  await expect(ribbon(page)).toContainText("rule evidence partial");                       // the ribbon cannot read plain Live beside partial coverage
  await expect(page.getByRole("group", { name: "Data quality notices" })).toContainText("could not be evaluated on both sides");
});
