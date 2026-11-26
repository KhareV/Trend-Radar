#!/usr/bin/env python3
"""D2 at cutoff: could an issuer reporting calendar reconstructed from filings that had ALREADY ARRIVED at the forecast cutoff have identified the stocks whose 20-session return range needed adjustment?
Registered design: docs/forecasting/preregistration-d2-calendar-at-cutoff-v1.json (hash checked on every run). EXPLORATORY_HISTORICAL; local files only; nothing journaled; no frozen contract touched.
Stages (gated in code, each writes a verdict file bound to the registration hash):
  0  reproduction anchor: original label rule on the older listing must give the d2check class counts, qualifying origins (457 / 431) and coverage means
  A  RETURN-BLIND flag quality against the actual label (no return, interval or score is read), controls N1/N2, Friday-grid and delta sensitivities
  B  the frozen incumbent D_RISK on the rows the flag would have selected at issuance (no model fitted)
  C  (NOT run unless the A and B verdict files say PASS for this registration hash)
Usage: d2_calendar.py --stage 0|A|B|all   Output: private-data/research/d2cal/"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from app.forecast import reportcal as RC                 # noqa: E402
from app.forecast import riskshadow as RS                # noqa: E402
import long_v17_intervals as V17                         # noqa: E402
from long_v17_intervals import H, HIST_MIN, HIST_SPAN, HIST_STEP, QS, REFIT, START, UStudy, PIT, exec_log_returns, in_season, load_panel, terciles   # noqa: E402

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
OUT = BASE / "d2cal"
PREREG = ROOT / "docs/forecasting/preregistration-d2-calendar-at-cutoff-v1.json"
RECOVERED = OUT / "recovered/d2check-results.json"
PRIMARY_END = "2024-09-30"
LATER_END = "2026-03-31"
SEED = 20261122
UNIVERSES = ("ALL", "PIT250")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def prereg_hash() -> str:
    d = json.loads(PREREG.read_text())
    h = d.pop("sha256_of_body_without_hash")
    if hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != h:
        raise SystemExit("STOP: the registration file does not match its own hash")
    return h


def ci(series, lo_q=0.95):
    s = np.asarray([x for x in series if x is not None and np.isfinite(x)], dtype=float)
    if len(s) < 5:
        return {"mean": float("nan"), "ci95": [float("nan"), float("nan")], "n": int(len(s))}
    lo, hi = INF.block_ci_mean(s, lo_q, 13, 4000, 0)
    return {"mean": float(s.mean()), "ci95": [float(lo), float(hi)], "n": int(len(s))}


# ----------------------------------------------------------------------------------------------- incumbent (copy of long_v17_intervals.derive that keeps the row indices; verified against v13 before use)
def derive(p, f, b, ylog, origins, uni):
    D = len(p.dates)
    st = UStudy(p, f, "dev", D, uni, ())
    N = len(p.tickers)
    elig = np.zeros((N, D), dtype=bool)
    um = {}
    for i in origins:
        um[i] = st.universe_mask(i)
        elig[:, i] = um[i]
    ltv = f["X"]["log_traded_value"]
    per, refit_at, params, zq = {}, None, None, None
    for i in origins:
        if refit_at is None or i - refit_at >= REFIT:
            try:
                params = RS.fit_risk(b, elig, i, origins)
            except ValueError:
                continue
            refit_at = i
            zr, ze, yy = [], [], []
            for j in RS.train_origins(origins, i):
                m = elig[:, j] & b.x_ok[:, j] & b.clean[:, j] & np.isfinite(ylog[:, j])
                if not m.any():
                    continue
                fc = RS.predict_risk(params, b, elig, j)
                vr, ve = fc["RIDGE_RISK"][m], fc["EWMA"][m]
                good = np.isfinite(vr) & np.isfinite(ve) & (vr > 0) & (ve > 0)
                y = ylog[m, j][good]
                zr.append(y / np.sqrt(H * vr[good]))
                ze.append(y / np.sqrt(H * ve[good]))
                yy.append(y)
            zr, ze, yy = np.concatenate(zr), np.concatenate(ze), np.concatenate(yy)
            zq = {"r": np.quantile(zr, QS), "e": np.quantile(ze, QS), "pool": np.quantile(yy, QS)}
        if params is None:
            continue
        fc = RS.predict_risk(params, b, elig, i)
        y = ylog[:, i]
        hc = np.arange(max(0, i - 22 - HIST_SPAN), i - 22 + 1)[::-1][::HIST_STEP]
        hist = ylog[:, hc]
        nh = np.isfinite(hist).sum(1)
        base = um[i] & np.isfinite(y) & b.x_ok[:, i] & np.isfinite(fc["RIDGE_RISK"]) & np.isfinite(fc["EWMA"]) & (fc["RIDGE_RISK"] > 0) & (fc["EWMA"] > 0) & (nh >= HIST_MIN)
        idx = np.where(base & b.clean[:, i])[0]
        if len(idx) < 100:
            continue
        Q = {"D_RISK": np.sqrt(H * fc["RIDGE_RISK"][idx])[:, None] * zq["r"][None, :], "D_EWMA": np.sqrt(H * fc["EWMA"][idx])[:, None] * zq["e"][None, :],
             "B_POOL": np.tile(zq["pool"], (len(idx), 1)), "B_HIST": np.nanquantile(hist[idx], QS, axis=1).T}
        per[i] = {"y": y[idx], "Q": Q, "vol": terciles(np.sqrt(H * fc["EWMA"][idx])), "liq": terciles(ltv[idx, i]), "season": in_season(p.dates[i + 1], p.dates[i + H]), "year": p.dates[i][:4], "idx": idx}
    return per


# ----------------------------------------------------------------------------------------------- flags
def flags_for(events_by_tick, all_events, tick, dates, origins, delta=0, market_cache=None):
    """F (0 F0, 1 F1, 2 NP) and M (0/1) for every stock at every origin; reads only filings stamped at or before the cutoff."""
    N = len(tick)
    F = {i: np.full(N, 2, dtype=np.int8) for i in origins}
    M = {i: np.zeros(N, dtype=np.int8) for i in origins}
    for i in origins:
        cut, ent, ext = (dt.date.fromisoformat(dates[k]) for k in (i, i + 1, i + 20))
        key = (cut, )
        if market_cache is not None and key in market_cache:
            ml = market_cache[key]
        else:
            ml = RC.market_lags(all_events, dt.datetime.combine(cut, RC.CLOSE))
            if market_cache is not None:
                market_cache[key] = ml
        for k in range(N):
            f, m = RC.known_flag(events_by_tick.get(tick[k], {}), ml, cut, ent, ext, delta)
            F[i][k] = {"F0": 0, "F1": 1, "NP": 2}[f]
            M[i][k] = 1 if m == "M1" else 0
    return F, M


def perf(flag, ins, non, d, min_n=5):
    """pi1 = P(INSIDE | flagged), pi0 = P(INSIDE | unflagged), recall, false-alarm rate, informedness J on the rows with `d` True; NaN where a denominator is below min_n."""
    f1, f0 = d & flag, d & ~flag
    e, n = d & ins, d & non
    nan = float("nan")
    pi1 = (ins & f1).sum() / (ins | non)[f1].sum() if (ins | non)[f1].sum() >= min_n else nan
    pi0 = (ins & f0).sum() / (ins | non)[f0].sum() if (ins | non)[f0].sum() >= min_n else nan
    rec = (flag & e).sum() / e.sum() if e.sum() >= min_n else nan
    far = (flag & n).sum() / n.sum() if n.sum() >= min_n else nan
    return {"pi1": pi1, "pi0": pi0, "gap": pi1 - pi0, "recall": rec, "far": far, "J": rec - far}


def window_origins(dates, origins, lo_excl, hi_incl):
    return [i for i in origins if lo_excl < dates[i + 20] <= hi_incl]


# ----------------------------------------------------------------------------------------------- context
class Ctx:
    def __init__(self):
        t0 = time.time()
        self.p = load_panel()
        self.D = len(self.p.dates)
        self.f = PF.compute(self.p)
        z = np.load(PIT / "v1_composite.npz")
        self.origins = [i for i in LR.Study(self.p, self.f, "dev", self.D).origins if self.p.dates[i] >= START and i + 21 < self.D and str(i) in z.files]
        self.b = RS.Built(self.p)
        self.ylog = exec_log_returns(self.p)
        self.dates = list(self.p.dates)
        self.tick = [str(x) for x in self.p.tickers]
        self.ev_old = RC.load_events(str(BASE / "nse-results"))
        self.ev_all = RC.load_events(str(BASE / "nse-results"), str(BASE / "nse-integrated"))
        self.flat_old = {s: RC.sorted_events(e) for s, e in self.ev_old.items()}
        self.flat_all = {s: RC.sorted_events(e) for s, e in self.ev_all.items()}
        self.per = {}
        log("context ready", len(self.origins), "origins", len(self.tick), "tickers", round(time.time() - t0), "s")

    def derived(self, uni):
        if uni not in self.per:
            t0 = time.time()
            per = derive(self.p, self.f, self.b, self.ylog, self.origins, uni)
            ois = sorted(per)
            chk = V17.check_v13(V17.cohort_tables(per, ois), ois, uni)
            log(uni, "derived", len(ois), "origins", round(time.time() - t0), "s; v13 check", chk)
            if not chk["ok"]:
                raise SystemExit("STOP: re-derivation does not reproduce v13")
            self.per[uni] = (per, ois, chk)
        return self.per[uni]

    def labels(self, i, idx, which):
        ev, fl = (self.ev_old, self.flat_old) if which == "old" else (self.ev_all, self.flat_all)
        o, h = [], []
        for k in idx:
            a, b = RC.label_pair(ev.get(self.tick[k]) or {}, self.dates, i, fl.get(self.tick[k]))
            o.append(a)
            h.append(b)
        return np.array(o), np.array(h)


# ----------------------------------------------------------------------------------------------- stage 0
def stage0(cx, H0):
    rec = json.loads(RECOVERED.read_text())
    out = {"prereg_sha256": H0, "recovered_results_sha256": hashlib.sha256(RECOVERED.read_bytes()).hexdigest(), "universes": {}}
    ok = True
    for uni in UNIVERSES:
        per, ois, chk = cx.derived(uni)
        counts = dict.fromkeys(("INSIDE", "PRE_ENTRY", "AMBIGUOUS", "NONE", "UNKNOWN"), 0)
        qual, dA, dB = 0, [], []
        for i in ois:
            if cx.dates[i + 20] > PRIMARY_END:
                continue
            lab, _ = cx.labels(i, per[i]["idx"], "old")
            for c in counts:
                counts[c] += int((lab == c).sum())
            e, n = lab == "INSIDE", lab == "NONE"
            if e.sum() < 10 or n.sum() < 10:
                continue
            qual += 1
            Q, y = per[i]["Q"]["D_RISK"], per[i]["y"]
            c50 = ((y >= Q[:, 1]) & (y <= Q[:, 3])).astype(float)
            dA.append(c50[e].mean())
            dB.append(c50[n].mean())
        r = rec["universes"][uni]
        same_counts = counts == r["row_class_counts"]
        same_q = qual == r["qualifying_origins"]
        ref = r["D_RISK"]["INSIDE_vs_NONE"]["cov50"]
        dm = abs(np.mean(dA) - ref["mean_A"]) + abs(np.mean(dB) - ref["mean_B"])
        out["universes"][uni] = {"class_counts_now": counts, "class_counts_saved": r["row_class_counts"], "same_counts": same_counts, "qualifying_now": qual, "qualifying_saved": r["qualifying_origins"],
                                 "cov50_inside_now": float(np.mean(dA)), "cov50_none_now": float(np.mean(dB)), "cov50_inside_saved": ref["mean_A"], "cov50_none_saved": ref["mean_B"], "abs_difference": float(dm), "v13_check": chk}
        ok &= same_counts and same_q and dm < 1e-9
    out["reproduced"] = bool(ok)
    (OUT / "stage0-reproduction.json").write_text(json.dumps(out, indent=1))
    log("stage 0 reproduced:", ok)
    return out


# ----------------------------------------------------------------------------------------------- stage A
def stageA(cx, H0):
    st = json.loads((OUT / "stage0-reproduction.json").read_text())
    if not st.get("reproduced") or st["prereg_sha256"] != H0:
        log("NOTE: stage 0 did not reproduce the saved class counts exactly; continuing only because the difference is reported as criterion A6")
    res = {"prereg_sha256": H0, "universes": {}, "grid": {}}
    mcache = {}
    F0_, M0_ = flags_for(cx.ev_all, cx.ev_all, cx.tick, cx.dates, cx.origins, 0, mcache)
    F3, _ = flags_for(cx.ev_all, cx.ev_all, cx.tick, cx.dates, cx.origins, 3, mcache)
    F7, _ = flags_for(cx.ev_all, cx.ev_all, cx.tick, cx.dates, cx.origins, 7, mcache)
    log("flags built")
    rng = np.random.default_rng(SEED)
    gate = {}
    for uni in UNIVERSES:
        per, ois, _ = cx.derived(uni)
        seg = {"primary": window_origins(cx.dates, ois, "0000", PRIMARY_END), "later": window_origins(cx.dates, ois, PRIMARY_END, LATER_END)}
        U = {}
        for sname, so in seg.items():
            rows = []
            tot = {"label_rows": 0, "prior_defined": 0, "INSIDE": 0, "NONE": 0, "PRE_ENTRY": 0, "AMBIGUOUS": 0, "UNKNOWN": 0, "HOLE": 0}
            byyear = {}
            err, edge, nearmiss, srcc = [], [0, 0], [0, 0], {}
            pooled_c0 = np.zeros(4)
            for i in so:
                idx = per[i]["idx"]
                _, lab = cx.labels(i, idx, "all")
                for c in ("INSIDE", "NONE", "PRE_ENTRY", "AMBIGUOUS", "UNKNOWN", "HOLE"):
                    tot[c] += int((lab == c).sum())
                ins, non = lab == "INSIDE", lab == "NONE"
                Fi, Mi = F0_[i][idx], M0_[i][idx]
                dF = Fi < 2
                tot["label_rows"] += int((ins | non).sum())
                tot["prior_defined"] += int(((ins | non) & dF).sum())
                r = {"origin": cx.dates[i], "year": cx.dates[i][:4], "F": perf(Fi == 1, ins, non, dF), "C2": perf(Mi == 1, ins, non, dF), "C2_all": perf(Mi == 1, ins, non, np.ones(len(idx), bool)),
                     "d3": perf(F3[i][idx] == 1, ins, non, F3[i][idx] < 2), "d7": perf(F7[i][idx] == 1, ins, non, F7[i][idx] < 2),
                     "pre_entry_share_F1": float(((lab == "PRE_ENTRY") & (Fi == 1)).sum() / max(1, ((Fi == 1) & (ins | non | (lab == "PRE_ENTRY"))).sum()))}
                # N1: flags permuted among the F1 / F0 rows of this origin
                pos = np.where(dF & (ins | non))[0]
                if len(pos) >= 20:
                    base = (Fi[pos] == 1)
                    js = []
                    for _ in range(200):
                        pf = np.zeros(len(idx), bool)
                        pf[pos] = rng.permutation(base)
                        js.append(perf(pf, ins, non, dF)["J"])
                    r["N1_J"] = float(np.nanmean(js)) if np.isfinite(js).any() else float("nan")
                else:
                    r["N1_J"] = float("nan")
                rows.append(r)
                s = cx.p.dates[i + 1], cx.p.dates[i + 20]
                season = per[i]["season"]
                ie = ins & dF
                sn = 1 if season else 0
                pooled_c0 += [sn * ie.sum(), (1 - sn) * ie.sum(), sn * (non & dF).sum(), (1 - sn) * (non & dF).sum()]
                for k_loc in np.where(dF & ins & (Fi == 1))[0]:
                    ev = cx.ev_all.get(cx.tick[idx[k_loc]], {})
                    for e_, pred, src in RC.predictions(ev, dt.date.fromisoformat(cx.dates[i]), dt.date.fromisoformat(s[1])):
                        ent, ext = dt.date.fromisoformat(s[0]), dt.date.fromisoformat(s[1])
                        if ent <= pred <= ext and e_ in ev:
                            err.append((ev[e_][0].date() - pred).days)
                            edge[0] += int(abs((pred - ent).days) <= 1 or abs((pred - ext).days) <= 1)
                            edge[1] += 1
                            srcc[src] = srcc.get(src, 0) + 1
                for k_loc in np.where(dF & ins & (Fi == 0))[0]:
                    ev = cx.ev_all.get(cx.tick[idx[k_loc]], {})
                    ent, ext = dt.date.fromisoformat(s[0]), dt.date.fromisoformat(s[1])
                    first = [v[0].date() for v in ev.values() if ent <= v[0].date() <= ext]
                    if first:
                        nearmiss[1] += 1
                        nearmiss[0] += int(min(abs((first[0] - ent).days), abs((first[0] - ext).days)) <= 3)
            S = {"origins": len(rows), "row_counts": tot, "prior_availability": tot["prior_defined"] / max(1, tot["label_rows"])}
            for nm in ("F", "C2", "C2_all", "d3", "d7"):
                S[nm] = {m: ci([x[nm][m] for x in rows]) for m in ("pi1", "pi0", "gap", "recall", "far", "J")}
            S["J_F_minus_C2"] = ci([x["F"]["J"] - x["C2"]["J"] for x in rows])
            S["gap_F_minus_C2"] = ci([x["F"]["gap"] - x["C2"]["gap"] for x in rows])
            S["N1_J"] = ci([x["N1_J"] for x in rows])
            S["PRE_ENTRY_share_of_F1"] = ci([x["pre_entry_share_F1"] for x in rows])
            S["boundary"] = {"n_F1_inside": len(err), "median_abs_error_days": float(np.median(np.abs(err))) if err else None, "p90_abs_error_days": float(np.quantile(np.abs(err), 0.9)) if err else None,
                             "share_within_1_day_of_a_window_edge": edge[0] / max(1, edge[1]), "missed_events_within_3_days_of_an_edge": nearmiss[0] / max(1, nearmiss[1]), "prior_source_of_F1_inside": srcc}
            season_n = pooled_c0
            S["C0_pooled"] = {"precision_in_season": float(season_n[0] / max(1, season_n[0] + season_n[2])), "precision_out_of_season": float(season_n[1] / max(1, season_n[1] + season_n[3])),
                              "recall": float(season_n[0] / max(1, season_n[0] + season_n[1])), "false_alarm": float(season_n[2] / max(1, season_n[2] + season_n[3]))}
            yrs = sorted({x["year"] for x in rows})
            S["by_year"] = {y: {"n_origins": sum(1 for x in rows if x["year"] == y), "gap_F": ci([x["F"]["gap"] for x in rows if x["year"] == y]).get("mean"), "J_F": ci([x["F"]["J"] for x in rows if x["year"] == y]).get("mean"),
                                "J_C2": ci([x["C2"]["J"] for x in rows if x["year"] == y]).get("mean")} for y in yrs}
            U[sname] = S
        res["universes"][uni] = U
        g = U["primary"]
        gate[uni] = {"A1": g["prior_availability"] >= 0.60, "A2": g["F"]["gap"]["mean"] >= 0.45 and g["F"]["gap"]["ci95"][0] >= 0.35,
                     "A3": g["J_F_minus_C2"]["mean"] >= 0.05 and g["J_F_minus_C2"]["ci95"][0] > 0, "A4": abs(g["N1_J"]["mean"]) <= 0.02}
        log(uni, "A", {k: v for k, v in gate[uni].items()}, "gap", g["F"]["gap"], "J", g["F"]["J"]["mean"], "J_C2", g["C2"]["J"]["mean"])
    # N2 post-cutoff invariance on real data: delete / shift every disclosure stamped after the cutoff
    import random
    random.seed(SEED)
    per, ois, _ = cx.derived("ALL")
    sample = random.sample(window_origins(cx.dates, ois, "0000", PRIMARY_END), 60)
    changed, checked = 0, 0
    for i in sample:
        cut = dt.datetime.combine(dt.date.fromisoformat(cx.dates[i]), RC.CLOSE)
        entry, ext = dt.date.fromisoformat(cx.dates[i + 1]), dt.date.fromisoformat(cx.dates[i + 20])
        cutd = dt.date.fromisoformat(cx.dates[i])
        variants = {"deleted": {s: {pe: v for pe, v in e.items() if v[0] <= cut} for s, e in cx.ev_all.items()},
                    "shifted": {s: {pe: ((v[0] + dt.timedelta(days=30), v[1], v[2]) if v[0] > cut else v) for pe, v in e.items()} for s, e in cx.ev_all.items()}}
        ml0 = RC.market_lags(cx.ev_all, cut)
        mlv = {vn: RC.market_lags(ve, cut) for vn, ve in variants.items()}
        for k, tk in enumerate(cx.tick):
            base = RC.known_flag(cx.ev_all.get(tk, {}), ml0, cutd, entry, ext)
            for vn, ve in variants.items():
                got = RC.known_flag(ve.get(tk, {}), mlv[vn], cutd, entry, ext)
                changed += int(got != base)
                checked += 1
    res["N2_post_cutoff_invariance"] = {"origins": len(sample), "flag_evaluations": checked, "changed_flags": changed}
    gate_all = {u: dict(gate[u], A5=changed == 0) for u in UNIVERSES}
    # Friday-cutoff grid vs the historical grid, store population (return-blind): all tickers whose label is verifiable
    mf = {}
    mon = [i for i in cx.origins if "2013-01-01" <= cx.dates[i] and cx.dates[i + 20] <= PRIMARY_END]
    fri = []
    for k in range(1, len(cx.dates) - 21):
        if dt.date.fromisoformat(cx.dates[k]).isocalendar()[:2] != dt.date.fromisoformat(cx.dates[k + 1]).isocalendar()[:2] and "2013-01-01" <= cx.dates[k] and cx.dates[k + 20] <= PRIMARY_END:
            fri.append(k)
    for gname, gi in (("historical_first_session_of_week", mon), ("friday_last_session_of_week", fri)):
        Fg, Mg = flags_for(cx.ev_all, cx.ev_all, cx.tick, cx.dates, gi, 0, mcache)
        rws = []
        for i in gi:
            lab = np.array([RC.label_pair(cx.ev_all.get(t) or {}, cx.dates, i, cx.flat_all.get(t))[1] for t in cx.tick])
            ins, non = lab == "INSIDE", lab == "NONE"
            dF = Fg[i] < 2
            rws.append({"F": perf(Fg[i] == 1, ins, non, dF), "C2": perf(Mg[i] == 1, ins, non, dF), "avail": float(((ins | non) & dF).sum() / max(1, (ins | non).sum()))})
        mf[gname] = {"origins": len(gi), "gap": ci([r["F"]["gap"] for r in rws]), "J_F": ci([r["F"]["J"] for r in rws]), "J_C2": ci([r["C2"]["J"] for r in rws]), "prior_availability": float(np.mean([r["avail"] for r in rws]))}
        log("grid", gname, mf[gname]["origins"], mf[gname]["gap"]["mean"], mf[gname]["J_F"]["mean"])
    res["grid"] = mf
    a6 = bool(st.get("reproduced"))
    res["gate_A"] = {u: dict(gate_all[u], A6=a6) for u in UNIVERSES}
    res["verdict"] = "PASS" if all(all(v.values()) for v in res["gate_A"].values()) else "FAIL"
    (OUT / "stageA-results.json").write_text(json.dumps(res, indent=1, default=float))
    (OUT / "stageA-verdict.json").write_text(json.dumps({"prereg_sha256": H0, "verdict": res["verdict"], "gate_A": res["gate_A"]}, indent=1))
    log("stage A verdict", res["verdict"], res["gate_A"])
    return res


# ----------------------------------------------------------------------------------------------- stage B
def cov_arrays(y, Q):
    return {"c50": ((y >= Q[:, 1]) & (y <= Q[:, 3])).astype(float), "c90": ((y >= Q[:, 0]) & (y <= Q[:, 4])).astype(float), "lo": (y < Q[:, 0]).astype(float), "up": (y > Q[:, 4]).astype(float)}


def stageB(cx, H0):
    va = json.loads((OUT / "stageA-verdict.json").read_text())
    if va.get("verdict") != "PASS" or va.get("prereg_sha256") != H0:
        raise SystemExit("STOP: Stage B is refused unless the Stage A verdict file says PASS for this registration hash")
    mcache = {}
    F0_, M0_ = flags_for(cx.ev_all, cx.ev_all, cx.tick, cx.dates, cx.origins, 0, mcache)
    rng = np.random.default_rng(SEED + 1)
    res = {"prereg_sha256": H0, "universes": {}}
    gate = {}
    for uni in UNIVERSES:
        per, ois, _ = cx.derived(uni)
        so = window_origins(cx.dates, ois, "0000", PRIMARY_END)
        # issuer means of c50 (for the issuer-demeaned check)
        sums, cnts = {}, {}
        for i in so:
            idx = per[i]["idx"]
            c = cov_arrays(per[i]["y"], per[i]["Q"]["D_RISK"])["c50"]
            for k, v in zip(idx, c):
                sums[k] = sums.get(k, 0.0) + v
                cnts[k] = cnts.get(k, 0) + 1
        rows = []
        for i in so:
            idx, y, Q = per[i]["idx"], per[i]["y"], per[i]["Q"]["D_RISK"]
            Fi, Mi = F0_[i][idx], M0_[i][idx]
            dF = Fi < 2
            f1, f0 = dF & (Fi == 1), dF & (Fi == 0)
            if f1.sum() < 10 or f0.sum() < 10:
                continue
            ca = cov_arrays(y, Q)
            r = {"origin": cx.dates[i], "half_key": i, "n1": int(f1.sum()), "n0": int(f0.sum()), "season": per[i]["season"]}
            for m in ("c50", "c90", "lo", "up"):
                r[m + "_F1"], r[m + "_F0"] = float(ca[m][f1].mean()), float(ca[m][f0].mean())
            r["c50_NP"] = float(ca["c50"][Fi == 2].mean()) if (Fi == 2).sum() >= 10 else None
            # C2 (market-lag flag) on the same rows with F defined
            m1, m0 = dF & (Mi == 1), dF & (Mi == 0)
            r["g50_C2"] = float(ca["c50"][m1].mean() - ca["c50"][m0].mean()) if m1.sum() >= 10 and m0.sum() >= 10 else None
            # N1 permutation of F among F1/F0 rows
            pos = np.where(dF)[0]
            base = Fi[pos] == 1
            gs = []
            for _ in range(200):
                pf = rng.permutation(base)
                gs.append(ca["c50"][pos][pf].mean() - ca["c50"][pos][~pf].mean())
            r["g50_N1"] = float(np.mean(gs))
            # strata: lagged-volatility tercile x liquidity tercile
            num = den = 0.0
            for v in (0, 1, 2):
                for l in (0, 1, 2):
                    cell = (per[i]["vol"] == v) & (per[i]["liq"] == l) & dF
                    a, b_ = cell & (Fi == 1), cell & (Fi == 0)
                    if a.sum() >= 5 and b_.sum() >= 5:
                        w = a.sum() * b_.sum() / (a.sum() + b_.sum())
                        num += w * (ca["c50"][a].mean() - ca["c50"][b_].mean())
                        den += w
            r["g50_strat"] = float(num / den) if den > 0 else None
            # issuer-demeaned coverage
            u = ca["c50"] - np.array([sums[k] / cnts[k] for k in idx])
            r["g50_issuer"] = float(u[f1].mean() - u[f0].mean())
            vol, liq = per[i]["vol"], per[i]["liq"]
            r["g50_by_vol_low_high"] = [float(ca["c50"][f1 & (vol == v)].mean() - ca["c50"][f0 & (vol == v)].mean()) if (f1 & (vol == v)).sum() >= 5 and (f0 & (vol == v)).sum() >= 5 else None for v in (0, 2)]
            rows.append(r)
        half = len(rows) // 2
        gp = lambda rr, key: [x[key] for x in rr if x.get(key) is not None]
        U = {"qualifying_origins": len(rows), "first": rows[0]["origin"], "last": rows[-1]["origin"], "mean_n_F1": float(np.mean([r["n1"] for r in rows])), "mean_n_F0": float(np.mean([r["n0"] for r in rows]))}
        for m in ("c50", "c90", "lo", "up"):
            U[m] = {"F1": ci([r[m + "_F1"] for r in rows]), "F0": ci([r[m + "_F0"] for r in rows]), "gap": ci([r[m + "_F1"] - r[m + "_F0"] for r in rows])}
        U["c50_F1_distance_from_0.50"] = float(abs(U["c50"]["F1"]["mean"] - 0.5))
        U["c50_NP_mean"] = float(np.mean(gp(rows, "c50_NP"))) if gp(rows, "c50_NP") else None
        U["g50_halves"] = {"first": ci([r["c50_F1"] - r["c50_F0"] for r in rows[:half]]), "second": ci([r["c50_F1"] - r["c50_F0"] for r in rows[half:]])}
        U["N1_gap"] = ci(gp(rows, "g50_N1"))
        U["C2_gap"] = ci(gp(rows, "g50_C2"))
        U["F_minus_C2"] = ci([r["c50_F1"] - r["c50_F0"] - r["g50_C2"] for r in rows if r["g50_C2"] is not None])
        U["stratified_gap"] = ci(gp(rows, "g50_strat"))
        U["issuer_demeaned_gap"] = ci(gp(rows, "g50_issuer"))
        U["gap_low_vol_tercile"] = ci([x[0] for x in (r["g50_by_vol_low_high"] for r in rows) if x[0] is not None])
        U["gap_high_vol_tercile"] = ci([x[1] for x in (r["g50_by_vol_low_high"] for r in rows) if x[1] is not None])
        q = {}
        for r in rows:
            q.setdefault(r["origin"][:4] + "Q" + str((int(r["origin"][5:7]) - 1) // 3 + 1), []).append(r["c50_F1"] - r["c50_F0"])
        qm = np.array([np.mean(v) for v in q.values()])
        se = qm.std(ddof=1) / np.sqrt(len(qm))
        U["quarter_clusters_gap"] = {"quarters": len(qm), "mean": float(qm.mean()), "t_interval95": [float(qm.mean() - 1.96 * se), float(qm.mean() + 1.96 * se)], "share_negative": float((qm < 0).mean()), "sd": float(qm.std(ddof=1))}
        U["by_season_origin"] = {"in_season": ci([r["c50_F1"] - r["c50_F0"] for r in rows if r["season"]]), "out_of_season": ci([r["c50_F1"] - r["c50_F0"] for r in rows if not r["season"]])}
        res["universes"][uni] = U
        g = U["c50"]["gap"]
        gate[uni] = {"B1": g["ci95"][1] < -0.015, "B2": U["g50_halves"]["first"]["mean"] < 0 and U["g50_halves"]["second"]["mean"] < 0, "B3": U["N1_gap"]["ci95"][0] <= 0 <= U["N1_gap"]["ci95"][1],
                     "B4": U["F_minus_C2"]["ci95"][1] < 0, "B5": U["stratified_gap"]["mean"] <= -0.010 and U["issuer_demeaned_gap"]["mean"] <= -0.010}
        log(uni, "B gap", g, "F1", U["c50"]["F1"]["mean"], "F0", U["c50"]["F0"]["mean"], gate[uni])
    res["gate_B"] = gate
    res["verdict"] = "PASS" if all(all(v.values()) for v in gate.values()) else "FAIL"
    (OUT / "stageB-results.json").write_text(json.dumps(res, indent=1, default=float))
    (OUT / "stageB-verdict.json").write_text(json.dumps({"prereg_sha256": H0, "verdict": res["verdict"], "gate_B": gate}, indent=1))
    log("stage B verdict", res["verdict"])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all", choices=["0", "A", "B", "all"])
    a = ap.parse_args()
    H0 = prereg_hash()
    OUT.mkdir(parents=True, exist_ok=True)
    log("registration", H0[:12])
    cx = Ctx()
    if a.stage in ("0", "all"):
        stage0(cx, H0)
    if a.stage in ("A", "all"):
        r = stageA(cx, H0)
        if r["verdict"] != "PASS" and a.stage == "all":
            log("gate A failed: STOP (stages B and C are not run)")
            return 0
    if a.stage in ("B", "all"):
        stageB(cx, H0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
