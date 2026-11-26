/**
 * v2 data source for the ORIGINAL application pages.
 *
 * The original pages (leaderboard, stock page, sectors, compare, watchlist) consume the v1 JSON shapes. This module fetches exactly those shapes from ONE pinned, verified v2 generation
 * (`/api/v2/serving/legacy/*`, backend app/serving/legacy_view.py), so the original UI runs unchanged on data that went through identity, member accounting, rights and atomic publication.
 * Nothing is recomputed in the browser: every value is the frozen legacy_v1 output as recorded. Enabled by NEXT_PUBLIC_TR_DATA_SOURCE=v2 (set by the personal workstation launcher).
 */
import type { LeaderboardRow, StockDetail, ChartData } from "./types";

export const V2_DATA_SOURCE = process.env.NEXT_PUBLIC_TR_DATA_SOURCE === "v2";

const BASE = typeof window === "undefined"
  ? `${process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000"}/api/v2/serving/legacy`
  : "/api/v2/serving/legacy";
const TIMEOUT_MS = 20_000;
const FRESH_MS = 30_000;          // the same generation is reused briefly so one page load makes one request per resource

export interface V2Envelope {
  view: "TR_LEGACY_V1_VIEW_V1";
  scan_run_id: string;
  manifest_sha256: string;
  as_of_session_date: string;
  published_at: string;
  rights_mode: "SYNTHETIC_ONLY" | "OWNER_PERSONAL_LOCAL";
  quality: { expected_count: number; accounted_count: number; eligible_count: number };
}
export interface V2Result<T> { data: T; envelope: V2Envelope }

const memo = new Map<string, { at: number; value: Promise<V2Result<unknown>> }>();

async function get<T>(path: string): Promise<V2Result<T>> {
  const headers: Record<string, string> = {};
  if (typeof window === "undefined" && process.env.TR_OPS_FIXTURE_CAPABILITY) headers["x-tr-ops-fixture"] = process.env.TR_OPS_FIXTURE_CAPABILITY;
  const res = await fetch(`${BASE}${path}`, { cache: "no-store", headers, ...(typeof window !== "undefined" ? { signal: AbortSignal.timeout(TIMEOUT_MS) } : {}) });
  if (!res.ok) {
    let code = `HTTP ${res.status}`;
    try { const body = await res.json(); code = body?.detail?.code ?? code; } catch { /* keep the status */ }
    throw new V2Error(code, res.status);
  }
  const body = await res.json();
  if (body?.view !== "TR_LEGACY_V1_VIEW_V1" || !("data" in body)) throw new V2Error("UNSUPPORTED_VIEW", 502);
  return { data: body.data as T, envelope: body as V2Envelope };
}

export class V2Error extends Error {
  constructor(readonly code: string, readonly status: number) { super(`v2 data: ${code}`); }
}

function once<T>(key: string, load: () => Promise<V2Result<T>>): Promise<V2Result<T>> {
  const hit = memo.get(key);
  if (hit && Date.now() - hit.at < FRESH_MS) return hit.value as Promise<V2Result<T>>;
  const value = load();
  memo.set(key, { at: Date.now(), value });
  value.catch(() => memo.delete(key));
  return value;
}

