/** P18 experimental candidate-model transport. One network boundary, strict parsers, no browser persistence.
 *  A response is DISCARDED (never rendered) when it carries numeric inference (p-value / confidence interval / significance), a true claim flag, `production.changed` true,
 *  or a promotion status other than BLOCKED. Server text is plain data: no markup, links or paths come from responses. */
import { claims, count, free, jobject, json, list, object, oneOf, onlyFields, type Json } from "../lab/parse";
import { LabApiError } from "../lab/api";
export type { Json };
export type Block = Record<string, Json>;
export const BASE = "/api/v2/candidates";
export const SCHEMA = "P18_V1";
export const STUDY_ID = /^exp_[0-9a-f]{24}$/;
export const MODEL_ID = /^mdl_[0-9a-f]{24}$/;
export const STUDY_STATES = ["REGISTERED", "LOCKED", "TEST_RESERVED", "SELECTED_TEST_PENDING", "TEST_EVALUATED", "REJECTED_AT_SELECTION", "BLOCKED_AT_SELECTION"] as const;
export const ADOPTION_STATES = ["NOT_EVALUATED", "REJECTED", "BLOCKED", "UNVERIFIED_SHADOW_ONLY"] as const;
export const MODEL_STATES = ["SHADOW_ACTIVE", "DISABLED_DRIFT", "KILLED", "KILLED_GLOBAL", "DISABLED_RIGHTS", "DISABLED_INTEGRITY", "DISABLED_METHOD_CHANGED"] as const;
export const CAPABILITY_STATES = ["AVAILABLE", "AVAILABLE_SYNTHETIC_ONLY", "BLOCKED"] as const;
export type StudyState = (typeof STUDY_STATES)[number];
export type AdoptionState = (typeof ADOPTION_STATES)[number];
export type ModelState = (typeof MODEL_STATES)[number];
export const CLAIM_KEYS = ["production_score_changed", "candidate_promoted", "predictive_value_demonstrated", "empirically_validated", "causal_effect_established", "calibrated_probabilities", "executable_profitability_demonstrated", "inference_verified", "production_changed", "baseline_superiority_demonstrated"];
/** Keys that carry numeric inference. They may exist only as null (the backend states "no p-value" explicitly). */
const INFERENCE_KEY = /(^|_)(p_?values?|pval|adjusted_p|p_adj|ci|ci_?(low|high|lower|upper)|confidence\w*|significan\w*)($|_)/i;

/** Walk a whole response and throw on anything the experimental namespace must never display. */
export function assertSafe(node: Json, path = "$"): void {
  if (Array.isArray(node)) { node.forEach((x, i) => assertSafe(x, `${path}[${i}]`)); return; }
  if (node === null || typeof node !== "object") return;
  for (const [k, v] of Object.entries(node)) {
    if (INFERENCE_KEY.test(k) && v !== null) throw new Error(`numeric inference ${path}.${k}`);
    if (CLAIM_KEYS.includes(k) && v !== false) throw new Error(`claim flag ${path}.${k}`);
    if (k === "claims") { if (v === null || typeof v !== "object" || Array.isArray(v)) throw new Error("claims"); claims(v); continue; }
    if (k === "production") { if (v === null || typeof v !== "object" || Array.isArray(v) || v.changed !== false || v.scoring_method !== "legacy_v1") throw new Error("production changed"); continue; }
    if (k === "promotion") { const status = v !== null && typeof v === "object" && !Array.isArray(v) ? v.status : v; if (status !== "BLOCKED") throw new Error("promotion"); }
    if (k === "adoption_state") oneOf(v, ADOPTION_STATES);
    assertSafe(v, `${path}.${k}`);
  }
}
const record = (v: unknown, depth = 12): Block => { const r = jobject(v, depth); assertSafe(r); return r; };
const nullableBlock = (v: unknown): Block | null => (v === null || v === undefined ? null : jobject(v, 12));
const strings = (v: unknown, cap = 100, max = 4000): string[] => list(v, cap, x => free(x, max));
const id = (v: unknown, re: RegExp): string => { const s = free(v, 40); if (!re.test(s)) throw new Error("id"); return s; };

