import { expect, test } from "@playwright/test";
import { validateMarketIntelligence, type BreadthObservation, type MarketIntelligenceEnvelope } from "@/lib/v2/marketIntelligence";
import type { CompleteGeneration } from "@/lib/v2/contracts";

const envelope = {
  schema_version: "P05_V1" as const, scan_run_id: "synthetic-run", manifest_sha256: "a".repeat(64),
  universe_revision_id: "synthetic-universe", as_of_session_date: "2026-10-30", published_at: "2026-10-30T12:00:00Z",
  method_version: "legacy_v1", provider_vintages: {}, rights_mode: "SYNTHETIC_ONLY" as const, source: "LIVE" as const,
  quality: { expected_count: 6, accounted_count: 6, eligible_count: 5 },
};
const generation: CompleteGeneration = { envelope: { ...envelope, data: { items: Array.from({ length: 5 }, (_, i) => ({ listing_id: `NSE:${i}`, ticker: `S${i}`, rights_mode: "SYNTHETIC_ONLY" as const, composite_score: 0 })), total_count: 5, limit: 5, next_cursor: null, order: "desc" } }, stocks: {}, source_fetched_at: "2026-10-30T12:01:00Z", manifest_verified: true };
const metric = { metric: "ADVANCERS", numerator: 5, denominator: 5, excluded_count: 1, value: 1, state: "AVAILABLE", reasons: [], excluded_reasons: { MISSING_SOURCE: 1 } as Record<string, number> };
function response() {
  return { ...envelope, data: { analytics_version: "P07_V1", market: "NSE", currency: "INR", scope: "PINNED_SYNTHETIC_UNIVERSE", session_status: "TRADING", calendar_version: "fixture-v1", classification_version: "fixture-v1", cohort_id: "synthetic-universe", minimum_sample: 5, minimum_coverage: 0.5,
    breadth: [metric], sectors: [{ sector_id: "SYN", name: "Synthetic", listing_ids: Array.from({ length: 5 }, (_, i) => `NSE:${i}`), classification_version: "fixture-v1", member_count: 5, eligible_count: 5, median_composite_score: 0, median_rs_rank: null, leadership_rank: 1, metrics: { composite_score: { value: 0, sample_size: 5, excluded_count: 0, unit: "legacy_v1_score" }, rs_rank: { value: null, sample_size: 0, excluded_count: 5, unit: "percentile_rank" }, volatility_20_sessions: { value: null, sample_size: 0, excluded_count: 5, unit: "return_fraction" }, turnover_20_sessions: { value: null, sample_size: 0, excluded_count: 5, unit: "INR_per_session" } }, breadth: [{ ...metric, excluded_count: 0, excluded_reasons: {} }] }],
    comparison: null, benchmark: { state: "UNAVAILABLE", listing_or_index_id: null, label: "No pinned benchmark evidence", basis: "UNAVAILABLE", session_date: null, previous_session_date: null, source: null, quality: "MISSING", return_fraction: null }, regime: { label: "UNAVAILABLE", rule_version: "P07_DESCRIPTIVE_V1", state: "UNAVAILABLE" }, macro_context: { state: "NOT_YET_CONNECTED" }, export: { allowed: false, reason: "SOURCE_RIGHTS_EXPORT_NOT_AUTHORIZED" }, warnings: ["SYNTHETIC_FIXTURE_ONLY"] } };
}

test("pinned market intelligence reconciles metric evidence and retains measured zero", () => {
  const valid = response();
  valid.data.breadth[0] = { ...metric, numerator: 0, value: 0 };
  expect(validateMarketIntelligence(valid, generation).data.breadth[0].value).toBe(0);
});

test("comparison, benchmark and regime must be numerically and temporally consistent", () => {
  const base = response() as unknown as MarketIntelligenceEnvelope;
  const paired: BreadthObservation = { ...metric, metric: "ADVANCERS", state: "AVAILABLE", excluded_count: 0, excluded_reasons: {} };
  base.data.comparison = { scan_run_id: "prior", manifest_sha256: "b".repeat(64), session_date: "2026-10-29", common_count: 5, added_count: 1, removed_count: 0, classification_comparable: true, comparable_classified_count: 5, classification_changed_count: 0,
    breadth: [{ metric: "ADVANCERS", current: paired, previous: { ...paired, numerator: 0, value: 0 }, change: 1 }], sector_changes: [], classification_revisions: [] };
  expect(validateMarketIntelligence(base, generation).data.comparison?.breadth[0].change).toBe(1);
  const badChange = structuredClone(base); badChange.data.comparison!.breadth[0].change = 999;
  expect(() => validateMarketIntelligence(badChange, generation)).toThrow(/change/);
  const badDate = structuredClone(base); badDate.data.comparison!.session_date = "2099-01-01";
  expect(() => validateMarketIntelligence(badDate, generation)).toThrow(/cohort/);
  const badPair = structuredClone(base); badPair.data.comparison!.breadth[0].current.denominator = 0;
  expect(() => validateMarketIntelligence(badPair, generation)).toThrow();
  const badBenchmark = structuredClone(base); badBenchmark.data.benchmark = { ...badBenchmark.data.benchmark, state: "AVAILABLE", listing_or_index_id: "NIFTY_500", label: "Nifty 500", basis: "EXACT_INDEX", session_date: "2026-10-30", previous_session_date: "2026-10-29", source: "SYNTHETIC_FIXTURE", quality: "ALIGNED", return_fraction: Infinity };
  expect(() => validateMarketIntelligence(badBenchmark, generation)).toThrow(/benchmark/);
  const badRegime = structuredClone(base); badRegime.data.regime.label = "BROAD_PARTICIPATION";
  expect(() => validateMarketIntelligence(badRegime, generation)).toThrow(/regime/);
});

test("market intelligence rejects mixed generation, fabricated percentage and hidden exclusion", () => {
  expect(() => validateMarketIntelligence({ ...response(), scan_run_id: "other" }, generation)).toThrow(/mismatch/);
  const badValue = response(); badValue.data.breadth[0] = { ...metric, value: 0.75 };
  expect(() => validateMarketIntelligence(badValue, generation)).toThrow(/value/);
  const badExclusion = response(); badExclusion.data.breadth[0] = { ...metric, excluded_reasons: {} };
  expect(() => validateMarketIntelligence(badExclusion, generation)).toThrow(/exclusion/);
  const badRights = response(); badRights.data.export.allowed = true;
  expect(() => validateMarketIntelligence(badRights, generation)).toThrow(/export/);
  const fabricatedMedian = response(); fabricatedMedian.data.sectors[0].median_composite_score = 99;
  expect(() => validateMarketIntelligence(fabricatedMedian, generation)).toThrow(/medians/);
  const fabricatedRank = response(); fabricatedRank.data.sectors[0].leadership_rank = 2;
  expect(() => validateMarketIntelligence(fabricatedRank, generation)).toThrow(/rank/);
});
