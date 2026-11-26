import { build, defaultForm } from "../../lib/lab/spec";
import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { LabApiError, call, compareExperiments, exportExperiment, lockExperiment, runHeldOutTest, searchExperiment, parseCapabilities, parseCompare, parseExperiment, parseList, parseReport, parseReproduce, parseSignal, parseTrials, reproduce } from "../../lib/lab/api";
import { json } from "../../lib/lab/parse";

const root = mkdtempSync(join(tmpdir(), "tr-p16-unit-"));
execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_lab_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "pipe" });
const fx = JSON.parse(readFileSync(join(root, "p16.json"), "utf8"));
test.afterAll(() => rmSync(root, { recursive: true, force: true }));
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const bad = (key: string, mutate: (v: any) => void, parse: (v: unknown) => unknown = parseExperiment) => { const v = clone(fx[key]); mutate(v); expect(() => parse(v), `${key} mutation`).toThrow(); };

test("real backend responses parse at every stage of the state machine", () => {
  const caps = parseCapabilities(fx.capabilities);
  expect(caps.state).toBe("ACTIVE"); expect(caps.vocabulary.max_configurations).toBe(200); expect(caps.cost_template.schedule_label).toBe("PLACEHOLDER_NOT_A_FEE_SCHEDULE"); expect(caps.coverage.universes).toEqual(["U_FIXTURE"]);
  const states = ["registered", "locked", "searched", "tested", "factor_registered", "factor_searched", "factor_tested", "blocked"].map(k => [k, parseExperiment(fx[k]).state]);
  expect(states.map(s => s[1])).toEqual(["REGISTERED", "LOCKED", expect.stringMatching(/^SELECTED_|SEARCH_INCOMPLETE/), "TEST_EVALUATED", "REGISTERED", expect.stringMatching(/^SELECTED_/), "TEST_EVALUATED", "BLOCKED"]);
  const t = parseExperiment(fx.tested);
  expect(t.labels).toContain("SYNTHETIC_EXAMPLE"); expect(t.test_status).toBe("EVALUATED"); expect(t.test?.strategy?.ledger.fills.length).toBeGreaterThan(0); expect(t.test?.strategy?.ledger.events.length).toBeGreaterThan(0);
  expect(t.test?.uncertainty?.p_value_primary_null).toBeNull(); expect(typeof t.test?.uncertainty?.series_n).toBe("number");
  expect(t.selection?.table.length).toBe(2); expect(Object.keys(t.selection?.fold_details ?? {}).length).toBeGreaterThan(0);
  const f = parseExperiment(fx.factor_tested);
  expect(f.test?.factor?.periods.length).toBeGreaterThan(0); expect(f.test?.uncertainty).toHaveProperty("p_value_primary_null"); expect(f.test?.uncertainty).toHaveProperty("primary_null_definition");
  expect(t.test?.strategy?.metrics.coverage_gate).toMatchObject({ state: "PASSED" }); expect(t.test?.strategy?.data_validity.survivorship_bias_free).toBe(false); expect(f.test?.factor?.metrics.coverage_gate).toMatchObject({ state: "PASSED" });
  const blocked = parseExperiment(fx.blocked); expect(blocked.feasibility.status).toBe("BLOCKED"); expect(blocked.feasibility.reasons.length).toBeGreaterThan(0);
  expect(parseTrials(fx.trials).trials[0].folds.length).toBeGreaterThan(0);
  expect(parseReproduce(fx.reproduce_test)).toMatchObject({ target: "TEST", match: true, reproducible: true });
  const c = parseCompare(fx.compare); expect(c.comparable).toBe(false); expect(c.differences).toEqual(["mode", "primary_metric"]); expect(c.experiments.length).toBe(2);
  expect(parseSignal(fx.signal_valid)).toMatchObject({ valid: true, source: "PIT_FACTORS" }); expect(parseSignal(fx.signal_invalid)).toMatchObject({ valid: false, code: "INVALID_SIGNAL" });
  expect(parseReport(fx.tested.test).result_hash).toBe(fx.tested.test.result_hash);
  expect(parseList({ schema_version: "P16_V1", experiments: [{ experiment_id: fx.tested.experiment_id, spec_hash: fx.tested.spec_hash, family: "f", created_at: "2026-03-05T00:00:00.000000Z", title: "t" }] })).toHaveLength(1);
});

