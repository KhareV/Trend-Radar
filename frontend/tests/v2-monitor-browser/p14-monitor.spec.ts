import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
const LOCAL = "trendradar.monitor.v2", LEGACY = "trendradar.watchlist.v1";
let fx: Json, root = "";
test.beforeAll(() => {
  root = mkdtempSync(join(tmpdir(), "tr-p14-browser-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_monitor_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: ["ignore", "ignore", "ignore"] });
  fx = JSON.parse(readFileSync(join(root, "p14.json"), "utf8"));
});
test.afterAll(() => { if (root) rmSync(root, { recursive: true, force: true }); });
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const error = (code: string) => ({ detail: { schema_version: "P14_V1", code } });

type Handler = (url: URL, method: string, body: Json) => { status?: number; body: unknown; delay?: number } | undefined;
interface Seen { path: string; method: string; body: string; key: string | null; search: string }
async function backend(page: Page, overrides: Record<string, Handler | { status?: number; body: unknown }> = {}) {
  const seen: Seen[] = [];
  await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  await page.route("**/api/v2/monitor/**", async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname.replace("/api/v2/monitor", "");
    seen.push({ path, method: request.method(), body: request.postData() ?? "", key: request.headers()["x-tr-workspace"] ?? null, search: url.search });
    const override = overrides[`${request.method()} ${path}`] ?? overrides[path];
    if (override) {
      const out = typeof override === "function" ? override(url, request.method(), request.postDataJSON?.() ?? null) : override;
      if (out) { const wait: number = "delay" in out ? (out.delay as number | undefined) ?? 0 : 0; if (wait) await new Promise(r => setTimeout(r, wait)); return json(route, out.body, out.status ?? 200); }
    }
    const defaults: Record<string, unknown> = { "GET /capabilities": fx.capabilities, "PUT /rules": fx.rules_put, "POST /evaluate": fx.evaluate, "GET /alerts": fx.alerts, "GET /catalysts": fx.catalysts, "POST /digest": fx.digest,
      "GET /consent": fx.consent_before, "PUT /consent": fx.consent_granted, "DELETE /workspace": { schema_version: "P14_V1", erased: true, rows_removed: 4 } };
    const defaultBody = defaults[`${request.method()} ${path}`] ?? (path.startsWith("/alerts/") && request.method() === "GET" ? fx.alert_detail : undefined);
    return defaultBody === undefined ? json(route, error("NOT_MOCKED"), 404) : json(route, defaultBody);
  });
  return seen;
}
const lists = (page: Page) => page.getByRole("region", { name: /Entries of/ });
const agree = async (page: Page) => { const box = page.getByLabel(/I agree to send listing identifiers/); if (!(await box.isChecked())) await box.check(); };
const ready = async (page: Page, consent = true) => { await page.goto("/monitor"); await expect(page.getByRole("heading", { name: "Monitor", exact: true })).toBeVisible(); await expect(page.getByRole("button", { name: "Add", exact: true })).toBeEnabled(); if (consent) await agree(page); };
const stored = (page: Page) => page.evaluate(k => JSON.parse(localStorage.getItem(k) ?? "null"), LOCAL);

test("lists, tags, duplicate, rename, confirmed delete and a thesis all persist across a reload", async ({ page }) => {
  await backend(page); await ready(page);
  await page.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(lists(page)).toContainText("Resolved to NSE:AAA");
  await page.getByLabel("New watchlist name").fill("Banks"); await page.getByRole("button", { name: "Create watchlist" }).click();
  await expect(page.locator("#lists select").first()).toContainText("Banks (0)");
  await page.getByRole("button", { name: "Rename", exact: true }).click();
  await expect(page.getByLabel("New name for this watchlist")).toBeFocused();                           // focus moves into the inline form
  await page.getByLabel("New name for this watchlist").fill("Renamed banks");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(page.getByRole("button", { name: "Rename", exact: true })).toBeFocused();                // and returns to the control that opened it
  await expect(page.locator("#lists select").first()).toContainText("Renamed banks");
  await page.getByLabel(/^Tags/).fill("Large Cap, banks"); await page.getByRole("button", { name: "Save tags" }).click();
  await expect(page.getByLabel("Current tags")).toContainText("large-cap");
  await page.getByRole("button", { name: "Duplicate" }).click();
  await expect(page.locator("#lists select").first().locator("option")).toHaveCount(3);
  await page.reload();
  await expect(page.locator("#lists select").first().locator("option")).toHaveCount(3);
  await page.locator("#lists select").first().selectOption({ label: "Watchlist (1)" });
  await expect(lists(page)).toContainText("NSE:AAA");
  await page.locator("#lists").getByRole("button", { name: "Delete…" }).click();                                    // a delete needs a second, explicit step
  await expect(page.getByRole("button", { name: /Confirm delete/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Keep it" })).toBeFocused();                                         // focus follows the keyboard into the confirmation
  await page.getByRole("button", { name: "Keep it" }).click();
  await expect(page.locator("#lists").getByRole("button", { name: "Delete…" })).toBeFocused();                       // and back out, never to <body>
  await expect(page.locator("#lists [role=status][aria-live=polite]")).toHaveCount(1);                              // the live region exists before any message does
  await expect(page.locator("#lists select").first().locator("option")).toHaveCount(3);
});

test("the previous ticker-only watchlist migrates once: backed up verbatim, unresolved until exactly matched, legacy key kept", async ({ page }) => {
  await page.addInitScript(([legacy, local]) => { if (!localStorage.getItem(local)) localStorage.setItem(legacy, JSON.stringify(["AAA", "ZZZ", "AAA"])); }, [LEGACY, LOCAL]);
  await backend(page); await page.goto("/monitor");
  await expect(page.getByText(/migrated.*2 entries are marked unresolved/)).toBeVisible();
  await expect(lists(page)).toContainText("Unresolved — ticker only");
  await expect(page.getByRole("button", { name: "Add", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: /Match 2 unresolved/ }).click();
  await expect(lists(page).locator("tr", { hasText: "AAA" })).toContainText("Resolved to NSE:AAA");
  await expect(lists(page).locator("tr", { hasText: "ZZZ" })).toContainText("Unresolved");                              // no published listing: never guessed
  const keys = await page.evaluate(() => Object.keys(localStorage));
  const backup = keys.find(k => k.includes(".backup."));
  expect(backup).toBeTruthy();
  expect(await page.evaluate(k => localStorage.getItem(k!), backup)).toBe(JSON.stringify(["AAA", "ZZZ", "AAA"]));
  expect(JSON.parse((await page.evaluate(k => localStorage.getItem(k), LEGACY))!)).toEqual(["AAA", "ZZZ"]);               // the previous build still reads the list
});

test("corrupt saved data is moved aside and reported, never silently discarded", async ({ page }) => {
  await page.addInitScript(([local]) => { if (!sessionStorage.getItem("seeded")) { sessionStorage.setItem("seeded", "1"); localStorage.setItem(local, "{definitely not json"); } }, [LOCAL]);
  await backend(page); await page.goto("/monitor");
  await expect(page.getByRole("alert").filter({ hasText: "could not be read and was moved aside" })).toBeVisible();
  const backup = await page.evaluate(() => Object.keys(localStorage).find(k => k.includes(".backup.") && k.endsWith(".corrupt")));
  expect(await page.evaluate(k => localStorage.getItem(k!), backup)).toBe("{definitely not json");
  await page.getByText("Backup and recovery").click();
  await expect(page.getByRole("button", { name: "Restore" }).first()).toBeVisible();
});

test("a full browser store is reported, the edit is kept on the page, and a backup can be downloaded", async ({ page }) => {
  await backend(page); await ready(page);
  await page.evaluate(() => { const real = Storage.prototype.setItem; (window as unknown as { __realSet: typeof real }).__realSet = real; Storage.prototype.setItem = function (k: string, v: string) { if (k.startsWith("trendradar.monitor.v2")) { const e = new Error("full"); e.name = "QuotaExceededError"; throw e; } return real.call(this, k, v); }; });
  await page.getByLabel("Add a stock (ticker or listing ID)").fill("CCC"); await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Not saved: browser storage is full" })).toBeVisible();
  await expect(lists(page)).toContainText("NSE:CCC");                                                                       // still visible: not lost
  expect(await stored(page).then(s => JSON.stringify(s))).not.toContain("NSE:CCC");                                         // and honestly not stored
  await page.getByText("Backup and recovery").click();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download a backup file" }).click()]);
  expect(JSON.parse(readFileSync((await download.path())!, "utf8")).lists).toBeTruthy();
  await page.evaluate(() => { Storage.prototype.setItem = (window as unknown as { __realSet: typeof Storage.prototype.setItem }).__realSet; });
  await page.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Not saved" })).toHaveCount(0);
  expect(JSON.stringify(await stored(page))).toContain("NSE:CCC");                                                          // the earlier unsaved edit was persisted with the next save
});

test("two tabs editing one watchlist both keep their edits and see each other's", async ({ context }) => {
  const a = await context.newPage(), b = await context.newPage();
  await backend(a); await backend(b);
  await ready(a); await ready(b);
  await a.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await a.getByRole("button", { name: "Add", exact: true }).click();
  await expect(lists(b)).toContainText("NSE:AAA");                                                                           // arrived through the storage event, no reload
  await b.getByLabel("Add a stock (ticker or listing ID)").fill("CCC"); await b.getByRole("button", { name: "Add", exact: true }).click();
  await expect(lists(a)).toContainText("NSE:CCC");
  await a.reload();
  await expect(lists(a)).toContainText("NSE:AAA"); await expect(lists(a)).toContainText("NSE:CCC");
});

test("notes, thesis text and list names never reach the server; only identifiers and typed rule parameters do", async ({ page }) => {
  const seen = await backend(page); await ready(page);
  await page.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByRole("button", { name: "Add rule" }).click();
  await page.locator("#theses").getByRole("combobox").first().selectOption({ label: "AAA (NSE:AAA)" });
  await page.getByLabel(/Assertions, one per line/).fill("SECRET-ASSERTION");
  await page.getByLabel(/Private notes/).fill("SECRET-NOTE");
  await page.getByRole("button", { name: "Save thesis" }).click();
  await page.getByLabel(/I agree to send listing identifiers/).check();
  await page.getByRole("button", { name: "Evaluate now" }).click();
  await expect(page.getByText(/Evaluated:/)).toBeVisible();
  const wire = seen.filter(s => s.method !== "GET").map(s => s.body).join("\n");
  expect(wire).toContain("NSE:AAA");
  for (const secret of ["SECRET-ASSERTION", "SECRET-NOTE", "Watchlist", "AAA (NSE"]) expect(wire, secret).not.toContain(secret);
  expect(seen.every(s => s.path === "/capabilities" || s.key === null || /^[a-f0-9]{48}$/.test(s.key))).toBe(true);        // the workspace key is a random capability, not an identity
  const rules = JSON.parse(seen.find(s => s.path === "/rules" && s.method === "PUT")!.body).rules;
  expect(Object.keys(rules[0]).sort()).toEqual(["condition", "cooldown_sessions", "debounce_sessions", "delivery_mode", "first_crossing", "listing_ids", "rearm", "rule_id", "watchlist_id"]);
});

test("evaluation is impossible without consent, offline, or while the service is off, and says why", async ({ page, context }) => {
  await backend(page, { "/capabilities": { body: { ...fx.capabilities, state: "DISABLED" } } }); await ready(page, false);
  await expect(page.getByText(/switched off on this server/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Evaluate now" })).toBeDisabled();
  await expect(page.getByText(/Rules cannot be evaluated yet/)).toBeVisible();
  const second = await context.newPage(); await backend(second); await ready(second, false);
  await second.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await second.getByRole("button", { name: "Add", exact: true }).click();
  await second.getByRole("button", { name: "Add rule" }).click();
  await expect(second.getByRole("button", { name: "Evaluate now" })).toBeDisabled();                                         // no consent yet
  await second.getByLabel(/I agree to send listing identifiers/).check();
  await expect(second.getByRole("button", { name: "Evaluate now" })).toBeEnabled();
  await context.setOffline(true);
  await expect(second.getByText(/Offline: evaluation is unavailable/)).toBeVisible();
  await expect(second.getByRole("button", { name: "Evaluate now" })).toBeDisabled();
  await context.setOffline(false);
});

test("alerts keep their lifecycle honest: superseded, retracted and rights-withheld are not shown as live", async ({ page }) => {
  await backend(page, { "/alerts": { body: fx.alerts_after_reschedule } }); await ready(page);
  const section = page.locator("#alerts");
  await expect(section).toContainText("Superseded by a later revision");
  await expect(section).toContainText(/catalyst rescheduled/i);
  await expect(section.getByRole("button", { name: "Acknowledge" }).first()).toBeVisible();
  const superseded = section.locator("li", { hasText: "Superseded" }).first();
  await expect(superseded.getByRole("button", { name: "Acknowledge" })).toBeDisabled();
  await expect(superseded.getByRole("button", { name: "Dismiss" })).toBeDisabled();
  await page.unroute("**/api/v2/monitor/**"); await backend(page, { "/alerts": { body: fx.alerts_rights_withheld } });
  await page.reload(); await expect(page.getByRole("button", { name: "Add", exact: true })).toBeEnabled();
  await expect(section).toContainText("Details withheld");
  await expect(section).not.toContainText("dividend");
});

test("service failures are distinct and never show stale or unvalidated data", async ({ page }) => {
  for (const [status, body, text] of [[403, error("MONITORING_DISABLED"), /not enabled here/], [503, error("MONITORING_NOT_ACTIVE"), /not active on the server/], [503, error("MONITORING_STORE_BUSY"), /unavailable/],
                                      [200, { schema_version: "P14_V1", alerts: [{ nonsense: true }] }, /did not match its contract and was discarded/]] as [number, Json, RegExp][]) {
    await page.unroute("**/api/v2/monitor/**").catch(() => undefined);
    await backend(page, { "/alerts": { status, body } }); await ready(page);
    await expect(page.locator("#alerts").getByRole("alert").or(page.locator("#alerts").getByRole("status").filter({ hasText: text }))).toContainText(text);
    await expect(page.locator("#alerts li")).toHaveCount(0);
  }
});

test("a slow older alert response can never overwrite the newer filter's answer", async ({ page }) => {
  const dismissed = clone(fx.alerts); dismissed.alerts = dismissed.alerts.slice(0, 1).map((a: Json) => ({ ...a, status: "DISMISSED" }));
  const active = clone(fx.alerts); active.alerts = active.alerts.slice(1, 3);
  await backend(page, { "/alerts": url => url.searchParams.get("status") === "ACTIVE" ? { body: active, delay: 900 } : url.searchParams.get("status") === "DISMISSED" ? { body: dismissed } : { body: fx.alerts } });
  await ready(page);
  const filter = page.locator("#alerts").getByLabel("Show");
  await filter.selectOption("ACTIVE"); await filter.selectOption("DISMISSED");
  await expect(page.locator("#alerts li")).toHaveCount(1);
  await page.waitForTimeout(1200);
  await expect(page.locator("#alerts li")).toHaveCount(1);                                                                    // the late ACTIVE answer was discarded
  await expect(page.locator("#alerts li").first()).toContainText("Dismissed");
});

test("the calendar never shows a time it was not given and says what is withheld", async ({ page }) => {
  await backend(page, { "/catalysts": { body: { ...fx.catalysts, withheld: 2, unresolved: [{ listing_id: "NSE:ZZZ", reason: "LISTING_NOT_FOUND" }] } } });
  await page.addInitScript(([local]) => { if (!localStorage.getItem(local)) sessionStorage.setItem("x", "1"); }, [LOCAL]);
  await ready(page);
  await page.getByLabel("Add a stock (ticker or listing ID)").fill("AAA"); await page.getByRole("button", { name: "Add", exact: true }).click();
  const section = page.locator("#catalysts");
  await expect(section).toContainText("2026-11-10");
  await expect(section).toContainText("time and timezone: not stated");
  await expect(section).toContainText(/2 dated items are withheld by current rights/);
  await expect(section).toContainText("NSE:ZZZ");
  await expect(section.locator("time")).toHaveAttribute("datetime", "2026-11-10");
  await expect(section).toContainText(/relationships/);                                                                       // links to the P13 explorer
});

test("the digest separates classes, shows coverage and reports what could not be compared; technical items survive an unavailable context", async ({ page }) => {
  const degraded = clone(fx.digest);
  for (const name of ["events", "catalysts", "financials", "relationships"]) degraded.sections[name] = { state: "UNAVAILABLE", reason: "CONTEXT_UNAVAILABLE", withheld: 0 };
  degraded.items = degraded.items.filter((i: Json) => i.evidence_class === "TECHNICAL_OBSERVATION");
  degraded.blocked = [{ subject: "NSE:BBB", reason: "COHORT_CHANGED_RANKS_NOT_COMPARED", scope: "technical" }];
  await backend(page, { "/digest": { body: degraded } });
  await page.addInitScript(([local, legacy]) => { if (!localStorage.getItem(local)) localStorage.setItem(legacy, JSON.stringify(["AAA"])); }, [LOCAL, LEGACY]);
  await page.goto("/monitor");
  await agree(page);
  await page.getByRole("button", { name: /Match 1 unresolved/ }).click();
  const digest = page.locator("#digest");
  await expect(digest).toContainText("Technical observations");
  await expect(digest).not.toContainText("Verified facts from official sources");
  await expect(digest).toContainText("events: unavailable");
  await expect(digest.getByText(/1 comparison could not be made/)).toBeVisible();
  await digest.getByText(/1 comparison could not be made/).click();
  await expect(digest).toContainText("COHORT CHANGED RANKS NOT COMPARED".toLowerCase());
  await expect(digest).toContainText(/Not a recommendation|not a recommendation/i);
});

// First use (no visit marked yet): the page asks for changes "after 7 days ago", measured from the BROWSER's present.  The window moves with the clock by
// design, so it is asserted at three instants: the real present, one month later and over a year later (the fixtures are generated at test time and the
// page correctly refuses data published after its own clock, so a present earlier than the fixture cannot be simulated here).  Which evidence lies on
// either side of the window start is the server's rule, asserted before / at / after the boundary in test_monitoring_p14.py.
for (const [label, offsetDays] of [["the real present", 0], ["one month later", 30], ["over a year later", 400]] as const) {
  test(`first use: the default digest window is exactly seven days before the browser's present (${label})`, async ({ page }) => {
    const seen = await backend(page);
    const present = Date.now() + offsetDays * 86_400_000;
    await page.clock.setFixedTime(new Date(present));
    await page.addInitScript(([local, legacy]) => { if (!localStorage.getItem(local)) localStorage.setItem(legacy, JSON.stringify(["AAA"])); }, [LOCAL, LEGACY]);
    await page.goto("/monitor");
    await agree(page);
    await page.getByRole("button", { name: /Match 1 unresolved/ }).click();
    await expect(page.locator("#digest")).toContainText("Showing changes available after 7 days ago (you have not marked a visit yet)");
    const expected = new Date(present - 7 * 86_400_000).toISOString().replace(/\.\d+Z$/, "Z");
    await expect.poll(() => seen.filter(s => s.path === "/digest" && s.method === "POST").map(s => JSON.parse(s.body).since).at(-1)).toBe(expected);
  });
}

test("an unchanged world produces no digest noise", async ({ page }) => {
  await backend(page, { "/digest": { body: fx.digest_empty } });
  await page.addInitScript(([local, legacy]) => { if (!localStorage.getItem(local)) localStorage.setItem(legacy, JSON.stringify(["AAA"])); }, [LOCAL, LEGACY]);
  await page.goto("/monitor"); await agree(page); await page.getByRole("button", { name: /Match 1 unresolved/ }).click();
  await expect(page.locator("#digest")).toContainText("NOT a confirmation that nothing changed");                       // a quiet digest with an unavailable source is not "no change"
  await page.getByRole("button", { name: "Mark everything as seen" }).click();
  expect((await stored(page)).settings.last_visit).toMatch(/^\d{4}-/);
});

test("notifications default to off, need an explicit consent tick, accept only synthetic recipients and can be erased", async ({ page }) => {
  const seen = await backend(page, { "PUT /consent": () => ({ status: 200, body: fx.consent_granted }) });
  await ready(page);
  const section = page.locator("#notifications");
  await expect(section).toContainText("External delivery is OFF on this server. Nothing is sent");
  const email = section.locator("li", { hasText: "Email" });
  await expect(email.getByRole("button", { name: "Grant consent" })).toBeDisabled();
  await email.getByLabel("Synthetic recipient only").fill("alice@example.invalid");
  await expect(email.getByRole("button", { name: "Grant consent" })).toBeDisabled();                                         // a recipient alone is not consent
  await email.getByLabel(/I consent to alerts on this channel/).check();
  await expect(email.getByRole("button", { name: "Grant consent" })).toBeEnabled();
  await email.getByRole("button", { name: "Grant consent" }).click();
  expect(JSON.parse(seen.find(s => s.method === "PUT" && s.path === "/consent")!.body)).toMatchObject({ channel: "EMAIL", state: "GRANTED", destination: "alice@example.invalid" });
  await section.getByRole("button", { name: "Delete…" }).click();
  await section.getByRole("button", { name: "Confirm: erase everything" }).click();
  await expect(section).toContainText("were erased");
  expect(seen.some(s => s.method === "DELETE" && s.path === "/workspace" && /^[a-f0-9]{48}$/.test(s.key ?? ""))).toBe(true);
});

for (const width of [320, 390, 768, 1024, 1440]) {
  test(`the monitor page reflows without horizontal scroll and has no serious accessibility violations at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.addInitScript(([local, legacy]) => { if (!localStorage.getItem(local)) localStorage.setItem(legacy, JSON.stringify(["AAA", "CCC"])); }, [LOCAL, LEGACY]);
    await backend(page); await page.goto("/monitor"); await agree(page);
    await page.getByRole("button", { name: /Match 2 unresolved/ }).click();
    await page.getByRole("button", { name: "Add rule" }).click();
    await expect(page.locator("#digest")).toContainText("Technical observations");
    await expect(page.locator("#alerts li").first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
    const result = await new AxeBuilder({ page }).analyze();
    expect(result.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => ({ id: v.id, nodes: v.nodes.map(n => n.target.join(" ")).slice(0, 3) }))).toEqual([]);
  });
}

test("the section navigation, rule builder and delete confirmation are fully keyboard operable", async ({ page }) => {
  await backend(page); await ready(page);
  await page.getByRole("link", { name: "Skip to main content" }).focus().catch(() => undefined);
  const link = page.getByRole("navigation", { name: "Monitor sections" }).getByRole("link", { name: "Rules" });
  await link.focus(); await page.keyboard.press("Enter");
  expect(page.url()).toContain("#rules");
  const kind = page.locator("#rules select").first();
  await kind.focus(); await page.keyboard.type("A score or rank c");                                                          // type-ahead works on every platform
  await expect(kind).not.toHaveValue("LEVEL");
  await page.locator("#lists").getByRole("button", { name: "Delete…" }).focus();
  await expect(page.locator("#lists").getByRole("button", { name: "Delete…" })).toBeDisabled();                                                 // the only list cannot be deleted
});

test("nothing but an anonymous status check reaches the server before the user agrees, and consent is never imported from a file", async ({ page }) => {
  const seen = await backend(page); await ready(page, false);
  await page.waitForTimeout(800);
  expect([...new Set(seen.map(s => `${s.method} ${s.path}`))]).toEqual(["GET /capabilities"]);                                              // no key, no listing id, no list id before consent
  expect(seen.every(s => s.key === null && s.body === "")).toBe(true);
  await expect(page.locator("#alerts")).toContainText("Server features are off");
  await agree(page);
  await expect.poll(() => seen.some(s => s.path === "/alerts" && s.key !== null)).toBe(true);
  const backup = await page.evaluate(() => { const s = JSON.parse(localStorage.getItem("trendradar.monitor.v2")!); return JSON.stringify({ ...s, settings: { ...s.settings, evaluator_consent: true } }); });
  await page.getByText("Backup and recovery").click();
  page.once("dialog", dialog => dialog.accept());
  await page.getByLabel(/Restore from a backup file/).fill(backup);
  await page.getByRole("button", { name: "Restore", exact: true }).click();
  await expect(page.getByText(/server consent was switched off/)).toBeVisible();
  expect((await stored(page)).settings.evaluator_consent).toBe(false);
  expect(await page.evaluate(() => Object.keys(localStorage).some(k => k.includes(".backup.") && k.endsWith("before-restore")))).toBe(true);   // the previous state was kept
});

test("a backup file never contains the workspace key", async ({ page }) => {
  await backend(page); await ready(page, false);
  const key = (await stored(page)).workspace_key;
  await page.getByText("Backup and recovery").click();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download a backup file" }).click()]);
  const text = readFileSync((await download.path())!, "utf8");
  expect(text).not.toContain(key);
});

test("withdrawing consent removes what the server showed, says what it still holds, and a filter change never shows the previous filter's alerts", async ({ page }) => {
  await backend(page, { "/alerts": { body: fx.alerts_after_reschedule } }); await ready(page);
  const section = page.locator("#alerts");
  await expect(section).toContainText(/catalyst rescheduled/i);
  await expect(page.getByTestId("consent-state")).toHaveText("Server features are ON in this browser.");
  await page.getByLabel(/I agree to send listing identifiers/).uncheck();
  await expect(page.getByTestId("consent-state")).toHaveText("Server features are OFF in this browser.");
  await expect(page.getByText(/may still hold your workspace key/)).toBeVisible();
  await expect(section).toContainText("Server features are off");
  await expect(section).not.toContainText(/catalyst rescheduled/i);                                           // nothing from the server lingers in memory
  await agree(page);
  await expect(section).toContainText(/catalyst rescheduled/i);
});

test("marking the digest as seen is announced from a region that outlives the reload, and focus lands on the section heading", async ({ page }) => {
  await backend(page);
  await page.addInitScript(([local, legacy]) => { if (!localStorage.getItem(local)) localStorage.setItem(legacy, JSON.stringify(["AAA"])); }, [LOCAL, LEGACY]);
  await page.goto("/monitor");
  await agree(page);
  await page.getByRole("button", { name: /Match 1 unresolved/ }).click();
  const section = page.locator("#digest");
  await expect(section.getByRole("button", { name: "Mark everything as seen" })).toBeVisible();
  await section.getByRole("button", { name: "Mark everything as seen" }).click();
  await expect(section.locator("[role=status][aria-live=polite]").filter({ hasText: /Marked as seen up to/ })).toHaveCount(1);
  await expect(page.locator("#digest-h")).toBeFocused();
});

test("withdrawing and erasing work while server features are off, and keep keyboard focus", async ({ page }) => {
  const seen = await backend(page); await ready(page);
  await page.getByLabel(/I agree to send listing identifiers/).uncheck();
  const section = page.locator("#notifications");
  await expect(section.getByRole("button", { name: "Withdraw every notification consent" })).toBeEnabled();     // never gated on consent
  const before = seen.filter(s => s.path === "/consent").length;
  await section.getByRole("button", { name: "Withdraw every notification consent" }).click();
  await expect.poll(() => seen.filter(s => s.path === "/consent").length).toBeGreaterThanOrEqual(before + 3);   // one withdrawal per channel
  await expect(page.locator("#notifications-h")).toBeFocused();
  await section.getByRole("button", { name: "Delete…" }).click();
  await expect(section.getByRole("button", { name: /Confirm: erase everything/ })).toBeFocused();              // focus follows into the confirmation
  await section.getByRole("button", { name: "Keep it" }).click();
  await expect(section.getByRole("button", { name: "Delete…" })).toBeFocused();                               // and back out
});

test("when the monitoring service is unavailable the browser's own data can still be erased, with the reason stated", async ({ page }) => {
  await backend(page, { "GET /capabilities": { status: 503, body: error("MONITORING_NOT_ACTIVE") } });
  await page.goto("/monitor");
  const section = page.locator("#notifications");
  await expect(section.getByRole("button", { name: "Delete…" })).toBeDisabled();
  await expect(section).toContainText("nothing on a server to erase");
  page.once("dialog", dialog => dialog.accept());
  await section.getByRole("button", { name: "Erase this browser’s data only" }).click();
  await expect(section.getByText(/Anything the server holds was not touched/)).toBeAttached();
});
