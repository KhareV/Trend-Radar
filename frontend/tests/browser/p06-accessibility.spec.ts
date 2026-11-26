import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const row = { ticker: "SYN-A.NS", name: "A very long synthetic issuer name for responsive layout checks", sector: "Synthetic",
  industry: null, last_price: 0, pct_change_1d: -0.0125, composite_score: 0, rs_rank: 0,
  trend_template_pass: false, vcp_detected: false, adx: null, volume_surge: false, pocket_pivot: false,
  week52_high: null, week52_low: null, high_proximity: null, sparkline: [], scan_date: "2026-10-30" };
const status = { status: "completed", is_running: false, has_data: true, is_stale: false, data_age_hours: 1, finished_at: "2026-10-30T12:00:00Z", tickers_scanned: 2 };

for (const width of [390, 768, 1024, 1440]) {
  test(`legacy empty and error states have no serious accessibility findings at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 850 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.route("**/api/**", route => route.fulfill({ status: 503, body: "{}" }));
    await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
    await page.goto("/");
    await expect(page.getByRole("alert").filter({ hasText: "Leaderboard data is unavailable" })).toBeVisible();
    const result = await new AxeBuilder({ page }).analyze();
    expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, impact: v.impact, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

test("keyboard sort, search, responsive table and measured zero stay distinct", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 850 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/api/leaderboard**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify([row, { ...row, ticker: "SYN-B.NS", name: null, last_price: null, composite_score: null, pct_change_1d: null }]) }));
  await page.route("**/api/sectors", route => route.fulfill({ contentType: "application/json", body: '["Synthetic"]' }));
  await page.route("**/api/scan/status", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(status) }));
  await page.goto("/");
  const table = page.getByRole("table", { name: /legacy momentum leaderboard/i });
  await expect(table).toBeVisible();
  const sort = table.getByRole("button", { name: /Score/ });
  await sort.focus(); await sort.press("Enter");
  await expect(table.getByRole("columnheader", { name: /Score/ })).toHaveAttribute("aria-sort", "ascending");
  await sort.press("Space");
  await expect(table.getByRole("columnheader", { name: /Score/ })).toHaveAttribute("aria-sort", "descending");
  await page.getByRole("textbox", { name: "Search ticker or company name" }).fill("SYN-A");
  await expect(table.getByRole("link", { name: /SYN-A.*stock evidence/ })).toBeVisible();
  await expect(table.getByRole("link", { name: /SYN-B.*stock evidence/ })).toHaveCount(0);
  await expect(table).toContainText("₹0.00");
  await expect(table).toContainText("-1.25%");
  await page.evaluate(() => { document.body.style.zoom = "2"; });
  await expect(table.getByRole("link", { name: /SYN-A.*stock evidence/ })).toBeVisible();
  await page.evaluate(() => { document.body.style.zoom = "1"; });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
  await sort.evaluate(element => (element as HTMLElement).blur());
  await page.locator("#discover").evaluate(element => { element.scrollLeft = 0; });
  await expect(page).toHaveScreenshot("p06-legacy-loaded-390.png", { animations: "disabled", maxDiffPixelRatio: 0.02 });
  await page.getByRole("button", { name: "Add SYN-A.NS to watchlist" }).click();
  await expect(page.getByRole("button", { name: "Remove SYN-A.NS from watchlist" })).toBeVisible();
  await page.getByRole("link", { name: "Watch", exact: true }).click();
  await expect(page.getByRole("link", { name: /SYN-A.*stock evidence/ })).toBeVisible();
});

for (const width of [390, 768, 1024, 1440]) {
test(`stock evidence and chart alternative are accessible at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 850 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const detail = { ...row, trend_template_pass: null, vcp_detected: null, pocket_pivot: false,
    trend_template_criteria: { "Price above MA50": null, "Price above MA200": false },
    entry_signal: null, top_factors: [], rsi_read: "Unavailable", macd_read: "Unavailable",
    stoch_read: "Unavailable", atr_read: "Unavailable", adx_read: "Unavailable",
    risk_label: "Unknown" };
  await page.route("**/api/stock/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(
    new URL(route.request().url()).pathname.endsWith("/chart") ? {
      candles: [{ time: "2026-10-30", open: 0, high: 12, low: -1, close: 10, volume: 0 }],
      ma50: [], ma150: [], ma200: [], bb_upper: [], bb_lower: [], bb_mid: [],
    } : detail,
  ) }));
  await page.route("**/api/scan/status", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(status) }));
  await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
  await page.goto("/stock/SYN-A.NS");
  await expect(page.getByRole("heading", { name: "SYN-A.NS" })).toBeVisible();
  await expect(page.getByText("Trend Template result unavailable")).toBeVisible();
  await expect(page.getByText("Criterion evidence unavailable")).toHaveCount(0);
  await expect(page.getByText("Unavailable", { exact: true }).first()).toBeVisible();
  await page.getByText("View chart values as a table").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: "SYN-A.NS chart values" })).toBeVisible();
  await expect(page.getByRole("table", { name: /SYN-A.NS.*Prices in INR/ })).toContainText("2026-10-30");
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
});
}

