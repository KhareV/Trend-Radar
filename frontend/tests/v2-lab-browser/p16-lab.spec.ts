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
  root = mkdtempSync(join(tmpdir(), "tr-p16-browser-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_lab_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "pipe" });
  fx = JSON.parse(readFileSync(join(root, "p16.json"), "utf8"));
});
test.afterAll(() => { if (root) rmSync(root, { recursive: true, force: true }); });
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const error = (code: string) => ({ detail: { schema_version: "P16_V1", code } });
const pct2 = (v: number) => `${(v * 100).toFixed(2)}%`;

interface Seen { path: string; method: string; body: Json; ctype: string }
type Override = { status?: number; body: unknown; delay?: number } | ((body: Json, seen: Seen[]) => { status?: number; body: unknown; delay?: number } | undefined);
interface Opts { overrides?: Record<string, Override>; existing?: boolean; stage?: number }
/** A stateful stand-in for the laboratory API that serves the REAL JSON captured from the backend. */
async function backend(page: Page, opts: Opts = {}) {
  const seen: Seen[] = []; let stage = opts.stage ?? 0;
  const stageView = () => [fx.registered, fx.registered, fx.locked, fx.searched, fx.tested][stage];
  const ids: Record<string, Json> = { [fx.tested.experiment_id]: fx.tested, [fx.factor_tested.experiment_id]: fx.factor_tested, [fx.blocked.experiment_id]: fx.blocked };
  const item = (v: Json) => ({ experiment_id: v.experiment_id, spec_hash: v.spec_hash, family: v.family, created_at: v.created_at, title: v.spec.title });
  await page.route("**/api/v2/research/**", async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname.replace("/api/v2/research", "");
    let body: Json = null; try { body = request.postData() ? JSON.parse(request.postData()!) : null; } catch { body = null; }
    seen.push({ path: path + url.search, method: request.method(), body, ctype: request.headers()["content-type"] ?? "" });
    const override = opts.overrides?.[`${request.method()} ${path}`] ?? opts.overrides?.[path];
    if (override) {
      const out = typeof override === "function" ? override(body, seen) : override;
      if (out) { if (out.delay) await new Promise(r => setTimeout(r, out.delay)); return json(route, out.body, out.status ?? 200); }
    }
    const m = request.method(), id = (path.match(/^\/experiments\/(exp_[0-9a-f]{24})/) ?? [])[1];
    if (m === "GET" && path === "/capabilities") return json(route, fx.capabilities);
    if (m === "GET" && path === "/experiments") return json(route, { schema_version: "P16_V1", experiments: opts.existing ? Object.values(ids).map(item) : stage > 0 ? [item(stageView())] : [] });
    if (m === "POST" && path === "/experiments") { stage = Math.max(stage, 1); return json(route, fx.registered); }
    if (m === "GET" && id && path === `/experiments/${id}`) return json(route, opts.existing ? ids[id] ?? error("EXPERIMENT_NOT_FOUND") : stageView(), ids[id] || !opts.existing ? 200 : 404);
    if (m === "POST" && path.endsWith("/lock")) { stage = 2; return json(route, fx.locked); }
    if (m === "POST" && path.endsWith("/search")) { stage = 3; return json(route, fx.searched); }
    if (m === "POST" && path.endsWith("/test")) { stage = 4; return json(route, fx.tested); }
    if (m === "POST" && path.endsWith("/reproduce")) return json(route, fx.reproduce_test);
    if (m === "GET" && path.endsWith("/trials")) return json(route, fx.trials);
    if (m === "POST" && path === "/compare") return json(route, fx.compare);
    if (m === "POST" && path === "/signals/validate") return json(route, body?.signal?.op === "exec" ? fx.signal_invalid : fx.signal_valid);
    if (m === "GET" && path.endsWith("/export")) return url.searchParams.get("format") === "json" ? route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fx.export_json) }) : route.fulfill({ status: 200, contentType: "text/csv", body: fx.export_csv });
    return json(route, error("NOT_MOCKED"), 404);
  });
  return seen;
}
const open = async (page: Page) => { await page.goto("/research"); await expect(page.getByRole("heading", { name: "Research laboratory", exact: true })).toBeVisible(); await expect(page.locator("#lab-status")).toContainText("experiment", { timeout: 30_000 }); };
async function fill(page: Page, over: Record<string, string> = {}) {
  const s = fx.spec;
  const v: Record<string, string> = { "lab-title": s.title, "lab-hypothesis": s.hypothesis, "lab-null": s.null_hypothesis, "lab-family": s.research_family, "lab-benchmark": s.benchmark_id, "lab-asof": "2026-03-01T00:00:00Z", "lab-topn": "2, 3", "lab-participation": String(s.execution.max_participation),
    "lab-start": s.rebalance.start_date, "lab-end": s.rebalance.end_date, "lab-every": "5", "lab-horizon": "5", "lab-train": "40", "lab-validation": "20", "lab-step": "20", "lab-embargo": "2", "lab-test": "30", "lab-resamples": "200", "lab-seed": "7", "lab-draws": "8", "lab-ncseed": "11", ...over };
  for (const [id, value] of Object.entries(v)) await page.locator(`#${id}`).fill(value);
  await page.locator("#lab-sig-root-name").selectOption("momentum_12_1");
}
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });
const goto = async (page: Page, name: string) => { await tab(page, name).click(); await expect(tab(page, name)).toHaveAttribute("aria-selected", "true"); };
const runAll = async (page: Page, to: "register" | "lock" | "search" | "test") => {
  await fill(page); await page.getByRole("button", { name: "Register experiment" }).click(); await expect(page.getByTestId("flow-state")).toContainText("registered");
  if (to === "register") return;
  await page.getByRole("button", { name: "Lock manifest" }).click(); await expect(page.getByTestId("flow-state")).toContainText("locked"); if (to === "lock") return;
  await page.getByRole("button", { name: "Run search" }).click(); await expect(page.getByTestId("flow-state")).toContainText("selected test pending"); if (to === "search") return;
  await page.getByRole("button", { name: "Run held-out test" }).click(); await page.getByRole("button", { name: "Evaluate once" }).click(); await expect(page.getByTestId("flow-state")).toContainText("test evaluated");
};

test("empty state: only the status and the list are requested, the synthetic banner is shown and nothing is written", async ({ page }) => {
  const seen = await backend(page); await open(page);
  expect([...new Set(seen.map(s => `${s.method} ${s.path}`))].sort()).toEqual(["GET /capabilities", "GET /experiments"]);
  await expect(page.locator("#lab-status")).toContainText("empirical use blocked (no licensed historical source)");
  await expect(page.locator("#lab-status")).toContainText("Archive sessions 2024-01-01 to 2025-08-08 (420)");
  await expect(page.getByText("No experiments have been registered yet.")).toBeVisible();
  await expect(page.getByTestId("synthetic-banner")).toContainText("SYNTHETIC_EXAMPLE");
  await expect(page.getByText("No experiment is open.")).toBeVisible();
  await expect(page.locator("#lab-cost-warning")).toContainText("not an official Indian fee schedule");
  const stored = await page.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length, c: document.cookie }));
  expect(stored.s).toBe(0); expect(stored.c).toBe("");
  expect(await page.evaluate(() => Object.keys(localStorage).filter(k => /lab|research|experiment/i.test(k)))).toEqual([]);
});

