/** Strict client for the P14 monitoring API. Every response is parsed against the declared contract; anything else is discarded, never rendered. */
import { count, object, onlyFields, text } from "../v2/validation";

export const API = "P14_V1";
export type FailureKind = "OFFLINE" | "TIMEOUT" | "DISABLED" | "NOT_ACTIVE" | "KEY_REQUIRED" | "REJECTED" | "NOT_FOUND" | "CONFLICT" | "UNAVAILABLE" | "INVALID_RESPONSE";
export class MonitorApiError extends Error {
  constructor(public kind: FailureKind, public code: string | null = null) { super(kind); }
}

const nullable = <T,>(v: unknown, f: (x: unknown) => T): T | null => (v === null ? null : f(v));
const list = <T,>(v: unknown, cap: number, f: (x: unknown) => T): T[] => { if (!Array.isArray(v) || v.length > cap) throw new Error("list"); return v.map(f); };
const bool = (v: unknown): boolean => { if (typeof v !== "boolean") throw new Error("bool"); return v; };
const oneOf = <T extends string>(v: unknown, options: readonly T[]): T => { if (typeof v !== "string" || !options.includes(v as T)) throw new Error("enum"); return v as T; };
const free = (v: unknown, max = 400): string => { if (typeof v !== "string" || v.length > max) throw new Error("text"); return v.replace(/[​-‏‪-‮⁦-⁩﻿]/g, ""); };
const instant = (v: unknown): string => { const s = text(v); if (!Number.isFinite(Date.parse(s))) throw new Error("time"); return s; };

export const ALERT_STATUS = ["ACTIVE", "ACKNOWLEDGED", "DISMISSED", "RETRACTED", "SUPERSEDED"] as const;
export const EVIDENCE_CLASS = ["TECHNICAL_OBSERVATION", "VERIFIED_EVENT", "CATALYST"] as const;
export interface AlertView {
  alert_id: string; rule_id: string; rule_version: number; rule_hash: string; kind: string; evidence_class: (typeof EVIDENCE_CLASS)[number]; subject: string; issuer_id: string | null;
  session_date: string | null; available_at: string | null; created_at: string; status: (typeof ALERT_STATUS)[number]; status_at: string | null; status_reason: string | null; superseded_by: string | null;
  dedupe_key: string; display: "SHOWN" | "WITHHELD"; summary: AlertSummary; audit?: { at: string; action: string; detail: Record<string, unknown> }[];
}
export interface AlertSummary { withheld: boolean; reason: string | null; headline: string | null; klass: string | null; what_changed: Record<string, unknown>; method: Record<string, unknown>; source: Record<string, unknown>; availability: string | null; relevance: string | null; disclosure: string }

function summary(value: unknown): AlertSummary {
  const o = object(value);
  if (o.withheld === true) {
    onlyFields(o, ["withheld", "reason", "class", "disclosure"]);
    return { withheld: true, reason: free(o.reason, 80), headline: null, klass: o.class == null ? null : free(o.class, 40), what_changed: {}, method: {}, source: {}, availability: null, relevance: null, disclosure: free(o.disclosure, 300) };
  }
  onlyFields(o, ["headline", "class", "what_changed", "reason", "method", "source", "availability", "relevance", "disclosure"]);
  const flat = (x: unknown) => { const r = object(x); for (const v of Object.values(r)) if (v !== null && !["string", "number", "boolean", "object"].includes(typeof v)) throw new Error("value"); return r; };
  return { withheld: false, reason: free(o.reason, 400), headline: free(o.headline, 400), klass: free(o.class, 40), what_changed: flat(o.what_changed), method: flat(o.method), source: flat(o.source),
    availability: nullable(o.availability, instant), relevance: free(o.relevance, 400), disclosure: free(o.disclosure, 300) };
}
export function parseAlert(value: unknown): AlertView {
  const o = object(value);
  onlyFields(o, ["alert_id", "rule_id", "rule_version", "rule_hash", "kind", "evidence_class", "subject", "issuer_id", "session_date", "available_at", "created_at", "status", "status_at", "status_reason", "superseded_by", "dedupe_key", "summary", "display", "audit"]);
  const result: AlertView = { alert_id: text(o.alert_id), rule_id: text(o.rule_id), rule_version: count(o.rule_version), rule_hash: text(o.rule_hash), kind: text(o.kind), evidence_class: oneOf(o.evidence_class, EVIDENCE_CLASS),
    subject: text(o.subject), issuer_id: nullable(o.issuer_id, text), session_date: nullable(o.session_date, text), available_at: nullable(o.available_at, instant), created_at: instant(o.created_at),
    status: oneOf(o.status, ALERT_STATUS), status_at: nullable(o.status_at, instant), status_reason: nullable(o.status_reason, t => free(t, 80)), superseded_by: nullable(o.superseded_by, text), dedupe_key: text(o.dedupe_key),
    display: oneOf(o.display, ["SHOWN", "WITHHELD"] as const), summary: summary(o.summary) };
  if (!/^alt_[a-f0-9]{24}$/.test(result.alert_id) || (result.display === "WITHHELD") !== result.summary.withheld) throw new Error("alert contract");
  if (o.audit !== undefined) result.audit = list(o.audit, 200, a => { const r = object(a); onlyFields(r, ["at", "action", "detail"]); return { at: instant(r.at), action: free(r.action, 60), detail: object(r.detail) }; });
  return result;
}
export function parseAlerts(value: unknown): AlertView[] {
  const o = object(value); onlyFields(o, ["schema_version", "alerts"]);
  if (o.schema_version !== API) throw new Error("schema");
  return list(o.alerts, 200, parseAlert);
}

