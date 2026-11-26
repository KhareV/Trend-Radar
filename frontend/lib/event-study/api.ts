/** P17 transport. Source text is bounded data; no paths or markup come from responses. */
import { json, jobject, object, onlyFields, oneOf, free, claims, count, list, type Json } from "../lab/parse";
import { LabApiError, STATE_NAMES, type ExpState } from "../lab/api";
export type { Json };
export type Block = Record<string, Json>;
export const BASE = "/api/v2/event-studies";
export const ID = /^exp_[0-9a-f]{24}$/;
export interface Study { study_id: string; state: ExpState; spec: Block; manifest: Block | null; cohort: Block | null; trials: Block[]; selection: Block | null; test: Block | null; validity: Block | null; labels: string[]; claims: Record<string, boolean>; limitations: string[]; test_status: string }
const nullableBlock = (v: unknown) => v === null ? null : jobject(v, 15);
function checkClaims(v: Json): void {
  if (Array.isArray(v)) { v.forEach(checkClaims); return; }
  if (v && typeof v === "object" && !Array.isArray(v) && v.evidence_valid === false && v.passage !== null && v.passage !== undefined) throw Error("withheld evidence");
  if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) {
    // P11 primary evidence has an array of sourced claims, distinct from P17 boolean claim flags.
    if (k === "claims" && x && typeof x === "object" && !Array.isArray(x)) claims(x);
    else checkClaims(x);
  }
}
function checked(v: unknown): Block { const out = jobject(v, 18); checkClaims(out); return out; }
export function parseStudy(v: unknown): Study {
  const o = object(v); onlyFields(o, ["schema_version", "study_id", "state", "spec", "manifest", "cohort", "trials", "selection", "test", "validity", "labels", "claims", "limitations", "test_status"]);
  if (o.schema_version !== "P17_V1" || !ID.test(String(o.study_id))) throw Error("schema");
  const all = checked(o); const state = oneOf(o.state, STATE_NAMES);
  if (!Array.isArray(o.trials) || o.trials.length > 200) throw Error("trials");
  const strings = (v: unknown) => { if (!Array.isArray(v) || v.length > 100) throw Error("strings"); return v.map(x => free(x, 4000)); };
  const uncertainty = jobject(object(o.spec).uncertainty);
  oneOf(uncertainty.domain, ["UNVERIFIED", "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS"] as const);
  const validateInference = (v: Json): void => {
    if (Array.isArray(v)) { v.forEach(validateInference); return; }
    if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) {
      if (k === "inference" && x && typeof x === "object" && !Array.isArray(x)) {
        oneOf(x.state, ["AVAILABLE", "UNAVAILABLE", "UNDEFINED", "INSUFFICIENT_SAMPLE"] as const);
        if (x.state === "AVAILABLE" || [x.p_value, x.low, x.high].some(n => n !== null && n !== undefined)) throw Error("unsupported inference");
      }
      validateInference(x);
    }
  };
  validateInference(all);
  const out = { study_id: free(o.study_id, 28), state, spec: jobject(o.spec), manifest: nullableBlock(o.manifest), cohort: nullableBlock(o.cohort), trials: o.trials.map(x => jobject(x, 15)), selection: nullableBlock(o.selection), test: nullableBlock(o.test), validity: nullableBlock(o.validity), labels: strings(o.labels), claims: claims(o.claims), limitations: strings(o.limitations), test_status: free(o.test_status, 80) };
  if (out.test !== null && state !== "TEST_EVALUATED") throw Error("test state");
  if (out.validity?.results_visible === false && (out.test || out.selection || out.trials.length || out.cohort)) throw Error("withheld");
  void all; return out;
}
export function parseCapabilities(v: unknown): Block {
  const raw = object(v); onlyFields(raw, ["schema_version", "state", "mode", "defaults", "taxonomy", "studies", "coverage", "claims", "limitations"]);
  const out = checked(raw); if (out.schema_version !== "P17_V1") throw Error("schema");
  oneOf(out.state, ["ACTIVE", "UNAVAILABLE"] as const); oneOf(out.mode, ["FIXTURE_SYNTHETIC_ONLY"] as const);
  jobject(out.defaults); list(out.taxonomy, 100, x => free(x, 80)); count(out.studies);
  const c = object(out.coverage); onlyFields(c, ["datasets", "events"]); count(c.datasets); count(c.events);
  claims(out.claims); list(out.limitations, 100, x => free(x, 4000)); return out;
}
export function parseList(v: unknown): Block[] { const raw = object(v); onlyFields(raw, ["schema_version", "studies"]); const o = checked(raw); if (o.schema_version !== "P17_V1" || !Array.isArray(o.studies) || o.studies.length > 1000) throw Error("list"); return o.studies.map(x => { const r = jobject(x); onlyFields(r, ["study_id", "title", "state"]); oneOf(r.state, STATE_NAMES); free(r.title, 120); if (!ID.test(String(r.study_id))) throw Error("id"); return r; }); }
export function parseReproduction(v: unknown): Block { const o = checked(v); if (o.schema_version !== "P17_V1" || typeof o.match !== "boolean" || typeof o.reproducible !== "boolean") throw Error("reproduction"); if (o.match && (!o.reproducible || o.stored_hash !== o.recomputed_hash)) throw Error("match"); return o; }
export async function send(path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  if (signal?.aborted) throw new DOMException("aborted", "AbortError");
  if (typeof navigator !== "undefined" && !navigator.onLine) throw new LabApiError("OFFLINE");
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 120000);
  const abort = () => ctl.abort(); signal?.addEventListener("abort", abort, { once: true });
  try { const r = await fetch(BASE + path, { cache: "no-store", method: body === undefined ? "GET" : "POST", signal: ctl.signal, headers: body === undefined ? {} : { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
    if (!r.ok) { let code: string | null = null; try { const detail = object(object(await r.json()).detail); if (typeof detail.code === "string" && /^[A-Z0-9_]{1,80}$/.test(detail.code)) code = detail.code; } catch {} throw new LabApiError(r.status === 403 ? "DISABLED" : r.status === 409 ? "CONFLICT" : r.status === 422 ? "REJECTED" : r.status === 404 ? "NOT_FOUND" : r.status === 429 ? "BUSY" : "UNAVAILABLE", code, r.status); } return r;
  } catch (e) { if (e instanceof LabApiError) throw e; if (signal?.aborted) throw new DOMException("aborted", "AbortError"); throw new LabApiError(ctl.signal.aborted ? "TIMEOUT" : "OFFLINE"); }
  finally { clearTimeout(timer); signal?.removeEventListener("abort", abort); }
}
export async function call<T>(path: string, parse: (v: unknown) => T, body?: unknown, signal?: AbortSignal): Promise<T> { const r = await send(path, body, signal); try { const raw = await r.text(); if (raw.length > 20000000) throw Error("size"); return parse(JSON.parse(raw)); } catch { throw new LabApiError("INVALID_RESPONSE"); } }
export const studyPath = (id: string, suffix = "") => { if (!ID.test(id)) throw new LabApiError("REJECTED", "INVALID_STUDY_ID"); return `/studies/${id}${suffix}`; };
export const getCapabilities = (s?: AbortSignal) => call("/capabilities", parseCapabilities, undefined, s);
export const listStudies = (s?: AbortSignal) => call("/studies", parseList, undefined, s);
export const getStudy = (id: string, s?: AbortSignal) => call(studyPath(id), parseStudy, undefined, s);
export const register = (spec: Block, s?: AbortSignal) => call("/studies", parseStudy, json(spec), s);
export const action = (id: string, step: "lock" | "search" | "test", s?: AbortSignal) => call(studyPath(id, `/${step}`), parseStudy, step === "test" ? { confirm_single_use: true } : {}, s);
export const reproduce = (id: string, target: string, s?: AbortSignal) => { if (!/^(TEST|t_[0-9a-f]{16})$/.test(target)) throw new LabApiError("REJECTED"); return call(studyPath(id, "/reproduce"), parseReproduction, { target }, s); };
export async function exportStudy(id: string, format: "json" | "csv", s?: AbortSignal) { const r = await send(studyPath(id, `/export?format=${format}`), undefined, s), blob = await r.blob(); if (blob.size > 20000000) throw new LabApiError("INVALID_RESPONSE"); return { blob, filename: `${id}.${format}` }; }