export interface ForecastHorizon { id: string; sessions: number; definition: string; forecast_state: "NO_VALID_FORECAST" | string; reasons: string[]; history_sessions: number; required_sessions: number }
export interface ForecastEvaluation { signal: string; horizon: string; status: string; dates?: number; first_decision_session?: string; last_decision_session?: string; mean_rank_ic?: number; ic_t_stat?: number | null; ic_positive_share?: number; top_minus_bottom?: number; caveats?: string[]; reason?: string }
export interface ForecastStatus {
  comparisons?: { count: number; adjustment: string };
  schema: string; generation: { scan_run_id: string; session_date: string }; price_basis: string;
  history: { aligned_sessions: number; securities: number; first_session: string | null; last_session: string | null };
  horizons: ForecastHorizon[]; baseline: { model: string; role: string; meaning: string; as_of_evaluable: boolean; why: string };
  exploratory: ForecastEvaluation[]; data_requirements: string[]; prediction_log: { enabled: boolean; genuine_forward_records: number; note: string };
  hindcast?: HindcastSummary | null;
  long_study?: LongStudy | null;
  research_ranking?: ResearchRanking | null;
  shadow?: ShadowStatus | null;
  freshness?: Freshness | null;
  risk_shadow?: RiskShadow | null;
  earnings_candidate?: EarningsCandidate | null;
  context_studies?: ContextStudies | null;
}
export interface EarningsCandidate { candidate_version: string | null; status: string; predictions: number; predictions_prospective: number; origins: string[]; latest_origin: string | null; latest_matched_share: number | null; parser_version: string | null; matured_ensemble_origins: number; matured_ensemble_mean_rank_ic: number | null }
export interface ContextStudy { id: string | null; title: string | null; target: string | null; verdict: string | null; evidence_grade: string | null; prereg_sha256: string | null; headline: { label: string | null; value: string | null }[]; note: string | null }
export interface ContextStudies { schema: string; generated_utc: string | null; rows: ContextStudy[]; separation_note: string | null }
export interface EarningsContext { period_end: string | null; published: string | null; basis: string | null; rev_yoy: number | null; np_yoy: number | null; margin: number | null; loss: number | null }
export interface RiskDiff { n: number; mean_qlike_advantage: number | null }
export interface RiskShadow { predictions: number; predictions_prospective: number; outcomes: number; outcomes_prospective: number; matured_origins_prospective: number; ridge_vs_har: RiskDiff | null; ridge_vs_ewma: RiskDiff | null; ridge_vs_naive: RiskDiff | null }
export interface FreshnessStep { status: string; started_utc: string | null; finished_utc: string | null; rows_added: number | null; last_event_time: string | null; coverage: number | null; error: string | null; version: string | null }
export interface Freshness { updated_utc: string | null; steps: Record<string, FreshnessStep>; default_ranking_fresh: boolean; research_ranking_fresh: boolean; stale_optional_inputs: string[]; fully_refreshed: boolean }
export interface LongModel { model: string | null; mean_ic: number | null; p_conservative: number | null; blocks: number | null; uplift_vs_v1: number | null; uplift_p: number | null }
export interface LongHorizon { origins: number; first: string | null; last: string | null; models: LongModel[] }
export interface LongStudy { schema: string; evidence_grade: string | null; universe: string | null; frozen_utc: string | null; stages: Record<string, { horizons: Record<string, LongHorizon>; track_b: { brier_skill_boosted: number | null; brier_skill_logistic: number | null; calibration_slope: number | null } | null }>; verdicts: Record<string, { verdict: string | null; failed: (string | null)[] }>; extension?: { first: string | null; last: string | null; long_walk_forward: Record<string, { ensemble_ic: number | null; v1_ic: number | null; uplift: number | null; uplift_p: number | null; uplift_pre?: number | null; uplift_selection?: number | null; uplift_post?: number | null; ensemble_ic_without_liquidity: number | null }>; pretrained: Record<string, Record<string, { ic: number | null; p: number | null }>>; combos: Record<string, Record<string, { ic: number | null; uplift: number | null; uplift_p: number | null }>>; verdicts: Record<string, { verdict: string | null; failed: (string | null)[] }>; studies?: { family_size: number | null; tests_completed: number | null; rows: { study: string; universe: string | null; signal: string; ic: number | null; uplift: number | null; p: number | null; holm_p: number | null; years_positive: number | null }[]; verdicts: Record<string, { verdict: string | null; failed: (string | null)[] }> } | null } | null; posthoc?: { ridge_ic_all_features: number | null; ridge_ic_without_liquidity_feature: number | null; ridge_p_without_liquidity_feature: number | null; random_ic_p99: number | null; ew_survivor_universe_gross: number | null; nsei_price_index_same_periods: number | null } | null }
export interface EarningsInputAggregate { eligible: number; used: number; by_status: Record<string, number> }
export interface RankingRow { earn_status?: string | null; ticker: string | null; combo_pct?: number | null; risk_pct?: number | null; earn_pct?: number | null; earnings_context?: EarningsContext | null; ensemble_pct: number | null; v1_pct: number | null; v1_score: number | null; models_agreeing_top_quintile: number }
export interface ResearchRanking { earnings_input?: EarningsInputAggregate | null; schema: string; status: string | null; evidence_grade: string | null; origin_session: string | null; meaning: string | null; eligible_count: number; rank_correlation_with_v1: number | null; risk_note?: string | null; earnings_note?: string | null; rows: RankingRow[] }
export interface ShadowStatus { predictions: number; predictions_prospective: number; outcomes: number; outcomes_prospective: number; origins: string[]; matured_mean_rank_ic: Record<string, { n: number; mean: number | null }> }
export interface HindcastModel { model: string; mean_rank_ic: number; hac_t: number | null; p_thinned_median: number | null; holm_p: number | null }
export interface HindcastHorizon { state: string; reason?: string; origins: number; effective_blocks: number | null; mean_cohort: number | null; models: HindcastModel[]; track_b: { brier_skill_vs_base_rate?: number; state?: string; mean_predicted_vs_realised_frequency?: { predicted: number; realised: number } } | null }
export interface HindcastSummary {
  schema: string; evidence_grade: string; universe: string; sessions: number; securities: number; first_session: string; last_session: string; locked_test: string; benchmark: string;
  overall: { track_a: string; track_b: string; reason: string }; family_size: number; horizons: Record<string, HindcastHorizon>; preregistration_sha256: string; economics: { state?: string; periods?: number; note?: string };
}
let forecastMemo: { at: number; value: Promise<ForecastStatus> } | null = null;
export function fetchForecastStatus(): Promise<ForecastStatus> {
  if (forecastMemo && Date.now() - forecastMemo.at < FRESH_MS) return forecastMemo.value;
  const base = typeof window === "undefined" ? `${process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000"}/api/v2/serving` : "/api/v2/serving";
  const value = fetch(`${base}/forecast/status`, { cache: "no-store", ...(typeof window !== "undefined" ? { signal: AbortSignal.timeout(TIMEOUT_MS) } : {}) })
    .then(async res => { if (!res.ok) throw new V2Error(`HTTP ${res.status}`, res.status); return (await res.json()) as ForecastStatus; });
  forecastMemo = { at: Date.now(), value };
  value.catch(() => { forecastMemo = null; });
  return value;
}

