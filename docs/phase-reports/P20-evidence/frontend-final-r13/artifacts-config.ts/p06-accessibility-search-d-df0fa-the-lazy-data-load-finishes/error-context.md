# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p06-accessibility.spec.ts >> search dialog keeps a typed query and the user's focus when the lazy data load finishes
- Location: tests/browser/p06-accessibility.spec.ts:160:5

# Error details

```
Error: expect(locator).toHaveValue(expected) failed

Locator:  getByRole('dialog', { name: 'Search stocks' }).getByRole('textbox', { name: 'Search ticker or company' })
Expected: "AAA"
Received: ""
Timeout:  5000ms

Call log:
  - Expect "toHaveValue" getByRole('dialog', { name: 'Search stocks' }).getByRole('textbox', { name: 'Search ticker or company' }) with timeout 5000ms
  - waiting for getByRole('dialog', { name: 'Search stocks' }).getByRole('textbox', { name: 'Search ticker or company' })
    14 × locator resolved to <input value="" type="text" aria-label="Search ticker or company" placeholder="Jump to ticker or company…" class="h-12 w-full bg-transparent text-sm text-text placeholder-muted focus:outline-none"/>
       - unexpected value ""

```

```yaml
- textbox "Search ticker or company":
  - /placeholder: Jump to ticker or company…
```

# Test source