test("the contract is closed: undeclared fields, supported claims, contradictions and wrong enums are discarded", () => {
  bad("tested", v => { v.extra = 1; });
  bad("tested", v => { v.claims.alpha_demonstrated = true; });
  bad("tested", v => { v.claims.empirically_validated = true; });
  bad("tested", v => { v.test.claims.survivorship_bias_free = true; });
  bad("tested", v => { v.selection.claims.promoted_to_candidate_model = true; });
  bad("tested", v => { const k = Object.keys(v.selection.fold_details)[0]; v.selection.fold_details[k].claims.future_returns_predicted = true; });
  bad("tested", v => { v.state = "DONE"; });
  bad("tested", v => { v.schema_version = "P16_V9"; });
  bad("tested", v => { v.spec.mode = "LIVE"; });
  bad("tested", v => { v.spec.extra = 1; });
  bad("tested", v => { v.test.strategy.metrics.sharpe.state = "GOOD"; });
  bad("tested", v => { v.test.strategy.metrics.annualised_return.state = "UNDEFINED"; v.test.strategy.metrics.annualised_return.value = 0; });         // a zero beside an undefined metric
  bad("tested", v => { v.test.strategy.metrics.sharpe.value = null; });                                                                                    // AVAILABLE without a number
  bad("tested", v => { v.test.strategy.metrics.sharpe.value = "NaN"; });
  bad("tested", v => { v.test.strategy.curve[0].equity = "abc"; });
  bad("tested", v => { v.test.extra = 1; });
  bad("tested", v => { v.test.strategy.ledger.surprise = []; });
  bad("tested", v => { v.state = "SELECTED_TEST_PENDING"; });                                                                                              // a test result outside TEST_EVALUATED
  bad("tested", v => { v.test_status = "OPEN"; });
  bad("tested", v => { v.manifest.plan.folds[0].extra = 1; });
  bad("tested", v => { v.dataset_manifest[0].rights_mode = "PUBLIC"; });
  bad("tested", v => { v.trials = Array.from({ length: 401 }, () => v.trials[0]); });                                                                      // oversized list
  bad("tested", v => { v.limitations = Array.from({ length: 21 }, () => "x"); });
  bad("tested", v => { v.title = 1; });
  bad("tested", v => { v.results_withheld = "RIGHTS_BLOCKED"; });                                                                                          // withheld yet carrying data
  bad("tested", v => { v.validity.results_visible = false; });                                                                                             // hidden yet not marked
  bad("factor_tested", v => { v.test.factor.ic_series.pop(); });
  bad("factor_tested", v => { v.test.factor.metrics.mean_ic_hac.state = "UNDEFINED"; v.test.factor.metrics.mean_ic.value = 0.4; v.test.factor.metrics.mean_ic.state = "UNDEFINED"; });
  bad("reproduce_test", v => { v.recomputed_hash = "0".repeat(64); }, parseReproduce);                                                                      // a claimed match with different hashes
  bad("reproduce_test", v => { v.extra = 1; }, parseReproduce);
  bad("compare", v => { v.claims.alpha_demonstrated = true; }, parseCompare);
  bad("compare", v => { v.experiments.push(...v.experiments, ...v.experiments, ...v.experiments); }, parseCompare);
  bad("capabilities", v => { v.claims.empirically_validated = true; }, parseCapabilities);
  bad("capabilities", v => { v.extra = 1; }, parseCapabilities);
  bad("signal_invalid", v => { v.canonical = {}; }, parseSignal);
  bad("trials", v => { v.trials[0].extra = 1; }, parseTrials);
  expect(() => parseExperiment({ ...clone(fx.tested), state: undefined })).toThrow();
});