test("loading, then the status; failures are typed and recoverable", async ({ page }) => {
  let n = 0;
  await backend(page, { overrides: { "GET /capabilities": () => { n++; return n === 1 ? { status: 200, body: fx.capabilities, delay: 1500 } : { status: 200, body: fx.capabilities, delay: 1500 }; } } });
  await page.goto("/research");
  await expect(page.getByText("Loading the laboratory status…")).toBeVisible();
  await expect(page.locator("#lab-status")).toContainText("State ACTIVE", { timeout: 30_000 });
});
for (const [name, override, text, retry] of [
  ["a server error", { status: 500, body: "oops" }, "The laboratory is unavailable. Nothing is shown.", true],
  ["rights or the flag denied (403)", { status: 403, body: error("LAB_DISABLED") }, "The research laboratory is not enabled", true],
  ["the store not active (503)", { status: 503, body: error("LAB_NOT_ACTIVE") }, "The laboratory or the research archive is not active", true],
  ["a response that breaks its contract", { status: 200, body: { ...clone({ schema_version: "P16_V1" }), state: "ACTIVE", extra: 1 } }, "did not match its contract and was discarded", true],
] as [string, Override, string, boolean][]) test(`failure: ${name}`, async ({ page }) => {
  await backend(page, { overrides: { "GET /capabilities": override } });
  await page.goto("/research");
  await expect(page.getByRole("alert").filter({ hasText: text })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Register experiment" })).toBeDisabled();
  expect(retry).toBe(true); await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
});
test("failure: unreachable server and a lost connection", async ({ page, context }) => {
  await page.route("**/api/v2/research/**", route => route.abort("connectionrefused"));
  await page.goto("/research");
  await expect(page.getByRole("alert").filter({ hasText: "Offline or unreachable" })).toBeVisible({ timeout: 30_000 });
  await page.unroute("**/api/v2/research/**"); await backend(page);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator("#lab-status")).toContainText("State ACTIVE");
  await context.setOffline(true);
  await expect(page.getByText("Offline: the laboratory needs the server.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Register experiment" })).toBeDisabled();
  await context.setOffline(false);
});

test("client validation mirrors the server: first problem is named and focused, naive instants are refused", async ({ page }) => {
  const seen = await backend(page); await open(page);
  await page.getByRole("button", { name: "Register experiment" }).click();
  await expect(page.locator("#lab-title")).toBeFocused();
  await expect(page.getByRole("alert").filter({ hasText: /needs? attention/ })).toBeVisible();
  await fill(page, { "lab-asof": "2026-03-01T00:00" });
  await expect(page.locator("#lab-asof-err")).toContainText("A time without a timezone is not accepted");
  await fill(page, { "lab-asof": "2026-03-01T05:30:00+05:30" });
  await expect(page.locator("#lab-asof-hint")).toContainText("2026-03-01T00:00:00.000Z (UTC)");
  await fill(page, { "lab-asof": "2026-03-01", });
  await page.getByRole("button", { name: "Register experiment" }).click();
  await expect(page.locator("#lab-asof")).toBeFocused();
  expect(seen.filter(s => s.method === "POST")).toEqual([]);                                  // nothing invalid is ever sent
  await fill(page, { "lab-end": "2024-01-01" });
  await expect(page.locator("#lab-end-err")).toContainText("must follow the start date");
  await fill(page, { "lab-horizon": "31", "lab-test": "30" });
  await expect(page.locator("#lab-horizon-err")).toContainText("longer than the held-out window");
});

test("mode drives the metric and target; the grid counts configurations and refuses too many; overlap and cost warnings", async ({ page }) => {
  await backend(page); await open(page);
  await expect(page.locator("#lab-metric option")).toHaveText(["sharpe", "total return", "excess total return"]);
  await expect(page.locator("#lab-target")).toContainText("portfolio net equity");
  await page.getByLabel("Factor research (rank correlation with later returns)").check();
  await expect(page.locator("#lab-metric option")).toHaveText(["mean ic"]);
  await expect(page.locator("#lab-target")).toContainText("forward split adjusted price return");
  await page.getByLabel(/^Paper simulation/).check();
  const values = (n: number) => Array.from({ length: n }, (_, i) => i + 1).join(", ");
  await page.locator("#lab-topn").fill(values(40));
  await expect(page.locator("#lab-sig")).toContainText("Configurations to try: 40");
  await page.locator("#lab-sig-root-op").selectOption("add");
  await page.locator("#lab-sig-1-op").selectOption("param");
  await page.locator("#lab-sig-1-pname").fill("w");
  await page.locator("#lab-grid-w").fill("1, 2");
  await expect(page.locator("#lab-sig")).toContainText("Configurations to try: 80");
  await expect(page.locator("#lab-sig")).toContainText("trying many raises the chance");
  await page.locator("#lab-grid-w").fill(values(6));
  await expect(page.locator("#lab-sig")).toContainText("Configurations to try: 240");
  await expect(page.locator("#lab-sig")).toContainText("exceeds the server limit of 200");
  await page.getByRole("button", { name: "Register experiment" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /needs? attention/ })).toBeVisible();
  await page.locator("#lab-every").fill("5"); await page.locator("#lab-horizon").fill("12");
  await expect(page.locator("#lab-reb")).toContainText("ceil(horizon / n) = 3");
  await expect(page.locator("#lab-reb")).toContainText("Labels overlap");
  await page.locator("#lab-horizon").fill("5");
  await expect(page.locator("#lab-reb")).not.toContainText("Labels overlap");
  await expect(page.locator("#lab-cost-warning")).toContainText("UNVERIFIED");
  await page.locator("#lab-source").fill("a broker schedule");
  await page.getByRole("button", { name: "Register experiment" }).click();
  await expect(page.locator("#lab-verifiedon-err")).toContainText("needs both its source and its date");
  await page.locator("#lab-verifiedon").fill("2026-01-02");
  await expect(page.locator("#lab-cost-warning")).toContainText("USER_ASSERTED_VERIFIED");
  await expect(page.locator("#lab-cost-warning")).toContainText("does not check them");
});

test("the signal builder offers only the allowed parts, previews the JSON and shows the server verdict", async ({ page }) => {
  const seen = await backend(page); await open(page);
  await expect(page.locator("#lab-sig-root-op option")).toHaveText(["Factor value", "Factor percentile rank", "Saved scan field", "Constant", "Grid parameter", "Negate", "Add (2 to 4 terms)", "Multiply (2 terms)", "Standardise across names (z-score)"]);
  await page.locator("#lab-sig-root-name").selectOption("momentum_12_1");
  await expect(page.getByLabel("Signal JSON preview")).toContainText('"op": "factor"');
  await page.locator("#lab-sig-root-op").selectOption("mul");
  await expect(page.getByLabel("Signal JSON preview")).toContainText('"args"');
  await page.locator("#lab-sig-0-op").selectOption("const"); await page.locator("#lab-sig-0-value").fill("2");
  await expect(page.getByLabel("Signal JSON preview")).toContainText('"value": 2');
  await page.locator("#lab-sig-root-op").selectOption("add");
  await page.getByRole("button", { name: "Add a term to expression" }).click();
  await expect(page.locator("#lab-sig-2-op")).toBeVisible();
  await page.getByRole("button", { name: "Remove part 3" }).click();
  await expect(page.locator("#lab-sig-2-op")).toHaveCount(0);
  await page.locator("#lab-sig-0-op").selectOption("factor");
  await page.getByRole("button", { name: "Check signal with the server" }).click();
  await expect(page.locator("#lab-sig")).toContainText("The server accepts this signal");
  const checked = seen.find(s => s.path === "/signals/validate")!;
  expect(checked.body).toEqual({ signal: { op: "add", args: [{ op: "factor", name: "rs_raw" }, { op: "factor", name: "rs_raw" }] }, parameter_names: [] });
  await page.locator("#lab-sig-0-name").selectOption("high_proximity");
  await expect(page.locator("#lab-sig")).toContainText("the expression changed after this check");
  await page.locator("#lab-sig-root-op").selectOption("const");
  await page.locator("#lab-sig-root-value").fill("5000");
  await expect(page.locator("#lab-signal-err")).toContainText("between -1000 and 1000");
  await expect(page.getByRole("button", { name: "Check signal with the server" })).toBeDisabled();
});

test("the signal builder shows a server rejection in plain words", async ({ page }) => {
  await backend(page, { overrides: { "POST /signals/validate": { body: fx.signal_invalid } } }); await open(page);
  await page.getByRole("button", { name: "Check signal with the server" }).click();
  await expect(page.locator("#lab-sig")).toContainText("The server rejects this signal: The signal expression is not valid. — unknown operator or unexpected field");
});

