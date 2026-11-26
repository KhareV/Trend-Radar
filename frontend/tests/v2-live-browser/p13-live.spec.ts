import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// No page.route: every response comes from the real FastAPI process and its disposable synthetic store.
test("live: current knowledge shows the sourced issuer relationship with its passage and needs no historical right", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/relationships/explore")) requests.push(request.url()); });
  await page.goto("/relationships?entity_id=sector%3ATECH");
  await expect(page.getByText("Synthetic relationship evidence ready", { exact: true })).toBeVisible();
  expect(requests.length).toBeGreaterThan(0);
  expect(requests.every(url => !new URL(url).searchParams.has("as_known_at"))).toBe(true);                  // a current view asks for no cutoff
  const table = page.getByRole("region", { name: "Relationship graph table" });
  await expect(table).toContainText("Source-confirmed issuer relationship");
  await page.getByText(/^Source passage 1:/).click();
  await expect(page.getByRole("blockquote").filter({ hasText: "iss_a FX_SENSITIVITY" })).toBeVisible();
  await expect(page.locator("p").filter({ hasText: /^Results for sector:TECH/ })).toContainText("current knowledge as of");
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => v.id)).toEqual([]);
});

test("live: an as-known replay without the historical-research right withholds the sourced edge and says why", async ({ page }) => {
  await page.goto("/relationships?entity_id=sector%3ATECH&as_known_at=" + encodeURIComponent(new Date().toISOString()));
  await expect(page.getByText(/^Coverage: \d+ visible/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Relationship graph table" })).not.toContainText("Source-confirmed issuer relationship");
  await expect(page.getByText(/^Coverage: \d+ visible/)).toContainText(/[1-9]\d* withheld/);
  await page.getByRole("combobox", { name: "View" }).selectOption("current");
  await page.getByRole("button", { name: "Explore relationships" }).click();
  await expect(page.getByRole("region", { name: "Relationship graph table" })).toContainText("Source-confirmed issuer relationship");
});

test("live: the real API refuses a malformed query with a typed no-store error and the page shows it", async ({ page, request }) => {
  const bad = await request.get("http://127.0.0.1:3998/api/v2/relationships/explore?entity_id=macro:crude&max_hops=9", { headers: { "X-TR-Ops-Fixture": process.env.TR_OPS_FIXTURE_CAPABILITY! } });
  expect(bad.status()).toBe(422);
  expect(bad.headers()["cache-control"]).toBe("no-store");
  await page.goto("/relationships?entity_id=sector%3AAVIATION");
  await expect(page.getByText(/Results for sector:AIRLINES/)).toBeVisible();                                // a real alias resolution round-trip
  await expect(page.getByText(/results use the canonical sector/)).toBeVisible();
});
