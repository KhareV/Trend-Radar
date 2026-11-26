/** Strict client for the P15 read-only replay API. Responses are parsed against the declared contract; anything else is discarded, never rendered.
 *  The main contract (validity, universe, records, ranks) is parsed field by field; diagnostic blocks are bounded JSON with control characters stripped. */
import { count, object, onlyFields, text } from "../v2/validation";

export const API = "P15_V1";
export const REPLAY = "P15_REPLAY_V1";
export type FailureKind = "OFFLINE" | "TIMEOUT" | "DISABLED" | "NOT_ACTIVE" | "REJECTED" | "NOT_FOUND" | "UNAVAILABLE" | "INVALID_RESPONSE";
export class ReplayApiError extends Error {
  constructor(public kind: FailureKind, public code: string | null = null) { super(kind); }
}

const nullable = <T,>(v: unknown, f: (x: unknown) => T): T | null => (v === null || v === undefined ? null : f(v));
const list = <T,>(v: unknown, cap: number, f: (x: unknown) => T): T[] => { if (!Array.isArray(v) || v.length > cap) throw new Error("list"); return v.map(f); };
const bool = (v: unknown): boolean => { if (typeof v !== "boolean") throw new Error("bool"); return v; };
const num = (v: unknown): number => { if (typeof v !== "number" || !Number.isFinite(v)) throw new Error("number"); return v; };
const oneOf = <T extends string>(v: unknown, options: readonly T[]): T => { if (typeof v !== "string" || !options.includes(v as T)) throw new Error("enum"); return v as T; };
const CONTROL = /[​-‏‪-‮⁦-⁩﻿]/g;
const free = (v: unknown, max = 400): string => { if (typeof v !== "string" || v.length > max) throw new Error("text"); return v.replace(CONTROL, ""); };
const instant = (v: unknown): string => { const s = text(v); if (!Number.isFinite(Date.parse(s))) throw new Error("time"); return s; };

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
/** Bounded, control-stripped JSON for diagnostic blocks: depth, breadth and string length are capped so a hostile response cannot exhaust the page. */
export function json(v: unknown, depth = 6): Json {
  if (v === null || typeof v === "boolean") return v;
  if (typeof v === "number") { if (!Number.isFinite(v)) throw new Error("number"); return v; }
  if (typeof v === "string") return free(v, 2000);
  if (depth <= 0) throw new Error("depth");
  if (Array.isArray(v)) { if (v.length > 2000) throw new Error("breadth"); return v.map(x => json(x, depth - 1)); }
  if (typeof v === "object") {
    const entries = Object.entries(v as Record<string, unknown>);
    if (entries.length > 200) throw new Error("breadth");
    return Object.fromEntries(entries.map(([k, x]) => [free(k, 80), json(x, depth - 1)]));
  }
  throw new Error("json");
}
const jobject = (v: unknown): Record<string, Json> => { const r = json(v); if (r === null || typeof r !== "object" || Array.isArray(r)) throw new Error("object"); return r as Record<string, Json>; };

export const VALIDITY = ["VALID_PIT_REPLAY", "SYNTHETIC_FIXTURE_ONLY", "PARTIAL", "UNREPRODUCIBLE", "RIGHTS_BLOCKED", "ARCHIVE_CORRUPT"] as const;
export type Validity = (typeof VALIDITY)[number];
export const FACTOR_STATES = ["VALID", "INSUFFICIENT_HISTORY", "MISSING_INPUT", "STALE", "PROVIDER_ERROR", "INELIGIBLE"] as const;
export const FACTORS = ["rs_raw", "momentum_12_1", "high_proximity", "excess_return_63"] as const;