export interface Capabilities { state: "ACTIVE"; mode: "FIXTURE_SYNTHETIC_ONLY"; defaults: Block | null; capabilities: Record<string, { capability: string; state: (typeof CAPABILITY_STATES)[number]; reasons: string[]; requires: string[] }>; studies: number; methods: string[]; versions: Record<string, string>; limitations: string[]; promotion: Block; claims: Record<string, boolean> }
export function parseCapabilities(v: unknown): Capabilities {
  const raw = object(v); onlyFields(raw, ["schema_version", "state", "mode", "defaults", "capabilities", "studies", "methods", "versions", "production", "promotion", "claims", "limitations"]);
  if (raw.schema_version !== SCHEMA) throw new Error("schema");
  const o = record(raw);
  const caps = jobject(o.capabilities); const outCaps: Capabilities["capabilities"] = {};
  for (const name of ["CORE_NON_EVENT", "EVENT_CONDITIONED", "RELATIONSHIP_CONDITIONED"]) {
    const c = jobject(caps[name]);
    outCaps[name] = { capability: free(c.capability, 60), state: oneOf(c.state, CAPABILITY_STATES), reasons: strings(c.reasons, 20, 300), requires: strings(c.requires, 10, 20) };
    if (outCaps[name].capability !== name) throw new Error("capability name");
  }
  if (outCaps.CORE_NON_EVENT.state !== "AVAILABLE") throw new Error("core capability");
  const versions = jobject(o.versions);
  return { state: oneOf(o.state, ["ACTIVE"] as const), mode: oneOf(o.mode, ["FIXTURE_SYNTHETIC_ONLY"] as const), defaults: nullableBlock(o.defaults), capabilities: outCaps, studies: count(o.studies), methods: strings(o.methods, 10, 60),
    versions: Object.fromEntries(Object.entries(versions).map(([k, x]) => [k, free(x, 80)])), limitations: strings(o.limitations, 50), promotion: jobject(o.promotion), claims: claims(o.claims) };
}
export interface StudyRow { study_id: string; title: string; state: StudyState; adoption_state: AdoptionState }
export function parseList(v: unknown): StudyRow[] {
  const raw = object(v); onlyFields(raw, ["schema_version", "studies"]); record(raw);
  if (raw.schema_version !== SCHEMA || !Array.isArray(raw.studies) || raw.studies.length > 500) throw new Error("list");
  return raw.studies.map(x => { const r = object(x); onlyFields(r, ["study_id", "title", "state", "adoption_state"]); return { study_id: id(r.study_id, STUDY_ID), title: free(r.title, 120), state: oneOf(r.state, STUDY_STATES), adoption_state: oneOf(r.adoption_state, ADOPTION_STATES) }; });
}
export interface Study { study_id: string; state: StudyState; adoption_state: AdoptionState; spec: Block; manifest: Block | null; trials: Block[]; selection: Block | null; test: Block | null; model_id: string | null; validity: { status: "VALID" | "INVALIDATED"; reasons: string[]; results_visible: boolean }; labels: string[]; promotion: Block; limitations: string[]; test_status: string }
export function parseStudy(v: unknown): Study {
  const raw = object(v); onlyFields(raw, ["schema_version", "study_id", "state", "adoption_state", "spec", "manifest", "trials", "selection", "test", "model_id", "validity", "labels", "claims", "promotion", "production", "limitations", "test_status"]);
  if (raw.schema_version !== SCHEMA) throw new Error("schema");
  const o = record(raw, 14);
  if (!Array.isArray(o.trials) || o.trials.length > 200) throw new Error("trials");
  const val = jobject(o.validity); const status = oneOf(val.status, ["VALID", "INVALIDATED"] as const);
  if (typeof val.results_visible !== "boolean" || (status === "VALID") !== val.results_visible) throw new Error("validity");
  const out: Study = { study_id: id(o.study_id, STUDY_ID), state: oneOf(o.state, STUDY_STATES), adoption_state: oneOf(o.adoption_state, ADOPTION_STATES), spec: jobject(o.spec), manifest: nullableBlock(o.manifest), trials: o.trials.map(x => jobject(x, 12)),
    selection: nullableBlock(o.selection), test: nullableBlock(o.test), model_id: o.model_id === null ? null : id(o.model_id, MODEL_ID), validity: { status, reasons: strings(val.reasons, 20, 200), results_visible: val.results_visible }, labels: strings(o.labels, 20, 80),
    promotion: jobject(o.promotion), limitations: strings(o.limitations, 50), test_status: free(o.test_status, 80) };
  if (!out.validity.results_visible && (out.manifest || out.trials.length || out.selection || out.test)) throw new Error("withheld results are present");
  if (out.test !== null && out.state !== "TEST_EVALUATED") throw new Error("test state");
  if (out.model_id !== null && out.adoption_state !== "UNVERIFIED_SHADOW_ONLY") throw new Error("model without a shadow verdict");
  return out;
}
export function parseReproduction(v: unknown): Block {
  const raw = object(v); onlyFields(raw, ["schema_version", "target", "reproducible", "match", "stored_hash", "recomputed_hash", "reasons"]);
  const o = record(raw);
  if (o.schema_version !== SCHEMA || typeof o.match !== "boolean" || typeof o.reproducible !== "boolean") throw new Error("reproduction");
  if (o.match && (!o.reproducible || o.stored_hash !== o.recomputed_hash)) throw new Error("match");
  return o;
}
export interface ModelRow { model_id: string; study_id: string; state: ModelState; serves_inference: boolean; labels: string[]; method: string | null; validation_status: string | null }
function checkServes(state: ModelState, serves: unknown): boolean { if (typeof serves !== "boolean" || serves !== (state === "SHADOW_ACTIVE")) throw new Error("only SHADOW_ACTIVE serves inference"); return serves; }
export function parseModels(v: unknown): ModelRow[] {
  const raw = object(v); onlyFields(raw, ["schema_version", "models", "namespace"]); record(raw);
  if (raw.schema_version !== SCHEMA || raw.namespace !== "EXPERIMENTAL_CANDIDATE" || !Array.isArray(raw.models) || raw.models.length > 200) throw new Error("models");
  return raw.models.map(x => { const r = object(x); onlyFields(r, ["model_id", "study_id", "state", "serves_inference", "labels", "method", "validation_status"]); const state = oneOf(r.state, MODEL_STATES);
    return { model_id: id(r.model_id, MODEL_ID), study_id: id(r.study_id, STUDY_ID), state, serves_inference: checkServes(state, r.serves_inference), labels: strings(r.labels, 20, 80), method: free(r.method, 60), validation_status: free(r.validation_status, 60) }; });
}
export interface ModelView { model_id: string; study_id: string; state: ModelState; serves_inference: boolean; labels: string[]; withheld: boolean; identity: Block | null; validation: Block | null; live_checks: Block; ops: Block; shadow_history: Block[]; events: Block[] }
export function parseModel(v: unknown): ModelView {
  const raw = object(v); onlyFields(raw, ["schema_version", "model_id", "study_id", "state", "serves_inference", "namespace", "labels", "identity", "validation", "live_checks", "ops", "shadow_history", "events", "claims", "promotion", "production", "withheld"]);
  const o = record(raw, 12);
  if (o.schema_version !== SCHEMA || o.namespace !== "EXPERIMENTAL_CANDIDATE") throw new Error("model envelope");
  const state = oneOf(o.state, MODEL_STATES);
  if (!Array.isArray(o.shadow_history) || o.shadow_history.length > 50 || !Array.isArray(o.events) || o.events.length > 100) throw new Error("history");
  if (typeof o.withheld !== "boolean") throw new Error("withheld flag");
  if (o.withheld && (o.identity !== null || o.validation !== null || o.shadow_history.length || o.events.length || state === "SHADOW_ACTIVE")) throw new Error("a withheld model view carries no detail and is never active");
  if (!o.withheld && (o.identity === null || o.validation === null)) throw new Error("model detail");
  return { model_id: id(o.model_id, MODEL_ID), study_id: id(o.study_id, STUDY_ID), state, serves_inference: checkServes(state, o.serves_inference), labels: strings(o.labels, 20, 80), withheld: o.withheld, identity: o.identity === null ? null : jobject(o.identity), validation: o.validation === null ? null : jobject(o.validation), live_checks: jobject(o.live_checks),
    ops: jobject(o.ops), shadow_history: o.shadow_history.map(x => jobject(x)), events: o.events.map(x => jobject(x)) };
}
export interface Inference { model_id: string; session: string; cutoff: string; scored: number; unscored: string[]; scores: { listing_id: string; candidate_score: number }[]; inference_hash: string; artifact_hash: string }
export function parseInference(v: unknown): Inference {
  const raw = object(v); onlyFields(raw, ["schema_version", "namespace", "label", "production", "model_id", "artifact_hash", "session", "cutoff", "scored", "unscored", "scores", "inference_hash"]);
  const o = record(raw, 6);
  if (o.schema_version !== SCHEMA || o.namespace !== "EXPERIMENTAL_CANDIDATE" || o.label !== "EXPERIMENTAL_NOT_A_RANKING") throw new Error("inference envelope");
  if (!Array.isArray(o.scores) || o.scores.length > 400) throw new Error("scores");
  const scores = o.scores.map(x => { const r = object(x); onlyFields(r, ["listing_id", "candidate_score"]); if (typeof r.candidate_score !== "number" || !Number.isFinite(r.candidate_score)) throw new Error("score"); return { listing_id: free(r.listing_id, 80), candidate_score: r.candidate_score }; });
  return { model_id: id(o.model_id, MODEL_ID), session: free(o.session, 10), cutoff: free(o.cutoff, 40), scored: count(o.scored), unscored: strings(o.unscored, 400, 80), scores, inference_hash: free(o.inference_hash, 64), artifact_hash: free(o.artifact_hash, 64) };
}
export interface ShadowOutcome { model_id: string; remaining: number; processed: { scan_run_id: string; breaches: string[]; coverage: number | null }[]; state: ModelState; serves_inference: boolean }
export function parseShadow(v: unknown): ShadowOutcome {
  const raw = object(v); onlyFields(raw, ["schema_version", "model_id", "processed", "remaining", "state", "serves_inference"]); const o = record(raw);
  if (o.schema_version !== SCHEMA || !Array.isArray(o.processed) || o.processed.length > 100) throw new Error("shadow");
  const state = oneOf(o.state, MODEL_STATES);
  return { model_id: id(o.model_id, MODEL_ID), remaining: o.remaining === undefined ? 0 : count(o.remaining), state, serves_inference: checkServes(state, o.serves_inference), processed: o.processed.map(x => { const r = jobject(x); return { scan_run_id: free(r.scan_run_id, 64), breaches: strings(r.breaches, 20, 80), coverage: r.coverage === null ? null : typeof r.coverage === "number" ? r.coverage : (() => { throw new Error("coverage"); })() }; }) };
}