test("the full workflow: register sends the specification, each step is enabled only in its state, the test is single use", async ({ page }) => {
  const seen = await backend(page); await open(page);
  await fill(page); await page.getByRole("button", { name: "Register experiment" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("State: registered");
  await expect(page.getByRole("heading", { name: "Workflow" })).toBeFocused();
  const reg = seen.find(s => s.method === "POST" && s.path === "/experiments")!.body;
  for (const k of Object.keys(fx.spec)) if (k !== "archive_as_of") { if (fx.spec[k] !== null && typeof fx.spec[k] === "object") expect(reg[k], k).toMatchObject(fx.spec[k]); else expect(reg[k], k).toEqual(fx.spec[k]); }
  expect(reg.archive_as_of).toBe("2026-03-01T00:00:00.000Z");
  expect(reg.signal).toEqual(fx.spec.signal); expect(reg.parameter_grid).toEqual({ top_n: [2, 3] }); expect(reg.target).toBe("PORTFOLIO_NET_EQUITY"); expect(reg.mode).toBe("PAPER_SIMULATION");
  const lock = page.getByRole("button", { name: "Lock manifest" }), search = page.getByRole("button", { name: "Run search" }), test_ = page.getByRole("button", { name: "Run held-out test" });
  await expect(lock).toBeEnabled(); await expect(search).toBeDisabled(); await expect(test_).toBeDisabled();
  await lock.click(); await expect(page.getByTestId("flow-state")).toContainText("State: locked");
  await expect(lock).toBeDisabled(); await expect(search).toBeEnabled(); await expect(test_).toBeDisabled();
  await expect(page.getByTestId("flow-state")).toBeVisible();
  await search.click(); await expect(page.getByTestId("flow-state")).toContainText("selected test pending");
  await expect(search).toBeDisabled(); await expect(test_).toBeEnabled();
  await test_.click();
  const dialog = page.getByRole("dialog", { name: "Evaluate the held-out window once?" });
  await expect(dialog).toContainText("will be evaluated once"); await expect(dialog).toContainText("cannot be run again"); await expect(dialog).toContainText("cannot be re-tuned afterwards");
  expect(seen.filter(s => s.path.endsWith("/test"))).toEqual([]);                                 // opening the dialog consumes nothing
  await page.getByRole("button", { name: "Evaluate once" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("test evaluated");
  expect(seen.filter(s => s.path.endsWith("/test")).map(s => s.body)).toEqual([{ confirm_single_use: true }]);
  await expect(page.getByRole("button", { name: "Run held-out test (already used)" })).toBeDisabled();
  await expect(page.getByTestId("test-used")).toContainText("A second run is not offered");
  await expect(page.getByText(/Held-out test evaluated once\. Result hash/)).toBeAttached();
  for (const n of [lock, search]) await expect(n).toBeDisabled();
  await expect(page.getByTestId("synthetic-banner").first()).toBeVisible();
  expect(seen.filter(s => s.method === "POST").every(s => s.ctype.startsWith("application/json"))).toBe(true);        // every POST is JSON, including the body-less steps (they send {})
  expect(seen.filter(s => s.path.endsWith("/lock") || s.path.endsWith("/search")).map(s => s.body)).toEqual([{}, {}]);
  expect(seen.filter(s => s.method === "POST").map(s => s.path.replace(/exp_[0-9a-f]+/, "ID"))).toEqual(["/experiments", "/experiments/ID/lock", "/experiments/ID/search", "/experiments/ID/test"]);
});

test("keyboard-only: the tab list follows the arrow keys, Home and End; and the dialog traps focus", async ({ page }) => {
  const seen = await backend(page); await open(page); await runAll(page, "search");
  const test_ = page.getByRole("button", { name: "Run held-out test" });
  await test_.focus(); await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(page.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Tab"); await expect(page.getByRole("button", { name: "Evaluate once" })).toBeFocused();
  await page.keyboard.press("Tab"); await expect(page.getByRole("button", { name: "Cancel" })).toBeFocused();            // wraps: trapped
  await page.keyboard.press("Shift+Tab"); await expect(page.getByRole("button", { name: "Evaluate once" })).toBeFocused();
  await page.keyboard.press("Escape"); await expect(dialog).toBeHidden(); await expect(test_).toBeFocused();           // returns focus
  expect(seen.filter(s => s.path.endsWith("/test"))).toEqual([]);
  await page.keyboard.press("Enter"); await page.keyboard.press("Enter");                                                  // Cancel is the default action
  await expect(dialog).toBeHidden(); expect(seen.filter(s => s.path.endsWith("/test"))).toEqual([]);
  await page.keyboard.press("Enter"); await page.keyboard.press("Tab"); await page.keyboard.press("Enter");                // Evaluate once
  await expect(page.getByTestId("flow-state")).toContainText("test evaluated");
  const names = ["Overview", "Manifests", "Performance", "Trades", "Walk-forward", "Compare", "Export"];
  await expect(page.getByRole("tab")).toHaveText(names);
  await expect(page.getByRole("tablist", { name: "Experiment views" })).toBeVisible();
  await tab(page, "Overview").focus();
  await expect(tab(page, "Overview")).toHaveAttribute("tabindex", "0"); await expect(tab(page, "Manifests")).toHaveAttribute("tabindex", "-1");
  for (let i = 1; i < names.length; i++) { await page.keyboard.press("ArrowRight"); await expect(tab(page, names[i])).toBeFocused(); await expect(tab(page, names[i])).toHaveAttribute("aria-selected", "true"); }
  await page.keyboard.press("ArrowRight"); await expect(tab(page, "Overview")).toBeFocused();                              // wraps
  await page.keyboard.press("ArrowLeft"); await expect(tab(page, "Export")).toBeFocused();
  await page.keyboard.press("Home"); await expect(tab(page, "Overview")).toBeFocused(); await page.keyboard.press("End"); await expect(tab(page, "Export")).toBeFocused();
  const panel = page.getByRole("tabpanel", { name: "Export" }); await expect(panel).toBeVisible(); await expect(panel).toHaveAttribute("aria-labelledby", "tab-export");
  await expect(page.locator('[role="tabpanel"]:not([hidden])')).toHaveCount(1);
});

async function done(page: Page, id = "") { await backend(page, { existing: true }); await open(page); await page.getByLabel("Registered experiments").selectOption(id || fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await expect(page.getByTestId("flow-state")).toContainText("test evaluated"); }

test("overview: state, validity, labels, the banner, the claims sentence and the limitations", async ({ page }) => {
  await done(page);
  await expect(page.getByTestId("exp-state")).toHaveText("test evaluated");
  await expect(page.getByTestId("validity")).toContainText("VALID");
  await expect(page.getByTestId("synthetic-banner").first()).toContainText("Every price, membership and calendar behind these results is invented");
  await expect(page.getByTestId("claims-sentence")).toHaveText("No claim of alpha, future returns, survivorship-bias-freedom, empirical validation or model promotion is made.");
  for (const l of fx.tested.limitations) await expect(page.getByRole("tabpanel").getByText(l, { exact: true })).toBeVisible();
  await expect(page.locator("#ov")).toContainText("PLACEHOLDER_NOT_A_FEE_SCHEDULE — UNVERIFIED_ASSUMPTION");
  await expect(page.locator("#ov")).toContainText("evaluated once; it cannot be run again or re-tuned");
  const m = fx.tested.test.strategy.metrics;
  await expect(page.getByTestId("ov-headline-value")).toHaveText(pct2(m.total_return.value));
  await expect(page.locator("#ov-headline")).toContainText("no interval available");                  // the headline is a total return: no bootstrap interval, said explicitly
  await expect(page.locator("#ov-headline")).toContainText("reported share 0.111");
  await expect(page.locator("#ov-headline")).toContainText(`${m.samples.return_observations} return observations`);
  await page.getByRole("tab", { name: "Overview" }).focus();
  await expect(page.getByTestId("synthetic-banner").first()).toBeVisible();                            // still there on every tab
  await goto(page, "Walk-forward"); await expect(page.getByTestId("synthetic-banner").first()).toBeVisible();
});

test("manifests: hashes, the lock manifest, datasets, test status and reproduction", async ({ page }) => {
  await done(page); await goto(page, "Manifests");
  const t = fx.tested;
  await expect(page.locator("#mf-spec")).toContainText(t.spec_hash); await expect(page.locator("#mf-spec")).toContainText(t.signal_ast_hash);
  await expect(page.locator("#mf-lock")).toContainText(t.manifest.manifest_hash); await expect(page.locator("#mf-lock")).toContainText(t.manifest.code_hash); await expect(page.locator("#mf-lock")).toContainText("P16_LAB_ENGINE_V1");
  await expect(page.locator("#mf-lock")).toContainText(`${t.manifest.test_window.first} to ${t.manifest.test_window.last}`);
  const ds = page.getByRole("region", { name: "Dataset manifest" });
  for (const d of t.dataset_manifest) { const row = ds.locator("tr", { hasText: d.dataset_id }); await expect(row).toContainText(d.manifest_hash); await expect(row).toContainText("synthetic only"); await expect(row).toContainText(d.provider); }
  await expect(page.getByTestId("test-status")).toHaveText("EVALUATED");
  await expect(page.locator("#mf-result")).toContainText(t.test.result_hash);
  await page.getByRole("button", { name: "Reproduce the held-out test" }).click();
  await expect(page.getByText(/^Match: the recomputed result hash equals the stored one/)).toBeVisible();
});
test("reproduction mismatch and inability are stated, never hidden", async ({ page }) => {
  await backend(page, { existing: true, overrides: { ["POST /experiments/" + fx.tested.experiment_id + "/reproduce"]: { body: { ...fx.reproduce_test, match: false, recomputed_hash: "1".repeat(64) } } } });
  await open(page); await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await goto(page, "Manifests");
  await page.getByRole("button", { name: "Reproduce the held-out test" }).click();
  await expect(page.getByText(/^MISMATCH: stored/)).toBeVisible();
  await page.unroute("**/api/v2/research/**"); await backend(page, { existing: true, overrides: { ["POST /experiments/" + fx.tested.experiment_id + "/reproduce"]: { body: { schema_version: "P16_V1", target: "TEST", reproducible: false, match: false, reasons: ["ARCHIVE_CHANGED"] } } } });
  await page.getByRole("button", { name: "Reproduce the held-out test" }).click();
  await expect(page.getByText("Cannot be reproduced now: archive changed.")).toBeVisible();
});

test("performance: curves, drawdown, every metric with its state, intervals, p-value definition, negative control, costs, hit rate", async ({ page }) => {
  await done(page); await goto(page, "Performance");
  const r = fx.tested.test, m = r.strategy.metrics;
  await expect(page.getByTestId("headline-value")).toHaveText(pct2(m.total_return.value));
  await expect(page.getByRole("img", { name: /^Equity: strategy and benchmark buy-and-hold/ })).toBeVisible();
  await expect(page.getByRole("img", { name: /^Drawdown of the strategy/ })).toBeVisible();
  const table = page.getByRole("region", { name: "Performance metrics" });
  await expect(table.locator("tr", { hasText: "Total return" }).first()).toContainText(pct2(m.total_return.value));
  await expect(table.locator("tr", { hasText: "Sharpe ratio" })).toContainText(m.sharpe.value.toFixed(2));
  await expect(table.locator("tr", { hasText: "Maximum drawdown" })).toContainText(pct2(m.max_drawdown.depth));
  await expect(table.locator("tr", { hasText: "Total return" }).first()).toContainText(pct2(r.baselines.EQUAL_WEIGHT.metrics.total_return.value));
  await expect(page.locator("#perf-metrics")).toContainText("a hit is: the period return is positive");
  await expect(page.locator("#perf-unc")).toContainText("gap-separated batches"); await expect(page.locator("#perf-unc")).toContainText("exploratory uncalibrated dependence");
  await expect(page.locator("#perf-unc")).toContainText(`t ${m.sharpe.value ? r.uncertainty.mean_daily_return_hac.t.toFixed(2) : ""}`);
  await expect(page.locator("#perf-unc")).toContainText(r.uncertainty.primary_null_definition);
  await expect(page.locator("#perf-unc")).toContainText("not available (the series has 29 observations)");
  await expect(page.getByTestId("control-summary")).toContainText(`of ${r.negative_control.draws_defined} random draws did at least as well`);
  await expect(page.locator("#perf-control")).toContainText(r.negative_control.selector);
  await expect(page.locator("#perf-costs")).toContainText("PLACEHOLDER_NOT_A_FEE_SCHEDULE — status UNVERIFIED_ASSUMPTION");
  await expect(page.locator("#perf-costs")).toContainText("sector sensitivity".replace("s", "S")); await expect(page.locator("#perf-costs")).toContainText("unavailable (no point in time sector classification");
  await expect(page.locator("#perf-costs")).toContainText("reconciled");
  await expect(page.locator("#perf-head")).toContainText("Held-out test window: evaluated once");
  await expect(page.locator("#perf-head")).toContainText(`${m.samples.return_observations}`);
  await page.getByText("Data table for “Equity: strategy and benchmark buy-and-hold”").click();
  await expect(page.getByRole("region", { name: "Data for Equity: strategy and benchmark buy-and-hold" })).toBeVisible();
});
test("performance: an undefined or insufficient metric is words and a reason, never zero or a bare dash (validation window)", async ({ page }) => {
  await done(page); await goto(page, "Performance");
  await page.getByLabel("Window shown").selectOption({ index: 1 });
  await expect(page.locator("#perf-head")).toContainText("Validation window from the search");
  const row = page.getByRole("region", { name: "Performance metrics" }).locator("tr", { hasText: "Annualised return" });
  await expect(row).toContainText("insufficient sample (window too short to annualise)");
  await expect(row.locator("td").first()).not.toHaveText(/^(0|—|-|0\.00%)$/);
  await expect(page.locator("#perf-head")).not.toContainText("Held-out test window");
  await expect(page.getByText("A validation window used during the search; not an unbiased estimate.")).toBeVisible();
});

test("trades: orders, fills, corporate actions; UTC with the India date beside it; rejected orders stay visible", async ({ page }) => {
  const doc = clone(fx.tested); const orders = doc.test.strategy.ledger.orders;
  orders.push({ ...orders[0], order_id: "rej-1", status: "REJECTED", reason: "INSUFFICIENT_CASH", filled_qty: "0" });
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: doc } } });
  await open(page); await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await goto(page, "Trades");
  const L = fx.tested.test.strategy.ledger;
  await expect(page.locator("#tr-head")).toContainText(`${L.orders.length + 1} orders (1 rejected), ${L.fills.length} fills, ${L.events.length} corporate-action events`);
  const o = page.getByRole("region", { name: "Orders" });
  await expect(o.locator("tr", { hasText: "partially filled" }).first()).toContainText("liquidity or cash limit");
  await expect(o.locator("tr", { hasText: "rejected" })).toContainText("insufficient cash");
  await expect(o.locator("tr").nth(1)).toContainText(/IST \d{4}-\d\d-\d\d \d\d:\d\d/);
  await expect(o.locator("tr").nth(1)).toContainText(L.orders[0].signal_known_at.slice(0, 19) + "Z");
  const f = page.getByRole("region", { name: "Fills" });
  await expect(f.locator("tr").nth(1)).toContainText("market fill"); await expect(f.locator("tr").nth(1)).toContainText(L.fills[0].exec_session);
  await expect(f.locator("tr").nth(1)).toContainText(/IST \d{4}-\d\d-\d\d \d\d:\d\d/);
  await expect(page.getByRole("region", { name: "Corporate-action events" })).toContainText("split or bonus");
  await expect(page.getByRole("region", { name: "Corporate-action events" })).toContainText(L.events[0].revision_id);
  await expect(page.getByRole("heading", { name: "Orders" })).toBeVisible();
  for (const name of ["Orders", "Fills"]) await expect(page.getByRole("region", { name })).toHaveAttribute("tabindex", "0");
});
test("trades: a long ledger is paged and a server-truncated ledger says so", async ({ page }) => {
  const doc = clone(fx.tested), L = doc.test.strategy.ledger;
  L.fills = Array.from({ length: 230 }, (_, i) => ({ ...L.fills[0], fill_id: `f${i}`, order_id: `o${i}` })); L.truncated = true;
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: doc } } });
  await open(page); await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await goto(page, "Trades");
  await expect(page.locator("#tr-head")).toContainText("The server truncated this ledger");
  await expect(page.locator("#tr-fills")).toContainText("Showing 100 of 230 fills.");
  await page.getByRole("button", { name: "Show 100 more fills" }).click(); await expect(page.locator("#tr-fills")).toContainText("Showing 200 of 230 fills.");
  await page.getByRole("button", { name: "Show 30 more fills" }).click(); await expect(page.locator("#tr-fills")).toContainText("Showing 230 of 230 fills.");
  await expect(page.getByRole("button", { name: /more fills/ })).toHaveCount(0);
});

