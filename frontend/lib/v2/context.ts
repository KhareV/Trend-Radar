/** P10 source-readiness and document-metadata contracts. Values are untrusted until parsed here; any contradiction is rejected. */
import { object, onlyFields, text as rawText, utc } from "./validation";

export const CONTEXT_API = "P10_V1";
export const MODES = ["DISABLED", "UNCONFIGURED", "RIGHTS_BLOCKED", "SYNTHETIC_ONLY"] as const;
export type Mode = (typeof MODES)[number];
export const SOURCE_TYPES = ["CORPORATE_FILING", "FINANCIAL_STATEMENT", "OWNERSHIP_GOVERNANCE", "OFFICIAL_MACRO", "LICENSED_NEWS"] as const;
export type SourceType = (typeof SOURCE_TYPES)[number];
const STATES = ["RETAINED", "METADATA_ONLY", "SUPERSEDED", "DUPLICATE", "EXPIRED"] as const;
const TEXT_STATES = ["HELD", "NOT_RETAINED_RIGHTS", "PURGED_EXPIRED", "PURGED_REVOKED"] as const;
const RESOLUTIONS = ["RESOLVED", "PROVISIONAL", "UNRESOLVED", "AMBIGUOUS"] as const;
const CREDENTIALS = ["NOT_REQUIRED", "CONFIGURED", "MISSING"] as const;
const STORE_STATES = ["ACTIVE", "NOT_INITIALISED", "DISABLED"] as const;

export interface RightsRow { operation: string; asset_field: string; allowed: boolean; reason: string; rights_id: string | null; agreement_ref: string | null }
export interface Attempt { status: string; mode: string; started_at: string; finished_at: string | null; error_class: string | null; pages: number; processed: number; ingested: number; unchanged: number; duplicates: number; superseded: number; quarantined: number; skipped_rights: number }
export interface Coverage { documents: Record<string, number>; withheld_tombstones: number; quarantined: number; quarantine_reasons: Record<string, number>; unresolved_issuer: number; earliest_published_at: string | null; latest_published_at: string | null; last_seen_at: string | null; last_complete_at: string | null; checkpoint_pending: boolean }
export interface SourceView {
  source_id: string; display_name: string; operator: string; synthetic: boolean; source_types: SourceType[]; mode: Mode; mode_reason: string;
  credential_state: (typeof CREDENTIALS)[number]; access_route: string; reference_url: string | null; auth_mode: string; historical_depth: string; rate_limit: string;
  rate_limit_status: string; cost_category: string; attribution: string; owner_gate: string; default_retention_days: number | null; notes: string;
  rights: RightsRow[]; last_attempt: Attempt | null; coverage_withheld: boolean; coverage: Coverage;
}
export interface SourcesEnvelope { schema_version: typeof CONTEXT_API; rights_mode: "SYNTHETIC_ONLY"; store_state: (typeof STORE_STATES)[number]; generated_at: string; statement: string; sources: SourceView[] }
export interface IssuerLink { ref_kind: string; ref_value: string; resolution: (typeof RESOLUTIONS)[number]; issuer_id: string | null; instrument_id: string | null; listing_id: string | null; note: string | null }
export interface DocumentView {
  document_id: string; source_id: string; source_item_id: string; revision_no: number; source_type: SourceType; state: (typeof STATES)[number]; text_state: (typeof TEXT_STATES)[number];
  title: string | null; source_url: string | null; language: string | null; mime: string | null; content_hash: string | null; size_bytes: number | null; event_date: string | null;
  published_at: string | null; retrieved_at: string; first_seen_at: string; available_at: string; retention_until: string | null; revision_of: string | null; duplicate_of: string | null;
  excerpt: string | null; context: Record<string, unknown>; issuer_links: IssuerLink[]; flags: string[]; rights_mode: "SYNTHETIC_ONLY"; rights_id: string; display_allowed: { metadata: boolean; excerpt: boolean };
}
export interface DocumentsEnvelope { schema_version: typeof CONTEXT_API; rights_mode: "SYNTHETIC_ONLY"; as_of: string; generated_at: string; total: number; withheld: number; withheld_on_page: number; next_cursor: string | null; documents: DocumentView[] }

