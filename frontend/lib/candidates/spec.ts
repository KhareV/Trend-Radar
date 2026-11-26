/** Preregistration form model for P18. Pure functions: defaults are derived from the server's capability defaults, and the request is built from typed fields only. */
import type { Block, Json } from "./api";
export const FACTORS = ["rs_raw", "momentum_12_1", "high_proximity", "excess_return_63"] as const;
export interface Form {
  title: string; hypothesis: string; nullHypothesis: string; family: string; horizon: number; every: number; start: string; end: string; minCohort: number; features: string[];
  sectorZ: boolean; ridge: boolean; ridgeAlphas: string; regime: boolean; regimeAlphas: string; regimeLookbacks: string; budget: number; legacy: boolean; minTestDates: number; minMedianCohort: number; minMargin: number;
  mode: "EXPANDING" | "ROLLING"; train: number; validation: number; step: number; embargo: number; test: number; draws: number; seed: number; asOf: string;
  controlledObservation: boolean;
}
const DAY = 86_400_000;
const iso = (t: number) => new Date(t).toISOString().slice(0, 10);
/** Move by whole weekdays (a trading-calendar approximation): the window is "after the first 260 sessions, up to six sessions before the last". */
function addWeekdays(t: number, n: number): number { let d = t; const step = n < 0 ? -1 : 1; for (let left = Math.abs(n); left > 0;) { d += step * DAY; if (![0, 6].includes(new Date(d).getUTCDay())) left--; } return d; }
function weekdaysBetween(a: number, b: number): number { let n = 0; for (let d = a; d < b; d += DAY) if (![0, 6].includes(new Date(d).getUTCDay())) n++; return n; }
export function defaultForm(defaults: Block | null): Form | null {
  if (!defaults || typeof defaults.first_session !== "string" || typeof defaults.last_session !== "string" || typeof defaults.archive_as_of !== "string") return null;
  const first = Date.parse(`${defaults.first_session}T00:00:00Z`), last = Date.parse(`${defaults.last_session}T00:00:00Z`);
  if (!Number.isFinite(first) || !Number.isFinite(last) || last <= first) return null;
  const total = weekdaysBetween(first, last);
  return { title: "Synthetic sector-relative ranking candidates", hypothesis: "A robust sector-relative composite of price factors is more strongly rank-associated with next-week returns than a deterministic baseline.",
    nullHypothesis: "The ranking has no relation to next-week sector-relative returns.", family: "p18_ui_ranking", horizon: 5, every: 5, start: iso(addWeekdays(first, Math.min(260, Math.max(0, total - 160)))), end: iso(addWeekdays(last, -6)), minCohort: 6, features: [...FACTORS],
    sectorZ: true, ridge: true, ridgeAlphas: "0.1, 1", regime: false, regimeAlphas: "1", regimeLookbacks: "20", budget: 12, legacy: true, minTestDates: 24, minMedianCohort: 8, minMargin: 0.02, mode: "EXPANDING", train: 60, validation: 40, step: 40, embargo: 2, test: 300, draws: 40, seed: 11, asOf: defaults.archive_as_of, controlledObservation: false };
}
const nums = (s: string): number[] => s.split(",").map(x => x.trim()).filter(Boolean).map(Number);
export function buildSpec(f: Form, defaults: Block): Block {
  const candidates: Json[] = [];
  if (f.sectorZ) candidates.push({ candidate_id: "sector_z", method: "SECTOR_REL_ROBUST_Z" });
  if (f.ridge) candidates.push({ candidate_id: "ridge", method: "RIDGE_RANK", ridge_alphas: nums(f.ridgeAlphas) });
  if (f.regime) candidates.push({ candidate_id: "regime", method: "REGIME_RIDGE", ridge_alphas: nums(f.regimeAlphas), vol_lookbacks: nums(f.regimeLookbacks) });
  return { title: f.title, hypothesis: f.hypothesis, null_hypothesis: f.nullHypothesis, research_family: f.family, archive_as_of: f.asOf, universe_id: String(defaults.universe_id), benchmark_id: String(defaults.benchmark_id),
    target: { horizon_sessions: f.horizon, entry: "NEXT_OPEN", signal_cutoff_minutes_after_close: 60 }, cohort: { sector_policy: "SECTOR_RELATIVE", min_cohort_size: f.minCohort }, rebalance: { start_date: f.start, end_date: f.end, every_n_sessions: f.every },
    features: { names: f.features, clip_c: 3, missing_policy: "DROP_ROW" }, candidates, search_budget: f.budget, baseline: { deterministic: "EQUAL_WEIGHT_SECTOR_REL_RANK", legacy: f.legacy ? "LEGACY_V1_SAVED" : "NONE" },
    adoption: { min_test_dates: f.minTestDates, min_median_cohort: f.minMedianCohort, min_ic_margin: f.minMargin, require_legacy_comparison: f.legacy, observation_domain: f.controlledObservation ? "CONTROLLED_SYNTHETIC_STABLE_DIRECTION" : "UNVERIFIED" },
    split_plan: { mode: f.mode, train_sessions: f.train, validation_sessions: f.validation, step_sessions: f.step, embargo_sessions: f.embargo, test_sessions: f.test }, negative_control: { draws: f.draws, seed: f.seed } };
}