test("factor outcomes: IC series, periods, mean IC with an undefined interval explained, overlap warning, regimes, sector", async ({ page }) => {
  const doc = clone(fx.factor_tested); doc.test.factor.metrics.overlap_factor = 2; doc.test.factor.metrics.independent_label_count = 3;
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.factor_tested.experiment_id]: { body: doc } } });
  await open(page); await page.getByLabel("Registered experiments").selectOption(fx.factor_tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(tab(page, "Trades")).toHaveCount(0);                                                                  // a factor study has no ledger
  await goto(page, "Factor outcomes");
  const f = fx.factor_tested.test.factor;
  await expect(page.getByTestId("headline-value")).toHaveText(f.metrics.mean_ic.value.toFixed(3));
  await expect(page.getByTestId("headline-interval")).toContainText("no interval available (unavailable: inference domain unverified)");
  await expect(page.locator("#fac-head")).toContainText("Labels overlap (factor 2)");
  await expect(page.locator("#fac-head")).toContainText("worth about 3 non-overlapping ones; residual dependence can remain");
  await expect(page.locator("#fac-head")).toContainText(`${f.metrics.ic_count} cross-sections (nominal); 3 non-overlapping mechanical labels (residual dependence may remain)`);
  await expect(page.locator("#fac-ic")).toContainText("undefined"); await expect(page.locator("#fac-ic")).toContainText("unavailable (no point in time sector classification");
  await expect(page.locator("#fac-ic")).toContainText("not available (the series has 5 observations)");
  await expect(page.locator("#fac-ic")).toContainText(fx.factor_tested.test.uncertainty.primary_null_definition);
  await expect(page.getByRole("img", { name: /^Information coefficient per decision date/ })).toBeVisible();
  const periods = page.getByRole("region", { name: "Factor periods" });
  await expect(periods.locator("tr")).toHaveCount(f.periods.length + 1);
  await expect(periods.locator("tr").nth(1)).toContainText(f.periods[0].decision_session);
  await expect(page.getByRole("region", { name: "Regime table" })).toContainText("unknown");
  await expect(page.locator("#fac-head")).toContainText("Held-out test window");
});

