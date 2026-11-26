#!/usr/bin/env python3
"""Audit of the 407-date accuracy comparison (handoff section 21). Stages:
  reproduce : recompute the typical miss of the four forecasts from the SAVED predictions with an independent implementation and compare with replay-v18/accuracy.json to 1e-9; reconcile the paired gain over the historical average.
  bound     : for FIXED predictions the contribution of one stock-date to the paired advantage, |baseline - actual| - |model - actual| (simple-return pp), lies in [-|model - baseline|, +|model - baseline|] whatever the true outcome:
              the largest possible change from correcting any set of rows is therefore sum(w * |model - baseline|) over those rows (date weights 1/(T n_t)). Computed for several FLAG sets (fixed before the run, below).
  verify    : trace the most influential flagged rows from both sides, the most extreme outcomes and a seeded sample of UNFLAGGED rows to dated source records (stored raw and adjusted prices, the provider's split and dividend columns, the exchange's
              announcements); verdicts GENUINE_EXTREME / ACTION_CONSISTENT / UNEXPLAINED / NO_ANOMALY; nothing is changed on disk apart from files under replay-v18/audit/.
FLAGS (defined before any result): EXTREME (20-session actual return <= -50% or >= +100%), BIGDAY (a single session of the window with |adjusted log return| > 0.25), ADJ_MISMATCH (a session of the window where the adjusted return differs from the return implied by
the raw closes plus the recorded split and dividend by more than 3% in log terms), ACTION (a split or a dividend above 5% of the previous raw close inside the window), ENTRYGAP (|log(open(e+1)/close(e))| > 0.15), ZEROVOL (zero volume at the entry or the exit session).
Usage: backend/.venv312/bin/python tools/personal/accuracy_audit.py [reproduce|bound|verify|all]. Local files only; the weekly journals and the original artifacts are never written."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

os.environ.setdefault("TR_PRICE_BASIS", "off")                          # the audit examines the UNCORRECTED stored panel

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import replay_earnings as RE                              # noqa: E402
from app.forecast import auditbounds as AB                # noqa: E402
import split_verify_bhav as SV                           # noqa: E402
import split_verify as SVV                               # noqa: E402
from long_run import BASE                                # noqa: E402

H = 20
OUT = BASE / "replay-v18" / "audit"
SEED = 20261122
FORECASTS = ("R_BASE", "R_EARN", "ZERO", "HIST_MEAN")
FLAGS = ("EXTREME", "BIGDAY", "ADJ_MISMATCH", "ACTION", "ENTRYGAP", "ZEROVOL")
ACTION_WORDS = ("bonus", "split", "sub-division", "subdivision", "dividend", "amalgamation", "merger", "demerger", "scheme of arrangement", "buyback", "buy-back", "rights issue", "delist", "record date", "ex-date", "capital reduction")


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def load_actions(p) -> tuple[np.ndarray, np.ndarray]:
    N, D = len(p.tickers), len(p.dates)
    idx = {d: i for i, d in enumerate(p.dates)}
    div, spl = np.zeros((N, D)), np.zeros((N, D))
    for k, t in enumerate(p.tickers):
        try:
            with gzip.open(BASE / "history-max" / f"{t}.csv.gz", "rt", encoding="utf-8") as fh:
                df = pd.read_csv(fh, index_col=0, parse_dates=True)
        except OSError:
            continue
        df = df[~df.index.duplicated(keep="last")]
        for col, arr in (("Dividends", div), ("Stock Splits", spl)):
            if col in df.columns:
                s = df[col].fillna(0.0)
                for d, v in s[s != 0].items():
                    j = idx.get(d.strftime("%Y-%m-%d"))
                    if j is not None:
                        arr[k, j] = float(v)
    return div, spl


class Flags:
    """per-session arrays and prefix sums so that any window can be tested in O(1)."""

    def __init__(self, p):
        D = len(p.dates)
        self.p = p
        self.div, self.spl = load_actions(p)
        c, rc = p.close, p.raw_close
        with np.errstate(all="ignore"):
            self.day = np.full(c.shape, np.nan)
            self.day[:, 1:] = np.log(c[:, 1:] / c[:, :-1])
            # the provider's raw Close is ALREADY split-adjusted (only dividends separate it from Adj Close), so a recorded split must not be applied again
            r = np.ones_like(self.spl)
            prev_raw = np.full(c.shape, np.nan)
            prev_raw[:, 1:] = rc[:, :-1]
            expected = np.full(c.shape, np.nan)
            expected[:, 1:] = (rc[:, 1:] * r[:, 1:]) / (prev_raw[:, 1:] - self.div[:, 1:])
            self.dev = np.full(c.shape, np.nan)
            self.dev[:, 1:] = np.log(c[:, 1:] / c[:, :-1]) - np.log(expected[:, 1:])
            self.act_day = ((self.spl > 0) & (self.spl != 1.0)) | (np.nan_to_num(self.div / prev_raw) > 0.05)
        pre = lambda m: np.concatenate([np.zeros((m.shape[0], 1)), np.cumsum(np.nan_to_num(m.astype(float)), axis=1)], axis=1)      # noqa: E731
        self.c_big, self.c_dev, self.c_act = pre(np.abs(self.day) > 0.25), pre(np.abs(self.dev) > 0.03), pre(self.act_day)

    def window(self, c: np.ndarray, rows: np.ndarray, e: int) -> np.ndarray:
        return c[rows, e + H + 1] - c[rows, e + 1]                      # sessions e+1 .. e+H

    def flags_at(self, rows: np.ndarray, e: int, act_pct: np.ndarray) -> dict[str, np.ndarray]:
        p = self.p
        with np.errstate(all="ignore"):
            gap = np.abs(np.log(p.open[rows, e + 1] / p.close[rows, e])) > 0.15
        return {"EXTREME": (act_pct <= -50.0) | (act_pct >= 100.0), "BIGDAY": self.window(self.c_big, rows, e) > 0, "ADJ_MISMATCH": self.window(self.c_dev, rows, e) > 0, "ACTION": self.window(self.c_act, rows, e) > 0,
                "ENTRYGAP": gap, "ZEROVOL": (p.volume[rows, e + 1] == 0) | (p.volume[rows, e + H] == 0)}


def collect(universe: str, p, ylog, hist_mean_pp: dict[int, float], fl: Flags) -> dict:
    d = RE.OUT / universe
    man = [json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()]
    recs = []
    for r in man:
        i = r["origin_index"]
        if i not in hist_mean_pp:
            continue
        z = np.load(d / "gen" / r["predictions_file"])
        rows = z["rows"]
        y = ylog[rows, i]
        ok = np.isfinite(y) & np.isfinite(z["pred_R_BASE"]) & np.isfinite(z["pred_R_EARN"])
        if ok.sum() < 40:
            continue
        rr = rows[ok]
        act = (np.exp(y[ok]) - 1.0) * 100.0
        fc = {"R_BASE": (np.exp(z["pred_R_BASE"][ok]) - 1.0) * 100.0, "R_EARN": (np.exp(z["pred_R_EARN"][ok]) - 1.0) * 100.0, "ZERO": np.zeros(int(ok.sum())), "HIST_MEAN": np.full(int(ok.sum()), hist_mean_pp[i])}
        recs.append({"i": i, "rows": rr, "act": act, "fc": fc, "flags": fl.flags_at(rr, i, act), "eligible": int(len(rows)), "with_outcome": int(ok.sum())})
    return {"recs": recs}


def main() -> None:
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    inputs = RE.build_inputs()
    p, f30 = inputs[0], inputs[1]
    ylog = RE.exec_log(p)
    saved = json.loads((BASE / "replay-v18" / "accuracy.json").read_text())
    fl = Flags(p)
    log("flags built")
    result: dict = {"schema": "TR_ACCURACY_AUDIT_V1", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "original_artifacts_sha256": {"accuracy.json": hashlib.sha256((BASE / "replay-v18" / "accuracy.json").read_bytes()).hexdigest()[:16]}, "universes": {}}
    cases_all = []
    for u in RE.UNIVERSES:
        probe_origins = [i for i in RE.LR.Study(p, f30, "dev", len(p.dates)).origins if p.dates[i] >= RE.START]
        og, cum_l, cum_s, cum_n = RE.expanding_log_mean(p, u, f30, ylog, probe_origins)
        man_origins = [json.loads(l)["body"]["origin_index"] for l in (RE.OUT / u / "generation.ndjson").read_text().splitlines() if l.strip()]
        hm = {}
        for i in man_origins:
            k = int(np.searchsorted(og, i - H - 2, side="right"))
            if k and cum_n[k - 1] >= 1000:
                hm[i] = (np.exp(cum_l[k - 1] / cum_n[k - 1]) - 1.0) * 100.0
        col = collect(u, p, ylog, hm, fl)
        recs = col["recs"]
        T = len(recs)
        ur: dict = {"dates": T, "first": p.dates[recs[0]["i"]], "last": p.dates[recs[-1]["i"]]}
        # ---------- reproduce
        mae = {f: np.array([np.abs(r["fc"][f] - r["act"]).mean() for r in recs]) for f in FORECASTS}
        bias = {f: np.array([(r["fc"][f] - r["act"]).mean() for r in recs]) for f in FORECASTS}
        mse = {f: np.array([((r["fc"][f] - r["act"]) ** 2).mean() for r in recs]) for f in FORECASTS}
        ur["reproduced"] = {f: {"mae_pp": float(mae[f].mean()), "bias_pp": float(bias[f].mean()), "rmse_pp": float(np.sqrt(mse[f].mean()))} for f in FORECASTS}
        diffs = {f: max(abs(ur["reproduced"][f][k] - saved["universes"][u]["forecasts"][f][k]) for k in ("mae_pp", "bias_pp", "rmse_pp")) for f in FORECASTS}
        ur["max_abs_difference_from_saved"] = diffs
        gain = mae["HIST_MEAN"] - mae["R_EARN"]
        ur["gain_over_hist_mean"] = {"mean_pp_full_precision": float(gain.mean()), "saved_pp": saved["universes"][u]["paired"]["R_EARN vs HIST_MEAN"]["mae_improvement_pp"], "mae_hist_mean": float(mae["HIST_MEAN"].mean()), "mae_earn": float(mae["R_EARN"].mean()),
                                     "pooled_pair_weighted_pp": float(sum(np.abs(r["fc"]["HIST_MEAN"] - r["act"]).sum() - np.abs(r["fc"]["R_EARN"] - r["act"]).sum() for r in recs) / sum(len(r["act"]) for r in recs)), "dates_better": float((gain > 0).mean())}
        # ---------- bound
        w = [np.full(len(r["act"]), 1.0 / (T * len(r["act"]))) for r in recs]
        bound = {}
        for base in ("R_BASE", "ZERO", "HIST_MEAN"):
            c = [AB.contribution(r["fc"]["R_EARN"], r["fc"][base], r["act"]) for r in recs]
            md = [np.abs(r["fc"]["R_EARN"] - r["fc"][base]) for r in recs]
            G = float(sum((wi * ci).sum() for wi, ci in zip(w, c)))
            entry = {"gain_pp": G, "range_of_gain_if_every_row_were_wrong_pp": [-float(sum((wi * mi).sum() for wi, mi in zip(w, md))), float(sum((wi * mi).sum() for wi, mi in zip(w, md)))], "flags": {}}
            for name in (*FLAGS, "ANY"):
                msk = [(np.any([r["flags"][f] for f in FLAGS], axis=0) if name == "ANY" else r["flags"][name]) for r in recs]
                share = float(sum((wi * m).sum() for wi, m in zip(w, msk)))
                up = float(sum((wi * m * (mi - ci)).sum() for wi, m, mi, ci in zip(w, msk, md, c)))
                dn = float(sum((wi * m * (ci + mi)).sum() for wi, m, mi, ci in zip(w, msk, md, c)))
                entry["flags"][name] = {"share_of_weight": share, "rows": int(sum(m.sum() for m in msk)), "gain_range_after_any_correction_pp": [G - dn, G + up], "max_abs_change_pp": float(max(up, dn))}
            bound[base] = entry
        ur["bound_R_EARN_vs"] = bound
        ur["coverage"] = {"eligible_per_date": float(np.mean([r["eligible"] for r in recs])), "with_outcome_per_date": float(np.mean([r["with_outcome"] for r in recs])), "rows_without_outcome_or_prediction": int(sum(r["eligible"] - r["with_outcome"] for r in recs))}
        # ---------- verify: choose cases (ALL universe only)
        if u == "ALL":
            rng = np.random.default_rng(SEED)
            infl = []
            for t, r in enumerate(recs):
                anyf = np.any([r["flags"][f] for f in FLAGS], axis=0)
                m = np.maximum.reduce([np.abs(r["fc"]["R_EARN"] - r["fc"][b]) for b in ("R_BASE", "ZERO", "HIST_MEAN")])
                for s in np.where(anyf)[0]:
                    c_z = abs(r["fc"]["ZERO"][s] - r["act"][s]) - abs(r["fc"]["R_EARN"][s] - r["act"][s])
                    infl.append((float(w[t][s] * m[s]), t, int(s), float(c_z)))
            infl.sort(reverse=True)
            fav_model = [x for x in infl if x[3] > 0][:8]
            fav_base = [x for x in infl if x[3] < 0][:8]
            extremes = sorted(((float(r["act"][s]), t, int(s)) for t, r in enumerate(recs) for s in range(len(r["act"]))), key=lambda x: -abs(np.log1p(x[0] / 100.0)))[:8]
            unflagged = [(t, int(s)) for t, r in enumerate(recs) for s in np.where(~np.any([r["flags"][f] for f in FLAGS], axis=0))[0]]
            samp = [unflagged[k] for k in sorted(rng.choice(len(unflagged), 30, replace=False))]
            for tag, lst in (("FLAGGED_FAVOURS_MODEL", [(a[1], a[2]) for a in fav_model]), ("FLAGGED_FAVOURS_ZERO_BASELINE", [(a[1], a[2]) for a in fav_base]), ("MOST_EXTREME_OUTCOMES", [(a[1], a[2]) for a in extremes]), ("UNFLAGGED_SEEDED_SAMPLE", samp)):
                for t, s in lst:
                    cases_all.append({"group": tag, "rec": recs[t], "t": t, "s": s})
            ur["flag_counts_by_type"] = {name: int(sum(r["flags"][name].sum() for r in recs)) for name in FLAGS}
            ur["rows_total"] = int(sum(len(r["act"]) for r in recs))
        result["universes"][u] = ur
        log(u, "reproduced; max |diff| from saved", max(diffs.values()), "| gain over hist mean", ur["gain_over_hist_mean"]["mean_pp_full_precision"])
    if stage in ("verify", "all"):
        result["cases"] = [trace(c, p, fl) for c in cases_all]
    (OUT / "audit.json").write_text(json.dumps(result, indent=1, default=float, allow_nan=False))
    log("written", OUT / "audit.json")


def announcements(sym: str, a: str, b: str) -> list[dict]:
    fn = BASE / "nse-announcements" / f"{sym}.json.gz"
    if not fn.exists():
        return []
    rows = json.loads(gzip.decompress(fn.read_bytes()))
    out = []
    for r in rows:
        d = (r.get("sort_date") or "")[:10]
        if a <= d <= b:
            txt = ((r.get("attchmntText") or "") + " " + (r.get("desc") or "")).lower()
            if any(wd in txt for wd in ACTION_WORDS) or (r.get("desc") in ("Dividend", "Record Date", "Corporate Action")):
                out.append({"date": d, "desc": r.get("desc"), "text": (r.get("attchmntText") or "")[:180], "file": r.get("attchmntFile")})
    return out[:6]


def trace(c: dict, p, fl: Flags) -> dict:
    r, s = c["rec"], c["s"]
    k, e = int(r["rows"][s]), r["i"]
    sym = p.tickers[k]
    days = range(e + 1, e + H + 1)
    big = [(p.dates[d], round(float(fl.day[k, d]), 3)) for d in days if np.isfinite(fl.day[k, d]) and abs(fl.day[k, d]) > 0.25]
    dev = [(p.dates[d], round(float(fl.dev[k, d]), 3)) for d in days if np.isfinite(fl.dev[k, d]) and abs(fl.dev[k, d]) > 0.03]
    acts = [(p.dates[d], "split" if fl.spl[k, d] else "dividend", float(fl.spl[k, d] or fl.div[k, d])) for d in days if fl.spl[k, d] or fl.div[k, d]]
    vol_win = p.volume[k, e + 1: e + H + 1]
    vol_before = np.nanmedian(p.volume[k, max(0, e - 60): e + 1])
    ann = announcements(sym[:-3] if sym.endswith(".NS") else sym, p.dates[e], p.dates[e + H + 3] if e + H + 3 < len(p.dates) else p.dates[-1])
    raw_ratio = float(p.raw_close[k, e + H] / p.raw_close[k, e]) if np.isfinite(p.raw_close[k, e]) and np.isfinite(p.raw_close[k, e + H]) else None
    adj_ratio = float(p.close[k, e + H] / p.close[k, e])
    # exchange check: the stored window return against the exchange's own entry/exit bars (bhavcopy), and each big day against the exchange's bar of that day
    sym0 = sym[:-3] if sym.endswith(".NS") else sym
    be, bx = SV.bar(p.dates[e + 1], sym0), SV.bar(p.dates[e + H], sym0)
    exch_ratio = (bx["close"] / be["open"]) if (be and bx and be["open"] > 0) else None
    stored_ratio = float(p.raw_close[k, e + H] / p.open[k, e + 1] * (p.close[k, e + 1] / p.raw_close[k, e + 1])) if np.isfinite(p.raw_close[k, e + H]) and np.isfinite(p.open[k, e + 1]) else None
    bigcls = []
    for dstr, _ in big:
        ev = SV.verify_event({"ticker": sym, "index": p.dates.index(dstr), "date": dstr}, p)
        bigcls.append((dstr, ev["bhav_class"]))
    unexplained = [x for x in dev if not any(a[0] == x[0] for a in acts)]
    if unexplained:
        verdict = "UNEXPLAINED_ADJUSTMENT_MISMATCH"
    elif any(cl in ("EARLY_ADJUSTED_BAR", "UNADJUSTED_HISTORY") for _, cl in bigcls):
        verdict = "VERIFIED_PRICE_BASIS_DEFECT (exchange bars: " + ", ".join(f"{d} {cl}" for d, cl in bigcls) + ")"
    elif any(cl == "NO_EXCHANGE_BAR" for _, cl in bigcls) and any(SVV.records(sym0) and any(abs((__import__("datetime").datetime.strptime(rr.get("exDate") or "01-Jan-1900", "%d-%b-%Y").date() - __import__("datetime").date.fromisoformat(dstr)).days) <= 3 and SVV.parse_ratio(rr.get("subject") or "")[0] == "SCHEME" for rr in SVV.records(sym0)) for dstr, _ in big):
        verdict = "SCHEME_VERIFIED_BY_EXCHANGE_RECORD (demerger/arrangement: the holder receives other shares; price return is not the shareholder return; NOT corrected)"
    elif any(cl == "NO_EXCHANGE_BAR" for _, cl in bigcls) or (big and not bigcls):
        verdict = "UNRESOLVED (no exchange bar for the break)"
    elif any(cl in ("SCHEME_OR_OTHER_ADJUSTED_REFERENCE", "UNRESOLVED") for _, cl in bigcls):
        verdict = "UNRESOLVED_OR_SCHEME (exchange reference adjusted)"
    elif big:
        verdict = "GENUINE_EXTREME (exchange bar shows the same move)"
    elif exch_ratio is not None and stored_ratio is not None and abs(np.log(exch_ratio / stored_ratio)) < 0.03 and abs(np.log1p(r["act"][s] / 100.0)) > np.log(2.0):
        verdict = "GENUINE_EXTREME (exchange entry and exit bars reproduce the window return)"
    elif acts and not dev:
        verdict = "ACTION_ADJUSTED_CONSISTENTLY"
    elif exch_ratio is not None and stored_ratio is not None and abs(np.log(exch_ratio / stored_ratio)) > 0.03:
        verdict = "UNRESOLVED (stored window return differs from the exchange bars)"
    else:
        verdict = "NO_ANOMALY"
    return {"group": c["group"], "ticker": sym, "origin": p.dates[e], "entry": f"{p.dates[e + 1]} open {p.open[k, e + 1]:.2f}", "exit": f"{p.dates[e + H]} close {p.close[k, e + H]:.2f}", "actual_pp": round(float(r["act"][s]), 3),
            "forecast_pp": {f: round(float(r["fc"][f][s]), 3) for f in FORECASTS}, "adjusted_window_ratio": round(adj_ratio, 4), "raw_window_ratio": None if raw_ratio is None else round(raw_ratio, 4), "big_days": big, "adjustment_mismatch_days": dev, "recorded_actions": acts,
            "window_volume_max_over_prior_median": round(float(np.nanmax(vol_win) / max(vol_before, 1)), 2) if len(vol_win) else None, "announcements": ann, "flags": [f for f in FLAGS if bool(r["flags"][f][s])], "verdict": verdict}


if __name__ == "__main__":
    main()
