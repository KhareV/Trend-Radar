# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p14-monitor.spec.ts >> lists, tags, duplicate, rename, confirmed delete and a thesis all persist across a reload
- Location: tests/v2-monitor-browser/p14-monitor.spec.ts:47:5

# Error details

```
Error: page.goto: net::ERR_NETWORK_IO_SUSPENDED at http://127.0.0.1:3107/monitor
Call log:
  - navigating to "http://127.0.0.1:3107/monitor", waiting until "load"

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
  10  | const LOCAL = "trendradar.monitor.v2", LEGACY = "trendradar.watchlist.v1";
  11  | let fx: Json, root = "";
  12  | test.beforeAll(() => {
  13  |   root = mkdtempSync(join(tmpdir(), "tr-p14-browser-"));
  14  |   execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_monitor_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: ["ignore", "ignore", "ignore"] });
  15  |   fx = JSON.parse(readFileSync(join(root, "p14.json"), "utf8"));
  16  | });
  17  | test.afterAll(() => { if (root) rmSync(root, { recursive: true, force: true }); });
  18  | const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
  19  | const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  20  | const error = (code: string) => ({ detail: { schema_version: "P14_V1", code } });
  21  | 
  22  | type Handler = (url: URL, method: string, body: Json) => { status?: number; body: unknown; delay?: number } | undefined;
  23  | interface Seen { path: string; method: string; body: string; key: string | null; search: string }
  24  | async function backend(page: Page, overrides: Record<string, Handler | { status?: number; body: unknown }> = {}) {
  25  |   const seen: Seen[] = [];
  26  |   await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  27  |   await page.route("**/api/v2/monitor/**", async route => {
  28  |     const request = route.request(), url = new URL(request.url()), path = url.pathname.replace("/api/v2/monitor", "");
  29  |     seen.push({ path, method: request.method(), body: request.postData() ?? "", key: request.headers()["x-tr-workspace"] ?? null, search: url.search });
  30  |     const override = overrides[`${request.method()} ${path}`] ?? overrides[path];
  31  |     if (override) {
  32  |       const out = typeof override === "function" ? override(url, request.method(), request.postDataJSON?.() ?? null) : override;
  33  |       if (out) { const wait: number = "delay" in out ? (out.delay as number | undefined) ?? 0 : 0; if (wait) await new Promise(r => setTimeout(r, wait)); return json(route, out.body, out.status ?? 200); }
  34  |     }
  35  |     const defaults: Record<string, unknown> = { "GET /capabilities": fx.capabilities, "PUT /rules": fx.rules_put, "POST /evaluate": fx.evaluate, "GET /alerts": fx.alerts, "GET /catalysts": fx.catalysts, "POST /digest": fx.digest,
  36  |       "GET /consent": fx.consent_before, "PUT /consent": fx.consent_granted, "DELETE /workspace": { schema_version: "P14_V1", erased: true, rows_removed: 4 } };
  37  |     const defaultBody = defaults[`${request.method()} ${path}`] ?? (path.startsWith("/alerts/") && request.method() === "GET" ? fx.alert_detail : undefined);
  38  |     return defaultBody === undefined ? json(route, error("NOT_MOCKED"), 404) : json(route, defaultBody);
  39  |   });
  40  |   return seen;
  41  | }
  42  | const lists = (page: Page) => page.getByRole("region", { name: /Entries of/ });
  43  | const agree = async (page: Page) => { const box = page.getByLabel(/I agree to send listing identifiers/); if (!(await box.isChecked())) await box.check(); };
> 44  | const ready = async (page: Page, consent = true) => { await page.goto("/monitor"); await expect(page.getByRole("heading", { name: "Monitor", exact: true })).toBeVisible(); await expect(page.getByRole("button", { name: "Add", exact: true })).toBeEnabled(); if (consent) await agree(page); };
      |                                                                  ^ Error: page.goto: net::ERR_NETWORK_IO_SUSPENDED at http://127.0.0.1:3107/monitor
  45  | const stored = (page: Page) => page.evaluate(k => JSON.parse(localStorage.getItem(k) ?? "null"), LOCAL);
  46  | 
  47  | test("lists, tags, duplicate, rename, confirmed delete and a thesis all persist across a reload", async ({ page }) => {
  48  |   await backend(page); await ready(page);
  49  |   await page.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await page.getByRole("button", { name: "Add", exact: true }).click();
  50  |   await expect(lists(page)).toContainText("Resolved to NSE:AAA");
  51  |   await page.getByLabel("New watchlist name").fill("Banks"); await page.getByRole("button", { name: "Create watchlist" }).click();
  52  |   await expect(page.locator("#lists select").first()).toContainText("Banks (0)");
  53  |   await page.getByRole("button", { name: "Rename", exact: true }).click();
  54  |   await expect(page.getByLabel("New name for this watchlist")).toBeFocused();                           // focus moves into the inline form
  55  |   await page.getByLabel("New name for this watchlist").fill("Renamed banks");
  56  |   await page.getByRole("button", { name: "Save name" }).click();
  57  |   await expect(page.getByRole("button", { name: "Rename", exact: true })).toBeFocused();                // and returns to the control that opened it
  58  |   await expect(page.locator("#lists select").first()).toContainText("Renamed banks");
  59  |   await page.getByLabel(/^Tags/).fill("Large Cap, banks"); await page.getByRole("button", { name: "Save tags" }).click();
  60  |   await expect(page.getByLabel("Current tags")).toContainText("large-cap");
  61  |   await page.getByRole("button", { name: "Duplicate" }).click();
  62  |   await expect(page.locator("#lists select").first().locator("option")).toHaveCount(3);
  63  |   await page.reload();
  64  |   await expect(page.locator("#lists select").first().locator("option")).toHaveCount(3);
  65  |   await page.locator("#lists select").first().selectOption({ label: "Watchlist (1)" });
  66  |   await expect(lists(page)).toContainText("NSE:AAA");
  67  |   await page.locator("#lists").getByRole("button", { name: "Delete…" }).click();                                    // a delete needs a second, explicit step
  68  |   await expect(page.getByRole("button", { name: /Confirm delete/ })).toBeVisible();
  69  |   await expect(page.getByRole("button", { name: "Keep it" })).toBeFocused();                                         // focus follows the keyboard into the confirmation
  70  |   await page.getByRole("button", { name: "Keep it" }).click();
  71  |   await expect(page.locator("#lists").getByRole("button", { name: "Delete…" })).toBeFocused();                       // and back out, never to <body>
  72  |   await expect(page.locator("#lists [role=status][aria-live=polite]")).toHaveCount(1);                              // the live region exists before any message does
  73  |   await expect(page.locator("#lists select").first().locator("option")).toHaveCount(3);
  74  | });
  75  | 
  76  | test("the previous ticker-only watchlist migrates once: backed up verbatim, unresolved until exactly matched, legacy key kept", async ({ page }) => {
  77  |   await page.addInitScript(([legacy, local]) => { if (!localStorage.getItem(local)) localStorage.setItem(legacy, JSON.stringify(["AAA", "ZZZ", "AAA"])); }, [LEGACY, LOCAL]);
  78  |   await backend(page); await page.goto("/monitor");
  79  |   await expect(page.getByText(/migrated.*2 entries are marked unresolved/)).toBeVisible();
  80  |   await expect(lists(page)).toContainText("Unresolved — ticker only");
  81  |   await expect(page.getByRole("button", { name: "Add", exact: true })).toBeEnabled();
  82  |   await page.getByRole("button", { name: /Match 2 unresolved/ }).click();
  83  |   await expect(lists(page).locator("tr", { hasText: "AAA" })).toContainText("Resolved to NSE:AAA");
  84  |   await expect(lists(page).locator("tr", { hasText: "ZZZ" })).toContainText("Unresolved");                              // no published listing: never guessed
  85  |   const keys = await page.evaluate(() => Object.keys(localStorage));
  86  |   const backup = keys.find(k => k.includes(".backup."));
  87  |   expect(backup).toBeTruthy();
  88  |   expect(await page.evaluate(k => localStorage.getItem(k!), backup)).toBe(JSON.stringify(["AAA", "ZZZ", "AAA"]));
  89  |   expect(JSON.parse((await page.evaluate(k => localStorage.getItem(k), LEGACY))!)).toEqual(["AAA", "ZZZ"]);               // the previous build still reads the list
  90  | });
  91  | 
  92  | test("corrupt saved data is moved aside and reported, never silently discarded", async ({ page }) => {
  93  |   await page.addInitScript(([local]) => { if (!sessionStorage.getItem("seeded")) { sessionStorage.setItem("seeded", "1"); localStorage.setItem(local, "{definitely not json"); } }, [LOCAL]);
  94  |   await backend(page); await page.goto("/monitor");
  95  |   await expect(page.getByRole("alert").filter({ hasText: "could not be read and was moved aside" })).toBeVisible();
  96  |   const backup = await page.evaluate(() => Object.keys(localStorage).find(k => k.includes(".backup.") && k.endsWith(".corrupt")));
  97  |   expect(await page.evaluate(k => localStorage.getItem(k!), backup)).toBe("{definitely not json");
  98  |   await page.getByText("Backup and recovery").click();
  99  |   await expect(page.getByRole("button", { name: "Restore" }).first()).toBeVisible();
  100 | });
  101 | 
  102 | test("a full browser store is reported, the edit is kept on the page, and a backup can be downloaded", async ({ page }) => {
  103 |   await backend(page); await ready(page);
  104 |   await page.evaluate(() => { const real = Storage.prototype.setItem; (window as unknown as { __realSet: typeof real }).__realSet = real; Storage.prototype.setItem = function (k: string, v: string) { if (k.startsWith("trendradar.monitor.v2")) { const e = new Error("full"); e.name = "QuotaExceededError"; throw e; } return real.call(this, k, v); }; });
  105 |   await page.getByLabel("Add a stock (ticker or listing ID)").fill("CCC"); await page.getByRole("button", { name: "Add", exact: true }).click();
  106 |   await expect(page.getByRole("alert").filter({ hasText: "Not saved: browser storage is full" })).toBeVisible();
  107 |   await expect(lists(page)).toContainText("NSE:CCC");                                                                       // still visible: not lost
  108 |   expect(await stored(page).then(s => JSON.stringify(s))).not.toContain("NSE:CCC");                                         // and honestly not stored
  109 |   await page.getByText("Backup and recovery").click();
  110 |   const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download a backup file" }).click()]);
  111 |   expect(JSON.parse(readFileSync((await download.path())!, "utf8")).lists).toBeTruthy();
  112 |   await page.evaluate(() => { Storage.prototype.setItem = (window as unknown as { __realSet: typeof Storage.prototype.setItem }).__realSet; });
  113 |   await page.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await page.getByRole("button", { name: "Add", exact: true }).click();
  114 |   await expect(page.getByRole("alert").filter({ hasText: "Not saved" })).toHaveCount(0);
  115 |   expect(JSON.stringify(await stored(page))).toContain("NSE:CCC");                                                          // the earlier unsaved edit was persisted with the next save
  116 | });
  117 | 
  118 | test("two tabs editing one watchlist both keep their edits and see each other's", async ({ context }) => {
  119 |   const a = await context.newPage(), b = await context.newPage();
  120 |   await backend(a); await backend(b);
  121 |   await ready(a); await ready(b);
  122 |   await a.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await a.getByRole("button", { name: "Add", exact: true }).click();
  123 |   await expect(lists(b)).toContainText("NSE:AAA");                                                                           // arrived through the storage event, no reload
  124 |   await b.getByLabel("Add a stock (ticker or listing ID)").fill("CCC"); await b.getByRole("button", { name: "Add", exact: true }).click();
  125 |   await expect(lists(a)).toContainText("NSE:CCC");
  126 |   await a.reload();
  127 |   await expect(lists(a)).toContainText("NSE:AAA"); await expect(lists(a)).toContainText("NSE:CCC");
  128 | });
  129 | 
  130 | test("notes, thesis text and list names never reach the server; only identifiers and typed rule parameters do", async ({ page }) => {
  131 |   const seen = await backend(page); await ready(page);
  132 |   await page.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await page.getByRole("button", { name: "Add", exact: true }).click();
  133 |   await page.getByRole("button", { name: "Add rule" }).click();
  134 |   await page.locator("#theses").getByRole("combobox").first().selectOption({ label: "AAA (NSE:AAA)" });
  135 |   await page.getByLabel(/Assertions, one per line/).fill("SECRET-ASSERTION");
  136 |   await page.getByLabel(/Private notes/).fill("SECRET-NOTE");
  137 |   await page.getByRole("button", { name: "Save thesis" }).click();
  138 |   await page.getByLabel(/I agree to send listing identifiers/).check();
  139 |   await page.getByRole("button", { name: "Evaluate now" }).click();
  140 |   await expect(page.getByText(/Evaluated:/)).toBeVisible();
  141 |   const wire = seen.filter(s => s.method !== "GET").map(s => s.body).join("\n");
  142 |   expect(wire).toContain("NSE:AAA");
  143 |   for (const secret of ["SECRET-ASSERTION", "SECRET-NOTE", "Watchlist", "AAA (NSE"]) expect(wire, secret).not.toContain(secret);
  144 |   expect(seen.every(s => s.path === "/capabilities" || s.key === null || /^[a-f0-9]{48}$/.test(s.key))).toBe(true);        // the workspace key is a random capability, not an identity
```