export interface Unknown { rule_id: string | null; subject: string | null; reason: string }
export interface EvaluateResult { state: "COMPLETED" | "NO_RULES"; created: string[]; unchanged: number; suppressed: number; corrected: number; retracted: number; superseded: number; unknown: Unknown[]; context: string; session_date: string | null }
export function parseEvaluate(value: unknown): EvaluateResult {
  const o = object(value);
  onlyFields(o, ["schema_version", "state", "evaluation", "created", "reinstated", "delivery", "unchanged", "suppressed_cooldown", "corrected", "retracted", "superseded", "unknown", "context"]);
  if (o.schema_version !== API) throw new Error("schema");
  const state = oneOf(o.state, ["COMPLETED", "NO_RULES"] as const);
  const evaluation = o.evaluation == null ? null : object(o.evaluation);
  return { state, created: list(o.created ?? [], 200, text), unchanged: count(o.unchanged ?? 0), suppressed: list(o.suppressed_cooldown ?? [], 200, x => x).length, corrected: list(o.corrected ?? [], 200, text).length,
    retracted: list(o.retracted ?? [], 200, text).length, superseded: list(o.superseded ?? [], 200, text).length,
    unknown: list(o.unknown ?? [], 500, u => { const r = object(u); onlyFields(r, ["rule_id", "subject", "reason"]); return { rule_id: nullable(r.rule_id, text), subject: nullable(r.subject, text), reason: free(r.reason, 120) }; }),
    context: free(o.context ?? "NOT_REQUESTED", 80), session_date: evaluation ? nullable(evaluation.session_date, text) : null };
}

