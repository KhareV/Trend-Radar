#!/usr/bin/env python3
"""Renders docs/forecasting/LONG_HISTORY_RESULTS.md and a verdicts JSON from a long-run directory, applying the PRE-REGISTERED locked-test decision rule (preregistration-long.json) mechanically:
 (i) paired RankIC uplift over frozen v1 positive with conservative Holm p < 0.05; (ii) beats MOM63 and both negative controls; (iii) uplift keeps its sign in both halves of the locked period;
 (iv) positive net long-only excess over the net equal-weight universe (BASE, K=20) with a positive sign in both halves of the rebalance periods. Anything else is NOT_SUPPORTED, with the failed clauses listed."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast.research import holm       # noqa: E402

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
f = lambda x, d=3: "—" if x is None else f"{x:.{d}f}"           # noqa: E731
CANDIDATES = ("RIDGE", "ELASTICNET", "GBT", "NN3", "ENSEMBLE")
CONTROLS = ("RANDOM_CONTROL", "ELASTICNET_SHUFFLED")


def econ_halves(econ: dict, model: str, key="BASE/K20"):
    sc = econ["scenarios"][key]
    a, b = sc.get(model), sc.get("EW_UNIVERSE_net")
    if not a or not b:
        return None
    ra, rb = np.array(a["period_returns"]), np.array(b["period_returns"])
    ex = ra - rb
    h = len(ex) // 2
    return {"net_total": a["net_total_return"], "ew_net_total": b["net_total_return"], "excess_total": a["net_total_return"] - b["net_total_return"], "periods": len(ex),
            "first_half_mean_excess": float(ex[:h].mean()) if h else None, "second_half_mean_excess": float(ex[h:].mean()), "turnover_x_capital": a["turnover_x_capital"], "costs_inr": a["costs_inr"]}


def main(run: Path) -> None:
    val = json.loads((run / "validation-results.json").read_text())
    fr = json.loads((run / "frozen-choices.json").read_text())
    L = ["# Long-history results (19 Nov 2026)", "",
         f"Run `{run.name}` (private data). Pre-registration `preregistration-long.json` sha256 `{fr['prereg_sha256'][:16]}…`; frozen choices sha256 `{fr['sha256'][:16]}…` written at `{fr['frozen_utc']}` BEFORE the locked stage. Evidence grade RECONSTRUCTED_PRICE_HINDCAST on a CURRENT-SURVIVOR universe (can bias momentum-type results upward); benchmark = equal-weight eligible universe (^NSEI/^CRSLDX are price indices, shown as reference only). Matched cohort: only securities the frozen v1 could score, for every model.", "",
         "## Validation (2019-01 → labels ending before 2023-01; the only period used to choose settings)", "", "| model (H20) | mean RankIC | p (conservative, one-sided) | blocks | share of origins > 0 |", "|---|---|---|---|---|"]
    for n, v in sorted(val["H20"]["summary"].items()):
        if "#" in n and n.split("#")[1] != str(fr["chosen"][n.split("#")[0]]["index"]):
            continue
        L.append(f"| {n} | {f(v.get('mean_ic'), 4)} | {f(v.get('p_conservative'))} | {v.get('blocks', '—')} | {f(v.get('share_positive'), 2)} |")
    L += ["", f"Chosen (one of six settings per family, by validation RankIC at 20 sessions): {json.dumps({k: v['index'] for k, v in fr['chosen'].items()})}; ensemble members: {fr['ensemble_members']}. Grid fits counted in the family: {fr['trials']['grid_fits']}.", ""]
    verdicts, rows = {}, []
    for stage in ("locked", "exposed"):
        fp = run / f"{stage}-results.json"
        if not fp.exists():
            continue
        r = json.loads(fp.read_text())
        title = "Locked test (2023-01-02 → labels end before 2025-10-16): evaluated once, nothing tuned" if stage == "locked" else "Exposed recent year (2025-10-16 →): DEVELOPMENT_EXPOSED, NOT confirmation"
        L += [f"## {title}", ""]
        for hid, h in r["horizons"].items():
            if "models" not in h:
                L += [f"### {hid}: {h.get('state')} ({h.get('origins')} origins)", ""]
                continue
            L += [f"### {hid}: {h['origins']} origins {h['first']} → {h['last']}", "", "| model | mean RankIC | p (cons., one-sided) | blocks | uplift vs v1 (mean, p cons., one-sided) | uplift vs MOM63 | IC 1st half | IC 2nd half |", "|---|---|---|---|---|---|---|---|"]
            for n, v in sorted(h["models"].items()):
                pv, pm, hv = h["paired_vs_v1"].get(n), h["paired_vs_MOM63"].get(n), h["halves"][n]
                L.append(f"| {n} | {f(v.get('mean_ic'), 4)} | {f(v.get('p_conservative'))} | {v.get('blocks', '—')} | {'—' if not pv else f(pv.get('mean_diff'), 4) + ', ' + f(pv.get('p_conservative'))} | {'—' if not pm else f(pm.get('mean_diff'), 4)} | {f(hv['first_half_mean_ic'], 4)} | {f(hv['second_half_mean_ic'], 4)} |")
            L.append("")
        if "track_b_h20" in r:
            tb = r["track_b_h20"]
            L += [f"Track B at 20 sessions ({tb['origins']} origins): Brier base {tb['mean_brier']['base']:.4f}, logistic {tb['mean_brier']['logit']:.4f}, boosted {tb['mean_brier']['hgb']:.4f}; Brier skill vs base rate: logistic {tb['brier_skill_logit']:.4f}, boosted {tb['brier_skill_hgb']:.4f}; boosted calibration slope {tb['calibration_hgb']['slope']:.2f} (halves {tb['calibration_hgb_first_half']['slope']:.2f} / {tb['calibration_hgb_second_half']['slope']:.2f}), mean predicted {tb['calibration_hgb']['mean_pred']:.3f} vs realised {tb['calibration_hgb']['realised']:.3f}.", ""]
        if "economics" in r:
            e = r["economics"]
            L += [f"Economics: {e['periods']} rebalance periods ({e['rebalance_origins'][0]} … {e['rebalance_origins'][-1]}), trades at the next open, costs.py scenarios, exit costs charged. NSEI price-index reference total return over the span (no dividends): {f(e.get('nsei_price_index_reference_total_return'))}.", "",
                  "| scenario/K | model | net total return | costs Rs | turnover x capital |", "|---|---|---|---|---|"]
            for key in ("BASE/K20", "OPTIMISTIC/K20", "CONSERVATIVE/K20", "BASE/K10", "BASE/K30"):
                for m, x in sorted(e["scenarios"][key].items()):
                    L.append(f"| {key} | {m} | {100 * x['net_total_return']:.1f}% | {x['costs_inr']:.0f} | {x['turnover_x_capital']:.1f} |")
            L.append("")
        if stage == "locked":
            h20 = r["horizons"].get("H20", {})
            ps = [(m, h, r["horizons"][h]["paired_vs_v1"][m].get("p_conservative")) for h in r["horizons"] if "paired_vs_v1" in r["horizons"][h] for m in r["horizons"][h]["paired_vs_v1"]]
            valid = [(m, h, p) for m, h, p in ps if p is not None]
            m_total = len(valid) + fr["trials"]["grid_fits"] + 36              # + validation grid fits + 36 earlier looks counted as p=1
            adj = holm([p for _, _, p in valid] + [1.0] * (m_total - len(valid)))[: len(valid)]
            holm_p = {(m, h): a for (m, h, _), a in zip(valid, adj)}
            for m in CANDIDATES:
                if m not in h20.get("models", {}):
                    continue
                pv = h20["paired_vs_v1"].get(m, {})
                c1 = (pv.get("mean_diff") or 0) > 0 and holm_p.get((m, "H20"), 1) < 0.05
                mom = h20["paired_vs_MOM63"].get(m, {})
                ic = h20["models"][m].get("mean_ic", -9)
                c2 = (mom.get("mean_diff") or 0) > 0 and all(ic > h20["models"][c]["mean_ic"] for c in CONTROLS if c in h20["models"])
                hv = h20["halves"][m]; hv1 = h20["halves"]["V1"]
                c3 = (hv["first_half_mean_ic"] - hv1["first_half_mean_ic"]) > 0 and (hv["second_half_mean_ic"] - hv1["second_half_mean_ic"]) > 0
                eh = econ_halves(r["economics"], m) if "economics" in r else None
                c4 = bool(eh and eh["excess_total"] > 0 and (eh["first_half_mean_excess"] or 0) > 0 and eh["second_half_mean_excess"] > 0)
                failed = [n for n, ok in (("(i) paired uplift over v1 with Holm p<0.05", c1), ("(ii) beats MOM63 and both controls", c2), ("(iii) uplift positive in both halves", c3), ("(iv) positive net excess in both halves", c4)) if not ok]
                verdicts[m] = {"verdict": "PROMISING_LOCAL" if not failed else "NOT_SUPPORTED", "failed_clauses": failed, "holm_p_uplift_vs_v1_h20": holm_p.get((m, "H20")), "economics": eh}
                rows.append(f"| {m} | {verdicts[m]['verdict']} | {f(holm_p.get((m, 'H20')))} | {'; '.join(failed) or 'none'} | {('net ' + f(eh['net_total'], 3) + ' vs EW ' + f(eh['ew_net_total'], 3)) if eh else '—'} |")
            L += ["### Pre-registered decision rule applied to the locked test (H20)", "", f"Holm family = {m_total} (locked paired tests + validation grid fits + 36 earlier same-data looks as p=1).", "", "| model | verdict | Holm p (uplift vs v1) | failed clauses | economics (BASE, K=20) |", "|---|---|---|---|---|"] + rows + [""]
    ph = None
    if (run / "posthoc-results.json").exists():
        ph = json.loads((run / "posthoc-results.json").read_text())
        ab, ec = ph["ablation_ridge_h20"], ph["economics_posthoc"]
        L += ["## Post-hoc diagnostics of the locked block (added after the independent review; descriptive, change no verdict)", "",
              "These are further looks at the already-consumed locked block (`holdout_exposure.json`). They can only lower confidence.", "",
              "**1. Survivorship signature.** The frozen Ridge at 20 sessions, with feature columns removed (a zeroed rank feature carries no information):", "", "| features | mean RankIC | p (conservative, one-sided) |", "|---|---|---|"]
        for k, v in ab.items():
            L.append(f"| {k.replace('_', ' ')} | {f(v.get('mean_ic'), 4)} | {f(v.get('p_conservative'))} |")
        L += ["", "About half of the learned ranking signal rides on `log_traded_value` (smaller, less liquid names did better), the classic signature of a universe made of TODAY'S survivors; without it the signal is not statistically distinguishable from zero. Top-20 picks sit at a low traded-value percentile.", "",
              "**2. RankIC by 63-session block (frozen Ridge, H20):** " + ", ".join(f"{b['from'][:7]}: {b['mean_ic']:+.3f}" for b in ph["ridge_ic_by_63_session_block"]) + ". The signal fades through 2024-25 and is negative in several late blocks.", "",
              f"**3. Null distributions instead of single draws.** Random scores: mean RankIC {ph['random_score_mean_ic_distribution']['mean']:+.4f}, 95th percentile {ph['random_score_mean_ic_distribution']['p95']:.4f}, 99th {ph['random_score_mean_ic_distribution']['p99']:.4f} ({ph['random_score_mean_ic_distribution']['n']} seeds). Shuffled-label elastic net: 95th percentile {ph['shuffled_label_elasticnet_mean_ic_distribution']['p95']:.4f}, maximum {ph['shuffled_label_elasticnet_mean_ic_distribution']['max']:.4f} ({ph['shuffled_label_elasticnet_mean_ic_distribution']['n']} shuffles). The single-draw controls in the tables above were weak: RANDOM_CONTROL was one lucky seed, and ELASTICNET_SHUFFLED had all-zero weights (IC exactly 0) for about half of the locked period, so clause (ii) was not a meaningful test; this table replaces it. The learned models' 0.040 exceeds both null ranges but is not far outside the shuffled-label spread.", "",
              f"**4. The equal-weight benchmark was artifacted.** With the flat Rs15.34 per-scrip DP fee applied to about 200 tiny trims per rebalance, the net equal-weight figure fell to {ec['ew_net_with_flat_dp']:.1%}; without that fee it is {ec['ew_net_without_flat_dp']:.1%} (gross {ec['ew_gross']:.1%}). A random top-20 portfolio averages {ec['random_top20_net_total_return_distribution']['mean']:.1%} (sd {ec['random_top20_net_total_return_distribution']['sd']:.1%}, 5th-95th percentile {ec['random_top20_net_total_return_distribution']['p05']:.0%}-{ec['random_top20_net_total_return_distribution']['p95']:.0%}) over the same 31 periods, so the earlier 'random 95%' was a lucky seed. The ^NSEI price index (no dividends) returned {ec['nsei_price_index_return_over_the_same_periods']:.1%} over the same periods versus about 89% for the equal-weight SURVIVOR universe: the survivor universe itself is hugely flattered, so no portfolio number in this study is evidence of achievable returns. Pre-registered clause (iv) used the artifacted benchmark; it is amended (not used for the verdict, which already fails clause (i)).", ""]
    (ROOT / "docs/forecasting/LONG_HISTORY_RESULTS.md").write_text("\n".join(L), encoding="utf-8")
    (run / "verdicts.json").write_text(json.dumps(verdicts, indent=1, default=float, allow_nan=False))
    summ = {"schema": "TR_LONG_SUMMARY_V1", "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "universe": "CURRENT_SURVIVOR_CONDITIONED", "frozen_utc": fr["frozen_utc"], "frozen_sha256": fr["sha256"], "prereg_sha256": fr["prereg_sha256"], "stages": {}, "verdicts": {}}
    for stage in ("locked", "exposed"):
        fp = run / f"{stage}-results.json"
        if not fp.exists():
            continue
        r = json.loads(fp.read_text())
        hz = {}
        for hid, h in r["horizons"].items():
            if "models" not in h:
                continue
            hz[hid] = {"origins": h["origins"], "first": h["first"], "last": h["last"], "models": [{"model": n, "mean_ic": v.get("mean_ic"), "p_conservative": v.get("p_conservative"), "blocks": v.get("blocks"),
                       "uplift_vs_v1": (h["paired_vs_v1"].get(n) or {}).get("mean_diff"), "uplift_p": (h["paired_vs_v1"].get(n) or {}).get("p_conservative")} for n, v in sorted(h["models"].items())]}
        tb = r.get("track_b_h20")
        summ["stages"][stage] = {"horizons": hz, "track_b": None if not tb else {"brier_skill_boosted": tb["brier_skill_hgb"], "brier_skill_logistic": tb["brier_skill_logit"], "calibration_slope": tb["calibration_hgb"]["slope"]}}
    if ph:
        summ["posthoc"] = {"ridge_ic_all_features": ph["ablation_ridge_h20"]["all_features"].get("mean_ic"), "ridge_ic_without_liquidity_feature": ph["ablation_ridge_h20"]["without_log_traded_value"].get("mean_ic"),
                           "ridge_p_without_liquidity_feature": ph["ablation_ridge_h20"]["without_log_traded_value"].get("p_conservative"), "random_ic_p99": ph["random_score_mean_ic_distribution"]["p99"],
                           "ew_survivor_universe_gross": ph["economics_posthoc"]["ew_gross"], "nsei_price_index_same_periods": ph["economics_posthoc"]["nsei_price_index_return_over_the_same_periods"]}
    summ["verdicts"] = {m: {"verdict": v["verdict"], "failed": v["failed_clauses"]} for m, v in verdicts.items()}
    (run / "long-summary.json").write_text(json.dumps(summ, indent=1, default=float, allow_nan=False))
    latest = BASE / "hindcast-latest"
    latest.mkdir(parents=True, exist_ok=True)
    (latest / "long-summary.json").write_text((run / "long-summary.json").read_text())
    print(json.dumps({k: v["verdict"] for k, v in verdicts.items()}))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else sorted(BASE.glob("long-*"))[-1])