```ts
  79  |   await expect(page.getByText("Unavailable", { exact: true }).first()).toBeVisible();
  80  |   await page.getByText("View chart values as a table").focus();
  81  |   await page.keyboard.press("Enter");
  82  |   await expect(page.getByRole("region", { name: "SYN-A.NS chart values" })).toBeVisible();
  83  |   await expect(page.getByRole("table", { name: /SYN-A.NS.*Prices in INR/ })).toContainText("2026-10-30");
  84  |   const result = await new AxeBuilder({ page }).analyze();
  85  |   expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
  86  | });
  87  | }
  88  | 
  89  | for (const width of [390, 768, 1024, 1440]) {
  90  | test(`compare and watch journeys remain keyboard accessible at ${width}px`, async ({ page }) => {
  91  |   await page.setViewportSize({ width, height: 850 });
  92  |   await page.emulateMedia({ reducedMotion: "reduce" });
  93  |   await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
  94  |   await page.route("**/api/**", route => {
  95  |     const path = new URL(route.request().url()).pathname;
  96  |     if (path.endsWith("/leaderboard")) return route.fulfill({ contentType: "application/json", body: JSON.stringify([row, { ...row, ticker: "SYN-B.NS", name: "Second synthetic issuer", last_price: null, composite_score: null }]) });
  97  |     if (path.endsWith("/chart")) return route.fulfill({ contentType: "application/json", body: JSON.stringify({ candles: [
  98  |       { time: "2026-10-29", open: 10, high: 11, low: 9, close: 10, volume: 100 },
  99  |       { time: "2026-10-30", open: 10, high: 12, low: 10, close: 11, volume: 120 },
  100 |     ], ma50: [], ma150: [], ma200: [], bb_upper: [], bb_lower: [], bb_mid: [] }) });
  101 |     if (path.includes("/stock/")) {
  102 |       const ticker = decodeURIComponent(path.split("/").at(-1)!);
  103 |       return route.fulfill({ contentType: "application/json", body: JSON.stringify({ ...row, ticker, name: ticker === "SYN-A.NS" ? row.name : "Second synthetic issuer" }) });
  104 |     }
  105 |     if (path.endsWith("/scan/status")) return route.fulfill({ contentType: "application/json", body: JSON.stringify(status) });
  106 |     return route.fulfill({ contentType: "application/json", body: "[]" });
  107 |   });
  108 |   await page.goto("/compare?a=SYN-A.NS&b=SYN-B.NS");
  109 |   const first = page.getByRole("combobox", { name: "First stock" });
  110 |   const second = page.getByRole("combobox", { name: "Second stock" });
  111 |   await expect(first).toHaveValue("SYN-A.NS");
  112 |   await expect(second).toHaveValue("SYN-B.NS");
  113 |   await page.getByRole("button", { name: "Swap stocks" }).focus();
  114 |   await page.keyboard.press("Enter");
  115 |   await expect(first).toHaveValue("SYN-B.NS");
  116 |   await expect(second).toHaveValue("SYN-A.NS");
  117 |   await expect(page.getByRole("region", { name: "Stock comparison metrics" })).toBeVisible();
  118 |   await page.getByText("View indexed values as a table").click();
  119 |   await expect(page.getByRole("region", { name: "Indexed price observations" })).toBeVisible();
  120 |   expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  121 |   let result = await new AxeBuilder({ page }).analyze();
  122 |   expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
  123 | 
  124 |   await page.addInitScript(() => localStorage.setItem("trendradar.watchlist.v1", JSON.stringify(["SYN-A.NS"])));
  125 |   await page.goto("/watchlist");
  126 |   await expect(page.getByRole("heading", { name: "Watchlist" })).toBeVisible();
  127 |   await expect(page.getByRole("link", { name: /SYN-A.*stock evidence/ })).toBeVisible();
  128 |   result = await new AxeBuilder({ page }).analyze();
  129 |   expect(result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }))).toEqual([]);
  130 | });
  131 | }
  132 | 
  133 | test("search dialog reports failed data and contains keyboard focus", async ({ page }) => {
  134 |   await page.setViewportSize({ width: 390, height: 850 });
  135 |   await page.route("**/api/**", route => route.fulfill({ status: 503, body: "{}" }));
  136 |   await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
  137 |   await page.goto("/");
  138 |   const trigger = page.getByRole("button", { name: "Search stocks" });
  139 |   await trigger.click();
  140 |   const dialog = page.getByRole("dialog", { name: "Search stocks" });
  141 |   await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
  142 |   // Focus is (re)seated on the search box in an animation frame: once when the dialog opens and again when the lazy data load settles (CommandPalette's
  143 |   // open effect depends on [open, rows], so a failed load re-runs it).  Let those frames pass, then require the opening focus, before moving focus by
  144 |   // hand; otherwise a late frame re-seats focus on the input between the explicit focus() and the Tab below.  (Finding: that re-run also clears a typed
  145 |   // query and pulls focus off a control the user already reached; recorded as R-P20-10, not changed here.)
  146 |   await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  147 |   await expect(dialog.getByRole("textbox", { name: "Search ticker or company" })).toBeFocused();
  148 |   await dialog.getByRole("button", { name: "Retry search" }).focus();
  149 |   await page.keyboard.press("Tab");
  150 |   await expect(dialog.getByRole("textbox", { name: "Search ticker or company" })).toBeFocused();
  151 |   await page.keyboard.press("Escape");
  152 |   await expect(dialog).toHaveCount(0);
  153 |   await expect(trigger).toBeFocused();
  154 | });
  155 | 
  156 | // R-P20-10 (real defect, product unchanged by the P20 closure): CommandPalette's open effect depends on [open, rows], so when the lazy data load settles it
  157 | // clears what the user typed and re-seats focus on the input, even if they have already moved to another control (also: no cancellation of an in-flight
  158 | // load).  This test pins the CORRECT behaviour and is expected to fail until the effect is split; test.fail turns the eventual fix into a visible signal
  159 | // (Playwright then reports "expected to fail but passed" and the annotation is removed).
  160 | test("search dialog keeps a typed query and the user's focus when the lazy data load finishes", async ({ page }) => {
  161 |   test.fail(true, "R-P20-10: the open effect re-runs on [rows], clearing the query and re-seating focus");
  162 |   await page.setViewportSize({ width: 390, height: 850 });
  163 |   // The load is held until the user has acted (typed, moved focus), not for a fixed time, so CPU load cannot let it finish early and hide the defect.
  164 |   let release!: () => void;
  165 |   const gate = new Promise<void>(resolve => { release = resolve; });
  166 |   await page.route("**/api/**", async route => { await gate; await route.fulfill({ status: 503, body: "{}" }); });
  167 |   await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));
  168 |   await page.goto("/");
  169 |   await page.getByRole("button", { name: "Search stocks" }).click();
  170 |   const dialog = page.getByRole("dialog", { name: "Search stocks" });
  171 |   const box = dialog.getByRole("textbox", { name: "Search ticker or company" });
  172 |   await expect(box).toBeFocused();
  173 |   await box.fill("AAA");
  174 |   await dialog.getByRole("button", { name: "Close search" }).focus();
  175 |   await expect(dialog.getByRole("button", { name: "Close search" })).toBeFocused();           // the user really is on Close before the data arrives
  176 |   release();
  177 |   await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
  178 |   await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
> 179 |   await expect(box).toHaveValue("AAA");
      |                     ^ Error: expect(locator).toHaveValue(expected) failed
  180 |   await expect(dialog.getByRole("button", { name: "Close search" })).toBeFocused();
  181 | });
  182 | 
  183 | test("density preference works when browser storage is denied", async ({ page }) => {
  184 |   await page.addInitScript(() => Object.defineProperty(window, "localStorage", { configurable: true, get() { throw new DOMException("Storage denied", "SecurityError"); } }));
  185 |   await page.goto("/docs");
  186 |   const control = page.getByRole("button", { name: "Compact tables" });
  187 |   await expect(control).toBeVisible();
  188 |   await control.click();
  189 |   await expect(control).toHaveAttribute("aria-pressed", "true");
  190 |   await expect(page.getByRole("heading", { name: "How TrendRadar works" })).toBeVisible();
  191 | });
  192 | 
```