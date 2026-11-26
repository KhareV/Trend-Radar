import type { ApiEnvelope, CompleteGeneration } from "./contracts";

export type BreadthMetric = "ADVANCERS" | "DECLINERS" | "ABOVE_MA50" | "ABOVE_MA200" | "HIGH_52W" | "LOW_52W" | "VOLUME_PARTICIPATION";
export interface BreadthObservation {
  metric: BreadthMetric;
  numerator: number;
  denominator: number;
  excluded_count: number;
  value: number | null;
  state: string;
  reasons: string[];
  excluded_reasons: Record<string, number>;
}
export interface SectorSnapshot {
  sector_id: string;
  name: string;
  listing_ids: string[];
  classification_version: string | null;
  member_count: number;
  eligible_count: number;
  median_composite_score: number | null;
  median_rs_rank: number | null;
  leadership_rank: number | null;
  metrics: Record<string, { value: number | null; sample_size: number; excluded_count: number; unit: string }>;
  breadth: BreadthObservation[];
}
export interface BreadthChange { metric: BreadthMetric; current: BreadthObservation; previous: BreadthObservation; change: number | null }
export interface SectorChange { sector_id: string; name: string; previous_name: string; common_count: number; median_score_change: number | null; leadership_rank_change: number | null }
export interface ClassificationRevision { sector_id: string; previous_name: string; name: string; previous_classification_version: string; classification_version: string; status: "UNVERIFIED_ID_CONTINUITY" }
export interface MarketIntelligenceData {
  analytics_version: "P07_V1";
  market: string;
  currency: string;
  scope: "PINNED_SYNTHETIC_UNIVERSE";
  session_status: string;
  calendar_version: string | null;
  classification_version: string | null;
  cohort_id: string;
  minimum_sample: number;
  minimum_coverage: number;
  breadth: BreadthObservation[];
  sectors: SectorSnapshot[];
  comparison: null | { scan_run_id: string; manifest_sha256: string; session_date: string; common_count: number; added_count: number; removed_count: number; classification_comparable: boolean; comparable_classified_count: number; classification_changed_count: number; breadth: BreadthChange[]; sector_changes: SectorChange[]; classification_revisions: ClassificationRevision[] };
  benchmark: { state: string; listing_or_index_id: string | null; label: string; basis: string; session_date: string | null; previous_session_date: string | null; source: string | null; quality: string; return_fraction: number | null; reason?: string | null };
  regime: { label: string; rule_version: string; state: string; reason?: string | null };
  macro_context: { state: "NOT_YET_CONNECTED" };
  export: { allowed: boolean; reason: string };
  warnings: string[];
}
export type MarketIntelligenceEnvelope = ApiEnvelope<MarketIntelligenceData>;
export class MarketRightsError extends Error { constructor() { super("Data rights blocked"); } }

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid market intelligence response");
  return value as Record<string, unknown>;
}
function count(value: unknown): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) throw new Error("Invalid market intelligence count");
  return value;
}
function observations(value: unknown, cohortSize: number, minimumSample: number, minimumCoverage: number): BreadthObservation[] {
  if (!Array.isArray(value)) throw new Error("Invalid breadth observations");
  return value.map(raw => {
    const row = record(raw);
    const numerator = count(row.numerator), denominator = count(row.denominator), excluded = count(row.excluded_count);
    if (numerator > denominator || denominator + excluded !== cohortSize) throw new Error("Unreconciled breadth denominator");
    const fraction = row.value;
    if (fraction !== null && (typeof fraction !== "number" || !Number.isFinite(fraction) || fraction < 0 || fraction > 1 || denominator === 0 || Math.abs(fraction - numerator / denominator) > 1e-9)) throw new Error("Invalid breadth value");
    if ((fraction === null && row.state === "AVAILABLE") || (fraction !== null && row.state !== "AVAILABLE")) throw new Error("Breadth state/value mismatch");
    if (row.state === "AVAILABLE" && (denominator < minimumSample || cohortSize === 0 || denominator / cohortSize < minimumCoverage)) throw new Error("Unsupported low-coverage breadth value");
    if (!Array.isArray(row.reasons) || row.reasons.some(reason => typeof reason !== "string")) throw new Error("Invalid breadth reasons");
    const exclusions = record(row.excluded_reasons);
    if (Object.values(exclusions).reduce<number>((sum, item) => sum + count(item), 0) !== excluded) throw new Error("Unreconciled exclusion reasons");
    return raw as BreadthObservation;
  });
}

