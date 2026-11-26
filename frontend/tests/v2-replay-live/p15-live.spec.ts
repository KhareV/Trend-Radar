import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// No page.route anywhere: the page talks to the real FastAPI process and its disposable synthetic archive (decision session 2025-06-16, calendar 2024-01-01..2025-08-08).
test("live: the archive, an as-known replay with ranks, a realized outcome, a saved generation, an unreproducible moment and an integrity check", async ({ page }) => {
  const sent: { url: string; method: string; body: string }[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/replay")) sent.push({ url: new URL(request.url()).pathname, method: request.method(), body: request.postData() ?? "" }); });
  await page.goto("/replay");
  await expect(page.getByRole("heading", { name: "Historical replay", exact: true })).toBeVisible();
  await expect(page.locator("#archive")).toContainText("immutable dataset");
  await expect(page.locator("#archive")).toContainText("Sessions 2024-01-01 to 2025-08-08 (420)");
  expect(sent.every(s => s.method === "GET")).toBe(true);                                                     // nothing about any moment has been sent

  // 1. recompute as known, with an outcome and financial vintages
  await page.getByLabel("Decision date (India)").fill("2025-06-16");
  await page.getByLabel(/Realized outcome horizon/).fill("5");
  await page.getByLabel(/Include financial vintages/).check();
  await page.getByRole("button", { name: "Replay this moment" }).click();
  await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  await expect(page.getByTestId("validity")).toContainText("synthetic fixture only");
  const factors = page.getByRole("region", { name: "Factor table" });
  await expect(factors.locator("tr", { hasText: "lst_del" })).toContainText("#1 of 6");
  await expect(factors.locator("tr", { hasText: "lst_ipo" })).toContainText("insufficient history");
  await expect(page.locator("#universe")).not.toContainText("lst_late");
  await expect(page.locator("#universe")).toContainText("lst_reuse2");
  await expect(page.locator("#financials")).toContainText("Revenue 2024-12-31: 100");                            // the restatement (93) was not yet known
  await expect(page.locator("#outcome")).toContainText("Realized after the decision");
  await expect(page.locator("#outcome").locator("tr", { hasText: "lst_aaa" })).toContainText("0.50%");
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  // 2. the saved generation, as stored
  await page.getByLabel(/Show the saved scan generation/).check();
  await page.getByRole("button", { name: "Replay this moment" }).click();
  await expect(page.locator("#saved")).toContainText("not recomputed");
  await expect(page.getByRole("region", { name: "Saved observations" })).toContainText("lst_aaa");

  // 3. a moment before anything was archived is unreproducible, not approximated
  await page.getByLabel(/Recompute factors as known/).check();
  await page.getByLabel(/Use the archive as it stood/).check();
  await page.getByLabel("Archive date (India)").fill("2025-12-31");
  await page.getByRole("button", { name: "Replay this moment" }).click();
  await expect(page.getByTestId("validity")).toContainText("unreproducible");
  await expect(page.getByRole("region", { name: "Factor table" })).toHaveCount(0);

  // 4. integrity check of a real dataset
  await page.getByRole("button", { name: /^Verify price bars bars-v1/ }).click();
  await expect(page.getByText(/every partition matches its recorded hash/)).toBeAttached();
  const writes = sent.filter(s => s.method !== "GET" && !(s.method === "POST" && s.url === "/api/v2/replay/replay"));
  expect(writes).toEqual([]);                                                                                 // the only non-GET call is the replay itself
});
