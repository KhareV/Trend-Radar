#!/usr/bin/env python3
"""POINT_COMBO_C1: can a bounded combination of the matured median, two existing ridge point forecasts (A1 PRICE_RIDGE, A1 ALL_RIDGE) and
issue-time company-disclosure adjustments beat the median by more than 0.10 pp date-balanced MAE on TR_LIQ250_BENCHMARK_V2? (owner instruction
2026-11-25). EXPLORATORY_HISTORICAL, offline; the website, benchmark v2, DIST_RISK_v1, RANGE_IV_v1, both journals and the scheduler are untouched.

  inputs   reconcile the frozen rows, join members and issue-time flags by (origin, permanent identity), verify numeric members against the A1 code
           path, and write + hash the issued-row prediction/flag table and the locked specification BEFORE any outcome is joined
  screen   the best-case (oracle) screen: gain over the median of the best forecast inside [L - c, U + c], for ridge range alone, events alone and
           both; scored rows, issued-population bounds, label sensitivity; hand-worked checks"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "point-combo-c1"
A1 = RES / "agg-all-signals-a1"
BV = RES / "benchmark-verify-20261125"
IST = ZoneInfo("Asia/Kolkata")
CAP = 2.0                       # pp per active event family (CANDIDATE_SCREEN_20261125.md)
FAMS = ("PROMOTER_SALE", "PLEDGE_CREATION", "PLEDGE_INVOCATION", "ORDER_Q0")
MARGIN = 0.10


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def gain(y, m, L, U, c):
    """best possible gain over the median for any forecast in [L - c, U + c]: |y - m| - distance from y to the interval."""
    return np.abs(y - m) - np.maximum(0.0, np.maximum(L - c - y, y - U - c))


def stage_inputs():
    import candidate_screen_20261125 as CS                              # noqa: F401  (the screened episode rules are re-implemented below verbatim)
    import liquid250_benchmark_20261125 as L
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "spec.json").exists():
        raise SystemExit("specification already locked; never rewritten")
    c = L.ctx()
    info, bp = c["info"], c["bp"]
    panel = list(bp.dates)
    ixp = {d: i for i, d in enumerate(panel)}
    issued = L.load_issued()
    exposed = L.exposed()
    # 1. reconcile counts on the frozen rows
    lab = pd.read_csv(BV / "labels-v2.csv.gz")
    ex = lab[lab.origin.isin(exposed)]
    n_issued, n_scored = len(ex), int(np.isfinite(ex.v2).sum())
    assert (len(exposed), n_issued, n_scored) == (407, 95927, 95893), (len(exposed), n_issued, n_scored)
    # 2. numeric members from A1 (predictions.csv.gz rows are aligned with rows.csv.gz; stage_fit writes ridge predictions in simple-return pp)
    meta = pd.read_csv(A1 / "rows.csv.gz")
    P = pd.read_csv(A1 / "predictions.csv.gz")
    assert len(P) == len(meta) and np.array_equal(P["i"].to_numpy(), meta["i"].to_numpy()) and np.array_equal(P["a"].to_numpy(), meta["a"].to_numpy())
    a1_src = (ROOT / "tools/personal/agg_all_signals_a1.py").read_text()
    assert 'models[f"{key}_RIDGE"] = ridge(Z[tr], yc[tr], best)' in a1_src and 'meta["y"] = np.expm1(meta["v2"]) * 100.0' in a1_src     # pp target, ridge on clipped pp labels
    tab = meta[["origin", "i", "a", "k"]].merge(P[["PRICE_RIDGE", "ALL_RIDGE"]], left_index=True, right_index=True)
    tab = tab[tab.origin.isin(exposed)].copy()
    key = lab[["origin", "a", "cls", "status", "clock_tag"]]
    tab = tab.merge(key, on=["origin", "a"], how="left", validate="one_to_one")
    assert len(tab) == n_issued
    # 3. matured median (the benchmark comparator): pooled median of matured v2 labels of grid origins j + 22 <= i, in simple-return pp
    grid = sorted({ixp[o] for o in issued})
    pool = {}
    for o, g in lab.groupby("origin"):
        v = g["v2"].to_numpy()
        pool[ixp[o]] = v[np.isfinite(v)]
    hm = L.matured_median(pool, grid)
    tab["m"] = tab["i"].map(lambda i: hm[i][0])
    # 4. issue-time event flags (CANDIDATE_SCREEN rules: episodes merged within 7 days; first eligible origin = first frozen weekly origin whose 15:30 IST
    #    cutoff is at or after the disclosure; persistence variant = every origin within 20 sessions after it). Feeds exist for store issuers only.
    store = {t[:-3] for t in c["p"].tickers}
    pit_syms = {f.name[:-8] for f in (RES / "news" / "nse-pit").glob("*.json.gz")}
    ann_syms = {f.name[:-8] for f in (RES / "nse-announcements").glob("*.json.gz")}
    import gzip
    PROMO = {"Promoters", "Promoter Group"}
    pit = []
    for f in sorted((RES / "news" / "nse-pit").glob("*.json.gz")):
        try:
            items = json.loads(gzip.decompress(f.read_bytes()))
        except Exception:       # noqa: BLE001
            continue
        for x in items:
            try:
                t = dt.datetime.strptime(str(x["date"]).strip(), "%d-%b-%Y %H:%M").replace(tzinfo=IST)
            except (KeyError, ValueError):
                continue
            pit.append((x.get("symbol"), t, x.get("acqMode"), x.get("tdpTransactionType"), x.get("personCategory")))

    def episodes(sel):
        ev = []
        for s_, t, mode, typ, cat in sorted((r for r in pit if sel(r)), key=lambda r: (r[0], r[1])):
            if ev and ev[-1][0] == s_ and (t - ev[-1][2]).days <= 7:
                ev[-1] = (s_, ev[-1][1], t)
            else:
                ev.append((s_, t, t))
        return [(s_, t0) for s_, t0, _ in ev]
    events = {"PROMOTER_SALE": episodes(lambda r: r[4] in PROMO and r[2] == "Market Sale" and r[3] == "Sell"),
              "PLEDGE_INVOCATION": episodes(lambda r: r[4] in PROMO and (r[3] == "Pledge Invoke" or r[2] == "Invocation of pledge")),
              "PLEDGE_CREATION": episodes(lambda r: r[4] in PROMO and r[3] == "Pledge" and r[2] == "Pledge Creation"),
              "ORDER_Q0": [(e["symbol"], dt.datetime.fromisoformat(e["first_avail"])) for e in json.loads((RES / "order-feasibility-20261125" / "feasibility.json").read_text())["events_all"]]}
    grid_o = sorted(issued, key=ixp.get)
    cut = {o: dt.datetime.fromisoformat(o + "T15:30:00").replace(tzinfo=IST) for o in grid_o}
    first_o = {}
    for fam, ev in events.items():
        for s_, t in ev:
            o1 = next((o for o in grid_o if cut[o] >= t), None)
            if o1 is not None:
                first_o.setdefault(fam, []).append((s_, o1))
    sym_of = {int(a): set(info[int(a)]["symbols"]) for a in tab["a"].unique()}
    for fam in FAMS:
        f1 = defaultdict(set)
        fp = defaultdict(set)
        for s_, o1 in first_o.get(fam, ()):
            f1[o1].add(s_)
            lim = panel[min(len(panel) - 1, ixp[o1] + 20)]
            for o in grid_o:
                if o1 <= o <= lim:
                    fp[o].add(s_)
        tab[f"{fam}_first"] = [int(bool(sym_of[a] & f1.get(o, set()))) for o, a in zip(tab.origin, tab.a)]
        tab[f"{fam}_persist"] = [int(bool(sym_of[a] & fp.get(o, set()))) for o, a in zip(tab.origin, tab.a)]
        feed = pit_syms if fam != "ORDER_Q0" else ann_syms
        tab[f"{fam}_feed"] = [("HELD" if sym_of[a] & feed else "MISSING_FEED") for a in tab.a]
    tab["store_issuer"] = [int(bool(sym_of[a] & store)) for a in tab.a]
    # 5. write the issued-row table (no outcome column) and the locked specification
    tab = tab.sort_values(["i", "a"]).reset_index(drop=True)
    tab.to_csv(OUT / "issued_table.csv.gz", index=False)
    inputs = {p: sha(RES / p) for p in ("agg-all-signals-a1/rows.csv.gz", "agg-all-signals-a1/predictions.csv.gz", "agg-all-signals-a1/protocol.json", "agg-all-signals-a1/results.json",
                                         "benchmark-verify-20261125/labels-v2.csv.gz", "benchmark-verify-20261125/BENCHMARK_V2_FREEZE.json", "order-feasibility-20261125/feasibility.json",
                                         "liquid250-benchmark-20261125/issuance.json")}
    inputs.update({p: sha(ROOT / p) for p in ("tools/personal/agg_all_signals_a1.py", "tools/personal/candidate_screen_20261125.py", "tools/personal/point_combo_c1.py",
                                              "docs/forecasting/final-plan/BENCHMARK_VERIFICATION_20261125.md", "docs/forecasting/final-plan/CANDIDATE_SCREEN_20261125.md",
                                              "docs/forecasting/final-plan/AGG_ALL_SIGNALS_A1_20261125.md")})
    inputs["issued_table.csv.gz"] = sha(OUT / "issued_table.csv.gz")
    spec = {"schema": "TR_POINT_COMBO_C1_SPEC", "locked_before": "any outcome (v2 label) was joined to this table",
            "continuation_brief": "TrendRadar_Sol_Continuation.md NOT FOUND on this Mac (checkout, Downloads, Documents, Desktop, research store, Spotlight, full data-volume search)",
            "population": {"origins": 407, "issued": n_issued, "scored": n_scored, "join": "(origin, permanent identity a)"},
            "units": "simple-return percentage points",
            "members": {"m": "matured median of v2 labels (row-pooled, grid origins j + 22 <= i), the benchmark comparator", "r_price": "A1 PRICE_RIDGE", "r_all": "A1 ALL_RIDGE"},
            "member_provenance": "A1 walk-forward (refit every 13 origins, matured rows only); ridge on clipped v2 simple-return pp labels; out-of-sample at every exposed origin",
            "known_deviation": "A1 member features use the provider-derived panel calendar, not the regular-session policy clock (BENCHMARK_VERIFICATION_20261125.md section 1: 254 origins' lookbacks count a non-regular bar, 67 miss a regular session); causal, no future information",
            "events": {"families": list(FAMS), "cap_pp_per_active_family": CAP, "overlap": "caps of overlapping active families add (CANDIDATE_SCREEN union rule)",
                       "persistence_primary": "first eligible origin only (the screened base policy)", "persistence_sensitivity": "every origin within 20 sessions (the screened variant)",
                       "feeds": "insider/pledge feed and announcement feed held for store issuers only; MISSING_FEED rows get no adjustment and are reported separately from observed absences",
                       "cutoff": "disclosure time at or before 15:30 IST on the origin date (first eligible origin)", "derivatives": "origin-day evening F&O data are not used"},
            "screen": {"formula": "gain = |y - m| - max(0, L - c - y, y - U - c); L, U = min/max of the permitted members; c = CAP x active families",
                       "variants": ["RIDGE_RANGE (c = 0)", "EVENTS_ONLY (L = U = m)", "BOTH"], "aggregation": "mean over scored stocks within an origin, then equal weight over origins",
                       "stop": "if the conservative upper bound cannot exceed +0.10 pp: RULED OUT ON THIS REPLAY; if only unresolved labels can carry it: DATA-LIMITED; an oracle that clears is only permission for step 3"},
            "step3_from_prompt": {"objective": "constrained absolute-error fit on earlier, matured, out-of-sample member predictions", "training_minimum_origins": 52, "refit_every_origins": 13,
                                  "fallback": "median", "inference": "26-origin moving-block bootstrap; candidate-specific label allowance; qualifies only if the adjusted lower bound exceeds +0.10 pp"},
            "step3_unresolved_without_brief": ["weight constraint form (simplex / bounds) for the numerical component", "fixed coefficient penalty value", "event-component coefficient bounds and sign rule"],
            "inputs_sha256": inputs}
    spec["sha256"] = canon(spec)
    (OUT / "spec.json").write_text(json.dumps(spec, indent=1))
    fl = {fam: {"first_active": int(tab[f"{fam}_first"].sum()), "persist_active": int(tab[f"{fam}_persist"].sum()), "missing_feed_rows": int((tab[f"{fam}_feed"] == "MISSING_FEED").sum())} for fam in FAMS}
    print(json.dumps({"spec_sha256": spec["sha256"], "issued_table_sha256": inputs["issued_table.csv.gz"], "rows": len(tab), "flags": fl}, indent=1))


def hand_checks():
    m, Lr, Ur = 1.0, 0.0, 2.0
    assert abs(gain(np.array([1.5]), m, Lr, Ur, 0.0)[0] - 0.5) < 1e-12          # inside the interval: the full |y - m|
    assert abs(gain(np.array([5.0]), m, Lr, Ur, 0.0)[0] - 1.0) < 1e-12          # outside: |y - m| - (y - U) = 4 - 3 = U - m
    assert abs(gain(np.array([5.0]), m, Lr, Ur, 4.0)[0] - 4.0) < 1e-12          # two overlapping events (2 + 2 pp): the interval reaches y
    assert abs(gain(np.array([-3.0]), m, m, m, 2.0)[0] - 2.0) < 1e-12           # events only, y below: |y - m| - (m - c - y) = 4 - 2
    assert gain(np.array([np.nan]), m, Lr, Ur, 0.0)[0] != gain(np.array([np.nan]), m, Lr, Ur, 0.0)[0]   # a missing label stays missing (never zero)
    return ["inside: y 1.5, m 1, [0,2] -> 0.5", "outside: y 5 -> 1.0 (= U - m)", "overlapping events c 4: y 5 -> 4.0", "events only y -3, c 2 -> 2.0", "missing label -> NaN, excluded and bounded separately"]


def stage_screen():
    import liquid250_benchmark_20261125 as L
    from app.forecast import inference as INF
    spec = json.loads((OUT / "spec.json").read_text())
    body = {k: v for k, v in spec.items() if k != "sha256"}
    assert canon(body) == spec["sha256"], "spec hash"
    assert sha(OUT / "issued_table.csv.gz") == spec["inputs_sha256"]["issued_table.csv.gz"], "table hash"
    checks = hand_checks()
    tab = pd.read_csv(OUT / "issued_table.csv.gz")
    lab = pd.read_csv(BV / "labels-v2.csv.gz")[["origin", "a", "v2"]]
    tab = tab.merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    y = np.expm1(tab["v2"].to_numpy()) * 100.0
    m = tab["m"].to_numpy()
    r1, r2 = tab["PRICE_RIDGE"].to_numpy(), tab["ALL_RIDGE"].to_numpy()
    Lr, Ur = np.minimum(m, np.minimum(r1, r2)), np.maximum(m, np.maximum(r1, r2))
    out = {"hand_checks": checks}
    unc = ((tab["cls"] == "UNRESOLVED") | (tab["clock_tag"] == "CLOCK_UNRESOLVED_KEPT_V1")).to_numpy()
    prox = tab["status"].astype(str).str.contains("PROVIDER_RECORD").to_numpy()
    for pers in ("first", "persist"):
        nfam = sum(tab[f"{f}_{pers}"].to_numpy() for f in FAMS)
        c = CAP * nfam
        variants = {"RIDGE_RANGE": (Lr, Ur, np.zeros(len(tab))), "EVENTS_ONLY": (m, m, c), "BOTH": (Lr, Ur, c)}
        res = {}
        for name, (lo, hi, cc) in variants.items():
            g = gain(y, m, lo, hi, cc)
            ub_row = np.maximum(m - (lo - cc), (hi + cc) - m)                   # best case for a missing label: y at the far end of the interval
            per = defaultdict(list)
            for i, gi in tab.groupby("i").indices.items():
                sc = np.isfinite(y[gi])
                gs = g[gi][sc]
                per["scored"].append(gs.mean())
                per["issued_lower"].append(gs.sum() / len(gi))                                   # unscored rows counted as zero gain
                per["issued_upper"].append((gs.sum() + ub_row[gi][~sc].sum()) / len(gi))          # unscored rows at their interval maximum
                keep = sc & ~unc[gi] & ~prox[gi]
                per["documentary_only"].append(g[gi][keep].mean())
                uu = sc & unc[gi]
                per["uncertain_at_max"].append((gs.sum() - g[gi][uu].sum() + ub_row[gi][uu].sum()) / sc.sum())
                per["share_rows_with_event"].append(float((cc[gi] > 0).mean()))
            a = {k: np.array(v) for k, v in per.items()}
            lo95, hi95 = INF.block_ci_mean(a["scored"], 0.95, 26, 3000)
            res[name] = {"scored_mean_pp": float(a["scored"].mean()), "scored_ci95": [float(lo95), float(hi95)], "issued_lower_pp": float(a["issued_lower"].mean()),
                         "issued_upper_pp": float(a["issued_upper"].mean()), "documentary_only_pp": float(a["documentary_only"].mean()), "uncertain_at_max_pp": float(a["uncertain_at_max"].mean()),
                         "share_rows_with_event": float(a["share_rows_with_event"].mean())}
        res["events_beyond_ridge_pp"] = res["BOTH"]["scored_mean_pp"] - res["RIDGE_RANGE"]["scored_mean_pp"]
        out[f"persistence_{pers}"] = res
    out["member_spread"] = {"mean_U_minus_L_pp": float(np.nanmean(Ur - Lr)), "median_U_minus_L_pp": float(np.nanmedian(Ur - Lr)),
                            "rmse_pp": {k: float(np.sqrt(np.nanmean((v - y) ** 2))) for k, v in (("m", m), ("PRICE_RIDGE", r1), ("ALL_RIDGE", r2))}}
    p = out["persistence_first"]["BOTH"]
    out["screen_verdict"] = ("PASSES_ORACLE (permission for step 3 only)" if p["issued_lower_pp"] > MARGIN else
                             ("DATA-LIMITED" if max(p["issued_upper_pp"], p["uncertain_at_max_pp"]) > MARGIN else "RULED OUT ON THIS REPLAY"))
    (OUT / "screen.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("inputs", "screen"))
    {"inputs": stage_inputs, "screen": stage_screen}[ap.parse_args().stage]()


if __name__ == "__main__":
    main()
