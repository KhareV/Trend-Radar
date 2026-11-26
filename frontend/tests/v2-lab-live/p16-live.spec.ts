import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// No page.route anywhere: the page talks to the real FastAPI process, its disposable synthetic archive (calendar 2024-01-01..2025-08-08, archive clock 2026-03-05) and an empty experiment registry.
test("live: register a small simulation through the form, lock, search, evaluate the held-out window once, reproduce it, and see it cannot be used again", async ({ page }) => {
  test.setTimeout(240_000);
  const sent: { url: string; method: string; body: string }[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/research")) sent.push({ url: new URL(request.url()).pathname, method: request.method(), body: request.postData() ?? "" }); });
  await page.goto("/research");
  await expect(page.getByRole("heading", { name: "Research laboratory", exact: true })).toBeVisible();
  await expect(page.locator("#lab-status")).toContainText("0 experiments registered", { timeout: 60_000 });
  await expect(page.locator("#lab-status")).toContainText("Archive sessions 2024-01-01 to 2025-08-08 (420)");
  await expect(page.getByText("No experiments have been registered yet.")).toBeVisible();
  expect(sent.every(s => s.method === "GET")).toBe(true);

  // 1. the hypothesis form
  const v: Record<string, string> = { "lab-title": "Momentum ordering on the synthetic archive", "lab-hypothesis": "Names with the highest 12-1 momentum keep ranking higher over the next week.", "lab-null": "Momentum ordering has no relation to the next week's return.",
    "lab-family": "live_momentum", "lab-benchmark": "BENCH:NIFTY_FIXTURE", "lab-asof": "2026-03-01T00:00:00Z", "lab-topn": "2, 3", "lab-participation": "0.5", "lab-start": "2024-12-23", "lab-end": "2025-08-08", "lab-every": "5", "lab-horizon": "5",
    "lab-train": "40", "lab-validation": "20", "lab-step": "20", "lab-embargo": "2", "lab-test": "30", "lab-resamples": "200", "lab-seed": "7", "lab-draws": "8", "lab-ncseed": "11" };
  for (const [id, value] of Object.entries(v)) await page.locator(`#${id}`).fill(value);
  await page.locator("#lab-sig-root-name").selectOption("momentum_12_1");
  await page.getByRole("button", { name: "Check signal with the server" }).click();
  await expect(page.locator("#lab-sig")).toContainText("The server accepts this signal");
  await page.getByRole("button", { name: "Register experiment" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("State: registered", { timeout: 60_000 });
  const id = (await page.locator("#lab-open-select option").nth(1).getAttribute("value")) ?? "";
  expect(id).toMatch(/^exp_[0-9a-f]{24}$/);
  await expect(page.getByTestId("synthetic-banner").first()).toContainText("SYNTHETIC_EXAMPLE");
  await expect(page.getByRole("button", { name: "Run held-out test" })).toBeDisabled();

  // 2. lock, search (train/validation only), then the held-out window exactly once
  await page.getByRole("button", { name: "Lock manifest" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("State: locked", { timeout: 120_000 });
  await page.getByRole("button", { name: "Run search" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("selected test pending", { timeout: 180_000 });
  await page.getByRole("tab", { name: "Walk-forward" }).click();
  await expect(page.getByTestId("configs-tried")).toHaveText("2 (2 completed, 0 failed, 0 rejected)");
  await expect(page.locator("#wf-plan")).toContainText("using only the train and validation sessions of each fold");
  await expect(page.getByRole("region", { name: "Walk-forward folds" })).toContainText("F1");
  await expect(page.getByTestId("reality-check")).toContainText("block");
  await page.getByRole("button", { name: "Run held-out test" }).click();
  await expect(page.getByRole("dialog")).toContainText("will be evaluated once");
  await page.getByRole("button", { name: "Evaluate once" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("test evaluated", { timeout: 180_000 });

  // 3. results: the banner, the ledger, the walk-forward tab
  await expect(page.getByTestId("synthetic-banner").first()).toBeVisible();
  await page.getByRole("tab", { name: "Overview" }).click();
  await expect(page.getByTestId("claims-sentence")).toContainText("No claim of alpha, future returns");
  await expect(page.getByTestId("validity")).toContainText("VALID");
  await expect(page.getByTestId("ov-headline-value")).toHaveText(/^-?\d+\.\d\d%$/);
  await page.getByRole("tab", { name: "Trades" }).click();
  await expect(page.getByRole("region", { name: "Orders" }).locator("tr").nth(1)).toBeVisible();
  await expect(page.getByRole("region", { name: "Fills" }).locator("tr").nth(1)).toContainText(/IST \d{4}-\d\d-\d\d \d\d:\d\d/);
  await expect(page.getByRole("region", { name: "Corporate-action events" })).toBeVisible();
  await page.getByRole("tab", { name: "Performance" }).click();
  await expect(page.getByRole("region", { name: "Performance metrics" })).toContainText("Equal weight");
  await page.getByRole("tab", { name: "Walk-forward" }).click();
  await expect(page.getByRole("region", { name: "Configurations" })).toContainText("COMPLETED");
  await expect(page.locator("#wf-multi")).toContainText("Reality Check");
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  // 4. reproduction recomputes the stored result and the hashes match
  await page.getByRole("tab", { name: "Manifests" }).click();
  await expect(page.getByTestId("test-status")).toHaveText("EVALUATED");
  await page.getByRole("button", { name: "Reproduce the held-out test" }).click();
  await expect(page.getByText(/^Match: the recomputed result hash equals the stored one/)).toBeVisible({ timeout: 120_000 });

  // 5. the single use: the UI offers no second run, and the server would not run one
  const used = page.getByRole("button", { name: "Run held-out test (already used)" });
  await expect(used).toBeDisabled();
  const before = sent.filter(s => s.url.endsWith("/test")).length;
  expect(before).toBe(1);
  const second = await page.request.post(`http://127.0.0.1:3995/api/v2/research/experiments/${id}/test`, { data: { confirm_single_use: true }, headers: { "X-TR-Ops-Fixture": process.env.TR_OPS_FIXTURE_CAPABILITY! } });
  expect(second.status()).toBe(200);
  const body = await second.json();
  expect(body.test_already_evaluated).toBe(true);                                                   // the stored result is returned; nothing is re-run
  const hash = await page.evaluate(async (exp) => (await (await fetch(`/api/v2/research/experiments/${exp}`, { cache: "no-store" })).json()).test.result_hash as string, id);
  expect(body.test.result_hash).toBe(hash);
  const refused = await page.request.post(`http://127.0.0.1:3995/api/v2/research/experiments/${id}/test`, { data: {}, headers: { "X-TR-Ops-Fixture": process.env.TR_OPS_FIXTURE_CAPABILITY! } });
  expect(refused.status()).toBe(422);                                                                // without the explicit confirmation the server refuses
  await page.getByRole("button", { name: "Reload this experiment’s state" }).click();
  await expect(page.getByText(/^Reloaded: test evaluated/)).toBeAttached();
  await expect(used).toBeDisabled();

  // 6. export carries the watermark
  await page.getByRole("tab", { name: "Export" }).click();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download JSON" }).click()]);
  expect(download.suggestedFilename()).toBe(`${id}.json`);
  const posts = sent.filter(s => s.method === "POST").map(s => s.url.replace(id, "ID"));
  expect(posts).toEqual(["/api/v2/research/signals/validate", "/api/v2/research/experiments", "/api/v2/research/experiments/ID/lock", "/api/v2/research/experiments/ID/search", "/api/v2/research/experiments/ID/test", "/api/v2/research/experiments/ID/reproduce"]);
});
