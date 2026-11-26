import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const item = { listing_id: "NSE:SYN-0000", ticker: "SYN-0000", name: "A long synthetic issuer name that should wrap without hiding evidence", sector: "Synthetic", rights_mode: "SYNTHETIC_ONLY", composite_score: 0, rs_rank: null, last_price: 0, trend_template_pass: false };
function generation(count: number) {
  const items = Array.from({ length: count }, (_, i) => ({ ...item, listing_id: `NSE:SYN-${String(i).padStart(4, "0")}`, ticker: `SYN-${String(i).padStart(4, "0")}` }));
  return { schema_version: "P05_V1", scan_run_id: "p06-fixture-run", universe_revision_id: "p06-universe", as_of_session_date: "2026-10-30", published_at: "2026-10-30T12:00:00Z", method_version: "legacy_v1", provider_vintages: {}, manifest_sha256: "c".repeat(64), rights_mode: "SYNTHETIC_ONLY", source: "LIVE", quality: { expected_count: count, accounted_count: count, eligible_count: count }, data: { items, total_count: count, limit: 1000, next_cursor: null, order: "desc" } };
}

for (const width of [390, 768, 1024, 1440]) {
  test(`v2 complete generation, search and provenance at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 850 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.route("**/api/v2/serving/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(generation(600)) }));
    await page.goto("/");
    await expect(page.getByRole("status")).toContainText("600/600 listings accounted for");
    await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText("p06-fixture-run");
    await page.getByRole("searchbox", { name: "Search listings" }).fill("SYN-0599");
    await expect(page.getByRole("button", { name: "SYN-0599", exact: true })).toBeVisible();
    await expect(page.getByText("Showing 1–1 of 1 matching listings")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const result = await new AxeBuilder({ page }).analyze();
    expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
  });
}

test("rights denial and 200% zoom keep essential actions visible", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 850 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/api/v2/serving/**", route => route.fulfill({ status: 403, contentType: "application/json", body: '{"detail":{"code":"RIGHTS_BLOCKED"}}' }));
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Data rights blocked");
  await page.evaluate(() => { document.body.style.zoom = "2"; });
  await expect(page.getByRole("button", { name: "Retry live source" })).toBeVisible();
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
});

test("zero and 500 listing states keep truthful counts and pagination", async ({ page }) => {
  let count = 0;
  await page.route("**/api/v2/serving/**", route => route.fulfill({ contentType: "application/json", body: JSON.stringify(generation(count)) }));
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("0/0 listings accounted for");
  await expect(page.getByText("No eligible listings match these filters.")).toBeVisible();
  count = 500;
  await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("500/500 listings accounted for");
  await expect(page.getByText("Page 1 of 5", { exact: true })).toBeVisible();
  for (let i = 0; i < 4; i++) await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByRole("button", { name: "SYN-0499", exact: true })).toBeVisible();
});

test("cached stale, partial and API error states remain accessible and explicit", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 850 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  let mode: "live" | "error" | "partial" = "live";
  await page.route("**/api/v2/serving/**", route => {
    if (mode === "error") return route.fulfill({ status: 500, body: "{}" });
    const body = mode === "partial" ? { ...generation(1), quality: { expected_count: 2, accounted_count: 2, eligible_count: 2 }, data: { ...generation(1).data, total_count: 2 } } : generation(1);
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
  });
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Live API");
  mode = "error";
  await page.getByRole("button", { name: "Retry live source" }).click();
  await expect(page.getByRole("status")).toContainText("Offline · verified cached generation");
  let result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => v.id)).toEqual([]);
  mode = "partial";
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.getByRole("status")).toContainText("Partial generation · data withheld");
  result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => v.id)).toEqual([]);
});
