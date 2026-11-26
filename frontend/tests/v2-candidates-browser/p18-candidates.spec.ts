import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
// Every success payload below was produced by the real P18 backend (capture script build_candidate_fixtures.py); error bodies use the backend's own {detail:{code}} shape.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
test.setTimeout(120000);
let fx: Any;
test.beforeAll(() => { fx = JSON.parse(readFileSync(process.env.TR_P18_BROWSER_FIXTURE!, "utf8")); });
const B = "/api/v2/candidates";
const clone = (v: unknown): Any => JSON.parse(JSON.stringify(v));
const row = (s: Any) => ({ study_id: s.study_id, title: s.spec.title, state: s.state, adoption_state: s.adoption_state });
interface Options { studies?: string[]; model?: string; capsError?: number; listError?: number; modelsError?: number; malformed?: boolean; mutateStudy?: (s: Any) => Any; mutateModel?: (m: Any) => Any; mutateCaps?: (c: Any) => Any; delay?: Record<string, number>; emptyList?: boolean }
interface Seen { method: string; path: string; body: Any }
async function backend(page: Page, o: Options = {}) {
  const seen: Seen[] = [];
  const keys = o.studies ?? ["tested"];
  const current: Record<string, Any> = {};
  if (!o.emptyList) for (const k of keys) if (!current[fx[k].study_id]) current[fx[k].study_id] = fx[k];
  let modelKey = o.model ?? "model_active";
  const modelView = () => { const m = clone(fx[modelKey]); return o.mutateModel ? o.mutateModel(m) : m; };
  const serves = () => fx[modelKey].serves_inference;
  await page.route(`**${B}/**`, async route => {
    const req = route.request(), u = new URL(req.url()), path = u.pathname.replace(B, ""); let body: Any = null; try { body = req.postDataJSON(); } catch { /* GET */ }
    seen.push({ method: req.method(), path, body });
    const reply = (b: unknown, status = 200, type = "application/json") => route.fulfill({ status, contentType: type, body: typeof b === "string" ? b : JSON.stringify(b) });
    const fail = (status: number, code: string) => reply({ detail: { schema_version: "P18_V1", code } }, status);
    const delay = o.delay?.[path]; if (delay) await new Promise(r => setTimeout(r, delay));
    if (o.malformed) return reply({ schema_version: "P18_V1", state: "HACK", extra: true });
    const study = (v: Any) => reply(o.mutateStudy ? o.mutateStudy(clone(v)) : v);
    if (path === "/capabilities") return o.capsError ? fail(o.capsError, o.capsError === 403 ? "CANDIDATE_MODELS_DISABLED" : "CANDIDATE_INPUTS_UNAVAILABLE") : reply(o.mutateCaps ? o.mutateCaps(clone(fx.capabilities)) : fx.capabilities);
    if (path === "/studies" && req.method() === "GET") return o.listError ? fail(o.listError, "CANDIDATE_INPUTS_UNAVAILABLE") : reply({ schema_version: "P18_V1", studies: Object.values(current).map(row) });
    if (path === "/studies" && req.method() === "POST") { current[fx.registered.study_id] = fx.registered; return study(fx.registered); }
    const m = /^\/studies\/(exp_[0-9a-f]{24})(\/.*)?$/.exec(path);
    if (m) {
      const [, id, rest] = m;
      if (!rest) return current[id] ? study(current[id]) : fail(404, "EXPERIMENT_NOT_FOUND");
      for (const [suffix, stage] of [["lock", "locked"], ["search", "searched"], ["test", "tested"]]) if (rest === "/" + suffix) { current[id] = fx[stage]; return study(fx[stage]); }
      if (rest === "/reproduce") return reply(body.target === "TEST" ? fx.reproduce_test : fx.reproduce_trial);
      if (rest.startsWith("/export")) return u.searchParams.get("format") === "csv" ? reply(fx.export_csv, 200, "text/csv") : reply(fx.export_json);
    }
    if (path === "/models" && req.method() === "GET") {
      if (o.modelsError) return fail(o.modelsError, "CANDIDATE_OPS_UNCONFIGURED");
      const v = modelView(); return reply({ schema_version: "P18_V1", namespace: "EXPERIMENTAL_CANDIDATE", models: o.emptyList ? [] : [{ model_id: v.model_id, study_id: v.study_id, state: v.state, serves_inference: v.serves_inference, labels: v.labels, method: v.identity?.method ?? null, validation_status: v.validation?.status ?? null }] });
    }
    if (/^\/models\/mdl_[0-9a-f]{24}$/.test(path)) return o.modelsError ? fail(o.modelsError, "CANDIDATE_OPS_UNCONFIGURED") : reply(modelView());
    if (path.endsWith("/infer")) return serves() ? reply(fx.infer) : fail(409, "MODEL_DISABLED_" + fx[modelKey].state);
    if (path.endsWith("/shadow")) { modelKey = "model_shadowed"; return reply(fx.shadow); }
    if (path.endsWith("/kill")) { modelKey = "killed"; return reply(fx.killed); }
    if (path.endsWith("/restore")) { if (modelKey !== "killed") return fail(409, "MODEL_NOT_KILLED"); modelKey = "restored"; return reply(fx.restored); }
    return fail(404, "NOT_FOUND");
  });
  return seen;
}
const tabs = (page: Page) => page.getByRole("tablist", { name: "Candidate model sections" });
async function ready(page: Page) { await page.goto("/candidates"); await expect(page.getByRole("heading", { name: "Candidate models", exact: true })).toBeVisible(); await expect(page.getByTestId("cap-phase")).toContainText(/active|BLOCKED|OFFLINE|unavailable/); }
async function openStudy(page: Page, o: Options = {}, key = "tested") {
  const seen = await backend(page, { studies: [key], ...o }); await ready(page);
  await page.getByLabel("Registered studies").selectOption(fx[key].study_id); await expect(page.getByTestId("cand-state")).toBeVisible(); return seen;
}
const go = async (page: Page, name: string) => { await tabs(page).getByRole("tab", { name, exact: true }).click(); };
const panel = (page: Page) => page.getByRole("tabpanel");
const BANNER = /EXPERIMENTAL — not a ranking\. Candidate scores never change or blend into the production legacy_v1 score/;

