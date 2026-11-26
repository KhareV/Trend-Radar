/** Plain-language reasons for N/A values. Lookups are own-property only so a server-supplied key can never reach Object.prototype. */
export const REASONS: Record<string, string> = {
  PRICE_BASIS_UNDECLARED: "this generation does not declare the chart price basis",
  RAW_BASIS_ACTIONS_UNDECLARED: "raw prices without declared corporate-action coverage",
  RAW_BASIS_CORPORATE_ACTION_IN_WINDOW: "a split or bonus falls inside the window of unadjusted prices",
  IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED: "adjacent closes more than 5x apart in either direction (an unexplained jump or fall); not treated as a return",
  MISSING_SESSION_BAR: "a pinned session in the window has no bar; gaps are never bridged",
  INSUFFICIENT_HISTORY: "fewer pinned sessions than the window needs",
  NO_PINNED_BENCHMARK_SERIES: "no pinned benchmark series",
  INSUFFICIENT_ALIGNED_SAMPLES: "too few dates with both stock and benchmark returns",
  ZERO_VARIANCE: "a constant series has no defined correlation",
  ZERO_BENCHMARK_VARIANCE: "the benchmark's returns have zero variance (it did not move, or its return was constant); beta is undefined",
  ADJUSTED_PRICE_BASIS_TURNOVER_UNSUPPORTED: "close × volume is a traded value only on unadjusted prices",
  NOT_RECOVERED_IN_WINDOW: "the prior peak was not regained inside the window",
  LEGACY_FACTORS_NOT_EXPORTED: "factor rows were not exported for this generation",
  CANDIDATE_EVIDENCE_NOT_EXPORTED: "shadow-method evidence was not exported for this generation",
  CANDIDATE_EVIDENCE_REJECTED: "shadow-method evidence failed validation and is withheld",
  NO_PRIOR_GENERATION: "no earlier published generation exists to compare",
  CHART_ENDS_BEFORE_AS_OF_SESSION: "the chart ends before the generation session, so it is stale and not used as current",
  NO_CHART_BARS: "the generation has no chart bars for this listing",
  LATEST_SESSION_NOT_ALIGNED: "the newest session has no paired benchmark return",
  NO_UP_GAP_IN_WINDOW: "no positive opening gap occurred in the window",
  NO_DOWN_GAP_IN_WINDOW: "no negative opening gap occurred in the window",
  CORPORATE_ACTION_IN_VOLUME_WINDOW: "a declared split or bonus falls in the volume window; share counts are not assumed adjusted",
  CORPORATE_ACTION_BETWEEN_GENERATIONS: "a declared split or bonus falls between the two generations",
  BASELINE_RIGHTS_BLOCKED: "the comparison generation's data rights no longer permit its use",
  BASELINE_UNAVAILABLE: "the comparison generation could not be verified",
  ALIGNED_PINNED_SYNTHETIC_EVIDENCE: "listing and benchmark sessions are aligned on the pinned synthetic evidence",
  BELOW_MINIMUM_COVERAGE: "fewer eligible listings than the minimum coverage this statistic needs",
  BELOW_MINIMUM_SAMPLE: "fewer eligible observations than the minimum sample, so no rate is shown",
  BENCHMARK_RIGHTS_BLOCKED: "the benchmark data's rights do not permit its use",
  BENCHMARK_SESSION_GAP: "the benchmark's pinned session pair does not match the generation session and the one before it",
  BENCHMARK_SESSION_UNVERIFIED: "the benchmark's sessions could not be verified",
  CLOSE_NOT_OBSERVED: "no close was observed for a required session",
  INSUFFICIENT_LISTINGS: "too few listings to compute this",
  INVALID_BENCHMARK_EVIDENCE: "the benchmark evidence failed validation and is withheld",
  LAST_PRICE_DISAGREES_WITH_CHART_CLOSE: "the headline last price differs from the chart's last close",
  MA50_BREADTH_SUPPRESSED_OR_MISSING: "the 50-session-average breadth input is suppressed or missing",
  MISSING_OR_INVALID_INPUT: "an input is missing or invalid",
  NONFINITE_BENCHMARK_RETURN: "a benchmark return is not a finite number",
  MISSING_INPUT: "an input this calculation needs was missing",
  NONFINITE_RESULT: "the calculation produced a value that is not a finite number, so it is not shown",
  ZERO_VOLUME_BASELINE: "the volume baseline is zero, so a volume comparison is undefined",
  NOT_IN_PINNED_GENERATION: "the listing is not in the pinned generation",
  NO_COMMON_SESSIONS: "the listings share no common session in the window",
  NO_PINNED_BENCHMARK_EVIDENCE: "no benchmark evidence is pinned to this generation",
  NO_PINNED_CLASSIFICATION: "no sector classification is pinned to this generation",
  PINNED_CALENDAR_AND_CLASSIFICATION_UNAVAILABLE: "the pinned session calendar and sector classification are unavailable",
  SCAN_EXCLUSIONS_INCLUDED_IN_COVERAGE_DENOMINATOR: "listings the scan excluded are counted in the coverage denominator",
  SECTOR_CHANGES_SUPPRESSED_CLASSIFICATION_VINTAGE_MISMATCH: "sector changes are suppressed because the two classification vintages differ",
  SESSION_CALENDAR_UNVERIFIED: "the session calendar is unverified",
  SESSION_UNVERIFIED: "the session could not be verified",
  SOURCE_RIGHTS_EXPORT_NOT_AUTHORIZED: "the source rights do not authorise export",
  PUBLISHED_COMPOSITE_NOT_REPRODUCED: "the published composite does not reproduce from its factor rows",
  COMPOSITE_SCORE_MISSING: "no composite score was published for this listing, so nothing could be compared",
  HEADLINE_FACTOR_CONTRADICTION: "a published flag contradicts its own factor row",
  METHOD_CHANGED: "the method version differs, so scores are not compared",
  LISTING_NOT_IN_BASELINE: "the listing was not in the earlier generation",
  LEGACY_FACTORS_INCOMPLETE: "the ten legacy factor rows are not exactly the expected set, so the composite is not decomposed or compared",
  RULE_EVIDENCE_UNKNOWN: "no setup rule could be evaluated on both sides (price evidence is missing or stale)",
  RULE_EVIDENCE_UNKNOWN_FOR_SOME: "some rules could not be evaluated on both sides",
  EVIDENCE_NOT_EXPORTED: "one of the two generations did not export the needed evidence",
  PRICE_BASIS_OR_VINTAGE_MISMATCH: "the two generations do not share a declared price basis and adjustment vintage, so prices are not stitched",
};


