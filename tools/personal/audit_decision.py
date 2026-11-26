#!/usr/bin/env python3
"""Decision artifact of the 22 Nov 2026 accuracy audit: before (replay-v18, stored panel) versus after (replay-v18b, the same panel with the exchange-verified price-basis corrections of split_corrections.py), in one table:
typical miss of the four forecasts, paired gains with block intervals, coverage, the bound that the REMAINING unresolved and flagged rows put on the corrected result, the stability of the registered futility bound across bootstrap seeds, and the top-20 comparison against simple momentum
(reported separately). Writes replay-v18/audit/audit-decision.json and merges a compact 'audit' block into replay-v18/replay-summary.json (the displayed run). Local files only; no journal is touched."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import replay_earnings as RE                              # noqa: E402
import accuracy_audit as AA                               # noqa: E402
from app.forecast import execsim as EX                    # noqa: E402
from app.forecast import inference as INF                 # noqa: E402
from long_run import BASE                                 # noqa: E402
from long_v12_topselect import pick_metrics               # noqa: E402
from pit_rescore import annualised                        # noqa: E402

H = 20
SEEDS = range(12)
COR = BASE / "replay-v18" / "audit" / "corrections.json"


def version(dirname: str, corrected: bool):
    RE.OUT = BASE / dirname
    os.environ["TR_PRICE_BASIS"] = "" if corrected else "off"
    inputs = RE.build_inputs()                                        # panel (corrected when requested) + the F30 feature stack, exactly as the replay used them
    return inputs[0], inputs[1], RE.exec_log(inputs[0])


def momentum_and_remaining(dirname: str, corrected: bool) -> dict:
    p, f30, ylog = version(dirname, corrected)
    D = len(p.dates)
    data = EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume)
    unresolved_idx: dict[int, list[int]] = {}
    ev = json.loads((BASE / "replay-v18" / "audit" / "split-bhav-live.json").read_text())
    fixed = {(c["ticker"], c["index"]) for c in json.loads(COR.read_text())} if corrected else set()
    for e in ev:
        if (e["ticker"], e["index"]) not in fixed:
            unresolved_idx.setdefault(p.tickers.index(e["ticker"]), []).append(e["index"])
    fl = AA.Flags(p)
    out = {}
    for u in RE.UNIVERSES:
        d = RE.OUT / u
        man = [json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()]
        sc = {m: {} for m in ("R_EARN", "R_BASE", "MOM")}
        um = {}
        rows_w = {"all": 0.0}
        T = len(man)
        unres_w = {b: 0.0 for b in ("R_BASE", "ZERO", "HIST_MEAN")}
        unres_rows = 0
        any_w = {b: 0.0 for b in ("R_BASE", "ZERO", "HIST_MEAN")}
        any_rows = 0
        probe = [i for i in RE.LR.Study(p, f30, "dev", D).origins if p.dates[i] >= RE.START]
        og, cum_l, cum_s, cum_n = RE.expanding_log_mean(p, u, f30, ylog, probe)
        for r in man:
            i = r["origin_index"]
            z = np.load(d / "gen" / r["predictions_file"])
            rows = z["rows"]
            N = len(p.tickers)
            mask = np.zeros(N, bool)
            mask[rows] = True
            um[i] = mask
            for m in ("R_EARN", "R_BASE"):
                s_ = np.full(N, np.nan)
                s_[rows] = z[f"pred_{m}"]
                sc[m][i] = s_
            mom = np.full(N, np.nan)
            mom[rows] = f30["X"]["mom12_1"][rows, i]
            sc["MOM"][i] = mom
            y = ylog[rows, i]
            ok = np.isfinite(y) & np.isfinite(z["pred_R_BASE"]) & np.isfinite(z["pred_R_EARN"])
            if ok.sum() < 40:
                continue
            rr = rows[ok]
            act = (np.exp(y[ok]) - 1.0) * 100.0
            k = int(np.searchsorted(og, i - H - 2, side="right"))
            hm = (np.exp(cum_l[k - 1] / cum_n[k - 1]) - 1.0) * 100.0
            pe = (np.exp(z["pred_R_EARN"][ok]) - 1.0) * 100.0
            fc = {"R_BASE": (np.exp(z["pred_R_BASE"][ok]) - 1.0) * 100.0, "ZERO": np.zeros(int(ok.sum())), "HIST_MEAN": np.full(int(ok.sum()), hm)}
            w = 1.0 / (T * len(act))
            crossing = np.zeros(len(rr), bool)
            for n_, kk in enumerate(rr):
                if kk in unresolved_idx and any(i + 1 <= d_ <= i + H for d_ in unresolved_idx[kk]):
                    crossing[n_] = True
            anyflag = np.any(list(fl.flags_at(rr, i, act).values()), axis=0)
            unres_rows += int(crossing.sum())
            any_rows += int(anyflag.sum())
            for b in unres_w:
                md = np.abs(pe - fc[b])
                unres_w[b] += float((w * md * crossing).sum())
                any_w[b] += float((w * md * anyflag).sum())
        oi = [r["origin_index"] for r in man]
        pm = {m: pick_metrics(data, p.close, sc[m], um, oi) for m in sc}
        com = sorted(set(pm["R_EARN"]) & set(pm["MOM"]) & set(pm["R_BASE"]))

        def paired(a, b):
            dd = np.array([pm[a][i]["m1"] - pm[b][i]["m1"] for i in com])
            lo, hi = INF.block_ci_mean(dd, 0.95, 26, 3000)
            return {"mean_diff_pp": float(dd.mean() * 100), "ci95_block_pp": [float(lo * 100), float(hi * 100)], "share_of_dates_better": float((dd > 0).mean())}
        cfg = EX.ExecConfig(capital=2.5e6, n_names=20, spacing=5, slippage_bps_per_side=10.0, terminal_haircut=0.0, start=oi[0])
        runs = {m: EX.simulate(data, {i: sc[m][i] for i in oi}, um, cfg) for m in ("R_EARN", "R_BASE", "MOM")}
        first = max(r_["first_session"] for r_ in runs.values())
        end = min(int(np.where(np.isfinite(r_["nav"]))[0].max()) for r_ in runs.values())
        out[u] = {"top20_mean_20_session_return_pct": {m: float(np.mean([pm[m][i]["m1"] for i in com]) * 100) for m in pm}, "dates": len(com), "R_EARN_minus_MOM": paired("R_EARN", "MOM"), "R_EARN_minus_R_BASE": paired("R_EARN", "R_BASE"),
                  "net_annualised_pct_after_costs": {m: float(annualised(r_["nav"][first], r_["nav"][end], end - first) * 100) for m, r_ in runs.items()},
                  "remaining_unresolved_break_rows": unres_rows, "remaining_unresolved_max_change_pp": unres_w, "remaining_any_flag_rows": any_rows, "remaining_any_flag_max_change_pp": any_w}
    # futility bound stability for the registered primary comparison (ALL, matched, R_EARN vs R_BASE)
    d = RE.OUT / "ALL"
    man = [json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()]
    dd = []
    for r in man:
        z = np.load(d / "gen" / r["predictions_file"])
        i = r["origin_index"]
        y = ylog[z["rows"], i]
        if z["matched"].sum() < RE.MIN_MATCHED:
            continue
        a = RE.per_origin_stats(z["pred_R_BASE"], y, z["matched"])
        b = RE.per_origin_stats(z["pred_R_EARN"], y, z["matched"])
        dd.append((a["mse_rel"], b["mse_rel"]))
    dd = np.array(dd)
    diff, base = dd[:, 0] - dd[:, 1], dd[:, 0].mean()
    ub = [INF.futility(diff, 0.001 * base, 0.95, 26, 6000, seed=s)["upper_one_sided"] / base * 100 for s in SEEDS]
    out["registered_futility_bound_pct_across_12_seeds"] = {"relative_reduction_pct": float(diff.mean() / base * 100), "min": float(min(ub)), "max": float(max(ub)), "seeds_below_margin": int(sum(x < 0.1 for x in ub)), "margin_pct": 0.1}
    return out


def main() -> None:
    R = BASE
    acc0, acc1 = json.loads((R / "replay-v18/accuracy.json").read_text()), json.loads((R / "replay-v18b/accuracy.json").read_text())
    res0, res1 = json.loads((R / "replay-v18/v18-results.json").read_text()), json.loads((R / "replay-v18b/v18-results.json").read_text())
    cor = json.loads(COR.read_text())
    table = {}
    for u in RE.UNIVERSES:
        a0, a1 = acc0["universes"][u], acc1["universes"][u]
        table[u] = {"coverage_before": a0["stocks_per_date"], "coverage_after": a1["stocks_per_date"],
                    "mae_pp": {f: [a0["forecasts"][f]["mae_pp"], a1["forecasts"][f]["mae_pp"]] for f in RE.FORECASTS}, "bias_pp": {f: [a0["forecasts"][f]["bias_pp"], a1["forecasts"][f]["bias_pp"]] for f in RE.FORECASTS},
                    "rmse_pp": {f: [a0["forecasts"][f]["rmse_pp"], a1["forecasts"][f]["rmse_pp"]] for f in RE.FORECASTS},
                    "paired_gain_pp": {k: {"before": a0["paired"][k]["mae_improvement_pp"], "after": a1["paired"][k]["mae_improvement_pp"], "ci95_before": a0["paired"][k]["ci95_block_pp"], "ci95_after": a1["paired"][k]["ci95_block_pp"]} for k in ("R_EARN vs R_BASE", "R_EARN vs ZERO", "R_EARN vs HIST_MEAN")},
                    "earnings_replay_relative_error_reduction_pct": [res0["universes"][u]["paired_primary"]["R_EARN vs R_BASE"]["relative"] * 100, res1["universes"][u]["paired_primary"]["R_EARN vs R_BASE"]["relative"] * 100],
                    "registered_futility_upper95_pct": [res0["universes"][u]["paired_primary"]["R_EARN vs R_BASE"]["futility_upper95_relative"] * 100, res1["universes"][u]["paired_primary"]["R_EARN vs R_BASE"]["futility_upper95_relative"] * 100]}
    before = momentum_and_remaining("replay-v18", False)
    after = momentum_and_remaining("replay-v18b", True)
    out = {"schema": "TR_ACCURACY_AUDIT_DECISION_V1", "corrections_applied": [{k: c[k] for k in ("ticker", "date", "ratio", "basis")} for c in cor], "verdict_before": res0["decision"]["verdict"], "verdict_after": res1["decision"]["verdict"], "table": table, "momentum_and_remaining_before": before, "momentum_and_remaining_after": after}
    (R / "replay-v18/audit/audit-decision.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    fs_b, fs_a = before["registered_futility_bound_pct_across_12_seeds"], after["registered_futility_bound_pct_across_12_seeds"]
    compact = {"audited": "2026-11-22", "corrections": out["corrections_applied"], "verdict_before": out["verdict_before"], "verdict_after": out["verdict_after"],
               "typical_miss_pp": {u: {f: table[u]["mae_pp"][f] for f in RE.FORECASTS} for u in RE.UNIVERSES}, "gain_over_hist_mean_pp": {u: [table[u]["paired_gain_pp"]["R_EARN vs HIST_MEAN"]["before"], table[u]["paired_gain_pp"]["R_EARN vs HIST_MEAN"]["after"]] for u in RE.UNIVERSES},
               "relative_error_reduction_pct": {u: table[u]["earnings_replay_relative_error_reduction_pct"] for u in RE.UNIVERSES}, "futility_bound_pct": {"before": [fs_b["min"], fs_b["max"]], "after": [fs_a["min"], fs_a["max"]], "margin": 0.1, "seeds_below_margin_after": fs_a["seeds_below_margin"], "seeds": 12},
               "eligible_per_date": {u: [table[u]["coverage_before"]["eligible_mean"], table[u]["coverage_after"]["eligible_mean"]] for u in RE.UNIVERSES},
               "remaining_max_change_pp": {u: {"unresolved_break_rows": after[u]["remaining_unresolved_break_rows"], "unresolved_vs_hist_mean": after[u]["remaining_unresolved_max_change_pp"]["HIST_MEAN"], "all_flagged_rows": after[u]["remaining_any_flag_rows"], "all_flagged_vs_hist_mean": after[u]["remaining_any_flag_max_change_pp"]["HIST_MEAN"]} for u in RE.UNIVERSES},
               "top20_vs_simple_momentum": {u: {"after": {"dates": after[u]["dates"], "mean_return_pct": after[u]["top20_mean_20_session_return_pct"], "earnings_minus_momentum_pp": after[u]["R_EARN_minus_MOM"], "net_annualised_pct": after[u]["net_annualised_pct_after_costs"]},
                                               "before": {"mean_return_pct": before[u]["top20_mean_20_session_return_pct"], "earnings_minus_momentum_pp": before[u]["R_EARN_minus_MOM"]}} for u in RE.UNIVERSES},
               "unresolved": "breaks without an exchange bar (2007-2010 and one 2008 security) and the CG Power 2019-02-14 exchange reference adjustment (ratio 1.425, not a customary split) stay uncorrected and visible; scheme/demerger drops (ABFRL, TMPV, VEDL, JSL, MFSL, ABREL) are genuine price falls where the holder receives other shares and are not corrected"}
    (R / "replay-v18b" / "audit-compact.json").write_text(json.dumps(compact, indent=1, default=float, allow_nan=False))
    print("written; verdict", out["verdict_before"], "->", out["verdict_after"])


if __name__ == "__main__":
    main()
