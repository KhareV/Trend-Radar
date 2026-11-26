import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { ensureFixtures } from "../v2-assistant-browser/fixtures";
import * as C from "../../lib/assistant/contract";
import { checkAnswerAgainstPlan, checkPlanAgainstRequest } from "../../lib/assistant/checks";
test.setTimeout(300000);
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
let fx: Any;
test.beforeAll(() => { fx = JSON.parse(readFileSync(ensureFixtures(), "utf8")); });
const clone = (v: unknown): Any => JSON.parse(JSON.stringify(v));
const rejects = (f: () => unknown) => expect(f).toThrow();
const KEYS = ["discover", "discover_noai", "investigate", "explain", "monitor", "unresolved", "retain_off", "bbb", "notes", "fallback_rate_limited", "fallback_provider_error", "fallback_invalid_output", "fallback_budget", "partial", "stale_evidence", "withheld", "no_evidence"];

test("every plan, answer, capability, usage and citation the REAL backend produced parses under the strict contract", () => {
  for (const k of ["capabilities", "capabilities_core", "capabilities_noai"]) expect(C.parseCapabilities(fx[k]).tools).toHaveLength(10);
  for (const k of KEYS) {
    const plan = C.parsePlan(fx[k + "_plan"]), answer = C.parseAnswer(fx[k + "_answer"]);
    expect(plan.plan.steps.length, k).toBeGreaterThan(0);
    expect(() => checkAnswerAgainstPlan(answer, plan), k).not.toThrow();
    expect(() => checkPlanAgainstRequest(plan, fx[k + "_request"]), k).not.toThrow();
  }
  expect(C.parsePlan(fx.unanswered_plan).plan.mode).toBe("DISCOVER");
  expect(fx.usage.stores_prompts_or_source_text).toBe(false); expect(C.parseUsage(fx.usage).spend.unit).toBe("SYNTHETIC_MICRO_UNITS");
  expect(C.parseUsage(fx.usage_after_fallbacks).recent.length).toBeGreaterThan(3);
  expect(C.parseCitation(fx.citation).source_ref.evidence_id).toBe(fx.citation_evidence_id);
  expect(C.parseDelete(fx.delete_response).deleted).toBe(true);
});
test("capabilities honestly distinguish configurations: Monitor needs the optional capability, NO_AI has no model, external providers are always closed", () => {
  const full = C.parseCapabilities(fx.capabilities), core = C.parseCapabilities(fx.capabilities_core), noai = C.parseCapabilities(fx.capabilities_noai);
  expect(full.modes.find(m => m.mode === "MONITOR")?.available).toBe(true);
  expect(core.modes.find(m => m.mode === "MONITOR")?.available).toBe(false);
  expect(core.modes.filter(m => m.mode !== "MONITOR").every(m => m.available)).toBe(true);                // the core assistant works without P13/P14/P16/P17
  expect(core.tools.filter(t => (C.BASE_TOOLS as readonly string[]).includes(t.policy.tool_id)).every(t => t.available)).toBe(true);
  expect(core.tools.filter(t => t.policy.optional).every(t => !t.available)).toBe(true);
  expect(full.ai_mode).toBe("MOCK"); expect(noai.ai_mode).toBe("NO_AI"); expect(noai.provider.locality).toBe("NONE");
  for (const c of [full, core, noai]) { expect(Object.values(c.provider.external_adapters).every(v => v === "DISABLED_UNCONFIGURED")).toBe(true); expect(c.tools.every(t => t.policy.read_only)).toBe(true); }
});
test("claim types are the five canonical labels and facts never mix with interpretation in the data", () => {
  const seen = new Set<string>();
  for (const k of KEYS) for (const c of C.parseAnswer(fx[k + "_answer"]).answer.claims) {
    seen.add(c.claim_type);
    expect(C.CLAIM_TYPES).toContain(c.claim_type);
    if (c.claim_type === "MODEL_INFERENCE" || c.claim_type === "RESEARCH_HYPOTHESIS") expect(c.numeric).toBeNull();
    expect(c.source_refs.length).toBeGreaterThan(0); expect(c.rights.display).toBe("ALLOWED"); expect(c.rights.basis).toBe("SYNTHETIC_FIXTURE_ONLY");
  }
  expect([...seen]).toEqual(expect.arrayContaining(["QUANT_MEASUREMENT", "VERIFIED_SOURCE", "MODEL_INFERENCE"]));
  const reported = C.parseAnswer(fx.unverified_answer).answer.claims.map(c => c.claim_type);
  expect(reported).toContain("UNVERIFIED_REPORT");
  const hypotheses = C.parseAnswer(fx.monitor_draft_answer).answer.claims.filter(c => c.claim_type === "RESEARCH_HYPOTHESIS");
  expect(hypotheses.length).toBeGreaterThan(0);
  expect(hypotheses.every(c => c.template_id === "MONITOR_DRAFT" && c.source_refs.length > 0)).toBe(true);
});
test("deterministic fallbacks add no new model interpretation and preserve existing source provenance", () => {
  const expected: Record<string, string> = { discover_noai: "NO_CONSENT", source_inference_noai: "NO_CONSENT", unverified: "NO_CONSENT", fallback_rate_limited: "PROVIDER_RATE_LIMITED", fallback_provider_error: "PROVIDER_ERROR", fallback_invalid_output: "INVALID_MODEL_OUTPUT", fallback_budget: "BUDGET_EXHAUSTED" };
  for (const [k, code] of Object.entries(expected)) {
    const a = C.parseAnswer(fx[k + "_answer"]);
    expect(a.ai.fallback, k).toBe(code);
    expect(a.answer.claims.every(c => c.template_id === null), k).toBe(true);
    for (const c of a.answer.claims.filter(c => c.claim_type === "MODEL_INFERENCE")) {
      expect(c.source_refs.every(r => r.tool === "get_event_evidence" && r.kind === "EVENT_CLAIM" && r.span !== null)).toBe(true);
      expect(c.limitations.join(" ")).toContain("Verification state: INFERENCE; extraction method");
    }
  }
  expect(C.parseAnswer(fx.discover_answer).ai.fallback).toBeNull();
});
test("pins, cutoff and vintage: nothing is known after the evidence cutoff and every generation reference is the pinned one", () => {
  for (const k of KEYS) {
    const a = C.parseAnswer(fx[k + "_answer"]), plan = C.parsePlan(fx[k + "_plan"]);
    for (const c of a.answer.claims) { expect(C.ms(c.known_at)).toBeLessThanOrEqual(C.ms(a.context_cutoff)); for (const r of c.source_refs) if (r.scan_run_id && plan.pins.scan_run_id) expect(r.scan_run_id).toBe(plan.pins.scan_run_id); }
    expect(C.ms(plan.pins.context_cutoff)).toBe(C.ms(a.context_cutoff));
  }
});
test("typed error bodies map to codes; anything else is a generic failure", () => {
  for (const [k, code] of [["error_secret", "SECRET_DETECTED"], ["error_personal", "PERSONAL_DATA_DETECTED"], ["error_combination", "INVALID_COMBINATION"], ["error_as_of_future", "AS_OF_IN_FUTURE"], ["error_rate_limited", "RATE_LIMITED"], ["error_disabled", "ASSISTANT_DISABLED"],
    ["error_already_answered", "ALREADY_ANSWERED"], ["error_session_not_found", "SESSION_NOT_FOUND"], ["error_citation_gone", "SESSION_NOT_FOUND"], ["error_citation_unknown", "CITATION_NOT_FOUND"], ["error_invalid", "INVALID_REQUEST"], ["error_json", "JSON_REQUIRED"]]) expect(C.parseErrorCode(fx[k].body), k).toBe(code);
  expect(C.parseErrorCode({ detail: { schema_version: "P19_V1", code: "<script>" } })).toBeNull();
  expect(C.parseErrorCode({ detail: "boom" })).toBeNull();
  expect(C.parseErrorCode({ detail: { schema_version: "P18_V1", code: "RATE_LIMITED" } })).toBeNull();
  expect(C.parseErrorCode(null)).toBeNull();
});
test("the server never echoes a secret, an email or analyst notes in any error body or answer", () => {
  expect(JSON.stringify(fx.error_secret)).not.toContain("sk-abcdef"); expect(JSON.stringify(fx.error_personal)).not.toContain("analyst@example.com");
  const n = C.parsePlan(fx.notes_plan); expect(n.notes_received).toBe(true);
  expect(JSON.stringify([fx.notes_plan, fx.notes_answer])).not.toContain("gentle caution");
  expect(fx.disabled_headers["cache-control"]).toBe("no-store");
});

