# Model families and combination strategies for stock ranking: external evidence, and what is realistic for a 499-stock NSE panel on a 16 GB M5 Mac

Research date: 20 Nov 2026. About 30 searches/fetches. Evidence grades: **[PR]** peer-reviewed; **[PP]** preprint or working paper; **[REPO]** vendor/official repository documentation; **[SEC]** secondary/blog/search-snippet only. "Abstract only" means only the abstract (or a search summary of it) was seen, not the results tables. The tool used to read pages is a summarizer, so quoted numbers come from its extraction and should be spot-checked against the paper before any are quoted in a final report. Nothing from the TrendRadar docs is used as external evidence; the project's own results are used only as the comparison point (v1 RankIC about 0.04; best learned ensemble about 0.06-0.07; neural models no better than v1; zero-shot FMs no advantage).

---

## 1. Reproducibility, leakage and Qlib benchmarks: what IC do published deep models actually reach, and how do they compare with linear/GBDT baselines?

### Takeaway
On the one public, standardized, multi-seed benchmark (Qlib, CSI300), well-tuned GBDTs and even a linear model on hand-built Alpha158 features sit at IC about 0.04-0.05 and RankIC about 0.045-0.05, and most neural nets on the same features are lower. Only recurrent/graph models on raw Alpha360 inputs (GRU, GATs, IGMTF, HIST) clearly exceed the trees, at RankIC about 0.058-0.067. This is the same ordering and the same magnitude as TrendRadar's own results. I found no independent replication paper of StockMixer or MASTER (their claims are unreplicated, not refuted), and only indirect literature on leakage.

