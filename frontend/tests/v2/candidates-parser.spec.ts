import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { ensureFixtures } from "../v2-candidates-browser/fixtures";
import { LabApiError } from "../../lib/lab/api";
import * as api from "../../lib/candidates/api";
import { buildSpec, defaultForm } from "../../lib/candidates/spec";
test.setTimeout(900000);
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
let fx: Any;
test.beforeAll(() => { fx = JSON.parse(readFileSync(ensureFixtures(), "utf8")); });
const clone = (v: unknown): Any => JSON.parse(JSON.stringify(v));

test("backend P18 API JSON parses through every lifecycle and model state", () => {
  expect(api.parseCapabilities(fx.capabilities).capabilities.EVENT_CONDITIONED.state).toBe("BLOCKED");
  expect(api.parseCapabilities(fx.capabilities).capabilities.CORE_NON_EVENT.state).toBe("AVAILABLE");
  expect(["registered", "locked", "searched", "tested"].map(k => api.parseStudy(fx[k]).state)).toEqual(["REGISTERED", "LOCKED", "SELECTED_TEST_PENDING", "TEST_EVALUATED"]);
  expect(api.parseStudy(fx.tested).adoption_state).toBe("UNVERIFIED_SHADOW_ONLY");
  expect(api.parseStudy(fx.rejected).adoption_state).toBe("REJECTED");
  expect(api.parseStudy(fx.blocked).adoption_state).toBe("BLOCKED");
  expect(api.parseStudy(fx.registered_only).adoption_state).toBe("NOT_EVALUATED");
  expect(api.parseStudy(fx.invalidated).validity.results_visible).toBe(false);
  expect(api.parseList(fx.list)).toHaveLength(1);
  expect(api.parseList(fx.list_empty)).toHaveLength(0);
  expect(api.parseReproduction(fx.reproduce_test).match).toBe(true);
  expect(api.parseModels(fx.models)[0].state).toBe("SHADOW_ACTIVE");
  expect(["model_active", "model_shadowed", "killed", "restored", "killed_global", "disabled_rights", "method_changed", "drift_disabled"].map(k => api.parseModel(fx[k]).state))
    .toEqual(["SHADOW_ACTIVE", "SHADOW_ACTIVE", "KILLED", "SHADOW_ACTIVE", "KILLED_GLOBAL", "DISABLED_RIGHTS", "DISABLED_METHOD_CHANGED", "DISABLED_DRIFT"]);
  expect(api.parseInference(fx.infer).scores.length).toBeGreaterThan(10);
  expect(api.parseShadow(fx.shadow).processed.length).toBeGreaterThan(0);
});
test("withheld model views carry no detail and never serve", () => {
  const w = api.parseModel(fx.disabled_rights); expect(w.withheld).toBe(true); expect(w.identity).toBeNull();
  const bad = clone(fx.disabled_rights); bad.identity = { artifact_hash: "x" }; expect(() => api.parseModel(bad)).toThrow();
  const lie = clone(fx.disabled_rights); lie.state = "SHADOW_ACTIVE"; lie.serves_inference = true; expect(() => api.parseModel(lie)).toThrow();
  const noflag = clone(fx.model_active); delete noflag.withheld; expect(() => api.parseModel(noflag)).toThrow();
  expect(api.parseShadow(fx.shadow).remaining).toBeGreaterThanOrEqual(0);
});
test("a numeric p-value or confidence interval anywhere in a response is rejected", () => {
  const withKey = (path: (s: Any) => Any, key: string, value: unknown) => { const s = clone(fx.tested); path(s)[key] = value; return s; };
  for (const [key, value] of [["p_value", 0.01], ["adjusted_p", 0.2], ["ci_low", -0.1], ["confidence_interval", [0, 1]], ["significant", true], ["p_value", 0]]) {
    expect(() => api.parseStudy(withKey(s => s.selection.multiple_testing, key as string, value)), `${key} in multiple testing`).toThrow();
    expect(() => api.parseStudy(withKey(s => s.test.metrics.candidate, key as string, value)), `${key} in metrics`).toThrow();
    expect(() => api.parseStudy(withKey(s => s.selection.table[0], key as string, value)), `${key} in a trial row`).toThrow();
  }
  expect(() => api.parseStudy(clone(fx.tested))).not.toThrow();                                   // null p_value / adjusted_p are the backend's explicit "no inference"
  expect(fx.tested.selection.multiple_testing.p_value).toBeNull();
  const caps = clone(fx.capabilities); caps.defaults.p_value = 0.05; expect(() => api.parseCapabilities(caps)).toThrow();
});
test("a true claim flag, a changed production score or a promoted candidate is rejected everywhere", () => {
  for (const k of Object.keys(fx.tested.claims)) { const s = clone(fx.tested); s.claims[k] = true; expect(() => api.parseStudy(s), k).toThrow(); const t = clone(fx.tested); t.test.claims[k] = true; expect(() => api.parseStudy(t), `nested ${k}`).toThrow(); }
  const c = clone(fx.capabilities); c.claims.candidate_promoted = true; expect(() => api.parseCapabilities(c)).toThrow();
  const m = clone(fx.model_active); m.claims.predictive_value_demonstrated = true; expect(() => api.parseModel(m)).toThrow();
  for (const [name, parse, value] of [["study", api.parseStudy, fx.tested], ["capabilities", api.parseCapabilities, fx.capabilities], ["model", api.parseModel, fx.model_active], ["inference", api.parseInference, fx.infer]] as [string, (v: unknown) => unknown, Any][]) {
    const changed = clone(value); changed.production.changed = true; expect(() => parse(changed), `${name} production.changed`).toThrow();
    const method = clone(value); method.production.scoring_method = "candidate"; expect(() => parse(method), `${name} scoring method`).toThrow();
  }
  const nested = clone(fx.tested); nested.test.production_changed = true; expect(() => api.parseStudy(nested)).toThrow();
});
test("any promotion status other than BLOCKED is rejected", () => {
  for (const status of ["PROMOTED", "ELIGIBLE", "APPROVED", "PENDING", "", null]) {
    const s = clone(fx.tested); s.promotion.status = status; expect(() => api.parseStudy(s), String(status)).toThrow();
    const n = clone(fx.tested); n.test.promotion.status = status; expect(() => api.parseStudy(n), `test ${status}`).toThrow();
    const m = clone(fx.model_active); m.promotion.status = status; expect(() => api.parseModel(m)).toThrow();
    const a = clone(fx.tested); a.test.adoption.promotion = status; expect(() => api.parseStudy(a), `adoption ${status}`).toThrow();
  }
  const bad = clone(fx.tested); bad.adoption_state = "PROMOTED"; expect(() => api.parseStudy(bad)).toThrow();
});
test("envelopes, enums, ids and withheld results are enforced", () => {
  for (const v of [null, [], {}, { schema_version: "P18_V0" }, { ...clone(fx.capabilities), extra: 1 }]) expect(() => api.parseCapabilities(v)).toThrow();
  const s = clone(fx.tested); s.state = "LIVE"; expect(() => api.parseStudy(s)).toThrow();
  const id = clone(fx.tested); id.study_id = "../x"; expect(() => api.parseStudy(id)).toThrow();
  const hidden = clone(fx.tested); hidden.validity = { status: "INVALIDATED", reasons: ["RIGHTS_BLOCKED"], results_visible: false }; expect(() => api.parseStudy(hidden)).toThrow();   // results must be null when withheld
  const lie = clone(fx.tested); lie.validity.results_visible = false; expect(() => api.parseStudy(lie)).toThrow();
  const test = clone(fx.locked); test.test = clone(fx.tested.test); expect(() => api.parseStudy(test)).toThrow();
  const serves = clone(fx.killed); serves.serves_inference = true; expect(() => api.parseModel(serves)).toThrow();
  const label = clone(fx.infer); label.label = "RANKING"; expect(() => api.parseInference(label)).toThrow();
  const nan = clone(fx.infer); nan.scores[0].candidate_score = "NaN"; expect(() => api.parseInference(nan)).toThrow();
  const match = { schema_version: "P18_V1", target: "TEST", reproducible: true, match: true, stored_hash: "a", recomputed_hash: "b" }; expect(() => api.parseReproduction(match)).toThrow();
  const cap = clone(fx.capabilities); cap.capabilities.CORE_NON_EVENT.state = "BLOCKED"; expect(() => api.parseCapabilities(cap)).toThrow();
  for (const bad of ["../capabilities", "exp_123", "exp_" + "a".repeat(24) + "/test"]) { expect(api.STUDY_ID.test(bad)).toBe(false); expect(() => api.studyPath(bad)).toThrow(); }
  expect(() => api.modelPath("mdl_zz")).toThrow();
  expect(api.studyPath("exp_" + "a".repeat(24), "/lock")).toBe("/studies/exp_" + "a".repeat(24) + "/lock");
});
test("failures and responses map to explicit view phases", () => {
  expect(api.phaseOfError(new LabApiError("OFFLINE"))).toBe("offline");
  expect(api.phaseOfError(new LabApiError("TIMEOUT"))).toBe("offline");
  expect(api.phaseOfError(new LabApiError("DISABLED", "CANDIDATE_MODELS_DISABLED", 403))).toBe("blocked");
  expect(api.phaseOfError(new LabApiError("UNAVAILABLE", null, 503))).toBe("error");
  expect(api.phaseOfError(new LabApiError("INVALID_RESPONSE"))).toBe("error");
  expect(api.phaseOfError(new Error("x"))).toBe("error");
  expect(api.phaseOfList([])).toBe("empty"); expect(api.phaseOfList([1])).toBe("ok");
  expect(api.phaseOfStudy(api.parseStudy(fx.tested))).toBe("ok");
  expect(api.phaseOfStudy(api.parseStudy(fx.invalidated))).toBe("invalidated");
  expect(api.phaseOfStudy(api.parseStudy(fx.method_changed_study))).toBe("invalidated");
  expect(new Set(api.PHASES)).toEqual(new Set(["loading", "ok", "empty", "error", "offline", "invalidated", "blocked"]));
});
test("the stale-request guard lets only the newest request apply and aborts older ones", async () => {
  const g = api.createRequestGuard();
  const a = g.begin(), b = g.begin();
  expect(a.signal.aborted).toBe(true); expect(b.signal.aborted).toBe(false);
  expect(g.isCurrent(a.id)).toBe(false); expect(g.isCurrent(b.id)).toBe(true);
  const applied: string[] = [];
  const run = async (label: string, delay: number) => { const req = g.begin(); await new Promise(r => setTimeout(r, delay)); if (g.isCurrent(req.id)) applied.push(label); };
  await Promise.all([run("old-slow", 40), run("new-fast", 5)]);
  expect(applied).toEqual(["new-fast"]);
  const c = g.begin(); g.cancel(); expect(c.signal.aborted).toBe(true); expect(g.isCurrent(c.id)).toBe(false);
});
test("the transport sends JSON POST only, validates reasons and never reaches the network for malformed ids or targets", async () => {
  const calls: { url: string; init: RequestInit }[] = [];
  const g = globalThis as Any; const keep = g.fetch; const nav = Object.getOwnPropertyDescriptor(g, "navigator");
  Object.defineProperty(g, "navigator", { value: { onLine: true }, configurable: true });
  g.fetch = async (url: string, init: RequestInit) => { calls.push({ url, init }); return new Response(JSON.stringify(fx.model_active), { status: 200 }); };
  try {
    await api.kill("mdl_" + "a".repeat(24), "operator drill");
    expect(calls[0].url).toBe("/api/v2/candidates/models/mdl_" + "a".repeat(24) + "/kill"); expect(calls[0].init.method).toBe("POST"); expect((calls[0].init.headers as Record<string, string>)["Content-Type"]).toBe("application/json"); expect(JSON.parse(calls[0].init.body as string)).toEqual({ reason: "operator drill" });
    expect(calls[0].init.cache).toBe("no-store");
    await expect(api.kill("mdl_" + "a".repeat(24), "<script>")).rejects.toBeInstanceOf(LabApiError);
    await expect(api.reproduce("exp_" + "a".repeat(24), "../x")).rejects.toBeInstanceOf(LabApiError);
    await expect(api.getModel("mdl_nope")).rejects.toBeInstanceOf(LabApiError);
    expect(calls).toHaveLength(1);
    g.fetch = async () => new Response("<html>", { status: 200 }); await expect(api.getModel("mdl_" + "a".repeat(24))).rejects.toMatchObject({ kind: "INVALID_RESPONSE" });
    g.fetch = async () => new Response(JSON.stringify({ detail: { code: "CANDIDATE_MODELS_DISABLED" } }), { status: 403 }); await expect(api.getCapabilities()).rejects.toMatchObject({ kind: "DISABLED", code: "CANDIDATE_MODELS_DISABLED" });
    g.fetch = async () => { throw new TypeError("network"); }; await expect(api.getCapabilities()).rejects.toMatchObject({ kind: "OFFLINE" });
  } finally { g.fetch = keep; if (nav) Object.defineProperty(g, "navigator", nav); else delete g.navigator; }
});
test("the preregistration form builds a spec the backend contract accepts shape-wise", () => {
  const d = fx.capabilities.defaults, form = defaultForm(d)!;
  expect(form).not.toBeNull();
  const spec = buildSpec(form, d) as Any;
  expect(spec.universe_id).toBe(d.universe_id); expect(spec.candidates.map((c: Any) => c.method)).toEqual(["SECTOR_REL_ROBUST_Z", "RIDGE_RANK"]);
  expect(spec.baseline.legacy).toBe("LEGACY_V1_SAVED"); expect(spec.adoption.require_legacy_comparison).toBe(true);
  expect(Date.parse(spec.rebalance.end_date)).toBeGreaterThan(Date.parse(spec.rebalance.start_date));
  expect(defaultForm(null)).toBeNull(); expect(defaultForm({ first_session: "bad", last_session: "x", archive_as_of: "y" })).toBeNull();
  expect(buildSpec({ ...form, legacy: false }, d)).toMatchObject({ baseline: { legacy: "NONE" }, adoption: { require_legacy_comparison: false } });
});
