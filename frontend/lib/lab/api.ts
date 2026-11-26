/** Strict client for the P16 research-laboratory API. The only module that talks to the network. Every response is parsed against the declared contract; anything else is discarded, never rendered.
 *  Requests are built from fixed paths and a validated experiment id; every call is `cache: "no-store"`, abortable (latest request wins in the caller) and time-limited. */
import { LAB, bool, checkStates, claims, count, day, free, hash, idText, instant, json, jobject, list, noTrueClaims, nullable, num, numish, object, oneOf, onlyFields, text, type Json } from "./parse";

export type FailureKind = "OFFLINE" | "TIMEOUT" | "DISABLED" | "NOT_ACTIVE" | "REJECTED" | "NOT_FOUND" | "CONFLICT" | "BUSY" | "UNAVAILABLE" | "INVALID_RESPONSE";
export class LabApiError extends Error {
  constructor(public kind: FailureKind, public code: string | null = null, public status: number | null = null) { super(kind); }
}
export const BASE = "/api/v2/research";
export const EXP_ID = /^exp_[0-9a-f]{24}$/;
export const STATE_NAMES = ["BLOCKED", "REGISTERED", "LOCKED", "SEARCH_INCOMPLETE", "SELECTED_TEST_PENDING", "SELECTED_NO_VALID_CANDIDATE", "TEST_EVALUATED", "TEST_RESERVED"] as const;
export type ExpState = (typeof STATE_NAMES)[number];
export const MODES = ["FACTOR_RESEARCH", "PAPER_SIMULATION"] as const;
export const METRICS = ["SHARPE", "TOTAL_RETURN", "EXCESS_TOTAL_RETURN", "MEAN_IC"] as const;
export const CONVENTIONS = ["NEXT_OPEN_TO_NEXT_OPEN", "NEXT_CLOSE_TO_NEXT_CLOSE"] as const;
export const OPS = ["factor", "rank_pct", "saved", "const", "param", "neg", "add", "mul", "zscore"] as const;

// ---------------------------------------------------------------------------------------------------------------- capabilities
export interface Capabilities {
  engine_version: string; state: string; mode: string; empirical_use: string; claims: Record<string, boolean>; limitations: string[]; archive_state: string; experiments: number;
  coverage: { sessions: { first: string; last: string; count: number; calendar_basis: string } | null; universes: string[] };
  vocabulary: { modes: string[]; primary_metrics: string[]; factors: string[]; saved_fields: string[]; signal_ops: string[]; grid_keys: string[]; conventions: string[]; max_configurations: number; hit_targets: string[]; split_modes: string[] };
  cost_template: { schedule_label: string; verified_source: string | null; verified_as_of: string | null; brokerage_bps: number; slippage_bps: number; note: string };
}
export function parseCapabilities(value: unknown): Capabilities {
  const o = object(value); onlyFields(o, ["schema_version", "engine_version", "state", "mode", "empirical_use", "claims", "limitations", "archive_state", "coverage", "vocabulary", "cost_template", "experiments"]);
  if (o.schema_version !== LAB) throw new Error("schema");
  const cov = object(o.coverage); onlyFields(cov, ["sessions", "universes"]);
  const v = object(o.vocabulary); onlyFields(v, ["modes", "primary_metrics", "factors", "saved_fields", "signal_ops", "grid_keys", "conventions", "max_configurations", "hit_targets", "split_modes"]);
  const c = object(o.cost_template); onlyFields(c, ["schedule_label", "verified_source", "verified_as_of", "brokerage_bps", "slippage_bps", "note"]);
  const words = (x: unknown) => list(x, 40, y => free(y, 60));
  return { engine_version: free(o.engine_version, 60), state: free(o.state, 20), mode: free(o.mode, 60), empirical_use: free(o.empirical_use, 80), claims: claims(o.claims), limitations: list(o.limitations, 20, x => free(x, 700)),
    archive_state: free(o.archive_state, 20), experiments: count(o.experiments),
    coverage: { sessions: nullable(cov.sessions, s => { const r = object(s); onlyFields(r, ["first", "last", "count", "calendar_basis"]); return { first: day(r.first), last: day(r.last), count: count(r.count), calendar_basis: free(r.calendar_basis, 40) }; }), universes: list(cov.universes, 50, x => free(x, 64)) },
    vocabulary: { modes: words(v.modes), primary_metrics: words(v.primary_metrics), factors: words(v.factors), saved_fields: words(v.saved_fields), signal_ops: words(v.signal_ops), grid_keys: words(v.grid_keys), conventions: words(v.conventions),
      max_configurations: count(v.max_configurations), hit_targets: words(v.hit_targets), split_modes: words(v.split_modes) },
    cost_template: { schedule_label: free(c.schedule_label, 80), verified_source: nullable(c.verified_source, x => free(x, 300)), verified_as_of: nullable(c.verified_as_of, day), brokerage_bps: num(c.brokerage_bps), slippage_bps: num(c.slippage_bps), note: free(c.note, 600) } };
}

