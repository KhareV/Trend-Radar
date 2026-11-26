# Independent review (two separately prompted, read-only subagents; neither implemented the code)

Reviewers: `tr-quant-auditor` (quantitative / leakage) and `tr-security-auditor` (security / rights / integrity). They are **model reviews**, not human or counsel reviews, and they are not an approval. A third round re-reviewing the repaired tree was **NOT_RUN**; the repairs below are covered by new tests and a mutation check only.

## Quantitative / leakage — PASS_WITH_RESIDUALS (no blocking finding)
Verified by experiment: poisoning every price/volume after each origin on the real panel changed no feature, training set or score of any model (0 mismatches); label timing, embargo, HAC arithmetic (hand vector), ridge/elastic-net algebra and cost arithmetic were correct.

| # | Finding | Repair |
|---|---|---|
| M1 MAJOR | Holm ran on HAC p-values that are ~3x oversized at n=12 (16% at nominal 5%); the displayed adjusted p 0.00098 for MOM63/H20 was not credible | Holm now uses max(HAC p, worst thinned p); adjusted p withheld below 6 blocks; Monte-Carlo size test added; old numbers declared superseded (amendment D5) |
| M2 MAJOR | simulation dropped a full period (`i+1+2h ≤ last`) | corrected to `i+1+h ≤ last`; periods 2 → 3; schedule test |
| M3 MAJOR | `_simulate` raised KeyError when a rebalance index was not a weekly origin (holiday) | `rebalance_schedule` snaps to real origins; test |
| M4 MAJOR | family bookkeeping (prereg said 30, run used 18; H60 and earlier same-data looks not counted; restricted window) | family = 45 with unevaluable and prior looks as p=1; restricted-window and MOM63 discrepancy (0.069 vs 0.018 earlier) disclosed (D6); test |
| M5 MINOR+ | cost asymmetry (EW gross; no exit costs; period returns gross of fees; negative cash) | exit costs charged, buys scaled to cash, period returns net, EW labelled gross |
| minors | tie-breaking by ticker order; thinning by count; None compression; fill filter on t+1 open; NaN period return treated as 0; hard-coded `_overall`; misleading `_realised`/`_window_return` docstrings; shuffle control global vs prereg; lag floor | average ranks; thinning by session distance; gaps raise; filter removed; unavailable returns counted; `_overall` derived from the locked-test flag; docstrings corrected; D3/D4 recorded |
Residuals kept (disclosed, not fixed): outcome windows with an overnight move above 35% are removed for every model; survivor bias direction; the Rs1 crore liquidity filter does not bind (499 of 499 pass) and the volume basis (adjusted vs unadjusted) is unverified; Track B penalty is effectively negligible; the hash chain proves post-hoc integrity only (no timestamps, one-pass run), not prospective pre-commitment; `hindcast-latest/summary.json` carries no generation id.

## Security / rights / integrity — PASS_WITH_RESIDUALS (no blocking finding)
Verified: no network or provider call in any new code; no new Yahoo request; aggregates-only summary file; copilot reads only `horizons` from the forecast status (hindcast never reaches the model); ledger edit/duplicate/reorder detected; prereg hash recomputes.

| # | Finding | Repair |
|---|---|---|
| 1 MAJOR | `_hindcast_summary` trusted any JSON with the right schema (NaN, deep nesting, extra keys such as tickers or "BUY" passed through) | rebuilt from an allow-list with type/length caps; rejects NaN/Infinity, symlinks, relative paths, foreign owners, >200 KB; catches every exception; cache keyed on file mtime; writer uses `allow_nan=False`; hostile-file test matrix |
| 2 MAJOR | "p = 0.00" displayed beside a section that says no skill | no p shown as adjusted below 6 blocks, banner "No skill is claimed", family wording corrected |
| 3 MAJOR | section crashed on schema-valid but incomplete summaries | server allow-list + client shape guard (`hindcastOk`) |
| 4 MAJOR | "cannot be silently rewritten" overstated (truncation or full recompute verifies) | `verify_ledger(expected_head, expected_count)`; heads recorded in the tracked `experiment-registry.json`; wording corrected here and in the specification |
| 5–6 | no race protection; global prereg hash trusted | `mkdir(exist_ok=False)`, flock + fsync; hash recomputed and run refuses without it |
| 7 | hindcast shown beside a demo profile / stale cache | env set for the `stocks` profile only; cache key includes file mtime |
| 9–11 | `--out` unconstrained; coverage CSV not ignored; `forecast_coverage.py` no main guard; `inf` trade value | `--out` must be inside `private-data/research`; data-coverage.* git-ignored; guard added; `isfinite` check |
Residuals kept: the analysis tools read the export directly without re-verifying the owner grant hash (aggregate-only output; local files; the route itself stays rights-gated); `forecast_coverage.py` provenance fields are literals for the 10 Nov scan.


