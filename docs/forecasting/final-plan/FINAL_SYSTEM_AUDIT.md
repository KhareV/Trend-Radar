# FINAL SYSTEM AUDIT — TrendRadar forecasting (19 Nov 2026)

Built from the actual repository, private research store and result files, not from summaries. Status labels: IMPLEMENTED, IMPLEMENTED_AND_TESTED, VALIDATED, RESEARCH_ONLY, PARTIALLY_IMPLEMENTED, NOT_IMPLEMENTED, DEFERRED, INVALIDATED, NOT_RUN, BLOCKED.

## 1. Architecture (as it is)
* One local product (`./trendradar start`, loopback only, one Mac). v1 pages run on verified v2 data; Forecasts page reads **allow-listed** research summaries from the private store (`TR_LONG_SUMMARY`, `TR_FORECAST_CURRENT`, `TR_SHADOW_JOURNAL`, `TR_HINDCAST_SUMMARY`).
* The only network entry of the product is `./trendradar refresh --yes-contact-yahoo` (`tools/personal/trendradar.py:cmd_refresh` → `refresh_scan.py`): app stopped, atomic new generation, last good kept on failure. Everything else that touches the network is a **separate manual script**: `history_backfill.py` (research store, full re-fetch because adjusted history shifts), `nse_delivery_backfill.py` (MTO), `nse_announcements_backfill.py` (announcements), and the journal (`shadow_run.py emit|score`) is a fourth manual step. **There is no single refresh lifecycle** — this is the infrastructure gap the plan closes.
* Research code: `backend/app/forecast/{longhist,longrun,panelfeat,panelfeat_sector,delivery,announce,nnprotocol,shadow,v1_asof,research,service}.py`; studies and runners in `tools/personal/`; pre-registrations `docs/forecasting/preregistration-long*.json` (v1…v8 + amendments, hash-frozen).
* Private data (`~/Library/Application Support/TrendRadar/private-data/research`, 479 MB, never committed): `history-max` (499 securities + ^NSEI/^CRSLDX, 2007-09→2026-11-18), `nse-mto` (~4,000 daily files), `nse-announcements` (499 securities, 513,279 records, complete history to 2026-11-19), `nn`, `v3…v8` results, `shadow` journal.

