# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p18-candidates-live.spec.ts >> real full-stack P18 lifecycle through the UI
- Location: tests/v2-candidates-live/p18-candidates-live.spec.ts:4:5

# Error details

```
Error: expect(locator).toHaveText(expected) failed

Locator: getByTestId('model-state')
Expected pattern: /Shadow active|Disabled drift/
Received string:  "Killed"
Timeout: 120000ms

Call log:
  - Expect "toHaveText" getByTestId('model-state') with timeout 120000ms
  - waiting for getByTestId('model-state')
    240 × locator resolved to <p tabindex="-1" id="cand-model-state" data-testid="model-state" class="text-lg font-semibold">Killed</p>
        - unexpected value "Killed"

```

```yaml
- paragraph: Killed
```

# Test source

```ts
  1  | import { expect, test } from "@playwright/test";
  2  | // REAL full stack: no route interception. register -> lock -> search -> single-use test -> reproduce -> export -> shadow -> inference preview -> kill -> restore, all through the UI.
  3  | test.setTimeout(1_200_000);
  4  | test("real full-stack P18 lifecycle through the UI", async ({ page }) => {
  5  |   const statuses: { url: string; status: number }[] = [];
  6  |   page.on("response", r => { if (r.url().includes("/api/v2/candidates/")) statuses.push({ url: r.url(), status: r.status() }); });
  7  |   await page.goto("/candidates");
  8  |   await expect(page.getByTestId("experimental-banner")).toContainText("EXPERIMENTAL — not a ranking");
  9  |   await expect(page.getByTestId("cap-phase")).toContainText("active", { timeout: 300000 });
  10 |   await expect(page.getByTestId("studies-empty")).toBeVisible();
  11 |   await page.getByText("Preregister a new candidate study").click();
  12 |   await page.getByRole("checkbox", { name: "Use declared stable-direction synthetic fixture" }).check();
  13 |   const register = page.getByRole("button", { name: "Register study" }); await expect(register).toBeEnabled(); await register.click();
  14 |   await expect(page.getByTestId("cand-state")).toContainText("Registered", { timeout: 300000 });
  15 |   await page.getByRole("button", { name: "Lock specification" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Locked", { timeout: 300000 });
  16 |   await page.getByRole("button", { name: "Run search" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Selected test pending", { timeout: 600000 });
  17 |   await page.getByRole("button", { name: "Run locked test" }).click(); await page.getByRole("button", { name: "Evaluate once" }).click();
  18 |   await expect(page.getByTestId("cand-state")).toContainText("Test evaluated", { timeout: 600000 });
  19 |   const adoption = (await page.getByTestId("cand-state").innerText()).match(/Adoption: ([A-Za-z ]+) ·/)?.[1]?.trim();
  20 |   expect(adoption, "the form defaults reproduce the backend-tested adopted study on the reversal world").toBe("Unverified shadow only");
  21 |   await expect(page.getByRole("button", { name: "Run locked test" })).toBeDisabled();
  22 |   // every section renders from real data without a contract failure
  23 |   for (const name of ["Diagnostics", "Comparison", "Trials", "Adoption", "Provenance"]) { await page.getByRole("tab", { name, exact: true }).click(); await expect(page.getByRole("tabpanel")).not.toBeEmpty(); }
  24 |   await expect(page.getByRole("alert").filter({ hasText: /contract/ })).toHaveCount(0);
  25 |   await page.getByRole("tab", { name: "Adoption", exact: true }).click(); await expect(page.getByTestId("promotion-blocked")).toBeVisible();
  26 |   await page.getByRole("tab", { name: "Methodology", exact: true }).click();
  27 |   await page.getByRole("tabpanel").getByRole("button", { name: "Reproduce", exact: true }).click(); await expect(page.getByTestId("reproduction")).toContainText("reproduced exactly", { timeout: 600000 });
  28 |   const json = page.waitForEvent("download"); await page.getByRole("tabpanel").getByRole("button", { name: "Export JSON" }).click(); expect((await json).suggestedFilename()).toMatch(/^exp_[a-f0-9]{24}\.json$/);
  29 |   const csv = page.waitForEvent("download"); await page.getByRole("tabpanel").getByRole("button", { name: "Export CSV" }).click(); expect((await csv).suggestedFilename()).toMatch(/^exp_[a-f0-9]{24}\.csv$/);
  30 |   {
  31 |     await page.getByRole("tab", { name: "Shadow monitoring", exact: true }).click();
  32 |     await expect(page.getByTestId("model-state")).toHaveText("Shadow active");
  33 |     await page.getByRole("button", { name: "Run shadow monitoring" }).click(); await expect(page.getByRole("table", { name: "Shadow run history" })).toBeVisible({ timeout: 600000 });
  34 |     await page.getByRole("button", { name: "Preview latest-session scores" }).click(); await expect(page.getByTestId("inference-preview")).toContainText("EXPERIMENTAL_NOT_A_RANKING");
  35 |     await page.getByRole("button", { name: "Kill model" }).click(); const kd = page.getByRole("dialog"); await kd.getByRole("textbox").fill("live drill"); await kd.getByRole("button", { name: "Kill model" }).click();
  36 |     await expect(page.getByTestId("model-state")).toHaveText("Killed"); await expect(page.getByTestId("inference-withheld")).toBeVisible();
  37 |     await page.getByRole("button", { name: "Restore model" }).click(); const rd = page.getByRole("dialog"); await rd.getByRole("textbox").fill("live drill over"); await rd.getByRole("button", { name: "Restore model" }).click();
> 38 |     await expect(page.getByTestId("model-state")).toHaveText(/Shadow active|Disabled drift/);
     |                                                   ^ Error: expect(locator).toHaveText(expected) failed
  39 |   }
  40 |   expect(statuses.filter(s => s.status >= 400 && s.status !== 409), JSON.stringify(statuses.filter(s => s.status >= 400))).toEqual([]);
  41 |   expect(statuses.map(s => s.status)).not.toContain(429);
  42 |   expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
  43 | });
  44 | 
```