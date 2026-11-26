/** P11 point-in-time financial facts and event/claim contracts. Values are untrusted until parsed here; a contradictory response is refused, not rendered. */
import { object, onlyFields, text as rawText, utc } from "./validation";

export const KNOWLEDGE_API = "P11_V1";
const VALUE_STATES = ["REPORTED", "NOT_REPORTED", "NOT_APPLICABLE", "DERIVED"] as const;
const PERIODS = ["QUARTER", "HALF_YEAR", "NINE_MONTHS", "ANNUAL", "POINT"] as const;
const SCOPES = ["CONSOLIDATED", "STANDALONE"] as const;
const SCALES = ["UNITS", "THOUSANDS", "LAKHS", "MILLIONS", "CRORES", "BILLIONS"] as const;
const SCALE_FACTOR: Record<(typeof SCALES)[number], bigint> = { UNITS: BigInt(1), THOUSANDS: BigInt(1000), LAKHS: BigInt(100000), MILLIONS: BigInt(1000000), CRORES: BigInt(10000000), BILLIONS: BigInt(1000000000) };
const AUDIT = ["AUDITED", "UNAUDITED", "LIMITED_REVIEW", "NOT_STATED"] as const;
const VERIFICATION = ["CONFIRMED_FILING_FACT", "UNVERIFIED_REPORT", "INFERENCE", "CONTESTED", "WITHDRAWN"] as const;
const STATUSES = ["ACTIVE", "SUPERSEDED", "WITHDRAWN"] as const;
const LINK_STATUS = ["RESOLVED", "AMBIGUOUS", "UNLINKED", "CONFLICTED"] as const;
const DECIMAL = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$/;

const clean = (value: string): string => value.replace(/\p{Cf}/gu, "");
const text = (value: unknown): string => clean(rawText(value));
const nullableText = (value: unknown): string | null => (value == null ? null : typeof value === "string" ? clean(value) : (() => { throw new Error("Expected string"); })());
const nullableUtc = (value: unknown): string | null => (value == null ? null : utc(value));
const nat = (value: unknown): number => { if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) throw new Error("Invalid count"); return value; };
const bool = (value: unknown): boolean => { if (typeof value !== "boolean") throw new Error("Expected boolean"); return value; };
const array = (value: unknown, max: number): unknown[] => { if (!Array.isArray(value) || value.length > max) throw new Error("Expected bounded array"); return value; };
const enumOf = <T extends string>(value: unknown, allowed: readonly T[]): T => { if (typeof value !== "string" || !(allowed as readonly string[]).includes(value)) throw new Error("Unexpected enumeration value"); return value as T; };
const decimal = (value: unknown): string | null => { if (value == null) return null; if (typeof value !== "string" || !DECIMAL.test(value)) throw new Error("Invalid decimal"); return value; };
const scaled = (amount: string, factor: bigint): string => {
  const negative = amount.startsWith("-");
  const [whole, fractional = ""] = (negative ? amount.slice(1) : amount).split(".");
  const product = BigInt(whole + fractional) * factor;
  const digits = product.toString().padStart(fractional.length + 1, "0");
  const integer = fractional.length ? digits.slice(0, -fractional.length) : digits;
  const fraction = fractional.length ? digits.slice(-fractional.length).replace(/0+$/, "") : "";
  return `${negative && product !== BigInt(0) ? "-" : ""}${integer}${fraction ? `.${fraction}` : ""}`;
};
const day = (value: unknown): string => { const result = text(value); if (!/^\d{4}-\d\d-\d\d$/.test(result) || Number.isNaN(Date.parse(result))) throw new Error("Invalid date"); return result; };
const nullableDay = (value: unknown): string | null => (value == null ? null : day(value));

