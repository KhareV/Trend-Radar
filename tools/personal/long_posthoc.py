#!/usr/bin/env python3
"""POST-HOC DESCRIPTIVE diagnostics of the locked block (added after the independent review of 19 Nov 2026). These are further looks at already-consumed data: they change NO model, setting or verdict, may only
lower confidence, and are recorded in holdout_exposure.json. Contents: (1) feature ablation of the frozen Ridge (survivorship signature), (2) RankIC by 63-session block, (3) null DISTRIBUTIONS for the
random and shuffled-label controls instead of one draw, (4) the equal-weight benchmark with and without the flat per-scrip DP fee, random-portfolio distribution, and an aligned ^NSEI price-index reference."""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import costs as C                                    # noqa: E402
from app.forecast import longrun as LR                                 # noqa: E402
from app.forecast import panelfeat as PF                               # noqa: E402
from app.forecast.hindcast import Data, spearman                       # noqa: E402
from app.forecast.hindcast_run import _simulate, rebalance_schedule     # noqa: E402
from long_run import BASE, load_all, v1_cache                          # noqa: E402


def main(run: Path, n_shuffle: int = 30, n_random: int = 200, n_random_port: int = 60) -> None:
    fr = json.loads((run / "frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    probe = LR.Study(p, f, "x", 1)
    end = probe.date_idx(LR.EXPOSED_START)
    st = LR.Study(p, f, "locked", end)
    v1 = v1_cache(p, f, run, LR.VAL_START)
    h = 20
    origins = st.stage_origins(LR.LOCKED_START, end, h)
    um = {i: np.isfinite(v1[i]) for i in origins}
    ridge = {"RIDGE": {"kind": "RIDGE", "setting": fr["chosen"]["RIDGE"]["setting"]}}
    out: dict = {"schema": "TR_LONG_POSTHOC_V1", "status": "POST_HOC_DESCRIPTIVE", "changes_no_verdict": True, "origins": len(origins)}

    # (1) ablation (zero a rank-feature column = no information from it)
    cols = {n: j for j, n in enumerate(PF.FEATURES)}
    sets = {"all_features": [], "without_log_traded_value": ["log_traded_value"], "without_liquidity_vol_beta_range": ["log_traded_value", "vol21", "vol63", "vol252", "beta63", "idio_vol63", "range21", "max_ret21"]}
    out["ablation_ridge_h20"] = {}
    base_cache = {i: st.origin(i) for i in st.origins}                         # every origin's features, as the frozen run saw them
    ics_all = None
    for name, drop in sets.items():
        st.cache, st.ycache = {}, {}
        for i, (idx, Xr, ctx, tv) in base_cache.items():
            X2 = Xr.copy()
            for d in drop:
                X2[:, cols[d]] = np.where(np.isfinite(X2[:, cols[d]]), 0.0, np.nan)       # a zeroed rank feature carries no information
            st.cache[i] = (idx, X2, ctx, tv)
        sc = st.scores(ridge, h, origins, v1)
        ics = LR.ic_series(st, sc, ["RIDGE"], origins, h, um)["RIDGE"]
        out["ablation_ridge_h20"][name] = LR.summarise_ic(*ics, h)
        if name == "all_features":
            ics_all = ics
    st.cache, st.ycache = dict(base_cache), {}

    # (2) IC by calendar block of 63 sessions
    blocks = {}
    for i, ic in zip(*ics_all):
        blocks.setdefault((i - origins[0]) // 63, []).append((p.dates[i], ic))
    out["ridge_ic_by_63_session_block"] = [{"from": b[0][0], "to": b[-1][0], "mean_ic": float(np.mean([x for _, x in b])), "n": len(b)} for _, b in sorted(blocks.items())]

    # (3) null distributions
    rng = np.random.default_rng(20261119)
    rand_means = []
    for _ in range(n_random):
        ic_list = []
        for i in origins:
            idx = st.origin(i)[0]
            y = st.label(i, h)
            s = np.full(len(p.tickers), np.nan)
            s[idx] = rng.standard_normal(len(idx))
            m = np.isfinite(s) & np.isfinite(y) & um[i]
            ic = spearman(np.where(m, s, np.nan), np.where(m, y, np.nan))
            if ic is not None:
                ic_list.append(ic)
        rand_means.append(float(np.mean(ic_list)))
    out["random_score_mean_ic_distribution"] = {"n": n_random, "mean": float(np.mean(rand_means)), "p95": float(np.percentile(rand_means, 95)), "p99": float(np.percentile(rand_means, 99)), "sd": float(np.std(rand_means))}
    en = fr["chosen"]["ELASTICNET"]["setting"]
    refit_at, trained_origins, tr, models = None, [], None, []
    shuf_means = np.zeros(n_shuffle)
    counts = 0
    for i in origins:
        if refit_at is None or i - refit_at >= LR.REFIT:
            refit_at = i
            tr = st.train(i, h, seed=i + h)
            fns = []
            for k in range(n_shuffle):
                yy = tr[1].copy()
                np.random.default_rng(1000 * k + i).shuffle(yy)
                fns.append(LR.fit_predictor("ELASTICNET", en, tr[0], yy, seed=k))
        idx, Xr, _, _ = st.origin(i)
        y = st.label(i, h)
        for k in range(n_shuffle):
            s = np.full(len(p.tickers), np.nan)
            s[idx] = fns[k](Xr[idx])
            m = np.isfinite(s) & np.isfinite(y) & um[i]
            ic = spearman(np.where(m, s, np.nan), np.where(m, y, np.nan))
            shuf_means[k] += ic if ic is not None else 0.0
        counts += 1
    shuf = shuf_means / counts
    out["shuffled_label_elasticnet_mean_ic_distribution"] = {"n": n_shuffle, "mean": float(shuf.mean()), "p95": float(np.percentile(shuf, 95)), "max": float(shuf.max()), "degenerate_zero_weight_runs": int(np.sum(np.abs(shuf) < 1e-9))}

    # (4) economics: EW variants, random-portfolio distribution, aligned index reference
    sched = rebalance_schedule(origins, h, end - 1)
    data = Data(p.dates, p.tickers, p.open, p.close, p.volume)
    mom = st.scores({"MOM63": {"kind": "BASELINE", "name": "MOM63"}}, h, sched, None)
    store = {("MOM63", 20, i): (mom[("MOM63", i)], f["tv"][:, i]) for i in sched}
    base = C.SCENARIOS["BASE"]
    nodp = dataclasses.replace(base, dp_sell_flat_inr=0.0)
    out["economics_posthoc"] = {"periods": len(sched),
                                "ew_gross": _simulate(data, store, sched, "EW_UNIVERSE", base, 20, h)["net_total_return"], "ew_net_with_flat_dp": _simulate(data, store, sched, "EW_UNIVERSE", base, 20, h, ew_costs=True)["net_total_return"],
                                "ew_net_without_flat_dp": _simulate(data, store, sched, "EW_UNIVERSE", nodp, 20, h, ew_costs=True)["net_total_return"]}
    rets = []
    for k in range(n_random_port):
        r = np.random.default_rng(5000 + k)
        st2 = {("RANDOM_CONTROL", 20, i): (np.where(np.isfinite(mom[("MOM63", i)]), r.standard_normal(len(p.tickers)), np.nan), f["tv"][:, i]) for i in sched} | store
        rets.append(_simulate(data, st2, sched, "RANDOM_CONTROL", base, 20, h)["net_total_return"])
    out["economics_posthoc"]["random_top20_net_total_return_distribution"] = {"n": n_random_port, "mean": float(np.mean(rets)), "sd": float(np.std(rets)), "p05": float(np.percentile(rets, 5)), "p95": float(np.percentile(rets, 95))}
    ref = 1.0
    for i in sched:
        ref *= p.bench[i + 1 + h] / p.bench[i + 1]
    out["economics_posthoc"]["nsei_price_index_return_over_the_same_periods"] = float(ref - 1.0)
    (run / "posthoc-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    print(json.dumps({k: v for k, v in out.items() if k != "ridge_ic_by_63_session_block"}, indent=1, default=float)[:3000])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