test("empty registry: honest empty state, permanent banner, synthetic label and read-only requests", async ({ page }) => {
  const seen = await backend(page, { emptyList: true }); await ready(page);
  await expect(page.getByTestId("studies-empty")).toBeVisible(); await expect(page.getByTestId("experimental-banner")).toContainText(BANNER); await expect(page.getByTestId("synthetic-label")).toHaveText("SYNTHETIC_EXAMPLE");
  expect(seen.every(s => s.method === "GET")).toBe(true);
  await page.getByText("Preregister a new candidate study").click(); await expect(page.getByRole("button", { name: "Register study" })).toBeEnabled();
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
  await go(page, "Shadow monitoring"); await expect(page.getByTestId("models-empty")).toBeVisible();
});
test("the banner is permanent in every state, including failures", async ({ page }) => {
  for (const o of [{ capsError: 500 }, { capsError: 403 }, { malformed: true }] as Options[]) { await backend(page, o); await page.goto("/candidates"); await expect(page.getByTestId("experimental-banner")).toContainText(BANNER); await page.unrouteAll(); }
  await openStudy(page, {}, "invalidated"); await expect(page.getByTestId("experimental-banner")).toContainText(BANNER);
  expect(await page.getByText(BANNER).count()).toBe(1);
});
test("tested study: every section renders the backend verdict with honest labels", async ({ page }) => {
  await openStudy(page);
  await expect(page.getByTestId("cand-state")).toContainText("Test evaluated"); await expect(page.getByTestId("cand-state")).toContainText("Unverified shadow only");
  // (a) definitions
  await expect(panel(page)).toContainText("Preregistered hypothesis"); await expect(panel(page)).toContainText(fx.spec.hypothesis); await expect(panel(page)).toContainText("Equal weight sector rel rank"); await expect(panel(page)).toContainText("Search budget");
  for (const t of ["Split plan", "Adoption rule", "Candidate definitions", "Horizon (sessions)"]) await expect(panel(page)).toContainText(t);
  // (b) diagnostics
  await go(page, "Diagnostics");
  for (const id of ["diag-factor-correlation", "diag-redundancy", "diag-missingness-by-sector", "diag-cohort-sizes", "diag-ties", "diag-rank-stability-and-drift", "diag-volatility-regimes", "diag-sensitivity", "diag-data-quality"]) await expect(page.getByTestId(id).first()).toBeVisible();
  for (const id of ["diag-factor-correlation", "diag-missingness-by-sector", "diag-cohort-sizes", "diag-ties", "diag-volatility-regimes", "diag-data-quality"]) { const t = page.getByTestId(id).first(); await expect(t).toContainText("Observation window"); await expect(t).toContainText("Information cutoff"); await expect(t).toContainText("Validity"); }
  await expect(page.getByTestId("diag-validity-test")).toContainText(/Overall validity: Valid/);
  await expect(panel(page)).toContainText("Weight sensitivity"); await expect(panel(page)).toContainText("Window sensitivity"); await expect(panel(page)).toContainText("Outlier sensitivity"); await expect(panel(page)).toContainText("Corporate-action sensitivity");
  await expect(page.getByTestId("diag-redundancy").first()).toContainText("recommendation only");
  await panel(page).getByLabel("Research pool (selection window)").check(); await expect(page.getByTestId("diag-validity-pool")).toContainText(fx.tested.selection.diagnostics.observation_window[0]);
  await panel(page).getByLabel("Locked test window").check(); await expect(page.getByTestId("diag-validity-test")).toBeVisible();
  // (c) comparison
  await go(page, "Comparison");
  for (const t of ["Candidate (selected)", "Deterministic baseline", "legacy_v1 (saved generations)", "Candidate on legacy rows", "Not applicable"]) await expect(panel(page)).toContainText(t);
  await expect(page.getByTestId("time-shift-note")).toContainText("gating"); await expect(page.getByTestId("time-shift-note")).not.toContainText("not gating"); await expect(page.getByTestId("selection-null")).toContainText("threshold");
  await expect(panel(page)).toContainText("Time shift"); await expect(panel(page)).not.toContainText(/non-gating/i);
  // (d) trials
  await go(page, "Trials");
  await expect(page.getByTestId("multiple-testing")).toContainText("UNVERIFIED: no p-value or CI");
  await expect(panel(page).getByRole("table", { name: "Trial history" }).locator("tbody tr")).toHaveCount(fx.tested.trials.length);
  // (e) adoption
  await go(page, "Adoption");
  await expect(page.getByTestId("adoption-state")).toHaveText("Unverified shadow only"); await expect(page.getByTestId("promotion-blocked")).toContainText("Promotion BLOCKED");
  for (const r of fx.tested.test.adoption.passed) await expect(panel(page)).toContainText(r.replaceAll("_", " ").toLowerCase().replace(/^./, (c: string) => c.toUpperCase()));
  // (f) provenance
  await go(page, "Provenance");
  for (const h of [fx.tested.selection.artifact_hash, fx.tested.manifest.spec_hash, fx.tested.manifest.manifest_hash, fx.tested.manifest.fingerprint.digest, fx.tested.manifest.code_hash]) await expect(panel(page)).toContainText(h);
  await expect(panel(page)).toContainText("SYNTHETIC_ONLY"); await expect(panel(page)).toContainText("Locked test window"); await expect(panel(page)).toContainText(fx.model_active.identity.parameter_hash);
  // (h) capabilities
  await go(page, "Capabilities");
  const caps = fx.capabilities.capabilities;
  await expect(panel(page).getByRole("row", { name: /CORE_NON_EVENT/ })).toContainText("AVAILABLE");
  for (const name of ["EVENT_CONDITIONED", "RELATIONSHIP_CONDITIONED"]) { const r = panel(page).getByRole("row", { name: new RegExp(name) }); await expect(r).toContainText("BLOCKED"); for (const reason of caps[name].reasons) await expect(r).toContainText(reason); }
  // (i) methodology
  await go(page, "Methodology");
  for (const l of fx.capabilities.limitations) await expect(panel(page)).toContainText(l.slice(0, 60));
  for (const v of Object.values(fx.capabilities.versions)) await expect(panel(page)).toContainText(String(v));
});
test("chart and table equivalence: bar values equal the table values they summarise", async ({ page }) => {
  await openStudy(page); await go(page, "Comparison");
  const metrics = fx.tested.test.metrics;
  const chart = panel(page).locator("figure", { hasText: "Mean rank IC by scorer" });
  await expect(chart.locator("svg[role=img]")).toHaveAttribute("aria-label", /Mean rank IC by scorer/); await chart.locator("summary").click();
  const rows = chart.getByRole("table").locator("tbody tr");
  const expected = [metrics.candidate, metrics.baseline, metrics.legacy_v1, metrics.candidate_on_legacy_rows].map((d: Any) => d.mean_ic.toFixed(3));
  await expect(rows).toHaveCount(4);
  for (let i = 0; i < 4; i++) await expect(rows.nth(i).locator("td").first()).toHaveText(expected[i]);
  const main = panel(page).getByRole("table", { name: "Candidate, baseline and legacy_v1 comparison" });
  for (const [i, d] of [metrics.candidate, metrics.baseline, metrics.legacy_v1, metrics.candidate_on_legacy_rows].entries()) await expect(main.locator("tbody tr").nth(i)).toContainText(d.mean_ic.toFixed(4));
  await go(page, "Diagnostics");
  const pooled = fx.tested.test.diagnostics.factor_correlation.pooled_spearman, fig = panel(page).locator("#diag-test-h ~ div").first();
  void fig;
  const matrix = page.getByTestId("diagnostics-test").getByRole("table", { name: "Pooled Spearman correlation matrix" }).first();
  for (const [pair, v] of Object.entries(pooled) as [string, number][]) { const [a, b] = pair.split("|"); const r = matrix.locator("tbody tr").filter({ has: page.getByRole("rowheader", { name: a, exact: true }) }); const col = (await matrix.locator("thead th").allTextContents()).indexOf(b); await expect(r.locator("td").nth(col - 1)).toHaveText(v.toFixed(4)); }
  const cfig = page.getByTestId("diagnostics-test").locator("figure", { hasText: "Absolute pooled correlation by factor pair" }).first(); await cfig.locator("summary").click();
  const crow = cfig.getByRole("table").locator("tbody tr");
  await expect(crow).toHaveCount(Object.keys(pooled).length);
  for (const [i, v] of (Object.values(pooled) as number[]).entries()) await expect(crow.nth(i).locator("td").first()).toHaveText(Math.abs(v).toFixed(3));
  const regime = page.getByTestId("diagnostics-test").locator("figure", { hasText: "Regime timeline" }).first(); await regime.locator("summary").click();
  await expect(regime.getByRole("table")).toBeVisible();
});
test("keyboard: tabs use roving focus with arrows, Home and End, and the panel is reachable", async ({ page }) => {
  await openStudy(page);
  const first = tabs(page).getByRole("tab", { name: "Definitions" }); await first.focus();
  await page.keyboard.press("ArrowRight"); await expect(tabs(page).getByRole("tab", { name: "Diagnostics" })).toBeFocused(); await expect(tabs(page).getByRole("tab", { name: "Diagnostics" })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End"); await expect(tabs(page).getByRole("tab", { name: "Methodology" })).toBeFocused();
  await page.keyboard.press("ArrowRight"); await expect(first).toBeFocused();
  await page.keyboard.press("ArrowLeft"); await expect(tabs(page).getByRole("tab", { name: "Methodology" })).toBeFocused();
  await page.keyboard.press("Home"); await expect(first).toBeFocused();
  expect(await tabs(page).getByRole("tab").evaluateAll(els => els.map(e => e.getAttribute("tabindex")))).toEqual(["0", "-1", "-1", "-1", "-1", "-1", "-1", "-1", "-1"]);
  await page.keyboard.press("Tab"); await expect(panel(page)).toBeFocused();
  for (const t of await tabs(page).getByRole("tab").all()) { const c = await t.getAttribute("aria-controls"); expect(c).toBeTruthy(); }
});
for (const width of [390, 768, 1024, 1440]) {
  test(`reflow and zero axe violations at ${width}px for every section`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 }); await openStudy(page, { model: "model_active" });
    for (const name of ["Definitions", "Diagnostics", "Comparison", "Trials", "Adoption", "Provenance", "Shadow monitoring", "Capabilities", "Methodology"]) {
      await go(page, name);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${name} overflow at ${width}`).toBe(true);
      const res = await new AxeBuilder({ page }).analyze(); expect(res.violations.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(" ")).slice(0, 3).join(" | ")}`), `${name} axe at ${width}`).toEqual([]);
    }
  });
}
test("kill and restore dialogs trap focus, validate the reason, restore focus and withhold inference", async ({ page }) => {
  const seen = await openStudy(page); await go(page, "Shadow monitoring");
  await expect(page.getByTestId("model-state")).toHaveText("Shadow active");
  await page.getByRole("button", { name: "Preview latest-session scores" }).click(); await expect(page.getByTestId("inference-preview")).toContainText("EXPERIMENTAL_NOT_A_RANKING");
  const rows = page.getByTestId("inference-preview").locator("tbody tr"); await expect(rows).toHaveCount(fx.infer.scores.length);
  const kill = page.getByRole("button", { name: "Kill model" }); await kill.focus(); await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Kill this experimental model?" }); await expect(dialog).toBeVisible();
  const reason = dialog.getByRole("textbox"); await expect(reason).toBeFocused();
  const confirm = dialog.getByRole("button", { name: "Kill model" }); await expect(confirm).toBeDisabled();
  await reason.fill("<b>"); await expect(confirm).toBeDisabled(); await reason.fill("operator drill");
  await expect(confirm).toBeEnabled(); await page.keyboard.press("Shift+Tab"); await expect(confirm).toBeFocused();   // wraps from the first control to the last
  await page.keyboard.press("Tab"); await expect(reason).toBeFocused();
  await page.keyboard.press("Escape"); await expect(dialog).not.toBeVisible(); await expect(kill).toBeFocused();
  expect(seen.some(s => s.path.endsWith("/kill"))).toBe(false);
  await kill.click(); await dialog.getByRole("textbox").fill("operator drill"); await dialog.getByRole("button", { name: "Kill model" }).click();
  await expect(page.getByTestId("model-state")).toHaveText("Killed"); await expect(page.getByTestId("model-state")).toBeFocused();
  expect(seen.find(s => s.path.endsWith("/kill"))?.body).toEqual({ reason: "operator drill" });
  await expect(page.getByTestId("inference-withheld")).toBeVisible(); await expect(page.getByTestId("inference-preview")).toHaveCount(0); await expect(page.getByRole("button", { name: "Preview latest-session scores" })).toBeDisabled(); await expect(kill).toBeDisabled();
  const restore = page.getByRole("button", { name: "Restore model" }); await expect(restore).toBeEnabled(); await restore.click();
  const rd = page.getByRole("dialog", { name: "Restore this experimental model?" }); await expect(rd).toBeVisible(); await rd.getByRole("textbox").fill("drill over"); await rd.getByRole("button", { name: "Restore model" }).click();
  await expect(page.getByTestId("model-state")).toHaveText("Shadow active"); expect(seen.find(s => s.path.endsWith("/restore"))?.body).toEqual({ reason: "drill over" });
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});
test("shadow hint appears while generations remain", async ({ page }) => {
  await openStudy(page); await go(page, "Shadow monitoring");
  await page.route(`**${B}/models/*/shadow`, route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...fx.shadow, remaining: 7 }) }));
  await page.getByRole("button", { name: "Run shadow monitoring" }).click(); await expect(page.getByTestId("shadow-remaining")).toContainText("7 generations remaining — run again");
});
test("reproduction offers the sealed artifact refit", async ({ page }) => {
  const seen = await openStudy(page); await go(page, "Methodology");
  await panel(page).getByLabel("Reproduction target").selectOption("ARTIFACT"); await panel(page).getByRole("button", { name: "Reproduce", exact: true }).click(); await expect(page.getByTestId("reproduction")).toBeVisible();
  expect(seen.find(s => s.path.endsWith("/reproduce"))?.body).toEqual({ target: "ARTIFACT" });
});
test("shadow run shows the scan runs, drift history and the pinned production method", async ({ page }) => {
  const seen = await openStudy(page); await go(page, "Shadow monitoring");
  await page.getByRole("button", { name: "Run shadow monitoring" }).click(); await expect(page.getByTestId("model-state")).toBeFocused();
  expect(seen.find(s => s.path.endsWith("/shadow"))?.body).toEqual({ confirm_single_use: true });
  const table = page.getByRole("table", { name: "Shadow run history" }); await expect(table.locator("tbody tr")).toHaveCount(fx.model_shadowed.shadow_history.length);
  await expect(table.locator("tbody tr").first()).toContainText(fx.model_shadowed.shadow_history[0].scan_run_id); await expect(table.locator("tbody tr").first()).toContainText("legacy_v1");
  await expect(panel(page)).toContainText("Pinned production method"); await expect(panel(page)).toContainText("legacy_v1 (unchanged)");
});
for (const [state, key, restoreEnabled] of [["Killed", "killed", true], ["Killed global", "killed_global", false], ["Disabled drift", "drift_disabled", false], ["Disabled rights", "disabled_rights", false], ["Disabled method changed", "method_changed", false]] as [string, string, boolean][]) {
  test(`model state ${state} withholds inference and offers the right actions`, async ({ page }) => {
    await openStudy(page, { model: key }); await go(page, "Shadow monitoring");
    await expect(page.getByTestId("model-state")).toHaveText(state); await expect(page.getByTestId("inference-withheld")).toBeVisible();
    if (fx[key].withheld) await expect(page.getByRole("button", { name: "Preview latest-session scores" })).toHaveCount(0); else await expect(page.getByRole("button", { name: "Preview latest-session scores" })).toBeDisabled();
    if (fx[key].withheld) { await expect(page.getByTestId("model-withheld")).toBeVisible(); await expect(page.getByRole("button", { name: "Restore model" })).toHaveCount(0); expect(await panel(page).innerText()).not.toMatch(/-?\d+\.\d{4}/); }
    else await expect(page.getByRole("button", { name: "Restore model" })).toBeEnabled({ enabled: restoreEnabled });
    expect(await page.getByTestId("model-state").evaluate(e => e.parentElement?.textContent ?? "")).toMatch(/\S{10}/);
    if (key === "drift_disabled") await expect(page.getByRole("table", { name: "Shadow run history" })).toContainText("Factor distribution drift");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  });
}
for (const [label, key, adoption, text] of [["rejected at selection", "rejected", "Rejected", /ended at selection|Does not beat deterministic baseline/i], ["blocked", "blocked", "Blocked", /Insufficient test dates/], ["registered only", "registered_only", "Not evaluated", /No adoption verdict yet/], ["locked only", "locked_only", "Not evaluated", /No adoption verdict yet/]] as [string, string, string, RegExp][]) {
  test(`${label}: adoption outcome is exhaustive and promotion stays blocked`, async ({ page }) => {
    await openStudy(page, { model: "model_active" }, key); await go(page, "Adoption");
    await expect(page.getByTestId("adoption-state")).toHaveText(adoption); await expect(panel(page)).toContainText(text); await expect(page.getByTestId("promotion-blocked")).toBeVisible();
    await expect(panel(page).getByRole("region", { name: "Passed clauses" })).toBeVisible(); await expect(panel(page).getByRole("region", { name: "Failed clauses" })).toBeVisible(); await expect(panel(page).getByRole("region", { name: "Blocked clauses" })).toBeVisible();
    await go(page, "Shadow monitoring"); await expect(page.getByTestId("shadow-no-model")).toBeVisible();
    await go(page, "Comparison"); if (key !== "blocked") await expect(page.getByTestId("comparison-empty")).toBeVisible();
    await go(page, "Diagnostics"); if (key !== "blocked") await expect(panel(page)).toContainText("NOT_REQUESTED");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  });
}
test("blocked study lists every blocking reason and still withholds a verdict", async ({ page }) => {
  await openStudy(page, {}, "blocked"); await go(page, "Adoption");
  for (const reason of fx.blocked.test.adoption.blocked) await expect(panel(page)).toContainText(reason.replaceAll("_", " ").toLowerCase().replace(/^./, (c: string) => c.toUpperCase()));
  await go(page, "Comparison"); await expect(panel(page)).toContainText("Candidate (selected)");   // metrics exist, but no verdict is derived from them
});
for (const key of ["invalidated", "method_changed_study"]) {
  test(`${key}: results are withheld with no numbers and exports are disabled`, async ({ page }) => {
    await openStudy(page, {}, key);
    await expect(page.getByTestId("cand-state")).toContainText("Invalidated");
    for (const name of ["Diagnostics", "Comparison", "Trials", "Adoption", "Provenance"]) { await go(page, name); await expect(page.getByTestId("withheld")).toContainText("results withheld"); const t = (await panel(page).innerText()); expect(t, name).not.toMatch(/-?\d+\.\d{3,}/); await expect(panel(page).getByRole("table")).toHaveCount(0); }
    await go(page, "Methodology"); for (const b of ["Reproduce", "Export JSON", "Export CSV"]) await expect(panel(page).getByRole("button", { name: b })).toBeDisabled();
    for (const b of ["Lock specification", "Run search", "Run locked test"]) await expect(page.getByRole("button", { name: b })).toBeDisabled();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  });
}
test("rights-denied 403 shows a blocked state and no workflow", async ({ page }) => {
  await backend(page, { capsError: 403 }); await page.goto("/candidates");
  await expect(page.getByTestId("blocked-note")).toBeVisible(); await expect(page.getByRole("alert").filter({ hasText: /not enabled|rights/i }).first()).toBeVisible(); await expect(page.getByRole("button", { name: "Register study" })).toHaveCount(0); await expect(page.getByTestId("experimental-banner")).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});
