import { expect, test } from "@playwright/test";

const stock = { listing_id: "NSE:SYN-A", ticker: "SYN-A", rights_mode: "SYNTHETIC_ONLY", composite_score: 72, rs_rank: null, last_price: 50, trend_template_pass: false };
const fixture = { schema_version: "P05_V1", scan_run_id: "fixture-run", universe_revision_id: "fixture-universe", as_of_session_date: "2026-10-30", published_at: "2026-10-30T12:00:00Z", method_version: "legacy_v1", provider_vintages: {}, manifest_sha256: "a".repeat(64), rights_mode: "SYNTHETIC_ONLY", source: "LIVE", quality: { expected_count: 1, accounted_count: 1, eligible_count: 1 }, data: { items: [stock], total_count: 1, limit: 1000, next_cursor: null, order: "desc" } };

test("live, pinned stock and offline recovery remain truthful at all required widths", async ({ page }) => {
  let online = true; let pinned = false; let posts = 0;
  page.on("request", request => { if (request.method() === "POST") posts++; });
  await page.route("**/api/v2/serving/**", route => {
    const url = new URL(route.request().url());
    if (!online) return route.fulfill({ status: 500, body: "{}" });
    if (url.pathname.includes("/stocks/")) {
      pinned = url.searchParams.get("scan_run_id") === "fixture-run";
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ ...fixture, data: stock }) });
    }
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(fixture) });
  });
  for (const width of [390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    await page.goto("/");
    await expect(page.getByRole("status")).toContainText("Live API · synthetic fixtures");
    await expect(page.getByRole("status")).toContainText("1/1 listings accounted for");
    await page.getByRole("button", { name: "SYN-A", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Stock evidence · NSE:SYN-A" })).toBeVisible();
    expect(pinned).toBe(true);
    await page.getByRole("combobox", { name: "Trend template" }).selectOption("false");
    await expect(page.getByRole("button", { name: "SYN-A", exact: true })).toBeVisible();
    online = false;
    const retry = page.getByRole("button", { name: "Retry live source" });
    await retry.click();
    await expect(page.getByRole("status")).toContainText("Offline · verified cached generation");
    await expect(page.getByRole("status")).toContainText("2026-10-30T12:00:00Z");
    await expect(retry).toBeVisible();
    await retry.focus(); await expect(retry).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    online = true;
    await retry.press("Enter");
    await expect(page.getByRole("status")).toContainText("Live API · synthetic fixtures");
    await expect(page.getByRole("status")).not.toContainText("Offline");
  }
  expect(posts).toBe(0);
});

test("rights denied, partial, no-data and empty are distinct", async ({ page }) => {
  let mode = "rights";
  await page.route("**/api/v2/serving/**", route => {
    if (mode === "rights") return route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":{"code":"RIGHTS_BLOCKED"}}' });
    if (mode === "error") return route.fulfill({ status: 500, body: "{}" });
    const body = mode === "partial" ? { ...fixture, quality: { expected_count: 2, accounted_count: 2, eligible_count: 2 }, data: { ...fixture.data, total_count: 2 } }
      : { ...fixture, quality: { expected_count: 0, accounted_count: 0, eligible_count: 0 }, data: { ...fixture.data, total_count: 0, items: [] } };
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
  });
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Data rights blocked");
  mode = "partial";
  // Independent unavailable-state scenario; explicit revocation persists until authorized recovery.
  await page.evaluate(() => localStorage.clear()); await page.reload();
  await expect(page.getByRole("status")).toContainText("Partial generation · data withheld");
  mode = "error"; await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("Data unavailable");
  mode = "empty"; await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("Live API · synthetic fixtures");
  await expect(page.getByText("No eligible listings match these filters.")).toBeVisible();
});

test("stock rights revocation hides the displayed leaderboard", async ({ page }) => {
  await page.route("**/api/v2/serving/**", route => route.request().url().includes("/stocks/")
    ? route.fulfill({ status: 403, contentType: "application/json", body: '{"detail":{"code":"RIGHTS_BLOCKED"}}' })
    : route.fulfill({ contentType: "application/json", body: JSON.stringify(fixture) }));
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Live API");
  await page.getByRole("button", { name: "SYN-A", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Data rights blocked");
  await expect(page.getByRole("table")).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("trendradar.serving.P05_V1.complete.v1"))).toBeNull();
});

test("all 601 eligible listings are reachable through accessible local pages", async ({ page }) => {
  const items = Array.from({ length: 601 }, (_, i) => ({ ...stock, listing_id: `NSE:${String(i).padStart(4, "0")}`, ticker: `SYN-${i}`, composite_score: 1 }));
  const body = { ...fixture, quality: { expected_count: 601, accounted_count: 601, eligible_count: 601 }, data: { ...fixture.data, items, total_count: 601 } };
  await page.route("**/api/v2/serving/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(body) }));
  await page.setViewportSize({ width: 390, height: 850 });
  await page.goto("/");
  await expect(page.getByText("Page 1 of 7", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Previous page" })).toBeDisabled();
  for (let i = 0; i < 6; i++) await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByText("Page 7 of 7", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "SYN-600", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Next page" })).toBeDisabled();
  await page.getByRole("button", { name: "Previous page" }).click();
  await expect(page.getByText("Page 6 of 7", { exact: true })).toBeVisible();
});

test("late stock response cannot appear under a refreshed generation", async ({ page }) => {
  const newerStock = { ...stock, composite_score: 82 };
  const newer = { ...fixture, scan_run_id: "newer-run", manifest_sha256: "b".repeat(64), data: { ...fixture.data, items: [newerStock] } };
  let active = fixture;
  let releaseOld!: () => void;
  let releaseNew!: () => void;
  let oldRequested!: () => void;
  let newRequested!: () => void;
  const oldHold = new Promise<void>(resolve => { releaseOld = resolve; });
  const newHold = new Promise<void>(resolve => { releaseNew = resolve; });
  const oldSeen = new Promise<void>(resolve => { oldRequested = resolve; });
  const newSeen = new Promise<void>(resolve => { newRequested = resolve; });
  await page.route("**/api/v2/serving/**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.includes("/stocks/")) {
      if (url.searchParams.get("scan_run_id") === fixture.scan_run_id) {
        oldRequested(); await oldHold;
        return route.fulfill({ contentType: "application/json", body: JSON.stringify({ ...fixture, data: stock }) });
      }
      newRequested(); await newHold;
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ ...newer, data: newerStock }) });
    }
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(active) });
  });
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Generation fixture-run");
  await page.getByRole("button", { name: "SYN-A", exact: true }).click();
  await oldSeen;
  active = newer;
  await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("Generation newer-run");
  await page.getByRole("button", { name: "SYN-A", exact: true }).click();
  await newSeen;
  const oldResponse = page.waitForResponse(response => response.url().includes("/stocks/") && response.url().includes("scan_run_id=fixture-run"));
  releaseOld();
  await oldResponse;
  await page.waitForTimeout(200);
  await expect(page.getByText(/Loading pinned stock · pinned generation newer-run/)).toBeVisible();
  await expect(page.getByText(/composite 72/)).toHaveCount(0);
  releaseNew();
  await expect(page.getByText(/composite 82/)).toBeVisible();
});