export interface Dataset { dataset_id: string; kind: string; provider: string; source_id: string; universe_id: string | null; vintage: string; rights_mode: "SYNTHETIC_ONLY" | "LICENSED"; created_at: string; record_count: number; status: string; content_hash: string; manifest_hash: string; schema_version: string; blocked?: boolean }
function dataset(v: unknown): Dataset {
  const o = object(v);
  if (o.status === "RIGHTS_BLOCKED") {                                         // data whose use is not permitted now: only that fact is disclosed, never its counts, hashes or vintages
    onlyFields(o, ["dataset_id", "kind", "rights_mode", "status"]);
    return { dataset_id: text(o.dataset_id), kind: text(o.kind), provider: "", source_id: "", universe_id: null, vintage: "", rights_mode: oneOf(o.rights_mode, ["SYNTHETIC_ONLY", "LICENSED"] as const), created_at: "1970-01-01T00:00:00Z",
      record_count: 0, status: "RIGHTS_BLOCKED", content_hash: "0".repeat(64), manifest_hash: "0".repeat(64), schema_version: "", blocked: true };
  }
  onlyFields(o, ["dataset_id", "kind", "provider", "source_id", "universe_id", "vintage", "rights_mode", "created_at", "record_count", "status", "content_hash", "manifest_hash", "schema_version"]);
  const d = { dataset_id: text(o.dataset_id), kind: text(o.kind), provider: free(o.provider, 60), source_id: free(o.source_id, 80), universe_id: nullable(o.universe_id, t => free(t, 64)), vintage: free(o.vintage, 120),
    rights_mode: oneOf(o.rights_mode, ["SYNTHETIC_ONLY", "LICENSED"] as const), created_at: instant(o.created_at), record_count: count(o.record_count), status: free(o.status, 20), content_hash: text(o.content_hash), manifest_hash: text(o.manifest_hash), schema_version: free(o.schema_version, 40) };
  if (!/^ds_[0-9a-f]{24}$/.test(d.dataset_id) || !/^[0-9a-f]{64}$/.test(d.content_hash) || !/^[0-9a-f]{64}$/.test(d.manifest_hash)) throw new Error("dataset ids");
  return d;
}

export interface Capabilities { state: string; mode: string; empirical_use: string; claims: Record<string, boolean>; limitations: string[]; datasets: Dataset[]; coverage: { sessions: { first: string; last: string; count: number; calendar_basis: string } | null; universes: string[] } }
export function parseCapabilities(value: unknown): Capabilities {
  const o = object(value); onlyFields(o, ["schema_version", "replay_version", "archive_schema", "state", "mode", "empirical_use", "claims", "limitations", "datasets", "coverage"]);
  if (o.schema_version !== API) throw new Error("schema");
  const cov = object(o.coverage); onlyFields(cov, ["sessions", "universes"]);
  const sessions = nullable(cov.sessions, s => { const r = object(s); onlyFields(r, ["first", "last", "count", "calendar_basis"]); return { first: text(r.first), last: text(r.last), count: count(r.count), calendar_basis: free(r.calendar_basis, 40) }; });
  const claims = object(o.claims);
  return { state: free(o.state, 20), mode: free(o.mode, 60), empirical_use: free(o.empirical_use, 80), claims: Object.fromEntries(Object.entries(claims).map(([k, v]) => [free(k, 60), bool(v)])),
    limitations: list(o.limitations, 20, x => free(x, 500)), datasets: list(o.datasets, 200, dataset), coverage: { sessions, universes: list(cov.universes, 50, x => free(x, 64)) } };
}

export function parseVerify(value: unknown): { dataset_id: string; ok: boolean; problems: string[]; manifest_hash: string; content_hash: string; partitions: number } {
  const o = object(value); onlyFields(o, ["schema_version", "dataset_id", "ok", "problems", "manifest_hash", "content_hash", "partitions"]);
  return { dataset_id: text(o.dataset_id), ok: bool(o.ok), problems: list(o.problems, 50, x => free(x, 200)), manifest_hash: text(o.manifest_hash), content_hash: text(o.content_hash), partitions: count(o.partitions) };
}