// ------------------------------------------------------------------------------------------------------------------------------ strictness: each protective check rejects
test("strict closed shapes: an undeclared field anywhere is a contract failure", () => {
  const add = (path: (o: Any) => Any, key = "extra") => { const o = clone(fx.investigate_answer); path(o)[key] = 1; return o; };
  rejects(() => C.parseAnswer(add(o => o)));
  rejects(() => C.parseAnswer(add(o => o.answer)));
  rejects(() => C.parseAnswer(add(o => o.answer.claims[0])));
  rejects(() => C.parseAnswer(add(o => o.answer.claims[0].source_refs[0])));
  rejects(() => C.parseAnswer(add(o => o.answer.claims[0].rights)));
  rejects(() => C.parseAnswer(add(o => o.answer.coverage[0])));
  rejects(() => C.parseAnswer(add(o => o.ai)));
  const plan = (path: (o: Any) => Any) => { const o = clone(fx.investigate_plan); path(o)[ "extra" ] = 1; return o; };
  rejects(() => C.parsePlan(plan(o => o))); rejects(() => C.parsePlan(plan(o => o.plan))); rejects(() => C.parsePlan(plan(o => o.plan.steps[0]))); rejects(() => C.parsePlan(plan(o => o.plan.steps[0].args))); rejects(() => C.parsePlan(plan(o => o.pins)));
  const caps = clone(fx.capabilities); caps.extra = 1; rejects(() => C.parseCapabilities(caps));
  const u = clone(fx.usage); u.extra = 1; rejects(() => C.parseUsage(u));
});
test("a plan step cannot carry SQL, a URL, a path, a permission, a credential or a workspace key", () => {
  for (const key of ["sql", "url", "path", "permissions", "api_key", "workspace", "workspace_key", "x_tr_workspace", "model", "tool_permissions"]) {
    const p = clone(fx.investigate_plan); p.plan.steps[0].args[key] = "x"; rejects(() => C.parsePlan(p));
    const m = clone(fx.monitor_plan); m.plan.steps.find((s: Any) => s.tool === "get_watchlist_alerts").args[key] = "x"; rejects(() => C.parsePlan(m));
  }
  const p = clone(fx.investigate_plan); p.plan.steps[0].tool = "run_sql"; rejects(() => C.parsePlan(p));
  const q = clone(fx.investigate_plan); q.plan.steps[0].args.scan_run_id = "run_other"; rejects(() => C.parsePlan(q));                    // a step must use the pinned generation
  const r = clone(fx.investigate_plan); r.plan.steps[0].args.manifest_sha256 = "0".repeat(64); rejects(() => C.parsePlan(r));
  const s = clone(fx.investigate_plan); s.plan.steps[0].eligibility = { state: "ELIGIBLE", reason_code: "PHASE_NOT_ACCEPTED" }; rejects(() => C.parsePlan(s));
  const t = clone(fx.investigate_plan); t.plan.steps.push(clone(t.plan.steps[0])); rejects(() => C.parsePlan(t));                          // duplicate step ids
});
test("an optional step is never eligible while its capability is reported unavailable", () => {
  const core = clone(fx.investigate_plan);
  const cap = core.plan.available_capabilities.find((c: Any) => c.available === false);
  if (cap) { const step = core.plan.steps.find((s: Any) => s.tool === cap.tool_id); if (step) { step.eligibility = { state: "ELIGIBLE", reason_code: null }; rejects(() => C.parsePlan(core)); } }
  const forged = clone(fx.investigate_plan); const used = forged.plan.steps[0].tool; forged.plan.available_capabilities.find((c: Any) => c.tool_id === used).available = false; rejects(() => C.parsePlan(forged));
});
test("instants must be UTC-aware: naive, date-only and numeric timestamps are rejected", () => {
  for (const bad of ["2026-11-01T12:30:00", "2026-11-01", 1793536200, "2026-11-01 12:30:00Z", "2026-02-30T12:30:00Z", null]) {
    const a = clone(fx.investigate_answer); a.generated_at = bad; rejects(() => C.parseAnswer(a));
    const c = clone(fx.investigate_answer); c.answer.claims[0].known_at = bad; rejects(() => C.parseAnswer(c));
  }
  const ok = clone(fx.investigate_answer); ok.generated_at = "2026-11-04T10:00:00+05:30"; expect(() => C.parseAnswer(ok)).not.toThrow();
});
test("claims: no future-known evidence, no unknown type, no number beside an interpretation, no withheld answer with claims", () => {
  const a = clone(fx.investigate_answer);
  a.answer.claims[0].known_at = "2099-01-01T00:00:00Z"; rejects(() => C.parseAnswer(a));
  const b = clone(fx.investigate_answer); b.answer.claims[0].claim_type = "PREDICTION"; rejects(() => C.parseAnswer(b));
  const c = clone(fx.investigate_answer); c.answer.claims[0].source_refs = []; rejects(() => C.parseAnswer(c));
  const d = clone(fx.investigate_answer); d.answer.claims[0].source_refs[0].evidence_id = "ev_not-real"; rejects(() => C.parseAnswer(d));
  const e = clone(fx.investigate_answer); e.answer.claims[0].source_refs[0].available_at = "2099-01-01T00:00:00Z"; rejects(() => C.parseAnswer(e));
  const f = clone(fx.investigate_answer); f.state = "WITHHELD"; rejects(() => C.parseAnswer(f));
  const g = clone(fx.investigate_answer); g.state = "NO_EVIDENCE"; rejects(() => C.parseAnswer(g));
  const h = clone(fx.investigate_answer); h.answer.claims = []; rejects(() => C.parseAnswer(h));                                    // ANSWERED/PARTIAL without a claim
  const i = clone(fx.investigate_answer); const hyp = i.answer.claims.find((x: Any) => x.claim_type === "MODEL_INFERENCE"); if (hyp) { hyp.numeric = { value: "1", unit: "x", period_start: null, period_end: null, period_type: null, as_of_session_date: null }; rejects(() => C.parseAnswer(i)); }
  const j = clone(fx.investigate_answer); j.answer.claims[0].numeric = { value: "not-a-number", unit: "x", period_start: null, period_end: null, period_type: null, as_of_session_date: null }; rejects(() => C.parseAnswer(j));
  const k = clone(fx.investigate_answer); k.answer.claims[0].rights.display = "DENIED"; rejects(() => C.parseAnswer(k));
  const l = clone(fx.investigate_answer); l.answer.claims[0].rights.basis = "LICENSED"; rejects(() => C.parseAnswer(l));
  const m = clone(fx.investigate_answer); m.answer.claims.push(clone(m.answer.claims[0])); rejects(() => C.parseAnswer(m));                  // duplicate claim ids
});
test("an invented citation can never appear: contradictions may cite only claims and evidence that are in the answer", () => {
  const a = clone(fx.explain_answer); expect(a.answer.contradictions.length).toBeGreaterThan(0);
  const b = clone(a); b.answer.contradictions[0].claim_ids = ["clm_" + "f".repeat(16)]; rejects(() => C.parseAnswer(b));
  const c = clone(a); c.answer.contradictions[0].evidence_ids = ["ev_" + "f".repeat(24)]; rejects(() => C.parseAnswer(c));
  const d = clone(a); d.answer.contradictions[0].evidence_ids = ["https://evil.example/x"]; rejects(() => C.parseAnswer(d));
  const e = clone(fx.investigate_answer); const refs = e.answer.claims.flatMap((x: Any) => x.source_refs); const dup = refs.find((r: Any, i: number) => refs.findIndex((q: Any) => q.evidence_id === r.evidence_id) !== i);
  if (dup) { dup.quote = "tampered"; rejects(() => C.parseAnswer(e)); }                                                              // one evidence id, two bodies
});
test("interpretation requires a consented, working local model: it is rejected beside a fallback, NO_AI or no consent", () => {
  const a = clone(fx.discover_answer); expect(a.answer.claims.some((c: Any) => c.claim_type === "MODEL_INFERENCE")).toBe(true);
  const b = clone(a); b.ai.fallback = "PROVIDER_ERROR"; rejects(() => C.parseAnswer(b));
  const c = clone(a); c.ai.consented = false; rejects(() => C.parseAnswer(c));
  const d = clone(a); d.ai.mode = "NO_AI"; rejects(() => C.parseAnswer(d));
});
test("capabilities: an active external provider, a bypassable activation, a writable tool or a wrong authentication label are rejected", () => {
  const a = clone(fx.capabilities); a.provider.external_adapters.openai = "ENABLED"; rejects(() => C.parseCapabilities(a));
  const b = clone(fx.capabilities); b.provider.external_activation.bypassable_by_environment_or_client = true; rejects(() => C.parseCapabilities(b));
  const c = clone(fx.capabilities); c.tools[0].policy.read_only = false; rejects(() => C.parseCapabilities(c));
  const d = clone(fx.capabilities); d.authentication = "SESSION_COOKIE"; rejects(() => C.parseCapabilities(d));
  const e = clone(fx.capabilities); e.tools[0].available = !e.tools[0].available; rejects(() => C.parseCapabilities(e));
  const f = clone(fx.capabilities); f.tools.pop(); rejects(() => C.parseCapabilities(f));
  const g = clone(fx.capabilities); g.schema_version = "P18_V1"; rejects(() => C.parseCapabilities(g));
  const h = clone(fx.capabilities); h.rights_mode = "LICENSED"; rejects(() => C.parseCapabilities(h));
  const i = clone(fx.capabilities); i.provider.external_activation.state = "ENABLED"; rejects(() => C.parseCapabilities(i));
});
test("text is sanitised, not interpreted: control, zero-width and bidi characters are stripped; markup stays inert text", () => {
  const a = clone(fx.investigate_answer);
  a.answer.claims[0].text = "<img src=x onerror=alert(1)>‮ abc​\u0000 end"; const parsed = C.parseAnswer(a);
  expect(parsed.answer.claims[0].text).toBe("<img src=x onerror=alert(1)> abc end");
  expect(C.clean("a⁦b﻿c")).toBe("abc");
  const long = clone(fx.investigate_answer); long.answer.claims[0].text = "x".repeat(901); rejects(() => C.parseAnswer(long));
});
test("plan/answer cross-checks: a plan must answer THIS request and an answer must belong to THIS plan", () => {
  const plan = C.parsePlan(fx.investigate_plan), req = clone(fx.investigate_request), answer = C.parseAnswer(fx.investigate_answer);
  expect(() => checkPlanAgainstRequest(plan, { ...req, mode: "EXPLAIN" })).toThrow();
  expect(() => checkPlanAgainstRequest(plan, { ...req, consent_flags: { ...req.consent_flags, retain_session: false } })).toThrow();
  expect(() => checkPlanAgainstRequest(plan, { ...req, as_of: "2000-01-01T00:00:00Z" })).toThrow();                                       // pinned cutoff later than the requested as-of
  expect(() => checkPlanAgainstRequest(plan, { ...req, consent_flags: { ...req.consent_flags, ai_processing: false } })).toThrow();      // consented plan for an unconsented request
  expect(() => checkAnswerAgainstPlan({ ...answer, plan_id: "pln_" + "1".repeat(32) }, plan)).toThrow();
  expect(() => checkAnswerAgainstPlan({ ...answer, session_id: "ses_" + "1".repeat(32) }, plan)).toThrow();
  expect(() => checkAnswerAgainstPlan({ ...answer, plan_hash: "1".repeat(64) }, plan)).toThrow();
  expect(() => checkAnswerAgainstPlan({ ...answer, pins: { ...answer.pins, scan_run_id: "run_other" } }, plan)).toThrow();
  const other = C.parsePlan(fx.explain_plan); expect(() => checkAnswerAgainstPlan(answer, other)).toThrow();
});
