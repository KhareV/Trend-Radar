# Validation standards, power analysis and acceptance contract for a small-panel Indian equity forecasting model (TrendRadar)

Conventions used below. "Cited" means a source I opened (PDF text extracted) or a search result that said so; secondary-only items are marked (secondary). "Computed" means my own arithmetic or Monte Carlo from stated assumptions (scripts were run in the session scratchpad; they are not repository files). Anything from background knowledge that I could not source is listed under Gaps, not asserted as cited fact. Today is 2026-11-20.

Project facts taken from the brief (not independently verified): weekly origins, H20 labels (about 4 weeks, so neighbouring labels overlap 15/20), about 773 weekly origins 2012-2026, per-origin cross-sectional RankIC SD 0.10-0.20, typical mean IC 0.04-0.07, conservative p = max(HAC p, worst thinned non-overlap p), Holm over a family of 393, 2023-25 block consumed, prospective journal started 2026-11-19 with no matured outcome. I read the existing `FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md` (Levels 0-5; Level 3 = at least 26 matured weekly H20 origins, one-sided conservative p < 0.05 after Holm, uplift over incumbent >= 0.01 RankIC, calibration slope in [0.7, 1.3]).

IMPORTANT FLAG ON A BRIEF PREMISE: "about 3 independent 20-session blocks per year" does not match arithmetic. 252 sessions / 20 = 12.6 non-overlapping 20-session blocks per year. 773 weekly origins / 4 = about 193 non-overlapping blocks over 14.9 years. If the project's "3 per year" came from a different horizon (H60 = 4.2 per year) or from a regime-persistence discount, that discount should be stated explicitly; the power numbers below use 12.6/yr as the information ceiling and show a persistence-adjusted variant. All "years" figures divide blocks by 12.6.

---

## (a) What evidence level is needed: multiple testing and backtest overfitting

### Takeaway
Retrospective significance is not enough: the multiple-testing literature argues for t >= 3 as a floor for newly mined signals, deflates Sharpe ratios for the number of trials, and shows the large majority of published anomalies shrink or fail on replication and out of sample. For a 393-test pre-registered family the correct move is to separate the selection stage (pay for all trials with a deflation or a dependence-aware stepdown) from the confirmation stage (fresh, frozen, untouched data paying only for the candidates carried forward).