export interface Catalyst {
  catalyst_id: string; event_type: string; issuer_ids: string[]; scheduled_date: string; date_confidence: string; state: string; state_reason: string; lifecycle: string; days_until: number;
  previous_date: string | null; timezone: string; time_of_day: string; scheduled_at: null; corroborating_reports: number; source: { source_id: string; authority: number; document_id: string }; available_at: string; note: string;
}
export const CATALYST_STATES = ["CONFIRMED", "ESTIMATED", "UNVERIFIED", "RESCHEDULED", "CANCELLED", "SUPERSEDED"] as const;
export function parseCatalysts(value: unknown): { catalysts: Catalyst[]; withheld: number; unresolved: { listing_id: string; reason: string }[] } {
  const o = object(value); onlyFields(o, ["schema_version", "rights_mode", "as_of", "catalysts", "withheld", "unresolved", "issuers"]);
  if (o.schema_version !== API || o.rights_mode !== "SYNTHETIC_ONLY") throw new Error("schema");
  return { catalysts: list(o.catalysts, 200, c => {
    const r = object(c);
    onlyFields(r, ["catalyst_id", "event_id", "cluster_id", "event_type", "issuer_ids", "scheduled_date", "scheduled_at", "date_precision", "timezone", "time_of_day", "market_session", "date_confidence", "state", "state_reason", "lifecycle", "days_until", "previous_date", "revision_no", "supersedes_event_id", "corroborating_reports", "source", "source_claim_ids", "published_at", "available_at", "first_available_at", "pit_eligible", "note"]);
    const source = object(r.source); onlyFields(source, ["source_id", "authority", "document_id"]);
    if (r.scheduled_at !== null || r.pit_eligible !== false || !/^\d{4}-\d\d-\d\d$/.test(text(r.scheduled_date))) throw new Error("catalyst contract");     // a time of day is never invented
    return { catalyst_id: text(r.catalyst_id), event_type: text(r.event_type), issuer_ids: list(r.issuer_ids, 10, text), scheduled_date: text(r.scheduled_date), date_confidence: oneOf(r.date_confidence, ["CONFIRMED", "ESTIMATED", "UNVERIFIED", "NOT_APPLICABLE"] as const),
      state: oneOf(r.state, CATALYST_STATES), state_reason: free(r.state_reason, 80), lifecycle: oneOf(r.lifecycle, ["UPCOMING", "DATE_PASSED"] as const), days_until: typeof r.days_until === "number" ? r.days_until : (() => { throw new Error("days"); })(),
      previous_date: nullable(r.previous_date, text), timezone: free(r.timezone, 40), time_of_day: free(r.time_of_day, 40), scheduled_at: null, corroborating_reports: count(r.corroborating_reports),
      source: { source_id: text(source.source_id), authority: count(source.authority), document_id: text(source.document_id) }, available_at: instant(r.available_at), note: free(r.note, 400) };
  }), withheld: count(o.withheld), unresolved: list(o.unresolved, 100, u => { const r = object(u); onlyFields(r, ["listing_id", "reason"]); return { listing_id: text(r.listing_id), reason: free(r.reason, 80) }; }) };
}

export const DIGEST_CLASSES = ["TECHNICAL_OBSERVATION", "DATA_HEALTH", "VERIFIED_FACT", "UNVERIFIED_REPORT", "ESTIMATE", "HYPOTHESIS", "CONTESTED", "RETRACTION", "REVISION"] as const;
export interface DigestItem { kind: string; evidence_class: (typeof DIGEST_CLASSES)[number]; subject: string; headline: string; what_changed: Record<string, unknown>; source: Record<string, unknown>; available_at: string; relevance: string; dedupe_key: string; contested: boolean }
export interface Digest { state: "CHANGES" | "NO_CHANGES"; items: DigestItem[]; classes: Record<string, number>; sections: Record<string, { state: string; reason: string | null; withheld: number }>; blocked: { subject: string; reason: string; scope: string }[]; since: string; generated_at: string; disclosure: string }
export function parseDigest(value: unknown): Digest {
  const o = object(value); onlyFields(o, ["schema_version", "since", "generated_at", "items", "classes", "sections", "blocked", "disclosure", "state"]);
  if (o.schema_version !== API) throw new Error("schema");
  const items = list(o.items, 500, i => {
    const r = object(i);
    onlyFields(r, ["kind", "evidence_class", "subject", "headline", "what_changed", "source", "available_at", "relevance", "dedupe_key", "contested"]);
    return { kind: text(r.kind), evidence_class: oneOf(r.evidence_class, DIGEST_CLASSES), subject: text(r.subject), headline: free(r.headline), what_changed: object(r.what_changed), source: object(r.source), available_at: instant(r.available_at),
      relevance: free(r.relevance), dedupe_key: text(r.dedupe_key), contested: r.contested === true };
  });
  if (new Set(items.map(i => i.dedupe_key)).size !== items.length) throw new Error("duplicate digest items");
  const sections = Object.fromEntries(Object.entries(object(o.sections)).map(([k, v]) => { const r = object(v); onlyFields(r, ["state", "reason", "withheld"]); return [free(k, 40), { state: free(r.state, 40), reason: r.reason == null ? null : free(r.reason, 80), withheld: r.withheld == null ? 0 : count(r.withheld) }]; }));
  return { state: oneOf(o.state, ["CHANGES", "NO_CHANGES"] as const), items, classes: Object.fromEntries(Object.entries(object(o.classes)).map(([k, v]) => [free(k, 40), count(v)])), sections,
    blocked: list(o.blocked, 500, b => { const r = object(b); return { subject: text(r.subject), reason: free(r.reason, 80), scope: free(r.scope, 40) }; }), since: instant(o.since), generated_at: instant(o.generated_at), disclosure: free(o.disclosure, 300) };
}

