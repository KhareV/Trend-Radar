import { expect, test } from "@playwright/test";
// REAL full stack: no route interception. register -> lock -> search -> single-use test -> reproduce -> export -> shadow -> inference preview -> kill -> restore, all through the UI.
test.setTimeout(1_200_000);
test("real full-stack P18 lifecycle through the UI", async ({ page }) => {
  const statuses: { url: string; status: number }[] = [];
  page.on("response", r => { if (r.url().includes("/api/v2/candidates/")) statuses.push({ url: r.url(), status: r.status() }); });
  await page.goto("/candidates");
  await expect(page.getByTestId("experimental-banner")).toContainText("EXPERIMENTAL — not a ranking");
  await expect(page.getByTestId("cap-phase")).toContainText("active", { timeout: 300000 });
  await expect(page.getByTestId("studies-empty")).toBeVisible();
  await page.getByText("Preregister a new candidate study").click();
  await page.getByRole("checkbox", { name: "Use declared stable-direction synthetic fixture" }).check();
  const register = page.getByRole("button", { name: "Register study" }); await expect(register).toBeEnabled(); await register.click();
  await expect(page.getByTestId("cand-state")).toContainText("Registered", { timeout: 300000 });
  await page.getByRole("button", { name: "Lock specification" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Locked", { timeout: 300000 });
  await page.getByRole("button", { name: "Run search" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Selected test pending", { timeout: 600000 });
  await page.getByRole("button", { name: "Run locked test" }).click(); await page.getByRole("button", { name: "Evaluate once" }).click();
  await expect(page.getByTestId("cand-state")).toContainText("Test evaluated", { timeout: 600000 });
  const adoption = (await page.getByTestId("cand-state").innerText()).match(/Adoption: ([A-Za-z ]+) ·/)?.[1]?.trim();
  expect(adoption, "the form defaults reproduce the backend-tested adopted study on the reversal world").toBe("Unverified shadow only");
  await expect(page.getByRole("button", { name: "Run locked test" })).toBeDisabled();
  // every section renders from real data without a contract failure
  for (const name of ["Diagnostics", "Comparison", "Trials", "Adoption", "Provenance"]) { await page.getByRole("tab", { name, exact: true }).click(); await expect(page.getByRole("tabpanel")).not.toBeEmpty(); }
  await expect(page.getByRole("alert").filter({ hasText: /contract/ })).toHaveCount(0);
  await page.getByRole("tab", { name: "Adoption", exact: true }).click(); await expect(page.getByTestId("promotion-blocked")).toBeVisible();
  await page.getByRole("tab", { name: "Methodology", exact: true }).click();
  await page.getByRole("tabpanel").getByRole("button", { name: "Reproduce", exact: true }).click(); await expect(page.getByTestId("reproduction")).toContainText("reproduced exactly", { timeout: 600000 });
  const json = page.waitForEvent("download"); await page.getByRole("tabpanel").getByRole("button", { name: "Export JSON" }).click(); expect((await json).suggestedFilename()).toMatch(/^exp_[a-f0-9]{24}\.json$/);
  const csv = page.waitForEvent("download"); await page.getByRole("tabpanel").getByRole("button", { name: "Export CSV" }).click(); expect((await csv).suggestedFilename()).toMatch(/^exp_[a-f0-9]{24}\.csv$/);
  {
    await page.getByRole("tab", { name: "Shadow monitoring", exact: true }).click();
    await expect(page.getByTestId("model-state")).toHaveText("Shadow active");
    await page.getByRole("button", { name: "Run shadow monitoring" }).click(); await expect(page.getByRole("table", { name: "Shadow run history" })).toBeVisible({ timeout: 600000 });
    await page.getByRole("button", { name: "Preview latest-session scores" }).click(); await expect(page.getByTestId("inference-preview")).toContainText("EXPERIMENTAL_NOT_A_RANKING");
    await page.getByRole("button", { name: "Kill model" }).click(); const kd = page.getByRole("dialog"); await kd.getByRole("textbox").fill("live drill"); await kd.getByRole("button", { name: "Kill model" }).click();
    await expect(page.getByTestId("model-state")).toHaveText("Killed"); await expect(page.getByTestId("inference-withheld")).toBeVisible();
    await page.getByRole("button", { name: "Restore model" }).click(); const rd = page.getByRole("dialog"); await rd.getByRole("textbox").fill("live drill over"); await rd.getByRole("button", { name: "Restore model" }).click();
    await expect(page.getByTestId("model-state")).toHaveText(/Shadow active|Disabled drift/);
  }
  expect(statuses.filter(s => s.status >= 400 && s.status !== 409), JSON.stringify(statuses.filter(s => s.status >= 400))).toEqual([]);
  expect(statuses.map(s => s.status)).not.toContain(429);
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
});
