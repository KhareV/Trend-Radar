import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
// Actual financial success payloads are captured from the real P17 backend.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
test.setTimeout(180000);
let fx: Json;
test.beforeAll(() => { fx = JSON.parse(readFileSync(process.env.TR_P17_BROWSER_FIXTURE!, "utf8")); });
async function backend(page: Page, options: { existing?: string; error?: number; malformed?: boolean } = {}) {
  const seen: { method: string; path: string; body: Json }[] = []; let current = options.existing ? fx[options.existing] : null;
  await page.route("**/api/v2/event-studies/**", async route => {
    const req = route.request(), u = new URL(req.url()), path = u.pathname.replace("/api/v2/event-studies", ""); let body: Json = null; try { body = req.postDataJSON(); } catch {}
    seen.push({ method: req.method(), path, body });
    const reply = (body: unknown, status = 200, contentType = "application/json") => route.fulfill({ status, contentType, body: typeof body === "string" && contentType !== "application/json" ? body : JSON.stringify(body) });
    if (options.error) return reply({ detail: { code: options.error === 403 ? "RIGHTS_BLOCKED" : "EVENT_STUDIES_UNAVAILABLE" } }, options.error);
    if (options.malformed) return reply({ schema_version: "P17_V1", state: "HACK", extra: true });
    if (path === "/capabilities") return reply(fx.capabilities);
    if (path === "/studies" && req.method() === "GET") return reply({ schema_version: "P17_V1", studies: current ? [{ study_id: current.study_id, title: current.spec.title, state: current.state }] : [] });
    if (path === "/studies" && req.method() === "POST") { current = fx.registered; return reply(current); }
    for (const [suffix, stage] of [["lock", "locked"], ["search", "searched"], ["test", "tested"]]) if (path.endsWith("/" + suffix)) { current = fx[stage]; return reply(current); }
    if (path.endsWith("/reproduce")) return reply(body.target === "TEST" ? fx.reproduce_test : fx.reproduce_trial);
    if (path.endsWith("/export")) return u.searchParams.get("format") === "csv" ? reply(fx.export_csv, 200, "text/csv") : reply(fx.export_json);
    return reply(current);
  }); return seen;
}
async function open(page: Page) { await page.goto("/event-studies"); await expect(page.getByRole("heading", { name: "Event studies", exact: true })).toBeVisible(); await expect(page.getByRole("button", { name: "Register study", exact: true })).toBeEnabled(); }
async function existing(page: Page, stage = "tested") { const seen = await backend(page, { existing: stage }); await open(page); await page.locator("#event-open select").selectOption(fx[stage].study_id); await page.getByRole("button", { name: "Open study", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText(stage === "tested" ? "Test evaluated" : fx[stage].state.replaceAll("_", " ").toLowerCase(), { ignoreCase: true }); return seen; }
async function workflow(page: Page) { await page.getByRole("button", { name: "Register study", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText("Registered"); await page.getByRole("button", { name: "Lock manifest", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText("Locked"); await page.getByRole("button", { name: "Run search", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText("Selected test pending"); }

test("empty synthetic state makes only capabilities/list reads and writes no browser cache", async ({ page }) => { const seen = await backend(page); await open(page); expect(seen.every(s => s.method === "GET")).toBe(true); await expect(page.getByText(/SYNTHETIC EXAMPLE/)).toBeVisible(); expect(await page.evaluate(() => sessionStorage.length)).toBe(0); });
test("complete registration, locking, search, confirmed single-use test, reproduction and exports", async ({ page }) => { const seen = await backend(page); await open(page); await workflow(page); await page.getByRole("button", { name: "Run held-out test", exact: true }).click(); await expect(page.getByRole("dialog")).toBeVisible(); await page.getByRole("button", { name: "Evaluate once", exact: true }).click(); await expect(page.getByTestId("event-state")).toContainText("Test evaluated"); expect(seen.find(s => s.path.endsWith("/test"))?.body).toEqual({ confirm_single_use: true }); await expect(page.getByRole("button", { name: "Run held-out test", exact: true })).toBeDisabled(); await page.getByRole("button", { name: "Reproduce held-out test", exact: true }).click(); await expect(page.locator("#event-manifest")).toContainText("Recomputed hash"); for (const name of ["Export JSON", "Export CSV"]) { const download = page.waitForEvent("download"); await page.getByRole("button", { name, exact: true }).click(); expect((await download).suggestedFilename()).toContain(fx.tested.study_id); } });
test("confirmation cancel and Escape preserve untouched test and restore keyboard focus", async ({ page }) => { const seen = await backend(page); await open(page); await workflow(page); const b = page.getByRole("button", { name: "Run held-out test", exact: true }); await b.click(); await expect(page.getByRole("button", { name: "Cancel", exact: true })).toBeFocused(); await page.keyboard.press("Escape"); await expect(page.getByRole("dialog")).not.toBeVisible(); await expect(b).toBeFocused(); expect(seen.some(s => s.path.endsWith("/test"))).toBe(false); });
for (const width of [390, 768, 1024, 1440]) test(`complete result reflows at ${width}px and exposes full chart tables`, async ({ page }) => { await page.setViewportSize({ width, height: 900 }); await existing(page); await page.screenshot({ path: `/tmp/p17-ui-${width}.png` }); expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true); await expect(page.locator("#event-cohort")).toContainText("primary evidence"); await expect(page.locator("#event-selection")).toContainText("Multiple testing"); const figures = page.locator("#event-Held-out-test figure"); if (await figures.count()) { await figures.first().locator("summary").click(); await expect(figures.first().getByRole("table")).toBeVisible(); } });
test("preregistration form and evaluated report pass automated axe checks", async ({ page }) => { await existing(page); expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]); });
for (const status of [403, 409, 422, 429, 500, 503]) test(`server ${status} shows explicit failure and disables registration`, async ({ page }) => { await backend(page, { error: status }); await page.goto("/event-studies"); await expect(page.getByRole("alert").filter({ hasText: /rights|permit|enabled|allowed|rejected|busy|unavailable/i }).first()).toBeVisible(); await expect(page.getByRole("button", { name: "Register study" })).toHaveCount(0); });
test("malformed payload is discarded", async ({ page }) => { await backend(page, { malformed: true }); await page.goto("/event-studies"); await expect(page.getByRole("alert").filter({ hasText: /contract/ }).first()).toBeVisible(); await expect(page.getByText("HACK", { exact: true })).toHaveCount(0); });
test("offline state prevents new mutations and advertises freshness limits", async ({ page, context }) => { await existing(page); await context.setOffline(true); await expect(page.getByText(/Offline: results/)).toBeVisible(); await expect(page.getByRole("button", { name: "Export JSON", exact: true })).toHaveCount(0); });
test("exact identity evidence links use local stock route, without source URLs", async ({ page }) => { await existing(page); await page.locator("#event-cohort > details > summary").click(); const links = page.locator("#event-cohort a"); expect(await links.count()).toBeGreaterThan(0); for (const a of await links.all()) expect(await a.getAttribute("href")).toMatch(/^\/stock\//); });
test("invalidated withheld results disable execution and exports", async ({ page }) => {
  await existing(page, "invalidated"); await expect(page.getByText(/INVALIDATED or rights blocked/)).toBeVisible(); await expect(page.getByRole("button", { name: "Run search", exact: true })).toBeDisabled(); await expect(page.locator("#event-cohort")).toHaveCount(0); await expect(page.getByRole("button", { name: "Export JSON", exact: true })).toHaveCount(0);
});
test("source strings remain literal text nodes", async ({ page }) => {
  const source = JSON.parse(JSON.stringify(fx.tested)); source.limitations.push('<img src=x onerror="window.p17Injected=true">'); fx.source = source; await existing(page, "source"); await expect(page.locator("#event-spec")).toContainText("<img src=x"); expect(await page.locator("#event-spec img").count()).toBe(0);
});

test("empty real cohort has explicit sample absence and disables locking", async ({ page }) => { await existing(page, "empty"); await expect(page.getByText(/No eligible event sample/)).toBeVisible(); await expect(page.getByRole("button", { name: "Lock manifest", exact: true })).toBeDisabled(); });


test("prior-exposed real API state warns and prevents reopening the test", async ({ page }) => {
  await existing(page, "prior_exposed");
  await expect(page.getByText(/Previously exposed or reserved held-out window/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Run held-out test", exact: true })).toBeDisabled();
});
test("real failed evaluation is prominent and its single use remains consumed", async ({ page }) => {
  await existing(page, "failed");
  await expect(page.getByText(/Held-out evaluation FAILED/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Run held-out test", exact: true })).toBeDisabled();
});
test("availability revocation withholds old results rather than leaving VALID evidence", async ({ page }) => {
  await existing(page);
  await page.route("**/api/v2/event-studies/capabilities", route => route.fulfill({ status:403, contentType:"application/json", body:JSON.stringify({detail:{code:"EVIDENCE_RIGHTS_BLOCKED"}}) }));
  await page.getByRole("button", { name:"Refresh availability", exact:true }).click();
  await expect(page.getByText(/STALE \/ UNVERIFIED/)).toBeVisible();
  await expect(page.getByRole("alert").filter({hasText:/Current event evidence rights are blocked/})).toBeVisible();
  await expect(page.locator("#event-cohort")).toHaveCount(0);
  await expect(page.locator("#event-Held-out-test")).toHaveCount(0);
  await expect(page.getByRole("button", {name:"Export JSON",exact:true})).toHaveCount(0);
});
test("reconnect revalidates current study before revealing old results", async ({ page,context }) => {
  await existing(page);
  await context.setOffline(true);
  await expect(page.locator("#event-cohort")).toHaveCount(0);
  await page.route("**/api/v2/event-studies/studies/"+fx.tested.study_id, route => route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(fx.invalidated)}));
  await context.setOffline(false);
  await expect(page.getByText(/INVALIDATED or rights blocked/)).toBeVisible();
  await expect(page.locator("#event-cohort")).toHaveCount(0);
});

test("partial observations stay undefined and carry an adjacent coverage warning", async ({ page }) => {
  // Fault-inject missing observations into a real API payload; no financial
  // success values are authored or substituted for backend calculations.
  const partial = JSON.parse(JSON.stringify(fx.tested));
  const event = partial.test.events.find((e: Json) => e.rows?.length);
  expect(event).toBeTruthy();
  event.state = "PARTIAL"; event.car = null;
  event.rows.at(-1).abnormal_return = null; event.rows.at(-1).car = null;
  event.rows.at(-1).state = "UNDEFINED"; event.rows.at(-1).reason = "BENCHMARK_SESSION_MISSING";
  partial.test.events = [event]; partial.test.aggregate.mean_car = null;
  partial.test.aggregate.n_events = 0; partial.test.aggregate.n_clusters = 0;
  fx.partial = partial;
  await existing(page, "partial");
  await expect(page.locator("#event-Held-out-test")).toContainText("full-window CAR is unavailable");
  const figure = page.locator("#event-Held-out-test figure").first();
  await figure.locator("summary").click();
  await expect(figure.getByRole("table")).toContainText("undefined");
});