test("walk-forward: folds, every configuration with its status and adjusted p-values, Reality Check, nested check, selection statement", async ({ page }) => {
  const doc = clone(fx.tested);
  doc.selection.table.push({ trial_id: "t_0000000000000001", params: { top_n: 9 }, status: "FAILED", validation_score: null, p_value: null, holm_adjusted_p: null, bh_adjusted_q: null, reason: "LOOKAHEAD_VIOLATION" });
  doc.selection.table.push({ trial_id: "t_0000000000000002", params: { top_n: 99 }, status: "REJECTED", validation_score: null, p_value: null, holm_adjusted_p: null, bh_adjusted_q: null, reason: "PARAMETER_REJECTED" });
  doc.selection.trials_total = 4; doc.selection.trials_failed = 1; doc.selection.trials_rejected = 1;
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: doc } } });
  await open(page); await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await goto(page, "Walk-forward");
  const m = fx.tested.manifest, sel = fx.tested.selection;
  await expect(page.locator("#wf-plan")).toContainText("using only the train and validation sessions of each fold");
  await expect(page.locator("#wf-plan")).toContainText("unreachable on the server during the whole search");
  const folds = page.getByRole("region", { name: "Walk-forward folds" });
  await expect(folds.locator("tr", { hasText: m.plan.folds[0].fold_id }).first()).toContainText(String(m.plan.folds[0].train[1]));
  await expect(folds).toContainText("Held-out test"); await expect(folds).toContainText(`${m.plan.test[0]}`);
  await expect(page.getByTestId("configs-tried")).toHaveText("4 (2 completed, 1 failed, 1 rejected)");
  const rows = page.getByRole("region", { name: "Configurations" });
  await expect(rows.locator("tr", { hasText: "t_0000000000000001" })).toContainText("FAILED"); await expect(rows.locator("tr", { hasText: "t_0000000000000001" })).toContainText("lookahead violation");
  await expect(rows.locator("tr", { hasText: "t_0000000000000002" })).toContainText("REJECTED"); await expect(rows.locator("tr", { hasText: "t_0000000000000002" })).toContainText("not scored");
  const best = rows.locator("tr", { hasText: sel.selected.trial_id });
  await expect(best).toContainText("undefined"); expect(sel.table[0].p_value).toBeNull(); expect(sel.table[0].holm_adjusted_p).toBeNull(); expect(sel.table[0].bh_adjusted_q).toBeNull();
  await expect(page.getByTestId("reality-check")).toContainText("unavailable (exploratory uncalibrated dependence)");
  await expect(page.locator("#wf-multi")).toContainText(sel.multiple_testing.pvalue_definition);
  await expect(page.locator("#wf-nested")).toContainText(sel.nested_train_selected_validation[0].chosen_on_train);
  await expect(page.locator("#wf-nested")).toContainText("fold ranks");
  await expect(page.locator("#wf-trials")).toContainText(sel.rule);
  await page.getByRole("button", { name: "Load per-fold results" }).click();
  await expect(page.getByRole("region", { name: "Per-fold results" })).toContainText("F1");
  await page.getByRole("button", { name: `Reproduce ${sel.selected.trial_id}` }).click();
  await expect(page.getByText(/^Match: /).first()).toBeVisible();
});

test("compare: choose experiments, see them side by side with the differences and the server note", async ({ page }) => {
  const seen = await backend(page, { existing: true }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await goto(page, "Compare");
  await expect(page.getByRole("button", { name: "Compare selected" })).toBeDisabled();
  await page.getByLabel(fx.factor_tested.spec.title).check();
  await expect(page.getByLabel(fx.tested.spec.title).first()).toBeChecked();
  await page.getByRole("button", { name: "Compare selected" }).click();
  await expect(page.getByTestId("differences")).toContainText("mode"); await expect(page.getByTestId("differences")).toContainText("primary metric");
  await expect(page.locator("#cmp-out")).toContainText(fx.compare.note);
  const t = page.getByRole("region", { name: "Experiment comparison" });
  await expect(t.locator("tr", { hasText: "Primary metric" })).toContainText("mean ic"); await expect(t.locator("tr", { hasText: "Configurations tried" })).toContainText("4");
  for (const r of fx.compare.experiments) await expect(t.locator("tr", { hasText: "Holm-adjusted p of the selection" })).toContainText((r.selected_holm_p === null ? "undefined" : r.selected_holm_p.toFixed(4)));
  await expect(t.locator("tr", { hasText: "Uncertainty" })).toContainText("no interval available");
  expect(seen.find(s => s.path === "/compare")!.body).toEqual({ experiment_ids: [fx.tested.experiment_id, fx.factor_tested.experiment_id] });
});

test("export: CSV and JSON download through a blob; refusals are shown in words", async ({ page }) => {
  await done(page); await goto(page, "Export");
  await expect(page.locator("#exp")).toContainText("watermarked SYNTHETIC_EXAMPLE inside the file");
  const [csv] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download CSV" }).click()]);
  expect(csv.suggestedFilename()).toBe(`${fx.tested.experiment_id}.csv`);
  const [js] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download JSON" }).click()]);
  expect(js.suggestedFilename()).toBe(`${fx.tested.experiment_id}.json`);
  await expect(page.getByText(/Downloaded .*\.json/)).toBeAttached();
  await page.unroute("**/api/v2/research/**");
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id + "/export"]: { status: 403, body: error("EXPORT_NOT_LICENSED") } } });
  await page.getByRole("button", { name: "Download CSV" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Export refused: The rights on the underlying data do not allow this export now." })).toBeVisible();
  await page.unroute("**/api/v2/research/**");
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id + "/export"]: { status: 409, body: error("NOTHING_TO_EXPORT") } } });
  await page.getByRole("button", { name: "Download JSON" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "nothing to export until the held-out test has been evaluated" })).toBeVisible();
});