const enumOf = <T extends string>(value: unknown, allowed: readonly T[]): T => {
  if (typeof value !== "string" || !(allowed as readonly string[]).includes(value)) throw new Error("Unexpected enumeration value");
  return value as T;
};
/** Directional and invisible format characters can disguise text (right-to-left override in a URL or title); they are removed from everything displayed. */
const clean = (value: string): string => value.replace(/\p{Cf}/gu, "");
const text = (value: unknown): string => clean(rawText(value));       // every displayed string passes through here
const cleanText = text;
const nullableText = (value: unknown): string | null => (value == null ? null : typeof value === "string" ? clean(value) : (() => { throw new Error("Expected string"); })());
const nullableUtc = (value: unknown): string | null => (value == null ? null : utc(value));
const nat = (value: unknown): number => { if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) throw new Error("Invalid count"); return value; };
const bool = (value: unknown): boolean => { if (typeof value !== "boolean") throw new Error("Expected boolean"); return value; };
const counts = (value: unknown): Record<string, number> => Object.fromEntries(Object.entries(object(value)).map(([key, n]) => [key, nat(n)]));
const array = (value: unknown, max: number): unknown[] => { if (!Array.isArray(value) || value.length > max) throw new Error("Expected bounded array"); return value; };

function rights(value: unknown): RightsRow {
  const row = object(value);
  onlyFields(row, ["operation", "asset_field", "allowed", "reason", "rights_id", "agreement_ref"]);
  return { operation: text(row.operation), asset_field: text(row.asset_field), allowed: bool(row.allowed), reason: text(row.reason), rights_id: nullableText(row.rights_id), agreement_ref: nullableText(row.agreement_ref) };
}
function attempt(value: unknown): Attempt | null {
  if (value == null) return null;
  const row = object(value);
  onlyFields(row, ["status", "mode", "started_at", "finished_at", "error_class", "pages", "processed", "ingested", "unchanged", "duplicates", "superseded", "quarantined", "skipped_rights"]);
  return { status: text(row.status), mode: text(row.mode), started_at: utc(row.started_at), finished_at: nullableUtc(row.finished_at), error_class: nullableText(row.error_class),
    pages: nat(row.pages), processed: nat(row.processed), ingested: nat(row.ingested), unchanged: nat(row.unchanged), duplicates: nat(row.duplicates), superseded: nat(row.superseded),
    quarantined: nat(row.quarantined), skipped_rights: nat(row.skipped_rights) };
}
function coverage(value: unknown): Coverage {
  const row = object(value);
  onlyFields(row, ["documents", "withheld_tombstones", "quarantined", "quarantine_reasons", "unresolved_issuer", "earliest_published_at", "latest_published_at", "last_seen_at", "last_complete_at", "checkpoint_pending"]);
  return { documents: counts(row.documents), withheld_tombstones: nat(row.withheld_tombstones), quarantined: nat(row.quarantined), quarantine_reasons: counts(row.quarantine_reasons), unresolved_issuer: nat(row.unresolved_issuer),
    earliest_published_at: nullableUtc(row.earliest_published_at), latest_published_at: nullableUtc(row.latest_published_at), last_seen_at: nullableUtc(row.last_seen_at),
    last_complete_at: nullableUtc(row.last_complete_at), checkpoint_pending: bool(row.checkpoint_pending) };
}
const SOURCE_FIELDS = ["source_id", "display_name", "operator", "synthetic", "source_types", "mode", "mode_reason", "credential_state", "access_route", "reference_url", "auth_mode", "historical_depth", "rate_limit",
  "rate_limit_status", "cost_category", "attribution", "owner_gate", "default_retention_days", "notes", "rights", "last_attempt", "coverage_withheld", "coverage"];

