#!/usr/bin/env python3
"""Writes docs/forecasting/model-registry.json: every serious candidate with what was ACTUALLY done (18-19 Nov 2026). Facts marked verified were read from the official page on that date; nothing was downloaded,
loaded or run for any pretrained model. Validation lives in backend/app/forecast/model_registry.py."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast.model_registry import validate     # noqa: E402

RUN = "hindcast-20261118T181705Z (private data); docs/forecasting/historical-results.md"
LONGRUN = "long-* run directory (private data); docs/forecasting/LONG_HISTORY_RESULTS.md"
NV = "NOT_VERIFIED"
D = dict(licence_verified=False, weight_revision=NV, mac_measurement=None, results_ref=None, evidence_label="NONE", checkpoint_size="NOT_VERIFIED")


def m(id, tier, family, name, status, reason, **kw):
    e = dict(D, id=id, tier=tier, family=family, name=name, official_sources=[], licence="NOT_VERIFIED", release_date="NOT_VERIFIED", pretraining="n/a (trained locally or rule-based)", nse_overlap_risk="n/a",
             inputs="as-of daily OHLCV features", output="cross-sectional score", runtime="numpy (in-repo)", historical_data_eligibility="current-survivor panel, 262 sessions; about 3 independent H20 blocks; no locked test",
             status=status, reason=reason)
    e.update(kw)
    if not e["official_sources"] and status == "FULL_HISTORICAL_EVALUATION":
        e["official_sources"] = ["repo: backend/app/forecast/longrun.py (in-repo implementation)"]
    return e


LONG = dict(results_ref={"run": LONGRUN, "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "LOCKED_EVALUATED_ONCE (2023-01..2025-09); recent year DEVELOPMENT_EXPOSED"}, evidence_label="RECONSTRUCTED_PRICE_HINDCAST")
MAC = dict(mac_measurement={"peak_rss_mb": 1614, "latency_s": 2.2, "date": "2026-11-19", "note": "peak process RSS while loading 499 securities x 4,703 sessions and fitting all four estimators on 150,000 rows; the slowest single fit (elastic net) took 1.8 s"})
EXPL = dict(results_ref={"run": RUN, "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "DEVELOPMENT_EXPOSED"}, evidence_label="RECONSTRUCTED_PRICE_HINDCAST")
models = [
    m("legacy_v1", 0, "incumbent", "Frozen legacy_v1 ten-factor composite (recomputed as-of)", "FULL_HISTORICAL_EVALUATION", "recomputed at 411+ historical origins with the UNCHANGED signal functions over the long history; parity vs the saved 10 Nov scan: correlation 0.9998 over 499 stocks (88% within 0.5 points); evaluated on the locked 2023-01..2025-09 block; the factors are unchanged and v1 remains the default", official_sources=["repo: backend/app/signals + backend/app/scanner.py"], weight_revision="formulas-unchanged-parity-0.9998", **LONG, **MAC),
    m("controls", 0, "control", "Zero-excess, historical mean, random walk / no-change, RANDOM_CONTROL, shuffled-label elastic net", "FULL_HISTORICAL_EVALUATION", "negative controls evaluated on validation, locked and exposed periods; they show no skill, as required", weight_revision="frozen-a2dc47b5933f", **LONG, **MAC),
    m("signals", 0, "rule_baseline", "MOM63, MOM12_1, REV5, LOWVOL63, PROX252", "FULL_HISTORICAL_EVALUATION", "evaluated on the locked block; MOM12_1 shows a signal in 2023-25 (RankIC 0.038, p 0.11) but reverses in the exposed year", weight_revision="frozen-a2dc47b5933f", **LONG, **MAC),
    m("p18_sector_rel", 0, "p18", "P18 SECTOR_REL_ROBUST_Z", "NOT_RUN", "P18 estimators exist only against synthetic features; sector tags are current-only (not point in time), so a historical sector-relative model is not eligible"),
    m("p18_ridge", 0, "p18", "P18 RIDGE_RANK / REGIME_RIDGE", "NOT_RUN", "not run as such; the new in-repo RIDGE_RANK (hindcast.py) is a separate, simpler implementation and is the one evaluated"),
    m("p18_event", 0, "p18", "P18 RIDGE_RANK_EVENT", "DEFERRED_WITH_REASON", "disabled: no historically timestamped permitted news/event source exists; no news bonus is invented"),
    m("ridge_local", 0, "linear", "RIDGE_RANK (in-repo; lambda 0.1 chosen on validation)", "FULL_HISTORICAL_EVALUATION", "locked H20 RankIC 0.041 (conservative p 0.02); uplift over v1 +0.014 (p 0.41): NOT_SUPPORTED by the pre-registered rule", weight_revision="frozen-a2dc47b5933f", **LONG, **MAC),
    m("enet_local", 0, "linear", "ELASTICNET_RANK (in-repo; alpha 0.001, l1 0.5 chosen on validation)", "FULL_HISTORICAL_EVALUATION", "locked H20 RankIC 0.041 (p 0.014); uplift over v1 +0.014 (p 0.42): NOT_SUPPORTED", weight_revision="frozen-a2dc47b5933f", **LONG, **MAC),
    m("boosted_tree", 0, "tree", "GBT_RANK (scikit-learn HistGradientBoosting; leaf 16, lr 0.05, 100 iters chosen on validation)", "FULL_HISTORICAL_EVALUATION", "locked H20 RankIC 0.040 (p 0.012); uplift over v1 +0.013 (p 0.37): NOT_SUPPORTED; scikit-learn was added to the backend venv (requirements-research.txt)", weight_revision="frozen-a2dc47b5933f", **LONG, **MAC),
    m("nn3", 0, "neural", "NN3_RANK (numpy MLP 64-32, l2 1e-3, 8 epochs chosen on validation)", "FULL_HISTORICAL_EVALUATION", "locked H20 RankIC 0.036 (p 0.037); uplift over v1 +0.009 (p 0.61): NOT_SUPPORTED", weight_revision="frozen-a2dc47b5933f", **LONG, **MAC),
    m("ensemble", 0, "ensemble", "ENSEMBLE (rank average of NN3, GBT, ElasticNet chosen on validation)", "FULL_HISTORICAL_EVALUATION", "locked H20 RankIC 0.042 (p 0.012); uplift over v1 +0.015 (p 0.42): NOT_SUPPORTED; this is the model behind the research ranking and the shadow journal", weight_revision="frozen-a2dc47b5933f", **LONG, **MAC),
    m("residual_v1", 1, "residual", "Factor-residual / incremental-v1 model", "DEFERRED_WITH_REASON", "needs v1 recomputed as-of at each origin (impossible with 262 sessions); a residual on a non-as-of score would leak current information"),
    m("stockmixer", 1, "stock_ranking", "StockMixer (AAAI 2024)", "SOURCE_VERIFIED", "official repository read: PyTorch (torch ~1.10, Python 3.7), US datasets only, no pretrained weights, no licence stated on the page (licence unverified); needs porting to current Python and dynamic membership masks; not installed, not run; about 3 independent H20 blocks cannot identify a challenger from a grouped linear model",
      official_sources=["https://ojs.aaai.org/index.php/AAAI/article/view/28681", "https://github.com/SJTU-DMTai/StockMixer"], runtime="PyTorch (not installed)", inputs="stock x time tensors with membership mask", output="rank score"),
    m("divine", 1, "stock_ranking", "DIVINE-style indicator-reconstruction encoder", "SOURCE_VERIFIED", "paper exists (arXiv 2610.02866, submitted 2 Oct 2026, six non-Indian markets; the listing shows no code or weights link and does not say whether results are before costs); no official checkpoint verified, so any use would be a LOCAL_REPRODUCTION, never an official pretrained zero-shot model; not implemented (needs a trained neural encoder and far more independent dates)",
      official_sources=["https://arxiv.org/abs/2610.02866"], pretraining="six equity markets (not named on the listing); NSE not known to be included", nse_overlap_risk="UNKNOWN"),
    m("kronos_mini", 1, "financial_foundation", "Kronos-mini 4.1M (Kronos-Tokenizer-2k, context 2048)", "SOURCE_VERIFIED", "repo page read 18 Nov 2026 (MIT repo; weights licence not stated there); checkpoint SHA/size not read; not downloaded, loaded or run: it needs PyTorch plus third-party model code, and a retrospective test cannot be confirmatory on this history anyway",
      official_sources=["https://github.com/shiyu-coder/Kronos"], licence="repo MIT; weights licence NOT_VERIFIED", pretraining="K-line data from 'over 45 global exchanges' (not named; no cutoff stated)", nse_overlap_risk="UNKNOWN", release_date="paper 2025-08-02",
      inputs="OHLCV K-lines", output="sampled OHLCV paths", runtime="PyTorch (not installed)"),
    m("kronos_small", 1, "financial_foundation", "Kronos-small 24.7M (Kronos-Tokenizer-base, context 512)", "SOURCE_VERIFIED", "as Kronos-mini; the tokenizer differs from mini's and must be paired correctly",
      official_sources=["https://github.com/shiyu-coder/Kronos"], licence="repo MIT; weights licence NOT_VERIFIED", pretraining="same as Kronos-mini", nse_overlap_risk="UNKNOWN", release_date="paper 2025-08-02", inputs="OHLCV K-lines", output="sampled OHLCV paths", runtime="PyTorch (not installed)"),
    m("kronos_base", 2, "financial_foundation", "Kronos-base 102.3M", "DEFERRED_WITH_REASON", "conditional scale ablation; only if Small shows value", official_sources=["https://github.com/shiyu-coder/Kronos"], licence="repo MIT; weights licence NOT_VERIFIED"),
    m("kronos_large", 3, "financial_foundation", "Kronos-large 499.2M", "REJECTED", "the official page marks it not open-sourced: no checkpoint exists to use (CHECKPOINT_UNAVAILABLE)", official_sources=["https://github.com/shiyu-coder/Kronos"]),
    m("chronos2", 1, "general_foundation", "Chronos-2 (120M)", "LICENSE_VERIFIED", "model card read 18 Nov 2026: Apache-2.0, 120M, zero-shot univariate/multivariate/covariates, max context 8192, trained on Chronos Datasets, GIFT-Eval pretrain subset and synthetic data (NSE overlap unknown); its quoted throughput is on an NVIDIA A10G, not this Mac; no checkpoint revision read, not downloaded or run",
      official_sources=["https://huggingface.co/amazon/chronos-2"], licence="Apache-2.0", licence_verified=True, release_date="technical report 2025-10-17", pretraining="Chronos Datasets subset, GIFT-Eval pretrain subset, synthetic", nse_overlap_risk="UNKNOWN",
      inputs="return series (+covariates)", output="quantile forecasts", runtime="PyTorch / HF (not installed)"),
    m("tirex2", 1, "general_foundation", "TiRex-2 (82.5M; 38.4M active univariate)", "LICENSE_VERIFIED", "model card read 18 Nov 2026: Apache-2.0, safetensors and ONNX (numpy + onnxruntime, no PyTorch); trained on LOTSA and Chronos datasets; decontaminated variants g/gp/f exist for fair zero-shot comparison; paper July 2026; not downloaded or run",
      official_sources=["https://huggingface.co/NX-AI/TiRex-2"], licence="Apache-2.0", licence_verified=True, release_date="paper 2026-07-01 (arXiv 2607.01204)", pretraining="Salesforce/lotsa_data, autogluon/chronos_datasets", nse_overlap_risk="UNKNOWN",
      inputs="return series (+covariates)", output="quantile forecasts", runtime="ONNX runtime or PyTorch (not installed)"),
    m("timesfm25", 2, "general_foundation", "TimesFM 2.5 (200M, optional 30M quantile head)", "LICENSE_VERIFIED", "repo page read 18 Nov 2026: weights through 2.5 are Apache-2.0; the MLX backend is documented for 3.0 only, so Apple-Silicon support for 2.5 is UNVERIFIED; not downloaded or run",
      official_sources=["https://github.com/google-research/timesfm"], licence="Apache-2.0 (weights through 2.5)", licence_verified=True, nse_overlap_risk="UNKNOWN", runtime="PyTorch (not installed)"),
    m("timesfm3", 3, "general_foundation", "TimesFM 3.0", "DEFERRED_WITH_REASON", "weights carry a separate non-commercial, non-production licence; not a free substitute for 2.5; personal local use would still need its own review", official_sources=["https://github.com/google-research/timesfm"], licence="timesfm-non-commercial-license-v1.0"),
    m("moirai2", 2, "general_foundation", "Moirai-2.0-R-Small", "RESEARCHED", "reported CC-BY-NC-4.0 in the planner's report; not independently verified in this run", official_sources=["https://huggingface.co/Salesforce/moirai-2.0-R-small"]),
    m("fincast", 2, "financial_foundation", "FinCast (financial MoE)", "SOURCE_VERIFIED", "model card read: Apache-2.0 tag, Python 3.11+ and PyTorch 2.5+; checkpoint size, parameter count and pretraining cutoff NOT stated on the page; not downloaded", official_sources=["https://huggingface.co/Vincent05R/FinCast", "https://github.com/vincent05r/FinCast-fts"],
      licence="Apache-2.0 (tag)", pretraining="'over 20B financial time points' (sources not named; no cutoff)", nse_overlap_risk="UNKNOWN"),
    m("master", 2, "stock_ranking", "MASTER (AAAI 2024)", "RESEARCHED", "heavier cross-stock Transformer; the planner reports the official README discloses earlier validation-preprocessing inconsistencies (not re-read here)", official_sources=["https://github.com/SJTU-DMTai/MASTER"]),
    m("graph_family", 3, "graph", "HIST / AlphaMix / RankLSTM / FinGAT / other graph models", "DEFERRED_WITH_REASON", "no effective-dated relationship or concept graph exists; a static current graph would leak current knowledge into the past"),
    m("compact_seq", 2, "neural", "One compact TCN/GRU/TSMixer/PatchTST/N-HiTS model", "DEFERRED_WITH_REASON", "no new question that Ridge/Elastic Net cannot answer on this history"),
]

V3RUN = "v3-* run directory (private data); docs/forecasting/EXTENSION_RESULTS.md"
FMINFO = {  # id: (revision, checkpoint size, peak RSS MB, seconds per origin of 250 series, device, validation/locked/exposed RankIC, note)
    "chronos2": ("29ec3766d36d6f73f0696f85560a422f50e8498c", "456 MB", 1078, 0.7, "Apple GPU (MPS)", (0.0287, 0.0109, 0.0824), "weak; best of the four in the exposed year (13 origins)"),
    "tirex2": ("352636173653592b6dceb3fbeee9224ca97952a9", "315 MB", 905, 1.7, "Apple GPU (MPS)", (0.0250, 0.0110, 0.0574), "weak"),
    "timesfm25": ("1d952420fba87f3c6dee4f240de0f1a0fbc790e3", "882 MB", 2082, 13.1, "CPU", (0.0091, 0.0114, 0.0430), "weak; loaded through the official package, 2.5 weights (Apache-2.0)"),
    "kronos_small": ("901c26c1332695a2a8f243eb2f37243a37bea320 (+ tokenizer 0e0117387f39004a9016484a186a908917e22426)", "94 MB + 15 MB tokenizer", 583, 39.4, "Apple GPU (MPS)", (-0.0125, -0.0024, -0.0386), "indistinguishable from zero (SE ~0.02-0.03 per period); a noisy single-sample implementation (amendment V3-D2; one seed per chunk reused across origins)"),
}
by_id = {e["id"]: e for e in models}
for k, (rev, size, rss, lat, dev, ics, note) in FMINFO.items():
    e = by_id[k]
    e.update(status="ZERO_SHOT_EVALUATED", weight_revision=rev, checkpoint_size=size, evidence_label="RETROSPECTIVE_PRETRAINED_CHECKPOINT",
             mac_measurement={"peak_rss_mb": rss, "latency_s": lat, "date": "2026-11-19", "note": f"latency = seconds per origin of 250 series on {dev}; 16 GB MacBook Air M5"},
             results_ref={"run": V3RUN, "evidence_grade": "RETROSPECTIVE_PRETRAINED_CHECKPOINT", "holdout_state": "RETROSPECTIVE; the locked block was already consumed, so this is not confirmation"},
             reason=f"zero-shot, one fixed configuration, top-250 liquid stocks on a 20-session grid: RankIC validation {ics[0]:.4f}, locked {ics[1]:.4f}, exposed year {ics[2]:.4f} vs frozen v1 0.0329 / 0.0236 / 0.0571; none showed a detectable advantage over v1 (the 2023-25 test has ~36 origins: very low power); {note}")
NNRUN = "private-data nn/ and v4/ (nn-results-base.json, nn-results-long.json); docs/forecasting/NEURAL_AND_FEATURE_RESULTS.md"
NNREF = {"run": NNRUN, "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "WALK_FORWARD_2012_2026 (weekly origins, matured labels only); locked block already consumed, so not confirmation"}
NN_RESULTS = {  # id: (reason) -- local re-implementations trained on the 16 GB MacBook Air (torch 2.15 + MPS in an isolated venv); no official code or weights used
    "stockmixer": "LOCAL_REPRODUCTION (official repository has no licence, so no code was copied): StockMixer-style indicator/time/stock mixing, 3 seeds, refit every 126 sessions, weekly origins 2012-2026. Mean RankIC ALL 0.017 (base) / 0.022 (long profile) vs frozen v1 0.042; ablations SM_NOSTOCK 0.027/0.024 and SM_NOLIQ 0.026/0.029. NOT_SUPPORTED: far below v1 (it memorises stock slots, train loss ~0.4-0.6)",
    "divine": "LOCAL_REPRODUCTION, called DIVINE_STYLE (never DIVINE): StockMixer-style encoder plus masked-channel reconstruction auxiliary loss. Mean RankIC ALL 0.024 (long) vs v1 0.042; NOT_SUPPORTED. No official checkpoint was used",
    "master": "LOCAL_REPRODUCTION: MASTER-style market-guided gating, temporal attention and cross-stock attention. Mean RankIC ALL 0.043 (base) / 0.035 (long) vs v1 0.042; no uplift (p 0.48); NOT_SUPPORTED",
    "compact_seq": "2-layer GRU (hidden 32) on the same sequence input, 3 seeds. Mean RankIC ALL 0.019 (long) vs v1 0.042; NOT_SUPPORTED",
}
for k, why in NN_RESULTS.items():
    e = by_id[k]
    e.update(status="FULL_HISTORICAL_EVALUATION", reason=why, results_ref=NNREF, weight_revision="local-training-nn_run.py-sha256-d216f4b99d78", evidence_label="RECONSTRUCTED_PRICE_HINDCAST", runtime="PyTorch 2.15 on Apple MPS (isolated venv, local re-implementation)",
             mac_measurement={"peak_rss_mb": None, "latency_s": None, "date": "2026-11-19", "note": "long profile: roughly 7-18 minutes per 126-session refit with six runs sharing the machine; not a clean latency measurement"})
    if not e["official_sources"]:
        e["official_sources"] = ["repo: tools/personal/nn_run.py (local re-implementation)"]
RISKREF = {"run": "private-data v9/v9-results.json; docs/forecasting/NEURAL_AND_FEATURE_RESULTS.md (section v9); prospective: shadow/risk-predictions.ndjson", "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "WALK_FORWARD_2012_2026; consumed periods; prospective journal started 2026-11-19"}
models.append(m("ridge_risk", 0, "risk", "RIDGE_RISK (ridge on 12 trailing risk features, alpha 10) forecast of next-20-session variance", "FULL_HISTORICAL_EVALUATION",
                "v9: QLIKE 0.264 vs EWMA 0.346 and HAR 0.290 (ALL), 0.256 vs 0.328 / 0.280 (PIT250); Holm ~0 vs EWMA, 0.009 / 0.112 vs HAR; better in every period; NOT_SUPPORTED by the pre-registered rule (PIT250 vs HAR); journaled prospectively as EXPERIMENTAL, a risk measure not a return forecast",
                official_sources=["repo: backend/app/forecast/riskshadow.py, riskfeat.py (in-repo implementation)"], weight_revision="local-training-riskshadow.py-sha256-" + __import__("hashlib").sha256((ROOT / "backend/app/forecast/riskshadow.py").read_bytes()).hexdigest()[:12],
                results_ref=RISKREF, evidence_label="RECONSTRUCTED_PRICE_HINDCAST",
                mac_measurement={"peak_rss_mb": 2256, "latency_s": 28.0, "date": "2026-11-19", "note": "whole v9 study (both universes, 773 weekly origins, all fits) on the 16 GB MacBook Air M5, CPU only; re-run reproduced every number exactly"}))
NEWSREF = {"run": "private-data v10/v10-results.json; docs/forecasting/preregistration-long-v10-news-risk.json", "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "WALK_FORWARD_2012_2026 survivor panel; consumed periods; exploratory"}
models.append(m("news_fomc_risk", 0, "news_risk", "G = v9 ridge risk model + scheduled-FOMC proximity features (news pilot, registered separately from return/selection candidates)", "FULL_HISTORICAL_EVALUATION",
                "v10 matched ablation against B1 (v9 features): G better at 47.6% (ALL) / 47.8% (PIT250) of origins, winsorised mean QLIKE difference -0.0011 / -0.0007, positive in 36% of calendar years; NOT_SUPPORTED by the registered rule; says nothing about news content or ranking",
                official_sources=["repo: backend/app/forecast/newsfeat.py, tools/personal/fomc_schedule.py, tools/personal/long_v10_news.py (in-repo implementation); schedule from federalreserve.gov FOMC pages"],
                weight_revision="local-training-long_v10_news.py-sha256-" + __import__("hashlib").sha256((ROOT / "tools/personal/long_v10_news.py").read_bytes()).hexdigest()[:12], results_ref=NEWSREF, evidence_label="RECONSTRUCTED_PRICE_HINDCAST",
                mac_measurement={"peak_rss_mb": 2300, "latency_s": 6.0, "date": "2026-11-20", "note": "both universes, matched B1 and G fits at every refit, 773 weekly origins, CPU only"}))
EARNREF = {"run": "private-data v11/v11-results.json; docs/forecasting/preregistration-long-v11-earnings.json; docs/forecasting/final-plan/EARNINGS_PILOT.md", "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "WALK_FORWARD_2012_2026 survivor panel; consumed periods; exploratory; prospective records under EARN_F38E_v1 from 2026-11-19"}
models.append(m("earnings_f38e", 0, "earnings", "F38E = F30 (price + sector + delivery) + eight as-filed quarterly-results features (growth, acceleration, margins, loss flag, own-history proxy; none is a surprise)", "FULL_HISTORICAL_EVALUATION",
                "v11 matched-observation ablation against F30 (703 weekly origins, 2012-2025): ensemble RankIC difference -0.0012 (ALL, conservative p 0.72) / -0.0020 (PIT250, p 0.82); FUTILE by the registered rule in the primary, +2-session-delay and consolidated-only variants; the single features carry modest rank IC (up to +0.028) already absorbed by price/delivery features; survivor-conditioned, EXPLORATORY_HISTORICAL; restored 2025-26 coverage (v15, parser e2): pooled +0.0002 (ALL) / -0.0018 (PIT250) over 769 matched origins, FUTILE again; restored window alone (82 origins, 96% matched) +0.0117 [+0.0069, +0.0213] ALL (UNDERPOWERED: detectable 0.0107 above the 0.010 margin) and -0.0003 PIT250 (FUTILE), executable net return not better than F30; prospective shadow records (EARN_F38E_v1, origin 2026-11-20, 470 matched stocks) exist and none has matured",
                inputs="as-of daily OHLCV, sector and delivery features plus parsed as-filed quarterly results (XBRL 2018+, HTML summary pages 2012-2018) known at the origin", historical_data_eligibility="499 current-survivor securities, results documents 2012-2025 (delisted names not collected)",
                official_sources=["repo: backend/app/forecast/earnings.py, featstudy.py, earnshadow.py, tools/personal/long_v11_earnings.py (in-repo implementation); documents from the public NSE archive"],
                weight_revision="local-training-long_v11_earnings.py-sha256-" + __import__("hashlib").sha256((ROOT / "tools/personal/long_v11_earnings.py").read_bytes()).hexdigest()[:12], results_ref=EARNREF, evidence_label="RECONSTRUCTED_PRICE_HINDCAST",
                mac_measurement={"peak_rss_mb": 1915, "latency_s": 2640.0, "date": "2026-11-21", "note": "whole v11 study (primary + delay-2 + consolidated-only variants, both universes, 773 weekly origins) in one process on the 16 GB MacBook Air M5, CPU only; RSS read from ps at about 30 minutes, not a tracked peak"}))
import hashlib as _hl
DISTREF = {"run": "private-data v13/v13-results.json; docs/forecasting/preregistration-long-v13-distribution.json; docs/forecasting/final-plan/TOPSELECT_AND_DISTRIBUTION_RESULTS.md", "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "WALK_FORWARD_2013_2026 survivorship-reduced panel; consumed periods; exploratory; prospective records under DIST_RISK_v1 from the first origin whose entry open was still in the future"}
models.append(m("dist_risk_v1", 0, "return_distribution", "D_RISK = ridge risk-model scale x pooled standardised empirical quantiles of the 20-session executable log return (named-stock return range; candidate DIST_RISK_v1)", "FULL_HISTORICAL_EVALUATION",
                "v13 (715 weekly origins, ALL and PIT250): mean pinball loss +1.54% / +1.63% better than the stock's own 3-year history (conservative p 0.002 / 0.006), 90% range covers 90.1% / 90.1% (history 88.5% / 88.3%), 50% range 50.1% / 50.4%; ridge scale +1.0% over the EWMA scale; the median is not better than predicting zero; registered verdict INCONCLUSIVE because the range was wider than the under-covering history baseline by 0.08% / 1.2% (criterion mis-specified, rule not changed); development data only",
                inputs="as-of daily OHLCV risk features (riskfeat.py), trailing own-history quantiles; no earnings, news or sector input", output="five quantiles (5/25/50/75/95%) of log(close[t+20] / open[t+1])", historical_data_eligibility="about 2,260 securities including ended listings (PIT panel), as-of ALL and PIT250 universes",
                official_sources=["repo: backend/app/forecast/distshadow.py, riskshadow.py, riskfeat.py, tools/personal/long_v13_distribution.py (in-repo implementation)"],
                weight_revision="local-training-long_v13_distribution.py-sha256-" + _hl.sha256((ROOT / "tools/personal/long_v13_distribution.py").read_bytes()).hexdigest()[:12], results_ref=DISTREF, evidence_label="RECONSTRUCTED_PRICE_HINDCAST",
                mac_measurement={"peak_rss_mb": 2036, "latency_s": 60.0, "date": "2026-11-21", "note": "whole v13 study (both universes, 715 origins, all refits) CPU only on the 16 GB MacBook Air M5; one live emission over 487 stocks about 4 s"}))
TOPREF = {"run": "private-data v12/v12-results.json; docs/forecasting/preregistration-long-v12-topselect.json; docs/forecasting/final-plan/TOPSELECT_AND_DISTRIBUTION_RESULTS.md", "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "holdout_state": "WALK_FORWARD_2012_2026 survivorship-reduced panel; consumed periods; exploratory"}
models.append(m("topselect_t1", 0, "top_selection", "T1 = frozen learners (NN3, GBT, ElasticNet) trained on top-decile membership of the executable 20-session return (top-selection objective); E1 = same learners trained on the executable-target rank", "FULL_HISTORICAL_EVALUATION",
                "v12: top-20 mean 20-session return ALL T1 2.03% against momentum 1.90%, v1 1.56%, ensemble 1.44% (not significant); PIT250 T1 1.27% (no gain over the control, below v1 and momentum), net executable return worst in PIT250; overall rank correlation negative; E1 (alignment only) gain over the control bounded above by +0.09 / +0.03 points; both arms INCONCLUSIVE; 12-minus-1 momentum remains the serious comparator",
                inputs="the frozen price + sector + delivery feature set (F30) rank-normalised per origin", output="cross-sectional top-slice score (not a calibrated return)", historical_data_eligibility="about 2,260 securities including ended listings, as-of ALL and PIT250",
                official_sources=["repo: tools/personal/long_v12_topselect.py (in-repo implementation)"], weight_revision="local-training-long_v12_topselect.py-sha256-" + _hl.sha256((ROOT / "tools/personal/long_v12_topselect.py").read_bytes()).hexdigest()[:12], results_ref=TOPREF, evidence_label="RECONSTRUCTED_PRICE_HINDCAST",
                mac_measurement={"peak_rss_mb": 1300, "latency_s": 1500.0, "date": "2026-11-21", "note": "whole v12 study (three arms x two universes, 773 origins) CPU only; RSS read from ps during the run, not a tracked peak"}))
reg = {"schema": "TR_MODEL_REGISTRY_V1", "as_of": "2026-11-19", "machine": {"model": "MacBook Air (Apple silicon)", "ram_gib": 16, "cpu_cores": 10, "free_disk_gib": 74, "note": "capacity facts only; no model-specific latency or memory was measured"}}
reg["rules"] = "paper review, licence check or download is never an OOS evaluation; pretrained checkpoints released after an origin can only carry RETROSPECTIVE_PRETRAINED_CHECKPOINT or PROSPECTIVE_SHADOW evidence"
reg["models"] = models
errs = validate(reg)
if errs:
    raise SystemExit("registry invalid: " + "; ".join(errs))
(ROOT / "docs/forecasting/model-registry.json").write_text(json.dumps(reg, indent=1), encoding="utf-8")
print(len(models), "models written")