for (const width of [390, 768, 1024, 1440]) {
test(`compare and watch journeys remain keyboard accessible at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 850 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/leaderboard")) return route.fulfill({ contentType: "application/json", body: JSON.stringify([row, { ...row, ticker: "SYN-B.NS", name: "Second synthetic issuer", last_price: null, composite_score: null }]) });
    if (path.endsWith("/chart")) return route.fulfill({ contentType: "application/json", body: JSON.stringify({ candles: [
      { time: "2026-10-29", open: 10, high: 11, low: 9, close: 10, volume: 100 },
      { time: "2026-10-30", open: 10, high: 12, low: 10, close: 11, volume: 120 },
    ], ma50: [], ma150: [], ma200: [], bb_upper: [], bb_lower: [], bb_mid: [] }) });
    if (path.includes("/stock/")) {
      const ticker = decodeURIComponent(path.split("/").at(-1)!);
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ ...row, ticker, name: ticker === "SYN-A.NS" ? row.name : "Second synthetic issuer" }) });
    }
    if (path.endsWith("/scan/status")) return route.fulfill({ contentType: "application/json", body: JSON.stringify(status) });
    return route.fulfill({ contentType: "application/json", body: "[]" });
  });
  await page.goto("/compare?a=SYN-A.NS&b=SYN-B.NS");
  const first = page.getByRole("combobox", { name: "First stock" });
  const second = page.getByRole("combobox", { name: "Second stock" });
  await expect(first).toHaveValue("SYN-A.NS");
  await expect(second).toHaveValue("SYN-B.NS");
  await page.getByRole("button", { name: "Swap stocks" }).focus();
  await page.keyboard.press("Enter");
  await expect(first).toHaveValue("SYN-B.NS");
  await expect(second).toHaveValue("SYN-A.NS");
  await expect(page.getByRole("region", { name: "Stock comparison metrics" })).toBeVisible();
  await page.getByText("View indexed values as a table").click();
  await expect(page.getByRole("region", { name: "Indexed price observations" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  let result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);

  await page.addInitScript(() => localStorage.setItem("trendradar.watchlist.v1", JSON.stringify(["SYN-A.NS"])));
  await page.goto("/watchlist");
  await expect(page.getByRole("heading", { name: "Watchlist" })).toBeVisible();
  await expect(page.getByRole("link", { name: /SYN-A.*stock evidence/ })).toBeVisible();
  result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
});
}

test("search dialog reports failed data and contains keyboard focus", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 850 });
  await page.route("**/api/**", route => route.fulfill({ status: 503, body: "{}" }));
  await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
  await page.goto("/");
  const trigger = page.getByRole("button", { name: "Search stocks" });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Search stocks" });
  await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
  // Opening seats focus on the search box once; a failed load must not move it again (R-P20-10, fixed), so no extra waiting is needed before the user moves.
  await expect(dialog.getByRole("textbox", { name: "Search ticker or company" })).toBeFocused();
  await dialog.getByRole("button", { name: "Retry search" }).focus();
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("textbox", { name: "Search ticker or company" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

// R-P20-10 regression (fixed): a typed query and the user's focus survive the lazy data load.  The full lifecycle matrix (ordering of requests across
// openings, stale success/error, Retry, Strict Mode, keyboard, announcements, mobile/desktop) is in p20-palette-lifecycle.spec.ts.
test("search dialog keeps a typed query and the user's focus when the lazy data load finishes", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 850 });
  // The load is held until the user has acted (typed, moved focus), not for a fixed time, so CPU load cannot let it finish early and hide the defect.
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/**", async route => { await gate; await route.fulfill({ status: 503, body: "{}" }); });
  await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
  await page.goto("/");
  await page.getByRole("button", { name: "Search stocks" }).click();
  const dialog = page.getByRole("dialog", { name: "Search stocks" });
  const box = dialog.getByRole("textbox", { name: "Search ticker or company" });
  await expect(box).toBeFocused();
  await box.fill("AAA");
  await dialog.getByRole("button", { name: "Close search" }).focus();
  await expect(dialog.getByRole("button", { name: "Close search" })).toBeFocused();           // the user really is on Close before the data arrives
  release();
  await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  await expect(box).toHaveValue("AAA");
  await expect(dialog.getByRole("button", { name: "Close search" })).toBeFocused();
});

test("density preference works when browser storage is denied", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(window, "localStorage", { configurable: true, get() { throw new DOMException("Storage denied", "SecurityError"); } }));
  await page.goto("/docs");
  const control = page.getByRole("button", { name: "Compact tables" });
  await expect(control).toBeVisible();
  await control.click();
  await expect(control).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "How TrendRadar works" })).toBeVisible();
});
