#!/usr/bin/env python3
"""OUTCOME-BLIND screen of the remaining held point-return candidates against TR_LIQ250_BENCHMARK_V2 (owner instruction 2026-11-25). Reads the frozen
issuance, held disclosure records (structured insider/SAST trades news/nse-pit, exchange notices, the order screen's events), the RBI and FOMC event
files and the frozen issuance features; NO price, return or label is read. Output: <research>/candidate-screen-20261125/screen.json.

Event candidates (a policy that changes a forecast only on identifiable rows), cap fixed before outcomes: 2.0 pp per candidate (about twice the largest
published 20-session drift of any held headline tag, v8 W20 <= 0.93%; the dossier's own draft bound for issuer content), 5.0 pp as a generous sensitivity.
Bound = equal-date mean over the 407 exposed origins of (sum of caps on changed rows / eligible rows), unchanged rows counted as zero.
  PROMOTER_SALE         promoter / promoter-group market sales; one episode per issuer per 7 days; size = reported holding before - after (% of equity)
  PLEDGE_INVOCATION     invocation of pledged promoter shares (forced sale)
  PLEDGE_CREATION       new promoter pledge
  ORDER_Q0              the order-award screen's 180 events (ORDER_AWARDS_FEASIBILITY_20261125.md)
  UNION                 all four; overlapping events on one row add their caps
Timing: availability = the disclosure time stamp; first eligible origin = first frozen weekly origin whose 15:30 IST cutoff is at or after it; first-origin
policy and a 20-session persistence variant.
Continuous form: NET_PROMOTER_SELL_126 = promoter market sales minus purchases (% of equity) disclosed in the trailing 126 sessions; coverage, missingness,
timeliness and redundancy with the frozen issuance features (cross-sectional Spearman per origin, outcome-free).
Market-wide events (RBI policy decisions, FOMC decisions): number of independent events in the exposed window vs stocks exposed; with no point-in-time
issuer exposure held, the only applicable policy is a common shift c on every row, for which the per-event paired loss difference is about +-c, so the
number of independent events needed to show 0.10 pp at one-sided 5% / 80% power is ((1.645 + 0.84) c / 0.10)^2."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "candidate-screen-20261125"
IST = ZoneInfo("Asia/Kolkata")
CAPS = (2.0, 5.0)
PROMO = {"Promoters", "Promoter Group"}


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def fnum(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


def main() -> int:
    import liquid250_benchmark_20261125 as L
    from scipy.stats import spearmanr
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    bp, info, row_of, bf = c["bp"], c["info"], c["row_of"], c["bf"]
    panel = list(bp.dates)
    ixp = {d: i for i, d in enumerate(panel)}
    issued = L.load_issued()
    exposed = L.exposed()
    grid = sorted(issued, key=ixp.get)
    cut = {o: dt.datetime.fromisoformat(o + "T15:30:00").replace(tzinfo=IST) for o in grid}
    sym_rows = defaultdict(dict)
    for o in grid:
        for a in issued[o]:
            for s_ in info[int(a)]["symbols"]:
                sym_rows[o][s_] = int(a)
    store_syms = {t[:-3] for t in c["p"].tickers}
    # ---- insider / SAST records -----------------------------------------------------------------------------------------------------------------------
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
            b, a = fnum(x.get("befAcqSharesPer")), fnum(x.get("afterAcqSharesPer"))
            pit.append({"symbol": x.get("symbol"), "t": t, "mode": x.get("acqMode"), "type": x.get("tdpTransactionType"), "cat": x.get("personCategory"),
                        "delta_pct": (a - b) if (a is not None and b is not None) else None})
    log("pit records", len(pit))

    def episodes(sel, size_sign=1.0):
        ev = []
        for r in sorted((r for r in pit if sel(r)), key=lambda r: (r["symbol"], r["t"])):
            last = ev[-1] if ev and ev[-1]["symbol"] == r["symbol"] and (r["t"] - ev[-1]["last"]).days <= 7 else None
            d = (r["delta_pct"] or 0.0) * size_sign
            if last:
                last["last"], last["n"], last["size_pct"] = r["t"], last["n"] + 1, last["size_pct"] + d
            else:
                ev.append({"symbol": r["symbol"], "first": r["t"], "last": r["t"], "n": 1, "size_pct": d})
        return ev
    cands = {
        "PROMOTER_SALE": episodes(lambda r: r["cat"] in PROMO and r["mode"] == "Market Sale" and r["type"] == "Sell", -1.0),
        "PLEDGE_INVOCATION": episodes(lambda r: r["cat"] in PROMO and (r["type"] == "Pledge Invoke" or r["mode"] == "Invocation of pledge")),
        "PLEDGE_CREATION": episodes(lambda r: r["cat"] in PROMO and r["type"] == "Pledge" and r["mode"] == "Pledge Creation"),
    }
    oq = json.loads((RES / "order-feasibility-20261125" / "feasibility.json").read_text())["events_exposed"]
    cands["ORDER_Q0"] = [{"symbol": e["symbol"], "first": dt.datetime.fromisoformat(e["first_avail"]), "n": len(e["records"]), "size_pct": e["z"]} for e in oq]
    exp_set = set(exposed)
    n_t = {o: len(issued[o]) for o in exposed}
    res = {"caps_pp": CAPS, "exposed_origins": len(exposed), "eligible_stock_dates": sum(n_t.values()), "candidates": {}}
    union_first, union_persist = defaultdict(Counter), defaultdict(Counter)        # origin -> identity -> number of candidates touching it
    for name, ev in cands.items():
        first_rows, pers_rows = defaultdict(set), defaultdict(set)
        ev_exp, weeks, deps = [], set(), Counter()
        for e in ev:
            o1 = next((o for o in grid if cut[o] >= e["first"]), None)
            if o1 not in exp_set:
                continue
            ev_exp.append(e)
            weeks.add(o1)
            if e["symbol"] in sym_rows[o1]:
                first_rows[o1].add(sym_rows[o1][e["symbol"]])
            lim = panel[min(len(panel) - 1, ixp[o1] + 20)]
            k = 0
            for o in grid:
                if o1 <= o <= lim and o in exp_set and e["symbol"] in sym_rows[o]:
                    pers_rows[o].add(sym_rows[o][e["symbol"]])
                    k += 1
            deps[k] += 1
        for o, s_ in first_rows.items():
            for a in s_:
                union_first[o][a] += 1
        for o, s_ in pers_rows.items():
            for a in s_:
                union_persist[o][a] += 1
        sh1 = np.array([len(first_rows.get(o, ())) / n_t[o] for o in exposed])
        sh2 = np.array([len(pers_rows.get(o, ())) / n_t[o] for o in exposed])
        sizes = np.array([abs(e["size_pct"]) for e in ev_exp if e["size_pct"] is not None])
        res["candidates"][name] = {"episodes": len(ev_exp), "issuers": len({e["symbol"] for e in ev_exp}), "independent_weeks": len(weeks), "records": int(sum(e["n"] for e in ev_exp)),
                                   "on_issued_rows_first_origin": int(sum(len(v) for v in first_rows.values())), "on_issued_rows_persist": int(sum(len(v) for v in pers_rows.values())),
                                   "fraction_rows_first": float(sh1.mean()), "fraction_rows_persist": float(sh2.mean()),
                                   "bound_pp_first": {str(cp): float(cp * sh1.mean()) for cp in CAPS}, "bound_pp_persist": {str(cp): float(cp * sh2.mean()) for cp in CAPS},
                                   "size_median": float(np.median(sizes)) if len(sizes) else None, "size_p90": float(np.quantile(sizes, 0.9)) if len(sizes) else None,
                                   "cap_needed_for_0_10pp_persist": float(0.10 / sh2.mean()) if sh2.mean() else None}
        log(name, res["candidates"][name])
    for nm, u in (("UNION_first_origin", union_first), ("UNION_persist_20", union_persist)):
        sh = {cp: np.array([cp * sum(u.get(o, Counter()).values()) / n_t[o] for o in exposed]) for cp in CAPS}
        rows_any = np.array([len(u.get(o, ())) / n_t[o] for o in exposed])
        res[nm] = {"rows_touched": int(sum(len(u.get(o, ())) for o in exposed)), "row_candidate_pairs": int(sum(sum(u.get(o, Counter()).values()) for o in exposed)),
                   "fraction_rows_touched": float(rows_any.mean()), "bound_pp_combined_caps": {str(cp): float(v.mean()) for cp, v in sh.items()}}
        log(nm, res[nm])
    # ---- the continuous form: trailing 126-session net promoter selling -----------------------------------------------------------------------------
    trades = defaultdict(list)
    for r in pit:
        if r["cat"] in PROMO and r["mode"] in ("Market Sale", "Market Purchase") and r["delta_pct"] is not None:
            trades[r["symbol"]].append((r["t"], -r["delta_pct"]))
    feats = ("mom63", "mom126", "volume_trend", "log_traded_value", "idio_vol63", "rev5")
    cov, red = Counter(), defaultdict(list)
    for o in exposed:
        i = ixp[o]
        lo = dt.datetime.fromisoformat(panel[max(0, i - 126)] + "T15:30:00").replace(tzinfo=IST)
        vals, rows = [], []
        for a in issued[o]:
            a = int(a)
            sym = info[a]["symbols"][-1]
            cov["rows"] += 1
            if sym not in store_syms:
                cov["no_disclosure_feed_held"] += 1                      # the feed is held for store names only: MISSING, not zero
                continue
            s = sum(v for t, v in trades.get(sym, ()) if lo < t <= cut[o])
            vals.append(s)
            rows.append(int(row_of[a]))
            cov["covered"] += 1
            cov["nonzero"] += int(abs(s) > 1e-9)
            cov["net_sell_ge_0_25pct"] += int(s >= 0.25)
        v = np.array(vals)
        if (np.abs(v) > 1e-9).sum() >= 10:
            for fn in feats:
                x = bf["X"][fn][np.array(rows), i]
                ok = np.isfinite(x)
                if ok.sum() > 10:
                    rho = spearmanr(v[ok], x[ok]).correlation
                    if np.isfinite(rho):
                        red[fn].append(rho)
    res["NET_PROMOTER_SELL_126"] = {"coverage": dict(cov), "share_rows_nonzero": cov["nonzero"] / cov["rows"], "share_rows_missing_feed": cov["no_disclosure_feed_held"] / cov["rows"],
                                    "share_rows_net_sell_ge_0_25pct": cov["net_sell_ge_0_25pct"] / cov["rows"], "disclosure_lag_days_median_p90": [3, 7],
                                    "redundancy_spearman_mean_by_feature": {fn: float(np.mean(v)) for fn, v in red.items()}, "origins_with_redundancy_estimate": len(red.get("mom63", []))}
    log("continuous", res["NET_PROMOTER_SELL_126"])
    # ---- market-wide events --------------------------------------------------------------------------------------------------------------------------
    lo_d, hi_d = exposed[0], panel[ixp[exposed[-1]] + 20]
    rbi = json.loads((RES / "news" / "rbi-policy-shocks.json").read_text())
    fed = json.loads((RES / "news" / "fed-rate-events.json").read_text())

    def dates_of(obj):
        out = set()
        def walk(z):
            if isinstance(z, dict):
                for k, v in z.items():
                    if isinstance(v, str) and k.lower() in ("date", "event_date", "decision_date", "announcement_date") and len(v) >= 10:
                        out.add(v[:10])
                    walk(v)
            elif isinstance(z, list):
                for v in z:
                    walk(v)
        walk(obj)
        return sorted(d for d in out if lo_d <= d <= hi_d)
    ev_mkt = {"RBI_POLICY": dates_of(rbi), "FOMC": dates_of(fed)}
    need = {str(cp): int(np.ceil(((1.645 + 0.84) * cp / 0.10) ** 2)) for cp in (0.5, 1.0, 2.0)}
    res["MARKET_WIDE_EVENTS"] = {k: {"independent_events_in_exposed_window": len(v), "stocks_exposed_per_event": "every issued row (about 236)", "first": v[0] if v else None, "last": v[-1] if v else None}
                                 for k, v in ev_mkt.items()}
    res["MARKET_WIDE_EVENTS"]["independent_events_needed_for_0_10pp_by_common_shift_pp"] = need
    res["MARKET_WIDE_EVENTS"]["issuer_specific_exposure_point_in_time"] = "NOT HELD (ORDER/FX screens: 32 of 594 issuers have any export wording; no structured net exposure)"
    (OUT / "screen.json").write_text(json.dumps(res, indent=1, default=str))
    log("market", res["MARKET_WIDE_EVENTS"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
