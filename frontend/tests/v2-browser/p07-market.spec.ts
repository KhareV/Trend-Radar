import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const item = { listing_id: "NSE:SYN-A", ticker: "SYN-A", name: "Long synthetic issuer name for responsive sector intelligence", sector: "Unversioned raw label", rights_mode: "SYNTHETIC_ONLY", composite_score: 0, rs_rank: null, last_price: 0, trend_template_pass: false };
const base = { schema_version: "P05_V1", scan_run_id: "p07-synthetic-run", manifest_sha256: "a".repeat(64), universe_revision_id: "p07-universe", as_of_session_date: "2026-10-30", published_at: "2026-10-30T12:00:00Z", method_version: "legacy_v1", provider_vintages: {}, rights_mode: "SYNTHETIC_ONLY", source: "LIVE", quality: { expected_count: 6, accounted_count: 6, eligible_count: 5 } };
const serving = { ...base, data: { items: Array.from({ length: 5 }, (_, i) => ({ ...item, listing_id: `NSE:SYN-${i}`, ticker: `SYN-${i}` })), total_count: 5, limit: 1000, next_cursor: null, order: "desc" } };
const breadth = { metric: "ADVANCERS", numerator: 5, denominator: 5, excluded_count: 1, value: 1, state: "AVAILABLE", reasons: [], excluded_reasons: { MISSING_SOURCE: 1 } };
const analytics = { ...base, data: { analytics_version: "P07_V1", market: "NSE", currency: "INR", scope: "PINNED_SYNTHETIC_UNIVERSE", session_status: "TRADING", calendar_version: "fixture-v1", classification_version: "fixture-v1", cohort_id: "p07-universe", minimum_sample: 5, minimum_coverage: 0.5,
  breadth: [breadth], sectors: [{ sector_id: "SYN", name: "Synthetic", listing_ids: Array.from({ length: 5 }, (_, i) => `NSE:SYN-${i}`), classification_version: "fixture-v1", member_count: 5, eligible_count: 5, median_composite_score: 0, median_rs_rank: null, leadership_rank: 1, metrics: { composite_score: { value: 0, sample_size: 5, excluded_count: 0, unit: "legacy_v1_score" }, rs_rank: { value: null, sample_size: 0, excluded_count: 5, unit: "percentile_rank" }, volatility_20_sessions: { value: null, sample_size: 0, excluded_count: 5, unit: "return_fraction" }, turnover_20_sessions: { value: null, sample_size: 0, excluded_count: 5, unit: "INR_per_session" } }, breadth: [{ ...breadth, excluded_count: 0, excluded_reasons: {} }] }],
  comparison: null, benchmark: { state: "UNAVAILABLE", listing_or_index_id: null, label: "No pinned benchmark evidence", basis: "UNAVAILABLE", session_date: null, previous_session_date: null, source: null, quality: "MISSING", return_fraction: null, reason: "NO_PINNED_BENCHMARK_EVIDENCE" }, regime: { label: "UNAVAILABLE", rule_version: "P07_DESCRIPTIVE_V1", state: "UNAVAILABLE" }, macro_context: { state: "NOT_YET_CONNECTED" }, export: { allowed: false, reason: "SOURCE_RIGHTS_EXPORT_NOT_AUTHORIZED" }, warnings: ["SYNTHETIC_FIXTURE_ONLY"] } };

for (const width of [390, 768, 1024, 1440]) {
  test(`pinned market and sector dashboard stays accessible at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 850 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.route("**/api/v2/serving/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(serving) }));
    await page.route("**/api/v2/market/intelligence?**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(analytics) }));
    await page.goto("/");
    const panel = page.getByRole("region", { name: "Market intelligence" });
    await expect(panel).toContainText("5 / 5 eligible observations · 1 excluded");
    await expect(panel.getByRole("row", { name: /Synthetic/ })).toContainText("0.0");
    await expect(panel).toContainText("SOURCE_RIGHTS_EXPORT_NOT_AUTHORIZED");
    await expect(panel).toContainText("NOT_YET_CONNECTED");
    await expect(panel.getByRole("progressbar", { name: "Advancers" })).toHaveAttribute("aria-valuenow", "100");
    const sectorLink = panel.getByRole("link", { name: "View stocks" });
    await expect(sectorLink).toHaveAttribute("href", "/?sector_id=SYN#discover");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const result = await new AxeBuilder({ page }).analyze();
    expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
    await sectorLink.click();
    await expect(page.getByText(/Pinned sector Synthetic \(SYN\)/)).toBeVisible();
    await expect(page.getByRole("button", { name: "SYN-4", exact: true })).toBeVisible();
    await page.goto("/sectors");
    await expect(page.getByRole("heading", { name: "Sector intelligence", exact: true })).toBeVisible();
    const bridge = page.getByRole("link", { name: "Explore macro and sector relationships" });
    await expect(bridge).toHaveAttribute("href", /^\/relationships\?entity_id=macro%3Acrude&as_known_at=.+&scan_run_id=p07-synthetic-run&manifest_sha256=a{64}$/);
    await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText("p07-synthetic-run");
    await expect(page.getByRole("table", { name: /Sector counts and descriptive metrics/ })).toBeVisible();
  });
}

test("mixed pin and unavailable analytics cannot display plausible metrics", async ({ page }) => {
  await page.route("**/api/v2/serving/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(serving) }));
  let mixed = true;
  await page.route("**/api/v2/market/intelligence?**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(mixed ? { ...analytics, scan_run_id: "other-run" } : analytics) }));
  await page.goto("/");
  const panel = page.getByRole("region", { name: "Market intelligence" });
  await expect(panel.getByRole("alert")).toContainText("mismatch");
  await expect(panel.getByRole("progressbar")).toHaveCount(0);
  mixed = false;
  await panel.getByRole("button", { name: "Retry market intelligence" }).click();
  await expect(panel.getByRole("progressbar", { name: "Advancers" })).toBeVisible();
});

test("market rights denial revokes the complete displayed generation", async ({ page }) => {
  await page.route("**/api/v2/serving/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(serving) }));
  await page.route("**/api/v2/market/intelligence?**", route => route.fulfill({ status: 403, contentType: "application/json", body: '{"detail":{"code":"RIGHTS_BLOCKED"}}' }));
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Data rights blocked");
  await expect(page.getByRole("table")).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("trendradar.serving.P05_V1.complete.v1"))).toBeNull();
});

test("offline cached leaderboard withholds live-only market intelligence", async ({ page }) => {
  let online = true;
  await page.route("**/api/v2/serving/**", route => route.fulfill(online ? { contentType: "application/json", body: JSON.stringify(serving) } : { status: 500, body: "{}" }));
  await page.route("**/api/v2/market/intelligence?**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(analytics) }));
  await page.goto("/");
  await expect(page.getByRole("progressbar", { name: "Advancers" })).toBeVisible();
  online = false;
  await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("Offline · verified cached generation");
  await expect(page.getByRole("region", { name: "Market intelligence" })).toContainText("requires a verified live pinned response");
  await expect(page.getByRole("progressbar", { name: "Advancers" })).toHaveCount(0);
});