export function own<T>(map: Record<string, T>, key: string): T | undefined { return Object.prototype.hasOwnProperty.call(map, key) ? map[key] : undefined; }
export const STAND_IN_NOTE = "50 for some factors, 0 for others; a 0 lowers the score";
/** A factor that is not VALID is counted by the frozen method as a fixed default. It is never called "neutral": for five of the ten factors the default is 0. */
export function legacyStateText(state: string, countedAs: string): string {
  if (state === "ABSENT") return "Not exported";
  if (countedAs === "OBSERVED") return "Valid · observed";
  return `${state.toLowerCase()} · default stand-in`;
}
export function why(code: string | null | undefined): string { return code ? own(REASONS, code) ?? code.toLowerCase().replaceAll("_", " ") : ""; }

const UNIT_LABELS: Record<string, string> = {
  fraction: "% (stored as a fraction)", "fraction (annualized)": "% per year (stored as a fraction)", "fraction of sessions": "% of sessions (stored as a fraction)",
};
/** Display label for a machine unit; unknown units pass through unchanged. */
export function unitLabel(unit: string): string { return own(UNIT_LABELS, unit) ?? unit; }

/** Truncate at a word boundary, never mid-word, with an ellipsis. */
export function clip(text: string, max = 120): string {
  if (text.length <= max) return text;
  const cut = text.slice(0, max), space = cut.lastIndexOf(" ");
  return `${(space > max * 0.5 ? cut.slice(0, space) : cut).trimEnd()}…`;
}