export interface Member { listing_id: string; issuer_id: string; instrument_id: string; symbol_at_session: string | null; symbol_state: string; identity_state: string; member_since: string; assertion: string; known_at: string }
export interface Universe { as_of_utc: string; universe_id: string; decision_session?: string; revision_id: string | null; known_at: string | null; listings: Member[]; excluded: { listing_id: string; reason: string }[]; state: string }
function member(v: unknown): Member {
  const o = object(v); onlyFields(o, ["listing_id", "issuer_id", "instrument_id", "symbol_at_session", "symbol_state", "identity_state", "member_since", "assertion", "known_at"]);
  return { listing_id: text(o.listing_id), issuer_id: text(o.issuer_id), instrument_id: text(o.instrument_id), symbol_at_session: nullable(o.symbol_at_session, t => free(t, 40)), symbol_state: free(o.symbol_state, 40), identity_state: free(o.identity_state, 20),
    member_since: text(o.member_since), assertion: free(o.assertion, 300), known_at: instant(o.known_at) };
}
function universe(v: unknown): Universe {
  const o = object(v); onlyFields(o, ["as_of_utc", "universe_id", "decision_session", "revision_id", "known_at", "listings", "excluded", "state"]);
  return { as_of_utc: instant(o.as_of_utc), universe_id: free(o.universe_id, 64), decision_session: o.decision_session === undefined ? undefined : text(o.decision_session), revision_id: nullable(o.revision_id, t => free(t, 80)),
    known_at: nullable(o.known_at, instant), listings: list(o.listings, 1000, member), excluded: list(o.excluded, 2000, x => { const r = object(x); return { listing_id: text(r.listing_id), reason: free(r.reason, 80) }; }), state: free(o.state, 60) };
}

export interface FactorValue { state: (typeof FACTOR_STATES)[number]; value: number | null; reason: string | null }
export interface Rank { rank: number; percentile: number | null }
export interface FactorRecord { listing_id: string; symbol_at_session: string | null; issuer_id: string; instrument_id: string; sessions_since_listing: number; state: string; factors: Record<string, FactorValue>; ranks: Record<string, Rank | null>; inputs: Record<string, Json> }
function factorRecord(v: unknown): FactorRecord {
  const o = object(v); onlyFields(o, ["listing_id", "symbol_at_session", "issuer_id", "instrument_id", "sessions_since_listing", "state", "factors", "inputs", "ranks"]);
  const factors: Record<string, FactorValue> = {};
  for (const [name, raw] of Object.entries(object(o.factors))) {
    const f = object(raw); onlyFields(f, ["state", "value", "reason"]);
    factors[free(name, 40)] = { state: oneOf(f.state, FACTOR_STATES), value: nullable(f.value, num), reason: nullable(f.reason, t => free(t, 200)) };
    if ((factors[name].value === null) !== (factors[name].state !== "VALID")) throw new Error("a factor value exists only when it is VALID");
  }
  const ranks: Record<string, Rank | null> = {};
  for (const [name, raw] of Object.entries(object(o.ranks))) ranks[free(name, 40)] = nullable(raw, r => { const x = object(r); onlyFields(x, ["rank", "percentile"]); return { rank: num(x.rank), percentile: nullable(x.percentile, num) }; });
  return { listing_id: text(o.listing_id), symbol_at_session: nullable(o.symbol_at_session, t => free(t, 40)), issuer_id: text(o.issuer_id), instrument_id: text(o.instrument_id), sessions_since_listing: count(o.sessions_since_listing),
    state: free(o.state, 30), factors, ranks, inputs: jobject(o.inputs) };
}

export interface ReplayResult {
  as_of_utc: string; archive_as_of: string; universe_id: string; method_id?: string; price_basis?: string; factor_set?: string | null; validity: Validity; empirical_use: string; gaps: { kind: string; reason: string }[];
  universe: Universe | null; survivorship: Record<string, Json> | null; coverage: Record<string, Json>; records: FactorRecord[]; cohorts: Record<string, { cohort_size: number; state: string }>; benchmark: Record<string, Json> | null;
  saved: Record<string, Json> | null; financials: Record<string, Json> | null; outcome: Record<string, Json> | null; limitations: string[]; claims: Record<string, boolean>; decision_session?: string;
  clocks?: Record<string, Json>; calendar?: Record<string, Json>; provenance: Record<string, Json>; audit_after_cutoff?: Record<string, Json>;
}
const REPLAY_FIELDS = ["schema_version", "as_of_utc", "archive_as_of", "universe_id", "method_id", "price_basis", "factor_set", "validity", "empirical_use", "gaps", "universe", "survivorship", "coverage", "records", "cohorts", "benchmark",
  "saved", "financials", "outcome", "limitations", "claims", "decision_session", "clocks", "calendar", "provenance", "audit_after_cutoff"];