/** Validate one P07 view against the already verified P05 generation pin before display. */
export function validateMarketIntelligence(raw: unknown, generation: CompleteGeneration): MarketIntelligenceEnvelope {
  const response = record(raw), base = generation.envelope;
  for (const key of ["schema_version", "scan_run_id", "manifest_sha256", "universe_revision_id", "as_of_session_date", "published_at", "method_version", "rights_mode"] as const) {
    if (response[key] !== base[key]) throw new Error(`Market intelligence ${key} mismatch`);
  }
  const quality = record(response.quality);
  for (const key of ["expected_count", "accounted_count", "eligible_count"] as const) if (quality[key] !== base.quality[key]) throw new Error("Market intelligence quality mismatch");
  const data = record(response.data);
  if (data.analytics_version !== "P07_V1" || data.scope !== "PINNED_SYNTHETIC_UNIVERSE" || data.macro_context == null || record(data.macro_context).state !== "NOT_YET_CONNECTED") throw new Error("Unsupported market intelligence version or scope");
  const minimumSample = count(data.minimum_sample);
  const minimumCoverage = data.minimum_coverage;
  if (minimumSample !== 5 || minimumCoverage !== 0.5) throw new Error("Invalid display threshold");
  observations(data.breadth, base.quality.expected_count, minimumSample, minimumCoverage);
  if (!Array.isArray(data.sectors)) throw new Error("Invalid sector snapshots");
  const assigned = new Set<string>();
  const allowed = new Set(base.data.items.map(item => item.listing_id));
  const byId = new Map(base.data.items.map(item => [item.listing_id, item]));
  const seenSectors = new Set<string>();
  const sectorScores: Array<{ id: string; score: number | null; rank: number | null }> = [];
  for (const rawSector of data.sectors) {
    const sector = record(rawSector), eligible = count(sector.eligible_count), members = count(sector.member_count);
    if (eligible > members || members > base.quality.expected_count) throw new Error("Invalid sector coverage");
    if (typeof sector.sector_id !== "string" || !sector.sector_id || seenSectors.has(sector.sector_id) || typeof sector.name !== "string" || !sector.name || sector.classification_version !== data.classification_version) throw new Error("Invalid sector classification");
    seenSectors.add(sector.sector_id);
    if (!Array.isArray(sector.listing_ids) || sector.listing_ids.length !== members || sector.listing_ids.some(id => typeof id !== "string" || !allowed.has(id) || assigned.has(id))) throw new Error("Invalid pinned sector membership");
    for (const id of sector.listing_ids) assigned.add(id);
    observations(sector.breadth, members, minimumSample, minimumCoverage);
    const metrics = record(sector.metrics);
    const units: Record<string, string> = { composite_score: "legacy_v1_score", rs_rank: "percentile_rank", volatility_20_sessions: "return_fraction", turnover_20_sessions: "INR_per_session" };
    if (Object.keys(metrics).length !== 4 || Object.keys(units).some(key => !(key in metrics))) throw new Error("Invalid sector metric registry");
    for (const [key, unit] of Object.entries(units)) {
      const aggregate = record(metrics[key]), sample = count(aggregate.sample_size), excluded = count(aggregate.excluded_count);
      const enough = sample >= minimumSample && members > 0 && sample / members >= minimumCoverage;
      if (aggregate.unit !== unit || sample + excluded !== members || (aggregate.value === null) !== !enough || (aggregate.value !== null && (typeof aggregate.value !== "number" || !Number.isFinite(aggregate.value) || ((key === "composite_score" || key === "rs_rank") && (aggregate.value < 0 || aggregate.value > 100)) || ((key === "volatility_20_sessions" || key === "turnover_20_sessions") && aggregate.value < 0)))) throw new Error("Invalid sector aggregate coverage");
    }
    const score = record(metrics.composite_score), rs = record(metrics.rs_rank);
    const selected = (sector.listing_ids as string[]).map(id => byId.get(id)!);
    const scored = selected.filter(item => item.composite_score != null).map(item => item.composite_score as number).sort((a, b) => a - b);
    const ranked = selected.filter(item => item.rs_rank != null).map(item => item.rs_rank as number).sort((a, b) => a - b);
    const median = (values: number[]): number | null => values.length < minimumSample || values.length / members < minimumCoverage ? null : values.length % 2 ? values[(values.length - 1) / 2] : (values[values.length / 2 - 1] + values[values.length / 2]) / 2;
    if (eligible !== scored.length || score.sample_size !== scored.length || rs.sample_size !== ranked.length || sector.median_composite_score !== score.value || sector.median_rs_rank !== rs.value || sector.median_composite_score !== median(scored) || sector.median_rs_rank !== median(ranked)) throw new Error("Unreconciled sector medians");
    if (sector.leadership_rank !== null && (typeof sector.leadership_rank !== "number" || !Number.isSafeInteger(sector.leadership_rank) || sector.leadership_rank < 1 || sector.leadership_rank > data.sectors.length)) throw new Error("Invalid sector leadership rank");
    sectorScores.push({ id: sector.sector_id as string, score: sector.median_composite_score as number | null, rank: sector.leadership_rank as number | null });
  }
  if (assigned.size !== allowed.size) throw new Error("Incomplete pinned sector assignment");
  for (const sector of sectorScores) {
    const expected = sector.id === "UNKNOWN" || sector.score === null ? null : 1 + sectorScores.filter(other => other.id !== "UNKNOWN" && other.score !== null && other.score > sector.score!).length;
    if (sector.rank !== expected) throw new Error("Unreconciled sector leadership rank");
  }
  const comparison = data.comparison;
  if (comparison !== null) {
    const prior = record(comparison), common = count(prior.common_count), added = count(prior.added_count), removed = count(prior.removed_count);
    if (typeof prior.scan_run_id !== "string" || !prior.scan_run_id || prior.scan_run_id === base.scan_run_id || typeof prior.manifest_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(prior.manifest_sha256) || typeof prior.session_date !== "string" || !/^\d{4}-\d\d-\d\d$/.test(prior.session_date) || prior.session_date >= base.as_of_session_date || common + added !== base.quality.expected_count || removed > 1_000_000 || count(prior.comparable_classified_count) + count(prior.classification_changed_count) !== common || typeof prior.classification_comparable !== "boolean") throw new Error("Invalid comparable cohort");
    if (!Array.isArray(prior.breadth) || !Array.isArray(prior.sector_changes) || !Array.isArray(prior.classification_revisions) || (prior.classification_comparable && prior.classification_revisions.length > 0) || (!prior.classification_comparable && prior.sector_changes.length > 0)) throw new Error("Invalid comparison evidence");
    for (const rawChange of prior.breadth) {
      const change = record(rawChange);
      const current = observations([change.current], common, minimumSample, minimumCoverage)[0];
      const previous = observations([change.previous], common, minimumSample, minimumCoverage)[0];
      if (current.metric !== previous.metric || change.metric !== current.metric || current.denominator !== previous.denominator) throw new Error("Unpaired comparable breadth");
      const expected = current.value == null || previous.value == null ? null : current.value - previous.value;
      if ((expected === null && change.change !== null) || (expected !== null && (typeof change.change !== "number" || !Number.isFinite(change.change) || Math.abs(change.change - expected) > 1e-9))) throw new Error("Invalid comparable breadth change");
    }
    for (const rawChange of prior.sector_changes) {
      const change = record(rawChange);
      if (typeof change.sector_id !== "string" || typeof change.name !== "string" || typeof change.previous_name !== "string" || count(change.common_count) > common || (change.median_score_change !== null && (typeof change.median_score_change !== "number" || !Number.isFinite(change.median_score_change))) || (change.leadership_rank_change !== null && !Number.isSafeInteger(change.leadership_rank_change))) throw new Error("Invalid sector change");
    }
    for (const rawRevision of prior.classification_revisions) {
      const revision = record(rawRevision);
      if (typeof revision.sector_id !== "string" || !revision.sector_id || typeof revision.name !== "string" || !revision.name || typeof revision.previous_name !== "string" || !revision.previous_name || revision.name === revision.previous_name || typeof revision.classification_version !== "string" || !revision.classification_version || typeof revision.previous_classification_version !== "string" || !revision.previous_classification_version || revision.classification_version === revision.previous_classification_version || revision.status !== "UNVERIFIED_ID_CONTINUITY") throw new Error("Invalid classification revision");
    }
  }
  const benchmark = record(data.benchmark);
  if (benchmark.state === "AVAILABLE") {
    const index = benchmark.listing_or_index_id;
    if ((index !== "NIFTY_500" && index !== "^NSEI") || benchmark.basis !== (index === "NIFTY_500" ? "EXACT_INDEX" : "INDEX_PROXY") || typeof benchmark.label !== "string" || !benchmark.label.includes(index === "NIFTY_500" ? "Nifty 500" : "Nifty 50") || benchmark.session_date !== base.as_of_session_date || typeof benchmark.previous_session_date !== "string" || benchmark.previous_session_date >= base.as_of_session_date || benchmark.source !== "SYNTHETIC_FIXTURE" || benchmark.quality !== "ALIGNED" || typeof benchmark.return_fraction !== "number" || !Number.isFinite(benchmark.return_fraction)) throw new Error("Invalid aligned benchmark");
  } else if (benchmark.state !== "UNAVAILABLE" || benchmark.return_fraction !== null) throw new Error("Invalid unavailable benchmark");
  const regime = record(data.regime);
  const ma50 = (data.breadth as BreadthObservation[]).find(row => row.metric === "ABOVE_MA50");
  const expectedRegime = ma50?.value == null ? "UNAVAILABLE" : ma50.value >= 0.6 ? "BROAD_PARTICIPATION" : ma50.value <= 0.4 ? "NARROW_PARTICIPATION" : "MIXED_PARTICIPATION";
  if (regime.rule_version !== "P07_DESCRIPTIVE_V1" || regime.label !== expectedRegime || regime.state !== (expectedRegime === "UNAVAILABLE" ? "UNAVAILABLE" : "AVAILABLE")) throw new Error("Invalid descriptive regime");
  if (!Array.isArray(data.warnings) || data.warnings.some(value => typeof value !== "string")) throw new Error("Invalid coverage warnings");
  const exportState = record(data.export);
  if (exportState.allowed !== false) throw new Error("Unapproved export capability");
  return raw as MarketIntelligenceEnvelope;
}

export async function fetchMarketIntelligence(generation: CompleteGeneration, signal: AbortSignal): Promise<MarketIntelligenceEnvelope> {
  const base = generation.envelope;
  const query = new URLSearchParams({ scan_run_id: base.scan_run_id, manifest_sha256: base.manifest_sha256 });
  const response = await fetch(`/api/v2/market/intelligence?${query}`, { cache: "no-store", signal });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    let code: unknown;
    try { code = record(record(body).detail).code; } catch { /* keep HTTP status */ }
    if (response.status === 403 || code === "RIGHTS_BLOCKED") throw new MarketRightsError();
    throw new Error(`Market intelligence unavailable (HTTP ${response.status})`);
  }
  return validateMarketIntelligence(await response.json(), generation);
}