// ---------------------------------------------------------------------------------------------------------------- the specification
export interface Spec {
  title: string; hypothesis: string; null_hypothesis: string; research_family: string; mode: (typeof MODES)[number]; primary_metric: (typeof METRICS)[number]; target: "FORWARD_SPLIT_ADJUSTED_PRICE_RETURN" | "PORTFOLIO_NET_EQUITY";
  hit_target: "POSITIVE_RETURN" | "BEATS_BENCHMARK"; universe_id: string; archive_as_of: string; benchmark_id: string; signal: Json; saved_method_id: string | null;
  eligibility: { min_avg_traded_value: number | null; liquidity_lookback_sessions: number; exclude_listing_ids: string[]; include_listing_ids: string[] | null };
  parameter_grid: Record<string, number[]>;
  execution: { convention: (typeof CONVENTIONS)[number]; signal_cutoff_minutes_after_close: number; max_participation: number; delisting_recovery_fraction: number; initial_capital: number; risk_free_annual: number };
  cost_model: CostModel; rebalance: { start_date: string; end_date: string; every_n_sessions: number; holding_horizon_sessions: number };
  split_plan: { mode: "ROLLING" | "EXPANDING"; train_sessions: number; validation_sessions: number; step_sessions: number; embargo_sessions: number; test_sessions: number };
  uncertainty: { method: "GAP_BATCH_STUDENT_T"; domain: "UNVERIFIED" | "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS"; level: number; resamples: number; seed: number }; negative_control: { draws: number; seed: number }; spec_version?: string;
}
export interface CostModel { schedule_label: string; verified_source: string | null; verified_as_of: string | null; brokerage_bps: number; brokerage_min_per_order: number; brokerage_flat_per_order: number; exchange_txn_bps: number; stt_buy_bps: number; stt_sell_bps: number;
  stamp_buy_bps: number; gst_pct_on_fees: number; slippage_bps: number; impact_bps_at_full_participation: number; capital_gains_tax_pct: number; dividend_tax_pct: number }
export const COST_NUMBERS = ["brokerage_bps", "brokerage_min_per_order", "brokerage_flat_per_order", "exchange_txn_bps", "stt_buy_bps", "stt_sell_bps", "stamp_buy_bps", "gst_pct_on_fees", "slippage_bps", "impact_bps_at_full_participation", "capital_gains_tax_pct", "dividend_tax_pct"] as const;
function parseSpec(v: unknown): Spec {
  const o = object(v); onlyFields(o, ["title", "hypothesis", "null_hypothesis", "research_family", "mode", "primary_metric", "target", "hit_target", "universe_id", "archive_as_of", "benchmark_id", "signal", "saved_method_id", "eligibility", "parameter_grid", "execution", "cost_model", "rebalance", "split_plan", "uncertainty", "negative_control", "spec_version"]);
  const e = object(o.eligibility); onlyFields(e, ["min_avg_traded_value", "liquidity_lookback_sessions", "exclude_listing_ids", "include_listing_ids"]);
  const x = object(o.execution); onlyFields(x, ["convention", "signal_cutoff_minutes_after_close", "max_participation", "delisting_recovery_fraction", "initial_capital", "risk_free_annual"]);
  const c = object(o.cost_model); onlyFields(c, ["schedule_label", "verified_source", "verified_as_of", ...COST_NUMBERS]);
  const r = object(o.rebalance); onlyFields(r, ["start_date", "end_date", "every_n_sessions", "holding_horizon_sessions"]);
  const s = object(o.split_plan); onlyFields(s, ["mode", "train_sessions", "validation_sessions", "step_sessions", "embargo_sessions", "test_sessions"]);
  const u = object(o.uncertainty); onlyFields(u, ["method", "domain", "level", "resamples", "seed"]);
  const n = object(o.negative_control); onlyFields(n, ["draws", "seed"]);
  const grid = object(o.parameter_grid);
  if (Object.keys(grid).length > 12) throw new Error("grid");
  return { title: free(o.title, 120), hypothesis: free(o.hypothesis, 2000), null_hypothesis: free(o.null_hypothesis, 2000), research_family: idText(o.research_family, 64), mode: oneOf(o.mode, MODES), primary_metric: oneOf(o.primary_metric, METRICS),
    target: oneOf(o.target, ["FORWARD_SPLIT_ADJUSTED_PRICE_RETURN", "PORTFOLIO_NET_EQUITY"] as const), hit_target: oneOf(o.hit_target, ["POSITIVE_RETURN", "BEATS_BENCHMARK"] as const), universe_id: idText(o.universe_id, 64), archive_as_of: instant(o.archive_as_of),
    benchmark_id: idText(o.benchmark_id, 64), signal: json(o.signal, 8), saved_method_id: nullable(o.saved_method_id, t => idText(t, 64)),
    eligibility: { min_avg_traded_value: nullable(e.min_avg_traded_value, num), liquidity_lookback_sessions: count(e.liquidity_lookback_sessions), exclude_listing_ids: list(e.exclude_listing_ids, 200, t => idText(t, 80)), include_listing_ids: nullable(e.include_listing_ids, t => list(t, 400, y => idText(y, 80))) },
    parameter_grid: Object.fromEntries(Object.entries(grid).map(([k, a]) => [free(k, 31), list(a, 50, num)])),
    execution: { convention: oneOf(x.convention, CONVENTIONS), signal_cutoff_minutes_after_close: count(x.signal_cutoff_minutes_after_close), max_participation: num(x.max_participation), delisting_recovery_fraction: num(x.delisting_recovery_fraction), initial_capital: num(x.initial_capital), risk_free_annual: num(x.risk_free_annual) },
    cost_model: { schedule_label: free(c.schedule_label, 80), verified_source: nullable(c.verified_source, t => free(t, 300)), verified_as_of: nullable(c.verified_as_of, day), ...Object.fromEntries(COST_NUMBERS.map(k => [k, num(c[k])])) } as unknown as CostModel,
    rebalance: { start_date: day(r.start_date), end_date: day(r.end_date), every_n_sessions: count(r.every_n_sessions), holding_horizon_sessions: count(r.holding_horizon_sessions) },
    split_plan: { mode: oneOf(s.mode, ["ROLLING", "EXPANDING"] as const), train_sessions: count(s.train_sessions), validation_sessions: count(s.validation_sessions), step_sessions: count(s.step_sessions), embargo_sessions: count(s.embargo_sessions), test_sessions: count(s.test_sessions) },
    uncertainty: { method: oneOf(u.method, ["GAP_BATCH_STUDENT_T"] as const), domain: oneOf(u.domain, ["UNVERIFIED", "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS"] as const), level: num(u.level), resamples: count(u.resamples), seed: count(u.seed) }, negative_control: { draws: count(n.draws), seed: count(n.seed) },
    spec_version: o.spec_version === undefined ? undefined : free(o.spec_version, 40) };
}