export interface Evidence { document_id: string; source_id: string; source_item_id: string; document_revision: number; document_hash: string; span_start: number; span_end: number; span_digest: string; passage: string }
export interface FactRevision {
  revision_id: string; fact_id: string; revision_no: number; issuer_id: string; concept: string; concept_label: string; taxonomy_version: string; period_start: string; period_end: string;
  period_type: (typeof PERIODS)[number]; consolidation: (typeof SCOPES)[number]; sector_class: string; currency: string | null; scale: string | null; value_state: (typeof VALUE_STATES)[number];
  value_reported: string | null; value_base: string | null; raw_label: string | null; audit_status: (typeof AUDIT)[number]; derivation: "REPORTED" | "DERIVED"; derivation_inputs: string[][];
  first_known_at: string; filing_published_at: string | null; pit_eligible: boolean; supersedes_revision_id: string | null; latest_known: boolean; withdrawn_at: string | null; evidence: Evidence;
}
export interface FactsEnvelope { schema_version: typeof KNOWLEDGE_API; rights_mode: "SYNTHETIC_ONLY"; as_known_at: string; generated_at: string; taxonomy_version: string; total: number; withheld: number; next_cursor: string | null; facts: FactRevision[] }
export interface HistoryEnvelope { schema_version: typeof KNOWLEDGE_API; rights_mode: "SYNTHETIC_ONLY"; fact_id: string; as_known_at: string; generated_at: string; withheld: number; revisions: FactRevision[] }
export interface EntityLink { mention: string; status: (typeof LINK_STATUS)[number]; issuer_id: string | null; instrument_ids: string[]; listing_ids: string[]; basis: string; valid_at: string; candidates: string[]; role: string }
export interface Claim {
  claim_id: string; event_id: string | null; subject: string; relation: string; object: string | null; unit: string | null; time_window: string | null; verification_state: (typeof VERIFICATION)[number];
  status: (typeof STATUSES)[number]; supersedes_claim_id: string | null; contradicted_by: string[]; corroborated_by: string[]; first_known_at: string; extraction_method: string; evidence: Evidence;
}
export interface EventRow {
  event_id: string; event_type: string; taxonomy_version: string; status: (typeof STATUSES)[number]; issuer_ids: string[]; occurred_date: string | null; effective_date: string | null; published_at: string | null;
  disseminated_at: string | null; retrieved_at: string; first_seen_at: string; available_at: string; time_state: "CLEAR" | "AMBIGUOUS"; time_flags: string[]; pit_eligible: boolean; document_id: string;
  source_id: string; source_authority: number; revision_no: number; supersedes_event_id: string | null; cluster: { cluster_id: string; size: number; primary_event_id: string; contested: boolean };
  entities: EntityLink[]; claims: Claim[];
}
export interface EventsEnvelope { schema_version: typeof KNOWLEDGE_API; rights_mode: "SYNTHETIC_ONLY"; as_of: string; generated_at: string; taxonomy_version: string; total: number; withheld: number; cluster_total: number; issuer_event_counts: Record<string, number>; next_cursor: string | null; events: EventRow[] }

function evidence(value: unknown): Evidence {
  const row = object(value);
  onlyFields(row, ["document_id", "source_id", "source_item_id", "document_revision", "document_hash", "span_start", "span_end", "span_digest", "passage"]);
  const result: Evidence = { document_id: text(row.document_id), source_id: text(row.source_id), source_item_id: text(row.source_item_id), document_revision: nat(row.document_revision), document_hash: text(row.document_hash),
    span_start: nat(row.span_start), span_end: nat(row.span_end), span_digest: text(row.span_digest), passage: text(row.passage) };
  if (result.span_end <= result.span_start || result.passage.length > 700 || !/^[0-9a-f]{64}$/.test(result.span_digest)) throw new Error("Evidence outside its bounds");
  return result;
}

const FACT_FIELDS = ["revision_id", "fact_id", "revision_no", "issuer_id", "concept", "concept_label", "taxonomy_version", "period_start", "period_end", "period_type", "consolidation", "sector_class", "currency", "scale",
  "value_state", "value_reported", "value_base", "raw_label", "audit_status", "derivation", "derivation_inputs", "first_known_at", "filing_published_at", "pit_eligible", "supersedes_revision_id", "latest_known", "withdrawn_at", "evidence"];

