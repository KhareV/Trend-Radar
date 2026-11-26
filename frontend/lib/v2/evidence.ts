/** P09 stock evidence and comparison contracts. Values are untrusted until parsed here. */
import type { ApiEnvelope } from "./contracts";
import { count, envelope, object, onlyFields, text } from "./validation";
import { fmtNum } from "../format";
import { why } from "./reasons";

export const EVIDENCE_CACHE_KEY = "trendradar.serving.P09_V1.evidence.v1";
export const MAX_EVIDENCE_CACHE_BYTES = 1_500_000;
export const MAX_EVIDENCE_CACHE_ENTRIES = 8;
export const COMPARE_WINDOWS = [63, 126, 252] as const;
export const MIN_COMPARE = 2, MAX_COMPARE = 5;

export type Nullable<T> = T | null;
export interface Identity { listing_id: string; ticker: string; name: Nullable<string>; raw_sector_label: Nullable<string>; sector_id: Nullable<string>; sector_name: Nullable<string>; classification_version: Nullable<string>; issuer_id: Nullable<string>; instrument_id: Nullable<string>; identity_state: "FIXTURE_LINK" | "UNRESOLVED" }
export interface LegacyFactor { state: string; score: Nullable<number>; stand_in_score: Nullable<number>; raw_value: Nullable<number>; raw_unit: Nullable<string>; contribution: Nullable<number>; counted_as: "OBSERVED" | "NEUTRAL_FALLBACK" | "NOT_COUNTED" }
export interface CandidateFactor { state: string; score: Nullable<number>; raw_value: Nullable<number>; normalized_value: Nullable<number>; effective_weight: Nullable<number>; contribution: Nullable<number>; lookback_sessions: Nullable<number>; price_basis: Nullable<string>; source_vintage: Nullable<string>; available_at: Nullable<string>; input_digest: Nullable<string>; cohort_digest: Nullable<string>; reason: Nullable<string> }
export interface FactorLine { factor_id: string; label: string; legacy_weight: number; legacy: LegacyFactor; candidate: CandidateFactor }
export interface LegacyScoreTotal { method_id: "legacy_v1"; status: "AVAILABLE" | "MISMATCH" | "UNAVAILABLE"; reason: Nullable<string>; published_composite: Nullable<number>; recomputed_total: Nullable<number>; contribution_sum: Nullable<number>; residual: Nullable<number>; reproduces_published: Nullable<boolean>; neutral_fallback_weight: number; weights_sha256: string; headline_contradictions: string[] }
export interface CandidateScoreTotal { method_id: "candidate_coverage_v1"; status: "SHADOW_DISABLED" | "UNAVAILABLE" | "INVALID_EVIDENCE"; reason: Nullable<string>; policy_id: Nullable<string>; policy_hash: Nullable<string>; eligible: Nullable<boolean>; eligible_weight: Nullable<number>; total_score: Nullable<number>; unrounded_total: Nullable<number>; rounding_residual: Nullable<number>; missing_factors: string[]; quality_reasons: string[]; cohort_digest: Nullable<string>; evidence_digest: Nullable<string>; as_known_at: Nullable<string>; published: false }
export interface RiskMetric { name: string; value: Nullable<number>; unit: string; window: string; benchmark_id: Nullable<string>; observations: number; method: string; status: "AVAILABLE" | "UNAVAILABLE"; reason: Nullable<string>; detail: Record<string, unknown> }
export interface PriceBar { session_date: string; open: Nullable<number>; high: Nullable<number>; low: Nullable<number>; close: Nullable<number>; volume: Nullable<number> }
export interface PriceSeries { state: "AVAILABLE" | "STALE" | "UNAVAILABLE"; reason: Nullable<string>; as_of_session_date: string; last_bar_date: Nullable<string>; last_price_matches_chart_close: Nullable<boolean>; price_basis: Nullable<string>; adjustment_vintage: Nullable<string>; price_unit: "INR/share"; volume_unit: "shares"; calendar_version: Nullable<string>; bars: PriceBar[] }
export interface BenchmarkInfo { state: "AVAILABLE" | "UNAVAILABLE"; listing_or_index_id: Nullable<string>; label: string; basis: string; reason: Nullable<string> }
export interface RiskProfile { method_version: "P09_RISK_V1"; status: "AVAILABLE" | "PARTIAL" | "UNAVAILABLE"; price_basis: Nullable<string>; benchmark: BenchmarkInfo; metrics: RiskMetric[]; sector_exposure: Record<string, unknown>; caveats: string[] }
export interface Criterion { criterion_id: string; label: string; status: "MET" | "NOT_MET" | "UNKNOWN"; evidence: string }
export interface Invalidation { condition_id: string; label: string; status: "TRIGGERED" | "NOT_TRIGGERED" | "UNKNOWN"; evidence: string }
export interface Setup { rule_version: "P09_SETUP_V1"; criteria: Criterion[]; invalidations: Invalidation[]; disclaimer: string }
export interface Transitions { state: "AVAILABLE" | "UNAVAILABLE"; reason: Nullable<string>; baseline: Nullable<{ scan_run_id: string; manifest_sha256: string; session_date: string; method_version: string }>; comparable: boolean; method_changed: boolean; cohort: Record<string, unknown>; price_movement: Record<string, unknown>; rank_change: Record<string, unknown>; score_change: Record<string, unknown>; factor_changes: Array<{ factor_id: string; before_state: string; after_state: string; before_score: Nullable<number>; after_score: Nullable<number>; change: Nullable<number> }>; rule_transitions: Array<{ criterion_id: string; before: string; after: string }>; factor_comparison: ComparisonStatus; rule_comparison: ComparisonStatus; notes: string[] }
export interface ComparisonStatus { status: "AVAILABLE" | "PARTIAL" | "UNAVAILABLE"; reason: Nullable<string>; compared_ids?: string[]; skipped_ids?: string[] }
export interface ContextTab { tab_id: string; label: string; state: "NOT_CONNECTED"; available_after: string }
export interface StockEvidence { evidence_version: "P09_V1"; identity: Identity; evidence_state: { artifact: "PRESENT" | "NOT_EXPORTED_FOR_GENERATION"; listing_legacy_factors: string; listing_candidate_factors: string; messages: string[] }; price_basis: Nullable<string>; legacy_score: LegacyScoreTotal; candidate_score: CandidateScoreTotal; factors: FactorLine[]; price_series: PriceSeries; risk: RiskProfile; setup: Setup; transitions: Transitions; context_tabs: ContextTab[]; source_refs: Array<{ kind: string; ref: string; sha256: Nullable<string> }>; warnings: string[] }
export type EvidenceEnvelope = ApiEnvelope<StockEvidence>;
export interface CellValue { value: Nullable<number>; status: "AVAILABLE" | "UNAVAILABLE"; reason: Nullable<string> }
export interface CompareRow { metric_id: string; label: string; unit: string; comparable: boolean; reason: Nullable<string>; values: Record<string, CellValue> }
export interface Comparison { comparison_version: "P09_COMPARE_V1"; aligned_period: { state: "AVAILABLE" | "UNAVAILABLE"; reason: Nullable<string>; sessions_requested: number; sessions: number; start: Nullable<string>; end: Nullable<string>; calendar_version: Nullable<string>; price_basis: Nullable<string> }; listings: Array<{ listing_id: string; ticker: string; name: Nullable<string>; raw_sector_label: Nullable<string>; sector_id: Nullable<string>; sector_name: Nullable<string> }>; missing: Array<{ listing_id: string; reason: string }>; series: { index_base: number; dates: string[]; values: Record<string, number[]>; benchmark_id: Nullable<string>; benchmark_values: Nullable<number[]> }; rows: CompareRow[]; sector_mix: "SINGLE_SECTOR" | "MIXED_SECTORS" | "UNVERIFIED"; notes: string[] }
export type ComparisonEnvelope = ApiEnvelope<Comparison>;