### Cited Findings
- Harvey-Liu-Zhu catalogue 316 factors; their multiple-testing framework (allowing correlated tests and missing data) concludes a newly discovered factor "needs to clear a much higher hurdle, with a t-ratio greater than 3.0"; they say most claimed findings in financial economics are likely false. — [Harvey, Liu, Zhu, NBER w20592 (RFS 2016)](https://www.nber.org/papers/w20592.pdf)
- Same paper: Bonferroni benchmark t rises from 1.96 to 3.78 by 2012 (p = 0.02%) and 4.00 by 2032; Holm-implied t "always fall below Bonferroni t-ratios" but "tracks Bonferroni closely"; BHY (FDR) benchmarks are lower and non-monotonic; and they say a factor derived from first principles could face a lower hurdle than a purely empirical one, but 2.0 is "no longer appropriate". — [same, NBER w20592](https://www.nber.org/papers/w20592.pdf)
- Hou-Xue-Zhang replicate 447 anomalies with microcaps alleviated (NYSE breakpoints, value-weighted): 286 (64%) are insignificant at 5%; imposing t >= 3 raises insignificant to 380 (85%); of 161 significant, the q-factor model leaves 115 alphas insignificant (150 with t < 3). — [Hou, Xue, Zhang, NBER w23394](https://www.nber.org/system/files/working_papers/w23394/w23394.pdf)
- McLean-Pontiff, 97 cross-sectional predictors: portfolio returns are 26% lower out of sample and 58% lower post-publication; they treat the 26% out-of-sample decline as an upper bound on data-mining effects and attribute 32 points (58% - 26%) to publication-informed trading; post-publication decline is larger for predictors with higher in-sample returns. — [McLean & Pontiff, JF forthcoming version](https://counterpointfunds.com/wp-content/uploads/2017/07/PredictabilityMcleanPontiff.pdf)
- Bailey-López de Prado Deflated Sharpe Ratio (DSR) corrects for selection bias under multiple testing and non-normality; the expected maximum Sharpe over N independent trials is approximated using the Euler-Mascheroni constant gamma (about 0.5772), the standard-normal quantile function and e: E[max SR] ~ sqrt(V[SR_n]) * ((1-gamma) Z^-1[1-1/N] + gamma Z^-1[1-1/(N e)]); Appendix 3 handles non-independent trials (effective N). The symbols were garbled in text extraction, so the displayed formula is my reading of the paper's structure plus the standard published form; verify against the PDF before coding. — [Bailey & López de Prado, "The Deflated Sharpe Ratio", JPM 2014](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)
- Probabilistic Sharpe Ratio and Minimum Track Record Length (MinTRL): PSR(c) = Phi((SR_hat - c) / sqrt((1 - skew*SR_hat + (kurt-1)*SR_hat^2/4)/T)); MinTRL(c) = (1 - skew*SR_hat + (kurt-1)*SR_hat^2/4) * (z_{1-alpha}/(SR_hat - c))^2 (the original adds a "+1"); kurtosis is raw (3 for normal); variance formula from Opdyke (2007) and Mertens (2002). — (secondary) [Portfolio Optimizer summary](https://portfoliooptimizer.io/blog/the-probabilistic-sharpe-ratio-bias-adjustment-confidence-intervals-hypothesis-testing-and-minimum-track-record-length/), primary reference Bailey & López de Prado (2012), "The Sharpe Ratio Efficient Frontier", Journal of Risk 15(2) (not opened)
- Romano-Wolf stepwise procedure controls familywise error and, by capturing the joint dependence of the test statistics via resampling, is more powerful than single-step alternatives; it extends White's Bootstrap Reality Check. — [Romano & Wolf, Econometrica 2005 (working paper)](https://econ-papers.upf.edu/papers/712.pdf)
- Hansen's SPA is described (secondary only) as more powerful and less sensitive to poor/irrelevant alternatives than White's Reality Check; Barras-Scaillet-Wermers is cited as an FDR-based approach in fund evaluation. — (secondary) [Corradi & Distaso chapter](https://text.www2.warwick.ac.uk/fac/soc/economics/staff/academic/corradi/research/chaptercorradi-distaso.pdf)
- Arian, Norouzi Mobarekeh and Seco (Knowledge-Based Systems 2024): in a synthetic controlled environment CPCV had lower Probability of Backtest Overfitting and better DSR statistic than traditional methods; walk-forward had "more temporal variability and weaker stationarity" and was worst at preventing false discoveries. Abstract-level only; I did not read the paper. A blog-sourced figure that CPCV needs 20-50 combinations vs 6 walk-forward folds is not from the paper. — (secondary) [bohrium listing](https://bohrium.dp.tech/paper/arxiv/324dfd175c19894198c6e870b5d6427eec1a3ff441baa75b0dbd5e856e73e5f8)
- Purged CV description (embargo/purging concept) — (secondary) [Wikipedia: Purged cross-validation](https://en.wikipedia.org/wiki/Purged_cross-validation)

### Inferences
- Holm vs Romano-Wolf: Holm uses only marginal p-values and is valid under any dependence, so with 393 highly dependent variants of one signal family it is very conservative; HLZ's own results say Holm is barely better than Bonferroni. Romano-Wolf's dependence-aware stepdown (computed on a date-block bootstrap of the whole family) would recover power while keeping FWER control. Recommended: report Holm as the floor and RW stepdown as the primary selection-stage statistic; do not demand RW and Holm both pass unless the owner wants maximum conservatism.
- Effective number of tests: because variants are strongly correlated, the effective N for the DSR (Appendix 3 route) is much less than 393. Compute it from the eigenvalues or clustering of the candidates' return/IC series, pre-register the method, and report DSR at both N=393 and N_eff.
- A single worst-case Holm cutoff at 393 is one-sided z = 3.658 (alpha = 0.05/393 = 1.27e-4; computed). HLZ t = 3 is z = 3.00 (one-sided p = 0.00135). Both are far above 1.645.
- Design rule (my recommendation, not a quoted rule): multiplicity correction is a property of the data used for selection. Fresh prospective data used once, on candidates frozen in advance, needs correction only for the number of candidates carried into it (e.g. Holm over 1-3), not 393. This is the logic behind the freeze-then-confirm structure; it is consistent with the DSR and HLZ treatment of selection bias but I did not find a source that states it as a rule.
- Walk-forward vs CPCV: walk-forward gives one path and high variance; CPCV gives a distribution of OOS paths and enables PBO/DSR, but with overlapping 20-day labels it still needs purging (drop training samples whose label window overlaps the test fold) plus an embargo; with weekly origins and H20 the purge is >= 4 weekly origins either side (computed from 20 sessions = 4 weeks) and a conservative embargo of >= 1 further H. Because the 2023-25 block is consumed, CPCV on pre-2023 data is selection-stage evidence only.
- Expected decay: a prior of 26% shrinkage (upper bound of data-mining effect) to 58% (post-publication, a regime that does not apply to an unpublished private model but does apply to widely known factors such as momentum) should be applied to any retrospective IC when sizing prospective power. IC 0.04 shrunk by 26% is about 0.03.

### Gaps
- I did not open the Bailey-López de Prado PBO paper (downloaded; not read), the Hansen SPA paper, Barras-Scaillet-Wermers, or the Arian et al. paper full text; their specifics above are abstract- or secondary-level.
- No source found that gives a DSR-type deflation specifically for a family of correlated ML variants other than Bailey-López de Prado Appendix 3 (not read in detail).

---

## (c) How to infer correctly from panel data: overlap, HAC, clustering, predictive-ability tests

### Takeaway
Thousands of stock-origin rows are not independent: the unit of independent information is the date (block), and for H20 with weekly origins the long-run variance of the IC series is about 4x the naive iid variance, so weekly origins carry about the same information as monthly non-overlapping ones. Conventional Newey-West with small lags over-rejects; use a few-block t-test (Ibragimov-Müller) or fixed-b/EWC inference, and treat the conservative p as max of several robust methods.

### Cited Findings
- Lazarus-Lewis-Stock-Watson: using a larger-than-usual truncation parameter with Kiefer-Vogelsang fixed-b critical values "can substantially reduce size distortions, at only a modest cost in (size-adjusted) power". They recommend S = 1.3 T^(1/2) with nonstandard fixed-b critical values for Newey-West, or, for single restrictions, the equal-weighted cosine (EWC) test with nu = 0.4 T^(2/3) cosines, whose fixed-b critical values are Student-t with nu degrees of freedom. — [Lazarus, Lewis, Stock, Watson, JBES 2018](https://discovery.ucl.ac.uk/10160486/1/har_JBES_v8.pdf)
- Their Monte Carlo (T = 200, Gaussian AR(1) regressor and error, nominal 5%, persistence 0.3 / 0.5 / 0.7): NW with S = 0.75 T^(1/3) and normal critical values rejects 8.8% / 11.4% / 18.0% (null not imposed); NW with S = 1.3 T^(1/2) and fixed-b 6.7% / 7.9% / 10.8%; EWC nu = 0.4 T^(2/3) 6.2% / 7.1% / 9.7%. — same source
- Ibragimov-Müller (JBES 2010): split data into a few groups, estimate in each, run an ordinary t-test on the group estimates; valid if group estimators are asymptotically independent, unbiased and Gaussian with possibly different variances; applies to time series, panel and clustered data. Their later work covers few heterogeneous clusters. Cluster-robust standard errors can mislead when the number of clusters G is small. — [Imperial College record of Ibragimov & Müller 2010](https://spiral.imperial.ac.uk/entities/publication/651db680-95fd-4163-b596-ae55ddef49aa); few clusters: [Ibragimov & Müller, REStat 2016](https://econpapers.repec.org/RePEc:tpr:restat:v:98:y:2016:i:1:p:83-96)
- Giacomini-White (Econometrica 2006): out-of-sample tests of (conditional) predictive ability, allowing misspecification, for nested and non-nested models. — [Econometric Society page](https://econometricsociety.org/publications/econometrica/2006/11/01/tests-conditional-predictive-ability)
- Clark-West: approximately normal tests for equal predictive accuracy in nested models via an adjusted MSE difference. — [NBER t0326](https://www.nber.org/papers/t0326) (published as Clark & West 2007 per a secondary source; journal citation not confirmed)

### Inferences (with computed numbers)

Information content of overlapping weekly origins (computed). Weekly origins, H = 4 weeks, IC innovations independent across non-overlapping windows: autocorrelation of the weekly IC series at lag k is 1 - k/4 for k = 1..3, i.e. 0.75, 0.50, 0.25. Long-run variance factor = 1 + 2(0.75 + 0.50 + 0.25) = 4. So N weekly origins have effective sample N/4 = number of non-overlapping 20-session blocks. 773 weekly origins give about 193 blocks; 26 weekly origins give about 6.5.

Monte Carlo of test size and power (my own simulation, 3,000 reps per cell, one-sided nominal 5%, IC series = 4-week moving average of iid weekly shocks, SD 0.15; "slow share" = fraction of variance from a mean-zero AR(1) with weekly phi = 0.97 standing in for regime persistence of the IC; this is a toy model and its slow component is an assumption, not an estimate from TrendRadar data):

| T (weekly origins) | slow share | NW L=3 | NW L=4 | NW L=8 | EWC nu=0.4T^(2/3), t_nu | thinned non-overlap, worst of 4 offsets | Ibragimov-Müller q=8 (q=4 if T<100) |
|---|---|---|---|---|---|---|---|
| 773 | 0 | 8.1% | 7.4% | 6.2% | 4.7% | 3.8% | 4.5% |
| 773 | 0.5 | 32.4% | 31.1% | 26.4% | 17.8% | 28.8% | 8.7% |
| 104 | 0 | 10.7% | 9.8% | 9.5% | 5.8% | 3.3% | 6.0% |
| 104 | 0.5 | 32.9% | 31.7% | 29.1% | 24.5% | 27.8% | 23.6% |
| 26 | 0 | 13.8% | 13.8% | 15.2% | 6.3% | 1.3% | 6.1% |
| 26 | 0.5 | 37.3% | 36.9% | 36.3% | 30.3% | 26.4% | 29.0% |

Reading: (i) with no persistence beyond the overlap, plain NW at the "obvious" lag over-rejects (7-15%), fixed-b/EWC and few-block t-tests are close to nominal, and thinning is conservative; (ii) if the IC has regime-like persistence (slow share), NW and even the thinned rule are badly oversized (26-32% at T = 773) because thinning only removes the mechanical overlap, not regime persistence; Ibragimov-Müller on 8 contiguous blocks stays near 9% at T = 773 but is oversized when the blocks are shorter than the persistence (T = 104 or 26). Power at T = 773, mu = 0.05, SD 0.15: about 99% for all methods; at mu = 0.03: NW 91-92%, EWC 86%, thinned 85%, IM8 80%; at T = 104, mu = 0.05: 49-65% depending on method. The project's "max(HAC, worst thinned)" is therefore reasonable for mechanical overlap but does not protect against slow regime persistence; add an Ibragimov-Müller or fixed-b test on contiguous calendar blocks (e.g. calendar years, 12-14 blocks), and report the IC by year.

Practical inference recipe (recommendation, with the sources above):
1. Unit = origin date; compute the cross-sectional rank IC per origin (this already removes the common market factor; do not pool stock-date rows).
2. Primary test: mean IC over non-overlapping monthly origins (or all weekly origins with EWC/fixed-b, nu = 0.4 T^(2/3), t_nu critical values), one-sided.
3. Robustness: Ibragimov-Müller t-test on q = 8-14 contiguous blocks (calendar years); date-block (stationary/moving-block) bootstrap for the IC mean and for the family (also used for Romano-Wolf).
4. Report the conservative p = max over (1)-(3); keep the thinned p as one input but not the only guard.
5. For model-vs-incumbent: paired IC difference per origin (same machinery); Diebold-Mariano / Giacomini-White apply to loss differentials; Clark-West only when the model nests the incumbent (v1 is a hand-built score and the learned models are not nested in it, so Giacomini-White/DM on the loss or IC differential is the correct family; Clark-West is not appropriate unless a nested linear structure is documented).

### Gaps
- Fama-MacBeth, Hansen-Hodrick, Richardson-Smith, Driscoll-Kraay, Diebold-Mariano and stationary-bootstrap primary papers were not retrieved in this session; the guidance on them is background knowledge, not cited.
- No TrendRadar-specific estimate of IC persistence beyond overlap was available to me; the slow share in the simulation is illustrative. The owner's data should supply the autocorrelogram of the monthly IC series.

---

## (b) Power analysis and how long a prospective track record must be

### Takeaway
With a per-origin IC SD of 0.10-0.20, confirming a true mean IC of 0.02-0.03 needs decades of independent monthly origins; 0.05 needs about 2-8 years unadjusted and 6-26 years at a Holm-393 cutoff. The existing Level 3 rule (26 weekly origins, about 6.5 independent blocks) has roughly 19-21% power for a true IC of 0.05 and cannot confirm anything below about 0.15; it can only reject gross failure.

### Cited Findings
- Sequential/anytime-valid testing: e-values give "betting interpretation" tests with p-value/e-value calibrators; the Ramdas-Wang monograph (v6, Sept 2025) covers validity, efficiency and sequential e-processes (table of contents read; mechanics below are standard results I derived, see Inferences). — [Ramdas & Wang, Hypothesis Testing with E-values, arXiv 2410.23614](https://arxiv.org/pdf/2410.23614)
- Adaptive conformal inference: no exchangeability assumption; for the online update alpha_{t+1} = alpha_t + gamma(alpha - err_t) the miscoverage frequency satisfies |(1/T) sum err_t - alpha| <= (max{alpha_1, 1 - alpha_1} + gamma)/(T gamma) for every T, regardless of the data-generating process (Proposition 4.1). This is a long-run average coverage guarantee, not conditional or per-regime coverage. — [Gibbs & Candès, arXiv 2106.00170](https://arxiv.org/pdf/2106.00170)
- The prior Level-3 rule requires 26 matured weekly H20 origins (about 7 months elapsed) — [repository standard](/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/docs/forecasting/final-plan/FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md)

### Inferences (all computed)

Formula. For a one-sided test of H0: mean IC <= 0 with N independent origins, per-origin IC SD sigma, true mean mu:
N = ((z_alpha + z_beta) * sigma / mu)^2, MDE = (z_alpha + z_beta) * sigma / sqrt(N).
z_beta(80%) = 0.842. z_alpha: 1.645 (one-sided 0.05); 3.658 (Bonferroni/Holm worst case 0.05/393); 2.807 (M_eff = 20); 3.000 (HLZ t = 3). With block-level AR(1) autocorrelation rho, multiply N by (1+rho)/(1-rho) (rho = 0.2 gives x1.5). For overlapping weekly origins multiply N by 4 to get the number of weekly origins, but information is the same.

Required number of independent monthly (non-overlapping 20-session) origins N, with years = N/12.6 (normal approximation; true small-N t power is slightly lower):

| alpha treatment | per-origin SD | mu = 0.02 | mu = 0.03 | mu = 0.05 |
|---|---|---|---|---|
| one-sided 0.05 | 0.10 | 155 (12.3 y) | 69 (5.5 y) | 25 (2.0 y) |
| one-sided 0.05 | 0.15 | 348 (27.6 y) | 155 (12.3 y) | 56 (4.4 y) |
| one-sided 0.05 | 0.20 | 618 (49.1 y) | 275 (21.8 y) | 99 (7.9 y) |
| Holm-393 worst case (z = 3.658) | 0.10 | 506 (40 y) | 225 (17.9 y) | 81 (6.4 y) |
| Holm-393 worst case | 0.15 | 1,139 (90 y) | 506 (40 y) | 182 (14.5 y) |
| Holm-393 worst case | 0.20 | 2,024 (161 y) | 900 (71 y) | 324 (25.7 y) |
| M_eff = 20 (z = 2.807) | 0.15 | 749 (59 y) | 333 (26 y) | 120 (9.5 y) |
| HLZ t = 3 | 0.15 | 830 (66 y) | 369 (29 y) | 133 (10.5 y) |

With block-level AR(1) rho = 0.2 (one-sided 0.05, SD 0.15): 522 / 232 / 83 blocks for mu = 0.02 / 0.03 / 0.05; Holm-393: 1,708 / 759 / 273.

Weekly overlapping vs monthly: to reach N = 56 independent blocks you need 56 monthly origins (4.4 years) or about 224 weekly origins in the same 4.4 years. Weekly sampling does not shorten the calendar time; it only smooths the estimate. A weekly-origin t-statistic computed without the factor-4 correction overstates evidence by about 2x in t (sqrt 4).

Minimum detectable true mean IC (80% power) by effective independent blocks, SD 0.10 / 0.15 / 0.20:

| independent blocks (elapsed) | one-sided 0.05 | Holm-393 worst case |
|---|---|---|
| 6.5 (26 weekly origins, Level 3; about 6.5 months) | 0.098 / 0.146 / 0.195 | 0.176 / 0.265 / 0.353 |
| 12.6 (1 y) | 0.070 / 0.105 / 0.140 | 0.127 / 0.190 / 0.254 |
| 25 (2 y) | 0.050 / 0.075 / 0.099 | 0.090 / 0.135 / 0.180 |
| 38 (3 y) | 0.040 / 0.061 / 0.081 | 0.073 / 0.109 / 0.146 |
| 63 (5 y) | 0.031 / 0.047 / 0.063 | 0.057 / 0.085 / 0.113 |
| 126 (10 y) | 0.022 / 0.033 / 0.044 | 0.040 / 0.060 / 0.080 |
| 193 (the 14-year retrospective) | 0.018 / 0.027 / 0.036 | 0.032 / 0.049 / 0.065 |

Power of the existing Level-3 window (SD 0.15, one-sided 0.05, t-distribution): N_eff = 6.5: mu = 0.03 -> 12%, mu = 0.05 -> 19%; N_eff = 12.6: 16% / 30%; N_eff = 26: 26% / 50%; N_eff = 50: 40% / 75%. Reading: the "26 weekly origins" gate is a falsification screen, not a confirmation test. Passing it with one-sided p < 0.05 after Holm would need an observed IC far above the retrospective 0.04-0.07 (about 0.15+ at SD 0.15), which is itself a red flag for leakage or luck.

Retrospective sanity check: 193 blocks at SD 0.15 gives SE 0.0108, so IC 0.04 has z = 3.7 (unadjusted). This is borderline against the Holm-393 z = 3.658 and below it after any realistic HAC inflation, consistent with the project's "not Holm-significant" findings; the 80%-power MDE at Holm-393 is 0.049, so 14 years can only confirm IC of about 0.05 or larger at that bar.

Uplift over the incumbent (paired). SD of the IC difference = SD * sqrt(2(1 - r)) for model-vs-incumbent IC correlation r: with SD 0.15, r = 0.5 / 0.8 / 0.9 / 0.95 -> 0.150 / 0.095 / 0.067 / 0.047. Blocks needed (one-sided 0.05 / Holm-393):
- uplift 0.01: SD_diff 0.05 -> 155 / 506; 0.07 -> 303 / 992; 0.10 -> 618 / 2,024.
- uplift 0.02: SD_diff 0.05 -> 39 / 127; 0.07 -> 76 / 248; 0.10 -> 155 / 506.
So the Level-3 requirement of "uplift >= 0.01 RankIC with p < 0.05 after Holm" needs about 155-2,000 independent blocks (12-160 years); it is unverifiable prospectively. An uplift margin should be a practical-significance threshold on the point estimate and confidence bound, not a power-based hurdle.

Prospective-length planning by target true effect (design alpha = 0.05/3, one-sided, z = 2.128, power 80%, so z_alpha + z_beta = 2.97; SD 0.15 -> 0.10): mu = 0.05: 79 -> 35 blocks (6.3 y -> 2.8 y); mu = 0.04: 124 -> 55 (9.8 y -> 4.4 y); mu = 0.03: 220 -> 98 (17.5 y -> 7.8 y). Plan on mu being the shrunk value (retrospective 0.04 x (1 - 0.26) about 0.03 per McLean-Pontiff's upper-bound data-mining decline).

Sequential evidence (e-process; Ville's inequality). For bounded scaled observations X_t = IC_t / c in [-1, 1] with H0: E[X_t | past] <= 0, the betting process E_n = prod(1 + lambda_t X_t) with predictable lambda_t in [0, 1] is a nonnegative supermartingale; reject when E_n >= 1/alpha at any time, which controls the type-I error under optional stopping (standard result; the monograph above covers the framework, I did not verify this exact construction against it). Under a fixed true mean mu and SD sigma, near-optimal betting grows log E_n at about mu^2/(2 sigma^2) per observation, so the expected number of observations to reach 1/alpha is about N* = 2 sigma^2 ln(1/alpha) / mu^2 (my derivation, an approximation). Computed: alpha = 0.05: 54 blocks for (sigma 0.15, mu 0.05), 150 for mu 0.03, 337 for mu 0.02, 24 for (sigma 0.10, mu 0.05); alpha = 0.05/393: 161, 448, 1,009, 72. These expected stopping times are comparable to fixed-sample N at 80% power (56 / 155 / 348 and 182 / 506 / 1,139), so sequential testing buys the right to look at every origin without peeking inflation, not a shorter track record. Use only matured, non-overlapping (one per 20 sessions) origins, or process observations in maturity order with the conditional-mean H0 stated carefully; with weekly overlapping labels the "no information leakage across adjacent origins" requirement of a martingale is violated.

Volatility forecast (QLIKE). Same formula with d_t = QLIKE_incumbent(t) - QLIKE_new(t) (cross-sectional mean per origin), Delta = true mean improvement, sd_d = SD of d_t: N = ((z_alpha + z_beta) * sd_d / Delta)^2. I have no sourced sd_d for TrendRadar's loss differential, so the table is parameterised (sd_d values are assumptions to be replaced by the owner's measured SD; the table is in "N per Delta/sd_d" form):

| Delta | sd_d = 0.05 | 0.10 | 0.20 | 0.40 |
|---|---|---|---|---|
| 0.02 (one-sided 0.05 / Holm-393) | 39 / 127 | 154 / 506 | 617 / 2,024 | 2,470 / 8,098 |
| 0.03 | 17 / 56 | 69 / 225 | 274 / 900 | 1,098 / 3,599 |

Rule of thumb: N = 6.17 (sd_d/Delta)^2 for 80% power at one-sided 0.05 (20.3 (sd_d/Delta)^2 at Holm-393). Loss differentials are heavy-tailed around volatility spikes, so use a date-block bootstrap or a Giacomini-White/DM test with fixed-b inference; do not rely on the normal formula for small N.

Calibration slope (probabilistic forecasts). Logistic recalibration y ~ logit(p) with slope b: se(b) about 1/sqrt(n * pbar(1-pbar) * Var(s)), s = the forecast logit (Fisher information for the slope; standard). For outperformance probabilities near 0.5 (pbar(1-pbar) = 0.25): SD(s) = 0.1 -> n = 17,800 for se 0.15 and 40,000 for se 0.10; SD(s) = 0.2 -> 4,444 and 10,000; SD(s) = 0.4 -> 1,111 and 2,500. To detect b = 0.7 vs 1.0 at 80% power one-sided 0.05 needs se = 0.30 / 2.486 = 0.121: n = 27,500 / 6,900 / 1,700 for SD(s) = 0.1 / 0.2 / 0.4. If 500 stocks were independent, 4,444 observations is 8.9 months; because outcomes at one origin are cross-sectionally dependent (common sector/market shocks, even after relative-to-median labels), the true effective n is smaller, so divide the count by an unknown design effect; the Level-3 band "slope in [0.7, 1.3]" cannot be verified (the confidence interval will be wider than the band) with a few hundred to a few thousand independent stock outcomes. Weak signals (SD of forecast logit about 0.1-0.2 is typical when IC is 0.04) make the slope hard to estimate; pre-register the primary calibration statistic as Brier/log-score skill vs the base rate with a date-block bootstrap, and report the slope as a diagnostic with its CI.

### Gaps
- The true per-origin IC SD of the realised monthly IC series, its autocorrelation, and the cross-sectional design effect for calibration were not available to me; all tables are conditional on the stated SD grid.
- I did not find a source that gives a power calculation specifically for IC time series with overlap; the factor-4 and N formulas are textbook normal-theory derivations, verified here by Monte Carlo only for the null size/power in the table above.
- Always-valid inference for overlapping forecast evaluation (e.g. Choe-Ramdas, Henzi-Ziegel sequential forecast comparison) was not retrieved; I did not verify those papers.

---

## (d) Economic usefulness in India: effect-size translation, costs, shorting, capacity

### Takeaway
At the official 2026 delivery-trade rates, statutory and exchange charges are about 22 bps for a round trip (STT 20 bps dominates); with a monthly replacement of 30-50% of a long-only top-quintile book and an assumed 20-40 bps round-trip spread plus impact, the breakeven gross IC is about 0.01-0.03. Anything described as "net alpha" must therefore show a lower confidence bound above zero net of a measured spread/impact cost, which is currently unmeasured.

### Cited Findings (Indian cost parameters; current rates)
- NSE cash-market transaction charge: Rs 306.99 per crore of traded value each side plus Rs 0.01 IPFT = Rs 307 per crore each side (0.00307%), effective 1 March 2026 (circular NSE/FA/73061, 27 Feb 2026; the revision kept total member outflow unchanged and rolled back the IPFT increase; previous Rs 297 + 10). Equity futures: Rs 182.99 + 0.01 = Rs 183 per crore each side; options Rs 3,552.99 + 0.01 = Rs 3,553 per crore of premium each side. — [NSE circular NSE/FA/73061](https://nsearchives.nseindia.com/content/circulars/FA73061.pdf)
- STT (Finance Act 2026, effective 1 April 2026): delivery purchase 0.1% (buyer) and delivery sale 0.1% (seller), no change; sale of equity otherwise than by delivery 0.025%; futures sale raised 0.02% -> 0.05%; option sale 0.10% -> 0.15%; option exercised 0.125% -> 0.15%. — [NSE circular NSE/FATAX/73524, 31 Mar 2026](https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf)
- Broker-published pass-through for equity delivery (reflects the above): brokerage zero at that broker; STT 0.1% buy and sell; NSE transaction 0.00307%; GST 18% on (brokerage + SEBI charges + transaction charges); SEBI charges Rs 10 per crore; stamp 0.015% (Rs 1,500 per crore) on the buy side; DP charge Rs 15.34 per scrip on sells (flat). Official SEBI-fee and stamp-duty notifications were NOT opened; these three items rest on this broker page (secondary). — [Zerodha charges](https://zerodha.com/charges)
- SEBI short-selling framework (circular of 5 Jan 2024): short selling is permitted for all investor classes but naked short selling is prohibited (mandatory delivery at settlement); cash-market short positions beyond the day need securities lending and borrowing (SLB), available only for SLB-eligible stocks, through approved intermediaries; institutions may not square off intraday. Press summaries differ on details; the SEBI text should be read before any statement. — (secondary) [Business World](https://businessworld.in/article/sebi-regulates-short-selling-trades-prohibits-naked-short-selling-504909); [KS&K note](https://ksandk.com/newsletter/sebi-permits-short-selling-for-all-fo-stocks-included/)
- NSE defines impact cost as the percentage by which the execution price is worse than the ideal price (mid of best bid/offer) for a given order size; it varies with size and time. Current per-stock values were not found. — [NSE impact cost page](https://www.nseindia.com/products-services/indices-impact-cost)
- Novy-Marx-Velikov: transaction costs reduce profitability and significance of anomalies, especially high-turnover ones; most anomalies with one-sided monthly turnover below 50% "continue to generate statistically significant net spreads, at least when designed to mitigate transaction costs", few with higher turnover do; a buy/hold spread is the most effective simple mitigation; equal-weighted results are "misleading" because they are more expensive to trade. — [Novy-Marx & Velikov, NBER w20721](https://www.nber.org/system/files/working_papers/w20721/w20721.pdf)
- Fundamental law with constraints: IR = IC x TC x sqrt(N); TC (transfer coefficient) is the correlation between portfolio weights and the manager's best return estimates; a 50% annual turnover cap gives TC 0.73 and no-shorting plus cap-neutrality 0.3 in the authors' example; realised performance is "a fraction (0.3 to 0.8)" of the original law's prediction. — (secondary) [IDEAS record, Clarke, de Silva, Thorley FAJ 2002](https://ideas.repec.org/a/taf/ufajxx/v58y2002i5p48-66.html) and [Institutional Investor summary](https://www.institutionalinvestor.com/article/2btgijdgl1kk3akuoutc0/home/the-cost-of-constraint)
- Survivorship / delisting: Shumway (JF 1997) shows delisting returns are missing for many performance-related delists and the omitted returns are large; a later study (Shumway-Warther 1999) estimates a corrected delisting return of -55% for missing performance-related Nasdaq delistings; a citing paper reports a mean performance delisting return of about -38%. — (secondary) [IDEAS, Shumway 1997](https://ideas.repec.org/a/bla/jfinan/v52y1997i1p327-40.html); [IDEAS, Shumway & Warther 1999](https://ideas.repec.org/a/bla/jfinan/v54y1999i6p2361-2379.html)

### Inferences (computed)

Statutory + exchange cost, NSE delivery, per side (bps = 1e-4): buy = STT 10 + exchange 0.307 + SEBI 0.010 + GST 0.057 + stamp 1.5 = 11.87 bps; sell = STT 10 + 0.307 + 0.010 + 0.057 = 10.37 bps; round trip = 22.25 bps (brokerage zero assumed; other brokers charge more; DP Rs 15.34 per sell = 1.5 bps of a Rs 1 lakh position, 0.31 bps of Rs 5 lakh, 0.15 bps of Rs 10 lakh). Annual drag at 100% one-way monthly replacement is 12 x 22.25 bps = 2.7%; at 50% 1.3%; at 30% 0.8%. These exclude spread and impact, which dominate for mid/small caps and are not sourced here.

Translating IC to portfolio return (derivation, standard normal-score arithmetic): expected excess return of the top 20% (long-only vs equal-weight universe) per period ~ IC x E[z | top quintile] x sigma_xs, with E[z | top 20%] = phi(0.842)/0.2 = 1.40 (top 10%: 1.75); a top-minus-bottom quintile spread is IC x 2.80 x sigma_xs. sigma_xs (cross-sectional SD of 20-session returns of the universe) is not sourced here; 8-12% is an assumption to be replaced by the owner's measurement. Example: IC 0.03 / 0.05 at sigma_xs 10% gives gross long-only excess of 0.42% / 0.70% per month (5.0% / 8.4% per year), before costs and before the transfer coefficient (0.3-0.8 per Clarke et al.), and before the 26-58% decay haircut.

Breakeven gross IC = tau x RT / (1.40 x sigma_xs), tau = monthly one-way replacement fraction, RT = round-trip all-in cost (explicit 22.25 bps + assumed extra spread/impact):

| extra spread+impact RT | tau | sigma_xs 8% | 10% | 12% | annual drag |
|---|---|---|---|---|---|
| 0 bps | 0.3 / 0.5 / 1.0 | 0.006 / 0.010 / 0.020 | 0.005 / 0.008 / 0.016 | 0.004 / 0.007 / 0.013 | 0.8% / 1.3% / 2.7% |
| 20 bps | 0.3 / 0.5 / 1.0 | 0.011 / 0.019 / 0.038 | 0.009 / 0.015 / 0.030 | 0.008 / 0.013 / 0.025 | 1.5% / 2.5% / 5.1% |
| 40 bps | 0.3 / 0.5 / 1.0 | 0.017 / 0.028 / 0.056 | 0.013 / 0.022 / 0.044 | 0.011 / 0.019 / 0.037 | 2.2% / 3.7% / 7.5% |
| 80 bps | 0.3 / 0.5 / 1.0 | 0.027 / 0.046 / 0.091 | 0.022 / 0.037 / 0.073 | 0.018 / 0.030 / 0.061 | 3.7% / 6.1% / 12.3% |

Interpretation: with 30-50% monthly replacement the breakeven gross IC is about 0.01-0.03 for explicit-plus-modest-friction cases, so a true IC of 0.04-0.05 can survive costs in expectation, but at 100% monthly turnover or 80 bps RT spread/impact (small, illiquid names) the breakeven is 0.06-0.09, above the observed IC. Because the lower confidence bound of IC (SE about 0.011 over 14 years at SD 0.15) and the 26-58% decay both matter, the safer acceptance criterion is: lower one-sided 95% bound of net long-only excess > 0 after a pre-registered turnover/spread/impact model, evaluated on prospective and PIT-liquid data. Any "long-short" claim requires SLB-eligible names or F&O (STT on futures sale 0.05% from April 2026; exchange charge Rs 183 per crore each side) and a separate study.

IC to annual information ratio (approximation): if the per-origin IC SD is the dominant risk, annual IR of a spread portfolio is about (mu/sigma) x sqrt(12): mu/sigma = 0.02/0.15, 0.03/0.15, 0.05/0.15, 0.04/0.20, 0.05/0.10 -> 0.46, 0.69, 1.15, 0.69, 1.73 gross. The textbook law with breadth = 500 stocks x 12 months would give IR = 0.05 x sqrt(6,000) = 3.9, which is not credible because independent bets are far fewer than 6,000 (cross-sectional correlation, finite portfolio noise, transfer coefficient); use the empirical monthly-spread series, not the breadth formula, for any IR claim.

Survivorship bounds (recommendation built on the sources): (1) quantify exposure: share of the panel that is current constituents vs delisted/suspended/merged names (not recoverable from the data here); (2) bracketing sensitivity: re-run the primary statistic after imputing delisting returns for the missing delisted names at a pre-registered grid (0%, -30%, -55% following the Shumway and Shumway-Warther range) with an assumed delisting rate (grid, e.g. 1-5% a year), reporting the IC and the net alpha under each; (3) liquidity/size neutralisation: report IC within size terciles and within PIT liquid top-250/150 (the project already finds the effect roughly halves without the liquidity feature, which is exactly the contaminated-signal pattern that item (3) tests); (4) require the signal to survive when the liquidity feature is dropped or orthogonalised. Spread and impact for Indian mid/small caps: measure from the owner's own NSE order-book/impact-cost data; I did not find a citable published figure.

### Gaps
- Official primary sources for SEBI turnover fee (Rs 10/crore), stamp duty (0.015%) and GST on charges were not opened; Zerodha's published page is used and is secondary. DP charges, brokerage and exchange transaction charges differ by broker/depository.
- No Indian bid-ask / impact-cost estimates for small and mid caps retrieved; sigma_xs, turnover and spread assumptions in the tables are user-replaceable parameters, not sourced facts.
- Not retrieved: Frazzini-Israel-Moskowitz trading-cost paper, AQR cost papers, Grinold & Kahn text; the Novy-Marx-Velikov figures above are the qualitative conclusions only (the numerical haircut tables were not extracted).
- The SEBI short-selling circular text and the current SLB-eligible list were not read; the brief's statement that there is "no practical shorting of cash equities" is consistent with the SLB/eligibility constraints in the secondary sources but I did not confirm it from the SEBI primary text; the secondary sources say retail short selling is permitted in principle, with no naked shorting.

---

## (e) Proper scoring, calibration and conformal intervals

### Takeaway
Judge probabilistic forecasts with proper scores (Brier, log, CRPS, pinball) against a base-rate or incumbent reference, test calibration with the slope/intercept logistic recalibration plus reliability diagrams with bootstrap bands, and treat conformal guarantees as long-run marginal averages that need adaptive variants under distribution shift.

### Cited Findings
- Conformal prediction gives distribution-free finite-sample marginal coverage under exchangeability; the Angelopoulos-Bates tutorial covers extensions to distribution shift, time series, conformalized quantile regression and group-balanced coverage, and checking coverage. — [Angelopoulos & Bates, arXiv 2107.07511](https://arxiv.org/pdf/2107.07511)
- ACI: coverage over long time intervals is guaranteed without exchangeability via a one-parameter online update (bound above); the guarantee averages over time and says nothing about conditional coverage given a regime or stock. — [Gibbs & Candès, arXiv 2106.00170](https://arxiv.org/pdf/2106.00170)
- Brier/log/CRPS/pinball properness, calibration-slope tests, Platt/isotonic pitfalls: no primary source was retrieved in this session.

### Inferences
- "Probability of outperforming" calibration needs: (a) a fixed outcome definition (relative to the cross-sectional median or an index, net of nothing); (b) enough independent outcomes (see calibration-slope n above, thousands, with cross-sectional dependence making the effective n smaller); (c) evaluation on frozen forecasts; (d) a recalibration map fitted only on data before the evaluation window and frozen, because isotonic/Platt maps refit on the evaluation window absorb the miscalibration being tested.
- Because the model's signal is weak (IC 0.04), honest outperformance probabilities will sit in about 0.48-0.56; a slope near 1 is nearly impossible to distinguish from 0 at plausible sample sizes. Prefer reporting proper-score skill against the base rate with a date-block bootstrap CI and show the CI rather than gating on the slope band.
- Quantile/interval forecasts: pinball loss and empirical coverage by calendar-year; ACI keeps average coverage near target in the long run but intervals widen and narrow after shocks; verify coverage separately in high- and low-volatility months.

### Gaps
- Primary references (Gneiting-Raftery, Gneiting-Balabdaoui-Raftery, Niculescu-Mizil-Caruana on isotonic/Platt, Cox 1958 calibration) were not retrieved; statements above are background knowledge and are not cited.

---

## (f) Leakage taxonomy and audit checklist for panel ML

### Takeaway
No primary source was retrieved on leakage taxonomy; the checklist below is my synthesis from general practice and from the purging/embargo principle above, and each check is executable on the repository's own pipeline.

### Cited Findings
- Purging and embargo as the remedy for overlapping-label leakage in cross-validation: (secondary) [Wikipedia: Purged cross-validation](https://en.wikipedia.org/wiki/Purged_cross-validation); the Arian et al. comparison finds CPCV (which uses purging) better at controlling overfitting than walk-forward in simulation: (secondary) [bohrium listing](https://bohrium.dp.tech/paper/arxiv/324dfd175c19894198c6e870b5d6427eec1a3ff441baa75b0dbd5e856e73e5f8)
- The project's own review found its signal contaminated by survivorship (about half the effect disappears without one liquidity feature) — from the brief, not independently verified.

### Inferences (checklist; recommendation)
Leakage classes and an automated test for each (all can be written as pytest cases with synthetic data):
1. Label leakage / overlap: purge training rows whose label window [t, t+20 sessions] overlaps any test label window, plus an embargo of at least one horizon; test: train on dates >= t - 4 weeks then confirm no train label window touches the test window.
2. Preprocessing leakage: scalers, winsorisation bounds, rank transforms, feature selection, imputation fitted only on the training fold; test: fit-on-train-only vs fit-on-all, IC difference should be about zero; if fit-on-all raises OOS IC, the pipeline leaks.
3. Hyperparameter / model-selection leakage: tuning on the confirmation period; test: log every evaluation of the confirmation block; the consumed 2023-25 block must have a recorded count of looks; DSR must be computed with the actual number of trials.
4. Feature-availability timing: each feature stamped with the time it became known (vendor release or close of day t, trade at t+1); test: shift features forward by one session (should lower IC, not raise it) and by two sessions; "time-shift" test; test that no feature uses the close of the label's start date unless trading at that close.
5. Universe leakage: membership defined by survival/liquidity as of the end of sample; test: recompute universe point-in-time and compare IC (the project already runs PIT250/150).
6. Adjusted-price leakage: back-adjusted prices embed future corporate actions in past levels (changes returns scale around splits/dividends); test: compute features from as-of unadjusted prices plus an as-of adjustment factor series and compare features row-by-row; test that returns spanning corporate-action dates are masked or properly adjusted.
7. Vendor revisions: data downloaded later than the as-of date may be revised; test: compare repeated downloads (the manifest sha256 already helps), flag drift in historical rows.
8. Cross-sectional normalisation leakage: z-scores computed across all dates; test: compute per origin using only same-date cross-section and past history.
9. Placebo tests: (a) shuffle labels within date (IC about 0, p distribution uniform); (b) random score (IC about 0); (c) poison test: inject a feature equal to the future 20-session return and require the audit harness to flag it (a harness that fails to detect it is broken); (d) lead-lag placebo: the signal's IC against labels at t-20 sessions (past returns) should be absent unless it is a momentum feature.
10. Re-run the frozen model from source hash and confirm exact reproduction of every prospective prediction (hash-chain).

### Gaps
- No primary-source leakage taxonomy was retrieved.

---

## (g) Prospective validation, pre-registration, model updates

### Takeaway
A prospective record only counts if hash-written before labels exist; freeze the model and its hash for the confirmation window, evaluate on non-overlapping matured origins with an e-process or fixed-sample test pre-specified, and treat model updates as a new candidate that restarts the clock.

### Cited Findings
- Sequential monitoring is possible without p-hacking through e-values/e-processes (betting interpretation, calibrators). — [Ramdas & Wang, arXiv 2410.23614](https://arxiv.org/pdf/2410.23614)
- ACI shows an online recalibration scheme with a worst-case long-run coverage guarantee, which is relevant to any rolling recalibration that happens during the record. — [Gibbs & Candès](https://arxiv.org/pdf/2106.00170)
- Pre-registration / registered-reports practice in finance, forward-testing and paper-trading protocols: no primary source retrieved.

### Inferences
- Peeking: with fixed-sample p-values, a pre-declared single analysis date is required; interim looks are allowed only through an e-process or an alpha-spending plan declared in advance.
- Updates during the record: freeze the model (code hash, data-pipeline hash, training cutoff) for the whole window; any retrain or feature change creates a new candidate with a new registered hash and a fresh clock (or an explicit "rolling" protocol where the retraining rule is itself the frozen model, evaluated on all origins produced by the rule). Mixing frozen and rolling outcomes in a single test invalidates it.
- First record: the journal has 24 ranking + 4 risk records at one origin (origin 2026-11-19); their first outcomes mature about 20 sessions later (mid-December 2026); with weekly emission and 4 weeks of overlap, only every fourth origin is independent, so the first independent evidence block arrives monthly, not weekly.
- The journal's 18 earlier records are flagged NOT strictly prospective (origin 2026-11-17, per the repository notes) and must not count towards the e-process.

### Gaps
- Pre-registration practice in finance, shadow-trading protocols, and Grünwald-specific safe-testing papers were not retrieved.

---

## Acceptance contract template (derived from the above; thresholds are recommendations with computed justification, not sourced rules)

### Takeaway
Define validation as a tiered evidence ladder with explicit power statements: a short prospective window can falsify but not confirm, and "validated" requires both a pre-specified effect size in IC and net-of-cost economics with a confidence bound; no claim of "highly accurate" is supported at IC 0.03-0.07 regardless of window length.

### Cited Findings
(Sources used for each clause are given in-line in the sections above; this section contains no new facts.)

### Inferences (the contract)

1. Hypothesis and metric. One primary confirmatory hypothesis per model, fixed before the window: H0: mean cross-sectional rank IC at H20 (one origin per 20 sessions, non-overlapping, evaluated net of nothing) <= 0; H1: mean IC >= delta_min. Secondary (not gating): incumbent uplift on the same IC series (paired), QLIKE improvement vs EWMA and HAR for risk, proper-score skill vs base rate for probabilities.
2. Minimum effect size. delta_min = 0.03 (justification: breakeven IC about 0.01-0.03 at 30-50% monthly replacement and 20-40 bps extra friction in the cost table, retrospective 0.04 shrunk by 26% = about 0.03 per McLean-Pontiff). Gating statement: lower one-sided 95% bound of IC > 0 and point estimate >= 0.03.
3. Power and window. Report ex ante power and MDE tables (above). At SD 0.15 and design alpha 0.05/3: 80% power for IC 0.05 needs 79 blocks (6.3 years); for 0.04, 124 (9.8 years); for 0.03, 220 (17.5 years). At SD 0.10: 2.8 / 4.4 / 7.8 years. State the achieved power at each stage; do not describe an underpowered window as "validated".
4. Multiplicity. Selection stage on pre-confirmation data: Romano-Wolf stepdown over the 393 family with a date-block bootstrap, Holm as the floor, DSR at N and N_eff, require HLZ-style t >= 3 for the primary selection statistic (z = 3.0 one-sided p 0.00135; Holm-393 worst case z = 3.658). Confirmation stage: Holm over only the candidates frozen into the window (maximum 3), one-sided alpha 0.05.
5. Inference. Date-level units; EWC/fixed-b (nu = 0.4 T^(2/3), t_nu) and Ibragimov-Müller on contiguous blocks plus date-block bootstrap; report the max p; also report the plain NW p labelled "non-conservative".
6. Prospective length. Tier S0 (no evidence of failure): first 12 matured monthly blocks (about 1 year): can only reject IC <= 0 if IC >= about 0.10 (SD 0.15; MDE table), so use only to stop a failing model (kill rule: lower 95% bound of IC below -0.02 or Brier skill negative with p < 0.05). Tier S1 (supported): 38 blocks (3 years): MDE 0.061 at SD 0.15 unadjusted, 0.109 Holm-393 worst case; use e-process with alpha 0.05/3. Tier S2 (validated research forecast): at least 63 blocks (5 years) with MDE 0.047 (0.085 Holm-393) plus the net-economics test; with SD 0.10 these are 25 / 38 / 63 blocks (2 / 3 / 5 years) at MDE 0.050 / 0.040 / 0.031 unadjusted. Tier S3 (production-grade): a second, untouched, non-overlapping 63-block window (or an independent market/exchange test with the frozen model) with owner sign-off.
7. Sequential monitoring. Pre-register an e-process on the monthly IC series (bounded scaled IC, betting fraction capped), threshold E >= 1/alpha_design, or a fixed-sample test at the declared date; no other interim decisions. Expected reach time at SD 0.15, alpha 0.05: 54 blocks for mu 0.05 and 150 for mu 0.03 (my derivation).
8. Model changes. Frozen code and training cutoff hash; any change is a new candidate, registered anew, with its own clock; a rolling re-training rule is acceptable only if specified as the frozen rule.
9. Calibration (probabilistic outputs only). Primary: proper-score skill (Brier or log) vs base rate with date-block bootstrap, one-sided, same tiers; slope and intercept reported with CI as diagnostics; do not gate on slope in [0.7, 1.3] before n is adequate (thousands of independent outcomes, see calibration table); if gated, require the 95% CI to lie within [0.5, 1.5] rather than the point estimate.
10. Economics (India). Net long-only excess vs the equal-weighted liquid universe after (i) NSE/SEBI/STT/stamp/GST/DP costs at current rates (22.25 bps round trip delivery, STT 10 bps each side), (ii) measured spread + impact for the actual order size (not sourced; must be measured), (iii) the registered turnover; require lower 95% bound > 0 at the registered turnover and still > 0 at 1.5x turnover and 2x spread/impact; separate study for any long-short or F&O implementation (STT and charges above; SLB eligibility).
11. Survivorship. Report IC and net alpha under the delisting-return imputation grid (0, -30%, -55%), in PIT liquid top-250 and top-150, within size terciles, and without the liquidity feature; the effect must retain at least half its size in the PIT liquid universe (this matches the existing standard's drop-feature rule).
12. Leakage audit. All ten checks above must pass and be rerun on the frozen artifact; failure of any check voids the evidence.
13. Reporting. Always show N independent blocks, power/MDE, effect size with CI, by-year IC, and the number of trials that were looked at; label any result as "research-only" until Tier S2 and economics are both met. A claim of being "highly accurate" is not supportable under this ladder for an IC in the 0.03-0.07 range; the ladder supports at most "statistically validated modest ranking skill, net-of-cost value measured as X with CI Y".

### Gaps
- Thresholds (delta_min 0.03, kill rule -0.02, 63-block S2) are design recommendations; no cited source prescribes them. They should be ratified by the owner and registered before use.
- The relation between the existing Level 3 (26 weekly origins) and this ladder: the existing Level 3 is a screening gate at about 6.5 effective blocks and should not be labelled "validated"; recommending a rename or an explicit power disclosure is an inference, not a sourced rule.