// ---------------------------------------------------------------------------------------------------------------- one evaluated window (held-out test or a validation fold)
export interface CurvePoint { session: string; equity: number; benchmark: number | null }
export interface Sim { kind: string; curve: CurvePoint[]; drawdown: (number | null)[]; metrics: Record<string, Json>; ledger: { orders: Record<string, Json>[]; fills: Record<string, Json>[]; events: Record<string, Json>[]; truncated: boolean };
  reconciliation: Record<string, Json>; segment: Record<string, Json>; params: Record<string, Json>; decision_counts: Record<string, Json>; benchmark_state: string; skipped_decisions: Json[]; unfilled_decisions: Json[]; data_validity: Record<string, Json> }
export interface FactorRes { kind: string; ic_dates: string[]; ic_series: (number | null)[]; metrics: Record<string, Json>; periods: Record<string, Json>[]; segment: Record<string, Json>; params: Record<string, Json>; decision_counts: Record<string, Json>; blocked_decisions: Json[] }
export interface PriorExposure { experiment_id: string; test_window: string[]; same_family: boolean }
export interface Report {
  status: "COMPLETED" | "FAILED"; failure: { reason: string; detail: string | null } | null; prior_test_exposure: PriorExposure[]; ledger_truncated_for_size: boolean;
  mode: (typeof MODES)[number]; label: string; primary_value: number | null; labels: string[]; claims: Record<string, boolean>; result_hash: string | null; selection_trial_id: string | null; lock_manifest_hash: string | null;
  strategy: Sim | null; factor: FactorRes | null; baselines: Record<string, Record<string, Json>> | null; benchmark: Record<string, Json> | null; uncertainty: Record<string, Json> | null; negative_control: (Record<string, Json> & { control_values: number[] }) | null;
}
const dataValidity = (v: unknown): Record<string, Json> => {
  const d = jobject(v, 4); onlyFields(d, ["worst_replay_validity", "gaps", "inactive_listings_coverage_declared", "survivorship_bias_free"]);
  if (d.survivorship_bias_free !== false) throw new Error("a survivorship claim"); return d;
};
const rows = (v: unknown, cap = 5000) => list(v, cap, x => jobject(x, 5));
function parseSim(v: unknown): Sim {
  const o = object(v); onlyFields(o, ["benchmark_state", "curve", "data_validity", "decision_counts", "drawdown", "kind", "ledger", "metrics", "params", "reconciliation", "segment", "skipped_decisions", "unfilled_decisions"]);
  const l = object(o.ledger); onlyFields(l, ["events", "fills", "orders", "truncated"]);        // a ledger dropped for size says only that it was
  const cut = !("fills" in l);
  const metrics = jobject(o.metrics); checkStates(metrics);
  return { kind: free(o.kind, 40), curve: list(o.curve, 5000, p => { const c = object(p); onlyFields(c, ["session", "equity", "benchmark"]); return { session: day(c.session), equity: numish(c.equity), benchmark: nullable(c.benchmark, numish) }; }),
    drawdown: list(o.drawdown, 5000, x => nullable(x, num)), metrics, ledger: cut ? { orders: [], fills: [], events: [], truncated: true } : { orders: rows(l.orders), fills: rows(l.fills), events: rows(l.events), truncated: bool(l.truncated) }, data_validity: dataValidity(o.data_validity), reconciliation: jobject(o.reconciliation), segment: jobject(o.segment),
    params: jobject(o.params), decision_counts: jobject(o.decision_counts), benchmark_state: free(o.benchmark_state, 30), skipped_decisions: list(o.skipped_decisions, 2000, x => json(x, 4)), unfilled_decisions: list(o.unfilled_decisions, 2000, x => json(x, 4)) };
}
function parseFactor(v: unknown): FactorRes {
  const o = object(v); onlyFields(o, ["blocked_decisions", "decision_counts", "ic_dates", "ic_series", "kind", "metrics", "params", "periods", "segment"]);
  const metrics = jobject(o.metrics); checkStates(metrics);
  const periods = rows(o.periods); periods.forEach(checkStates);
  const dates = list(o.ic_dates, 5000, day), series = list(o.ic_series, 5000, x => nullable(x, num));
  if (dates.length !== series.length) throw new Error("ic lengths");
  return { kind: free(o.kind, 40), ic_dates: dates, ic_series: series, metrics, periods, segment: jobject(o.segment), params: jobject(o.params), decision_counts: jobject(o.decision_counts), blocked_decisions: list(o.blocked_decisions, 2000, x => json(x, 4)) };
}
const exposure = (v: unknown): PriorExposure[] => list(v ?? [], 50, r => { const x = object(r); onlyFields(x, ["experiment_id", "test_window", "same_family"]); return { experiment_id: idText(x.experiment_id), test_window: list(x.test_window, 2, day), same_family: bool(x.same_family) }; });
export function parseReport(v: unknown): Report {
  const o = object(v); onlyFields(o, ["mode", "status", "reason", "detail", "strategy", "factor", "baselines", "benchmark_buy_and_hold", "uncertainty", "negative_control", "labels", "claims", "primary_value", "label", "selection_trial_id", "lock_manifest_hash", "result_hash", "prior_test_exposure", "ledger_truncated_for_size"]);
  const mode = oneOf(o.mode, MODES), failed = o.status !== undefined && oneOf(o.status, ["FAILED"] as const) === "FAILED";
  const base = { status: failed ? "FAILED" as const : "COMPLETED" as const, failure: failed ? { reason: free(o.reason, 80), detail: nullable(o.detail, t => free(t, 300)) } : null, prior_test_exposure: exposure(o.prior_test_exposure), ledger_truncated_for_size: o.ledger_truncated_for_size === undefined ? false : bool(o.ledger_truncated_for_size),
    mode, label: o.label === undefined ? "" : free(o.label, 120), primary_value: nullable(o.primary_value, num), labels: list(o.labels, 10, x => free(x, 60)), claims: claims(o.claims), result_hash: nullable(o.result_hash, hash), selection_trial_id: nullable(o.selection_trial_id, t => idText(t, 40)), lock_manifest_hash: nullable(o.lock_manifest_hash, hash) };
  if (failed) {                                                    // the single use was consumed by a test that could not complete: no numbers, no result views
    if (base.primary_value !== null || o.strategy !== undefined || o.factor !== undefined) throw new Error("a failed test carries no result");
    const nc = o.negative_control === undefined || o.negative_control === null ? null : jobject(o.negative_control, 3);
    return { ...base, strategy: null, factor: null, baselines: null, benchmark: null, uncertainty: null, negative_control: nc === null ? null : { ...nc, control_values: [] } };
  }
  const nc = jobject(o.negative_control); const cv = list(nc.control_values ?? [], 400, num);
  const baselines = nullable(o.baselines, b => { const r = jobject(b); for (const x of Object.values(r)) checkStates(x); return r as Record<string, Record<string, Json>>; });
  const bench = nullable(o.benchmark_buy_and_hold, b => { const r = jobject(b); checkStates(r); return r; });
  const unc = jobject(o.uncertainty); checkStates(unc);
  const out: Report = { ...base, strategy: nullable(o.strategy, parseSim), factor: nullable(o.factor, parseFactor), baselines: baselines as Report["baselines"], benchmark: bench, uncertainty: unc, negative_control: { ...nc, control_values: cv } as NonNullable<Report["negative_control"]> };
  if (mode === "PAPER_SIMULATION" ? out.strategy === null : out.factor === null) throw new Error("a report carries the result of its own mode");
  if (out.factor) { const dv = (out.factor.metrics as Record<string, Json>).data_validity; dataValidity(dv); }
  return out;
}