// ---- primitive checks -----------------------------------------------------------------------
function finite(value: unknown): number { if (typeof value !== "number" || !Number.isFinite(value)) throw new Error("Expected finite number"); return value; }
function maybeNumber(value: unknown): Nullable<number> { return value === null ? null : finite(value); }
function maybeText(value: unknown): Nullable<string> { return value === null ? null : text(value); }
function oneOf<T extends string>(value: unknown, allowed: readonly T[]): T { if (typeof value !== "string" || !allowed.includes(value as T)) throw new Error("Unexpected enumeration value"); return value as T; }
function list<T>(value: unknown, parse: (item: unknown) => T, max = 5000): T[] { if (!Array.isArray(value) || value.length > max) throw new Error("Expected bounded array"); return value.map(parse); }
const RESERVED = new Set(["__proto__", "constructor", "prototype"]);
/** Listing IDs become object keys; reserved names are refused so they can never alias Object.prototype members. */
function keyId(id: string): string { if (RESERVED.has(id)) throw new Error("Reserved listing identifier"); return id; }
function bool(value: unknown): boolean { if (typeof value !== "boolean") throw new Error("Expected boolean"); return value; }
function maybeBool(value: unknown): Nullable<boolean> { return value === null ? null : bool(value); }
function sessionDay(value: unknown): string { const day = text(value); if (!/^\d{4}-\d\d-\d\d$/.test(day) || new Date(`${day}T00:00:00Z`).toISOString().slice(0, 10) !== day) throw new Error("Invalid session date"); return day; }
/** Free-form detail may only hold JSON scalars/arrays of scalars; no executable or nested-object content is rendered. */
function plain(value: unknown, depth = 0): Record<string, unknown> {
  const raw = object(value);
  if (depth > 3 || Object.keys(raw).length > 64) throw new Error("Detail too deep");
  for (const [key, item] of Object.entries(raw)) {
    if (item !== null && typeof item === "object" && !Array.isArray(item)) plain(item, depth + 1);
    else if (Array.isArray(item)) item.forEach(entry => { if (entry !== null && typeof entry === "object") throw new Error("Unexpected nested detail"); else if (typeof entry === "number") finite(entry); });
    else if (typeof item === "number") finite(item);
    else if (item !== null && typeof item !== "string" && typeof item !== "boolean") throw new Error(`Unexpected detail value for ${key}`);
  }
  return raw;
}