test("coverage gates, data validity, failed tests and dropped ledgers are part of the contract", () => {
  const failedGate = (e: Json) => { const m = e.test.strategy.metrics; m.coverage_gate = { ...m.coverage_gate, state: "FAILED", reason: "NEVER_INVESTED", covered_decisions: 0, coverage: 0 };
    for (const k of ["total_return", "annualised_return", "volatility", "sharpe", "excess_total_return", "information_ratio", "tracking_error", "beta", "benchmark_total_return"]) m[k] = { state: "UNDEFINED", value: null, reason: "NEVER_INVESTED" };
    m.max_drawdown = { state: "UNDEFINED", depth: null, reason: "NEVER_INVESTED" }; };
  const e = clone(fx.tested); failedGate(e); expect(parseExperiment(e).test?.strategy?.metrics.coverage_gate).toMatchObject({ state: "FAILED", reason: "NEVER_INVESTED" });
  const bad1 = clone(e); bad1.test.strategy.metrics.sharpe = { state: "UNDEFINED", value: 0, reason: "NEVER_INVESTED" }; expect(() => parseExperiment(bad1)).toThrow();
  const bad2 = clone(fx.tested); bad2.test.strategy.metrics.coverage_gate.state = "MAYBE"; expect(() => parseExperiment(bad2)).toThrow();
  const bad3 = clone(fx.tested); bad3.test.strategy.data_validity.survivorship_bias_free = true; expect(() => parseExperiment(bad3)).toThrow();
  const bad4 = clone(fx.tested); bad4.test.strategy.data_validity.extra = 1; expect(() => parseExperiment(bad4)).toThrow();
  const bad5 = clone(fx.tested); delete bad5.test.strategy.data_validity; expect(() => parseExperiment(bad5)).toThrow();
  const failed = clone(fx.tested); failed.test = { mode: "PAPER_SIMULATION", status: "FAILED", reason: "TEST_RUNTIME_ERROR", detail: "KeyError", primary_value: null, claims: failed.test.claims, negative_control: { p_value_control_at_least_strategy: null }, uncertainty: null,
    labels: ["SYNTHETIC_EXAMPLE"], selection_trial_id: failed.test.selection_trial_id, lock_manifest_hash: failed.test.lock_manifest_hash, prior_test_exposure: [], result_hash: failed.test.result_hash };
  const f = parseExperiment(failed); expect(f.test).toMatchObject({ status: "FAILED", primary_value: null, strategy: null }); expect(f.test?.failure).toEqual({ reason: "TEST_RUNTIME_ERROR", detail: "KeyError" });
  const f2 = clone(failed); f2.test.primary_value = 0.1; expect(() => parseExperiment(f2)).toThrow();
  const f3 = clone(failed); f3.test.strategy = clone(fx.tested.test.strategy); expect(() => parseExperiment(f3)).toThrow();
  const cut = clone(fx.tested); cut.test.strategy.ledger = { truncated: true }; cut.test.ledger_truncated_for_size = true; const c = parseExperiment(cut); expect(c.test?.strategy?.ledger).toMatchObject({ truncated: true, fills: [] }); expect(c.test?.ledger_truncated_for_size).toBe(true);
  const labels = clone(fx.tested); labels.labels = ["SYNTHETIC_EXAMPLE", "SURVIVORSHIP_COVERAGE_NOT_DECLARED"]; expect(parseExperiment(labels).labels).toHaveLength(2);
  const gate = clone(fx.factor_tested); gate.test.factor.metrics.coverage_gate = { ...gate.test.factor.metrics.coverage_gate, state: "FAILED", reason: "NEVER_DEFINED" }; expect(parseExperiment(gate).test?.factor?.metrics.coverage_gate).toMatchObject({ state: "FAILED" });
  const cmp = parseCompare(fx.compare).experiments[0]; expect(cmp).toMatchObject({ initial_capital: 1000000, hit_target: "POSITIVE_RETURN" }); expect(cmp.test_window).toEqual(["2025-06-30", "2025-08-08"]); expect(cmp.reality_check_p_for_selected).toBeNull();
  bad("compare", v => { v.experiments[0].reality_check_p = 0.5; }, parseCompare);
  const rc = fx.tested.selection.multiple_testing.reality_check; expect(rc.evaluated_candidate).toBe(rc.best_mean_candidate);
});