function source(value: unknown): SourceView {
  const row = object(value);
  onlyFields(row, SOURCE_FIELDS);
  const view: SourceView = {
    source_id: text(row.source_id), display_name: text(row.display_name), operator: text(row.operator), synthetic: bool(row.synthetic),
    source_types: array(row.source_types, 5).map(item => enumOf(item, SOURCE_TYPES)), mode: enumOf(row.mode, MODES), mode_reason: text(row.mode_reason),
    credential_state: enumOf(row.credential_state, CREDENTIALS), access_route: text(row.access_route), reference_url: nullableText(row.reference_url), auth_mode: text(row.auth_mode),
    historical_depth: text(row.historical_depth), rate_limit: text(row.rate_limit), rate_limit_status: text(row.rate_limit_status), cost_category: text(row.cost_category),
    attribution: text(row.attribution), owner_gate: text(row.owner_gate), default_retention_days: row.default_retention_days == null ? null : nat(row.default_retention_days),
    notes: typeof row.notes === "string" ? row.notes : "", rights: array(row.rights, 40).map(rights), last_attempt: attempt(row.last_attempt), coverage_withheld: bool(row.coverage_withheld), coverage: coverage(row.coverage),
  };
  const ingest = view.rights.find(r => r.operation === "ingest" && r.asset_field === "document_metadata");
  // A real candidate can never be shown as running, and no source runs without an explicit ingest grant: a contradiction is a refusal, not a rendering.
  if (view.mode === "SYNTHETIC_ONLY" && (!view.synthetic || !ingest?.allowed)) throw new Error("Contradictory source mode");
  if (view.mode === "RIGHTS_BLOCKED" && ingest?.allowed) throw new Error("Contradictory source mode");
  if (view.mode === "SYNTHETIC_ONLY" && view.credential_state === "MISSING") throw new Error("A source without its required credential cannot be running");
  if (!view.synthetic && view.rights.some(r => r.allowed)) throw new Error("A real candidate cannot hold a granted right in this phase");
  if (!view.synthetic && (view.last_attempt?.status === "SUCCEEDED" || Object.keys(view.coverage.documents).length)) throw new Error("A real candidate cannot report ingested documents");
  if (/^https?:\/\/[^/]*@/.test(view.reference_url ?? "") || (view.reference_url != null && !/^https:\/\//.test(view.reference_url))) throw new Error("Unsafe reference URL");
  return view;
}

export function parseSources(value: unknown): SourcesEnvelope {
  const body = object(value);
  onlyFields(body, ["schema_version", "rights_mode", "store_state", "generated_at", "statement", "sources"]);
  if (body.schema_version !== CONTEXT_API || body.rights_mode !== "SYNTHETIC_ONLY") throw new Error("Unsupported context contract");
  const sources = array(body.sources, 64).map(source);
  if (new Set(sources.map(s => s.source_id)).size !== sources.length) throw new Error("Duplicate source");
  return { schema_version: CONTEXT_API, rights_mode: "SYNTHETIC_ONLY", store_state: enumOf(body.store_state, STORE_STATES), generated_at: utc(body.generated_at), statement: text(body.statement), sources };
}

const DOCUMENT_FIELDS = ["document_id", "source_id", "source_item_id", "revision_no", "source_type", "state", "text_state", "title", "source_url", "language", "mime", "content_hash", "size_bytes", "event_date", "published_at",
  "retrieved_at", "first_seen_at", "available_at", "retention_until", "revision_of", "duplicate_of", "excerpt", "context", "issuer_links", "flags", "rights_mode", "rights_id", "display_allowed"];

function link(value: unknown): IssuerLink {
  const row = object(value);
  onlyFields(row, ["ref_kind", "ref_value", "resolution", "issuer_id", "instrument_id", "listing_id", "note"]);
  const result: IssuerLink = { ref_kind: text(row.ref_kind), ref_value: cleanText(row.ref_value), resolution: enumOf(row.resolution, RESOLUTIONS), issuer_id: nullableText(row.issuer_id),
    instrument_id: nullableText(row.instrument_id), listing_id: nullableText(row.listing_id), note: nullableText(row.note) };
  const identified = result.issuer_id != null;
  if ((result.resolution === "RESOLVED" || result.resolution === "PROVISIONAL") !== identified) throw new Error("Link resolution contradicts identity");
  if (result.ref_kind === "COMPANY_NAME" && result.resolution === "RESOLVED") throw new Error("A name alone never resolves");
  return result;
}
function document(value: unknown): DocumentView {
  const row = object(value);
  onlyFields(row, DOCUMENT_FIELDS);
  const display = object(row.display_allowed);
  onlyFields(display, ["metadata", "excerpt"]);
  const view: DocumentView = {
    document_id: text(row.document_id), source_id: text(row.source_id), source_item_id: text(row.source_item_id), revision_no: nat(row.revision_no), source_type: enumOf(row.source_type, SOURCE_TYPES),
    state: enumOf(row.state, STATES), text_state: enumOf(row.text_state, TEXT_STATES), title: nullableText(row.title), source_url: nullableText(row.source_url), language: nullableText(row.language),
    mime: nullableText(row.mime), content_hash: nullableText(row.content_hash), size_bytes: row.size_bytes == null ? null : nat(row.size_bytes), event_date: nullableText(row.event_date),
    published_at: nullableUtc(row.published_at), retrieved_at: utc(row.retrieved_at), first_seen_at: utc(row.first_seen_at), available_at: utc(row.available_at), retention_until: nullableUtc(row.retention_until),
    revision_of: nullableText(row.revision_of), duplicate_of: nullableText(row.duplicate_of), excerpt: nullableText(row.excerpt), context: object(row.context),
    issuer_links: array(row.issuer_links, 40).map(link), flags: array(row.flags, 40).map(cleanText), rights_mode: row.rights_mode === "SYNTHETIC_ONLY" ? "SYNTHETIC_ONLY" : (() => { throw new Error("Rights denied"); })(),
    rights_id: text(row.rights_id), display_allowed: { metadata: bool(display.metadata), excerpt: bool(display.excerpt) },
  };
  // The server withholds what the viewer may not see; a response that still carries it is not trusted.
  if (view.excerpt != null && (!view.display_allowed.excerpt || view.text_state !== "HELD" || view.excerpt.length > 400)) throw new Error("Excerpt outside its rights");
  if (!view.display_allowed.metadata) throw new Error("Document metadata outside display rights");
  if ((view.state === "RETAINED" && view.text_state !== "HELD") || (view.state === "METADATA_ONLY" && view.text_state === "HELD")) throw new Error("Document state contradicts its text state");
  if (view.state === "DUPLICATE" && !view.duplicate_of) throw new Error("A duplicate names its canonical document");
  if (view.published_at != null && Date.parse(view.published_at) > Date.parse(view.available_at) + 5 * 60_000) throw new Error("Publication after availability");
  if (Date.parse(view.available_at) < Date.parse(view.first_seen_at) || Date.parse(view.first_seen_at) > Date.parse(view.retrieved_at)) throw new Error("Inconsistent clocks");
  return view;
}

export function parseDocuments(value: unknown): DocumentsEnvelope {
  const body = object(value);
  onlyFields(body, ["schema_version", "rights_mode", "as_of", "generated_at", "total", "withheld", "withheld_on_page", "next_cursor", "documents"]);
  if (body.schema_version !== CONTEXT_API || body.rights_mode !== "SYNTHETIC_ONLY") throw new Error("Unsupported context contract");
  const documents = array(body.documents, 100).map(document);
  if (new Set(documents.map(d => d.document_id)).size !== documents.length) throw new Error("Duplicate document");
  const asOf = utc(body.as_of);
  if (documents.some(d => Date.parse(d.available_at) > Date.parse(asOf))) throw new Error("Document not yet available at the requested time");
  const total = nat(body.total);
  if (documents.length > total) throw new Error("More documents than the stated total");
  return { schema_version: CONTEXT_API, rights_mode: "SYNTHETIC_ONLY", as_of: asOf, generated_at: utc(body.generated_at), total, withheld: nat(body.withheld), withheld_on_page: nat(body.withheld_on_page),
    next_cursor: body.next_cursor == null ? null : text(body.next_cursor), documents };
}

/** Plain-language labels. Unknown codes are shown as the code itself, never guessed at. */
export const MODE_LABEL: Record<Mode, string> = { DISABLED: "Disabled", UNCONFIGURED: "Not configured", RIGHTS_BLOCKED: "Blocked: no rights recorded", SYNTHETIC_ONLY: "Synthetic fixture only" };
export const STATE_LABEL: Record<string, string> = { REVOKED: "Withdrawn (rights revoked)", RETAINED: "Text held", METADATA_ONLY: "Metadata only", SUPERSEDED: "Superseded by a correction", DUPLICATE: "Duplicate content", EXPIRED: "Text expired" };
export const FLAG_LABEL: Record<string, string> = {
  MARKUP_ACTIVE_CONTENT: "Active markup was present and ignored", MARKUP_STRIPPED: "Markup was removed from the excerpt", EMBEDDED_INSTRUCTIONS_DETECTED: "Contains instruction-like text (treated as data)",
  PUBLISHED_AT_UNKNOWN: "Publication time not stated by the source", ISSUER_UNRESOLVED: "No company identity could be confirmed", MULTI_ISSUER: "Names more than one company",
  STATEMENT_CONTEXT_INCOMPLETE: "Scope, currency or unit not stated", REVISION_TARGET_UNKNOWN: "Names a correction target that was never held", SUPERSEDED_AFTER_AS_OF: "A later correction exists (after the selected time)",
  URL_ABSENT: "No source link", LANGUAGE_UNRECOGNISED: "Language tag not recognised", PURGE_PENDING: "Stored text is due for removal and is no longer shown",
  PDF_EXTERNAL_LINK: "The PDF contains external links (not followed)", PDF_COMPRESSED_OBJECTS: "The PDF has compressed parts that could not be inspected", CSV_FORMULA_PREFIX: "Contains cells that look like spreadsheet formulas",
  METADATA_RETENTION_ENDED: "Metadata retention ended", RIGHTS_WITHDRAWN: "Rights were withdrawn",
  COMPETING_CORRECTION: "Another correction of the same document exists; the most recently seen one is current", REVISION_LINKED_LATE: "The original arrived after this correction and was linked later",
  REVISION_TARGET_SELF: "Names itself as the document it corrects (ignored)", REVISION_TARGET_WITHDRAWN: "Names a correction target whose rights were withdrawn (not linked)",
  ISSUER_PARTIALLY_RESOLVED: "Some named companies could not be matched", LINKS_UPDATED_AFTER_AS_OF: "Company matches were improved after the selected time (earlier matches shown)",
};
export const flagLabel = (flag: string): string => FLAG_LABEL[flag] ?? flag;