function comparisonStatus(value: unknown): ComparisonStatus {
  const raw = object(value); onlyFields(raw, ["status", "reason", "compared_ids", "skipped_ids"]);
  const status = oneOf(raw.status, ["AVAILABLE", "PARTIAL", "UNAVAILABLE"]);
  if ((status === "AVAILABLE") !== (raw.reason === null)) throw new Error("Comparison status contradicts its reason");
  const result: ComparisonStatus = { status, reason: maybeText(raw.reason) };
  if (raw.compared_ids !== undefined) result.compared_ids = list(raw.compared_ids, text, 40);
  if (raw.skipped_ids !== undefined) result.skipped_ids = list(raw.skipped_ids, text, 40);
  if (status === "AVAILABLE" && result.skipped_ids?.length) throw new Error("A fully compared set cannot list skipped rules");
  if (status === "PARTIAL" && (!result.compared_ids?.length || !result.skipped_ids?.length)) throw new Error("A partial comparison lists what was and was not compared");
  return result;
}
function legacyFactor(value: unknown): LegacyFactor {
  const raw = object(value); onlyFields(raw, ["state", "score", "stand_in_score", "raw_value", "raw_unit", "contribution", "counted_as"]);
  return { state: oneOf(raw.state, ["VALID", "MISSING", "INSUFFICIENT", "STALE", "ERROR", "ABSENT"]), score: maybeNumber(raw.score), stand_in_score: maybeNumber(raw.stand_in_score), raw_value: maybeNumber(raw.raw_value), raw_unit: maybeText(raw.raw_unit), contribution: maybeNumber(raw.contribution), counted_as: oneOf(raw.counted_as, ["OBSERVED", "NEUTRAL_FALLBACK", "NOT_COUNTED"]) };
}
function candidateFactor(value: unknown): CandidateFactor {
  const raw = object(value); onlyFields(raw, ["state", "score", "raw_value", "normalized_value", "effective_weight", "contribution", "lookback_sessions", "price_basis", "source_vintage", "available_at", "input_digest", "cohort_digest", "reason"]);
  return { state: oneOf(raw.state, ["VALID", "INSUFFICIENT_HISTORY", "MISSING_INPUT", "STALE", "PROVIDER_ERROR", "INELIGIBLE", "ABSENT"]), score: maybeNumber(raw.score), raw_value: maybeNumber(raw.raw_value), normalized_value: maybeNumber(raw.normalized_value), effective_weight: maybeNumber(raw.effective_weight), contribution: maybeNumber(raw.contribution), lookback_sessions: raw.lookback_sessions === null ? null : count(raw.lookback_sessions), price_basis: maybeText(raw.price_basis), source_vintage: maybeText(raw.source_vintage), available_at: maybeText(raw.available_at), input_digest: maybeText(raw.input_digest), cohort_digest: maybeText(raw.cohort_digest), reason: maybeText(raw.reason) };
}
function metric(value: unknown): RiskMetric {
  const raw = object(value); onlyFields(raw, ["name", "value", "unit", "window", "benchmark_id", "observations", "method", "status", "reason", "detail"]);
  const status = oneOf(raw.status, ["AVAILABLE", "UNAVAILABLE"]), number = maybeNumber(raw.value);
  // A number may exist only for an available metric, and an unavailable metric must explain itself.
  if ((status === "AVAILABLE") !== (number !== null) || (status === "UNAVAILABLE" && !raw.reason)) throw new Error("Risk metric status contradicts its value");
  return { name: text(raw.name), value: number, unit: text(raw.unit), window: text(raw.window), benchmark_id: maybeText(raw.benchmark_id), observations: count(raw.observations), method: text(raw.method), status, reason: maybeText(raw.reason), detail: plain(raw.detail) };
}
function bar(value: unknown): PriceBar {
  const raw = object(value); onlyFields(raw, ["session_date", "open", "high", "low", "close", "volume"]);
  return { session_date: sessionDay(raw.session_date), open: maybeNumber(raw.open), high: maybeNumber(raw.high), low: maybeNumber(raw.low), close: maybeNumber(raw.close), volume: maybeNumber(raw.volume) };
}

