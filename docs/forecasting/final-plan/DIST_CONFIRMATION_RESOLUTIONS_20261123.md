# DIST_RISK_v1 confirmation: dated resolutions and pinned implementation choices (23 Nov 2026)

This record sits beside the frozen contract `docs/forecasting/preregistration-confirm-dist-v1.json` (body sha256 `26667e7d…83adde5`). The contract itself is not edited. Everything below was recorded before any confirmation outcome existed: the live journal holds one issued origin (2026-11-20), no outcome ledger and no captured scoring vintage.

## Owner resolutions (23 Nov 2026, in the confirmation-repair session)

| # | Contract wording | Resolution | Implemented in |
|---|---|---|---|
| R1 | Criterion (3) states a "one-sided 95% upper confidence bound"; multiplicity assigns "Bonferroni 0.025 each" | **Report** both 95% bounds. **Decide** both claims at one-sided 0.025: non-inferiority needs the 97.5% upper bound of the relative deterioration below 1.0%; superiority needs the 97.5% lower bound of r at least +1.0%. The superiority MDE stays at 80% power, one-sided 5%, as written. | `distmetrics.CLAIM_ALPHA`, `REPORT_ALPHA`, `inference()` |
| R2 | "refit every 63 sessions per the study"; the study starts with no fit and anchors at its first successful issue | **The live cadence is anchored at the first eligible live issue** (origin 2026-11-20), which is a fresh fit at its own origin. No historical fit grid is imported. | `distshadow.fit_plan`, `LEGACY_SEED` |
| R3 | Criterion (5): "forecasted share of eligible stocks at least 0.95 at every counted origin and unresolved outcomes below 2%"; months for criterion (2) and drift | Forecasted share = stocks with a finite forecast from **all four** models / as-of eligible stocks, at every counted origin. Unresolved = pooled unresolved / pooled common-support stock-weeks, strictly below 2%. A counted origin belongs to the calendar month of its **origin date**; coverage within a month is pooled over its stock-weeks, for calibration and for drift. Drift exposes only the withdrawal state, separately from the sealed decision. | `distmetrics.decide`, `distconfirm.drift_state` |

## Owner instructions, second round (23 Nov 2026, later)

| # | Contract wording | Resolution | Implemented in |
|---|---|---|---|
| R4 | `counted_origins`: "one origin per ISO calendar week: the EARLIEST strictly prospective, non-excluded record of the week; midweek records are kept but do not count" | **Reconciliation, required by the owner before any manual midweek issue may be treated as countable.** The first reading, earliest *origin* of the week (the selector before this round), contradicts the second clause: a manual Monday–Thursday issue earlier than the Friday would count. Only one reading satisfies both clauses. A week's counted origin can only be its **scheduled weekly origin**: the last regular Monday–Friday session of the ISO week, the origin the weekly policy issues. "The earliest strictly prospective, non-excluded record" chooses among records for that origin (by construction there is at most one quartet per origin). Every other origin of the week is a midweek record: kept, listed in the endpoint's output as `midweek_not_counted`, never counted. The scheduled origin comes from the sessions in the price store once the week's scoring vintage exists; these show exchange holidays in any year, and weekend special sessions never count. Before that it comes from the exchange calendar. Consequences: a week whose scheduled issue is missing or excluded has no counted origin; an issue on a Saturday special session (for example 1 Feb 2025) is midweek. | `distconfirm.scheduled_origin`, `selection` |
| R5 | `drift_and_rollback`: "two consecutive calendar months have pooled 90% coverage outside [0.80, 0.97]" | Coverage is D_RISK's pooled 90% coverage on clean, four-model common-support stock-weeks of the counted origins, grouped by origin month. A month **qualifies** only when all three hold: (a) it has closed; (b) every counted origin in it has matured through t+21 or has a documented terminal status (an invalid counted week, whose reason is recorded); (c) it has at least 3 evaluable (matured, valid) counted origins. Two **adjacent** qualifying calendar months both outside the band trigger a sticky withdrawal. A month that does not qualify (missing, still open, incomplete or thin) breaks adjacency, so it can never bridge two breaches. | `distconfirm.drift_decision`, `drift_state`, `write_drift_state` |

### R4 amendment (23 Nov 2026, third round; owner instruction "fix the two calendar issues")