## Long-history study (19 Nov 2026) — quantitative review: PASS_WITH_RESIDUALS (no blocking finding; no leakage found)
Verified by experiment: poisoning every value after session 3,500 changed no feature, eligibility, liquidity or as-of v1 value for earlier origins; stage enforcement and label maturity correct; independent pandas/scipy recomputation of RankIC at three origins matched the ledger to six decimals; v1 parity re-confirmed (correlation 0.9998); no re-run of the locked stage (one HEADER, 1,279 records).

| # | Finding | Repair / disposition |
|---|---|---|
| M1 MAJOR | the locked-period ranking signal and every portfolio number are survivorship-contaminated: universe = today's 499 survivors; about half of the Ridge's RankIC rides on `log_traded_value` (0.041 -> 0.021, p 0.02 -> 0.15 without it) | post-hoc ablation and block table added (`long_posthoc.py`, LONG_HISTORY_RESULTS.md); wording changed everywhere (page, reconciliation); status unchanged: NOT_SUPPORTED. Residual: needs historical membership/delisted names or a point-in-time liquidity-ranked universe |
| M2 MAJOR | the 'net equal-weight universe' benchmark was cost-artifacted (flat Rs15.34 DP fee on ~200 tiny trims): 75.7% vs 87.6% without it | corrected figures reported; clause (iv) amended and not used for the verdict; economics are not shown in the UI |
| M3 MAJOR | RANDOM_CONTROL was one lucky seed (95%; true mean 66% +/- 18%); ELASTICNET_SHUFFLED was all-zero for ~half the locked period | replaced by null DISTRIBUTIONS (200 random seeds, 30 shuffles); clause (ii) declared not meaningful as run |
| m1 | prereg hash was trusted, not recomputed; frozen file did not bind code or store; nothing blocked a locked re-run | hash recomputed on load; code and store-manifest digests stored in future frozen files; a second locked/exposed run into the same directory is refused (tests) |
| m2 | the two index files were re-fetched after the study (the new 18 Nov bar has no close, so the calendar is unchanged); per-stock hashes not stored in results; real sessions (18 Nov 2026, some 1 Jan dates) missing from the ^NSEI-based calendar | disclosed; digests now recorded going forward; the study is not bit-reproducible from the changed index files |
| m3 | the journal did not enforce 'latest completed session' and could label a late entry prospective | origin must be the last session; partial last bar refused; evidence grade SHADOW_ENTRY_KNOWN when written after the entry close; status counts only strictly prospective records; a ledger NOTE flags the first 18 records |
| m4-m6 | simulation realism (1 crore ADV floor, no price-band check, r=0 for a missing end open, gaps excluded from compounding); rare unadjusted corporate actions in labels (e.g. 4:1/5:1 splits recorded as no split; downward bias); one-sided p-values; prereg said 2003 but data start 2007-09; refits legitimately use matured locked labels | disclosed; p-values labelled one-sided in the tables |
Third-round re-review of the repaired tree: NOT_RUN.


## Extension study (19 Nov 2026) — quantitative review: PASS_WITH_RESIDUALS (no leakage; verdict holds)
Verified by experiment: poisoning all data after a 2022 origin leaves the PIT250 cohort, rank features, `ret_i`, `ohlcv_i` and eligibility identical; input windows end at the origin; all four score files align (103 origins, 0 NaN); an independent Spearman recomputation matches; stack weights use only pre-2023 origins (one overhang, repaired).
| # | Finding | Disposition |
|---|---|---|
| M1 | pooled +0.018 uplift includes the 2019-22 selection window; post-selection PIT250 uplift is +0.0006 | per-period table added; clause (iii) excludes the selection window; UI and handoff reworded |
| M2 | ALL and PIT250 are not independent: PIT250 = ALL for much of 2012-16; pool grows ~180 -> ~470 | cohort-size table added; narrative reworded as suggestive |
| M3 | overclaims: 'Kronos negative', 'none beats v1', 'genuine signal' | reworded (indistinguishable from zero; no detectable advantage, low power; positive in this survivor-only record) |
| m1 | Holm family omitted the first combination run (282, not 225) | corrected |
| m2-m7 | weak random null; refit every ~80 sessions on the 20-session grid; label overlap up to 5 sessions; validation rows were in-sample (now labelled); ablation removes one of several liquidity proxies; Kronos seed reuse; prices adjusted but volume raw | disclosed; combo.py stack fit now requires labels to end before the locked period (V3-D4); results not re-run (effect negligible) |