/** Client-side mirror of the server's hard limits, so a bad value produces a VISIBLE message (and opens the collapsed settings) instead of being silently blocked by the browser. The server still validates everything. */
export function formProblems(f: Form | null): string {
  if (!f) return "The form is not ready.";
  const int = (v: number, lo: number, hi: number) => Number.isInteger(v) && v >= lo && v <= hi;
  const rng = (v: number, lo: number, hi: number) => Number.isFinite(v) && v >= lo && v <= hi;
  const bad: string[] = [];
  if (f.title.trim().length < 3 || f.title.length > 120) bad.push("Title needs 3 to 120 characters");
  if (f.hypothesis.trim().length < 10 || f.nullHypothesis.trim().length < 10) bad.push("Hypothesis and null hypothesis need at least 10 characters");
  if (!/^[A-Za-z0-9_.:-]{1,64}$/.test(f.family)) bad.push("Research family must be 1 to 64 letters, digits or . _ : -");
  if (!int(f.horizon, 1, 60)) bad.push("Horizon must be a whole number from 1 to 60");
  if (!int(f.every, 1, 60)) bad.push("Rebalance step must be a whole number from 1 to 60");
  if (!f.start || !f.end || f.end <= f.start) bad.push("The rebalance end date must follow the start date");
  if (!int(f.minCohort, 3, 200)) bad.push("Minimum cohort size must be 3 to 200");
  if (f.features.length < 1) bad.push("Select at least one factor");
  if (!f.sectorZ && !f.ridge && !f.regime) bad.push("Select at least one candidate method");
  const list = (s: string) => s.split(",").map(x => x.trim()).filter(Boolean).map(Number);
  for (const [on, label, text] of [[f.ridge, "Ridge alphas", f.ridgeAlphas], [f.regime, "Regime alphas", f.regimeAlphas]] as const) if (on) { const v = list(text); if (!v.length || v.length > 6 || v.some(x => !rng(x, 1e-3, 1e3))) bad.push(`${label} need 1 to 6 numbers between 0.001 and 1000`); }
  if (f.regime) { const v = list(f.regimeLookbacks); if (!v.length || v.length > 3 || v.some(x => !int(x, 5, 120))) bad.push("Volatility lookbacks need 1 to 3 whole numbers from 5 to 120"); }
  if (!int(f.budget, 1, 24)) bad.push("Search budget must be 1 to 24");
  if (!int(f.minTestDates, 6, 500)) bad.push("Minimum test dates must be 6 to 500");
  if (!int(f.minMedianCohort, 5, 400)) bad.push("Minimum median cohort must be 5 to 400");
  if (!rng(f.minMargin, 0, 0.5)) bad.push("Minimum IC margin must be 0 to 0.5");
  if (!int(f.train, 10, 2000) || !int(f.validation, 5, 1000) || !int(f.step, 1, 1000) || !int(f.embargo, 0, 60) || !int(f.test, 10, 2000)) bad.push("Split plan values are out of range (train 10-2000, validation 5-1000, step 1-1000, embargo 0-60, test 10-2000)");
  if (!int(f.draws, 20, 200)) bad.push("Negative-control draws must be 20 to 200");
  if (!int(f.seed, 0, 2 ** 31 - 1)) bad.push("Control seed must be a whole number from 0 to 2147483647");
  return bad.length ? `Cannot register: ${bad.join("; ")}.` : "";
}