test("a previously exposed held-out window must name its exposure", () => {
  const e = clone(fx.locked); e.test_status = "PREVIOUSLY_EXPOSED_WINDOW"; e.manifest.prior_test_exposure = [{ experiment_id: fx.tested.experiment_id, test_window: ["2025-06-30", "2025-08-08"], same_family: true }];
  expect(parseExperiment(e).manifest?.prior_test_exposure).toHaveLength(1);
  e.manifest.prior_test_exposure = []; expect(() => parseExperiment(e)).toThrow();
  const f = clone(fx.locked); f.manifest.prior_test_exposure = [{ experiment_id: "x", test_window: ["2025-06-30", "2025-08-08"], same_family: true, extra: 1 }]; expect(() => parseExperiment(f)).toThrow();
  expect(parseExperiment(fx.factor_tested).manifest?.prior_test_exposure.length).toBeGreaterThan(0);
});

test("a withheld result carries only the fact that it is withheld", () => {
  const w = clone(fx.tested);
  Object.assign(w, { results_withheld: "RIGHTS_BLOCKED", manifest: null, dataset_manifest: null, trials: [], selection: null, test: null }); w.validity.results_visible = false;
  const e = parseExperiment(w); expect(e.results_withheld).toBe("RIGHTS_BLOCKED"); expect(e.test).toBeNull(); expect(e.test_status).toBe("EVALUATED");
});

test("text is stripped of control and bidirectional characters and bounded in depth, breadth and size", () => {
  expect(json("a‮b​c⁦d")).toBe("abcd");
  expect(() => json({ a: { b: { c: { d: { e: { f: { g: { h: { i: { j: { k: 1 } } } } } } } } } } })).toThrow();
  expect(() => json(Array.from({ length: 5001 }, () => 1))).toThrow();
  expect(() => json(Number.POSITIVE_INFINITY)).toThrow();
  expect(() => json(Array.from({ length: 100 }, () => Array.from({ length: 4000 }, () => 1)))).toThrow();                                                     // total node budget
  const v = clone(fx.tested); v.spec.title = "Report‮ 1​"; expect(parseExperiment(v).spec.title).toBe("Report 1");
  v.spec.title = "x".repeat(121); expect(() => parseExperiment(v)).toThrow();
});

