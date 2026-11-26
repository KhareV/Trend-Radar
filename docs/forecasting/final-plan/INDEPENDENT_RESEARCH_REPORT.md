# INDEPENDENT RESEARCH REPORT (19 Nov 2026)

## 1. Method
Web searches (standard mode) on: out-of-sample decay of return predictors; machine-learning return prediction; Indian-market anomalies and announcement drift; foundation models for financial returns; backtest-overfitting corrections; point-in-time NSE index membership. Snippets only (no paywalled full texts read); where a figure came from an abstract or summary it is marked. External research is **information, not authority**.

## 2. Evidence ledger
| Idea | Class | What the evidence says | Transfer to our data |
|---|---|---|---|
| Published predictors decay out of sample | STRONG_EXTERNAL_EVIDENCE | McLean & Pontiff (J. Finance 2016, 97 predictors): returns ~26% lower out-of-sample (upper bound for data mining), ~58% lower post-publication; decay larger for price/volume-only predictors, high-liquidity stocks. https://ivey.uwo.ca/media/3775549/pontiff.pdf | Matches our fade after 2023 for price-only v1/ensemble. Expect shrinkage, plan for it. |
| ML (trees/NN) improves return prediction via nonlinear interactions; dominant signals momentum, liquidity, volatility | MIXED_EXTERNAL_EVIDENCE | Gu, Kelly, Xiu (RFS 2020): best with boosted trees/NN, Sharpe > 2 for portfolios on 30,000 US stocks over 60 years. https://www.nber.org/papers/w25398.pdf. A replication thesis found R² far lower. | US sample is ~100× ours (499 names, 14 yrs, survivors). Our GBT/NN did not beat linear; consistent with small-sample regime. |
| Zero-shot time-series foundation models for returns | WEAK_EXTERNAL_EVIDENCE (against) | Rahimikia et al. 2025 (94 countries): zero-shot daily excess returns underperform CatBoost/LightGBM; gains come from finance-specific pretraining. https://arxiv.org/abs/2511.18578. Mixed for volatility/spread targets (Marconi 2025, arXiv 2507.07296). | Agrees with our four zero-shot runs. Closes the direction for returns; leaves **volatility** as the one target where such models/baselines may add value. |
| Backtest overfitting inflates results; deflate by trials | STRONG_EXTERNAL_EVIDENCE | Bailey & López de Prado: Deflated Sharpe, PBO. https://papers.ssrn.com/abstract=2460551 , https://papers.ssrn.com/abstract=2326253 | Our Holm over 385 tests plus conservative overlapping-label p are the analogue. |
| Momentum in India | MIXED_EXTERNAL_EVIDENCE | Profits found in 1995–2008 NSE samples; NSE 500 2005–2016 study: value and momentum explained by risk models, size/volume anomalies faded, market more efficient (https://apcz.umk.pl/CJFA/article/download/65815/44768/216316). | Consistent with weak, fading v1. |
| Post-earnings-announcement drift in India | MIXED_EXTERNAL_EVIDENCE | Drift reported in smaller/less-liquid stocks and linked to insider trading (Krishnan & Rangan, NSE-IGIDR, 18,000 announcements 2008-14, https://nsearchives.nseindia.com/research/content/NSE-IGIDR-WP4-14-15.pdf); large caps look efficient (Gupta & Dhusia 2021). | Our RESULTS group had +1.17% vs 1.05% base: nothing detectable in large/liquid survivors. Surprise-based (not label-based) PEAD would need earnings numbers (XBRL), not tested. |
| Delivery-percentage as a predictor | UNTESTED externally | no paper found | Our F26/F30 uplift +0.01, not significant. |
| Historical NSE index membership | NOT_APPLICABLE_TO_OUR_DATA (partly) | No official point-in-time archive found; niftyindices publishes a press release per semi-annual review (https://niftyindices.com/Press_Release/ind_prs22082025.pdf); third-party notes say monthly lists existed 2013-2022 (https://tradingqna.com/t/where-can-i-find-historical-composition-of-nifty-indices/7163). | Reconstructable approximately; delisted-stock prices remain the blocker. |
| Conformal / quantile calibration | THEORETICAL for us | distribution-free intervals; needs exchangeability | Only relevant once any probabilistic output exists; none validated. |

## 3. Contradictory findings
GKX's large ML gains versus our null: explained by sample size and survivorship, not by evidence that ML is useless. Foundation-model optimism for volatility versus pessimism for returns: consistent with volatility's persistence.

## 4. Independent hypotheses (ranked; each with a falsifier)
| # | Hypothesis | Support | Contradiction | Falsifying experiment | Priority |
|---|---|---|---|---|---|
| H1 | **No out-of-sample evidence exists, so nothing can be called accurate**; infrastructure (not model) is the bottleneck | journal 18/0/0; consumed holdout | — | n/a (a fact); resolved only by ≥26 prospective origins | **P0** |
| H2 | Volatility/downside over 20 sessions is predictable well beyond naive (HAR-type persistence) | literature on realised-vol persistence; vol features exist | never tested here | v9: QLIKE vs naive/EWMA/HAR, conservative p, both universes; stop if not better than EWMA | **P1** |
| H3 | The residual return signal is largely size/liquidity/survivorship | half the signal vanishes without `log_traded_value` | PIT250 retains 0.05 | membership reconstruction + liquidity-neutralised ranking | P2 |
| H4 | Longer or shorter horizons carry more signal | untested beyond H5/H20/H60 | H60 not evaluable on short data | with 14 years H60 is evaluable; run only after H2 | P3 |
| H5 | More model complexity helps | GKX | 25 variants null | none (closed) | closed |
| H6 | Announcement text carries return information | PEAD literature | rule tags null | only with XBRL earnings surprise; not planned | P4 |
| H7 | There is no exploitable return signal beyond v1 in this data | all results | small positive uplift | prospective journal | resolved by P0 |

## 5. Unexplored opportunities
Earnings surprise from XBRL financial results (free, public); regime-conditional ranking; abstention (publish only when models agree); quantile/downside targets; calendar effects. Each needs its own registration; none is promised.