test("BUSY (429), conflict (409) and server errors during a step are shown clearly and leave the experiment in place", async ({ page }) => {
  await backend(page, { overrides: { ["POST /experiments/" + fx.registered.experiment_id + "/search"]: { status: 429, body: error("LAB_BUSY") } } });
  await open(page); await runAll(page, "lock");
  await page.getByRole("button", { name: "Run search" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "The laboratory is busy with other runs. Nothing was started; try again shortly." })).toBeVisible();
  await expect(page.getByTestId("flow-state")).toContainText("State: locked");
  await expect(page.getByRole("button", { name: "Run search" })).toBeEnabled();                             // it can simply be retried
  await page.unroute("**/api/v2/research/**");
  await backend(page, { stage: 2, overrides: { ["POST /experiments/" + fx.registered.experiment_id + "/search"]: { status: 409, body: error("EXPERIMENT_INVALIDATED") } } });
  await page.getByRole("button", { name: "Run search" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "That step is not allowed in the experiment's current state. The data, rights or code changed after locking" })).toBeVisible();
});
test("a search that stopped early can be continued", async ({ page }) => {
  const partial = clone(fx.searched); partial.state = "SEARCH_INCOMPLETE"; partial.selection = null; partial.test = null; partial.trials = partial.trials.slice(0, 1); partial.trials_recorded = 1; partial.trials_expected = 2; partial.test_status = "LOCKED_UNTOUCHED";
  let n = 0;
  await backend(page, { overrides: { ["POST /experiments/" + fx.registered.experiment_id + "/search"]: () => (++n === 1 ? { body: partial } : undefined) } });
  await open(page); await runAll(page, "lock");
  await page.getByRole("button", { name: "Run search" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("search incomplete (1 of 2 configurations recorded)");
  await expect(page.getByText(/The search stopped early: 1 of 2/)).toBeAttached();
  await expect(page.getByRole("button", { name: "Run held-out test" })).toBeDisabled();
  await page.getByRole("button", { name: "Continue search" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("selected test pending");
  await goto(page, "Walk-forward"); await expect(page.locator("#wf-trials")).toContainText("2 (2 completed");
});
test("a blocked study says why and offers no step", async ({ page }) => {
  await backend(page, { existing: true }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.blocked.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByTestId("flow-state")).toContainText("State: blocked"); await expect(page.getByTestId("flow-state")).toContainText("This study is blocked");
  for (const n of ["Lock manifest", "Run search", "Run held-out test"]) await expect(page.getByRole("button", { name: n })).toBeDisabled();
  await expect(page.locator("#ov")).toContainText("This study is blocked and cannot be locked: benchmark not in archive");
  await goto(page, "Walk-forward"); await expect(page.locator("#wf")).toContainText("Lock the manifest to fix the folds");
  await goto(page, "Performance"); await expect(page.getByText("No result exists yet.")).toBeVisible();
});
test("an INVALIDATED experiment says why and disables every step", async ({ page }) => {
  const doc = clone(fx.searched); doc.validity = { ...doc.validity, status: "INVALIDATED", reasons: ["ARCHIVE_CHANGED", "METHOD_CHANGED"] };
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: doc } } }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByTestId("validity")).toContainText("INVALIDATED — archive changed, method changed");
  await expect(page.locator("#ov")).toContainText("can no longer be searched or tested as recorded");
  for (const n of ["Lock manifest", "Run search", "Run held-out test"]) await expect(page.getByRole("button", { name: n })).toBeDisabled();
  await expect(page.getByText("This experiment is INVALIDATED, so locking, searching and testing are disabled")).toBeVisible();
});
test("withheld results show only that they are withheld", async ({ page }) => {
  const doc = clone(fx.tested); Object.assign(doc, { results_withheld: "RIGHTS_BLOCKED", manifest: null, dataset_manifest: null, trials: [], selection: null, test: null }); doc.validity = { ...doc.validity, results_visible: false, status: "INVALIDATED", reasons: ["RIGHTS_BLOCKED"] };
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: doc } } }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.locator("#ov")).toContainText("Results withheld: rights blocked");
  await expect(page.locator("#ov-headline")).toHaveCount(0); await expect(page.locator("#ov-claims")).toHaveCount(0);
  await goto(page, "Performance"); await expect(page.getByText("Results withheld: the rights on the underlying data")).toBeVisible();
  await goto(page, "Manifests"); await expect(page.locator("#mf")).toContainText("Withheld");
  await goto(page, "Walk-forward"); await expect(page.locator("#wf")).toContainText("Withheld");
});

test("a stale response never overwrites a newer one (latest request wins)", async ({ page }) => {
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: fx.tested, delay: 1500 } } }); await open(page);
  const select = page.getByLabel("Registered experiments"), openBtn = page.getByRole("button", { name: "Open", exact: true });
  await select.selectOption(fx.tested.experiment_id); await openBtn.click();                         // slow
  await select.selectOption(fx.blocked.experiment_id); await openBtn.click();                        // fast, newer
  await expect(page.getByTestId("flow-state")).toContainText("State: blocked");
  await page.waitForTimeout(2200);                                                                    // the slow answer arrives and is ignored
  await expect(page.getByTestId("flow-state")).toContainText("State: blocked");
  await expect(page.locator("#ov")).toContainText(fx.blocked.spec.title);
});
test("a timeout while locking leaves the state to be reloaded, and reloading fetches the truth", async ({ page }) => {
  const seen = await backend(page, { overrides: { ["POST /experiments/" + fx.registered.experiment_id + "/lock"]: { status: 503, body: error("LAB_STORE_BUSY") } } });
  await open(page); await runAll(page, "register");
  await page.getByRole("button", { name: "Lock manifest" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "The laboratory is unavailable" })).toBeVisible();
  await page.getByRole("button", { name: /^Reload this experiment/ }).click();
  await expect(page.getByText(/^Reloaded: registered/)).toBeAttached();
  expect(seen.some(s => s.method === "GET" && s.path.startsWith("/experiments/exp_"))).toBe(true);
});

test("accessibility: the form and every tab have no axe violations in the dark theme", async ({ page }) => {
  await done(page);
  const violations = async () => (await new AxeBuilder({ page }).analyze()).violations.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(" ")).join(" | ")}`);
  expect(await violations()).toEqual([]);
  for (const name of ["Manifests", "Performance", "Trades", "Walk-forward", "Compare", "Export"]) { await goto(page, name); expect(await violations(), name).toEqual([]); }
  await goto(page, "Walk-forward"); await page.getByRole("button", { name: "Load per-fold results" }).click(); await expect(page.getByRole("region", { name: "Per-fold results" })).toBeVisible(); expect(await violations(), "folds").toEqual([]);
  await goto(page, "Performance"); await page.getByLabel("Window shown").selectOption({ index: 1 }); expect(await violations(), "fold window").toEqual([]);
});
test("accessibility: light system preference with dark-only presentation, reduced motion, confirmation and factor tabs", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await backend(page, { existing: true }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.factor_tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await expect(page.getByTestId("flow-state")).toContainText("test evaluated");
  const violations = async () => (await new AxeBuilder({ page }).analyze()).violations.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(" ")).join(" | ")}`);
  for (const name of ["Overview", "Factor outcomes", "Walk-forward"]) { await goto(page, name); expect(await violations(), name).toEqual([]); }
  expect(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches)).toBe(true);
  const doc = clone(fx.searched); await page.unroute("**/api/v2/research/**");
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: doc } } });
  await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await page.getByRole("button", { name: "Run held-out test" }).click(); await expect(page.getByRole("dialog")).toBeVisible(); expect(await violations(), "dialog").toEqual([]);
});

for (const width of [390, 768, 1024, 1440]) test(`no horizontal page overflow at ${width}px; targets are at least 44px on mobile`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  await done(page);
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(await overflow(), "form + overview").toBeLessThanOrEqual(0);
  for (const name of ["Manifests", "Performance", "Trades", "Walk-forward", "Compare", "Export"]) { await goto(page, name); expect(await overflow(), name).toBeLessThanOrEqual(0); }
  if (width === 390) {
    for (const b of [tab(page, "Export"), page.getByRole("button", { name: "Download CSV" }), page.getByRole("button", { name: "Open", exact: true })]) { const box = (await b.boundingBox())!; expect(box.height, "height").toBeGreaterThanOrEqual(43.5); }
  }
});

