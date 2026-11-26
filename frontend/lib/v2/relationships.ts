/** Private P13 context contract. No context is persisted or read from snapshots. */
import { count, object, onlyFields, text, utc } from "./validation";
import type { Evidence } from "./knowledge";

export const RELATIONSHIP_TYPES = ["SUPPLIER", "CUSTOMER", "COMPETITOR", "SECTOR_CLASSIFICATION", "COMMODITY_INPUT", "COMMODITY_OUTPUT", "GEOGRAPHIC_SALES", "FX_SENSITIVITY", "INTEREST_RATE", "REGULATORY_ADJACENCY"] as const;
export interface RelationshipNode { entity_id: string; kind: "MACRO" | "SECTOR" | "ISSUER"; label: string }
export interface RelationshipEdge {
  edge_id: string; revision_id: string; revision_no: number; from_entity: string; to_entity: string; type: typeof RELATIONSHIP_TYPES[number];
  relationship_class: "SECTOR_HYPOTHESIS" | "VERIFIED_ISSUER"; verification_state: "INFERENCE" | "CONFIRMED_FILING_FACT" | "CONTESTED";
  source_claim_ids: string[]; effective_from: string; effective_to: string | null; available_at: string; mechanism: string;
  countervailing_channels: string[]; magnitude_status: "UNESTIMATED"; evidence: Evidence[]; source_links: string[]; conflicts_with: string[]; conflict_withheld: boolean;
}
export interface MacroObservation {
  observation_id: string; series_id: string; period: string; available_at: string; published_at: string; observed_at: string; release_vintage: string;
  value: string; unit: string; index_base: string | null; geography: string; clock_basis: "PUBLICATION" | "MARKET_CLOSE";
  benchmark_session: string | null; benchmark_state: "ALIGNED" | "HOLIDAY_MISMATCH" | "NOT_APPLICABLE";
  source_id: string; rights_id: string; quality: "REPORTED" | "REVISED"; evidence: Evidence;
}
export interface PathStep { edge_id: string; direction: "FORWARD" | "REVERSE" }
export interface TransmissionPath { edge_ids: string[]; steps: PathStep[]; grade: "SCENARIO_HYPOTHESIS" | "SOURCE_CONFIRMED_RELATIONSHIP" | "COMPOSED_FROM_CONFIRMED_EDGES" | "SHARED_ENTITY_ONLY"; known_at: string; unknowns: string[]; effect_status: "UNESTIMATED"; materiality_status: "UNESTIMATED" }
export interface RelationshipEnvelope {
  schema_version: "P13_V1"; rights_mode: "SYNTHETIC_ONLY"; method_version: "P13_RULES_V1"; as_known_at: string; generated_at: string;
  root_entity_id: string; scan_run_id: string | null; manifest_sha256: string | null; nodes: RelationshipNode[]; edges: RelationshipEdge[];
  paths: TransmissionPath[]; macro_observations: MacroObservation[];
  coverage: { visible_edges: number; verified_issuer_edges: number; sector_hypotheses: number; withheld: number; expired: number; not_yet_effective: number; truncated: boolean };
  warnings: string[]; limitations: string[];
}
/** ``as_known_at`` omitted = CURRENT knowledge (needs no historical-research right); present = an as-known replay (needs one, policy L3). */
export interface RelationshipRequest { entity_id: string; as_known_at?: string; max_hops: number; max_nodes: number; scan_run_id?: string; manifest_sha256?: string }
function enumOf<T extends string>(value: unknown, options: readonly T[]): T { if (typeof value !== "string" || !options.includes(value as T)) throw new Error("Unknown relationship state"); return value as T; }
function list<T>(value: unknown, parse: (entry: unknown) => T, cap = 100): T[] { if (!Array.isArray(value) || value.length > cap) throw new Error("Relationship list exceeds its cap"); return value.map(parse); }
function flag(value: unknown): boolean { if (typeof value !== "boolean") throw new Error("Invalid relationship flag"); return value; }
function nullableText(value: unknown): string | null { return value === null ? null : text(value); }
function day(value: unknown): string { const result = text(value); if (!/^\d{4}-\d\d-\d\d$/.test(result) || !Number.isFinite(Date.parse(result)) || new Date(`${result}T00:00:00Z`).toISOString().slice(0, 10) !== result) throw new Error("Invalid relationship date"); return result; }
function sourceURL(value: unknown): string { const result = text(value), url = new URL(result); if (url.protocol !== "https:" || url.username || url.password || url.search || url.hash || result !== url.href) throw new Error("Unsafe relationship source link"); return result; }
function evidence(value: unknown): Evidence {
  const row = object(value); onlyFields(row, ["document_id", "source_id", "source_item_id", "document_revision", "document_hash", "span_start", "span_end", "span_digest", "passage"]);
  const result = { document_id: text(row.document_id), source_id: text(row.source_id), source_item_id: text(row.source_item_id), document_revision: count(row.document_revision), document_hash: text(row.document_hash), span_start: count(row.span_start), span_end: count(row.span_end), span_digest: text(row.span_digest), passage: text(row.passage) };
  if (!result.document_revision || result.span_end <= result.span_start || result.passage.length > 700 || !/^[a-f0-9]{64}$/.test(result.span_digest) || !/^[a-f0-9]{64}$/.test(result.document_hash)) throw new Error("Invalid relationship evidence");
  return result;
}
function node(value: unknown): RelationshipNode {
  const row = object(value); onlyFields(row, ["entity_id", "kind", "label"]);
  const result = { entity_id: text(row.entity_id), kind: enumOf(row.kind, ["MACRO", "SECTOR", "ISSUER"]), label: text(row.label) };
  if (!result.entity_id.startsWith(`${result.kind.toLowerCase()}:`)) throw new Error("Entity kind contradicts identity");
  return result;
}
function edge(value: unknown): RelationshipEdge {
  const row = object(value); onlyFields(row, ["edge_id", "revision_id", "revision_no", "from_entity", "to_entity", "type", "relationship_class", "verification_state", "source_claim_ids", "effective_from", "effective_to", "available_at", "mechanism", "countervailing_channels", "magnitude_status", "evidence", "source_links", "conflicts_with", "conflict_withheld"]);
  const result: RelationshipEdge = { edge_id: text(row.edge_id), revision_id: text(row.revision_id), revision_no: count(row.revision_no), from_entity: text(row.from_entity), to_entity: text(row.to_entity), type: enumOf(row.type, RELATIONSHIP_TYPES), relationship_class: enumOf(row.relationship_class, ["SECTOR_HYPOTHESIS", "VERIFIED_ISSUER"]), verification_state: enumOf(row.verification_state, ["INFERENCE", "CONFIRMED_FILING_FACT", "CONTESTED"]), source_claim_ids: list(row.source_claim_ids, text), effective_from: day(row.effective_from), effective_to: row.effective_to === null ? null : day(row.effective_to), available_at: utc(row.available_at), mechanism: text(row.mechanism), countervailing_channels: list(row.countervailing_channels, text), magnitude_status: enumOf(row.magnitude_status, ["UNESTIMATED"]), evidence: list(row.evidence, evidence), source_links: list(row.source_links, sourceURL), conflicts_with: list(row.conflicts_with, text), conflict_withheld: flag(row.conflict_withheld) };
  const issuer = result.relationship_class === "VERIFIED_ISSUER";
  if (!result.revision_no || result.effective_to !== null && result.effective_to <= result.effective_from || issuer && (!result.evidence.length || !result.source_claim_ids.length || result.verification_state === "INFERENCE" || ![result.from_entity, result.to_entity].some(id => id.startsWith("issuer:"))) || !issuer && (result.verification_state !== "INFERENCE" || [result.from_entity, result.to_entity].some(id => id.startsWith("issuer:")))) throw new Error("Relationship classification contradicts evidence");
  return result;
}
// P13_RULES_V1 wire contract mirrors macro_series.SERIES; unknown series fail closed.
const MACRO_CONTRACT: Record<string, readonly [string, string | null, string, string]> = {
  rbi_policy_rate: ["PERCENT", null, "IN", "PUBLICATION"], inflation: ["PERCENT_YOY", null, "IN", "PUBLICATION"],
  usd_inr: ["INR_PER_USD", null, "IN", "MARKET_CLOSE"], crude: ["USD_PER_BARREL", null, "GLOBAL", "MARKET_CLOSE"],
  commodity_index: ["INDEX_POINTS", "2020=100", "GLOBAL", "MARKET_CLOSE"], yield_10y: ["PERCENT", null, "IN", "MARKET_CLOSE"],
  global_market: ["INDEX_POINTS", "2020=100", "GLOBAL", "MARKET_CLOSE"], policy_event: ["EVENT_MARKER", null, "IN", "PUBLICATION"],
};
function observation(value: unknown): MacroObservation {
  const row = object(value); onlyFields(row, ["observation_id", "series_id", "period", "available_at", "published_at", "observed_at", "release_vintage", "value", "unit", "index_base", "geography", "clock_basis", "benchmark_session", "benchmark_state", "source_id", "rights_id", "quality", "evidence"]);
  const result: MacroObservation = { observation_id: text(row.observation_id), series_id: text(row.series_id), period: day(row.period), available_at: utc(row.available_at), published_at: utc(row.published_at), observed_at: utc(row.observed_at), release_vintage: text(row.release_vintage), value: text(row.value), unit: text(row.unit), index_base: nullableText(row.index_base), geography: text(row.geography), clock_basis: enumOf(row.clock_basis, ["PUBLICATION", "MARKET_CLOSE"]), benchmark_session: row.benchmark_session === null ? null : day(row.benchmark_session), benchmark_state: enumOf(row.benchmark_state, ["ALIGNED", "HOLIDAY_MISMATCH", "NOT_APPLICABLE"]), source_id: text(row.source_id), rights_id: text(row.rights_id), quality: enumOf(row.quality, ["REPORTED", "REVISED"]), evidence: evidence(row.evidence) };
  if (!/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(result.value) || result.value.length > 80 || Date.parse(result.published_at) > Date.parse(result.available_at) || Date.parse(result.observed_at) > Date.parse(result.available_at)) throw new Error("Invalid macro value or availability");
  const contract = Object.hasOwn(MACRO_CONTRACT, result.series_id) ? MACRO_CONTRACT[result.series_id] : null;
  if (!contract || JSON.stringify(contract) !== JSON.stringify([result.unit, result.index_base, result.geography, result.clock_basis]) || result.period > result.available_at.slice(0, 10) || result.benchmark_session !== null && result.benchmark_session > result.available_at.slice(0, 10) || result.clock_basis === "MARKET_CLOSE" && (result.benchmark_session === null || result.benchmark_state === "NOT_APPLICABLE") || result.benchmark_state === "ALIGNED" && result.benchmark_session !== result.period || result.benchmark_state === "HOLIDAY_MISMATCH" && result.benchmark_session === result.period) throw new Error("Macro unit, base or benchmark contradicts its contract");
  return result;
}
function path(value: unknown): TransmissionPath {
  const row = object(value); onlyFields(row, ["edge_ids", "steps", "grade", "known_at", "unknowns", "effect_status", "materiality_status"]);
  const ids = list(row.edge_ids, text, 2); if (!ids.length || new Set(ids).size !== ids.length) throw new Error("Invalid transmission path");
  const steps = list(row.steps, (entry): PathStep => { const step = object(entry); onlyFields(step, ["edge_id", "direction"]); return { edge_id: text(step.edge_id), direction: enumOf(step.direction, ["FORWARD", "REVERSE"]) }; }, 2);
  if (steps.length !== ids.length || steps.some((step, i) => step.edge_id !== ids[i])) throw new Error("Path steps contradict path edges");
  return { edge_ids: ids, steps, grade: enumOf(row.grade, ["SCENARIO_HYPOTHESIS", "SOURCE_CONFIRMED_RELATIONSHIP", "COMPOSED_FROM_CONFIRMED_EDGES", "SHARED_ENTITY_ONLY"]), known_at: utc(row.known_at), unknowns: list(row.unknowns, text), effect_status: enumOf(row.effect_status, ["UNESTIMATED"]), materiality_status: enumOf(row.materiality_status, ["UNESTIMATED"]) };
}
export function parseRelationships(value: unknown, expected: RelationshipRequest): RelationshipEnvelope {
  const row = object(value); onlyFields(row, ["schema_version", "rights_mode", "method_version", "as_known_at", "generated_at", "root_entity_id", "scan_run_id", "manifest_sha256", "nodes", "edges", "paths", "macro_observations", "coverage", "warnings", "limitations"]);
  if (row.schema_version !== "P13_V1" || row.rights_mode !== "SYNTHETIC_ONLY" || row.method_version !== "P13_RULES_V1") throw new Error("Unsupported relationship contract or rights");
  const asKnown = utc(row.as_known_at), root = text(row.root_entity_id), scan = nullableText(row.scan_run_id), manifest = nullableText(row.manifest_sha256);
  const aliasOk = root !== expected.entity_id && root.startsWith("sector:") && expected.entity_id.startsWith("sector:") && Array.isArray(row.warnings) && row.warnings.some(w => typeof w === "string" && w.startsWith(`ALIAS_RESOLVED: ${expected.entity_id} `));
  if ((root !== expected.entity_id && !aliasOk) || (expected.as_known_at !== undefined ? Date.parse(asKnown) !== Date.parse(expected.as_known_at) : Date.parse(asKnown) > Date.now() + 300_000) || scan !== (expected.scan_run_id ?? null) || manifest !== (expected.manifest_sha256 ?? null)) throw new Error("Relationship selection, cutoff or generation mismatch");
  const nodes = list(row.nodes, node, expected.max_nodes), edges = list(row.edges, edge, 100), paths = list(row.paths, path, 100);
  const nodeIds = new Set(nodes.map(n => n.entity_id)), edgeIds = new Map(edges.map(e => [e.edge_id, e]));
  if (nodeIds.size !== nodes.length || edgeIds.size !== edges.length || !nodeIds.has(root) || edges.some(e => !nodeIds.has(e.from_entity) || !nodeIds.has(e.to_entity) || Date.parse(e.available_at) > Date.parse(asKnown) || e.effective_from > asKnown.slice(0, 10) || e.effective_to !== null && e.effective_to <= asKnown.slice(0, 10))) throw new Error("Invalid graph membership or effective time");
  for (const p of paths) {
    let current = root; const visited = new Set([root]);
    if (p.edge_ids.length > expected.max_hops || Date.parse(p.known_at) > Date.parse(asKnown)) throw new Error("Transmission exceeds its bounds");
    let hypothesis = false;
    for (const [index, id] of p.edge_ids.entries()) { const e = edgeIds.get(id); if (!e || e.from_entity !== current && e.to_entity !== current || Date.parse(e.available_at) > Date.parse(p.known_at)) throw new Error("Disconnected path or invalid known time"); if (p.steps[index].direction !== (e.from_entity === current ? "FORWARD" : "REVERSE")) throw new Error("Path step direction contradicts its edge"); current = e.from_entity === current ? e.to_entity : e.from_entity; if (visited.has(current)) throw new Error("Cyclic transmission path"); visited.add(current); hypothesis ||= e.relationship_class === "SECTOR_HYPOTHESIS" || e.verification_state === "CONTESTED" || e.conflicts_with.length > 0 || e.conflict_withheld; }
    if (hypothesis && p.grade !== "SCENARIO_HYPOTHESIS") throw new Error("Hypothesis presented as sourced path");
    if (!hypothesis && p.grade !== (p.edge_ids.length === 1 ? "SOURCE_CONFIRMED_RELATIONSHIP" : new Set(p.steps.map(step => step.direction)).size === 1 ? "COMPOSED_FROM_CONFIRMED_EDGES" : "SHARED_ENTITY_ONLY")) throw new Error("Path grade contradicts its edges");
  }
  const macro = list(row.macro_observations, observation, 100);
  if (macro.some(m => Date.parse(m.available_at) > Date.parse(asKnown)) || new Set(macro.map(m => m.observation_id)).size !== macro.length) throw new Error("Future or duplicate macro evidence");
  const raw = object(row.coverage); onlyFields(raw, ["visible_edges", "verified_issuer_edges", "sector_hypotheses", "withheld", "expired", "not_yet_effective", "truncated"]);
  if (typeof raw.truncated !== "boolean") throw new Error("Invalid graph truncation");
  const coverage = { visible_edges: count(raw.visible_edges), verified_issuer_edges: count(raw.verified_issuer_edges), sector_hypotheses: count(raw.sector_hypotheses), withheld: count(raw.withheld), expired: count(raw.expired), not_yet_effective: count(raw.not_yet_effective), truncated: raw.truncated };
  if (coverage.visible_edges !== edges.length || coverage.verified_issuer_edges !== edges.filter(e => e.relationship_class === "VERIFIED_ISSUER").length || coverage.sector_hypotheses + coverage.verified_issuer_edges !== edges.length) throw new Error("Unreconciled graph coverage");
  return { schema_version: "P13_V1", rights_mode: "SYNTHETIC_ONLY", method_version: "P13_RULES_V1", as_known_at: asKnown, generated_at: utc(row.generated_at), root_entity_id: root, scan_run_id: scan, manifest_sha256: manifest, nodes, edges, paths, macro_observations: macro, coverage, warnings: list(row.warnings, text), limitations: list(row.limitations, text) };
}