export function parseEvidence(value: unknown): StockEvidence {
  const raw = object(value);
  onlyFields(raw, ["evidence_version", "identity", "evidence_state", "price_basis", "legacy_score", "candidate_score", "factors", "price_series", "risk", "setup", "transitions", "context_tabs", "source_refs", "warnings"]);
  if (raw.evidence_version !== "P09_V1") throw new Error("Unsupported evidence version");
  const id = object(raw.identity); onlyFields(id, ["listing_id", "ticker", "name", "raw_sector_label", "sector_id", "sector_name", "classification_version", "issuer_id", "instrument_id", "identity_state"]);
  const state = object(raw.evidence_state); onlyFields(state, ["artifact", "listing_legacy_factors", "listing_candidate_factors", "messages"]);
  const legacy = object(raw.legacy_score); onlyFields(legacy, ["method_id", "status", "reason", "published_composite", "recomputed_total", "contribution_sum", "residual", "reproduces_published", "neutral_fallback_weight", "weights_sha256", "headline_contradictions"]);
  const candidate = object(raw.candidate_score); onlyFields(candidate, ["method_id", "status", "reason", "policy_id", "policy_hash", "eligible", "eligible_weight", "total_score", "unrounded_total", "rounding_residual", "missing_factors", "quality_reasons", "cohort_digest", "evidence_digest", "as_known_at", "published"]);
  if (legacy.method_id !== "legacy_v1" || candidate.method_id !== "candidate_coverage_v1" || candidate.published !== false) throw new Error("Unexpected method identity or a published candidate");
  const series = object(raw.price_series); onlyFields(series, ["state", "reason", "as_of_session_date", "last_bar_date", "last_price_matches_chart_close", "price_basis", "adjustment_vintage", "price_unit", "volume_unit", "calendar_version", "bars"]);
  const risk = object(raw.risk); onlyFields(risk, ["method_version", "status", "price_basis", "benchmark", "metrics", "sector_exposure", "caveats"]);
  const benchmark = object(risk.benchmark); onlyFields(benchmark, ["state", "listing_or_index_id", "label", "basis", "reason"]);
  const setup = object(raw.setup); onlyFields(setup, ["rule_version", "criteria", "invalidations", "disclaimer"]);
  const moves = object(raw.transitions); onlyFields(moves, ["state", "reason", "baseline", "comparable", "method_changed", "cohort", "price_movement", "rank_change", "score_change", "factor_changes", "rule_transitions", "factor_comparison", "rule_comparison", "notes"]);
  const result: StockEvidence = {
    evidence_version: "P09_V1",
    identity: { listing_id: text(id.listing_id), ticker: text(id.ticker), name: maybeText(id.name), raw_sector_label: maybeText(id.raw_sector_label), sector_id: maybeText(id.sector_id), sector_name: maybeText(id.sector_name), classification_version: maybeText(id.classification_version), issuer_id: maybeText(id.issuer_id), instrument_id: maybeText(id.instrument_id), identity_state: oneOf(id.identity_state, ["FIXTURE_LINK", "UNRESOLVED"]) },
    evidence_state: { artifact: oneOf(state.artifact, ["PRESENT", "NOT_EXPORTED_FOR_GENERATION"]), listing_legacy_factors: text(state.listing_legacy_factors), listing_candidate_factors: text(state.listing_candidate_factors), messages: list(state.messages, text, 20) },
    price_basis: maybeText(raw.price_basis),
    legacy_score: { method_id: "legacy_v1", status: oneOf(legacy.status, ["AVAILABLE", "MISMATCH", "UNAVAILABLE"]), reason: maybeText(legacy.reason), published_composite: maybeNumber(legacy.published_composite), recomputed_total: maybeNumber(legacy.recomputed_total), contribution_sum: maybeNumber(legacy.contribution_sum), residual: maybeNumber(legacy.residual), reproduces_published: maybeBool(legacy.reproduces_published), neutral_fallback_weight: finite(legacy.neutral_fallback_weight), weights_sha256: text(legacy.weights_sha256), headline_contradictions: list(legacy.headline_contradictions, text, 10) },
    candidate_score: { method_id: "candidate_coverage_v1", status: oneOf(candidate.status, ["SHADOW_DISABLED", "UNAVAILABLE", "INVALID_EVIDENCE"]), reason: maybeText(candidate.reason), policy_id: maybeText(candidate.policy_id), policy_hash: maybeText(candidate.policy_hash), eligible: maybeBool(candidate.eligible), eligible_weight: maybeNumber(candidate.eligible_weight), total_score: maybeNumber(candidate.total_score), unrounded_total: maybeNumber(candidate.unrounded_total), rounding_residual: maybeNumber(candidate.rounding_residual), missing_factors: list(candidate.missing_factors, text, 20), quality_reasons: list(candidate.quality_reasons, text, 40), cohort_digest: maybeText(candidate.cohort_digest), evidence_digest: maybeText(candidate.evidence_digest), as_known_at: maybeText(candidate.as_known_at), published: false },
    factors: list(raw.factors, item => { const row = object(item); onlyFields(row, ["factor_id", "label", "legacy_weight", "legacy", "candidate"]); return { factor_id: text(row.factor_id), label: text(row.label), legacy_weight: finite(row.legacy_weight), legacy: legacyFactor(row.legacy), candidate: candidateFactor(row.candidate) }; }, 20),
    price_series: { state: oneOf(series.state, ["AVAILABLE", "STALE", "UNAVAILABLE"]), reason: maybeText(series.reason), as_of_session_date: sessionDay(series.as_of_session_date), last_bar_date: series.last_bar_date === null ? null : sessionDay(series.last_bar_date), last_price_matches_chart_close: maybeBool(series.last_price_matches_chart_close), price_basis: maybeText(series.price_basis), adjustment_vintage: maybeText(series.adjustment_vintage), price_unit: oneOf(series.price_unit, ["INR/share"]), volume_unit: oneOf(series.volume_unit, ["shares"]), calendar_version: maybeText(series.calendar_version), bars: list(series.bars, bar) },
    risk: { method_version: "P09_RISK_V1", status: oneOf(risk.status, ["AVAILABLE", "PARTIAL", "UNAVAILABLE"]), price_basis: maybeText(risk.price_basis), benchmark: { state: oneOf(benchmark.state, ["AVAILABLE", "UNAVAILABLE"]), listing_or_index_id: maybeText(benchmark.listing_or_index_id), label: text(benchmark.label), basis: text(benchmark.basis), reason: maybeText(benchmark.reason) }, metrics: list(risk.metrics, metric, 100), sector_exposure: plain(risk.sector_exposure), caveats: list(risk.caveats, text, 20) },
    setup: { rule_version: "P09_SETUP_V1", criteria: list(setup.criteria, item => { const row = object(item); onlyFields(row, ["criterion_id", "label", "status", "evidence"]); return { criterion_id: text(row.criterion_id), label: text(row.label), status: oneOf(row.status, ["MET", "NOT_MET", "UNKNOWN"]), evidence: text(row.evidence) }; }, 20), invalidations: list(setup.invalidations, item => { const row = object(item); onlyFields(row, ["condition_id", "label", "status", "evidence"]); return { condition_id: text(row.condition_id), label: text(row.label), status: oneOf(row.status, ["TRIGGERED", "NOT_TRIGGERED", "UNKNOWN"]), evidence: text(row.evidence) }; }, 20), disclaimer: text(setup.disclaimer) },
    transitions: { state: oneOf(moves.state, ["AVAILABLE", "UNAVAILABLE"]), reason: maybeText(moves.reason), baseline: moves.baseline === null ? null : (() => { const b = object(moves.baseline); onlyFields(b, ["scan_run_id", "manifest_sha256", "session_date", "method_version"]); return { scan_run_id: text(b.scan_run_id), manifest_sha256: text(b.manifest_sha256), session_date: sessionDay(b.session_date), method_version: text(b.method_version) }; })(), comparable: bool(moves.comparable), method_changed: bool(moves.method_changed), cohort: plain(moves.cohort), price_movement: plain(moves.price_movement), rank_change: plain(moves.rank_change), score_change: plain(moves.score_change), factor_changes: list(moves.factor_changes, item => { const row = object(item); onlyFields(row, ["factor_id", "before_state", "after_state", "before_score", "after_score", "change"]); return { factor_id: text(row.factor_id), before_state: text(row.before_state), after_state: text(row.after_state), before_score: maybeNumber(row.before_score), after_score: maybeNumber(row.after_score), change: maybeNumber(row.change) }; }, 20), rule_transitions: list(moves.rule_transitions, item => { const row = object(item); onlyFields(row, ["criterion_id", "before", "after"]); return { criterion_id: text(row.criterion_id), before: text(row.before), after: text(row.after) }; }, 40), factor_comparison: comparisonStatus(moves.factor_comparison), rule_comparison: comparisonStatus(moves.rule_comparison), notes: list(moves.notes, text, 20) },
    context_tabs: list(raw.context_tabs, item => { const row = object(item); onlyFields(row, ["tab_id", "label", "state", "available_after"]); return { tab_id: text(row.tab_id), label: text(row.label), state: oneOf(row.state, ["NOT_CONNECTED"]), available_after: text(row.available_after) }; }, 10),
    source_refs: list(raw.source_refs, item => { const row = object(item); onlyFields(row, ["kind", "ref", "sha256"]); return { kind: text(row.kind), ref: text(row.ref), sha256: maybeText(row.sha256) }; }, 20),
    warnings: list(raw.warnings, text, 20),
  };
  const t = result.transitions;
  // A different method version (or no usable baseline) means nothing was compared: refuse a payload that claims otherwise.
  if ((t.method_changed || t.state === "UNAVAILABLE") && (t.factor_comparison.status !== "UNAVAILABLE" || t.rule_comparison.status !== "UNAVAILABLE")) throw new Error("Comparison status contradicts the transition state");
  if (result.price_series.bars.length > 1) { for (let i = 1; i < result.price_series.bars.length; i++) if (result.price_series.bars[i].session_date <= result.price_series.bars[i - 1].session_date) throw new Error("Price sessions must increase"); }
  return result;
}

