#!/usr/bin/env python3
"""OUTCOME-BLIND coverage and recoverability audit of the 407 exposed replay origins (owner instruction 2026-11-25). Reads bar PRESENCE, identifiers,
traded value and eligibility inputs only; no return, outcome or forecast value is computed or read (saved forecast files are opened only for their row
lists). The live confirmation stream is not read. Output: <research>/coverage-audit-20261125/.

Per origin and universe (broad = top 700 / liquid = top 250 by as-of traded value, >= 120 observed days: the pitroster definition used by the
baseline reconciliation), every strict-roster identity is walked down:
  ROSTER -> IDENTITY_MATCHED (an identity symbol is a store ticker) -> IN_PRICE_STORE (the store has bars for it at the cutoff)
         -> SUFFICIENT_INPUTS (the replay's eligibility at the cutoff) -> SAVED_PREDICTION (a row of the saved generation)
and every loss is classified:
  OUTSIDE_STORE_LISTED / OUTSIDE_STORE_DELISTED      no store ticker for any symbol of the identity (true missing history in the store)
  MAPPING_ALIAS                                      an earlier symbol of the identity is a store ticker (symbol / ISIN mapping failure)
  STORE_SHORT_HISTORY                                store bars < 250 of 253 but the exchange archive has >= 250 (provider depth)
  INSUFFICIENT_LOOKBACK                              < 250 of 253 bars in the exchange archive too (a recent listing or long suspension)
  CORPORATE_ACTION_BREAK                             store window has an |r| > 0.35 jump the exchange-adjusted series does not have
  LOW_TRADED_VALUE / OTHER_INELIGIBLE                the replay's traded-value rule / anything else
  IN_UNIVERSE_NO_SAVED_ROW                           eligible but no saved row (TOP250: outside the store's own top-250 cut)
  UNEXPLAINED                                        none of the above
Recoverability (from ALREADY-HELD, authorised data only: the bhavcopy archive, the NSE masters, the delivery archive):
  RECOVERABLE_BY_MAPPING, RECOVERABLE_FROM_EXCHANGE_ARCHIVE (>= 250 of 253 exchange bars at the cutoff, traded value >= Rs 1 crore, no |r| > 0.35 on the
  exchange-adjusted series), otherwise UNRESOLVED. Any rebuilt forecast would be a HISTORICAL REPLAY on the exchange-adjusted basis; the saved
  forecasts are never touched."""
from __future__ import annotations

import datetime as dt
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
SRC = RES / "replay-v18b"
REC = RES / "baseline-recon-20261125"
OUT = RES / "coverage-audit-20261125"
LOOK, NEED, TV_MIN, BREAK, H = 253, 250, 1.0e7, 0.35, 20
UNIV = {"BROAD": {"top": 700, "saved": "ALL"}, "LIQUID": {"top": 250, "saved": "TOP250"}}


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def bhav(p):
    from app.forecast import bhavpanel as BP
    pos = {d: i for i, d in enumerate(p.dates)}
    frames = []
    for fn in sorted((RES / "nse-bhavcopy").glob("2*.zip")):
        i = pos.get(fn.stem)
        if i is None:
            continue
        try:
            df = BP.parse_zip(fn.read_bytes())
        except Exception:       # noqa: BLE001
            continue
        if len(df) >= 50:
            df = df[["symbol", "value", "isin", "close", "prevclose"]].copy()
            df["s"] = np.int32(i)
            frames.append(df)
    sc = BP.load_symbol_changes(RES / "nse-master" / "symbolchange.csv", p.dates[0])
    ren = []
    for r in sc.itertuples():
        i = pos.get(r.date) if r.date in pos else next((k for k, d in enumerate(p.dates) if d >= r.date), None)
        if i is not None:
            ren.append((str(r.old), str(r.new), i))
    rows, _ = BP.identities(pd.concat(frames, ignore_index=True), ren)
    ids = np.sort(rows["ident"].unique())
    ix = {int(v): k for k, v in enumerate(ids)}
    a = rows["ident"].map(ix).to_numpy()
    s = rows["s"].to_numpy()
    D = len(p.dates)
    V = np.full((len(ids), D), np.nan)
    V[a, s] = rows["value"].to_numpy()
    ER = np.full((len(ids), D), np.nan)                    # exchange daily simple move close/prevclose - 1 (break test of the archive series)
    with np.errstate(all="ignore"):
        ER[a, s] = np.abs(rows["close"].to_numpy() / rows["prevclose"].to_numpy() - 1.0)
    g = rows.sort_values(["ident", "s"]).groupby("ident")
    syms = g["symbol"].agg(lambda x: list(dict.fromkeys(x)))
    isins = g["isin"].agg(lambda x: list(dict.fromkeys(v for v in x if isinstance(v, str))))
    info = [{"ident": int(v), "symbols": syms.loc[int(v)], "isins": isins.loc[int(v)]} for v in ids]
    return V, ER, info, sc