export interface ConsentChannel { channel: "EMAIL" | "PUSH" | "WEBHOOK"; state: "NOT_GRANTED" | "GRANTED" | "WITHDRAWN"; effective: boolean; destination_masked: string | null; updated_at: string | null }
export function parseConsent(value: unknown): { delivery_enabled: boolean; mode: "MOCK_ONLY"; channels: ConsentChannel[] } {
  const o = object(value); onlyFields(o, ["schema_version", "delivery_enabled", "mode", "channels"]);
  if (o.schema_version !== API || o.mode !== "MOCK_ONLY") throw new Error("schema");
  return { delivery_enabled: bool(o.delivery_enabled), mode: "MOCK_ONLY", channels: list(o.channels, 3, c => {
    const r = object(c); onlyFields(r, ["channel", "state", "effective", "destination_masked", "statement_version", "updated_at"]);
    return { channel: oneOf(r.channel, ["EMAIL", "PUSH", "WEBHOOK"] as const), state: oneOf(r.state, ["NOT_GRANTED", "GRANTED", "WITHDRAWN"] as const), effective: bool(r.effective), destination_masked: nullable(r.destination_masked, t => free(t, 40)), updated_at: nullable(r.updated_at, instant) };
  }) };
}
export function parseCapabilities(value: unknown): { state: "ACTIVE" | "DISABLED" | "NOT_INITIALISED"; delivery_enabled: boolean } {
  const o = object(value); onlyFields(o, ["schema_version", "rights_mode", "state", "delivery", "privacy", "limits"]);
  if (o.schema_version !== API || o.rights_mode !== "SYNTHETIC_ONLY") throw new Error("schema");
  const d = object(o.delivery);
  return { state: oneOf(o.state, ["ACTIVE", "DISABLED", "NOT_INITIALISED"] as const), delivery_enabled: bool(d.delivery_enabled) };
}

// ---- transport -------------------------------------------------------------------------------------------------------------------
export interface CallOptions { key?: string; method?: string; body?: unknown; timeoutMs?: number; signal?: AbortSignal }
export async function call<T>(path: string, parse: (v: unknown) => T, opts: CallOptions = {}): Promise<T> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) throw new MonitorApiError("OFFLINE");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new DOMException("timeout", "TimeoutError")), opts.timeoutMs ?? 8000);
  opts.signal?.addEventListener("abort", () => controller.abort(), { once: true });
  let response: Response;
  try {
    response = await fetch(`/api/v2/monitor${path}`, { method: opts.method ?? "GET", cache: "no-store", signal: controller.signal,
      headers: { ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}), ...(opts.key ? { "X-TR-Workspace": opts.key } : {}) }, body: opts.body === undefined ? undefined : JSON.stringify(opts.body) });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError" || controller.signal.reason instanceof DOMException && controller.signal.reason.name === "TimeoutError") throw new MonitorApiError("TIMEOUT");
    throw new MonitorApiError("OFFLINE");
  } finally { clearTimeout(timer); }
  let body: unknown = null;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok) {
    const code = (() => { try { return text((object(object(body).detail)).code); } catch { return null; } })();
    if (response.status === 403) throw new MonitorApiError("DISABLED", code);
    if (response.status === 401) throw new MonitorApiError("KEY_REQUIRED", code);
    if (response.status === 404) throw new MonitorApiError("NOT_FOUND", code);
    if (response.status === 409) throw new MonitorApiError("CONFLICT", code);
    if (response.status === 422) throw new MonitorApiError("REJECTED", code);
    if (response.status === 503 && (code === "MONITORING_NOT_ACTIVE" || code === "MONITOR_STORE_UNAVAILABLE" || code === "MONITOR_STORE_UNCONFIGURED")) throw new MonitorApiError("NOT_ACTIVE", code);
    throw new MonitorApiError("UNAVAILABLE", code);
  }
  try { return parse(body); } catch { throw new MonitorApiError("INVALID_RESPONSE"); }
}