export function parseEvidenceEnvelope(value: unknown): EvidenceEnvelope { return envelope(value, data => parseEvidence(data)); }

export function parseComparison(value: unknown): Comparison {
  const raw = object(value); onlyFields(raw, ["comparison_version", "aligned_period", "listings", "missing", "series", "rows", "sector_mix", "notes"]);
  if (raw.comparison_version !== "P09_COMPARE_V1") throw new Error("Unsupported comparison version");
  const period = object(raw.aligned_period); onlyFields(period, ["state", "reason", "sessions_requested", "sessions", "start", "end", "calendar_version", "price_basis"]);
  const series = object(raw.series); onlyFields(series, ["index_base", "dates", "values", "benchmark_id", "benchmark_values"]);
  const dates = list(series.dates, sessionDay, 300);
  const valuesRaw = object(series.values), values: Record<string, number[]> = Object.create(null);
  for (const [id, line] of Object.entries(valuesRaw)) { keyId(id); values[id] = list(line, finite, 300); if (values[id].length !== dates.length) throw new Error("Series length differs from aligned dates"); }
  const benchmarkValues = series.benchmark_values === null ? null : list(series.benchmark_values, finite, 300);
  if (benchmarkValues && benchmarkValues.length !== dates.length) throw new Error("Benchmark length differs from aligned dates");
  const result: Comparison = {
    comparison_version: "P09_COMPARE_V1",
    aligned_period: { state: oneOf(period.state, ["AVAILABLE", "UNAVAILABLE"]), reason: maybeText(period.reason), sessions_requested: count(period.sessions_requested), sessions: count(period.sessions), start: period.start === null ? null : sessionDay(period.start), end: period.end === null ? null : sessionDay(period.end), calendar_version: maybeText(period.calendar_version), price_basis: maybeText(period.price_basis) },
    listings: list(raw.listings, item => { const row = object(item); onlyFields(row, ["listing_id", "ticker", "name", "raw_sector_label", "sector_id", "sector_name"]); return { listing_id: text(row.listing_id), ticker: text(row.ticker), name: maybeText(row.name), raw_sector_label: maybeText(row.raw_sector_label), sector_id: maybeText(row.sector_id), sector_name: maybeText(row.sector_name) }; }, MAX_COMPARE),
    missing: list(raw.missing, item => { const row = object(item); onlyFields(row, ["listing_id", "reason"]); return { listing_id: text(row.listing_id), reason: text(row.reason) }; }, MAX_COMPARE),
    series: { index_base: finite(series.index_base), dates, values, benchmark_id: maybeText(series.benchmark_id), benchmark_values: benchmarkValues },
    rows: list(raw.rows, item => {
      const row = object(item); onlyFields(row, ["metric_id", "label", "unit", "comparable", "reason", "values"]);
      const cells: Record<string, CellValue> = Object.create(null);
      for (const [id, cell] of Object.entries(object(row.values))) {
        keyId(id);
        const c = object(cell); onlyFields(c, ["value", "status", "reason"]);
        const status = oneOf(c.status, ["AVAILABLE", "UNAVAILABLE"]), number = maybeNumber(c.value);
        if ((status === "AVAILABLE") !== (number !== null) || (status === "UNAVAILABLE" && !c.reason)) throw new Error("Comparison cell status contradicts its value");
        cells[id] = { value: number, status, reason: maybeText(c.reason) };
      }
      return { metric_id: text(row.metric_id), label: text(row.label), unit: text(row.unit), comparable: bool(row.comparable), reason: maybeText(row.reason), values: cells };
    }, 60),
    sector_mix: oneOf(raw.sector_mix, ["SINGLE_SECTOR", "MIXED_SECTORS", "UNVERIFIED"]), notes: list(raw.notes, text, 20),
  };
  if (result.aligned_period.state === "UNAVAILABLE" && (dates.length || Object.keys(values).length)) throw new Error("Unavailable period cannot carry a series");
  if (result.aligned_period.state === "AVAILABLE" && (result.aligned_period.sessions !== dates.length || result.aligned_period.start !== dates[0] || result.aligned_period.end !== dates.at(-1))) throw new Error("Aligned period contradicts its series");
  const known = new Set(result.listings.map(item => item.listing_id));
  for (const id of Object.keys(values)) if (!known.has(id)) throw new Error("Series for an undeclared listing");
  for (const row of result.rows) for (const id of Object.keys(row.values)) if (!known.has(id)) throw new Error("Comparison value for an undeclared listing");
  return result;
}