// ---------------------------------------------------------------------------------------------------------------- an experiment
export interface Trial { trial_id: string; status: "COMPLETED" | "FAILED" | "REJECTED"; params: Record<string, number>; validation_score: number | null; validation_undefined_folds: number | null; reason: string | null; detail: string | null }
export interface TableRow { trial_id: string; params: Record<string, number>; status: string; validation_score: number | null; p_value: number | null; holm_adjusted_p: number | null; bh_adjusted_q: number | null; reason: string | null }
export interface Selection { selected: { trial_id: string; params: Record<string, number>; validation_score: number | null } | null; reason: string | null; rule: string; primary_metric: string; trials_total: number; trials_completed: number; trials_failed: number; trials_rejected: number;
  family_experiments: number; table: TableRow[]; multiple_testing: Record<string, Json>; nested_train_selected_validation: Record<string, Json>[]; nested_mean_validation: number | null; stability: Record<string, Json>; fold_details: Record<string, Report>; lock_manifest_hash: string; labels: string[] }
export interface Manifest { runtime: Record<string, Json>; experiment_id: string; spec_hash: string; manifest_hash: string; code_hash: string; engine_version: string; stats_version: string; api: string; locked_at: string; family_experiments: number; trial_count: number; labels: string[];
  schedule: { first: string; last: string; sessions: number; digest: string; calendar_basis: string }; plan: { folds: { fold_id: string; train: number[]; validation: number[] }[]; test: number[]; final_pool: number[]; embargo_sessions: number; purge_max: number };
  test_window: { first: string; last: string; status: string }; rejected_at_lock: Record<string, Json>[]; fingerprint: Record<string, Json>; prior_test_exposure: { experiment_id: string; test_window: string[]; same_family: boolean }[] }