export function parseReplay(value: unknown): ReplayResult {
  const o = object(value); onlyFields(o, REPLAY_FIELDS);
  if (o.schema_version !== REPLAY) throw new Error("schema");
  const validity = oneOf(o.validity, VALIDITY);
  const claims = Object.fromEntries(Object.entries(object(o.claims)).map(([k, v]) => [free(k, 60), bool(v)]));
  if (claims.survivorship_bias_free || claims.empirically_validated || claims.forecasting_validated) throw new Error("an unsupported claim");
  const r: ReplayResult = { as_of_utc: instant(o.as_of_utc), archive_as_of: instant(o.archive_as_of), universe_id: free(o.universe_id, 64), method_id: o.method_id === undefined ? undefined : free(o.method_id, 64),
    price_basis: o.price_basis === undefined ? undefined : free(o.price_basis, 40), factor_set: o.factor_set === undefined ? undefined : nullable(o.factor_set, t => free(t, 40)), validity, empirical_use: free(o.empirical_use, 80),
    gaps: list(o.gaps, 50, g => { const x = object(g); return { kind: free(x.kind, 40), reason: free(x.reason, 80) }; }), universe: nullable(o.universe, universe), survivorship: nullable(o.survivorship, jobject), coverage: jobject(o.coverage),
    records: list(o.records, 1000, factorRecord), cohorts: Object.fromEntries(Object.entries(object(o.cohorts)).map(([k, v]) => { const c = object(v); return [free(k, 40), { cohort_size: count(c.cohort_size), state: free(c.state, 60) }]; })),
    benchmark: nullable(o.benchmark, jobject), saved: nullable(o.saved, jobject), financials: nullable(o.financials, jobject), outcome: nullable(o.outcome, jobject), limitations: list(o.limitations, 20, x => free(x, 600)), claims,
    decision_session: o.decision_session === undefined ? undefined : text(o.decision_session), clocks: o.clocks === undefined ? undefined : jobject(o.clocks), calendar: o.calendar === undefined ? undefined : jobject(o.calendar), provenance: jobject(o.provenance),
    audit_after_cutoff: o.audit_after_cutoff === undefined ? undefined : jobject(o.audit_after_cutoff) };
  // A usable verdict never accompanies an empty/blocked reconstruction, and a blocked or unreproducible replay never carries records.
  if (["UNREPRODUCIBLE", "RIGHTS_BLOCKED", "ARCHIVE_CORRUPT"].includes(validity) && r.records.length > 0) throw new Error("blocked replay with records");
  if (validity === "VALID_PIT_REPLAY" && r.empirical_use.startsWith("BLOCKED")) throw new Error("validity and empirical use disagree");
  return r;
}

export interface CallOptions { method?: "GET" | "POST"; body?: unknown; timeoutMs?: number; signal?: AbortSignal }
export async function call<T>(path: string, parse: (v: unknown) => T, opts: CallOptions = {}): Promise<T> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) throw new ReplayApiError("OFFLINE");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new DOMException("timeout", "TimeoutError")), opts.timeoutMs ?? 20000);
  opts.signal?.addEventListener("abort", () => controller.abort(), { once: true });
  let response: Response;
  try {
    response = await fetch(`/api/v2/replay${path}`, { method: opts.method ?? "GET", cache: "no-store", signal: controller.signal,
      headers: opts.body !== undefined ? { "Content-Type": "application/json" } : {}, body: opts.body === undefined ? undefined : JSON.stringify(opts.body) });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError" || controller.signal.reason instanceof DOMException && controller.signal.reason.name === "TimeoutError") throw new ReplayApiError("TIMEOUT");
    throw new ReplayApiError("OFFLINE");
  } finally { clearTimeout(timer); }
  let body: unknown = null;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok) {
    const code = (() => { try { return text((object(object(body).detail)).code); } catch { return null; } })();
    if (response.status === 403) throw new ReplayApiError("DISABLED", code);
    if (response.status === 404) throw new ReplayApiError("NOT_FOUND", code);
    if (response.status === 422) throw new ReplayApiError("REJECTED", code);
    if (response.status === 503 && (code === "ARCHIVE_NOT_ACTIVE" || code === "ARCHIVE_UNAVAILABLE" || code === "ARCHIVE_UNCONFIGURED")) throw new ReplayApiError("NOT_ACTIVE", code);
    throw new ReplayApiError("UNAVAILABLE", code);
  }
  try { return parse(body); } catch { throw new ReplayApiError("INVALID_RESPONSE"); }
}
