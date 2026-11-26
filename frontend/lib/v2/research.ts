/** Strict P12 company research adapter. Context is never cached by this client. */
import { parseEvidenceEnvelope, type EvidenceEnvelope } from "./evidence";
import { parseEventRow, parseFactRevision, type EventRow, type FactRevision } from "./knowledge";
import { count, object, onlyFields, text, utc } from "./validation";

export type CoverageState = "AVAILABLE" | "PARTIAL" | "UNAVAILABLE" | "NOT_CONNECTED";
export interface ResearchCoverage { state: CoverageState; visible: number; withheld: number; truncated: boolean; reason: string | null }
export interface ResearchMetric {
  metric_id: string; state: "AVAILABLE" | "UNAVAILABLE" | "NOT_MEANINGFUL" | "NOT_APPLICABLE";
  value: string | null; reason: string | null; unit: "fraction" | "multiple"; definition: string;
  method_version: "P12_METRICS_V1"; period_start: string; period_end: string; period_type: string;
  consolidation: "STANDALONE" | "CONSOLIDATED"; input_revision_ids: string[];
}
export interface ResearchItem {
  kind: "TECHNICAL_OBSERVATION" | "VERIFIED_EVENT" | "UNVERIFIED_CLAIM" | "COUNTEREVIDENCE";
  description: string; source_refs: string[]; available_at: string; verification_state: string; quant_method_id: string | null;
}
export interface ResearchEnvelope {
  schema_version: "P12_V1"; rights_mode: "SYNTHETIC_ONLY"; issuer_id: string; listing_id: string; instrument_id: string;
  as_known_at: string; generated_at: string; consolidation: "STANDALONE" | "CONSOLIDATED";
  technical: EvidenceEnvelope; facts: FactRevision[]; events: EventRow[]; derived_metrics: ResearchMetric[];
  why_now: ResearchItem[]; supporting: ResearchItem[]; contradicting: ResearchItem[];
  source_links: Record<string, string | null>;
  coverage: Record<"financials" | "events" | "governance" | "ownership" | "technical", ResearchCoverage>;
  limitations: string[];
}
const SCOPE = ["STANDALONE", "CONSOLIDATED"] as const;
const METRIC_STATE = ["AVAILABLE", "UNAVAILABLE", "NOT_MEANINGFUL", "NOT_APPLICABLE"] as const;
const COVERAGE_STATE = ["AVAILABLE", "PARTIAL", "UNAVAILABLE", "NOT_CONNECTED"] as const;
const ITEM_KIND = ["TECHNICAL_OBSERVATION", "VERIFIED_EVENT", "UNVERIFIED_CLAIM", "COUNTEREVIDENCE"] as const;
const COVERAGE_KEYS = ["financials", "events", "governance", "ownership", "technical"] as const;
function oneOf<T extends string>(value: unknown, options: readonly T[]): T {
  if (typeof value !== "string" || !options.includes(value as T)) throw new Error("Unexpected research state");
  return value as T;
}
function list<T>(value: unknown, parse: (entry: unknown) => T, max = 100): T[] {
  if (!Array.isArray(value) || value.length > max) throw new Error("Unbounded research list");
  return value.map(parse);
}
function optionalText(value: unknown): string | null { return value === null ? null : text(value); }
function day(value: unknown): string {
  const result = text(value);
  if (!/^\d{4}-\d\d-\d\d$/.test(result) || !Number.isFinite(Date.parse(`${result}T00:00:00Z`)) || new Date(`${result}T00:00:00Z`).toISOString().slice(0, 10) !== result) throw new Error("Invalid financial period");
  return result;
}
function decimal(value: unknown): string {
  const result = text(value);
  if (!/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(result) || result.length > 80) throw new Error("Invalid exact decimal");
  return result;
}
function metric(value: unknown): ResearchMetric {
  const row = object(value);
  onlyFields(row, ["metric_id", "state", "value", "reason", "unit", "definition", "method_version", "period_start", "period_end", "period_type", "consolidation", "input_revision_ids"]);
  const state = oneOf(row.state, METRIC_STATE), amount = row.value === null ? null : decimal(row.value), reason = optionalText(row.reason);
  if (state === "AVAILABLE" ? (amount === null || reason !== null) : (amount !== null || reason === null)) throw new Error("Metric state contradicts its value");
  if (row.method_version !== "P12_METRICS_V1") throw new Error("Unknown research metric method");
  const start = day(row.period_start), end = day(row.period_end);
  if (end < start) throw new Error("Financial period is reversed");
  const inputRevisions = list(row.input_revision_ids, text, 20);
  if (state === "AVAILABLE" && inputRevisions.length === 0) throw new Error("Available metric lacks input revisions");
  return { metric_id: text(row.metric_id), state, value: amount, reason, unit: oneOf(row.unit, ["fraction", "multiple"]), definition: text(row.definition),
    method_version: "P12_METRICS_V1", period_start: start, period_end: end, period_type: text(row.period_type), consolidation: oneOf(row.consolidation, SCOPE),
    input_revision_ids: inputRevisions };
}
function item(value: unknown): ResearchItem {
  const row = object(value);
  onlyFields(row, ["kind", "description", "source_refs", "available_at", "verification_state", "quant_method_id"]);
  const refs = list(row.source_refs, text, 20);
  if (!refs.length) throw new Error("Research item has no evidence references");
  return { kind: oneOf(row.kind, ITEM_KIND), description: text(row.description), source_refs: refs, available_at: utc(row.available_at),
    verification_state: text(row.verification_state), quant_method_id: optionalText(row.quant_method_id) };
}
function coverage(value: unknown): ResearchCoverage {
  const row = object(value);
  onlyFields(row, ["state", "visible", "withheld", "truncated", "reason"]);
  if (typeof row.truncated !== "boolean") throw new Error("Invalid coverage truncation");
  return { state: oneOf(row.state, COVERAGE_STATE), visible: count(row.visible), withheld: count(row.withheld), truncated: row.truncated, reason: optionalText(row.reason) };
}

