# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p15-replay.spec.ts >> an unreproducible moment shows nothing and says why, instead of approximating
- Location: tests/v2-replay-browser/p15-replay.spec.ts:113:5

# Error details

```
Test timeout of 45000ms exceeded.
```

```
Error: expect(locator).toContainText(expected) failed

Locator: locator('#archive')
Expected substring: "immutable dataset"
Received string:    "What the archive holdsLoading the archive status…"

Call log:
  - Expect "toContainText" locator('#archive') with timeout 5000ms
  - waiting for locator('#archive')
  - Test timeout of 45000ms exceeded.

```

```yaml
- region "What the archive holds":
  - heading "What the archive holds" [level=2]
  - status: Loading the archive status…
```

# Test source

```ts
  1   | import AxeBuilder from "@axe-core/playwright";
  2   | import { expect, test, type Page, type Route } from "@playwright/test";
  3   | import { execFileSync } from "node:child_process";
  4   | import { mkdtempSync, readFileSync, rmSync } from "node:fs";
  5   | import { tmpdir } from "node:os";
  6   | import { join } from "node:path";
  7   | 
  8   | // eslint-disable-next-line @typescript-eslint/no-explicit-any
  9   | type Json = any;
  10  | let fx: Json, root = "";
  11  | test.beforeAll(() => {
  12  |   root = mkdtempSync(join(tmpdir(), "tr-p15-browser-"));
  13  |   execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_replay_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "pipe" });
  14  |   fx = JSON.parse(readFileSync(join(root, "p15.json"), "utf8"));
  15  | });
  16  | test.afterAll(() => { if (root) rmSync(root, { recursive: true, force: true }); });
  17  | const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
  18  | const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  19  | const error = (code: string) => ({ detail: { schema_version: "P15_V1", code } });
  20  | 
  21  | interface Seen { path: string; method: string; body: Json; search: string }
  22  | type Override = { status?: number; body: unknown; delay?: number } | ((body: Json) => { status?: number; body: unknown } | undefined);
  23  | async function backend(page: Page, overrides: Record<string, Override> = {}) {
  24  |   const seen: Seen[] = [];
  25  |   await page.route("**/api/v2/replay/**", async route => {
  26  |     const request = route.request(), url = new URL(request.url()), path = url.pathname.replace("/api/v2/replay", "");
  27  |     let body: Json = null; try { body = request.postData() ? JSON.parse(request.postData()!) : null; } catch { body = null; }
  28  |     seen.push({ path, method: request.method(), body, search: url.search });
  29  |     const override = overrides[`${request.method()} ${path}`] ?? overrides[path];
  30  |     if (override) {
  31  |       const out = typeof override === "function" ? override(body) : override;
  32  |       if (out) { if ("delay" in out && out.delay) await new Promise(r => setTimeout(r, out.delay as number)); return json(route, out.body, out.status ?? 200); }
  33  |     }
  34  |     if (request.method() === "GET" && path === "/capabilities") return json(route, fx.capabilities);
  35  |     if (request.method() === "GET" && /^\/datasets\/ds_[0-9a-f]{24}\/verify$/.test(path)) return json(route, fx.verify_ok);
  36  |     if (request.method() === "POST" && path === "/replay") return json(route, body?.method_id === "legacy_v1" ? fx.replay_saved : body?.outcome_horizon ? fx.replay_recompute : fx.replay_recompute_plain);
  37  |     return json(route, error("NOT_MOCKED"), 404);
  38  |   });
  39  |   return seen;
  40  | }
  41  | async function ask(page: Page, opts: { date?: string; time?: string } = {}) {
  42  |   await page.getByLabel("Decision date (India)").fill(opts.date ?? fx.dates.decision_date);
  43  |   await page.getByLabel("Time (India Standard Time)").fill(opts.time ?? "16:30");
  44  | }
> 45  | const open = async (page: Page) => { await page.goto("/replay"); await expect(page.getByRole("heading", { name: "Historical replay", exact: true })).toBeVisible(); await expect(page.locator("#archive")).toContainText("immutable dataset"); };
      |                                                                                                                                                                                                            ^ Error: expect(locator).toContainText(expected) failed
  46  | const run = (page: Page) => page.getByRole("button", { name: "Replay this moment" }).click();
  47  | 
  48  | test("opening the page asks only for the archive status and sends nothing about any moment", async ({ page }) => {
  49  |   const seen = await backend(page); await open(page);
  50  |   expect([...new Set(seen.map(s => `${s.method} ${s.path}`))]).toEqual(["GET /capabilities"]);          // (the dev server may run an effect twice)
  51  |   await expect(page.locator("#archive")).toContainText("empirical use blocked (no licensed historical source)");
  52  |   await expect(page.locator("#archive")).toContainText("synthetic weekday only");
  53  |   await expect(page.getByText("Nothing has been replayed yet")).toBeVisible();
  54  | });
  55  | 
  56  | test("an India date and time become the exact UTC instant that is sent, and focus lands on the result", async ({ page }) => {
  57  |   const seen = await backend(page); await open(page);
  58  |   await ask(page);
  59  |   await expect(page.getByTestId("utc-out")).toHaveText(fx.dates.decision_utc.replace("Z", ".000Z"));            // 16:30 IST = 11:00 UTC
  60  |   await run(page);
  61  |   await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  62  |   const sent = seen.find(s => s.path === "/replay")!;
  63  |   expect(sent.body).toEqual({ as_of_utc: fx.dates.decision_utc.replace("Z", ".000Z"), universe_id: "U_FIXTURE", method_id: "pit_core_v1", include_financials: false });
  64  |   await expect(page.getByTestId("validity")).toContainText("synthetic fixture only");
  65  |   await expect(page.getByTestId("validity")).toContainText("Empirical use: blocked");
  66  |   await expect(page.getByText(/No survivorship-bias-free, empirically validated or forecasting claim/)).toBeVisible();
  67  |   await expect(page.getByText("Replay complete: synthetic fixture only.")).toBeAttached();
  68  | });
  69  | 
  70  | test("factor inputs show states instead of neutral numbers, ranks come from the cohort, and the five clocks are stated", async ({ page }) => {
  71  |   await backend(page); await open(page); await ask(page); await run(page);
  72  |   const table = page.getByRole("region", { name: "Factor table" });
  73  |   await expect(table).toContainText("lst_del");
  74  |   const ipo = table.locator("tr", { hasText: "lst_ipo" });
  75  |   await expect(ipo).toContainText("insufficient history");
  76  |   await expect(ipo).toContainText("not ranked");
  77  |   await expect(ipo).not.toContainText(/\b0\.0+\b/);                                                          // no neutral 0 or 50 stands in for a missing value
  78  |   const del = table.locator("tr", { hasText: "lst_del" });
  79  |   await expect(del).toContainText("#1 of 6");                                                                // highest growth rate in the fixture
  80  |   await expect(page.getByRole("region", { name: "Clocks", exact: true })).toContainText("Research cutoff (UTC)");
  81  |   await expect(page.getByRole("region", { name: "Clocks", exact: true })).toContainText("holidays are not verified");
  82  |   await expect(page.locator("#universe")).toContainText("lst_del");
  83  |   await expect(page.locator("#universe")).not.toContainText("lst_late");                                      // learned after the cutoff
  84  |   await expect(page.locator("#universe")).toContainText("not members at that time, and why");
  85  | });
  86  | 
  87  | test("a realized outcome is a separate labelled section and the survivorship notice is plain", async ({ page }) => {
  88  |   const seen = await backend(page); await open(page); await ask(page);
  89  |   await page.getByLabel(/Realized outcome horizon/).fill("5");
  90  |   await page.getByLabel(/Include financial vintages/).check();
  91  |   await run(page);
  92  |   expect(seen.find(s => s.path === "/replay")!.body).toMatchObject({ outcome_horizon: 5, include_financials: true });
  93  |   const outcome = page.locator("#outcome");
  94  |   await expect(outcome).toContainText("Realized after the decision");
  95  |   await expect(outcome).toContainText("never an input");
  96  |   await expect(outcome.locator("tr", { hasText: "lst_aaa" })).toContainText("0.50%");
  97  |   await expect(page.locator("#financials")).toContainText("Revenue 2024-12-31: 100");
  98  |   await expect(page.locator("#provenance")).toContainText("No survivorship");
  99  |   await expect(page.locator("#provenance")).toContainText("delisted after this date");
  100 | });
  101 | 
  102 | test("a saved scan generation is shown as stored, not recomputed", async ({ page }) => {
  103 |   const seen = await backend(page); await open(page); await ask(page);
  104 |   await page.getByLabel(/Show the saved scan generation/).check();
  105 |   await run(page);
  106 |   expect(seen.find(s => s.path === "/replay")!.body.method_id).toBe("legacy_v1");
  107 |   await expect(page.locator("#saved")).toContainText("not recomputed");
  108 |   await expect(page.locator("#saved")).toContainText("VENDOR_ADJUSTED/UNKNOWN_VINTAGE");
  109 |   await expect(page.getByRole("region", { name: "Saved observations" })).toContainText("lst_aaa");
  110 |   await expect(page.locator("#factors")).toHaveCount(0);
  111 | });
  112 | 
  113 | test("an unreproducible moment shows nothing and says why, instead of approximating", async ({ page }) => {
  114 |   await backend(page, { "POST /replay": { body: fx.replay_unreproducible } }); await open(page); await ask(page); await run(page);
  115 |   await expect(page.getByTestId("validity")).toContainText("unreproducible");
  116 |   await expect(page.getByText(/does not approximate it from today’s data/)).toBeVisible();
  117 |   await expect(page.getByText("Why nothing could be reconstructed")).toBeVisible();
  118 |   await expect(page.locator("#factors, #universe, #saved")).toHaveCount(0);
  119 | });
  120 | 
  121 | test("a saved generation that was not yet published is reported as such", async ({ page }) => {
  122 |   await backend(page, { "POST /replay": { body: fx.replay_saved_missing } }); await open(page); await ask(page);
  123 |   await page.getByLabel(/Show the saved scan generation/).check(); await run(page);
  124 |   await expect(page.getByTestId("validity")).toContainText("unreproducible");
  125 |   await expect(page.getByText(/no saved generation at as of/i)).toBeVisible();
  126 | });
  127 | 
  128 | test("rights-blocked and corrupt archives show no data", async ({ page }) => {
  129 |   for (const [key, label, text] of [["replay_rights_blocked", "rights blocked", /right to use this historical data is not in force/], ["replay_corrupt", "archive corrupt", /failed its integrity check/]] as const) {
  130 |     await page.unroute("**/api/v2/replay/**").catch(() => undefined);
  131 |     await backend(page, { "POST /replay": { body: fx[key] } }); await open(page); await ask(page); await run(page);
  132 |     await expect(page.getByTestId("validity")).toContainText(label);
  133 |     await expect(page.getByText(text)).toBeVisible();
  134 |     await expect(page.getByRole("region", { name: "Factor table" })).toHaveCount(0);
  135 |   }
  136 | });
  137 | 
  138 | test("licensed, complete inputs are described as permitted by rights but never validated", async ({ page }) => {
  139 |   await backend(page, { "POST /replay": { body: fx.replay_licensed_valid } }); await open(page); await ask(page); await run(page);
  140 |   await expect(page.getByTestId("validity")).toContainText("valid pit replay");
  141 |   await expect(page.getByTestId("validity")).toContainText("permitted by rights, not validated");
  142 |   await expect(page.getByText(/not a validation of any method and not a forecast/)).toBeVisible();
  143 |   await expect(page.getByRole("region", { name: "Clocks", exact: true })).not.toContainText("holidays are not verified");
  144 | });
  145 | 
```