test("a held-out window that earlier experiments already consumed is flagged as NOT untouched", async ({ page }) => {
  const doc = clone(fx.searched); doc.test_status = "PREVIOUSLY_EXPOSED_WINDOW"; doc.manifest.prior_test_exposure = [{ experiment_id: fx.tested.experiment_id, test_window: ["2025-06-30", "2025-08-08"], same_family: true }];
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: doc } } }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByTestId("exposure-warning").first()).toContainText("This held-out window is NOT untouched");
  await expect(page.getByTestId("exposure-warning").first()).toContainText(`${fx.tested.experiment_id} (2025-06-30 to 2025-08-08, same family)`);
  await expect(page.locator("#ov")).toContainText("locked, but NOT untouched");
  await goto(page, "Manifests"); await expect(page.getByTestId("test-status")).toHaveText("PREVIOUSLY_EXPOSED_WINDOW"); await expect(page.getByTestId("exposure-warning")).toHaveCount(2);
  expect(await new AxeBuilder({ page }).analyze().then(r => r.violations.map(v => v.id))).toEqual([]);
});
test("a result whose window earlier experiments had already consumed keeps its warning after the test", async ({ page }) => {
  await backend(page, { existing: true }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.factor_tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByTestId("exposure-warning").first()).toContainText("NOT untouched");
});
test("new refusal codes are shown in words", async ({ page }) => {
  await backend(page, { overrides: { ["POST /experiments/" + fx.registered.experiment_id + "/lock"]: { status: 403, body: error("RIGHTS_REVOKED_DURING_LOCK") } } });
  await open(page); await runAll(page, "register");
  await page.getByRole("button", { name: "Lock manifest" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Rights were withdrawn while locking; nothing was recorded." })).toBeVisible();
  await page.unroute("**/api/v2/research/**");
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id + "/export"]: { status: 409, body: error("EXPORT_REFUSED_INVALIDATED") } } });
  await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await goto(page, "Export");
  await page.getByRole("button", { name: "Download CSV" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "The export is refused because the experiment is INVALIDATED" })).toBeVisible();
});

const openWith = async (page: Page, doc: Json, id = fx.tested.experiment_id) => {
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + id]: { body: doc } } }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(id); await page.getByRole("button", { name: "Open", exact: true }).click(); await expect(page.getByTestId("flow-state")).toBeVisible();
};
test("a book that never held a position says so; its numbers are undefined with the reason, never zero", async ({ page }) => {
  const doc = clone(fx.tested), m = doc.test.strategy.metrics;
  m.coverage_gate = { ...m.coverage_gate, state: "FAILED", reason: "NEVER_INVESTED", covered_decisions: 0, coverage: 0 };
  for (const k of ["total_return", "annualised_return", "volatility", "sharpe", "excess_total_return", "information_ratio", "tracking_error", "beta", "benchmark_total_return"]) m[k] = { state: "UNDEFINED", value: null, reason: "NEVER_INVESTED" };
  m.max_drawdown = { state: "UNDEFINED", depth: null, reason: "NEVER_INVESTED" }; doc.test.primary_value = null;
  await openWith(page, doc);
  await expect(page.getByTestId("ov-headline-value")).toHaveText("undefined (never invested)");
  await goto(page, "Performance");
  await expect(page.getByTestId("coverage-gate")).toContainText("This book never held, or rarely held, a position."); await expect(page.getByTestId("coverage-gate")).toContainText("Reason: never invested");
  await expect(page.getByTestId("headline-value")).toHaveText("undefined (never invested)");
  const t = page.getByRole("region", { name: "Performance metrics" });
  await expect(t.locator("tr", { hasText: "Maximum drawdown" })).toContainText("undefined (never invested)"); await expect(t.locator("tr", { hasText: "Sharpe ratio" }).locator("td").first()).toHaveText("undefined (never invested)");
  await expect(page.getByTestId("control-summary")).toContainText("The strategy value is undefined");
});
test("the coverage gate and data validity are shown when they pass, with every label and the negative-control caveat verbatim", async ({ page }) => {
  const doc = clone(fx.tested); doc.labels = ["SYNTHETIC_EXAMPLE", "SURVIVORSHIP_COVERAGE_NOT_DECLARED"]; doc.test.strategy.data_validity.inactive_listings_coverage_declared = false;
  await openWith(page, doc);
  await expect(page.locator("#ov")).toContainText("SURVIVORSHIP_COVERAGE_NOT_DECLARED"); await expect(page.getByText("results may reflect survivors only")).toBeVisible();
  await goto(page, "Performance");
  await expect(page.getByTestId("coverage-gate")).toContainText("Coverage gate passed"); await expect(page.getByTestId("data-validity")).toContainText("coverage of inactive and delisted listings NOT declared; survivorship-bias-free: no");
  await expect(page.locator("#perf-control")).toContainText(fx.tested.test.negative_control.note);
  await expect(page.locator("#perf-control")).toContainText("NOT adjusted for the many configurations tried");
});
test("a test that could not complete shows no number and says the single use is consumed", async ({ page }) => {
  const doc = clone(fx.tested), r = doc.test;
  doc.test = { mode: r.mode, status: "FAILED", reason: "TEST_RUNTIME_ERROR", detail: "KeyError", primary_value: null, claims: r.claims, negative_control: { p_value_control_at_least_strategy: null }, uncertainty: null, labels: r.labels, selection_trial_id: r.selection_trial_id, lock_manifest_hash: r.lock_manifest_hash,
    prior_test_exposure: [{ experiment_id: fx.factor_tested.experiment_id, test_window: ["2025-06-30", "2025-08-08"], same_family: false }], result_hash: r.result_hash };
  await openWith(page, doc);
  await expect(page.locator("#ov-headline")).toContainText("The held-out test could not complete (test runtime error: KeyError)"); await expect(page.locator("#ov-headline")).toContainText("single use is consumed");
  await expect(page.getByTestId("report-exposure")).toContainText("not untouched");
  for (const name of ["Performance", "Trades"]) { await goto(page, name); await expect(page.getByRole("heading", { name: "This test could not complete" })).toBeVisible(); await expect(page.getByTestId("headline-value")).toHaveCount(0); }
  await expect(page.getByRole("button", { name: "Run held-out test (already used)" })).toBeDisabled();
  expect(await new AxeBuilder({ page }).analyze().then(r => r.violations.map(v => v.id))).toEqual([]);
});
test("a ledger dropped for size says so; the Reality Check names the candidate it evaluated; compare shows what each study assumed", async ({ page }) => {
  const doc = clone(fx.tested); doc.test.strategy.ledger = { truncated: true }; doc.test.ledger_truncated_for_size = true;
  await openWith(page, doc);
  await goto(page, "Trades"); await expect(page.locator("#tr-head")).toContainText("The server truncated this ledger");
  await goto(page, "Walk-forward"); const rc = fx.tested.selection.multiple_testing.reality_check;
  await expect(page.getByTestId("rc-candidate")).toContainText(`evaluated ${rc.evaluated_candidate}; best mean candidate ${rc.best_mean_candidate}; the selected configuration is the best-mean candidate`);
  await expect(page.getByTestId("rc-candidate")).toContainText("White 2000");
  await expect(page.locator("#wf-multi")).toContainText(fx.tested.selection.multiple_testing.pvalue_definition);
  await goto(page, "Compare");
  await page.getByLabel(fx.factor_tested.spec.title).check(); await page.getByRole("button", { name: "Compare selected" }).click();
  const t = page.getByRole("region", { name: "Experiment comparison" });
  await expect(t.locator("tr", { hasText: "Reality Check p (selected candidate)" })).toContainText("undefined");
  await expect(t.locator("tr", { hasText: "Held-out window" })).toContainText("2025-06-30 to 2025-08-08"); await expect(t.locator("tr", { hasText: "Initial capital" })).toContainText("1000000");
  await expect(t.locator("tr", { hasText: "Cost assumptions" })).toContainText("unverified"); await expect(t.locator("tr", { hasText: "Window already used elsewhere" })).toContainText("YES, not untouched");
});