### Cited Findings
- Qlib benchmark README, CSI300, Alpha158, mean over 20 seeds. [REPO, official Microsoft] Rank IC / IC: LightGBM 0.0469 / 0.0448; XGBoost 0.0505 / 0.0498; CatBoost 0.0454 / 0.0481; **Linear 0.0472 / 0.0397**; DoubleEnsemble 0.0502 / 0.0521; MLP 0.0429 / 0.0376; TCN 0.0421 / 0.0279; Transformer 0.0407 / 0.0264; TabNet 0.0333 / 0.0204; TRA 0.0540 / 0.0440; TFT 0.0116 / 0.0358 — [Qlib benchmarks README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md)
- Same README, CSI300, Alpha360 (raw 60-day OHLCV window). Rank IC / IC: LightGBM 0.0499 / 0.0400; MLP 0.0396 / 0.0273; Transformer 0.0327 / 0.0114; TabNet 0.0290 / 0.0099; LSTM 0.0549 / 0.0448; GRU 0.0584 / 0.0493; GATs 0.0598 / 0.0476; IGMTF 0.0606 / 0.0480; TRA 0.0587 / 0.0485; **HIST 0.0667 / 0.0522** — [Qlib benchmarks README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md)
- Same README, CSI500 (marked incomplete on the page): LightGBM Alpha158 IC 0.0399 / RankIC 0.0482 vs MLP 0.0229 / 0.0360 vs Linear 0.0332 / 0.0462; Alpha360 LightGBM 0.0400 / 0.0536 vs MLP 0.0258 / 0.0426. The page's CSI500 DoubleEnsemble rows repeat the Linear row's return/IR values, likely a copy error — [Qlib benchmarks README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md)
- The README states the authors have "very limited resources" and that some models may perform better than shown (i.e. limited tuning); the backtest definition changed at v0.8.0 so older tables are not comparable; the Yahoo-derived data version can change results — [Qlib README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md); [search summary of older README versions](https://gh.hhj520.top/microsoft/qlib/blob/867667531dcf7d1f49cb98972ae2256abe790ddf/examples/benchmarks/README.md)
- Test window for the LightGBM Alpha158 CSI300 workflow: train 2008-01-01..2014-12-31, valid 2015-2016, **test 2017-01-01..2020-08-01** (about 3.6 years, one fixed split, CSI300 constituents). The README itself does not state the period; it comes from the workflow YAML — [Qlib workflow_config_lightgbm_Alpha158.yaml](https://raw.githubusercontent.com/microsoft/qlib/main/examples/benchmarks/LightGBM/workflow_config_lightgbm_Alpha158.yaml)
- Qlib is a daily, fixed-split, one-test-window benchmark; its tuned-by-the-authors-of-each-method vs untuned-by-maintainers structure means "model X beats LightGBM" claims depend on who did the tuning (inference from the README caveat above, not a separately sourced claim).
- IC numbers published in model papers are not comparable across papers: one paper reports IC 0.134 for GRU-PFG vs 0.131 for HIST on CSI300, roughly 2.5x Qlib's re-run HIST IC of 0.0522. Different split/period/label handling (not verified which) — [GRU-PFG arXiv 2411.18997 (search snippet only)](https://arxiv.org/pdf/2411.18997); [Qlib README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md). The HIST paper abstract gives no IC figures (abstract only) — [HIST arXiv 2110.13716](https://arxiv.org/abs/2110.13716)
- StockMixer (AAAI 2024) and MASTER (AAAI 2024) abstracts only claim outperformance of prior baselines; the abstracts give no figures. I found no independent replication or refutation of either — [StockMixer, AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/28681/29322); [MASTER arXiv 2312.15235 (abstract only)](https://arxiv.org/abs/2312.15235). An aggregator rates the MASTER official repo "maintenance stale, reproducibility limited" — [SEC, low confidence](https://www.opentrain.ai/papers/master-market-guided-stock-transformer-for-stock-price-forecasting--arxiv-2312.15235/)
- 2020 survey of 124 deep-learning stock-prediction papers explicitly flags reproducibility and replicability concerns — [Jiang, arXiv 2003.01859 (snippet only)](https://arxiv.org/pdf/2003.01859). A review of 15 deep-learning financial time-series papers found most authors did not provide enough data/code to replicate — [Buczyński et al., Engineering Proceedings 2023 (snippet only)](https://doaj.org/article/f66caddf26c94c65aa0d34a2aef0cd8e)
- Chen & Zimmermann replicate nearly all cross-sectional return predictors with open code (most original t-stats hold), while warning that some anomalies may reflect data snooping — [Chen & Zimmermann, Open Source Cross-Sectional Asset Pricing, via search results](https://cfr.ivo-welch.info/published/papers/chen2021open.pdf)
- Avramov, Cheng & Metzker (Management Science 2023): deep-learning strategies earn profits mainly in hard-to-arbitrage stocks and high limits-to-arbitrage states; excluding microcaps, distressed firms or high-vol periods considerably attenuates profitability; realistic costs hurt further; ML and traditional methods degrade by similar proportions — [PR; Management Science 69(5)](https://econpapers.repec.org/RePEc:inm:ormnsc:v:69:y:2023:i:5:p:2587-2619); [summary](https://cris.huji.ac.il/en/publications/machine-learning-vs-economic-restrictions-evidence-from-stock-ret/)
- Gu, Kelly & Xiu (RFS 2020, US monthly stock-level): trees and neural nets are best; gains come from nonlinear interactions; dominant predictors are momentum, liquidity, volatility. Monthly out-of-sample R2 for the best models is reported by one secondary summary as about 0.33-0.40% vs about 0.26% for penalized linear (secondary figure, not verified against the paper tables). A Danish course replication notes ambiguity in the paper's missing-value treatment — [PR; SSRN 3159577](https://papers.ssrn.com/abstract=3159577); [replication notes](https://aef-course.ku.dk/additional-material/ml-data-preparation-for-python.html); [Mirova summary, SEC](https://www.research-center.mirova.com/en/research-library/Empirical-Asset-Pricing-via-Machine-Learning)
- Contradicting "ML works" (partly): same Gu et al. result is large in R2-terms only because most of the signal is in small/illiquid stocks (see Avramov et al. above). This matches TrendRadar's own finding that the signal depends on a liquidity feature.
- Emerging markets: Hanauer & Kalsbach (Emerging Markets Review; 15,152 stocks, 32 EM countries, 1995-2021, OLS/elastic net/GBRT/RF/5 NNs) find nonlinear models beat linear ones out-of-sample, models trained on developed markets predict EM returns nearly as well as EM-trained models, and predictability looks more like mispricing than risk. India is not broken out in what I saw — [PR (journal), working-paper summary only](https://alphaarchitect.com/machine-learning-and-emerging-market-stock-returns/)

### Inferences
- A realistic out-of-sample cross-sectional RankIC ceiling for daily-bar/price-volume-derived features in a single liquid-ish market is about 0.04-0.07; anything materially above that in a paper should trigger a leakage/split audit. TrendRadar's 0.06-0.07 sits at the top of what Qlib shows for the best raw-input models, and it was obtained on a surviving-names panel, which inflates it.
- Qlib's pattern (linear about equal to GBDT; MLP/Transformer/TabNet below GBDT on Alpha158; recurrent/graph models ahead only on raw inputs) is independent evidence that TrendRadar's null results for StockMixer/MASTER/GRU/DIVINE are the expected outcome, not a replication bug.
- No evidence was found that "deep beats GBDT" survives different markets and strict protocols; the absence of replications is a gap, not support.

### Gaps
- No systematic "critical look" paper devoted specifically to deep-learning cross-sectional stock ranking was found by search (the title named in the brief did not surface). Leakage evidence found is indirect (LLM look-ahead papers, general surveys).
- Original MASTER/StockMixer/HIST tables, periods and splits were not read (abstract only); I cannot quote their reported IC.
- No Qlib CSI300 results for MASTER or StockMixer on the official benchmark page; I did not find any independent re-run on India.
- Gu-Kelly-Xiu R2 numbers rely on a secondary summary.

---

## 2. Ranking objectives, target engineering, multi-horizon and multi-task learning

### Takeaway
There is a plausible but thinly evidenced case that rank-aware objectives (LambdaRank-style on tree models) help at low signal-to-noise; the only found paper claiming this is a 2026 preprint whose numbers I could not see. Effect sizes for target engineering and multi-task learning on IC were not found in a form I can cite.

### Cited Findings
- LambdaRankIC (arXiv 2605.00501, preprint): derives lambda gradients for Rank IC, implemented as a custom XGBoost objective; claims it beats regression (MSE-type) and NDCG-oriented ranking under low SNR and heavy-tailed noise in simulation and gives the best real-market out-of-sample Rank IC, ICIR, monthly return and Sharpe. **Abstract only; no numbers, market or dataset seen** — [PP; arXiv 2605.00501](https://arxiv.org/abs/2605.00501)
- Kwiatkowski & Chudziak (arXiv 2510.14156, preprint) benchmark pointwise, pairwise and listwise losses for a Transformer on S&P 500 stock selection (IC, ICIR, P@5). Abstract only; one third-party summary says several ranking losses beat the MSE baseline on risk-adjusted returns — I did not see IC figures — [PP; arXiv 2510.14156](https://arxiv.org/abs/2510.14156); [summary, SEC](https://www.themoonlight.io/review/on-evaluating-loss-functions-for-stock-ranking-an-empirical-analysis-with-transformer-model)
- The Qlib benchmark trains most models with a regression objective on a cross-sectionally processed label; no ranking-loss row appears for LightGBM there, so Qlib offers no objective-comparison evidence — [Qlib README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md)
- Hanauer & Kalsbach and Gu et al. use return-based (not rank-based) targets; a design-choices follow-up exists ("Design Choices in ML and the Cross-Section of Stock Returns") but I only saw a listing page — [Quantpedia listing, SEC](https://quantpedia.com/design-choices-in-ml-and-the-cross-section-of-stock-returns/)

### Inferences
- TrendRadar's target is already a 20-session cross-sectional rank, which captures most of what "rank/winsorise/neutralise" buys. Marginal gains from further target tweaks are plausibly small (+0.00-0.01 RankIC) and unproven; they are cheap to test with LightGBM (a few CPU-minutes per fold) but at TrendRadar's panel size the p-value will not resolve differences that small.
- Rank-aware objectives are the single cheapest untested change that has any published rationale, but the only supporting source I found is an unread preprint.

### Gaps
- No peer-reviewed effect sizes for pairwise/listwise vs MSE on IC for equities; no multi-task/multi-horizon IC effect sizes found; no evidence on residualised or sector-neutral targets with numbers. Did not retrieve full text of 2605.00501 or 2510.14156 (use the HTML versions).

---

## 3. Tabular-first: GBDT vs deep tabular models, TabPFN, and finance

### Takeaway
Tree models remain the safe default for medium-sized noisy tabular data (Grinsztajn et al.); TabPFN v2 is claimed to win on small tables up to about 10,000 rows, but I found no published application to cross-sectional stock returns and its row cap clashes with a 370k-row panel.

### Cited Findings
- Grinsztajn, Oyallon & Varoquaux (NeurIPS 2022): across 45 datasets, tree-based models (XGBoost, random forest) remain state of the art on medium-sized tabular data (about 10K samples); the authors give three challenges for tabular NNs: robustness to uninformative features, preserving data orientation, and learning irregular functions — [PR; arXiv 2207.08815](https://arxiv.org/abs/2207.08815)
- TabPFN (Hollmann et al., Nature, Jan 2025): transformer pretrained on about 100M synthetic datasets; in-context learning without per-dataset training; "dominant" for up to 10,000 samples and 500 features; robust to uninformative features, outliers and missing values — [PR; PubMed 39780007](https://pubmed.ncbi.nlm.nih.gov/39780007/); [PMC11711098](https://pmc.ncbi.nlm.nih.gov/articles/PMC11711098/)
- Contradictory: the 2024 benchmark "Tabular Data: Is Deep Learning all you need?" (68 datasets) reports deep learning can beat GBDTs, especially below 5,000 examples, and that in-context TabPFNv2 outperforms dataset-specific NNs — [PP; arXiv 2402.03970](https://arxiv.org/html/2402.03970v3) (search summary only). TabPFN-2.5 superiority over tuned trees on TabArena is a vendor (Prior Labs) claim — [DataCamp, SEC](https://www.datacamp.com/blog/what-are-tabular-foundation-models)
- Search for TabPFN applied to stock returns/cross-sectional asset pricing: **no study found**. Closest hits: a TabPFN multitask paper citing joint return/volatility modelling only as a motivation, not a test — [PP; TabPFN-MT, alphaxiv 2605.20234](https://www.alphaxiv.org/abs/2605.20234)
- Qlib shows TabNet below GBDT and MLP on both feature sets (RankIC 0.033 vs 0.047-0.050 for trees) — [Qlib README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md)

### Inferences
- Benchmarks of TabPFN are largely on i.i.d., moderate-SNR data; equity ranking is extremely low SNR (IC 0.05 means R2 about 0.25% of rank variance) and cross-sectionally dependent across rows at one origin. Nothing supports expecting a TabPFN edge; it is a cheap, falsifiable experiment only if subsampled (a few thousand rows per context), and the subsampling itself throws away most of the already-thin signal.
- FT-Transformer / TabNet-type deep tabular models: no finance evidence found and Qlib's TabNet result is negative; close.

### Gaps
- No finance tests of TabPFN v2/2.5, TabICL, or FT-Transformer found. Did not locate the noise-degradation analysis in the TabPFN paper. TabPFN licence terms for the v2.5 weights not checked (relevant to a no-paid-services rule).

---

## 4. Financial time-series foundation models: zero-shot, fine-tuning, leakage

### Takeaway
Independent evidence agrees with TrendRadar's zero-shot null: off-the-shelf TSFMs generally do not beat strong tabular baselines on returns; finance-native pretraining or fine-tuning helps somewhat but inconsistently, and there is direct evidence that pretrained-model look-ahead exposure is a real validity issue. Kronos/FinCast claims come from their own authors.

### Cited Findings
- Rahimikia, Ni & Wang, "Re(Visiting) Time Series Foundation Models in Finance" (arXiv 2511.18578; abstract only): global daily excess-return panel; off-the-shelf TSFMs generally perform poorly; finance-native pretraining improves long-window gross portfolio performance; larger data and synthetic augmentation help some specifications; effects are mixed and TSFMs do not consistently beat strong benchmarks. A secondary summary states zero-shot models underperform CatBoost/LightGBM and fine-tuning gives limited improvement — [PP; arXiv 2511.18578](https://arxiv.org/abs/2511.18578); [summary, SEC](https://econpapers.repec.org/paper/arxpapers/2511.18578.htm). They released 613 finance-pretrained models (FinText-TSFM) per the same secondary listing.
- "Pretrained Time-Series Foundation Models for Financial Return Forecasting" (arXiv 2606.27100; abstract only): TimesFM-2.5, Moirai-2.0, Chronos, Chronos-2, TimeGPT vs NBEATS/NHITS/PatchTST/iTransformer/KAN and random walk on five US mega-caps; pretrained models won 8 of 10 task comparisons but gains over random walk were small and sparse (one-sided Diebold-Mariano rejection only for Chronos on AMZN and Moirai-2.0 on GOOG); authors say TSFMs are useful priors in low-data settings but not "universal engines for statistically reliable alpha generation." Note: five stocks, point forecasts, not cross-sectional ranking — [PP; arXiv 2606.27100](https://arxiv.org/abs/2606.27100)
- Look-ahead bias from pretraining: Chen et al. (arXiv 2609.20554; abstract only) built annual vintages of financial TSFMs and compared with point-in-time benchmarks on 14 equity markets; under U.S. training, post-origin vintages generally reduced accuracy (higher MSE in 18 of 20 model-horizon combinations) and certainty-equivalent returns were about 1.8 pp (US) and 2.1 pp (international) lower annualised; the authors conclude future-data exposure is an information-set violation but does not by itself prove inflated accuracy — [PP; arXiv 2609.20554](https://arxiv.org/abs/2609.20554). Contrast: this means leakage via pretraining does not necessarily flatter results, but it makes any test inside a pretraining window uninterpretable.
- Kronos (arXiv 2508.02739; also AAAI proceedings listing): K-line tokenizer plus autoregressive pretraining on over 12B K-line records from more than 45 exchanges; the authors claim 93% RankIC gain over the leading TSFM and 87% over the best non-pretrained baseline (zero-shot price forecasting). **Authors' own claim, no independent replication found; the relative-% gain is measured from a low base.** The Kronos README says outputs are not pure alpha — [PP/AAAI; arXiv 2508.02739](https://arxiv.org/abs/2508.02739); [commentary, SEC](https://themenonlab.blog/blog/kronos-foundation-model-financial-markets-candlestick)
- FinCast (CIKM 2025 per its HF README; arXiv 2508.19609): decoder-only about 1B parameters, 20B+ time points; authors claim about 20% lower MSE zero-shot vs TimesFM/Chronos/TimesMOE, and further gain with minimal fine-tuning. MSE improvements on raw price/return level forecasts do not imply ranking skill; authors' benchmarks only — [PP; arXiv 2508.19609](https://arxiv.org/abs/2508.19609)
- Fine-tuning feasibility: no source found on M5 fine-tuning times. The Apple-forum thread notes bf16 softmax NaN on an M5 Max (regression from M4) under MPS — [Apple Developer Forums](https://developer.apple.com/forums/thread/841213) (SEC, single report)

### Inferences
- Pretraining corpora (12B+ K-lines, Yahoo-like public sets) very probably include NSE history through at least 2024-25; TrendRadar's zero-shot test on 2023-25 is therefore "contaminated in the favourable direction" and still found no skill. That makes the null stronger, not weaker.
- Fine-tuning a 100M-1B-parameter model on a 499-stock x 14-year daily panel (about 1.7M stock-days) on a 16 GB M5 is feasible only for small variants (Kronos-small/base, Chronos-2 small, TimesFM LoRA), taking hours not minutes, and the published evidence says the gain is limited and inconsistent. Expected RankIC gain over a LightGBM baseline: about 0 to +0.01, probably not detectable.
- "Embedding + tabular head" (use a frozen TSFM's embeddings as features in the GBDT) is not directly tested in the sources found; it is the only TSFM route not covered by the zero-shot null.

### Gaps
- No reliable independent Kronos evaluation; no tests of any TSFM on Indian equities found; Rahimikia et al. numbers not seen (abstract only). Real M5 fine-tuning timings not found.

---

## 5. Forecast combination: puzzle, weights, stacking, online aggregation, baseline plus ML residual

### Takeaway
Equal-weight (or rank-average) combinations are the best-evidenced default because estimated weights add noise; the puzzle can reverse when many weak members dominate the pool. Online aggregation is supported by theory and one sector-rotation paper but I found no solid evidence of net-of-cost IC improvement in equities.

### Cited Findings
- Forecast combination puzzle: simple averages often beat sophisticated weighting; Timmermann (2006) attributes it to estimation error in combination weights; Stock & Watson (2004) named the puzzle. Conditions exist where optimal weights are near equal. Aiolfi/Capistrán/Timmermann: equal-weight survey averages beat the best model in about two-thirds of macro cases, but the puzzle can fail when many poor forecasts dominate the pool — [PP review: Wang, Hyndman, Li, Kang, "Forecast combinations: an over 50-year review", arXiv 2205.04216](https://arxiv.org/pdf/2205.04216) (read via search summary)
- Equity-premium forecasting: close-to-equal-weight combinations generally performed best and beat the historical mean (source found via search, attribution to Rapach-Strauss-Zhou not verified) — [search result on combination, UCSD Elliott/Timmermann working paper](https://econweb.ucsd.edu/~gelliott/Combination.pdf)
- Online/adaptive aggregation: Miao & Polak propose an online ensemble for sector rotation that weights heterogeneous ML models by recent out-of-sample R2 (exponentially-weighted spirit); Wong et al. treat time-varying predictability as concept drift and propose online early stopping for NNs in the Gu et al. setup; Cakici et al. (2025) report return predictability is time-varying with short high-predictability windows — [Wong et al. arXiv 2003.02515](https://arxiv.org/pdf/2003.02515v1); [Cakici et al. 2025 (snippet)](https://cfr.ivo-welch.info/forthcoming/papers/cakici2025devil.pdf); [Miao & Polak (via search listing), arXiv 2304.09947](https://arxiv.org/pdf/2304.09947v2). No Fixed-Share equity result was found.
- Reschenhofer et al. argue apparent forecasting performance often disappears after realistic transaction costs and snooping adjustments (snippet only) — [PMC9578607](https://pmc.ncbi.nlm.nih.gov/articles/PMC9578607/)
- Qlib: DoubleEnsemble (LightGBM-based sample-reweighting ensemble) is the top or near-top Alpha158 CSI300 model (RankIC 0.0502 vs LightGBM 0.0469), but not on Alpha360 or CSI500 where it sits at or below LightGBM — [Qlib README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md)

### Inferences
- Evidence-consistent policy: (1) rank-average of a few diverse members with equal weights; (2) always include the frozen v1 signal as a shrinkage anchor; (3) at most one validation-chosen weight (shrink toward equal); (4) pre-register the pool before looking at test results. This matches how the project's COMBO_ENS_V1 (+0.0156 over v1, p 0.001 unadjusted, Holm 0.219) behaves: a modest consistent gain that cannot clear a 385-test Holm family.
- The pool-size warning is relevant: adding SM/DIVINE-type members (RankIC 0.017-0.029) to a pool dilutes it; the project's COMBO_ALLNN_ENS_V1 did no better than COMBO_ENS_V1, consistent with the puzzle's failure mode.
- "Factor baseline plus ML residual": found no controlled evidence in the sources; Gu et al.'s and Avramov et al.'s results imply the ML gain concentrates in liquidity/size-linked characteristics, which a factor baseline would absorb, so the residual may be small.

### Gaps
- No peer-reviewed evidence found for Fixed Share/EWA in equity cross-sectional ranking or for regime-conditional stacking with out-of-sample, after-cost gains. No BMA-in-equity-ranking result found. The Rapach-Strauss-Zhou paper was not retrieved.

---

## 6. Regime/nonstationarity and graph/relational models

### Takeaway
Time-varying predictability is documented, but I found no credible evidence that regime detection or online learning improves IC after costs; graph models show gains on Chinese Qlib data with a graph that is itself a point-in-time hazard, and nothing credible outside China.

### Cited Findings
- Concept drift/time-varying predictability: see Wong et al. and Cakici et al. above (preprints/working paper; effect sizes not seen).
- HIST (stock-concept graph with hidden concepts) leads the Qlib CSI300 Alpha360 table at RankIC 0.0667 vs GRU 0.0584, LSTM 0.0549, LightGBM 0.0499 (+0.008 over GRU) — [Qlib README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md). Graph gain over its own GRU base is small (about +0.008 RankIC) and on one fixed split.
- A rolling-window GNN study reports graph models (customer-of, all-relation) beat LSTM on Sharpe/return, with gains depending on relation type — [PP; arXiv 1909.10660 (snippet)](https://arxiv.org/pdf/1909.10660). GRU-PFG claims to edge HIST (IC 0.134 vs 0.131, CSI300; snippet) — [arXiv 2411.18997](https://arxiv.org/pdf/2411.18997)
- No US/India out-of-sample replication of HIST-type industry graphs was found.

### Inferences
- Point-in-time graph problem: sector/industry membership and concept lists are today's classification; using them for 2012-2020 origins leaks reclassifications and survivors. TrendRadar has sector features; a graph built from them inherits this weakness plus the survivor-only universe. A graph-from-returns (rolling correlation/lead-lag) alternative is leakage-safe but is a weak, noisy graph.
- Realistic expected gain from adding a relational model to a good GRU/GBDT: about 0 to +0.01 RankIC, not separable from noise on this panel.

### Gaps
- Effect sizes for regime-conditional models and online learning after costs; any evidence on Indian industry graphs; point-in-time constituent histories for NSE.

---

## 7. Local feasibility on a 16 GB Apple Silicon M5

### Takeaway
GBDT work on a 499-stock panel is trivially cheap on CPU; MPS is usable for small nets but has a documented history of silent correctness/non-determinism issues, so MPS results should be CPU-cross-checked. I found no benchmark numbers for LightGBM/XGBoost/CatBoost timings on M-series and none for Qlib on Apple Silicon.

### Cited Findings
- PyTorch MPS issues: long-running GitHub issues on MPS vs CPU result mismatches; issues tagged as silent correctness bugs; users reporting final training loss about 10x higher on MPS than CPU, non-deterministic results on MPS where CPU is deterministic, and an LSTM backward-pass numerical correctness problem (PyTorch added a workaround); a non-contiguous-tensor `addcmul_`/`addcdiv_` silent failure described by a blog as fixed in PyTorch 2.4 (not verified against release notes); bf16 softmax NaNs on M5 Max reported on Apple forums — [PyTorch issue 84936](https://github.com/pytorch/pytorch/issues/84936); [issue 111634](https://github.com/pytorch/pytorch/issues/111634); [forum: training doesn't converge on MPS](https://discuss.pytorch.org/t/training-doesnt-converge-when-running-on-m1-pro-gpu-mps-device/157918); [forum: LSTM MPS crash](https://discuss.pytorch.org/t/mps-crash-assertion-failed-in-getlstmgradkerneldagobject-using-lstm-on-macos-with-mps-backend/221821); [Apple forum M5 Max bf16](https://developer.apple.com/forums/thread/841213); [blog on the addcmul bug, SEC](https://hn.jakechampion.name/reader/https://elanapearl.github.io/blog/2025/the-bug-that-taught-me-pytorch)
- MLX outperforms PyTorch MPS on most deep-learning ops in one Towards Data Science benchmark (SEC); no evidence MLX accelerates LightGBM, which is CPU-only on Mac — [Towards Data Science](https://towardsdatascience.com/how-fast-is-mlx-a-comprehensive-benchmark-on-8-apple-silicon-chips-and-4-cuda-gpus-378a0ae356a0/)
- TabPFN: practical ceiling 10,000 rows/500 features for v2 — [PubMed 39780007](https://pubmed.ncbi.nlm.nih.gov/39780007/)
- Qlib: the official benchmarks use the cn_data bundle; I did not find documentation of Qlib's Apple Silicon support or any need for it given the project already has its own pipeline — [Qlib workflow YAML](https://raw.githubusercontent.com/microsoft/qlib/main/examples/benchmarks/LightGBM/workflow_config_lightgbm_Alpha158.yaml)

### Inferences (no source; estimates from panel size)
- The panel is about 499 stocks x about 740 weekly origins, about 370k rows (or 1.7M stock-days daily) with tens to low hundreds of features: LightGBM/HistGB/XGBoost training per walk-forward fold is seconds to a few minutes on CPU, well within memory. Treat these as estimates to be measured, not as sourced timings.
- Small GRU/MLP/Transformer models of the sizes used (tens of thousands to low millions of parameters) are comfortably within 16 GB; the practical risk is correctness, not memory. Recommended: seed-average at least 3-5 seeds (the project's own seed spread is up to 0.02-0.03 RankIC for SM), cross-check a sample fold on CPU, and treat single-seed MPS results as unreliable.
- Libraries with evidence of use in the benchmarks above: LightGBM, XGBoost, CatBoost (Qlib), scikit-learn HistGB (project already uses). skforecast was not evaluated here.

### Gaps
- No sourced timing for any GBDT/NN on M-series; Qlib/Apple Silicon installation status not verified; whether MPS issues are fixed in the exact PyTorch version in use is not verified.

---

## 8. Ranked shortlist of directions (and what to close)

### Takeaway
Nothing in the external evidence suggests a large untapped gain. At most two cheap experiments are justified (rank-aware GBDT objective; equal-weight combination of a small, pre-registered pool with v1 as an anchor), plus one reference/robustness check; everything else should be closed or parked. Honest expected gains are 0 to +0.01 RankIC, which this panel's power (about 3 independent annual blocks, Holm family 385) cannot confirm; the credible next step is more independent evidence (prospective journal, other universes), not more models.

### Cited Findings (supports for the ranking)
- Qlib shows linear about equal to GBDT and deep nets below or near GBDT on engineered features: [Qlib README](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/README.md)
- ML profits concentrate in hard-to-arbitrage stocks and shrink under economic restrictions: [Avramov et al.](https://econpapers.repec.org/RePEc:inm:ormnsc:v:69:y:2023:i:5:p:2587-2619)
- Pretrained TSFMs underperform tabular ensembles zero-shot; fine-tuning gains limited: [Rahimikia et al.](https://arxiv.org/abs/2511.18578)
- Equal-weight combinations are hard to beat: [forecast combination review](https://arxiv.org/pdf/2205.04216)

### Inferences — ranked shortlist

All gain ranges are my judgement from the sources above, not published estimates; IC gains are over the project's current best tabular ensemble unless stated.

1. **Rank-aware GBDT objective (LambdaRankIC-style or LightGBM lambdarank/xendcg with cross-sectional-rank labels, one origin = one query group).** Hypothesis: a rank objective raises out-of-sample RankIC at low SNR vs the same GBDT with an MSE/rank-target. Expected gain: 0 to +0.005-0.01 RankIC. Data: existing features/labels (no new data). Leakage risk: low (same pipeline; group by origin date; purge 20 sessions). Compute: low (CPU, minutes per fold). Test: pre-register one rank-objective model and its MSE twin with identical hyperparameters and seeds; paired weekly-RankIC difference with block bootstrap; support only if the uplift over the MSE twin is positive in at least 60% of years and in PIT250, with one Holm family counted. Weak evidence base (single unread preprint); treat as exploratory.
2. **Equal-weight rank-average of a small pre-registered pool (v1, Ridge/ElasticNet, HistGB/LightGBM, MLP) with v1 as anchor and optional shrinkage; no learned weights.** Hypothesis: the combination beats the best member by variance reduction (the project already sees +0.015). Expected gain: +0.005 to +0.015 over v1, mostly already realised. Data: none new. Leakage: low if the pool is frozen before evaluation. Compute: negligible. Test: leave-one-member-out and pool-size ablation; claim is falsified if removing any one member (other than the liquidity-driven one) cuts the uplift by more than half or if equal weights lose to the best member in more than 40% of years. Evidence: forecast-combination literature.
3. **Liquidity/size-neutralised evaluation of the whole model set (a control, not a model).** Hypothesis: the learned uplift disappears once residualised against the liquidity feature, as the project's independent review suggested. Gain: negative, i.e. it tells you what is real. Data: existing. Leakage risk: none new. Compute: minimal. Test: re-score all candidates on liquidity-neutral and bucketed (top-250, top-100) universes; supported only if RankIC in the top-250 liquidity bucket stays at least 0.03. This is consistent with Avramov et al.
4. **Frozen foundation-model embeddings as extra GBDT features (Kronos-small / Chronos-2 / TimesFM encoders, not their forecasts).** Hypothesis: embeddings carry information not in hand-built features. Expected gain: about 0 to +0.005; probably undetectable. Data: existing OHLCV. Leakage risk: medium-high (pretraining overlap; Chen et al. show the exposure is an information-set violation). Compute: moderate (hours of inference on MPS). Test: GBDT with vs without embeddings on 2023-25 plus a pre-cutoff control window to show whether any gain is confined to the pretraining period. Low priority; only if the owner wants a final foundation-model test.
5. **Rolling/online weight tracking (exponentially weighted or Fixed Share) over the frozen pool.** Hypothesis: adaptive weights beat equal weights under drift. Expected gain: about 0 (combination-puzzle prior), possibly negative after turnover. Test: weights restricted to a single decay parameter fixed in advance; falsified if it does not beat equal weight in a majority of years net of the project's cost model. Low priority.
6. **TabPFN v2 (subsampled in-context) as a challenger to HistGB.** Hypothesis: in-context learning handles low-SNR small contexts better than trees. Expected gain: about 0; may be negative given the 10k-row cap. Exploratory only; no finance evidence. Falsified if it fails to match HistGB RankIC on the first 3 yearly test blocks.

### PERMANENTLY CLOSE (given current evidence; reopen only with new data, not new architectures)
- More single-model deep architectures on the same price/volume features: StockMixer, MASTER, GRU, DIVINE-style, Transformer, TabNet, TFT. Own results plus Qlib show no edge over GBDT/linear on engineered features; Qlib TFT RankIC 0.0116; no independent replication.
- Zero-shot forecasting by Chronos-2, TiRex, TimesFM, Kronos, FinCast and similar (own nulls plus Rahimikia et al.; fine-tuning gains limited; pretraining exposure invalidates attribution).
- Learned stacking weights or high-capacity meta-learners over the pool (combination puzzle; estimation error with about 3 independent blocks).
- Industry/concept graph models (HIST-like) on a current-survivor universe with today's sector labels (point-in-time contamination; unsupported outside China; small published gain).
- Regime-switching/regime-detection gating for the signal (no after-cost evidence; adds many tuning degrees of freedom to a 385-test family).
- Any claim of "highly accurate" prediction from Qlib-style IC or MSE-reduction numbers (IC 0.05 is the realistic published ceiling).

### Gaps
- Effect sizes for 1 and 4 are my estimates; no cited source quantifies them. Full-text tables of the preprints (2605.00501, 2606.27100, 2609.20554, 2511.18578, Kronos, FinCast) were not read. No source on Indian-market-specific replications of any model above. No sourced local timing numbers. Several arXiv IDs above are 2026-dated preprints I could only see in summarised form.