test("late stock rights denial hides a newer visible generation", async ({ page }) => {
  const newer = { ...fixture, scan_run_id: "newer-run", manifest_sha256: "b".repeat(64) };
  let active = fixture;
  let releaseDenial!: () => void;
  let stockRequested!: () => void;
  const hold = new Promise<void>(resolve => { releaseDenial = resolve; });
  const seen = new Promise<void>(resolve => { stockRequested = resolve; });
  await page.route("**/api/v2/serving/**", async route => {
    if (new URL(route.request().url()).pathname.includes("/stocks/")) {
      stockRequested(); await hold;
      return route.fulfill({ status: 403, contentType: "application/json", body: '{"detail":{"code":"RIGHTS_BLOCKED"}}' });
    }
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(active) });
  });
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Generation fixture-run");
  await page.getByRole("button", { name: "SYN-A", exact: true }).click();
  await seen;
  active = newer;
  await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("Generation newer-run");
  releaseDenial();
  await expect(page.getByRole("status")).toContainText("Data rights blocked");
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("private snapshot survives actual RSC serialization while backend is unavailable", async ({ page }) => {
  test.skip(!process.env.TR_P05_BROWSER_SNAPSHOT_ROOT, "Run with a disposable backend-built TR_P05_BROWSER_SNAPSHOT_ROOT");
  await page.route("**/api/v2/serving/**", route => route.abort());
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Offline · verified static snapshot");
  await expect(page.getByRole("status")).toContainText("104/104 listings accounted for");
  await page.getByRole("table").getByRole("button").first().click();
  await expect(page.getByRole("heading", { name: /Stock evidence/ })).toBeVisible();
  await expect(page.getByText(/STALE_CACHE · pinned generation/)).toBeVisible();
});

test("actual unavailable proxy never returns private URL text or server authority", async ({ request }) => {
  const marker = "P20_PRIVATE_URL_PROBE_DO_NOT_LOG";
  const response = await request.get(`/api/__p20_outage_probe?context=${marker}`);
  expect([500, 503]).toContain(response.status());
  expect(await response.text()).not.toContain(marker);
  expect(Object.keys(response.headers()).some(key => /ops-fixture|listener-proof|middleware-request/.test(key))).toBe(false);
});