**The official exchange calendar alone decides a week's scheduled origin.** An official holiday Friday makes Thursday the scheduled origin. If Friday is a trading day under the calendar but its local price file is missing, the scheduled origin stays Friday. The absence is recorded as a **data gap** (`data_gaps` in the endpoint output), and the Thursday issue is midweek: never countable because of a missing file.

This replaces the earlier wording above, under which "the sessions in the price store decide once the week's vintage exists". That rule would have let a missing Friday file make Thursday countable.

The store's sessions are used only to detect a gap, and only from the dates in a captured vintage header, never from prices. Where the stored calendar does not cover the year, the weekday rule applies (source `WEEKDAY_RULE`). An unlisted holiday Friday then shows as a data gap and its week is not counted, the conservative direction.

**Operational consequence:** the holiday master must be synced for 2027 (`tools/personal/nse_calendar_sync.py`) before the first 2027 holiday week. 2027 contains counted weeks of the confirmation sample.

**The stock page uses the same session arithmetic** (`tradingcal.Calendar.planned_window`). The 2026-11-20 origin now shows entry 2026-11-23 and exit 2026-12-21, basis EXCHANGE_CALENDAR, holiday 2026-11-24. Before this change it showed a plain weekday estimate, "about 2026-12-18".

## Implementation choices pinned now (not owner resolutions; reviewable before 14 Jun 2027)

1. **Conservative stack on d_t.** The contract's "conservative stack interval" is computed as `inference.conservative_stack`: the maximum of the Newey–West(3), EWC, 8-block t and moving-block-bootstrap p-values. The block length is min(13, n // 4) origins (6 at n = 26, so the bootstrap keeps at least 4 blocks), with 2,000 resamples and seed 0. Bounds come from inverting that test; the stack p-value is monotone in a shift of the series.
2. **Size gate.** `inference.empirical_size(d, fast_p_max)` is computed under circular-block nulls of 13, 26 and 52 origins at nominal 0.05. The worst rejection rate must be at most 0.075, the promotion standard's `SIZE_LIMIT`. An unreliable size fails criterion (3) and blocks superiority.
3. **Effective origins for the MDE.** `inference.effective_n` uses Bartlett lags up to n // 4.
4. **Drift months.** *Superseded by owner instruction R5 above.* The first pinned choice evaluated a month as soon as it held 3 matured counted origins, even while the month was still open or one of its origins was still pending. A month could therefore look like a breach after three weeks and be inside the band once complete. R5's closure and completeness conditions remove that.
5. **Invalid counted week.** If the earliest eligible issue of an ISO week is incomplete or fails metadata or cadence verification, it stays counted, contributes no forecast, and therefore fails criterion (5). The contract's remedy is an exclusion NOTE recorded before any outcome exists, which removes the week so that the next eligible issue of that week counts.
6. **Scoring vintage.** The first capture is final. At the first scoring run after session t+21 exists for at least half the securities, the exchange-adjusted closes t−21..t+21 and the entry opens are stored under a content digest. A stock whose exit close arrives only later stays UNRESOLVED, as the contract requires for a missing exit.

## What the repair changed (code)

- **Issuance cadence.** `distshadow.fit_plan` decides ANCHOR, RETRY, REUSE or REFIT from issuance metadata only. The REUSE and RETRY modes keep parameters and standardised quantiles; features, eligibility and own-history quantiles update at each issue. Every record now carries `fit_origin_session`, `fit_age_sessions`, `refit_cadence_sessions` and `sessions_since_prior_fit`. An unverifiable fit is the abstention `FIT_PROVENANCE_UNVERIFIED`, never an off-cadence refit. The refresh step's note states `RANGE NOT ISSUED (...)` when that happens.
- **Confirmation endpoint.** `distconfirm` (selection, `capture_vintages`, `confirm`, `drift_state`, `write_drift_state`) and `distmetrics` (registered arithmetic and verdict) are new. The CLI adds `shadow_run.py confirm [--rehearsal]`. The `score` command captures vintages and writes `range-state.json`. `status` and `note` honour `--journal`.
- **No interim look.** `distshadow.status` returns counts only. The two performance fields it used to compute (`matured_relative_pinball_improvement_vs_hist`, `matured_cov90`) are gone; the stock-page service never used them.
- **Withdrawal.** The stock page hides the range and states why when `range-state.json` says WITHDRAWN.

Evidence, verdicts and commands: `TrendRadar_DIST_RISK_v1_Confirmation_Repair_Memo_2026-11-23.md` (owner research folder) and `FINAL_FORECASTING_HANDOFF.md` §25, item 6 note.
