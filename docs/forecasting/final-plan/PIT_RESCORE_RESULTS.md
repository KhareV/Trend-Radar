# Frozen models re-scored on the historical traded-universe panel (20 Nov 2026) — EXPLORATORY_HISTORICAL

Script `tools/personal/pit_rescore.py`; output `private-data/research/pit/pit-results.json`; audit `PIT_PANEL_AUDIT.md`. Frozen v1 and the frozen learners (settings of `frozen-choices.json`, **nothing retuned**) on the survivorship-reduced panel, as-of universes ALL (551 eligible per origin, median) and PIT250, 773 weekly origins 2012-01 to 2026-10, H20. **Grade: exploratory.** The learner settings were chosen on survivor data, 2023-2025 is exposed, and no pre-registered confirmation exists. Two bracket panels (residual big moves kept / neutralised, see the audit) and three terminal-haircut scenarios (0, -30%, -55%).

## Rank IC (mean per origin) and paired comparison against v1
| Universe | V1 | ENSEMBLE | RIDGE | GBT | NN3 | MOM12_1 |
|---|---|---|---|---|---|---|
| ALL | 0.0487 | 0.0894 | 0.0848 | 0.0849 | 0.0882 | 0.0513 |
| PIT250 | 0.0322 | 0.0655 | 0.0597 | 0.0624 | 0.0643 | 0.0368 |
Paired difference over v1 (effective independent origins 226-292; every test passed the size gate, worst empirical size 4.2-5.8% at nominal 5%): ENSEMBLE +0.041 (ALL, conservative-stack p 0.0007), +0.033 (PIT250, p 0.0065); RIDGE +0.036 / +0.028; GBT +0.036 / +0.030; NN3 +0.040 / +0.032; MOM12_1 +0.003 / +0.005 (not different from v1). These are larger than on the survivor panel (+0.015 / +0.012). They are uncorrected for the registered family (about 395 tests) and are NOT confirmatory.

## Executable long-only evaluation (₹5 lakh, 20 names, four overlapping H20 sleeves, entry at the next open, exact 20-session holds, integer shares, ADV cap 1%, sourced costs plus 10 bps assumed slippage per side)
Annualised net return, haircut 0% (residual big moves kept / neutralised): ALL: V1 +8.2% / +14.9%, ENSEMBLE +7.7% / +11.7%, MOM12_1 +11.1% / +17.4%, liquidity-only -4.0% / -2.6%, random 20 names -1.2% / +0.9%. PIT250: V1 +6.8% / +12.2%, ENSEMBLE +5.3% / +8.1%, MOM12_1 +7.7% / +12.3%, random -1.6% / +0.3%. A -55% haircut on names that stop trading lowers these by about 1.5-2 points.
Paired daily differences (block-bootstrap 95% interval, size-gated OK): V1 minus random +10.0 points a year [2.9, 18.7] (ALL, kept), ENSEMBLE minus random +8.0 [1.9, 15.2]; **ENSEMBLE minus V1 -2.0 [-10.6, +6.4] (ALL) and -2.9 [-11.2, +4.5] (PIT250): no executable advantage for the higher-IC ensemble**; MOM12_1 minus V1 +2.9 [-3.8, +9.2] (not different).
**Cost reading:** at this capital and name count the book is cost-dominated (V1: about ₹9 lakh of costs on a ₹5 lakh start over 14 years, 15,000 buys, turnover about 22x per year): the flat depository charge on roughly ₹6,000 positions and the 0.2% round-trip STT dominate. Sensitivity to capital (₹25 lakh, ₹1 crore), fewer names and lower turnover is **not run** and is the first thing to do before any executable conclusion.

## What this does and does not say
* The learned ensemble ranks better than v1 on a panel with delisted names, more strongly than on survivors: this argues against the idea that the earlier edge was only survivor-conditioned, but it is exploratory, uncorrected and untested out of sample.
* Higher rank correlation did not translate into a better executable top-20 portfolio at ₹5 lakh: the rank signal may live in the middle of the distribution, the top-20 may concentrate in illiquid names that the ADV cap and costs penalise, or capital is too small for the cost structure. Not diagnosed.
* Residual data defects (unadjusted splits, inconsistent dividend adjustment, unknown delisting payoffs) bracket the executable results by about 4-7 points a year (kept versus neutralised); no conclusion survives that bracket except the ordering versus random and liquidity-only picks.
* A units bug in my evaluator (adjusted versus raw position sizing) produced impossible returns (150%+) on the first real run and was fixed and tested before these numbers; stale bytecode briefly made a corrected test fail and was cleared.
Status: engineering of this pipeline complete for what is described; predictive validation: none; confirmation AWAITING_INDEPENDENT_OUTCOMES.

