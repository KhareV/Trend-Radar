import { expect, test } from "@playwright/test";
test("real full-stack P17 register → lock → search → single-use test → reproduce → export", async ({ page }) => {
  const statuses: number[] = []; page.on("response", r => { if (r.url().includes("/api/v2/event-studies/")) statuses.push(r.status()); });
  await page.goto("/event-studies"); const register = page.getByRole("button", { name: "Register study", exact: true }); await expect(register).toBeEnabled(); await register.click(); await expect(page.getByTestId("event-state")).toContainText("Registered");
  await page.getByRole("button", { name: "Lock manifest", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText("Locked");
  await page.getByRole("button", { name: "Run search", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText("Selected test pending", { timeout: 120000 });
  await page.getByRole("button", { name: "Run held-out test", exact: true }).click(); await page.getByRole("button", { name: "Evaluate once", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText("Test evaluated", { timeout: 120000 });
  await expect(page.getByRole("button", { name: "Run held-out test", exact: true })).toBeDisabled(); await page.getByRole("button", { name: "Reproduce held-out test", exact: true }).click(); await expect(page.locator("#event-manifest")).toContainText("Recomputed hash", { timeout: 120000 });
  await expect(page.locator("#event-Held-out-test figure").first()).toBeVisible();
  expect(statuses).not.toContain(429);
  await page.screenshot({path:"/tmp/p17-ui-live-final.png"});
  const dl = page.waitForEvent("download"); await page.getByRole("button", { name: "Export JSON", exact: true }).click(); expect((await dl).suggestedFilename()).toMatch(/^exp_[a-f0-9]{24}\.json$/);
});