// ------------------------------------------------------------------------------------------------------------------- view-state model
export type Phase = "loading" | "ok" | "empty" | "error" | "offline" | "invalidated" | "blocked";
export const PHASES: readonly Phase[] = ["loading", "ok", "empty", "error", "offline", "invalidated", "blocked"];
/** Map a transport failure to the phase the page shows. 403 (rights or the fixture gate) is BLOCKED; no network is OFFLINE; everything else is an ERROR. */
export function phaseOfError(e: unknown): Phase {
  if (e instanceof LabApiError) { if (e.kind === "OFFLINE" || e.kind === "TIMEOUT") return "offline"; if (e.kind === "DISABLED" || e.kind === "NOT_ACTIVE") return "blocked"; }
  return "error";
}
export const phaseOfStudy = (s: Study): Phase => (s.validity.status === "INVALIDATED" || !s.validity.results_visible ? "invalidated" : "ok");
export const phaseOfList = (rows: readonly unknown[]): Phase => (rows.length ? "ok" : "empty");
/** Latest-request-wins guard: begin() aborts the previous request; a completion is applied only if it still belongs to the newest request. */
export function createRequestGuard() {
  let seq = 0, ctl: AbortController | null = null;
  return {
    begin(): { id: number; signal: AbortSignal } { ctl?.abort(); const c = new AbortController(); ctl = c; return { id: ++seq, signal: c.signal }; },
    isCurrent(request: number): boolean { return request === seq; },
    cancel(): void { seq++; ctl?.abort(); ctl = null; },
  };
}