export interface DatasetRow { dataset_id: string; kind: string; manifest_hash: string; content_hash: string; rights_mode: string; provider: string; vintage: string }
export interface Experiment {
  experiment_id: string; spec_hash: string; family: string; created_at: string; state: ExpState; spec: Spec; signal_ast_hash: string; feasibility: { status: string; reasons: string[]; labels: string[]; checked_at: string };
  validity: { status: "VALID" | "INVALIDATED"; reasons: string[]; results_visible: boolean; archive_advanced_since_as_of: boolean | null; meaning: string } | null; labels: string[]; claims: Record<string, boolean>; limitations: string[];
  manifest: Manifest | null; dataset_manifest: DatasetRow[] | null; trials: Trial[]; trials_expected: number; trials_recorded: number; selection: Selection | null; test: Report | null; family_experiments: number;
  test_status: "NOT_LOCKED" | "LOCKED_UNTOUCHED" | "PREVIOUSLY_EXPOSED_WINDOW" | "EVALUATED"; already_registered: boolean | null; test_already_evaluated: boolean | null; results_withheld: string | null;
}
const range = (v: unknown) => list(v, 2, count);
function parseManifest(v: unknown): Manifest {
  const o = object(v); onlyFields(o, ["runtime", "experiment_id", "spec_hash", "manifest_hash", "code_hash", "engine_version", "stats_version", "api", "locked_at", "family_experiments", "trial_count", "labels", "schedule", "plan", "test_window", "rejected_at_lock", "fingerprint", "prior_test_exposure"]);
  const s = object(o.schedule); onlyFields(s, ["first", "last", "sessions", "digest", "calendar_basis"]);
  const p = object(o.plan); onlyFields(p, ["folds", "test", "final_pool", "embargo_sessions", "purge_max"]);
  const t = object(o.test_window); onlyFields(t, ["first", "last", "status"]);
  return { runtime: jobject(o.runtime, 2), experiment_id: idText(o.experiment_id), spec_hash: hash(o.spec_hash), manifest_hash: hash(o.manifest_hash), code_hash: hash(o.code_hash), engine_version: free(o.engine_version, 60), stats_version: free(o.stats_version, 60), api: free(o.api, 20), locked_at: instant(o.locked_at),
    family_experiments: count(o.family_experiments), trial_count: count(o.trial_count), labels: list(o.labels, 10, x => free(x, 60)),
    schedule: { first: day(s.first), last: day(s.last), sessions: count(s.sessions), digest: hash(s.digest), calendar_basis: free(s.calendar_basis, 40) },
    plan: { folds: list(p.folds, 20, f => { const x = object(f); onlyFields(x, ["fold_id", "train", "validation"]); return { fold_id: idText(x.fold_id, 20), train: range(x.train), validation: range(x.validation) }; }), test: range(p.test), final_pool: range(p.final_pool), embargo_sessions: count(p.embargo_sessions), purge_max: count(p.purge_max) },
    test_window: { first: day(t.first), last: day(t.last), status: oneOf(t.status, ["LOCKED_UNTOUCHED", "EVALUATED"] as const) }, rejected_at_lock: rows(o.rejected_at_lock, 400), fingerprint: jobject(o.fingerprint, 6),
    prior_test_exposure: list(o.prior_test_exposure ?? [], 50, r => { const x = object(r); onlyFields(x, ["experiment_id", "test_window", "same_family"]); return { experiment_id: idText(x.experiment_id), test_window: list(x.test_window, 2, day), same_family: bool(x.same_family) }; }) };
}
const params = (v: unknown): Record<string, number> => Object.fromEntries(Object.entries(object(v)).map(([k, x]) => [free(k, 31), num(x)]));
function parseSelection(v: unknown): Selection {
  const o = object(v); onlyFields(o, ["selected", "reason", "rule", "primary_metric", "trials_total", "trials_completed", "trials_failed", "trials_rejected", "family_experiments", "table", "multiple_testing", "nested_train_selected_validation", "nested_mean_validation", "stability", "fold_details", "lock_manifest_hash", "labels", "claims"]);
  claims(o.claims);
  const mt = jobject(o.multiple_testing); checkStates(mt);
  const stab = jobject(o.stability);
  const details = Object.fromEntries(Object.entries(object(o.fold_details)).map(([k, r]) => [free(k, 20), parseReport(r)]));
  return { selected: nullable(o.selected, s => { const x = object(s); onlyFields(x, ["trial_id", "params", "validation_score"]); return { trial_id: idText(x.trial_id, 40), params: params(x.params), validation_score: nullable(x.validation_score, num) }; }), reason: nullable(o.reason, t => free(t, 80)),
    rule: free(o.rule, 400), primary_metric: free(o.primary_metric, 40), trials_total: count(o.trials_total), trials_completed: count(o.trials_completed), trials_failed: count(o.trials_failed), trials_rejected: count(o.trials_rejected), family_experiments: count(o.family_experiments),
    table: list(o.table, 400, r => { const x = object(r); onlyFields(x, ["trial_id", "params", "status", "validation_score", "p_value", "holm_adjusted_p", "bh_adjusted_q", "reason"]); return { trial_id: idText(x.trial_id, 40), params: params(x.params), status: oneOf(x.status, ["COMPLETED", "FAILED", "REJECTED"] as const), validation_score: nullable(x.validation_score, num), p_value: nullable(x.p_value, num), holm_adjusted_p: nullable(x.holm_adjusted_p, num), bh_adjusted_q: nullable(x.bh_adjusted_q, num), reason: nullable(x.reason, t => free(t, 80)) }; }),
    multiple_testing: mt, nested_train_selected_validation: rows(o.nested_train_selected_validation, 40), nested_mean_validation: nullable(o.nested_mean_validation, num), stability: stab, fold_details: details, lock_manifest_hash: hash(o.lock_manifest_hash), labels: list(o.labels, 10, x => free(x, 60)) };
}
function parseTrial(v: unknown): Trial {
  const o = object(v); onlyFields(o, ["trial_id", "status", "params", "validation_score", "validation_undefined_folds", "reason", "detail"]);
  return { trial_id: idText(o.trial_id, 40), status: oneOf(o.status, ["COMPLETED", "FAILED", "REJECTED"] as const), params: params(o.params), validation_score: nullable(o.validation_score, num), validation_undefined_folds: nullable(o.validation_undefined_folds, count), reason: nullable(o.reason, t => free(t, 80)), detail: nullable(o.detail, t => free(t, 300)) };
}
export function parseExperiment(value: unknown): Experiment {
  const o = object(value); onlyFields(o, ["schema_version", "experiment_id", "spec_hash", "family", "created_at", "state", "spec", "signal_ast_hash", "feasibility", "validity", "labels", "claims", "limitations", "manifest", "dataset_manifest", "trials", "trials_expected", "trials_recorded",
    "selection", "test", "family_experiments", "test_status", "already_registered", "test_already_evaluated", "results_withheld"]);
  if (o.schema_version !== LAB) throw new Error("schema");
  const id = text(o.experiment_id); if (!EXP_ID.test(id)) throw new Error("id");
  const f = object(o.feasibility); onlyFields(f, ["status", "reasons", "labels", "checked_at"]);
  const out: Experiment = { experiment_id: id, spec_hash: hash(o.spec_hash), family: idText(o.family, 64), created_at: instant(o.created_at), state: oneOf(o.state, STATE_NAMES), spec: parseSpec(o.spec), signal_ast_hash: hash(o.signal_ast_hash),
    feasibility: { status: oneOf(f.status, ["FEASIBLE", "BLOCKED"] as const), reasons: list(f.reasons, 40, x => free(x, 200)), labels: list(f.labels, 10, x => free(x, 60)), checked_at: instant(f.checked_at) },
    validity: nullable(o.validity, v => { const x = object(v); onlyFields(x, ["status", "reasons", "results_visible", "archive_advanced_since_as_of", "meaning"]); return { status: oneOf(x.status, ["VALID", "INVALIDATED"] as const), reasons: list(x.reasons, 40, y => free(y, 120)), results_visible: bool(x.results_visible), archive_advanced_since_as_of: nullable(x.archive_advanced_since_as_of, bool), meaning: free(x.meaning, 600) }; }),
    labels: list(o.labels, 10, x => free(x, 60)), claims: claims(o.claims), limitations: list(o.limitations, 20, x => free(x, 700)), manifest: nullable(o.manifest, parseManifest),
    dataset_manifest: nullable(o.dataset_manifest, d => list(d, 100, r => { const x = object(r); onlyFields(x, ["dataset_id", "kind", "manifest_hash", "content_hash", "rights_mode", "provider", "vintage"]); return { dataset_id: idText(x.dataset_id, 40), kind: free(x.kind, 60), manifest_hash: hash(x.manifest_hash), content_hash: hash(x.content_hash), rights_mode: oneOf(x.rights_mode, ["SYNTHETIC_ONLY", "LICENSED"] as const), provider: free(x.provider, 60), vintage: free(x.vintage, 120) }; })),
    trials: list(o.trials, 400, parseTrial), trials_expected: count(o.trials_expected), trials_recorded: count(o.trials_recorded), selection: nullable(o.selection, parseSelection), test: nullable(o.test, parseReport), family_experiments: count(o.family_experiments),
    test_status: oneOf(o.test_status, ["NOT_LOCKED", "LOCKED_UNTOUCHED", "PREVIOUSLY_EXPOSED_WINDOW", "EVALUATED"] as const), already_registered: nullable(o.already_registered, bool), test_already_evaluated: nullable(o.test_already_evaluated, bool), results_withheld: nullable(o.results_withheld, t => free(t, 60)) };
  if (out.results_withheld !== null && (out.test !== null || out.selection !== null || out.manifest !== null || out.trials.length > 0)) throw new Error("withheld results carry data");
  if (out.test_status === "PREVIOUSLY_EXPOSED_WINDOW" && !(out.manifest?.prior_test_exposure.length)) throw new Error("an exposed window names its exposure");
  const inferred = [out.test, ...Object.values(out.selection?.fold_details ?? {})].filter((r): r is Report => r !== null).some(r => r.uncertainty?.p_value_primary_null != null || (r.uncertainty?.primary_inference as Record<string, Json> | undefined)?.state === "AVAILABLE");
  if (inferred && (out.spec.uncertainty.domain === "UNVERIFIED" || out.dataset_manifest?.some(d => d.rights_mode !== "SYNTHETIC_ONLY"))) throw new Error("inference requires a declared controlled synthetic domain");
  if (out.test) { if (out.test.uncertainty) noTrueClaims(out.test.uncertainty); if (out.state !== "TEST_EVALUATED") throw new Error("a test exists only in TEST_EVALUATED"); }
  if (out.validity && !out.validity.results_visible && out.results_withheld === null) throw new Error("hidden results must be marked withheld");
  return out;
}
export interface ListItem { experiment_id: string; spec_hash: string; family: string; created_at: string; title: string }
export type ExperimentList = ListItem[] & { unreadable: number };
export function parseList(v: unknown): ExperimentList {
  const o = object(v); onlyFields(o, ["schema_version", "experiments"]); if (o.schema_version !== LAB) throw new Error("schema");
  const parseItem = (r: unknown): ListItem => { const x = object(r); onlyFields(x, ["experiment_id", "spec_hash", "family", "created_at", "title"]); const id = text(x.experiment_id); if (!EXP_ID.test(id)) throw new Error("id"); return { experiment_id: id, spec_hash: hash(x.spec_hash), family: idText(x.family, 64), created_at: instant(x.created_at), title: free(x.title, 120) }; };
  if (!Array.isArray(o.experiments) || o.experiments.length > 1000) throw new Error("list");
  const items = [] as unknown as ExperimentList; items.unreadable = 0;
  for (const r of o.experiments) { try { items.push(parseItem(r)); } catch { items.unreadable++; } }
  return items;
}
export interface TrialFold { fold_id: string; train: Record<string, Json>; validation: Record<string, Json> }
export function parseTrials(v: unknown): { experiment_id: string; trials: (Trial & { folds: TrialFold[] })[] } {
  const o = object(v); onlyFields(o, ["schema_version", "experiment_id", "trials"]); if (o.schema_version !== LAB) throw new Error("schema");
  return { experiment_id: text(o.experiment_id), trials: list(o.trials, 400, t => { const x = object(t); const { folds, ...rest } = x; const trial = parseTrial(rest);
    return { ...trial, folds: list(folds ?? [], 20, f => { const y = object(f); onlyFields(y, ["fold_id", "train", "validation"]); const tr = jobject(y.train, 6), va = jobject(y.validation, 6); checkStates(tr); checkStates(va); return { fold_id: idText(y.fold_id, 20), train: tr, validation: va }; }) }; }) };
}
export type SignalVerdict = { valid: true; source: string; ast_hash: string; node_count: number; canonical: Json } | { valid: false; code: string; detail: string | null };
export function parseSignal(v: unknown): SignalVerdict {
  const o = object(v); if (o.schema_version !== LAB) throw new Error("schema");
  if (o.valid === true) { onlyFields(o, ["schema_version", "valid", "source", "ast_hash", "node_count", "canonical"]); return { valid: true, source: oneOf(o.source, ["PIT_FACTORS", "SAVED_GENERATION"] as const), ast_hash: hash(o.ast_hash), node_count: count(o.node_count), canonical: json(o.canonical, 8) }; }
  onlyFields(o, ["schema_version", "valid", "code", "detail"]); if (o.valid !== false) throw new Error("valid");
  return { valid: false, code: free(o.code, 60), detail: nullable(o.detail, t => free(t, 300)) };
}
export interface Reproduction { target: string; reproducible: boolean; match: boolean; stored_hash: string | null; recomputed_hash: string | null; reasons: string[] }
export function parseReproduce(v: unknown): Reproduction {
  const o = object(v); onlyFields(o, ["schema_version", "target", "reproducible", "match", "stored_hash", "recomputed_hash", "reasons"]); if (o.schema_version !== LAB) throw new Error("schema");
  const out = { target: free(o.target, 40), reproducible: bool(o.reproducible), match: bool(o.match), stored_hash: nullable(o.stored_hash, hash), recomputed_hash: nullable(o.recomputed_hash, hash), reasons: list(o.reasons ?? [], 40, x => free(x, 120)) };
  if (out.match && (!out.reproducible || out.stored_hash !== out.recomputed_hash)) throw new Error("a match needs equal hashes");
  return out;
}
export interface CompareRow { experiment_id: string; title: string; mode: string; state: string; validity: string | null; labels: string[]; primary_metric: string; universe_id: string; benchmark_id: string; convention: string; cost_schedule: string; horizon: number;
  configurations_tried: number | null; selected: { params: Record<string, number>; trial_id: string; validation_score: number | null } | null; selected_holm_p: number | null; reality_check_p_for_selected: number | null;
  archive_as_of: string; cost_model: Record<string, Json>; initial_capital: number; hit_target: string; test_window: string[] | null; prior_test_exposure: PriorExposure[];
  test: { primary_metric: string; value: number | null; negative_control_p: number | null; uncertainty: Record<string, Json> | null } | null; family_experiments: number }