export function parseResearch(value: unknown, expected: { issuer_id: string; listing_id: string; scan_run_id: string; manifest_sha256: string; consolidation: "STANDALONE" | "CONSOLIDATED"; as_known_at?: string }): ResearchEnvelope {
  const row = object(value);
  onlyFields(row, ["schema_version", "rights_mode", "issuer_id", "listing_id", "instrument_id", "as_known_at", "generated_at", "consolidation", "technical", "facts", "events", "derived_metrics", "why_now", "supporting", "contradicting", "source_links", "coverage", "limitations"]);
  if (row.schema_version !== "P12_V1" || row.rights_mode !== "SYNTHETIC_ONLY") throw new Error("Unsupported research contract or rights");
  const technical = parseEvidenceEnvelope(row.technical);
  const issuer = text(row.issuer_id), listing = text(row.listing_id), instrument = text(row.instrument_id), asKnown = utc(row.as_known_at);
  const scope = oneOf(row.consolidation, SCOPE);
  if (issuer !== expected.issuer_id || listing !== expected.listing_id || scope !== expected.consolidation ||
      technical.scan_run_id !== expected.scan_run_id || technical.manifest_sha256 !== expected.manifest_sha256 ||
      technical.data.identity.issuer_id !== issuer || technical.data.identity.instrument_id !== instrument || technical.data.identity.listing_id !== listing) throw new Error("Research identity or generation mismatch");
  const requestedInstant = expected.as_known_at ?? technical.published_at;
  if (Date.parse(asKnown) !== Date.parse(requestedInstant)) throw new Error("Research returned for a different historical time");
  // The service reads at most ten pages of 100 facts and events. A distinct
  // observed period can yield ten metric states, including unavailable ones.
  const facts = list(row.facts, parseFactRevision, 1000), events = list(row.events, parseEventRow, 1000);
  if (facts.some(f => f.issuer_id !== issuer || f.consolidation !== scope || Date.parse(f.first_known_at) > Date.parse(asKnown)) ||
      events.some(e => !e.issuer_ids.includes(issuer) || Date.parse(e.available_at) > Date.parse(asKnown))) throw new Error("Research contains unrelated or future evidence");
  const metrics = list(row.derived_metrics, metric, 10000);
  if (metrics.some(m => m.consolidation !== scope)) throw new Error("Metric scope differs from selection");
  const factIds = new Set(facts.map(f => f.revision_id));
  if (metrics.some(m => m.input_revision_ids.some(id => !factIds.has(id)))) throw new Error("Metric cites an unavailable fact revision");
  const rawCoverage = object(row.coverage);
  onlyFields(rawCoverage, [...COVERAGE_KEYS]);
  const parsedCoverage = Object.fromEntries(COVERAGE_KEYS.map(key => [key, coverage(rawCoverage[key])])) as ResearchEnvelope["coverage"];
  const whyNow = list(row.why_now, item, 10000), supporting = list(row.supporting, item, 10000), contradicting = list(row.contradicting, item, 10000);
  if ([...whyNow, ...supporting, ...contradicting].some(entry => Date.parse(entry.available_at) > Date.parse(asKnown))) throw new Error("Research explanation leaks future evidence");
  const allowedRefs = new Set([technical.scan_run_id, technical.data.transitions.baseline?.scan_run_id,
    ...events.flatMap(event => [event.event_id, event.document_id, ...event.claims.flatMap(claim => [claim.claim_id, claim.evidence.document_id])])].filter((ref): ref is string => typeof ref === "string"));
  if ([...whyNow, ...supporting, ...contradicting].some(entry => entry.source_refs.some(ref => !allowedRefs.has(ref)))) throw new Error("Research explanation cites unavailable evidence");
  const rawLinks = object(row.source_links);
  if (Object.keys(rawLinks).length > events.length || Object.keys(rawLinks).some(id => !events.some(event => event.event_id === id))) throw new Error("Unrelated source link");
  const links: Record<string, string | null> = Object.create(null);
  for (const [id, value] of Object.entries(rawLinks)) {
    if (value === null) { links[id] = null; continue; }
    const link = text(value);
    let parsed: URL;
    try { parsed = new URL(link); } catch { throw new Error("Invalid source URL"); }
    if (parsed.protocol !== "https:" || parsed.username || parsed.password || parsed.search || parsed.hash || !parsed.hostname || parsed.href !== link) throw new Error("Unsafe source URL");
    links[id] = link;
  }
  return { schema_version: "P12_V1", rights_mode: "SYNTHETIC_ONLY", issuer_id: issuer, listing_id: listing, instrument_id: instrument, as_known_at: asKnown,
    generated_at: utc(row.generated_at), consolidation: scope, technical, facts, events, derived_metrics: metrics, why_now: whyNow, supporting, contradicting,
    source_links: links, coverage: parsedCoverage, limitations: list(row.limitations, text, 50) };
}