function revision(value: unknown): FactRevision {
  const row = object(value);
  onlyFields(row, FACT_FIELDS);
  if (!FACT_FIELDS.every(key => key in row)) throw new Error("A required field is missing");
  const view: FactRevision = {
    revision_id: text(row.revision_id), fact_id: text(row.fact_id), revision_no: nat(row.revision_no), issuer_id: text(row.issuer_id), concept: text(row.concept), concept_label: text(row.concept_label),
    taxonomy_version: text(row.taxonomy_version), period_start: day(row.period_start), period_end: day(row.period_end), period_type: enumOf(row.period_type, PERIODS), consolidation: enumOf(row.consolidation, SCOPES),
    sector_class: text(row.sector_class), currency: nullableText(row.currency), scale: row.scale == null ? null : enumOf(row.scale, SCALES), value_state: enumOf(row.value_state, VALUE_STATES), value_reported: decimal(row.value_reported),
    value_base: decimal(row.value_base), raw_label: nullableText(row.raw_label), audit_status: enumOf(row.audit_status, AUDIT), derivation: row.derivation === "DERIVED" ? "DERIVED" : row.derivation === "REPORTED" ? "REPORTED" : (() => { throw new Error("Invalid derivation"); })(),
    derivation_inputs: array(row.derivation_inputs, 8).map(pair => array(pair, 2).map(text)), first_known_at: utc(row.first_known_at), filing_published_at: nullableUtc(row.filing_published_at),
    pit_eligible: bool(row.pit_eligible), supersedes_revision_id: nullableText(row.supersedes_revision_id), latest_known: bool(row.latest_known),
    withdrawn_at: nullableUtc(row.withdrawn_at), evidence: evidence(row.evidence),
  };
  // Zero, missing and not-applicable are different states; a figure appears exactly when the state says one was reported or derived.
  const hasValue = view.value_state === "REPORTED" || view.value_state === "DERIVED";
  if (hasValue !== (view.value_reported !== null && view.value_base !== null) || (!hasValue && (view.value_reported !== null || view.value_base !== null))) throw new Error("Value contradicts its state");
  if ((view.currency === null) !== (view.scale === null) || (view.currency !== null && !/^[A-Z]{3}$/.test(view.currency))) throw new Error("Currency and scale contradict");
  if (hasValue && view.value_reported !== null && view.value_base !== null && scaled(view.value_reported, view.scale ? SCALE_FACTOR[view.scale as keyof typeof SCALE_FACTOR] : BigInt(1)) !== view.value_base) throw new Error("Base value contradicts its reported amount");
  if ((view.value_state === "DERIVED") !== (view.derivation === "DERIVED") || (view.derivation === "DERIVED") !== (view.derivation_inputs.length > 0)) throw new Error("Derivation contradicts its state");
  if (view.revision_no === 1 && view.supersedes_revision_id !== null || view.revision_no > 1 && view.supersedes_revision_id === null) throw new Error("Revision chain contradicts its number");
  if (view.period_end < view.period_start || (view.period_type === "POINT") !== (view.period_start === view.period_end)) throw new Error("Period boundaries contradict its type");
  if (view.filing_published_at && Date.parse(view.filing_published_at) > Date.parse(view.first_known_at) + 5 * 60_000) throw new Error("Published after it was first known");
  return view;
}

/** Reuse the same strict P11 row parser inside the P12 research envelope. */
export const parseFactRevision = revision;

export function parseFacts(value: unknown): FactsEnvelope {
  const body = object(value);
  onlyFields(body, ["schema_version", "rights_mode", "as_known_at", "generated_at", "taxonomy_version", "total", "withheld", "next_cursor", "facts"]);
  if (body.schema_version !== KNOWLEDGE_API || body.rights_mode !== "SYNTHETIC_ONLY") throw new Error("Unsupported contract");
  const facts = array(body.facts, 100).map(revision);
  const asKnown = utc(body.as_known_at);
  if (facts.some(f => Date.parse(f.first_known_at) > Date.parse(asKnown))) throw new Error("A revision known only after the requested time");
  if (new Set(facts.map(f => f.fact_id)).size !== facts.length) throw new Error("Two revisions of one fact in a point-in-time answer");
  const total = nat(body.total);
  if (facts.length > total) throw new Error("More facts than the stated total");
  return { schema_version: KNOWLEDGE_API, rights_mode: "SYNTHETIC_ONLY", as_known_at: asKnown, generated_at: utc(body.generated_at), taxonomy_version: text(body.taxonomy_version), total, withheld: nat(body.withheld),
    next_cursor: body.next_cursor == null ? null : text(body.next_cursor), facts };
}

export function parseHistory(value: unknown): HistoryEnvelope {
  const body = object(value);
  onlyFields(body, ["schema_version", "rights_mode", "fact_id", "as_known_at", "generated_at", "withheld", "revisions"]);
  if (body.schema_version !== KNOWLEDGE_API || body.rights_mode !== "SYNTHETIC_ONLY") throw new Error("Unsupported contract");
  const revisions = array(body.revisions, 100).map(revision);
  const factId = text(body.fact_id);
  const asKnown = utc(body.as_known_at);
  if (revisions.some(r => r.fact_id !== factId) || revisions.some((r, i) => i > 0 && r.revision_no <= revisions[i - 1].revision_no)) throw new Error("Revision history out of order");
  if (revisions.some(r => Date.parse(r.first_known_at) > Date.parse(asKnown) || (r.withdrawn_at !== null && Date.parse(r.withdrawn_at) > Date.parse(asKnown)))) throw new Error("History contains future knowledge");
  return { schema_version: KNOWLEDGE_API, rights_mode: "SYNTHETIC_ONLY", fact_id: factId, as_known_at: asKnown, generated_at: utc(body.generated_at), withheld: nat(body.withheld), revisions };
}