export function parseCompare(v: unknown): { experiments: CompareRow[]; comparable: boolean; differences: string[]; note: string } {
  const o = object(v); onlyFields(o, ["schema_version", "experiments", "comparable", "differences", "note", "claims"]); if (o.schema_version !== LAB) throw new Error("schema"); claims(o.claims);
  return { comparable: bool(o.comparable), differences: list(o.differences, 10, x => free(x, 40)), note: free(o.note, 700), experiments: list(o.experiments, 5, r => { const x = object(r);
    onlyFields(x, ["experiment_id", "title", "mode", "state", "validity", "labels", "primary_metric", "universe_id", "benchmark_id", "convention", "cost_schedule", "horizon", "configurations_tried", "selected", "selected_holm_p", "reality_check_p_for_selected", "test", "family_experiments", "archive_as_of", "cost_model", "initial_capital", "hit_target", "test_window", "prior_test_exposure"]);
    const unc = (u: unknown) => { const r2 = jobject(u, 6); checkStates(r2); return r2; };
    return { experiment_id: idText(x.experiment_id), title: free(x.title, 120), mode: oneOf(x.mode, MODES), state: oneOf(x.state, STATE_NAMES), validity: nullable(x.validity, t => oneOf(t, ["VALID", "INVALIDATED"] as const)), labels: list(x.labels, 10, y => free(y, 60)), primary_metric: oneOf(x.primary_metric, METRICS),
      universe_id: idText(x.universe_id, 64), benchmark_id: idText(x.benchmark_id, 64), convention: free(x.convention, 40), cost_schedule: free(x.cost_schedule, 80), horizon: count(x.horizon), configurations_tried: nullable(x.configurations_tried, count),
      selected: nullable(x.selected, s => { const y = object(s); return { params: params(y.params), trial_id: idText(y.trial_id, 40), validation_score: nullable(y.validation_score, num) }; }), selected_holm_p: nullable(x.selected_holm_p, num), reality_check_p_for_selected: nullable(x.reality_check_p_for_selected, num), archive_as_of: instant(x.archive_as_of), cost_model: jobject(x.cost_model, 3), initial_capital: num(x.initial_capital), hit_target: free(x.hit_target, 40), test_window: nullable(x.test_window, t => list(t, 2, day)), prior_test_exposure: exposure(x.prior_test_exposure),
      test: nullable(x.test, t => { const y = object(t); onlyFields(y, ["primary_metric", "value", "negative_control_p", "uncertainty"]); return { primary_metric: free(y.primary_metric, 40), value: nullable(y.value, num), negative_control_p: nullable(y.negative_control_p, num), uncertainty: nullable(y.uncertainty, unc) }; }), family_experiments: count(x.family_experiments) }; }) };
}