def main() -> int:
    import replay_earnings as RE
    from app.forecast import pitroster as PR
    from app.forecast import panelfeat as PF
    OUT.mkdir(parents=True, exist_ok=True)
    p, f30 = RE.build_inputs()[:2]
    D = len(p.dates)
    log("panel", D, "store tickers", len(p.tickers))
    V, ER, info, sc = bhav(p)
    n = len(info)
    log("identities", n)
    present = np.isfinite(V)
    med = PR.trailing_value_median(V, 60)
    obs_cum = np.cumsum(present, axis=1)
    bars253 = pd.DataFrame(present.T.astype(float)).rolling(LOOK, min_periods=1).sum().to_numpy().T
    tv63 = pd.DataFrame(V.T).rolling(63, min_periods=50).median().to_numpy().T
    brk = pd.DataFrame((ER > BREAK).astype(float).T).rolling(LOOK, min_periods=1).max().fillna(0).to_numpy().T > 0
    first = np.where(present.any(1), present.argmax(1), -1)
    last = np.where(present.any(1), D - 1 - np.argmax(present[:, ::-1], axis=1), -1)
    store = {t[:-3] if t.endswith(".NS") else t: k for k, t in enumerate(p.tickers)}
    last_sym = [x["symbols"][-1] for x in info]
    match_last = np.array([store.get(s_, -1) for s_ in last_sym])
    match_any = np.array([next((store[s_] for s_ in reversed(x["symbols"]) if s_ in store), -1) for x in info])
    # store-side inputs at each session (the replay's eligibility components)
    sC = np.isfinite(p.close)
    s_bars = pd.DataFrame(sC.T.astype(float)).rolling(LOOK, min_periods=1).sum().to_numpy().T
    with np.errstate(all="ignore"):
        sr = np.abs(p.close[:, 1:] / p.close[:, :-1] - 1.0)           # the replay rule: |simple daily return| > 0.35 (panelfeat)
    s_brk = np.zeros(p.close.shape, bool)
    s_brk[:, 1:] = pd.DataFrame((sr > BREAK).astype(float).T).rolling(LOOK, min_periods=1).max().fillna(0).to_numpy().T > 0
    s_tv = f30["tv"]
    elig = f30["eligible"]
    feat_ok = np.isfinite(np.stack([f30["X"][c] for c in PF.FEATURES], axis=0)).all(axis=0)
    listed = set(pd.read_csv(RES / "nse-master" / "EQUITY_L.csv", encoding="latin-1")["SYMBOL"].astype(str).str.strip())
    dl = pd.read_csv(RES / "nse-master" / "delisted.csv", encoding="latin-1")
    delisted = {str(r["Symbol"]).strip(): str(r["Delisted Date"]).strip() for _, r in dl.iterrows()}
    store_used = Counter()
    for k in match_any[match_any >= 0]:
        store_used[int(k)] += 1
    ambiguous_store = {k for k, c in store_used.items() if c > 1}
    from app.forecast import bhavpanel as BP
    log("building the exchange-adjusted archive panel (bhavpanel.build_panel) and its as-of eligibility")
    bp, binfo, aud = BP.build_panel(RES / "nse-bhavcopy", RES / "history-max", symbol_changes=sc, audit=True)
    assert tuple(bp.dates) == tuple(p.dates), "archive panel calendar differs from the store calendar"
    bfe = PF.compute(bp)["eligible"]
    pos_ident = {x["ident"]: a for a, x in enumerate(info)}
    bhe = np.zeros((n, D), bool)
    kept = np.zeros(n, bool)
    for kk, idv in enumerate(aud["kept_idents"]):
        a = pos_ident[int(idv)]
        assert bp.tickers[kk].split("#")[0] == info[a]["symbols"][-1]
        bhe[a] = bfe[kk]
        kept[a] = True
    # ISIN links: identities of a store ticker (matched by any symbol) -> every ISIN they carried
    isin_store = {}
    for a in range(n):
        if match_any[a] >= 0:
            for z_ in info[a]["isins"]:
                isin_store.setdefault(z_, int(match_any[a]))
    linked = np.array([next((isin_store[z_] for z_ in info[a]["isins"] if z_ in isin_store), -1) if match_any[a] < 0 else -1 for a in range(n)])
    isin_ids = defaultdict(list)
    for a in range(n):
        for z_ in info[a]["isins"]:
            isin_ids[z_].append(a)
    continues = np.array([any(b != a and first[b] >= last[a] - 5 for z_ in info[a]["isins"] for b in isin_ids[z_]) for a in range(n)])

    def terminal(a):
        if last[a] >= D - 5:
            return "STILL_TRADING"
        if continues[a]:
            return "CONTINUES_UNDER_ANOTHER_IDENTITY_SAME_ISIN"
        if any(s_ in delisted for s_ in info[a]["symbols"]):
            return "DELISTING_RECORD"
        return "STOPPED_NO_RECORD_IN_HELD_MASTERS"

    def recover(a, i):
        if bhe[a, i]:
            return "RECOVERABLE_EXCHANGE_REPLAY" if (i + H < D and present[a, i + 1] and present[a, i + H]) else "UNRESOLVED_TERMINAL_PROCEEDS_UNKNOWN"
        if not kept[a]:
            return "UNRESOLVED_NOT_IN_ARCHIVE_PANEL"
        if bars253[a, i] < NEED:
            return "UNRESOLVED_INSUFFICIENT_LOOKBACK"
        if not (np.isfinite(tv63[a, i]) and tv63[a, i] >= TV_MIN):
            return "UNRESOLVED_BELOW_TRADED_VALUE_RULE"
        return "UNRESOLVED_BREAK_OR_FEATURE_INPUTS"

    res = {"inputs": {"panel_dates": D, "store_tickers": len(p.tickers), "identities": n, "equity_l_rows": len(listed), "delisted_rows": len(delisted),
                      "store_tickers_matching_no_identity": sorted(t for t, k in store.items() if k not in set(match_any.tolist())),
                      "store_tickers_matching_several_identities": sorted(p.tickers[k] for k in ambiguous_store), "archive_panel": binfo}, "universes": {}}
    samples = defaultdict(list)
    for u, cfg in UNIV.items():
        man = [json.loads(l)["body"] for l in (SRC / cfg["saved"] / "generation.ndjson").read_text().splitlines() if l.strip()]
        cells = []
        chain_tot = Counter()
        cat_sd, cat_iss = Counter(), defaultdict(set)
        rec_sd, rec_iss = Counter(), defaultdict(set)
        band_cat, age_cat, year_cat = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
        per_origin = []
        term_sd = Counter()
        outside_saved = Counter()
        for r in man:
            i = r["origin_index"]
            z = np.load(SRC / cfg["saved"] / "gen" / r["predictions_file"])
            saved = set(z["rows"].tolist())                                   # row lists only; no forecast value is read
            m = med[:, i]
            fin = np.isfinite(m)
            order = np.argsort(-np.where(fin, m, -np.inf), kind="mergesort")
            rank = np.full(n, np.inf)
            rank[order[: int(fin.sum())]] = np.arange(int(fin.sum()))
            mem = np.where((rank < cfg["top"]) & (obs_cum[:, i] >= 120))[0]
            ch = Counter()
            oc = Counter()
            for a in mem:
                ch["roster"] += 1
                k_last, k_any = int(match_last[a]), int(match_any[a])
                syms = info[a]["symbols"]
                inputs_ok_exch = bars253[a, i] >= NEED and np.isfinite(tv63[a, i]) and tv63[a, i] >= TV_MIN and not brk[a, i]
                if k_any < 0 and linked[a] >= 0:
                    cat = "MAPPING_UNJOINED_RENAME"                              # same ISIN as a store ticker's identity, streams never joined
                    recv = "RECOVERABLE_BY_MAPPING" if int(linked[a]) in saved else recover(a, i)
                    ch["identity_matched_via_isin"] += 1
                elif k_any < 0:
                    cat = "OUTSIDE_STORE_LISTED" if syms[-1] in listed and last[a] >= D - 5 else "OUTSIDE_STORE_NOT_LISTED_NOW"
                    recv = recover(a, i)
                elif k_last < 0:
                    ch["identity_matched"] += 1
                    cat = "STORE_TICKER_IS_A_FORMER_SYMBOL" if not sC[k_any, i] else "MAPPING_ALIAS"   # the store holds the identity under a symbol it no longer trades as
                    recv = "RECOVERABLE_BY_MAPPING" if k_any in saved else recover(a, i)
                else:
                    ch["identity_matched"] += 1
                    k = k_last
                    if sC[k, i]:
                        ch["in_price_store"] += 1
                    if elig[k, i]:
                        ch["sufficient_inputs"] += 1
                    if k in saved:
                        ch["saved_prediction"] += 1
                        cat, recv = "SAVED", "CURRENT"
                    elif elig[k, i]:
                        cat, recv = "IN_UNIVERSE_NO_SAVED_ROW", "OUT_OF_SCOPE_OF_SAVED_UNIVERSE"
                    elif s_bars[k, i] < NEED:
                        cat = "STORE_SHORT_HISTORY" if bars253[a, i] >= NEED else "INSUFFICIENT_LOOKBACK"
                        recv = recover(a, i)
                    elif s_brk[k, i] and not brk[a, i]:
                        cat, recv = "CORPORATE_ACTION_BREAK_STORE_ONLY", recover(a, i)
                    elif not (np.isfinite(s_tv[k, i]) and s_tv[k, i] >= TV_MIN):
                        cat, recv = "LOW_TRADED_VALUE", recover(a, i)
                    elif s_brk[k, i]:
                        cat, recv = "BREAK_IN_BOTH_SERIES", recover(a, i)
                    elif not feat_ok[k, i]:
                        cat, recv = "FEATURE_INPUT_MISSING", recover(a, i)
                    else:
                        cat, recv = "UNEXPLAINED", recover(a, i)
                term_sd[(cat, terminal(a))] += 1
                oc[cat] += 1
                cat_sd[cat] += 1
                cat_iss[cat].add(int(a))
                rec_sd[recv] += 1
                rec_iss[recv].add(int(a))
                rk = rank[a]
                band = "rank 1-100" if rk < 100 else ("rank 101-250" if rk < 250 else ("rank 251-500" if rk < 500 else "rank 501-700"))
                age = (i - first[a]) / 248.0
                ageb = ("left-censored (listed before the archive)" if first[a] <= 2 else ("< 1 y" if age < 1 else ("1-3 y" if age < 3 else ("3-5 y" if age < 5 else ">= 5 y"))))
                band_cat[band][cat] += 1
                age_cat[ageb][cat] += 1
                year_cat[p.dates[i][:4]][cat] += 1
                if cat not in ("SAVED",) and len(samples[(u, cat)]) < 400:
                    samples[(u, cat)].append((int(a), int(i), float(rk)))
            chain_tot.update(ch)
            # saved rows outside the strict roster: why (presence and identifiers only)
            mem_set = set(mem.tolist())
            strict_store = {int(match_last[a]) for a in mem if match_last[a] >= 0}
            for k in saved - strict_store:
                ids_k = [a for a in np.where(match_any == k)[0] if present[a, i] or (first[a] <= i <= last[a])]
                if any(a in mem_set for a in np.where(match_any == k)[0]):
                    why = "MATCHED_BY_EARLIER_SYMBOL"
                elif ids_k:
                    why = "BELOW_ROSTER_RANK_OR_SHORT_EXCHANGE_HISTORY"
                elif any(linked[a] == k and a in mem_set for a in mem):
                    why = "UNJOINED_RENAME_PREDECESSOR_IN_ROSTER"
                else:
                    why = "NO_EXCHANGE_IDENTITY_TRADING_AT_ORIGIN"
                outside_saved[why] += 1
            per_origin.append({"origin": p.dates[i], **{k: int(v) for k, v in ch.items()}, "categories": dict(oc)})
        res["universes"][u] = {"origins": len(man), "chain_stock_dates": dict(chain_tot), "chain_per_origin_mean": {k: round(v / len(man), 2) for k, v in chain_tot.items()},
                               "category_stock_dates": dict(cat_sd), "category_issuers": {k: len(v) for k, v in cat_iss.items()},
                               "recoverability_stock_dates": dict(rec_sd), "recoverability_issuers": {k: len(v) for k, v in rec_iss.items()},
                               "by_liquidity_band": {k: dict(v) for k, v in band_cat.items()}, "by_listing_age": {k: dict(v) for k, v in age_cat.items()},
                               "by_year": {k: dict(v) for k, v in sorted(year_cat.items())}, "terminal_evidence_stock_dates": {f"{a}|{b}": v for (a, b), v in term_sd.items()},
                               "saved_rows_outside_strict_roster": dict(outside_saved), "per_origin": per_origin}
        log(u, dict(cat_sd))
    # representative traces (identifiers, bars, basis, terminal evidence) for the most liquid example of each loss
    traces = []
    for (u, cat), lst in samples.items():
        if not lst:
            continue
        a, i, rk = sorted(lst, key=lambda x: x[2])[0]
        x = info[a]
        sym = x["symbols"][-1]
        traces.append({"universe": u, "category": cat, "terminal_evidence": terminal(a), "archive_panel_eligible_at_origin": bool(bhe[a, i]), "isin_linked_store_ticker": (p.tickers[int(linked[a])] if linked[a] >= 0 else None), "symbols": x["symbols"], "isins": x["isins"], "origin": p.dates[i], "roster_rank": int(rk) + 1,
                       "first_bar": p.dates[first[a]], "last_bar": p.dates[last[a]], "exchange_bars_in_253_at_origin": int(bars253[a, i]),
                       "exchange_break_in_window": bool(brk[a, i]), "store_ticker": (p.tickers[int(match_any[a])] if match_any[a] >= 0 else None),
                       "store_bars_in_253_at_origin": (int(s_bars[int(match_any[a]), i]) if match_any[a] >= 0 else None),
                       "listed_now_EQUITY_L": sym in listed, "delisted_csv": delisted.get(sym) or next((delisted[s_] for s_ in x["symbols"] if s_ in delisted), None),
                       "price_basis_if_rebuilt": "EXCHANGE_ADJUSTED (bhavcopy close / prevclose chain), a HISTORICAL REPLAY basis distinct from the store's provider basis"})
    res["traces"] = traces
    # scored-date counts of the reconciliation (399 / 397): which dates dropped and why (row counts only)
    b = json.loads((REC / "baseline.json").read_text())
    d = json.loads((REC / "dataset.json").read_text())
    expl = {}
    for u in ("ALL", "TOP250"):
        all_o = [r["origin"] for r in d["universes"][u]["per_origin"]]
        strict = {r["origin"]: r["strict_full_path"] for r in d["universes"][u]["per_origin"]}
        ordered = sorted(d["universes"][u]["per_origin"], key=lambda r: r["i"])
        cum, k, hist_n = 0, 0, {}
        for r in ordered:
            while k < len(ordered) and ordered[k]["i"] + H + 2 <= r["i"]:
                cum += ordered[k]["strict_full_path"]
                k += 1
            hist_n[r["origin"]] = cum
        no_hist = [o for o in all_o if hist_n[o] < 1000]
        few = [o for o in all_o if hist_n[o] >= 1000 and strict[o] < 40]
        expl[u] = {"origins": len(all_o), "scored_strict": b["universes"][u]["dates_per_step"]["L3_plus_full_path"], "dropped_matured_history_below_1000_rows": no_hist,
                   "dropped_fewer_than_40_strict_rows": [(o, strict[o]) for o in few], "published_scored": 407}
    res["scored_dates"] = expl
    (OUT / "coverage-audit.json").write_text(json.dumps(res, indent=1, default=str))
    log("written", OUT / "coverage-audit.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