## Addendum (20 Nov 2026): capital, cost and concentration sensitivity, and a decile diagnostic
Tool `tools/personal/pit_sensitivity.py`, output `private-data/research/pit/pit-sensitivity.json` (same frozen scores, same simulator, both panel variants, haircut 0; EXPLORATORY_HISTORICAL; nothing retuned; random baseline = mean of 6 seeds, so the random comparisons are rougher than in the main table). Net annualised returns, "kept" / "neutralised" bracket, universe ALL:

| Configuration | V1 | ENSEMBLE | MOM12_1 | random | ENSEMBLE minus V1 (kept; 95% block interval) |
|---|---|---|---|---|---|
| ₹5 lakh, 20 names, weekly origins, 10 bp slippage | 8.2 / 14.9 | 7.7 / 11.7 | 11.1 / 17.4 | -1.3 / 1.0 | -2.0 [-10.6, +6.4] |
| ₹25 lakh | 9.3 / 16.1 | 10.0 / 13.6 | 12.3 / 18.3 | 1.7 / 3.3 | -0.9 [-9.4, +7.5] |
| ₹1 crore | 9.1 / 15.9 | 9.8 / 12.8 | 11.8 / 17.4 | 3.7 / 4.7 | -0.9 [-9.3, +7.4] |
| ₹25 lakh, 10 / 40 names | 9.5 / 16.6 ; 12.6 / 18.2 | 10.0 / 12.9 ; 10.4 / 13.6 | 12.7 / 18.5 ; 10.9 / 16.2 | | -1.3 ; -3.3 |
| ₹25 lakh, 10-session / 20-session origin spacing | 7.4 / 13.1 ; 4.6 / 9.0 | 8.1 / 11.0 ; 6.2 / 8.3 | 8.7 / 13.6 ; 6.8 / 11.0 | | -0.8 ; +0.4 |
| ₹25 lakh, slippage 0 / 5 / 25 bp | 11.7 / 10.4 / 5.7 | 12.5 / 11.3 / 6.4 | 14.8 / 13.6 / 8.6 | 4.6 / 3.7 / -1.3 | about -0.8 throughout |

PIT250 gives the same shape (ENSEMBLE minus V1 from -0.0 to -3.3 points a year kept, -1.5 to -5.6 neutralised; every interval includes zero).

Readings, all exploratory:
1. **The executable verdict does not depend on capital.** ₹25 lakh and ₹1 crore move V1 and ENSEMBLE by about 1 point; no configuration gives the ensemble a paired advantage over V1 whose interval excludes zero. The earlier "cost-dominated at ₹5 lakh" reading is partly right: ₹5 lakh loses roughly 1 point to the flat per-scrip charges and lot sizes, but turnover and slippage matter more (slippage 0 versus 25 bp is worth about 6 points; 20-session spacing cuts costs by about 40% but also cuts returns).
2. **Why higher IC did not give a better top-20.** Mean executable 20-session return by score decile (ALL, kept): V1 D1 +1.82%, D5 +0.81%, D10 -0.08%; ENSEMBLE D1 +1.46%, D5 +1.16%, D10 -0.70%; top-20 mean V1 +1.56%, ENSEMBLE +1.45%, MOM12_1 +1.89%. The ensemble's advantage in rank correlation lives in the middle of the cross-section (better ordering of deciles 3-8), not in the top deciles a 20-name portfolio buys. A long-only top-20 does not use that information. (Liquidity-only picks: the lowest-liquidity deciles earned more, +1.2% against +0.7%, which is where the size premium and the residual panel defects both live.)
3. **MOM12_1 (twelve-minus-one momentum) matches or beats the learned models and v1 in most configurations** (paired MOM12_1 minus V1 about +2 to +3 points ALL, interval [-4, +9]; about 0 to +1 PIT250): not distinguishable from v1. No complex model is justified over a simple momentum baseline on executable evidence.
4. v1 and the ensemble beat random picks by 5-14 points a year in most configurations (v1 minus random ALL ₹5 lakh: +10.2 [3.1, 18.8] kept, +13.7 [7.4, 21.9] neutralised; ENSEMBLE minus random PIT250 ₹5 lakh: +5.7 [0.0, 11.6]); with 20-session spacing v1's interval against random includes zero in the kept variant. These intervals are not corrected for the roughly 395 registered tests and sit inside the 4-7 point bracket of unresolved panel defects.
Status: executable sensitivity engineering complete; predictive validation none; confirmation AWAITING_INDEPENDENT_OUTCOMES.