export interface ReplayStatus { status: "RETAINED_VERIFIED" | "RETAINED_INCOMPLETE" | "SNAPSHOT_FAILED" | "PREDATES_RETENTION" | "NO_RECORD"; detail: string | null; manifest_sha256: string | null }
export interface StockTimeline { origin_close_ist: string | null; data_cutoff_utc: { prices_last_fetch_utc: string | null; filings_last_fetch_utc: string | null }; candidate_frozen_utc: string | null; pipeline_amendments_utc: { id: string | null; registered_utc: string | null }[]; issued_ist: string | null; issued_hours_before_entry: number | null; first_entry_open_ist: string | null; first_entry_open_basis: string | null; recorded_in_record: boolean; not_recorded: (string | null)[] }
export interface StockForecastStudy { id: string; title: string; verdict: string; evidence_grade: string; prereg_sha256: string | null; headline: { label: string | null; value: string | null }[]; note: string | null }
export type IssueClass = "PROTECTED_PRE_RECEIPT" | "RELEASED_BY_RECEIPT" | "AUTHORISED_HISTORICAL" | "UNCLASSIFIABLE";
export type HeadLifecycle = "BEFORE_ENTRY" | "IN_WINDOW" | "EXPIRED";
export interface ForecastHead { origin_session: string; horizon_sessions: number; entry_session: string; exit_session: string; calendar_basis: "EXCHANGE_CALENDAR" | "WEEKDAY_RULE"; holidays_in_window: string[]; lifecycle: HeadLifecycle; age_days: number }
export interface StockForecastHistory { origin_session: string; written_utc: string; evidence_grade: string; issue_class: IssueClass; interval90_percent: number[] | null; interval50_percent: number[] | null; entry_session: string | null; exit_session: string | null; lifecycle: HeadLifecycle | null; range_withheld?: boolean; outcome_visibility: "SEALED" | "VISIBLE"; outcome: { state: "NOT_SCORED_YET" | "UNRESOLVED" | "SCORED" | "UNKNOWN"; realised_percent: number | null; inside_interval90: boolean | null; unresolved_reason: string | null } | null }
export interface ReplayPaired { relative: number; ci95_block_relative: number[]; stack: { p_max: number | null }; share_positive: number; years_positive?: number; mde_relative_80pct_one_sided_05: number; futility_upper95_relative: number; rank_ic_diff?: { mean: number; ci95_block: number[]; share_positive: number } }
export interface ReplayUniverse {
  matched_origins: number; first: string | null; last: string | null;
  counts: { distinct_origins: number; distinct_matched_stocks: number; distinct_filing_versions_published_in_window: number; distinct_issuers_with_filings: number; mean_matched_per_origin: number; mean_eligible_per_origin: number };
  mean_rank_ic: Record<string, number>; paired_primary: Record<string, ReplayPaired>; delay_2_sensitivity?: ReplayPaired;
  by_time_block: Record<string, { n: number; relative: number; ci95_block_relative: number[]; mean_matched: number }>;
  top20: Record<string, { mean_m1: number }>; top20_paired_m1_earn_minus_base: { mean_diff: number; ci95_block: number[] };
  net_execution_kept_panel: { annualised_net: Record<string, number>; first: string; last: string; paired_annualised_earn_minus_base: { mean: number; ci95_block: number[] } };
  all_eligible_fallback: { origins: number; mean_stocks: number };
}
export interface ReplayExample {
  label: string; ticker: string; issuer: string; origin_session: string;
  selection: { rule: string; origins_in_window: number; candidates: number; chosen_index: number };
  timeline: { decision_cutoff_ist: string; entry_session: string; exit_session: string; last_training_label_origin: string; last_training_label_exit_session: string; training_rule: string; training_rows: number; model_sha256: Record<string, string>; generation_replay_utc: string; outcome_read_after_predictions_persisted: boolean; news_source: string };
  source_facts: { document_id: string; basis: string; period: string; published_ist: string; assigned_session: string; revenue_crore: number | null; net_profit_crore: number | null; year_ago_base: { revenue_crore: number | null; net_profit_crore: number | null; source: string | null }; features_at_cutoff: Record<string, number | null>; units: string; feature_rules: string };
  excluded_release: { document_id: string; period: string; published_ist: string; assigned_session: string; revenue_crore: number | null; net_profit_crore: number | null; why_excluded: string; feature_value_after_release_not_used: Record<string, number | null> };
  predictions: { model: string; description: string; predicted_log_return: number; predicted_simple_return_percent: number; rank: number; of: number; percentile: number }[];
  constant_comparators: { training_mean_log_return: number; zero_log_return: number };
  outcome: { realised_log_return: number; realised_simple_return_percent: number; entry_session: string; entry_open_adjusted: number; exit_session: string; exit_close_adjusted: number; cross_sectional_rank: number; of: number; cross_sectional_percentile: number; universe_median_simple_return_percent: number; target: string };
  paired_comparison: { abs_error_log_R_BASE: number; abs_error_log_R_EARN: number; earnings_model_closer: boolean; note: string };
  price_only_range: { model: string; quantile_levels: string[]; simple_return_percent: number[]; realised_simple_return_percent: number; realised_position: string; inside_90_interval: boolean };
  not_run: string;
}
export interface ReplayAccuracyForecast { label: string; mae_pp: number; bias_pp: number; rmse_pp: number; mae_ci95_block: number[] }
export interface ReplayAccuracyPaired { mae_improvement_pp: number; ci95_block_pp: number[]; conservative_p: number; share_of_dates_better: number; rmse_improvement_pp: number; meaningful: boolean }
export interface ReplayAccuracyUniverse {
  dates: number; first: string; last: string; meaningful_pp: number;
  stocks_per_date: { eligible_mean: number; scored_mean: number; with_as_filed_earnings_mean: number; coverage_of_eligible_with_outcome: number };
  forecasts: Record<string, ReplayAccuracyForecast>; paired: Record<string, ReplayAccuracyPaired>;
  common_move: Record<string, { share_of_squared_error_from_missing_the_shared_move: number; mae_pp_if_shared_move_were_known: number; rmse_of_shared_move_error_pp: number }>;
}
export interface ReplayAccuracy { units: string; error_definition: string; universes: Record<string, ReplayAccuracyUniverse> }
export interface ReplayAudit {
  audited: string; corrections: { ticker: string; date: string; ratio: number }[]; verdict_before: string; verdict_after: string;
  typical_miss_pp: Record<string, Record<string, number[]>>; gain_over_hist_mean_pp: Record<string, number[]>; relative_error_reduction_pct: Record<string, number[]>;
  futility_bound_pct: { before: number[]; after: number[]; margin: number; seeds_below_margin_after: number; seeds: number };
  eligible_per_date: Record<string, number[]>;
  remaining_max_change_pp: Record<string, { unresolved_break_rows: number; unresolved_vs_hist_mean: number; all_flagged_rows: number; all_flagged_vs_hist_mean: number }>;
  top20_vs_simple_momentum: Record<string, { after: { dates: number; mean_return_pct: Record<string, number>; earnings_minus_momentum_pp: { mean_diff_pp: number; ci95_block_pp: number[] }; net_annualised_pct: Record<string, number> } }>;
  unresolved: string;
}
export interface ReplayView {
  aggregate: { audit?: ReplayAudit | null; accuracy?: ReplayAccuracy | null; label: string; grade: string; question: string; target: string; prereg_sha256: string; decision: { verdict: string }; universes: Record<string, ReplayUniverse> };
  example_ticker: string | null; example_origin: string | null; example: ReplayExample | null;
}
export interface PriceDataNote { break_session: string; ratio: number; what: string; records_in_journal: number; price_data_version: string; how_to_read: string; frozen_v1_by_origin: Record<string, { recorded_basis_uncorrected: number | null; with_corrected_series: number | null }> }
export interface StockForecast {
  price_data?: PriceDataNote | null;
  replay?: ReplayView | null;
  schema: string; ticker: string; state: "AVAILABLE" | "EXPIRED" | "NOT_IN_RESEARCH_UNIVERSE" | "UNAVAILABLE"; reasons: string[];
  projection?: { schema: string; confirmation_receipt: "PRESENT" | "ABSENT"; range_state: { state: "AVAILABLE" | "WITHDRAWN" | "UNKNOWN"; reason: string | null } | null; outcome_policy: string };
  heads?: { ranking: ForecastHead | null; distribution: ForecastHead | null };
  feed_freshness?: { updated_utc: string | null; fully_refreshed: boolean | null; stale_optional_inputs: string[] | null; state?: string } | null;
  as_of: { replay_status: ReplayStatus | null; timeline: StockTimeline | null; origin_session: string | null; forecast_created_utc: string | null; input_age_days: number | null; horizon_sessions: number; entry_not_before: string | null; exit_about: string | null; exit_planned?: string | null; session_calendar?: { basis: "EXCHANGE_CALENDAR" | "WEEKDAY_RULE"; holidays_in_window: string[] } | null; entry_rule: string; exit_rule: string; method_version: string; eligible_count: number | null; distribution_forecasted_count: number | null };
  ranking: { status: string; lifecycle?: HeadLifecycle | null; combo_pct: number | null; ensemble_pct: number | null; v1_pct: number | null; risk_pct: number | null; earnings_context: EarningsContext | null; earnings_context_age_days: number | null; earnings_input: { status: string | null; detail: string | null; aggregate: EarningsInputAggregate | null }; origin_session: string | null; eligible_count: number; meaning: string } | null;
  distribution: { status: string; origin_session?: string | null; lifecycle?: HeadLifecycle | null; model: string; target: string | null; quantile_levels: string[]; return_percent: number[]; interval90_percent: number[]; interval50_percent: number[]; history_baseline_percent: number[] | null; evidence_grade: string | null; weights_sha256: string | null; data_sha256: string | null; units: string; median_note: string } | null;
  history: StockForecastHistory[];
  evidence: { distribution_study: StockForecastStudy | null; ranking_study: StockForecastStudy | null; prospective: { price_journal: { predictions_prospective: number; distinct_prospective_origins: number; outcomes_prospective: number } | null; distribution_journal: { predictions_prospective: number; distinct_prospective_origins: number; windows_ended_prospective: number; performance: string } | null }; validated: boolean; label: string };
  context_event: { source: string; source_url: string | null; effective_date: string | null; announcement_date: string | null; announcement_quality: string | null; change_bp: number | null; range_low: number | null; range_high: number | null; units: string; released_about: string; first_seen_locally_utc: string | null; last_checked_utc: string | null; label: string } | null;
  not_claims: string[];
}
export interface ForecastUniverse { schema: string; origin_session: string | null; eligible_count: number; rows: { ticker: string; combo_pct: number | null; risk_pct: number | null }[] }
const servingBase = () => (typeof window === "undefined" ? `${process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000"}/api/v2/serving` : "/api/v2/serving");
async function servingJson<T>(path: string): Promise<T> {
  const res = await fetch(`${servingBase()}${path}`, { cache: "no-store", ...(typeof window !== "undefined" ? { signal: AbortSignal.timeout(TIMEOUT_MS) } : {}) });
  if (!res.ok) throw new V2Error(`HTTP ${res.status}`, res.status);
  return (await res.json()) as T;
}
/** One named stock: ranking percentile, return distribution for the stated entry/exit, older immutable forecasts with outcomes and the evidence. Never memoised: a stale answer must not outlive a refresh. */
export const fetchStockForecast = (ticker: string): Promise<StockForecast> => servingJson<StockForecast>(`/forecast/stock/${encodeURIComponent(ticker)}`);
export const fetchForecastUniverse = (): Promise<ForecastUniverse> => servingJson<ForecastUniverse>("/forecast/universe");