test("keyboard actions restore focus after lock, search and the consumed test", async ({ page }) => {
  await backend(page); await open(page); await runAll(page, "register");
  for (const [name, state] of [["Lock manifest", "State: locked"], ["Run search", "selected test pending"]]) {
    await page.getByRole("button", { name, exact: true }).focus(); await page.keyboard.press("Enter");
    await expect(page.getByTestId("flow-state")).toContainText(state); await expect(page.locator("#lab-flow-h")).toBeFocused();
  }
  await page.getByRole("button", { name: "Run held-out test", exact: true }).click();
  await page.getByRole("button", { name: "Evaluate once" }).focus(); await page.keyboard.press("Enter");
  await expect(page.getByTestId("flow-state")).toContainText("test evaluated"); await expect(page.locator("#lab-flow-h")).toBeFocused();
});

test("missing charges, coverage and fill price are undefined, never fabricated zero", async ({ page }) => {
  const doc = clone(fx.tested); doc.test.strategy.metrics.costs.charges = null; delete doc.test.strategy.metrics.costs.taxes; doc.test.strategy.metrics.coverage_gate.coverage = null;
  doc.test.strategy.ledger.fills[0].price = null;
  await openWith(page, doc); await goto(page, "Performance");
  await expect(page.locator("#perf-costs").locator("dd").filter({ hasText: /^undefined \(not reported\)$/ })).toHaveCount(2);
  await expect(page.getByTestId("coverage-gate")).toContainText("coverage undefined (not reported)");
  await goto(page, "Trades"); await expect(page.getByRole("region", { name: "Fills", exact: true }).locator("tbody tr").first()).toContainText("undefined (not reported)");
});

test("unknown provenance and malformed list items fail visibly while good experiments remain available", async ({ page }) => {
  const doc = clone(fx.tested); doc.labels = [];
  await backend(page, { existing: true, overrides: { "GET /experiments": { body: { schema_version: "P16_V1", experiments: [null, { experiment_id: doc.experiment_id, spec_hash: doc.spec_hash, family: doc.family, created_at: doc.created_at, title: doc.spec.title }] } }, ["GET /experiments/" + doc.experiment_id]: { body: doc } } });
  await open(page); await expect(page.getByText("1 items could not be read.")).toBeVisible();
  await page.getByLabel("Registered experiments").selectOption(doc.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByText("Data provenance not declared — treat every number as unverified.").first()).toBeVisible();
});

test("validation selection warnings precede performance, trades and factor headlines", async ({ page }) => {
  await openWith(page, fx.searched);
  for (const name of ["Performance", "Trades"]) { await goto(page, name); await expect(page.getByText("SELECTED ON VALIDATION: not an unbiased estimate", { exact: true })).toBeVisible(); }
  await page.unroute("**/api/v2/research/**"); await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.factor_tested.experiment_id]: { body: fx.factor_searched } } });
  await page.getByLabel("Registered experiments").selectOption(fx.factor_tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click(); await goto(page, "Factor outcomes");
  await expect(page.getByText("SELECTED ON VALIDATION: not an unbiased estimate", { exact: true })).toBeVisible();
});

test("random draws have a complete table and plotted chart tails remain readable", async ({ page }) => {
  const doc = clone(fx.tested), curve = doc.test.strategy.curve;
  for (let i = curve.length; i < 405; i++) curve.push({ ...curve[curve.length - 1], session: new Date(Date.UTC(2026, 0, i + 1)).toISOString().slice(0, 10) });
  doc.test.strategy.drawdown = Array.from({ length: 405 }, () => 0);
  await openWith(page, doc); await goto(page, "Performance");
  await page.getByText("Show individual random draws", { exact: true }).click();
  await expect(page.getByRole("region", { name: "Random draws", exact: true }).locator("tbody tr")).toHaveCount(doc.test.negative_control.control_values.length);
  await page.getByText("Data table for “Equity: strategy and benchmark buy-and-hold”", { exact: true }).click();
  const data = page.getByRole("region", { name: "Data for Equity: strategy and benchmark buy-and-hold", exact: true });
  await expect(data.locator("tbody tr")).toHaveCount(405); await expect(data).toContainText(curve[404].session);
});

test("uncertain test submission automatically recovers server state before any retry", async ({ page }) => {
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + fx.tested.experiment_id]: { body: fx.searched } } }); await open(page);
  await page.getByLabel("Registered experiments").selectOption(fx.tested.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await page.unroute("**/api/v2/research/**"); let reads = 0;
  await page.route("**/api/v2/research/**", route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() === "POST" && path.endsWith("/test")) return route.abort("failed");
    if (path.endsWith(`/experiments/${fx.tested.experiment_id}`)) { reads++; return json(route, fx.tested); }
    return json(route, { schema_version: "P16_V1", experiments: [] });
  });
  await page.getByRole("button", { name: "Run held-out test", exact: true }).click(); await page.getByRole("button", { name: "Evaluate once" }).click();
  await expect(page.getByTestId("flow-state")).toContainText("test evaluated"); await expect(page.getByText(/Recovered server state: test evaluated/)).toBeAttached(); expect(reads).toBe(1);
  await expect(page.getByRole("button", { name: "Run held-out test (already used)" })).toBeDisabled();
});

test("a real backend batch interval names its method, retained denominator and assumption", async ({ page }) => {
  const doc = clone(fx.tested); doc.spec.uncertainty.domain = "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS"; doc.test.uncertainty.primary_inference = fx.inference_example;
  await openWith(page, doc); await goto(page, "Performance");
  await expect(page.locator("#perf-unc")).toContainText("gap-separated Student t, 8 batches, 128 retained, 128 discarded");
  await expect(page.locator("#perf-unc")).toContainText("df 7");
  await expect(page.locator("#perf-unc")).toContainText("USER ASSERTION"); await expect(page.locator("#perf-unc")).toContainText("approximately independent and Gaussian");
});

test("signal validation moves focus to its error section and reserved windows cannot be run", async ({ page }) => {
  await backend(page); await open(page); await fill(page); await page.locator("#lab-sig-root-op").selectOption("const");
  await page.getByRole("button", { name: "Register experiment" }).click(); await expect(page.locator("#lab-sig-h")).toBeFocused();
  await page.unroute("**/api/v2/research/**"); const doc = clone(fx.searched); doc.state = "TEST_RESERVED"; doc.test_status = "EVALUATED";
  await backend(page, { existing: true, overrides: { ["GET /experiments/" + doc.experiment_id]: { body: doc } } });
  await open(page);
  await page.getByLabel("Registered experiments").selectOption(doc.experiment_id); await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByTestId("flow-state")).toContainText("reserved and consumed"); await expect(page.getByRole("button", { name: "Run held-out test", exact: true })).toBeDisabled();
});

test("reloading changed trial counts clears per-fold details and refetches them", async ({ page }) => {
  await done(page); await goto(page, "Walk-forward"); await page.getByRole("button", { name: "Load per-fold results" }).click();
  await expect(page.getByRole("region", { name: "Per-fold results" })).toBeVisible();
  await page.unroute("**/api/v2/research/**"); const changed = clone(fx.tested); changed.trials_recorded += 1;
  const seen = await backend(page, { existing: true, overrides: { ["GET /experiments/" + changed.experiment_id]: { body: changed } } });
  await page.getByRole("button", { name: /^Reload this experiment/ }).click();
  await expect(page.getByRole("region", { name: "Per-fold results" })).toHaveCount(0);
  await page.getByRole("button", { name: "Load per-fold results" }).click(); await expect(page.getByRole("region", { name: "Per-fold results" })).toBeVisible();
  expect(seen.filter(r => r.path.endsWith("/trials"))).toHaveLength(1);
});

test("uncertainty defaults to unverified and a synthetic assumption must be explicit", async ({ page }) => {
  await backend(page); await open(page);
  await expect(page.getByLabel("Inferential assumption (preregistered)")).toHaveValue("UNVERIFIED");
  await expect(page.locator("#lab-unc")).toContainText("finite variance or symmetry alone does not justify inference");
  await page.getByLabel("Inferential assumption (preregistered)").selectOption("SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS");
  await expect(page.getByLabel("Inferential assumption (preregistered)")).toHaveValue("SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS");
});