function link(value: unknown): EntityLink {
  const row = object(value);
  onlyFields(row, ["mention", "status", "issuer_id", "instrument_ids", "listing_ids", "basis", "valid_at", "candidates", "role"]);
  const result: EntityLink = { mention: text(row.mention), status: enumOf(row.status, LINK_STATUS), issuer_id: nullableText(row.issuer_id), instrument_ids: array(row.instrument_ids, 20).map(text),
    listing_ids: array(row.listing_ids, 20).map(text), basis: text(row.basis), valid_at: utc(row.valid_at), candidates: array(row.candidates, 20).map(text), role: text(row.role) };
  if ((result.status === "RESOLVED") !== (result.issuer_id !== null)) throw new Error("Link status contradicts identity");
  if (result.status !== "RESOLVED" && (result.instrument_ids.length || result.listing_ids.length)) throw new Error("An unresolved link names instruments");
  return result;
}

function claim(value: unknown, authority: number): Claim {
  const row = object(value);
  onlyFields(row, ["claim_id", "event_id", "subject", "relation", "object", "unit", "time_window", "verification_state", "status", "supersedes_claim_id", "contradicted_by", "corroborated_by", "first_known_at", "extraction_method", "evidence"]);
  const result: Claim = { claim_id: text(row.claim_id), event_id: nullableText(row.event_id), subject: text(row.subject), relation: text(row.relation), object: nullableText(row.object), unit: nullableText(row.unit),
    time_window: nullableText(row.time_window), verification_state: enumOf(row.verification_state, VERIFICATION), status: enumOf(row.status, STATUSES), supersedes_claim_id: nullableText(row.supersedes_claim_id),
    contradicted_by: array(row.contradicted_by, 50).map(text), corroborated_by: array(row.corroborated_by, 50).map(text), first_known_at: utc(row.first_known_at), extraction_method: text(row.extraction_method), evidence: evidence(row.evidence) };
  // A news report can never be a filing fact; and a claim that is contradicted cannot be shown as uncontested unless it is a confirmed filing fact.
  if (authority < 3 && result.verification_state === "CONFIRMED_FILING_FACT") throw new Error("An unofficial source cannot confirm a filing fact");
  if (result.contradicted_by.length > 0 && result.verification_state !== "CONTESTED" && result.verification_state !== "CONFIRMED_FILING_FACT" && result.verification_state !== "WITHDRAWN") throw new Error("A contradicted claim is shown as settled");
  if (/^(EARNINGS_SURPRISE|MATERIALITY)/.test(result.relation)) throw new Error("Unsupported claim kind");
  return result;
}

const EVENT_FIELDS = ["event_id", "event_type", "taxonomy_version", "status", "issuer_ids", "occurred_date", "effective_date", "published_at", "disseminated_at", "retrieved_at", "first_seen_at", "available_at",
  "time_state", "time_flags", "pit_eligible", "document_id", "source_id", "source_authority", "revision_no", "supersedes_event_id", "cluster", "entities", "claims"];