export interface ContextItem { group: string; key: string; label: string; unit: "pct" | "ann" | "num" | "inr" | "pp"; value: number | null; percentile: number | null; meaning: string }
export interface ContextAnnouncement { time_ist: string; category: string; subject: string }
export interface InsiderGroup { category: string; mode: string; disclosures: number; shares: number; value_inr: number }
export interface StockContext {
  schema: string; ticker: string; state: "AVAILABLE" | "UNAVAILABLE"; reason?: string; as_of_session?: string; built_utc?: string; sources?: Record<string, string>;
  sector?: string; eligible?: boolean; items?: ContextItem[]; announcements?: ContextAnnouncement[];
  insider_trading?: { days: number; from: string; to: string; disclosures_on_record: number; groups: InsiderGroup[] } | null;
}
export interface PriceBar { time: string; open: number | null; high: number | null; low: number | null; close: number; volume: number | null }
export interface PriceHistory { schema: string; ticker: string; state: "AVAILABLE" | "UNAVAILABLE"; first_session?: string; last_session?: string; bars: PriceBar[]; basis?: string }
export interface OperationsWeek { origin: string; weekday: string; state: "PENDING" | "OPEN" | "ISSUED" | "ISSUED_PARTIAL" | "ISSUED_LATE" | "ABSTAINED" | "MISSED"; attempts: number; runs_started: number; support?: { eligible: number; four_leg_common: number; d_risk_share: number | null; four_leg_share: number | null; meets_issuance_floor_d_risk_50pct: boolean; meets_registered_four_leg_floor_95pct: boolean } }
export interface OperationsReceipt { schema: string; as_of_ist: string; first_origin: string; scheduled_opportunities: number; tally: Record<"PENDING" | "OPEN" | "ISSUED" | "ISSUED_PARTIAL" | "ISSUED_LATE" | "ABSTAINED" | "MISSED", number>; weeks: OperationsWeek[]; midweek_issues_not_counted: string[]; confirmation_counts: { counted_weeks?: number; sample?: number; earliest_decision?: string } | null; sealed: string }
export const fetchOperations = (): Promise<OperationsReceipt> => servingJson<OperationsReceipt>("/forecast/operations");
export const fetchStockContext = (ticker: string): Promise<StockContext> => servingJson<StockContext>(`/forecast/stock/${encodeURIComponent(ticker)}/context`);
export const fetchPriceHistory = (ticker: string): Promise<PriceHistory> => servingJson<PriceHistory>(`/forecast/stock/${encodeURIComponent(ticker)}/price-history`);

export const v2legacy = {
  leaderboard: () => once<LeaderboardRow[]>("leaderboard", () => get<LeaderboardRow[]>("/leaderboard")),
  sectors: () => once<string[]>("sectors", () => get<string[]>("/sectors")),
  status: () => once<Record<string, unknown>>("status", () => get<Record<string, unknown>>("/status")),
  stock: (ticker: string) => once<{ stock: StockDetail; chart: ChartData | null }>(`stock:${ticker}`, () => get(`/stocks/${encodeURIComponent(ticker)}`)),
};