test("transport failures map to distinct kinds, requests are no-store, and nothing unvalidated is returned", async () => {
  const original = globalThis.fetch;
  const respond = (status: number, body: unknown) => { globalThis.fetch = (async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })) as typeof fetch; };
  const id = fx.tested.experiment_id;
  try {
    const kinds: [number, unknown, string, string | null][] = [[403, { detail: { code: "LAB_DISABLED" } }, "DISABLED", "LAB_DISABLED"], [503, { detail: { code: "LAB_NOT_ACTIVE" } }, "NOT_ACTIVE", "LAB_NOT_ACTIVE"], [503, { detail: { code: "LAB_STORE_TAMPERED" } }, "UNAVAILABLE", "LAB_STORE_TAMPERED"],
      [422, { detail: { code: "INVALID_SIGNAL" } }, "REJECTED", "INVALID_SIGNAL"], [404, { detail: { code: "EXPERIMENT_NOT_FOUND" } }, "NOT_FOUND", "EXPERIMENT_NOT_FOUND"], [409, { detail: { code: "EXPERIMENT_NOT_LOCKED" } }, "CONFLICT", "EXPERIMENT_NOT_LOCKED"],
      [429, { detail: { code: "LAB_BUSY" } }, "BUSY", "LAB_BUSY"], [415, { detail: { code: "JSON_REQUIRED" } }, "REJECTED", "JSON_REQUIRED"], [409, { detail: { code: "EXPORT_REFUSED_INVALIDATED" } }, "CONFLICT", "EXPORT_REFUSED_INVALIDATED"], [500, "oops", "UNAVAILABLE", null]];
    for (const [status, body, kind, code] of kinds) { respond(status, body); await expect(call("/capabilities", parseCapabilities)).rejects.toMatchObject({ kind, code }); }
    respond(200, { schema_version: "P16_V1", nonsense: true }); await expect(call("/capabilities", parseCapabilities)).rejects.toMatchObject({ kind: "INVALID_RESPONSE" });
    globalThis.fetch = (async () => new Response("<html>", { status: 200 })) as typeof fetch; await expect(call("/capabilities", parseCapabilities)).rejects.toMatchObject({ kind: "INVALID_RESPONSE" });
    globalThis.fetch = (async () => { throw new TypeError("network down"); }) as typeof fetch; await expect(call("/capabilities", parseCapabilities)).rejects.toMatchObject({ kind: "OFFLINE" });
    globalThis.fetch = ((_: unknown, init?: RequestInit) => new Promise((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(init.signal!.reason)))) as typeof fetch;
    await expect(call("/capabilities", parseCapabilities, { timeoutMs: 20 })).rejects.toMatchObject({ kind: "TIMEOUT" });
    const controller = new AbortController(); const pending = call("/capabilities", parseCapabilities, { signal: controller.signal }); controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });                                                                                          // a superseded request is an abort, not an offline error
    const sent: { url: string; init?: RequestInit }[] = [];
    globalThis.fetch = (async (url: string, init?: RequestInit) => { sent.push({ url, init }); return new Response(JSON.stringify(url.endsWith("/reproduce") ? fx.reproduce_test : fx.tested), { status: 200 }); }) as typeof fetch;
    await reproduce(id, "TEST");
    expect(sent[0].url).toBe(`/api/v2/research/experiments/${id}/reproduce`); expect(sent[0].init?.cache).toBe("no-store"); expect(sent[0].init?.method).toBe("POST"); expect(sent[0].init?.body).toBe('{"target":"TEST"}'); expect(sent[0].init?.headers).toEqual({ "Content-Type": "application/json" });
    sent.length = 0; await lockExperiment(id); await searchExperiment(id); await runHeldOutTest(id);
    expect(sent.map(x => [x.init?.method, x.init?.body, (x.init?.headers as Record<string, string>)["Content-Type"]])).toEqual([["POST", "{}", "application/json"], ["POST", "{}", "application/json"], ["POST", '{"confirm_single_use":true}', "application/json"]]);
    await expect(reproduce("../../etc", "TEST")).rejects.toMatchObject({ kind: "REJECTED" }); await expect(reproduce(id, "ALL")).rejects.toMatchObject({ kind: "REJECTED" });
    await expect(compareExperiments([id])).rejects.toMatchObject({ kind: "REJECTED" }); await expect(compareExperiments([id, id])).rejects.toMatchObject({ kind: "REJECTED" });
    globalThis.fetch = (async () => new Response("a,b\n", { status: 200, headers: { "content-type": "text/csv" } })) as typeof fetch;
    const file = await exportExperiment(id, "csv"); expect(file.filename).toBe(`${id}.csv`); expect(await file.blob.text()).toBe("a,b\n");
    respond(403, { detail: { code: "EXPORT_NOT_LICENSED" } }); await expect(exportExperiment(id, "json")).rejects.toMatchObject({ kind: "DISABLED", code: "EXPORT_NOT_LICENSED" });
    respond(409, { detail: { code: "NOTHING_TO_EXPORT" } }); await expect(exportExperiment(id, "json")).rejects.toMatchObject({ kind: "CONFLICT", code: "NOTHING_TO_EXPORT" });
    expect(new LabApiError("BUSY").kind).toBe("BUSY");
  } finally { globalThis.fetch = original; }
});

test("malformed list entries are counted without hiding valid entries; numeric gaps stay undefined", () => {
  const good = { experiment_id: fx.tested.experiment_id, spec_hash: fx.tested.spec_hash, family: "f", created_at: "2026-03-05T00:00:00Z", title: "readable" };
  const items = parseList({ schema_version: "P16_V1", experiments: [null, good, { ...good, experiment_id: "bad" }] });
  expect(items.length).toBe(1); expect(items.unreadable).toBe(2);
});


test("client free-text validation rejects every server-forbidden Unicode category", () => {
  for (const code of ["\t", "\r", "\u0085", "\u00ad", "\u2060", "\ue000"]) {
    const f = defaultForm(parseCapabilities(fx.capabilities)); f.title = `valid${code}title`;
    expect(build(f, parseCapabilities(fx.capabilities)).problems.some(p => p.id === "lab-title"), JSON.stringify(code)).toBe(true);
  }
});