// ---------------------------------------------------------------------------------------------------------------- transport
export interface CallOptions { method?: "GET" | "POST"; body?: unknown; timeoutMs?: number; signal?: AbortSignal }
const NOT_ACTIVE = ["LAB_NOT_ACTIVE", "LAB_UNCONFIGURED", "ARCHIVE_NOT_ACTIVE", "ARCHIVE_UNAVAILABLE", "ARCHIVE_UNCONFIGURED"];
function kindOf(status: number, code: string | null): LabApiError {
  if (status === 403) return new LabApiError("DISABLED", code, status);
  if (status === 404) return new LabApiError("NOT_FOUND", code, status);
  if (status === 409) return new LabApiError("CONFLICT", code, status);
  if (status === 429) return new LabApiError("BUSY", code, status);
  if (status === 422 || status === 400 || status === 411 || status === 413 || status === 415) return new LabApiError("REJECTED", code, status);
  if (status === 503 && code && NOT_ACTIVE.includes(code)) return new LabApiError("NOT_ACTIVE", code, status);
  return new LabApiError("UNAVAILABLE", code, status);
}
async function send(path: string, opts: CallOptions): Promise<Response> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) throw new LabApiError("OFFLINE");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new DOMException("timeout", "TimeoutError")), opts.timeoutMs ?? 30000);
  const onAbort = () => controller.abort(opts.signal?.reason);
  opts.signal?.addEventListener("abort", onAbort, { once: true });
  try {
    return await fetch(`${BASE}${path}`, { method: opts.method ?? "GET", cache: "no-store", signal: controller.signal, headers: opts.method === "POST" || opts.body !== undefined ? { "Content-Type": "application/json" } : {}, body: opts.method === "POST" && opts.body === undefined ? "{}" :  opts.body === undefined ? undefined : JSON.stringify(opts.body) });
  } catch (error) {
    if (opts.signal?.aborted) throw new DOMException("aborted", "AbortError");                          // superseded by a newer request: the caller discards it
    if (controller.signal.reason instanceof DOMException && controller.signal.reason.name === "TimeoutError" || error instanceof DOMException && error.name === "TimeoutError") throw new LabApiError("TIMEOUT");
    throw new LabApiError("OFFLINE");
  } finally { clearTimeout(timer); opts.signal?.removeEventListener("abort", onAbort); }
}
async function errorOf(response: Response): Promise<LabApiError> {
  let body: unknown = null; try { body = await response.json(); } catch { body = null; }
  const code = (() => { try { return text(object(object(body).detail).code).slice(0, 60); } catch { return null; } })();
  return kindOf(response.status, code && /^[A-Z0-9_]+$/.test(code) ? code : null);
}
export async function call<T>(path: string, parse: (v: unknown) => T, opts: CallOptions = {}): Promise<T> {
  const response = await send(path, opts);
  if (!response.ok) throw await errorOf(response);
  let body: unknown; try { body = await response.json(); } catch { throw new LabApiError("INVALID_RESPONSE"); }
  try { return parse(body); } catch { throw new LabApiError("INVALID_RESPONSE"); }
}
const expPath = (id: string, tail = ""): string => { if (!EXP_ID.test(id)) throw new LabApiError("REJECTED", "INVALID_EXPERIMENT_ID"); return `/experiments/${id}${tail}`; };
export const getCapabilities = (signal?: AbortSignal) => call("/capabilities", parseCapabilities, { signal });
export const listExperiments = (signal?: AbortSignal) => call("/experiments", parseList, { signal });
export const getExperiment = async (id: string, signal?: AbortSignal) => call(expPath(id), parseExperiment, { signal });
export const getTrials = async (id: string, signal?: AbortSignal) => call(expPath(id, "/trials"), parseTrials, { signal });
export const registerExperiment = (spec: Spec, signal?: AbortSignal) => call("/experiments", parseExperiment, { method: "POST", body: spec, signal });
export const lockExperiment = async (id: string, signal?: AbortSignal) => call(expPath(id, "/lock"), parseExperiment, { method: "POST", body: {}, signal });
export const searchExperiment = async (id: string, signal?: AbortSignal) => call(expPath(id, "/search"), parseExperiment, { method: "POST", body: {}, signal, timeoutMs: 120000 });
/** The held-out test: the only body ever sent is the explicit single-use confirmation. */
export const runHeldOutTest = async (id: string, signal?: AbortSignal) => call(expPath(id, "/test"), parseExperiment, { method: "POST", body: { confirm_single_use: true }, signal, timeoutMs: 120000 });
export const reproduce = async (id: string, target: string, signal?: AbortSignal) => { if (!/^(TEST|t_[0-9a-f]{16})$/.test(target)) throw new LabApiError("REJECTED", "UNKNOWN_TARGET"); return call(expPath(id, "/reproduce"), parseReproduce, { method: "POST", body: { target }, signal, timeoutMs: 120000 }); };
export const compareExperiments = async (ids: string[], signal?: AbortSignal) => { if (ids.length < 2 || ids.length > 5 || new Set(ids).size !== ids.length) throw new LabApiError("REJECTED", "INVALID_EXPERIMENT_IDS"); ids.forEach(i => expPath(i)); return call("/compare", parseCompare, { method: "POST", body: { experiment_ids: ids }, signal }); };
export const validateSignal = (signal: Json, parameter_names: string[], abort?: AbortSignal) => call("/signals/validate", parseSignal, { method: "POST", body: { signal, parameter_names }, signal: abort });
export async function exportExperiment(id: string, format: "csv" | "json", signal?: AbortSignal): Promise<{ blob: Blob; filename: string }> {
  const response = await send(expPath(id, `/export?format=${format}`), { signal, timeoutMs: 60000 });
  if (!response.ok) throw await errorOf(response);
  const blob = await response.blob();
  if (blob.size > 20_000_000) throw new LabApiError("INVALID_RESPONSE");
  return { blob, filename: `${id}.${format}` };
}