export function parseComparisonEnvelope(value: unknown): ComparisonEnvelope { return envelope(value, data => parseComparison(data)); }

/** Recompute the displayed legacy total from the displayed contributions so a stale or altered row is visible. */
export function contributionCheck(evidence: StockEvidence): { ok: boolean; sum: number | null; expected: number | null } {
  const legacy = evidence.legacy_score;
  if (legacy.status === "UNAVAILABLE" || legacy.contribution_sum === null) return { ok: false, sum: null, expected: null };
  let sum = 0;
  for (const line of evidence.factors) { if (line.legacy.contribution === null) return { ok: false, sum: null, expected: legacy.contribution_sum }; sum += line.legacy.contribution; }
  return { ok: Math.abs(sum - legacy.contribution_sum) < 1e-6, sum, expected: legacy.contribution_sum };
}

export type EvidenceMode = "LIVE" | "STALE_CACHE" | "NO_DATA" | "RIGHTS_BLOCKED";
export interface EvidenceResult { mode: EvidenceMode; evidence: EvidenceEnvelope | null; reason: string | null }
export interface ComparisonResult { mode: EvidenceMode; comparison: ComparisonEnvelope | null; reason: string | null }

// ---- one notice list per page: the body renders it and the provenance ribbon summarizes it ------------------
export interface Notice { id: string; short: string; text: string; severity: "warn" | "error" }