// ------------------------------------------------------------------------------------------------------------------- transport
export async function send(path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  if (signal?.aborted) throw new DOMException("aborted", "AbortError");
  if (typeof navigator !== "undefined" && !navigator.onLine) throw new LabApiError("OFFLINE");
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 300000);
  const abort = () => ctl.abort(); signal?.addEventListener("abort", abort, { once: true });
  try {
    const r = await fetch(BASE + path, { cache: "no-store", method: body === undefined ? "GET" : "POST", signal: ctl.signal, headers: body === undefined ? {} : { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
    if (!r.ok) {
      let code: string | null = null;
      try { const detail = object(object(await r.json()).detail); if (typeof detail.code === "string" && /^[A-Z0-9_]{1,80}$/.test(detail.code)) code = detail.code; } catch { /* no usable error body */ }
      throw new LabApiError(r.status === 403 ? "DISABLED" : r.status === 409 ? "CONFLICT" : r.status === 422 ? "REJECTED" : r.status === 404 ? "NOT_FOUND" : r.status === 429 ? "BUSY" : "UNAVAILABLE", code, r.status);
    }
    return r;
  } catch (e) {
    if (e instanceof LabApiError) throw e;
    if (signal?.aborted) throw new DOMException("aborted", "AbortError");
    throw new LabApiError(ctl.signal.aborted ? "TIMEOUT" : "OFFLINE");
  } finally { clearTimeout(timer); signal?.removeEventListener("abort", abort); }
}
export async function call<T>(path: string, parse: (v: unknown) => T, body?: unknown, signal?: AbortSignal): Promise<T> {
  const r = await send(path, body, signal);
  try { const raw = await r.text(); if (raw.length > 20_000_000) throw new Error("size"); return parse(JSON.parse(raw)); } catch { throw new LabApiError("INVALID_RESPONSE"); }
}
export const studyPath = (sid: string, suffix = ""): string => { if (!STUDY_ID.test(sid)) throw new LabApiError("REJECTED", "INVALID_STUDY_ID"); return `/studies/${sid}${suffix}`; };
export const modelPath = (mid: string, suffix = ""): string => { if (!MODEL_ID.test(mid)) throw new LabApiError("REJECTED", "INVALID_MODEL_ID"); return `/models/${mid}${suffix}`; };
export const getCapabilities = (s?: AbortSignal) => call("/capabilities", parseCapabilities, undefined, s);
export const listStudies = (s?: AbortSignal) => call("/studies", parseList, undefined, s);
export const getStudy = async (sid: string, s?: AbortSignal) => call(studyPath(sid), parseStudy, undefined, s);
export const register = (spec: Block, s?: AbortSignal) => call("/studies", parseStudy, json(spec), s);
export const action = async (sid: string, step: "lock" | "search" | "test", s?: AbortSignal) => call(studyPath(sid, `/${step}`), parseStudy, step === "test" ? { confirm_single_use: true } : {}, s);
export const reproduce = async (sid: string, target: string, s?: AbortSignal) => { if (!/^(TEST|ARTIFACT|t_[0-9a-f]{16})$/.test(target)) throw new LabApiError("REJECTED"); return call(studyPath(sid, "/reproduce"), parseReproduction, { target }, s); };
export async function exportStudy(sid: string, format: "json" | "csv", s?: AbortSignal): Promise<{ blob: Blob; filename: string }> {
  const r = await send(studyPath(sid, `/export?format=${format}`), undefined, s), blob = await r.blob();
  if (blob.size > 20_000_000) throw new LabApiError("INVALID_RESPONSE");
  return { blob, filename: `${sid}.${format}` };
}
export const listModels = (s?: AbortSignal) => call("/models", parseModels, undefined, s);
export const getModel = async (mid: string, s?: AbortSignal) => call(modelPath(mid), parseModel, undefined, s);
export const infer = async (mid: string, s?: AbortSignal) => call(modelPath(mid, "/infer"), parseInference, {}, s);
export const shadow = async (mid: string, s?: AbortSignal) => call(modelPath(mid, "/shadow"), parseShadow, { confirm_single_use: true }, s);
export const reasonOk = (reason: string): boolean => /^[\w .,:;()/-]{3,200}$/.test(reason);
export const kill = async (mid: string, reason: string, s?: AbortSignal) => { if (!reasonOk(reason)) throw new LabApiError("REJECTED", "INVALID_REASON"); return call(modelPath(mid, "/kill"), parseModel, { reason }, s); };
export const restore = async (mid: string, reason: string, s?: AbortSignal) => { if (!reasonOk(reason)) throw new LabApiError("REJECTED", "INVALID_REASON"); return call(modelPath(mid, "/restore"), parseModel, { reason }, s); };