for (const status of [409, 422, 429, 500, 503]) test(`server ${status} on capabilities shows an explicit failure and no workflow`, async ({ page }) => {
  await backend(page, { capsError: status }); await page.goto("/candidates"); await expect(page.getByRole("alert").filter({ hasText: /./ }).first()).toBeVisible(); await expect(page.getByRole("button", { name: "Register study" })).toHaveCount(0); await expect(page.getByTestId("experimental-banner")).toBeVisible();
});
test("partial state: a failing model store does not hide the studies", async ({ page }) => {
  await openStudy(page, { modelsError: 503 }); await expect(page.getByTestId("partial-note")).toBeVisible(); await go(page, "Shadow monitoring"); await expect(page.getByTestId("model-state")).toHaveCount(0);
  await go(page, "Definitions"); await expect(panel(page)).toContainText("Preregistered hypothesis");
});
test("offline: results are marked stale and mutations are disabled", async ({ page, context }) => {
  await openStudy(page); await context.setOffline(true);
  await expect(page.getByTestId("offline-note")).toBeVisible(); await expect(page.getByRole("button", { name: "Run locked test" })).toBeDisabled(); await expect(page.getByRole("button", { name: "Reload server state" })).toBeDisabled();
  await go(page, "Methodology"); await expect(panel(page).getByRole("button", { name: "Export JSON" })).toBeDisabled();
  await context.setOffline(false); await expect(page.getByTestId("offline-note")).toHaveCount(0);
});
test("fetch failure while online yields the offline phase, not a crash", async ({ page }) => {
  await page.route(`**${B}/**`, route => route.abort("connectionrefused")); await page.goto("/candidates");
  await expect(page.getByRole("alert").filter({ hasText: /Offline or unreachable/ }).first()).toBeVisible(); await expect(page.getByTestId("experimental-banner")).toBeVisible(); await expect(page.getByTestId("cap-phase")).toContainText("OFFLINE");
});
test("stale: a failed action marks the open study unverified and disables further steps", async ({ page }) => {
  const seen = await backend(page, { studies: ["registered_only"] }); await ready(page);
  await page.getByLabel("Registered studies").selectOption(fx.registered_only.study_id); await expect(page.getByTestId("cand-state")).toContainText("Registered");
  await page.route(`**${B}/studies/*/lock`, route => route.abort("connectionrefused"));
  await page.getByRole("button", { name: "Lock specification" }).click(); await expect(page.getByRole("alert").filter({ hasText: /Check the server state/ }).first()).toBeVisible();
  void seen;
});
for (const [label, mutate] of [
  ["a p-value", (s: Any) => { s.selection.multiple_testing.p_value = 0.01; return s; }], ["a confidence interval", (s: Any) => { s.test.metrics.candidate.ci_low = -0.1; return s; }],
  ["a true claim flag", (s: Any) => { s.claims.predictive_value_demonstrated = true; return s; }], ["production.changed", (s: Any) => { s.production.changed = true; return s; }], ["a promoted status", (s: Any) => { s.promotion.status = "PROMOTED"; return s; }],
] as [string, (s: Any) => Any][]) test(`a response carrying ${label} is discarded and an error is shown instead`, async ({ page }) => {
  const seen = await backend(page, { mutateStudy: mutate }); await ready(page);
  await page.getByLabel("Registered studies").selectOption(fx.tested.study_id);
  await expect(page.getByRole("alert").filter({ hasText: /did not match its contract/ }).first()).toBeVisible(); await expect(page.getByTestId("cand-state")).toHaveCount(0); void seen;
  await expect(page.getByText(/-?\d\.\d{4}/)).toHaveCount(0);
});
test("a malformed payload is discarded", async ({ page }) => {
  await backend(page, { malformed: true }); await page.goto("/candidates"); await expect(page.getByRole("alert").filter({ hasText: /contract/ }).first()).toBeVisible(); await expect(page.getByText("HACK", { exact: true })).toHaveCount(0);
});
test("capabilities carrying inference is discarded", async ({ page }) => {
  await backend(page, { mutateCaps: c => { c.defaults.p_value = 0.01; return c; } }); await page.goto("/candidates"); await expect(page.getByRole("alert").filter({ hasText: /contract/ }).first()).toBeVisible();
});
test("a stale response never overwrites a newer one", async ({ page }) => {
  await backend(page, { studies: ["tested", "rejected"], delay: { [`/studies/${fx.tested.study_id}`]: 2500 } }); await ready(page);
  const select = page.getByLabel("Registered studies");
  await select.selectOption(fx.tested.study_id); await select.selectOption(fx.rejected.study_id);
  await expect(page.getByTestId("cand-state")).toContainText("Rejected at selection"); await page.waitForTimeout(3200); await expect(page.getByTestId("cand-state")).toContainText("Rejected at selection");
});
test("full workflow: register, lock, search, confirmed single-use test, reproduce and both exports", async ({ page }) => {
  const seen = await backend(page, { emptyList: true }); await ready(page);
  await page.getByText("Preregister a new candidate study").click();
  await page.getByRole("button", { name: "Register study" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Registered");
  const reg = seen.find(s => s.path === "/studies" && s.method === "POST")!.body;
  expect(reg.universe_id).toBe(fx.capabilities.defaults.universe_id); expect(reg.candidates).toHaveLength(2); expect(reg.baseline.legacy).toBe("LEGACY_V1_SAVED");
  await page.getByRole("button", { name: "Lock specification" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Locked"); await expect(page.getByRole("heading", { name: "Study workflow" })).toBeFocused();
  await page.getByRole("button", { name: "Run search" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Selected test pending");
  const run = page.getByRole("button", { name: "Run locked test" }); await run.click();
  const dialog = page.getByRole("dialog"); await expect(dialog).toBeVisible(); await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused(); await page.keyboard.press("Escape"); await expect(dialog).not.toBeVisible(); await expect(run).toBeFocused();
  expect(seen.some(s => s.path.endsWith("/test"))).toBe(false);
  await run.click(); await dialog.getByRole("button", { name: "Evaluate once" }).click(); await expect(page.getByTestId("cand-state")).toContainText("Test evaluated");
  expect(seen.find(s => s.path.endsWith("/test"))?.body).toEqual({ confirm_single_use: true }); await expect(run).toBeDisabled();
  await go(page, "Methodology"); await panel(page).getByRole("button", { name: "Reproduce", exact: true }).click(); await expect(page.getByTestId("reproduction")).toContainText("reproduced exactly"); await expect(page.getByTestId("reproduction")).toContainText(fx.reproduce_test.recomputed_hash);
  await panel(page).getByLabel("Reproduction target").selectOption({ index: 1 }); await panel(page).getByRole("button", { name: "Reproduce", exact: true }).click(); await expect(page.getByTestId("reproduction")).toContainText(/Target t_/);
  for (const [name, ext] of [["Export JSON", "json"], ["Export CSV", "csv"]]) { const dl = page.waitForEvent("download"); await panel(page).getByRole("button", { name }).click(); expect((await dl).suggestedFilename()).toMatch(new RegExp(`^exp_[a-f0-9]{24}\\.${ext}$`)); }
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
  for (const s of seen) if (s.method === "POST") expect(s.body === null || typeof s.body === "object").toBe(true);
});
test("source strings remain literal text and nothing is persisted", async ({ page }) => {
  const payload = '<img src=x onerror="window.p18Injected=true">';
  await openStudy(page, { mutateStudy: s => { s.limitations.push(payload); s.spec.hypothesis = payload; return s; }, mutateCaps: c => { c.limitations.push(payload); return c; } });
  await expect(panel(page)).toContainText("<img src=x"); expect(await page.locator("main img, [role=tabpanel] img").count()).toBe(0);
  await go(page, "Methodology"); await expect(panel(page)).toContainText("<img src=x"); expect(await page.evaluate(() => (window as Any).p18Injected)).toBeUndefined();
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length, document.cookie])).toEqual([0, 0, ""]);
});
test("no browser storage write happens during a full session", async ({ page }) => {
  await page.addInitScript(() => { const w: string[] = []; (window as Any).__writes = w; const set = Storage.prototype.setItem; Storage.prototype.setItem = function (k: string, v: string) { w.push(k); return set.call(this, k, v); }; });
  await openStudy(page); for (const t of ["Diagnostics", "Comparison", "Shadow monitoring", "Methodology"]) await go(page, t);
  expect((await page.evaluate(() => (window as Any).__writes as string[])).filter(k => !k.startsWith("trendradar.density"))).toEqual([]);
});

for (const controlled of [false, true]) test(`observation request is explicit: controlled=${controlled}`, async ({ page }) => {
  const seen = await backend(page, { emptyList: true }); await ready(page);
  await page.getByText("Preregister a new candidate study").click();
  const checkbox = page.getByRole("checkbox", { name: "Use declared stable-direction synthetic fixture" });
  await expect(checkbox).not.toBeChecked();
  await expect(checkbox).toHaveAttribute("aria-describedby", "observation-assumption");
  await expect(page.locator("#observation-assumption")).toContainText("does not validate");
  if (controlled) { await checkbox.focus(); await page.keyboard.press("Space"); await expect(checkbox).toBeChecked(); }
  await page.getByRole("button", { name: "Register study" }).click();
  await expect.poll(() => seen.find(x => x.path === "/studies" && x.method === "POST")?.body.adoption.observation_domain).toBe(controlled ? "CONTROLLED_SYNTHETIC_STABLE_DIRECTION" : "UNVERIFIED");
});

for (const status of [403, 500]) test(`capability reload ${status} withdraws active controls and old results`, async ({ page }) => {
  const options: Options = { studies: ["tested"] };
  await backend(page, options); await ready(page);
  await page.getByLabel("Registered studies").selectOption(fx.tested.study_id);
  await expect(page.getByTestId("cand-state")).toBeVisible();
  options.capsError = status;
  await page.getByRole("button", { name: "Reload server state" }).click();
  await expect(page.getByTestId("cap-phase")).toContainText(status === 403 ? "BLOCKED" : "unavailable");
  await expect(page.getByTestId("cap-phase")).not.toContainText("research is active");
  await expect(page.getByTestId("cand-state")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Run locked test" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Register study" })).toHaveCount(0);
  await expect(page.getByTestId("inference-preview")).toHaveCount(0);
});

test("missing directional assertion and drift evidence explain BLOCKED without passed clauses", async ({ page }) => {
  await openStudy(page, { mutateStudy: s => {
    s.adoption_state = "BLOCKED"; s.model_id = null;
    s.test.adoption = { state: "BLOCKED", blocked: ["DIRECTIONAL_DOMAIN_ATTESTATION_MISMATCH", "FACTOR_DRIFT_EVIDENCE_UNAVAILABLE"], failed: [], passed: [], promotion: "BLOCKED" };
    s.test.controls.domain_attestation = { state: "BLOCKED", reason: "DIRECTIONAL_DOMAIN_ATTESTATION_MISMATCH" };
    return s;
  }});
  await go(page, "Adoption");
  await expect(page.getByTestId("adoption-state")).toHaveText("Blocked");
  await expect(panel(page)).toContainText("The dataset manifest has no matching generator assertion. Nothing was admitted.");
  await expect(panel(page)).toContainText("Requested domain");
  await expect(panel(page).getByRole("region", { name: "Passed clauses" })).toContainText("No clause passed.");
});

test("old inference cannot report an error or unlock a newer study read", async ({ page }) => {
  await backend(page, { studies: ["tested", "registered_only"], delay: { [`/studies/${fx.registered_only.study_id}`]: 2500 } }); await ready(page);
  await page.getByLabel("Registered studies").selectOption(fx.tested.study_id);
  await expect(page.getByTestId("cand-state")).toBeVisible(); await go(page, "Shadow monitoring");
  await page.route(`**${B}/models/*/infer`, async route => {
    await new Promise(r => setTimeout(r, 1500));
    try { await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: { schema_version: "P18_V1", code: "CANDIDATE_INPUTS_UNAVAILABLE" } }) }); } catch { /* an aborted obsolete response */ }
  });
  await page.getByRole("button", { name: "Preview latest-session scores" }).click();
  await expect(page.getByLabel("Experimental models")).toBeDisabled();
  // Force a stale-request boundary even though real users cannot change a disabled selector.
  const selected = page.getByLabel("Registered studies");
  await selected.evaluate(el => { (el as HTMLSelectElement).disabled = false; });
  await selected.selectOption(fx.registered_only.study_id);
  await page.waitForTimeout(1700);
  await expect(page.getByRole("button", { name: "Reload server state" })).toBeDisabled();
  await expect(page.getByRole("alert").filter({ hasText: /unavailable|Check the server state/i })).toHaveCount(0);
  await expect(page.getByTestId("cand-state")).toContainText("Registered");
  await expect(page.getByTestId("inference-preview")).toHaveCount(0);
});

test("empty numeric drafts remain editable and validation focuses its explanation", async ({ page }) => {
  await backend(page, { emptyList: true }); await ready(page); await page.getByText("Preregister a new candidate study").click();
  const horizon = page.getByLabel("Horizon (sessions)");
  await horizon.fill(""); await expect(horizon).toHaveValue("");
  await page.getByRole("button", { name: "Register study" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /Horizon must/ })).toBeVisible();
  await expect(page.locator("#cand-errors")).toBeFocused();
  await horizon.fill("5"); await expect(horizon).toHaveValue("5");
});

test("an empty control seed names the invalid field and focuses validation", async ({ page }) => {
  await backend(page, { emptyList: true }); await ready(page);
  await page.getByText("Preregister a new candidate study").click();
  await page.getByText("Adoption rule, split plan and controls", { exact: true }).click();
  await page.getByLabel("Control seed").fill("");
  await page.getByRole("button", { name: "Register study" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /Control seed must be a whole number/ })).toBeVisible();
  await expect(page.locator("#cand-errors")).toBeFocused();
});