export function qualityNotices(evidence: StockEvidence): Notice[] {
  const out: Notice[] = [];
  evidence.evidence_state.messages.forEach((message, index) => out.push({ id: `artifact-${index}`, short: "evidence artifact note", text: message, severity: "warn" }));
  const legacy = evidence.legacy_score, series = evidence.price_series;
  if (legacy.status === "MISMATCH") out.push({ id: "score-mismatch", short: "score evidence mismatch", severity: "warn",
    text: `Score evidence mismatch (${why(legacy.reason)}). Published composite ${fmtNum(legacy.published_composite, 2)}, recomputed from the factor rows ${fmtNum(legacy.recomputed_total, 2)}.${legacy.headline_contradictions.length ? ` Contradicted flags: ${legacy.headline_contradictions.join(", ")}.` : ""} Neither number is hidden, neither is treated as verified, and flags that contradict their factor rows are shown as unknown.` });
  if (series.state === "STALE") out.push({ id: "stale-chart", short: "chart stale", severity: "warn",
    text: `Stale chart: the last bar is ${series.last_bar_date} but the generation session is ${series.as_of_session_date}. Price-based statistics are withheld instead of being computed on old data.` });
  if (series.last_price_matches_chart_close === false) out.push({ id: "price-disagrees", short: "last price disagrees with chart", severity: "warn",
    text: "The headline last price does not equal the chart's last close. They come from different inputs and are not reconciled here." });
  const check = contributionCheck(evidence);
  if (legacy.status !== "UNAVAILABLE" && !check.ok) out.push({ id: "contributions", short: "contributions do not add up", severity: "error",
    text: "The displayed contributions do not add up to the server total. Do not rely on this decomposition." });
  if (!series.price_basis) out.push({ id: "basis", short: "price basis undeclared", severity: "warn",
    text: "The price basis is undeclared, so price-based statistics are withheld." });
  if (legacy.status === "UNAVAILABLE") out.push({ id: "no-factors", short: "factor rows not exported", severity: "warn",
    text: `Factor rows are not available (${why(legacy.reason)}), so the score cannot be decomposed here.` });
  if (evidence.candidate_score.status === "INVALID_EVIDENCE") out.push({ id: "shadow-rejected", short: "shadow evidence rejected", severity: "warn",
    text: "The disabled shadow method's evidence failed validation and is withheld; the legacy score is unaffected." });
  if (!series.bars.length) out.push({ id: "no-bars", short: "no chart bars", severity: "warn", text: "This generation has no chart bars for this listing, so price-based statistics are withheld." });
  if (evidence.risk.status === "UNAVAILABLE") out.push({ id: "no-risk", short: "risk metrics unavailable", severity: "warn",
    text: "No risk or liquidity metric could be computed from the pinned evidence; each reason is listed in the risk table." });
  if (evidence.transitions.state === "UNAVAILABLE" && (evidence.transitions.reason === "BASELINE_RIGHTS_BLOCKED" || evidence.transitions.reason === "BASELINE_UNAVAILABLE")) out.push({ id: "baseline", short: "comparison generation unusable", severity: "warn",
    text: `The earlier generation could not be used (${why(evidence.transitions.reason)}); no change information is shown.` });
  if (evidence.transitions.state === "AVAILABLE" && evidence.transitions.rule_comparison.status === "PARTIAL") out.push({ id: "partial-rules", short: "rule evidence partial", severity: "warn",
    text: `Only part of the setup rules could be compared with the earlier generation; ${evidence.transitions.rule_comparison.skipped_ids?.length ?? 0} could not be evaluated on both sides.` });
  if (evidence.transitions.state === "AVAILABLE" && evidence.transitions.method_changed) out.push({ id: "method-changed", short: "method version changed", severity: "warn",
    text: "The earlier generation uses a different method version. Scores, ranks, factor changes and rule changes are not compared across methods." });
  return out;
}

