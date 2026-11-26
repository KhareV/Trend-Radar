#!/usr/bin/env python3
"""Precision-first continuation, Phase A (owner directive, 26 Nov 2026 evening): three bounded checks on EXISTING work, no new model fit.

  a1  acquisition clock census: does the results-document collector's consolidated-first rule (nse_results_docs_sync.pilot_rows) omit a
      standalone filing that was public BEFORE the consolidated one? How many benchmark issued rows fall in that window? (no outcomes)
  a2  market-cap accuracy of FUND_PIT_A1's proxy vs the exchange's own daily MCAP file (issue size x close), 2024-02 onward (no outcomes)
  a3  RANK_STACK attribution from saved predictions only (A/B/C/D aggregation x training design), exposed historical origins only

Reads local files only; writes research/precision-20261126/. Never reads a prospective journal or sealed record."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "precision-20261126"
SEALED = ("shadow", "stack-fwd", "stack-fwd-v2", "rev-fwd", "range-iv-shadow")


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def guard(p: Path) -> Path:
    rel = p.resolve().relative_to(R.resolve()) if p.resolve().is_relative_to(R.resolve()) else None
    if rel is not None and rel.parts and rel.parts[0] in SEALED:
        raise SystemExit(f"refused: {p} is a prospective/sealed path")
    return p


# ------------------------------------------------------------------------------------------------------------------------------ A1
def first_publication(rows: list[dict]) -> dict:
    """(symbol, period end) -> {basis: (earliest publish datetime, quality, seq list)} from listing rows (both bases kept)."""
    from app.forecast import earnings as E
    out: dict = defaultdict(dict)
    for r in rows:
        t, q = E.publish_time(r)
        if t is None:
            continue
        b = "C" if r["consolidated"] == "Consolidated" else "S"
        k = (r["symbol"], r["toDate"])
        cur = out[k].get(b)
        if cur is None or t < cur[0]:
            out[k][b] = (t, q, [r["seqNumber"]] + (cur[2] if cur else []))
        else:
            cur[2].append(r["seqNumber"])
    return out


def omission_windows(first: dict, fetched: set[str]) -> list[dict]:
    """issuer-periods where a standalone filing was public strictly before the first consolidated one. `standalone_fetched` tells whether any
    standalone document of that period is in the collector manifest (then nothing was omitted)."""
    w = []
    for (sym, pe), by in first.items():
        if "S" in by and "C" in by and by["S"][0] < by["C"][0]:
            w.append({"symbol": sym, "period_end": pe, "t_S": by["S"][0], "t_C": by["C"][0], "q_S": by["S"][1], "q_C": by["C"][1],
                      "gap_days": (by["C"][0] - by["S"][0]).total_seconds() / 86400, "standalone_fetched": any(s in fetched for s in by["S"][2])})
    return w


def stage_a1():
    import nse_results_docs_sync as S
    import liquid250_benchmark_20261125 as L
    from app.forecast import announce as AN
    OUT.mkdir(parents=True, exist_ok=True)
    rows = S.load_listing()
    man = [json.loads(x) for x in (R / "nse-results-docs" / "manifest.ndjson").read_text().splitlines() if x.strip()]
    fetched = {m["seq"] for m in man if m.get("status") == "ok"}
    queued = {m["seq"] for m in man}
    first = first_publication(rows)
    W = omission_windows(first, fetched)
    both = sum(1 for v in first.values() if "S" in v and "C" in v)
    c = L.ctx()
    info, dates = c["info"], tuple(c["bp"].dates)
    sym_to_a = defaultdict(set)
    for a, x in enumerate(info):
        for s_ in x["symbols"]:
            sym_to_a[s_].add(a)
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a", "i"])
    exposed = set(L.exposed())
    meta = meta[meta.origin.isin(exposed)]
    by_a = meta.groupby("a")
    cur500 = set(pd.read_csv(ROOT / "backend/data/nifty500.csv").Symbol)
    hits, quarantined = [], 0
    for w in W:
        if w["standalone_fetched"]:
            continue
        ids = sym_to_a.get(w["symbol"], set())
        if len(ids) != 1:
            quarantined += 1 if len(ids) > 1 else 0
            continue
        a = next(iter(ids))
        s0, s1 = AN.assign_session(w["t_S"], dates), AN.assign_session(w["t_C"], dates)
        if s0 is None or a not in by_a.groups:
            continue
        g = by_a.get_group(a)
        s1 = s1 if s1 is not None else 10 ** 9
        aff = g[(g.i >= s0) & (g.i < s1)]
        for o in aff.origin:
            hits.append({"origin": o, "a": a, "symbol": w["symbol"], "period_end": w["period_end"], "survivor": info[a]["symbols"][-1] in cur500})
    H = pd.DataFrame(hits).drop_duplicates(["origin", "a"]) if hits else pd.DataFrame(columns=["origin", "a", "symbol", "period_end", "survivor"])
    n_o = meta.groupby("origin").size()
    aff_o = H.groupby("origin").size().reindex(n_o.index).fillna(0)
    share_o = aff_o / n_o
    gaps = np.array([w["gap_days"] for w in W])
    yr = H.origin.str[:4].value_counts().sort_index() if len(H) else pd.Series(dtype=int)
    yr_share = (H.groupby(H.origin.str[:4]).size() / meta.groupby(meta.origin.str[:4]).size()).fillna(0) if len(H) else pd.Series(dtype=float)
    res = {"inputs": {"listing_rows": len(rows), "manifest_entries": len(man), "manifest_sha256": sha(R / "nse-results-docs" / "manifest.ndjson"),
                      "listing_files": len(list((R / "nse-results").glob("*.json.gz"))) + len(list((R / "nse-integrated").glob("*.json.gz")))},
           "issuer_periods": len(first), "issuer_periods_with_both_bases": both,
           "standalone_strictly_first": len(W),
           "standalone_first_and_not_fetched": int(sum(not w["standalone_fetched"] for w in W)),
           "standalone_first_but_fetched": int(sum(w["standalone_fetched"] for w in W)),
           "gap_days_quantiles": {q: float(np.quantile(gaps, q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9, 0.99)} if len(gaps) else None,
           "gap_over_1_day": int((gaps > 1).sum()) if len(gaps) else 0,
           "time_quality_standalone": dict(pd.Series([w["q_S"] for w in W]).value_counts()) if W else {},
           "identity_quarantined_windows": quarantined,
           "affected_issued_rows": int(len(H)), "issued_rows": int(len(meta)), "row_share": float(len(H) / len(meta)),
           "date_balanced_share": float(share_o.mean()), "origins_affected": int((aff_o > 0).sum()), "max_origin_share": float(share_o.max()),
           "affected_by_year": yr.to_dict(), "affected_share_by_year": {k: float(v) for k, v in yr_share.items()},
           "affected_survivor_share": float(H.survivor.mean()) if len(H) else None,
           "uncollected_note": "issuers with no listing file at all (later-delisted names) are UNKNOWN, not counted as omissions",
           "reopen_rule_proposed": "material if > 5% of issued rows in any year are affected"}
    res["material"] = bool(any(v > 0.05 for v in res["affected_share_by_year"].values()))
    H.to_csv(OUT / "a1_affected_rows.csv.gz", index=False)
    (OUT / "a1_census.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


def asof_select(docs: list[dict], cutoff: dt.datetime) -> dict:
    """PROSPECTIVE FIX (not applied to any existing study): per period, the preferred basis AMONG DOCUMENTS ALREADY PUBLIC at the cutoff
    (consolidated if public, else standalone); a later consolidated filing never hides an earlier standalone one. docs: {period_end, basis, publish}."""
    best: dict = {}
    for d in docs:
        if d["publish"] > cutoff:
            continue
        k = d["period_end"]
        cur = best.get(k)
        rank = (1 if d["basis"] == "C" else 0, d["publish"])
        if cur is None or rank > ((1 if cur["basis"] == "C" else 0), cur["publish"]):
            best[k] = d
    return best


def cap_at_origin(raw_close_origin: float, shares_at_period_end: float, share_events: list[tuple[str, float]], period_end: str, origin: str) -> float | None:
    """PROSPECTIVE FIX for the FUND market-cap proxy (not applied to any existing study): raw origin close x shares at the period end x the
    product of SHARE-COUNT factors (splits, bonuses; ratio new/old shares) whose ex-date is after the period end and on or before the origin.
    Cash dividends and other price re-basings never enter (they change no share count). Unknown inputs -> None."""
    if not (raw_close_origin and shares_at_period_end) or raw_close_origin <= 0 or shares_at_period_end <= 0:
        return None
    f = 1.0
    for ex, ratio in share_events:
        if period_end < ex <= origin:
            if not ratio or ratio <= 0:
                return None
            f *= ratio
    return raw_close_origin * shares_at_period_end * f


# ------------------------------------------------------------------------------------------------------------------------------ A2
def stage_a2():
    import fund_pit_a1 as F
    import liquid250_benchmark_20261125 as L
    from app.forecast import announce as AN
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    bp, row_of, info = c["bp"], c["row_of"], c["info"]
    dates = tuple(bp.dates)
    darr = np.array(dates)
    ixp = {d: i for i, d in enumerate(dates)}
    raw, adj = bp.raw_close, bp.close
    by = F.summaries()
    for v in by.values():
        for s in v:
            s["sess"] = AN.assign_session(dt.datetime.strptime(s["publish"], "%Y-%m-%d %H:%M:%S"), dates)
    mc = {}
    for f in sorted((R / "nse-pr").glob("*-mcap.csv.gz")):
        d = f.name[:10]
        try:
            df = pd.read_csv(f, usecols=["Symbol", "Series", "Issue Size", "Close Price/Paid up value(Rs.)", "Market Cap(Rs.)"])
        except (ValueError, OSError):
            continue
        df = df[df.Series == "EQ"]
        mc[d] = dict(zip(df.Symbol.astype(str), zip(df["Issue Size"].astype(float), df["Close Price/Paid up value(Rs.)"].astype(float), df["Market Cap(Rs.)"].astype(float))))
    mdates = sorted(mc)
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    meta = meta[meta.origin.isin(set(L.exposed())) & (meta.origin >= mdates[0])]
    fx = pd.read_csv(R / "fund-pit-a1" / "features.csv.gz")
    rows = []
    for r in meta.itertuples():
        o, a = r.origin, int(r.a)
        i = ixp[o]
        if o not in mc:
            continue
        docs = F.known_docs(by, info[a]["symbols"], i)
        if not docs:
            continue
        # FUND's own reference choice (char_at): latest-published version per (pe, ytd), latest FRESH doc with shares
        ver = {}
        for k in docs:
            ver[(k["pe"], k["ytd_months"])] = k
        kn = sorted(ver.values(), key=lambda k: (k["pe"], k["publish"]))
        od = dt.date.fromisoformat(o)
        sh = next((k for k in reversed(kn) if (od - k["pe"]).days <= F.STALE_DAYS and k["shares"]), None)
        pr = row_of[a]
        if sh is None or pr < 0:
            continue
        j = int(np.searchsorted(darr, str(sh["pe"]), side="right")) - 1
        if j < 0 or not (np.isfinite(raw[pr, j]) and np.isfinite(adj[pr, j]) and np.isfinite(adj[pr, i])):
            continue
        est = sh["shares"] * raw[pr, j] * adj[pr, i] / adj[pr, j]
        sym = next((s_ for s_ in reversed(info[a]["symbols"]) if s_ in mc[o]), None)
        if sym is None:
            continue
        iss, cl, cap = mc[o][sym]
        f_ratio = (adj[pr, i] / raw[pr, i]) / (adj[pr, j] / raw[pr, j]) if np.isfinite(raw[pr, i]) else np.nan
        rows.append({"origin": o, "a": a, "symbol": sym, "shares_pe": str(sh["pe"]), "shares_seq": sh["seq"], "shares_filed": sh["shares"], "issue_size": iss,
                     "raw_close_origin": raw[pr, i], "mcap_close": cl, "est_cap": est, "exch_cap": cap, "adj_factor_change": f_ratio,
                     "share_ratio": iss / sh["shares"], "price_ratio_vs_exch": raw[pr, i] / cl if cl else np.nan})
    D = pd.DataFrame(rows)
    D["err"] = D.est_cap / D.exch_cap - 1
    D["abs_err"] = D.err.abs()

    def cause(x):
        if abs(x.price_ratio_vs_exch - 1) > 0.005:
            return "PRICE_MISMATCH"
        if abs(x.share_ratio - 1) <= 0.01:
            return "SHARES_OK"
        if abs(x.adj_factor_change - 1) > 0.02 and abs(x.share_ratio * x.adj_factor_change - 1) <= 0.05:
            return "SPLIT_BONUS_FACTOR_ROUNDTRIP"
        if abs(x.adj_factor_change - 1) > 0.02:
            return "CORPORATE_ACTION_UNRESOLVED"
        if 0.01 < abs(x.share_ratio - 1) <= 0.20:
            return "ISSUANCE_OR_BUYBACK_STALE_SHARES"
        return "LARGE_SHARE_MISMATCH_UNIT_OR_IDENTITY"
    D["stratum"] = D.apply(cause, axis=1)
    D.to_csv(OUT / "a2_cap_rows.csv.gz", index=False)
    e = D.abs_err

    def q(s):
        return {"n": int(len(s)), "median": float(s.median()), "p90": float(s.quantile(0.9)), "p95": float(s.quantile(0.95)),
                "gt2pct": float((s > 0.02).mean()), "gt5pct": float((s > 0.05).mean()), "gt10pct": float((s > 0.10).mean())}
    res = {"window": [D.origin.min(), D.origin.max()], "origins": int(D.origin.nunique()), "matched_rows": int(len(D)),
           "issued_rows_in_window": int(len(meta)), "coverage": float(len(D) / len(meta)), "abs_error": q(e), "bias_median": float(D.err.median()),
           "by_stratum": {k: q(g.abs_err) for k, g in D.groupby("stratum")}}
    # valuation-rank agreement: bm and ey recomputed with exchange cap vs FUND's estimate (same numerators), within origin
    m = D.merge(fx[["origin", "a", "bm", "ey"]], on=["origin", "a"], how="left")
    agree = {}
    for f in ("bm", "ey"):
        z = m.dropna(subset=[f]).copy()
        z[f + "_x"] = z[f] * z.est_cap / z.exch_cap
        per = z.groupby("origin").apply(lambda g: g[f].rank().corr(g[f + "_x"].rank()) if len(g) >= 30 else np.nan).dropna()

        def qtile(g, col):
            return pd.qcut(g[col].rank(method="first"), 5, labels=False)
        qa = z.groupby("origin").apply(lambda g: float(((qtile(g, f) == 4) == (qtile(g, f + "_x") == 4)).mean() * 0.5 + ((qtile(g, f) == 0) == (qtile(g, f + "_x") == 0)).mean() * 0.5) if len(g) >= 30 else np.nan).dropna()
        agree[f] = {"median_rank_corr": float(per.median()), "min_rank_corr": float(per.min()), "origins": int(len(per)), "median_top_bottom_quintile_agreement": float(qa.median())}
    res["valuation_rank_agreement"] = agree
    # adjudication sample: 30 largest discrepancies + 30 fixed random (seed 20261126), cause from the original XBRL share facts and exchange files
    rng = np.random.default_rng(20261126)
    big = D.sort_values("abs_err", ascending=False).drop_duplicates("a").head(30)
    rest = D.drop(big.index)
    rnd = rest.iloc[rng.choice(len(rest), 30, replace=False)]
    adj_s = pd.concat([big.assign(sample="largest"), rnd.assign(sample="random")])
    adj_s.to_csv(OUT / "a2_adjudication60.csv", index=False)
    res["adjudication60"] = {"largest": big.stratum.value_counts().to_dict(), "random": rnd.stratum.value_counts().to_dict(),
                             "method": "automated cause attribution from the filing's own paid-up/face-value facts, the exchange issue size and close, and the exchange-panel adjustment factor; not a manual page reading"}
    res["reopen_rule_proposed"] = {"gt5pct_share_over": 0.05, "median_rank_agreement_under": 0.98}
    res["material"] = bool(res["abs_error"]["gt5pct"] > 0.05 or min(v["median_rank_corr"] for v in agree.values()) < 0.98)
    res["code_checks"] = {"period_state_key": "(period end, ytd months) without basis: one basis per (symbol, period) by the collector's rule, so no clash in this store; "
                                              "a store keeping both bases would need basis in the key", "zero_rule": "exact-zero np/cfo/book/assets -> missing; dividends zero kept",
                          "capex": "abs() of purchases (sign convention varies by filer)", "ttm": "same basis for every component; ytd 3/6/9/12 only"}
    (OUT / "a2_cap.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


# ------------------------------------------------------------------------------------------------------------------------------ A3
def stage_a3():
    from scipy.stats import spearmanr
    from app.forecast import inference as INF
    OUT.mkdir(parents=True, exist_ok=True)
    pA = guard(R / "agg-all-signals-a1" / "predictions.csv.gz")
    pR = guard(R / "rank-obj-a1" / "predictions.csv.gz")
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a", "i"])
    A = pd.read_csv(pA)
    Rr = pd.read_csv(pR)
    assert np.array_equal(A.a.to_numpy(), meta.a.to_numpy()) and np.array_equal(A.i.to_numpy(), meta.i.to_numpy()), "A1 row order"
    assert np.array_equal(Rr.a.to_numpy(), meta.a.to_numpy()) and (Rr.origin.to_numpy() == meta.origin.to_numpy()).all(), "RANK_OBJ row order"
    assert not meta.duplicated(["origin", "a"]).any()
    assert np.allclose(Rr.STACK.to_numpy(), A.STACK.to_numpy(), equal_nan=True)
    x = meta.assign(ALL_RIDGE=A.ALL_RIDGE, ALL_GBT=A.ALL_GBT, STACK=A.STACK, RANK_RIDGE=Rr.RANK_RIDGE, RANK_GBT=Rr.RANK_GBT)
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    import liquid250_benchmark_20261125 as L
    x = x[x.origin.isin(set(L.exposed()))].merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    # scores on the issued cross-section BEFORE dropping unresolved labels; ranks among rows with both predictions (average ties)
    have = x[["ALL_RIDGE", "ALL_GBT", "RANK_RIDGE", "RANK_GBT"]].notna().all(axis=1)
    elig = {"issued_rows": int(len(x)), "rows_with_all_predictions": int(have.sum()), "rows_with_label": int(x.v2.notna().sum())}
    x = x[have].copy()
    g = x.groupby("origin")
    rk = lambda s: (s.rank(method="average") - 0.5) / s.count() - 0.5  # noqa: E731
    x["A"] = 0.5 * (x.ALL_RIDGE + x.ALL_GBT)
    x["B"] = 0.5 * (g.ALL_RIDGE.transform(rk) + g.ALL_GBT.transform(rk))
    x["C"] = 0.5 * (x.RANK_RIDGE + x.RANK_GBT)
    x["D"] = 0.5 * (g.RANK_RIDGE.transform(rk) + g.RANK_GBT.transform(rk))
    assert np.allclose(x.A, x.STACK)
    x = x.dropna(subset=["v2"])
    x["y"] = np.expm1(x.v2) * 100
    ic = {k: pd.Series({o: spearmanr(gg[k], gg.y).correlation for o, gg in x.groupby("origin")}).sort_index() for k in "ABCD"}

    def st(s):
        a = s.dropna().to_numpy()
        lo, hi = INF.block_ci_mean(a, 0.95, 26, 4000, seed=0)
        return {"mean": float(a.mean()), "ci95": [float(lo), float(hi)], "n": int(len(a))}
    top = {k: x.groupby("origin").apply(lambda gg: gg.nlargest(20, k).y.mean() - gg.y.mean()) for k in "ABCD"}
    res = {"inputs_sha256": {"agg-all-signals-a1/predictions.csv.gz": sha(pA), "rank-obj-a1/predictions.csv.gz": sha(pR)}, "eligibility": elig,
           "ic": {k: st(v) for k, v in ic.items()},
           "differences": {"B-A aggregation (original models)": st(ic["B"] - ic["A"]), "D-B training design | rank aggregation": st(ic["D"] - ic["B"]),
                           "D-C aggregation (new models)": st(ic["D"] - ic["C"]), "C-A training design | raw average": st(ic["C"] - ic["A"]),
                           "D-A total": st(ic["D"] - ic["A"])},
           "top20_excess_pp": {k: st(v) for k, v in top.items()},
           "reproduction": {"A_ic_expected": 0.0517994, "D_ic_expected": 0.0614826, "D_minus_A_expected": 0.0096832},
           "note": "descriptive post-result attribution; C mixes ridge and GBT outputs on their own (rank-target) scales; D-B cannot separate target vs weights vs tree loss"}
    res["reproduction"]["matches"] = bool(abs(res["ic"]["A"]["mean"] - 0.0517994) < 1e-6 and abs(res["ic"]["D"]["mean"] - 0.0614826) < 1e-6)
    (OUT / "a3_attribution.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


def stage_a3b():
    """EXECUTABLE top-20 (owner review, 26 Nov): picks are made on the ISSUED cross-section from predictions only, BEFORE any label is
    known; unresolved picks are counted and bounded (each unresolved pick at the origin's lowest and highest resolved return) instead of being
    silently replaced. The earlier a3 top-20 selected among label-resolved rows only."""
    from app.forecast import inference as INF
    import liquid250_benchmark_20261125 as L
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a", "i"])
    A = pd.read_csv(R / "agg-all-signals-a1" / "predictions.csv.gz")
    Rr = pd.read_csv(R / "rank-obj-a1" / "predictions.csv.gz")
    x = meta.assign(ALL_RIDGE=A.ALL_RIDGE, ALL_GBT=A.ALL_GBT, RANK_RIDGE=Rr.RANK_RIDGE, RANK_GBT=Rr.RANK_GBT)
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    x = x[x.origin.isin(set(L.exposed()))].merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    g = x.groupby("origin")
    rk = lambda s: (s.rank(method="average") - 0.5) / s.count() - 0.5  # noqa: E731
    x["A"] = 0.5 * (x.ALL_RIDGE + x.ALL_GBT)
    x["B"] = 0.5 * (g.ALL_RIDGE.transform(rk) + g.ALL_GBT.transform(rk))
    x["C"] = 0.5 * (x.RANK_RIDGE + x.RANK_GBT)
    x["D"] = 0.5 * (g.RANK_RIDGE.transform(rk) + g.RANK_GBT.transform(rk))
    x["y"] = np.expm1(x.v2) * 100
    res = {"rule": "top-20 by prediction on all issued rows (label unknown at selection); excess = mean pick return - mean resolved return of the origin"}
    for k in "ABCD":
        rows = []
        for o, h in x.groupby("origin"):
            pick = h.nlargest(20, k)
            base = h.y.mean()
            un = int(pick.y.isna().sum())
            lo = pick.y.fillna(h.y.min()).mean() - base
            hi = pick.y.fillna(h.y.max()).mean() - base
            rows.append((o, pick.y.mean() - base, lo, hi, un))
        d = pd.DataFrame(rows, columns=["origin", "resolved", "low", "high", "unresolved"])

        def st(s):
            a = s.dropna().to_numpy()
            l_, h_ = INF.block_ci_mean(a, 0.95, 26, 4000, seed=0)
            return {"mean": float(a.mean()), "ci95": [float(l_), float(h_)]}
        res[k] = {"resolved_picks_only": st(d.resolved), "unresolved_at_origin_min": st(d.low), "unresolved_at_origin_max": st(d.high),
                  "unresolved_picks_total": int(d.unresolved.sum()), "origins_with_unresolved_pick": int((d.unresolved > 0).sum())}
    (OUT / "a3b_top20_executable.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("a1", "a2", "a3", "a3b"))
    globals()["stage_" + ap.parse_args().stage]()


if __name__ == "__main__":
    main()