## 2. State matrix
| Capability | State | Evidence | Limitations | Required action |
|---|---|---|---|---|
| Frozen legacy_v1 ten-factor composite (default ranking) | IMPLEMENTED_AND_TESTED | as-of recomputation parity with the saved scan, corr 0.9998; RankIC 0.042 ALL / 0.037 PIT250, 2012-2026 | survivors only; weak and fading after 2023 (0.027 in 2023-25 ALL) | keep default; confirm prospectively |
| As-of walk-forward framework (matured labels only, embargo 1, stage locks, poison tests) | IMPLEMENTED_AND_TESTED | `StageLeak`, `test_nn_protocol`, `test_delivery`, `test_announce` (mutation-checked) | label overlap needs conservative p; about 12.6 independent H20 blocks per year (252 / 20; corrected 20 Nov 2026 from an earlier wrong figure of 3), about 193 over 2012-2026 | reuse unchanged |
| Ridge / ElasticNet / GBT / NN3 / ENSEMBLE (F18) | RESEARCH_ONLY | ENSEMBLE RankIC 0.058 ALL / 0.050 PIT250; uplift over v1 +0.015/+0.012 (p 0.04/0.08) | fades 2023+; survivorship signature (`log_traded_value`); not Holm-significant | keep as shadow candidate only |
| F22/F26/F30/F36 feature sets (sector, delivery, announcements) | RESEARCH_ONLY | ensemble 0.063 / 0.065 / 0.069 / 0.072 ALL; uplift over twin ≤ +0.014, Holm 1.0 | sector labels not point-in-time; delivery unadjusted; renamed symbols unmapped | F30/F36 ensemble as prospective shadow candidate; no new backtests |
| Neural: StockMixer-style, SM ablations, MASTER-style, GRU, DIVINE_STYLE (local re-implementations, torch+MPS) | INVALIDATED (as candidates) | RankIC 0.017–0.043 vs v1 0.042, all NOT_SUPPORTED, two profiles, 3 seeds | official code unlicensed so not used; MPS non-deterministic | close |
| Zero-shot Chronos-2 / TiRex-2 / TimesFM 2.5 / Kronos-small | INVALIDATED (as candidates) | no detectable advantage over v1; Kronos-small ≈ 0 | one config each, retrospective only | close |
| Final combination (ENSEMBLE+V1 equal weight) | RESEARCH_ONLY | pooled 2023+ uplift +0.0085 (p 0.27) ALL, +0.003 (p 0.59) PIT250 | not significant | shadow only |
| Announcement event study & negative-news flag | INVALIDATED (as tested) | all groups ≤ unconditional survivor drift (1.05%/20d); best Holm 0.072; flag ratio 1.09 CI 0.95–1.22 | crude lexicon; sparse early years; survivors | do not promote; keep data pipeline |
| Track B single-stock probability | INVALIDATED | calibration slope ~0.1 | — | stays UNAVAILABLE |
| Volatility / downside (risk) targets | NOT_RUN | never evaluated | — | Stage 2 (v9) |
| Prospective journal | PARTIALLY_IMPLEMENTED | hash-chained; code records ENSEMBLE, V1, COMBO_ENS_V1 | **18 records, 0 prospective, 0 outcomes**; origin 2026-11-17 flagged not strictly prospective; not wired to refresh | Stage 1 |
| Recurring refresh of announcements / MTO / history / journal | NOT_IMPLEMENTED | four manual scripts | live scan is from 2026-11-09, research prices to 2026-11-18 | Stage 1 |
| Point-in-time universe / delisted names / total-return benchmark | NOT_IMPLEMENTED / BLOCKED | 499 current survivors; price-index benchmarks | survivorship cannot be removed from existing prices | Stage 3 (quantify) |
| Forecast page labelling | IMPLEMENTED_AND_TESTED | research-only wording, claims inventory, 33 frontend gates | no freshness strip; no per-output status badge | Stage 1 |
| Hosted CI, re-review of repaired tree, human validation, P21 owner signature | NOT_RUN | — | — | owner / outside scope |

## 3. Validity audit
* **Survivorship:** all 499 securities exist today; the equal-weight survivor portfolio beats the index by a wide margin, so any absolute return or drift is contaminated. About half of the learned signal disappears without one liquidity feature. Conclusions about *relative* ranking are weakened, conclusions about absolute drift are void.
* **Overlap and dependence:** H20 labels overlap 19/20; HAC p-values were ~3× over-confident, so every reported p uses the worse of HAC and thinned non-overlap p.
* **Multiple testing:** Holm family 385; unfinished tests count as p=1. No result survives.
* **Contamination:** the 2023-01…2025-09 block was consumed once; the year after was seen. The extension and v4–v8 studies re-used consumed periods as development data (R-FC-10). **No confirmatory out-of-sample period exists**; only the journal can provide one.
* **Bugs found and repaired this cycle:** `rank_norm_cols` zero-filled a feature for all stocks if any stock lacked it (V56-D1; first sector run voided); date-only announcement stamps (V8-A1).

## 4. Strongest defensible evidence
Frozen v1 carries a small real ranking signal (RankIC ≈ 0.04 across 14 years; positive in most years) that is probably partly size/liquidity-related and fading. The learned ensemble's +0.01–0.015 is suggestive, not established. Nothing else has any evidence.

## 5. Preserve / abandon / finish
* **Preserve:** v1 default, as-of machinery, pre-registrations and amendments, results files, journal code, claims inventory, allow-list readers, all tests.
* **Abandon:** further neural/foundation-model tournaments, announcement event-category promotion, Track B probabilities, any profit framing.
* **Finish:** unified refresh lifecycle, announcement incremental sync, journal emission and maturation scoring, freshness labelling, risk-target study, membership-history quantification.

## 6. Unresolved risks
R-FC-10 (no confirmation), R-FC-11/13 (automated collection from nseindia.com; owner's residual terms risk), R-FC-12 (re-implementations, MPS non-determinism), Yahoo terms undocumented for automated collection (owner's risk), survivorship, no hosted CI.