const CODED_NOTE = /^[A-Z][A-Z0-9_]{6,}:/;
export function comparisonNotices(data: Comparison): Notice[] {
  const out: Notice[] = [];
  if (data.missing.length) out.push({ id: "missing", short: `${data.missing.length} listing${data.missing.length > 1 ? "s" : ""} not compared`, severity: "warn",
    text: `Not compared: ${data.missing.map(item => `${item.listing_id} (${item.reason.toLowerCase().replaceAll("_", " ")})`).join(", ")}.` });
  if (data.aligned_period.state === "UNAVAILABLE") out.push({ id: "no-period", short: "no aligned period", severity: "warn",
    text: `No chart or period return is shown because there is no aligned period (${why(data.aligned_period.reason)}).` });
  if (data.sector_mix !== "SINGLE_SECTOR") out.push({ id: "sectors", short: data.sector_mix === "MIXED_SECTORS" ? "mixed sectors" : "sector membership unverified", severity: "warn",
    text: `${data.sector_mix === "MIXED_SECTORS" ? "These listings belong to different pinned sectors." : "Sector membership is not verified for every listing."} Composite and relative-strength scores are cohort-relative and not sector-neutral.` });
  data.notes.filter(note => CODED_NOTE.test(note)).forEach((note, index) => out.push({ id: `note-${index}`, short: note.split(":")[0].toLowerCase().replaceAll("_", " "), severity: "warn", text: note }));
  return out;
}
export const uncodedNotes = (data: Comparison): string[] => data.notes.filter(note => !CODED_NOTE.test(note));

/** Ribbon suffix summarizing the notices that the page body renders. */
export function noticeSuffix(notices: Notice[]): string {
  return notices.length ? ` · ${notices.length} data-quality notice${notices.length > 1 ? "s" : ""}: ${notices.map(notice => notice.short).join(", ")}` : "";
}
