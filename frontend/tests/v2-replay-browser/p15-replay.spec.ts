import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json, root = "";
test.beforeAll(() => {
  root = mkdtempSync(join(tmpdir(), "tr-p15-browser-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_replay_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "pipe" });
  fx = JSON.parse(readFileSync(join(root, "p15.json"), "utf8"));
});
test.afterAll(() => { if (root) rmSync(root, { recursive: true, force: true }); });
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const error = (code: string) => ({ detail: { schema_version: "P15_V1", code } });

interface Seen { path: string; method: string; body: Json; search: string }
type Override = { status?: number; body: unknown; delay?: number } | ((body: Json) => { status?: number; body: unknown } | undefined);
async function backend(page: Page, overrides: Record<string, Override> = {}) {
  const seen: Seen[] = [];
  await page.route("**/api/v2/replay/**", async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname.replace("/api/v2/replay", "");
    let body: Json = null; try { body = request.postData() ? JSON.parse(request.postData()!) : null; } catch { body = null; }
    seen.push({ path, method: request.method(), body, search: url.search });
    const override = overrides[`${request.method()} ${path}`] ?? overrides[path];
    if (override) {
      const out = typeof override === "function" ? override(body) : override;
      if (out) { if ("delay" in out && out.delay) await new Promise(r => setTimeout(r, out.delay as number)); return json(route, out.body, out.status ?? 200); }
    }
    if (request.method() === "GET" && path === "/capabilities") return json(route, fx.capabilities);
    if (request.method() === "GET" && /^\/datasets\/ds_[0-9a-f]{24}\/verify$/.test(path)) return json(route, fx.verify_ok);
    if (request.method() === "POST" && path === "/replay") return json(route, body?.method_id === "legacy_v1" ? fx.replay_saved : body?.outcome_horizon ? fx.replay_recompute : fx.replay_recompute_plain);
    return json(route, error("NOT_MOCKED"), 404);
  });
  return seen;
}
async function ask(page: Page, opts: { date?: string; time?: string } = {}) {
  await page.getByLabel("Decision date (India)").fill(opts.date ?? fx.dates.decision_date);
  await page.getByLabel("Time (India Standard Time)").fill(opts.time ?? "16:30");
}
const open = async (page: Page) => { await page.goto("/replay"); await expect(page.getByRole("heading", { name: "Historical replay", exact: true })).toBeVisible(); await expect(page.locator("#archive")).toContainText("immutable dataset"); };
const run = (page: Page) => page.getByRole("button", { name: "Replay this moment" }).click();

test("opening the page asks only for the archive status and sends nothing about any moment", async ({ page }) => {
  const seen = await backend(page); await open(page);
  expect([...new Set(seen.map(s => `${s.method} ${s.path}`))]).toEqual(["GET /capabilities"]);          // (the dev server may run an effect twice)
  await expect(page.locator("#archive")).toContainText("empirical use blocked (no licensed historical source)");
  await expect(page.locator("#archive")).toContainText("synthetic weekday only");
  await expect(page.getByText("Nothing has been replayed yet")).toBeVisible();
});

test("an India date and time become the exact UTC instant that is sent, and focus lands on the result", async ({ page }) => {
  const seen = await backend(page); await open(page);
  await ask(page);
  await expect(page.getByTestId("utc-out")).toHaveText(fx.dates.decision_utc.replace("Z", ".000Z"));            // 16:30 IST = 11:00 UTC
  await run(page);
  await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  const sent = seen.find(s => s.path === "/replay")!;
  expect(sent.body).toEqual({ as_of_utc: fx.dates.decision_utc.replace("Z", ".000Z"), universe_id: "U_FIXTURE", method_id: "pit_core_v1", include_financials: false });
  await expect(page.getByTestId("validity")).toContainText("synthetic fixture only");
  await expect(page.getByTestId("validity")).toContainText("Empirical use: blocked");
  await expect(page.getByText(/No survivorship-bias-free, empirically validated or forecasting claim/)).toBeVisible();
  await expect(page.getByText("Replay complete: synthetic fixture only.")).toBeAttached();
});

test("factor inputs show states instead of neutral numbers, ranks come from the cohort, and the five clocks are stated", async ({ page }) => {
  await backend(page); await open(page); await ask(page); await run(page);
  const table = page.getByRole("region", { name: "Factor table" });
  await expect(table).toContainText("lst_del");
  const ipo = table.locator("tr", { hasText: "lst_ipo" });
  await expect(ipo).toContainText("insufficient history");
  await expect(ipo).toContainText("not ranked");
  await expect(ipo).not.toContainText(/\b0\.0+\b/);                                                          // no neutral 0 or 50 stands in for a missing value
  const del = table.locator("tr", { hasText: "lst_del" });
  await expect(del).toContainText("#1 of 6");                                                                // highest growth rate in the fixture
  await expect(page.getByRole("region", { name: "Clocks", exact: true })).toContainText("Research cutoff (UTC)");
  await expect(page.getByRole("region", { name: "Clocks", exact: true })).toContainText("holidays are not verified");
  await expect(page.locator("#universe")).toContainText("lst_del");
  await expect(page.locator("#universe")).not.toContainText("lst_late");                                      // learned after the cutoff
  await expect(page.locator("#universe")).toContainText("not members at that time, and why");
});

test("a realized outcome is a separate labelled section and the survivorship notice is plain", async ({ page }) => {
  const seen = await backend(page); await open(page); await ask(page);
  await page.getByLabel(/Realized outcome horizon/).fill("5");
  await page.getByLabel(/Include financial vintages/).check();
  await run(page);
  expect(seen.find(s => s.path === "/replay")!.body).toMatchObject({ outcome_horizon: 5, include_financials: true });
  const outcome = page.locator("#outcome");
  await expect(outcome).toContainText("Realized after the decision");
  await expect(outcome).toContainText("never an input");
  await expect(outcome.locator("tr", { hasText: "lst_aaa" })).toContainText("0.50%");
  await expect(page.locator("#financials")).toContainText("Revenue 2024-12-31: 100");
  await expect(page.locator("#provenance")).toContainText("No survivorship");
  await expect(page.locator("#provenance")).toContainText("delisted after this date");
});

test("a saved scan generation is shown as stored, not recomputed", async ({ page }) => {
  const seen = await backend(page); await open(page); await ask(page);
  await page.getByLabel(/Show the saved scan generation/).check();
  await run(page);
  expect(seen.find(s => s.path === "/replay")!.body.method_id).toBe("legacy_v1");
  await expect(page.locator("#saved")).toContainText("not recomputed");
  await expect(page.locator("#saved")).toContainText("VENDOR_ADJUSTED/UNKNOWN_VINTAGE");
  await expect(page.getByRole("region", { name: "Saved observations" })).toContainText("lst_aaa");
  await expect(page.locator("#factors")).toHaveCount(0);
});

test("an unreproducible moment shows nothing and says why, instead of approximating", async ({ page }) => {
  await backend(page, { "POST /replay": { body: fx.replay_unreproducible } }); await open(page); await ask(page); await run(page);
  await expect(page.getByTestId("validity")).toContainText("unreproducible");
  await expect(page.getByText(/does not approximate it from today’s data/)).toBeVisible();
  await expect(page.getByText("Why nothing could be reconstructed")).toBeVisible();
  await expect(page.locator("#factors, #universe, #saved")).toHaveCount(0);
});

test("a saved generation that was not yet published is reported as such", async ({ page }) => {
  await backend(page, { "POST /replay": { body: fx.replay_saved_missing } }); await open(page); await ask(page);
  await page.getByLabel(/Show the saved scan generation/).check(); await run(page);
  await expect(page.getByTestId("validity")).toContainText("unreproducible");
  await expect(page.getByText(/no saved generation at as of/i)).toBeVisible();
});

test("rights-blocked and corrupt archives show no data", async ({ page }) => {
  for (const [key, label, text] of [["replay_rights_blocked", "rights blocked", /right to use this historical data is not in force/], ["replay_corrupt", "archive corrupt", /failed its integrity check/]] as const) {
    await page.unroute("**/api/v2/replay/**").catch(() => undefined);
    await backend(page, { "POST /replay": { body: fx[key] } }); await open(page); await ask(page); await run(page);
    await expect(page.getByTestId("validity")).toContainText(label);
    await expect(page.getByText(text)).toBeVisible();
    await expect(page.getByRole("region", { name: "Factor table" })).toHaveCount(0);
  }
});

test("licensed, complete inputs are described as permitted by rights but never validated", async ({ page }) => {
  await backend(page, { "POST /replay": { body: fx.replay_licensed_valid } }); await open(page); await ask(page); await run(page);
  await expect(page.getByTestId("validity")).toContainText("valid pit replay");
  await expect(page.getByTestId("validity")).toContainText("permitted by rights, not validated");
  await expect(page.getByText(/not a validation of any method and not a forecast/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Clocks", exact: true })).not.toContainText("holidays are not verified");
});

test("server failures are named truthfully and nothing stale is shown", async ({ page }) => {
  const cases: [Override, RegExp][] = [
    [{ status: 422, body: error("NAIVE_INSTANT") }, /has no timezone/], [{ status: 422, body: error("AS_OF_AFTER_ARCHIVE_TIME") }, /after the archive time/], [{ status: 503, body: error("ARCHIVE_NOT_ACTIVE") }, /archive is not active/],
    [{ status: 403, body: error("REPLAY_DISABLED") }, /not enabled on this server/], [{ status: 500, body: "oops" }, /replay service is unavailable/], [{ body: { schema_version: "P15_REPLAY_V1", nonsense: true } }, /did not match its contract/],
  ];
  for (const [override, text] of cases) {
    await page.unroute("**/api/v2/replay/**").catch(() => undefined);
    await backend(page, { "POST /replay": override }); await open(page); await ask(page); await run(page);
    await expect(page.locator("#ask [role=alert], main [role=alert]").first()).toContainText(text);
    await expect(page.locator("#result-h")).toHaveCount(0);
  }
});

test("the archive being unreachable or empty disables the form with a reason", async ({ page }) => {
  await backend(page, { "GET /capabilities": { status: 503, body: error("ARCHIVE_NOT_ACTIVE") } });
  await page.goto("/replay");
  await expect(page.locator("#archive").getByRole("alert")).toContainText(/archive is not active/);
  await expect(page.getByRole("button", { name: "Replay this moment" })).toBeDisabled();
  await page.unroute("**/api/v2/replay/**");
  const empty = clone(fx.capabilities); empty.datasets = []; empty.coverage = { sessions: null, universes: [] };
  await backend(page, { "GET /capabilities": { body: empty } });
  await page.goto("/replay");
  await expect(page.getByText("The archive is empty. Nothing can be replayed.")).toBeVisible();
});

test("offline: the form says it needs the server and never sends", async ({ page, context }) => {
  const seen = await backend(page); await open(page); await ask(page);
  await context.setOffline(true);
  await expect(page.getByRole("button", { name: "Replay this moment" })).toBeDisabled();
  await expect(page.getByText("Offline: the replay needs the server.")).toBeVisible();
  expect(seen.filter(s => s.path === "/replay")).toHaveLength(0);
  await context.setOffline(false);
});

test("the form refuses bad input before it sends anything", async ({ page }) => {
  const seen = await backend(page); await open(page);
  await run(page);
  await expect(page.locator("#ask [role=alert]")).toContainText("Enter a valid date and time.");
  await ask(page);
  await page.getByLabel(/Realized outcome horizon/).fill("999");
  await run(page);
  await expect(page.locator("#ask [role=alert]")).toContainText("from 1 to 252");
  await page.getByLabel(/Realized outcome horizon/).fill("");
  await page.getByLabel(/Use the archive as it stood/).check();
  await run(page);
  await expect(page.locator("#ask [role=alert]")).toContainText("earlier archive state");
  expect(seen.filter(s => s.path === "/replay")).toHaveLength(0);
  await page.getByLabel("Archive date (India)").fill(fx.dates.decision_date);
  await run(page);
  expect(seen.find(s => s.path === "/replay")!.body.archive_as_of).toMatch(/T18:29:00.000Z$/);               // 23:59 IST
});

test("dataset integrity checks report success and failure and move no data", async ({ page }) => {
  const priceBars = fx.capabilities.datasets.find((d: Json) => d.kind === "PRICE_BARS" && d.vintage === "bars-v1").dataset_id;
  const seen = await backend(page);
  await open(page);
  await page.getByRole("button", { name: /^Verify price bars bars-v1/ }).click();
  await expect(page.getByText(/every partition matches its recorded hash/)).toBeAttached();
  expect(seen.every(s => s.method === "GET" || s.path === "/replay")).toBe(true);
  await page.unroute("**/api/v2/replay/**");
  await backend(page, { [`GET /datasets/${priceBars}/verify`]: { body: fx.verify_corrupt } });
  await page.reload();
  await expect(page.locator("#archive")).toContainText("immutable dataset");
  await page.getByRole("button", { name: /^Verify price bars bars-v1/ }).click();
  await expect(page.getByText(/FAILED/)).toBeAttached();
});

test("keyboard only: the whole flow is reachable and the result is announced", async ({ page }) => {
  await backend(page); await open(page);
  await page.getByLabel("Decision date (India)").focus();
  await page.keyboard.type(fx.dates.decision_date.split("-").reverse().join(""));                             // dd mm yyyy segments of a date input
  await page.getByLabel("Time (India Standard Time)").focus();
  await page.keyboard.press("Tab"); await page.keyboard.press("Tab"); await page.keyboard.press("Tab");
  await page.getByRole("button", { name: "Replay this moment" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
});

for (const width of [320, 390, 768, 1024, 1440]) {
  test(`layout and accessibility at ${width}px: no page overflow, no axe violations in every state`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await backend(page); await open(page); await ask(page);
    await page.getByLabel(/Realized outcome horizon/).fill("5"); await page.getByLabel(/Include financial vintages/).check();
    const noOverflow = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
    await noOverflow();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await run(page); await expect(page.locator("#outcome")).toBeVisible();
    await noOverflow();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.unroute("**/api/v2/replay/**");
    await backend(page, { "POST /replay": { body: fx.replay_unreproducible } });
    await run(page); await expect(page.getByTestId("validity")).toContainText("unreproducible");
    await noOverflow();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  });
}

test("gaps are named for what they are: a partial result is not described as 'nothing reconstructed'", async ({ page }) => {
  const partial = clone(fx.replay_recompute); partial.validity = "PARTIAL"; partial.gaps = [{ kind: "UNIVERSE_MEMBERSHIP", reason: "INACTIVE_COVERAGE_NOT_DECLARED" }];
  await backend(page, { "POST /replay": { body: partial } }); await open(page); await ask(page); await run(page);
  await expect(page.getByRole("group", { name: "Gaps" })).toContainText("Gaps in this reconstruction");
  await expect(page.getByRole("group", { name: "Gaps" })).toContainText("inactive coverage not declared");
  await expect(page.getByText("Why nothing could be reconstructed")).toHaveCount(0);
  await expect(page.locator("#provenance")).toContainText("synthetic only");
});

test("every result says what it was asked for, and a blocked result shows no dataset identifiers", async ({ page }) => {
  await backend(page, { "POST /replay": { body: fx.replay_rights_blocked } }); await open(page); await ask(page); await run(page);
  await expect(page.getByTestId("asked")).toContainText(fx.replay_rights_blocked.as_of_utc);
  await expect(page.getByTestId("asked")).toContainText("U_FIXTURE");
  await page.getByText("Datasets and hashes behind this replay").click();
  await expect(page.locator("#provenance")).toContainText("not shown while the right to use them is not in force");
  await expect(page.locator("#provenance")).not.toContainText(/ds_[0-9a-f]{24}/);
});

test("the same question run twice is announced and focused both times, and edited inputs are flagged against the old result", async ({ page }) => {
  await backend(page); await open(page); await ask(page);
  await run(page);
  await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  await expect(page.locator("[role=status][aria-live=polite]").filter({ hasText: /Replay complete: synthetic fixture only/ })).toHaveCount(1);
  await page.locator("#replay-horizon").focus();                                                              // move focus away, then re-run the identical question
  await run(page);
  await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  await page.getByLabel("Time (India Standard Time)").fill("17:45");
  await expect(page.getByText(/choices above have changed since this result was produced/)).toBeVisible();
});

test("a failed archive status can be retried, and says why the form is disabled", async ({ page }) => {
  let failing = true;
  await backend(page, { "GET /capabilities": () => (failing ? { status: 503, body: error("ARCHIVE_NOT_ACTIVE") } : { body: fx.capabilities }) });
  await page.goto("/replay");
  await expect(page.locator("#archive").getByRole("alert")).toContainText(/archive is not active/);
  await expect(page.getByText(/unavailable until the archive status loads/)).toBeVisible();
  failing = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator("#archive")).toContainText("immutable dataset");
  await expect(page.getByRole("button", { name: "Replay this moment" })).toBeEnabled();                      // the archive is active again
});

test("percentiles are written plainly and values never use exponent notation", async ({ page }) => {
  await backend(page); await open(page); await ask(page); await run(page);
  const del = page.getByRole("region", { name: "Factor table" }).locator("tr", { hasText: "lst_del" });
  await expect(del).toContainText(/percentile \d+(\.\d)? of 100/);
  await expect(page.getByRole("region", { name: "Factor table" })).not.toContainText(/\de-\d/);
  await expect(page.getByRole("region", { name: "Factor table" })).not.toContainText(/\dth percentile/);
});