function event(value: unknown): EventRow {
  const row = object(value);
  onlyFields(row, EVENT_FIELDS);
  const cluster = object(row.cluster);
  onlyFields(cluster, ["cluster_id", "size", "primary_event_id", "contested"]);
  const authority = nat(row.source_authority);
  const view: EventRow = {
    event_id: text(row.event_id), event_type: text(row.event_type), taxonomy_version: text(row.taxonomy_version), status: enumOf(row.status, STATUSES), issuer_ids: array(row.issuer_ids, 20).map(text),
    occurred_date: nullableDay(row.occurred_date), effective_date: nullableDay(row.effective_date), published_at: nullableUtc(row.published_at), disseminated_at: nullableUtc(row.disseminated_at),
    retrieved_at: utc(row.retrieved_at), first_seen_at: utc(row.first_seen_at), available_at: utc(row.available_at), time_state: row.time_state === "CLEAR" ? "CLEAR" : row.time_state === "AMBIGUOUS" ? "AMBIGUOUS" : (() => { throw new Error("Invalid time state"); })(),
    time_flags: array(row.time_flags, 20).map(text), pit_eligible: bool(row.pit_eligible), document_id: text(row.document_id), source_id: text(row.source_id), source_authority: authority, revision_no: nat(row.revision_no),
    supersedes_event_id: nullableText(row.supersedes_event_id), cluster: { cluster_id: text(cluster.cluster_id), size: nat(cluster.size), primary_event_id: text(cluster.primary_event_id), contested: bool(cluster.contested) },
    entities: array(row.entities, 40).map(link), claims: array(row.claims, 100).map(item => claim(item, authority)),
  };
  if (view.cluster.size < 1) throw new Error("An empty cluster");
  if (view.time_state === "AMBIGUOUS" && view.pit_eligible) throw new Error("An ambiguous clock cannot be point-in-time eligible");
  if (view.published_at && Date.parse(view.published_at) > Date.parse(view.available_at) + 5 * 60_000) throw new Error("Published after it was available");
  if (Date.parse(view.available_at) < Date.parse(view.first_seen_at) || Date.parse(view.first_seen_at) > Date.parse(view.retrieved_at)) throw new Error("Inconsistent clocks");
  if (!view.cluster.contested && view.claims.some(c => c.contradicted_by.length > 0)) throw new Error("A contradicted claim in an uncontested cluster");
  if (view.entities.filter(e => e.status === "RESOLVED").map(e => e.issuer_id).some(id => id !== null && !view.issuer_ids.includes(id))) throw new Error("A resolved entity missing from the event's issuers");
  return view;
}

/** Reuse the same strict P11 event parser inside the P12 research envelope. */
export const parseEventRow = event;

export function parseEvents(value: unknown): EventsEnvelope {
  const body = object(value);
  onlyFields(body, ["schema_version", "rights_mode", "as_of", "generated_at", "taxonomy_version", "total", "withheld", "cluster_total", "issuer_event_counts", "next_cursor", "events"]);
  if (body.schema_version !== KNOWLEDGE_API || body.rights_mode !== "SYNTHETIC_ONLY") throw new Error("Unsupported contract");
  const events = array(body.events, 100).map(event);
  const asOf = utc(body.as_of);
  if (events.some(e => Date.parse(e.available_at) > Date.parse(asOf))) throw new Error("An event not yet available at the requested time");
  if (new Set(events.map(e => e.event_id)).size !== events.length) throw new Error("Duplicate event");
  const total = nat(body.total);
  if (events.length > total) throw new Error("More events than the stated total");
  const clusters = nat(body.cluster_total);
  if (clusters > total || (total > 0 && clusters < 1)) throw new Error("Cluster count contradicts the event count");
  const counts = Object.fromEntries(Object.entries(object(body.issuer_event_counts)).map(([key, value]) => [clean(key), nat(value)]));
  return { schema_version: KNOWLEDGE_API, rights_mode: "SYNTHETIC_ONLY", as_of: asOf, generated_at: utc(body.generated_at), taxonomy_version: text(body.taxonomy_version), total, withheld: nat(body.withheld),
    cluster_total: clusters, issuer_event_counts: counts, next_cursor: body.next_cursor == null ? null : text(body.next_cursor), events };
}

// ---- display helpers (strings only: money is never converted through a float) ------------------------------------------------------------------------------
export function groupDigits(decimalText: string): string {
  const negative = decimalText.startsWith("-");
  const [whole, fraction] = (negative ? decimalText.slice(1) : decimalText).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative ? "−" : ""}${grouped}${fraction ? `.${fraction}` : ""}`;
}

export const VERIFICATION_LABEL: Record<string, string> = {
  CONFIRMED_FILING_FACT: "Confirmed by the filing", UNVERIFIED_REPORT: "Unverified report", INFERENCE: "Inference (not stated by the source)", CONTESTED: "Contested: sources disagree", WITHDRAWN: "Withdrawn",
};
export const LINK_LABEL: Record<string, string> = { RESOLVED: "Matched to a company", AMBIGUOUS: "Ambiguous: more than one company fits", UNLINKED: "Not matched to any company", CONFLICTED: "Conflicting identifiers" };
export const VALUE_LABEL: Record<string, string> = { REPORTED: "Reported", NOT_REPORTED: "Not reported by this document", NOT_APPLICABLE: "Not applicable", DERIVED: "Derived from reported figures" };
export const EVENT_LABEL = (type: string): string => type.replaceAll("_", " ").toLowerCase();
