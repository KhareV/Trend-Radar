#!/usr/bin/env python3
"""Benchmark verification pass on the reconciled liquid-250 benchmark (owner instruction 2026-11-25, after CORPORATE_ACTION_RECONCILIATION_20261125.md).
HISTORICAL REPLAY on exposed data only. The frozen issuance, the frozen benchmark, the reconciled labels, the saved replay forecasts, the confirmation
contract and the scheduler are read, never written. No model is fitted.

  clock    the documented session policy (app.forecast.tradingcal: a REGULAR session is a Monday-Friday that is not a holiday; special weekend
           sessions are never regular) applied to held exchange evidence: a weekday with an exchange daily file is a regular session unless it is a
           Diwali Muhurat-only session (an October/November file whose total traded value is below 30% of the trailing 20-file median); a weekday
           without a file is a holiday (the panel's one exception, 2026-11-20, is outside the exposed windows). Entry = the first regular session
           after the origin; exit = the 20th regular session counting the entry as the first; label available = the exit session's close.
           Compared with the benchmark's panel-calendar sessions (t+1, t+20); corrected labels written as replay VERSION v2 (labels-v2.csv.gz)
  compare  ZERO vs the matured historical median on the v2 labels: every issued stock-date of every exposed origin in exactly one class
           (documentary / proxy-labelled / uncertain / unscored), the paired per-date absolute-error difference, its 26-origin block interval, and
           label bounds from the actual per-row forecast spread: documentary (assumption-free), assumption-based sensitivity, and the scenario for
           actions that may never have been identified"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
REC = RES / "ca-reconcile-20261125"
OUT = RES / "benchmark-verify-20261125"
H = 20
MUHURAT_TV = 0.30
BLOCK = 26
MARGIN = 0.10


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def sha_file(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def wd(d: str) -> int:
    return dt.date.fromisoformat(d).weekday()


# ---- the independent session clock -----------------------------------------------------------------------------------------------------------------
def file_sessions():
    from app.forecast import bhavpanel as BP
    tv, frames = {}, {}
    for f in sorted((RES / "nse-bhavcopy").glob("2*.zip")):
        try:
            df = BP.parse_zip(f.read_bytes())
        except Exception:       # noqa: BLE001
            continue
        if len(df) < 50:
            continue
        tv[f.stem] = float(df["value"].sum())
        frames[f.stem] = df.set_index("symbol")[["open", "close", "prevclose"]]
    s = pd.Series(tv).sort_index()
    ratio = s / s.rolling(20, min_periods=10).median().shift(1)
    muhurat = {d for d in s.index if ratio[d] < MUHURAT_TV and d[5:7] in ("10", "11")}
    regular = sorted(d for d in s.index if wd(d) < 5 and d not in muhurat)
    return regular, muhurat, frames, ratio


def stage_clock() -> dict:
    import liquid250_benchmark_20261125 as L
    c = L.ctx()
    bp, info = c["bp"], c["info"]
    panel = list(bp.dates)
    pset = set(panel)
    regular, muhurat, frames, ratio = file_sessions()
    rset = set(regular)
    rpos = {d: k for k, d in enumerate(regular)}
    nse = json.loads((RES / "nse-holidays.json").read_text())
    hol26 = {h["date"] for h in nse["cm_holidays"]}
    cross26 = sorted(d for d in regular if d.startswith("2026") and d in hol26)            # a held file on a listed 2026 holiday would contradict the master
    issued = L.load_issued()
    grid = sorted(issued, key=lambda o: panel.index(o))
    ixp = {d: i for i, d in enumerate(panel)}
    exposed = set(L.exposed())
    clock = {}
    for o in grid:
        i = ixp[o]
        b_entry, b_exit = panel[i + 1], panel[i + H]
        nxt = next(d for d in regular if d > o) if o not in rset else regular[rpos[o] + 1]
        k = rpos[nxt]
        p_exit = regular[k + H - 1] if k + H - 1 < len(regular) else None
        anomalies = sorted({d for d in panel[i + 1: i + H + 1] if d not in rset} | {d for d in regular if b_entry <= d <= max(b_exit, p_exit or b_exit) and d not in pset})
        clock[o] = {"origin_regular": o in rset, "origin_muhurat": o in muhurat, "bench_entry": b_entry, "bench_exit": b_exit, "policy_entry": nxt, "policy_exit": p_exit,
                    "entry_differs": nxt != b_entry, "exit_differs": p_exit != b_exit, "exit_shift_sessions": (rpos[p_exit] - rpos[b_exit]) if (p_exit in rpos and b_exit in rpos) else None,
                    "anomalies": anomalies, "exposed": o in exposed}
    ex = {o: v for o, v in clock.items() if v["exposed"]}
    summ = {"origins_exposed": len(ex), "entry_differs": sum(v["entry_differs"] for v in ex.values()), "exit_differs": sum(v["exit_differs"] for v in ex.values()),
            "origin_not_regular": [o for o, v in ex.items() if not v["origin_regular"]], "exit_shift_distribution": dict(Counter(v["exit_shift_sessions"] for v in ex.values())),
            "grid_origins": len(clock), "grid_exit_differs": sum(v["exit_differs"] for v in clock.values()), "grid_entry_differs": sum(v["entry_differs"] for v in clock.values())}
    # training cutoff: every matured origin j used at origin i (panel rule j + 22 <= i) must have its POLICY exit before date(i)
    viol, checked = [], 0
    for o in grid:
        i = ixp[o]
        if not clock[o]["exposed"]:
            continue
        for oj in grid:
            j = ixp[oj]
            if j + H + 2 > i:
                break
            checked += 1
            pe = clock[oj]["policy_exit"]
            if pe is None or pe >= o:
                viol.append((oj, pe, o))
    # feature lookbacks: issued exposed rows whose 253-bar panel lookback holds a non-regular bar (counted) or misses a regular session
    nonreg_panel = sorted(d for d in panel if d >= "2012" and d not in rset and d in frames)            # Muhurat weekdays in the panel
    sat = [d for d in panel if wd(d) >= 5]
    missing_reg = sorted(d for d in regular if d not in pset and d >= "2011")
    look = Counter()
    for o in grid:
        if not clock[o]["exposed"]:
            continue
        i = ixp[o]
        lo = panel[max(0, i - 252)]
        n = len(issued[o])
        has_np = any(lo <= d <= o for d in nonreg_panel + sat)
        has_mr = any(lo <= d <= o for d in missing_reg)
        look["origins"] += 1
        look["origins_lookback_counts_a_nonregular_bar"] += int(has_np)
        look["origins_lookback_misses_a_regular_session"] += int(has_mr)
        look["rows_lookback_counts_a_nonregular_bar"] += n * int(has_np)
        look["rows_lookback_misses_a_regular_session"] += n * int(has_mr)
    # corrected labels (v2): the reconciled label moved to the policy entry and exit with the raw exchange closes and opens
    lab = pd.read_csv(REC / "labels.csv.gz")
    avail = L.load_avail()
    base = {}
    for o in grid:
        y0, st0 = avail[o]
        for n_, a in enumerate(issued[o]):
            base[(o, int(a))] = {"frozen": float(y0[n_]), "frozen_status": str(st0[n_])}
    for r in lab.itertuples():
        v = base[(r.origin, int(r.a))]
        v["v1"] = (v["frozen"] if (r.cls == "UNRESOLVED" and np.isfinite(v["frozen"])) else float(r.reconciled))
        v["cls"], v["status"], v["alt"] = r.cls, str(r.status), float(r.alt_shift)
    sym_at = {}

    def sym(a, d):
        for s_ in reversed(info[a]["symbols"]):
            f = frames.get(d)
            if f is not None and s_ in f.index:
                return s_
        return None

    def px(d, s_, col):
        f = frames.get(d)
        if f is None or s_ is None or s_ not in f.index:
            return np.nan
        return float(f.loc[s_, col])

    def exit_close(d, a):
        if d in frames:
            return px(d, sym(a, d), "close")
        nxt = next((x for x in sorted(frames) if x > d), None)                    # an unarchived session: the next file's PREVCLOSE
        return px(nxt, sym(a, nxt), "prevclose") if nxt else np.nan

    gap_set = set(json.loads((REC / "evidence.json").read_text())["gap_dates"])

    def action_between(a, d1, d2):
        """an exchange re-basing (not a market-wide session gap) or a >35% move on the stock's own file between two dates: a share-count change
        would make the raw close ratio wrong, so such rows stay at v1 and are counted."""
        lo, hi = min(d1, d2), max(d1, d2)
        prev = None
        for d in sorted(x for x in frames if lo <= x <= hi):
            s_ = sym(a, d)
            if s_ is None:
                continue
            c_, pc = px(d, s_, "close"), px(d, s_, "prevclose")
            if d > lo and prev is not None and np.isfinite(prev) and abs(pc / prev - 1) > 0.01 and d not in gap_set:
                return True
            if d > lo and (c_ / pc <= 0.65 or c_ / pc >= 1.6):
                return True
            prev = c_
        return False

    shifts, held_v1 = Counter(), 0
    rows = []
    for o in grid:
        ck = clock[o]
        for a in issued[o]:
            a = int(a)
            v = base[(o, a)]
            v1 = v.get("v1", np.nan)
            v2 = v1
            tag = "SAME_CLOCK"
            if np.isfinite(v1) and (ck["exit_differs"] or ck["entry_differs"]):
                d_ex = 0.0
                ok = True
                if ck["exit_differs"]:
                    c1, c2 = exit_close(ck["bench_exit"], a), exit_close(ck["policy_exit"], a)
                    if action_between(a, ck["bench_exit"], ck["policy_exit"]):
                        ok = False
                    elif np.isfinite(c1) and np.isfinite(c2):
                        d_ex = np.log(c2 / c1)
                    else:
                        ok = False
                d_en = 0.0
                if ck["entry_differs"] and ok:
                    o1, o2 = px(ck["bench_entry"], sym(a, ck["bench_entry"]), "open"), px(ck["policy_entry"], sym(a, ck["policy_entry"]), "open")
                    if action_between(a, ck["policy_entry"], ck["bench_entry"]) or not (np.isfinite(o1) and np.isfinite(o2)):
                        ok = False
                    else:
                        d_en = np.log(o1 / o2)
                if ok:
                    v2 = v1 + d_ex + d_en
                    tag = "CLOCK_CORRECTED"
                else:
                    tag = "CLOCK_UNRESOLVED_KEPT_V1"
                    held_v1 += 1
            elif not np.isfinite(v1) and v["frozen_status"].startswith("TERMINAL"):
                tag = "UNSCORED_TERMINAL"
            elif not np.isfinite(v1):
                tag = "UNSCORED_OTHER"
            shifts[(ck["exposed"], tag)] += 1
            rows.append((o, a, v["frozen"], v1, v2, v.get("cls"), v.get("status"), v.get("alt", 0.0), tag))
    df = pd.DataFrame(rows, columns=["origin", "a", "frozen", "v1", "v2", "cls", "status", "alt_shift", "clock_tag"])
    df.to_csv(OUT / "labels-v2.csv.gz", index=False)
    reps = {}
    for kind, pred in (("ORDINARY", lambda v: not v["anomalies"]), ("MUHURAT_WEEKDAY_IN_PANEL", lambda v: any(d in muhurat for d in v["anomalies"])),
                       ("SATURDAY_IN_PANEL", lambda v: any(wd(d) >= 5 for d in v["anomalies"])), ("MISSING_FILE_2025_02_01", lambda v: "2025-02-01" in v["anomalies"] and v["bench_exit"] == "2025-02-01"),
                       ("REGULAR_SESSION_MISSING_FROM_PANEL", lambda v: any(d in missing_reg for d in v["anomalies"]))):
        hit = [o for o, v in ex.items() if pred(v)]
        reps[kind] = {"origins": len(hit), "example": {"origin": hit[0], **{k: ex[hit[0]][k] for k in ("bench_entry", "bench_exit", "policy_entry", "policy_exit", "exit_shift_sessions", "anomalies")}} if hit else None}
    body = {"policy": "tradingcal REGULAR sessions (Mon-Fri, not a holiday; special weekend sessions never regular); Muhurat-only weekday = Oct/Nov file with total traded value < 30% of the trailing 20-file median",
            "evidence": {"regular_sessions_from_files": len(regular), "muhurat_weekdays": sorted(muhurat), "regular_sessions_missing_from_panel_since_2011": missing_reg,
                         "nonregular_panel_sessions_since_2012": sorted(set(nonreg_panel + [d for d in sat if d >= "2012"])), "files_on_listed_2026_holidays": cross26,
                         "outage_low_turnover_regular": [d for d in ratio.index if d >= "2012" and ratio[d] < 0.5 and d not in muhurat]},
            "summary": summ, "representatives": reps, "training_cutoff": {"pairs_checked": checked, "violations": len(viol), "examples": viol[:5]},
            "feature_lookbacks": dict(look), "labels": {f"{'exposed' if k[0] else 'grid_only'}|{k[1]}": v for k, v in shifts.items()},
            "per_origin": {o: v for o, v in clock.items() if v["exposed"] and (v["exit_differs"] or v["entry_differs"])}}
    (OUT / "clock.json").write_text(json.dumps(body, indent=1, default=str))
    log("clock", summ, body["training_cutoff"]["violations"], dict(shifts))
    return body


# ---- the comparison with actual forecast disagreement ------------------------------------------------------------------------------------------------
def stage_compare() -> dict:
    import liquid250_benchmark_20261125 as L
    from app.forecast import inference as INF
    c = L.ctx()
    bp = c["bp"]
    panel = list(bp.dates)
    ixp = {d: i for i, d in enumerate(panel)}
    df = pd.read_csv(OUT / "labels-v2.csv.gz")
    ev = json.loads((REC / "evidence.json").read_text())
    held_gap = set(ev["gap_files_held_off_calendar"])
    gap_dates = ev["gap_dates"]
    issued = L.load_issued()
    exposed = L.exposed()
    # the comparator history on the label set being scored (grid from 2012, j + 22 <= i)
    og = sorted(ixp[o] for o in issued)
    pool = defaultdict(list)
    for r in df.itertuples():
        if np.isfinite(r.v2):
            pool[ixp[r.origin]].append(r.v2)
    hm = L.matured_median({i: np.array(pool.get(i, [])) for i in og}, og)
    # a gap restored from the next file's PREVCLOSE (an unarchived session) assumes the re-basing is the session's move: a proxy label
    def unarchived_gap_in(o):
        i = ixp[o]
        lo, hi = panel[i + 1], panel[i + H]
        for g in gap_dates:
            if lo < g <= hi:
                prev_cal = panel[ixp[g] - 1] if g in ixp else None
                if not any(prev_cal and prev_cal < f < g for f in held_gap):
                    return True
        return False
    ug = {o: unarchived_gap_in(o) for o in exposed}
    # sub-threshold moves (28-35% falls, 40-60% rises) in windows without any action record: the unidentified-action scenario
    raw = np.load(REC / "raw-panel.npz")
    C = raw["C"]
    row_of = c["row_of"]
    per_date, counts = [], Counter()
    for o in exposed:
        i = ixp[o]
        h = hm.get(i)
        m = h[0] if h else np.nan
        sub = df[df.origin == o]
        n_iss = len(issued[o])
        assert len(sub) == n_iss
        cls_rows = []
        for r in sub.itertuples():
            st = str(r.status)
            if not np.isfinite(r.v2):
                k = "UNSCORED"
            elif r.cls == "UNRESOLVED" or r.clock_tag == "CLOCK_UNRESOLVED_KEPT_V1":
                k = "UNCERTAIN"
            elif "PROVIDER_RECORD" in st or (("SESSION_GAP_RESTORED" in st) and ug[o]):
                k = "PROXY"
            else:
                k = "DOCUMENTARY"
            w = C[int(row_of[int(r.a)]), i + 1: i + H + 1]
            with np.errstate(all="ignore"):
                j = w[1:] / w[:-1]
            j = j[np.isfinite(j)]
            subthr = bool(np.any(((j > 0.65) & (j <= 0.72)) | ((j >= 1.40) & (j < 1.6)))) and k == "DOCUMENTARY" and r.cls in ("NO_EVENT", "DIVIDEND_RECORDS_ONLY")
            cls_rows.append((k, r.v2, r.alt_shift, subthr))
            counts[k] += 1
        if not np.isfinite(m):
            per_date.append({"origin": o, "n": n_iss, "no_comparator": True})
            continue
        s = abs(m)                                                     # the actual per-row forecast spread: |median - 0|, identical on a date
        d, unc_doc, unc_asm, uns, prox, unid = [], [], [], 0, [], 0
        for k, y, alt, subthr in cls_rows:
            if k == "UNSCORED":
                uns += 1
                continue
            yy = L.pp(y)
            di = abs(yy) - abs(yy - m)                                 # positive: the median's absolute error is smaller
            d.append(di)
            if k == "UNCERTAIN":
                unc_doc.append(di)
                ya = L.pp(y + alt) if alt else yy
                da = abs(ya) - abs(ya - m)
                unc_asm.append((min(di, da), max(di, da), di))
            if k == "PROXY":
                prox.append(di)
            if subthr:
                unid += 1
        n = len(d)
        S = float(np.sum(d))
        D = S / n
        su, nu, sp, npx = sum(unc_doc), len(unc_doc), sum(prox), len(prox)
        # (1) documentary, assumption-free: any uncertain label's d lies in [-s, s] (|(|y-a|-|y-b|)| <= |a-b| for every y); an unscored row, if included, too
        doc = [(S - su - s * nu - s * uns) / (n + uns) - D, (S - su + s * nu + s * uns) / (n + uns) - D]
        # (2) proxy labels' assumptions (provider terms; an unarchived session's PREVCLOSE taken as its close) failing: proxy rows also free in [-s, s]
        prx = [(S - su - s * nu - sp - s * npx - s * uns) / (n + uns) - D, (S - su + s * nu - sp + s * npx + s * uns) / (n + uns) - D]
        # (3) actions never identified: every sub-threshold candidate also free (an upper scenario; most are genuine moves)
        unid_w = 2 * s * unid / (n + uns)
        # central assumption-based sensitivity: uncertain labels within their evidence range (frozen vs the move neutralised / entitlement = ex-date move)
        cen = [(S - sum(x[2] for x in unc_asm) + sum(x[0] for x in unc_asm)) / n - D, (S - sum(x[2] for x in unc_asm) + sum(x[1] for x in unc_asm)) / n - D]
        per_date.append({"origin": o, "n_issued": n_iss, "scored": n, "unscored": uns, "uncertain": nu, "proxy": npx, "subthreshold_candidates": unid,
                         "spread_pp": s, "D": D, "documentary": doc, "proxy_free": prx, "unidentified_halfwidth": unid_w, "central": cen})
    pdd = [x for x in per_date if "D" in x]
    Dt = np.array([x["D"] for x in pdd])
    lo, hi = INF.block_ci_mean(Dt, 0.95, BLOCK, 3000)
    st = INF.conservative_stack(Dt - MARGIN, n_boot=1500, block_len=BLOCK)
    sd = {k: [float(np.mean([x[k][0] for x in pdd])), float(np.mean([x[k][1] for x in pdd]))] for k in ("documentary", "proxy_free", "central")}
    unid = float(np.mean([x["unidentified_halfwidth"] for x in pdd]))
    env = {"sampling_only": [float(lo), float(hi)],
           "central_assumption_sensitivity": [float(lo + sd["central"][0]), float(hi + sd["central"][1])],
           "documentary_assumption_free": [float(lo + sd["documentary"][0]), float(hi + sd["documentary"][1])],
           "plus_proxy_assumptions_failing": [float(lo + sd["proxy_free"][0]), float(hi + sd["proxy_free"][1])],
           "plus_unidentified_scenario": [float(lo + sd["proxy_free"][0] - unid), float(hi + sd["proxy_free"][1] + unid)]}
    tot = {k: int(sum(x.get(k, 0) for x in pdd)) for k in ("n_issued", "scored", "unscored", "uncertain", "proxy", "subthreshold_candidates")}
    tot["documentary"] = tot["scored"] - tot["uncertain"] - tot["proxy"]
    res = {"status": "HISTORICAL_REPLAY", "labels": "v2 (reconciled + policy clock)", "pair": "HIST_MEDIAN vs ZERO (d = |error ZERO| - |error HIST_MEDIAN|, positive favours the median)",
           "dates_scored": len(pdd), "dates_without_comparator": [x["origin"] for x in per_date if x.get("no_comparator")], "coverage_gap_either_prediction_missing": 0 if not [x for x in per_date if x.get("no_comparator")] else "see dates_without_comparator",
           "class_counts": dict(counts), "totals": tot, "eligible_total": int(sum(len(issued[o]) for o in exposed)),
           "D_mean_pp": float(Dt.mean()), "ci95_block": [float(lo), float(hi)], "p_gain_above_margin": st["p_max"],
           "mean_spread_pp": float(np.mean([x["spread_pp"] for x in pdd])), "label_sensitivity_mean_shift_pp": {**{k: v for k, v in sd.items()}, "unidentified_halfwidth": unid},
           "envelopes_pp": env, "margin_pp": MARGIN,
           "decision_checks": {"median_beats_zero_by_margin": bool(env["plus_unidentified_scenario"][0] >= MARGIN), "zero_beats_median_by_margin": bool(env["plus_unidentified_scenario"][1] <= -MARGIN),
                               "difference_excluded_beyond_margin_both_ways": bool(env["plus_unidentified_scenario"][0] > -MARGIN and env["plus_unidentified_scenario"][1] < MARGIN)},
           "per_date": per_date}
    (OUT / "compare.json").write_text(json.dumps(res, indent=1, default=str))
    log("compare", {k: res[k] for k in ("D_mean_pp", "ci95_block", "mean_spread_pp")}, env, tot, res["eligible_total"])
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("clock", "compare"))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    {"clock": stage_clock, "compare": stage_compare}[a.stage]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
