#!/usr/bin/env python3
"""Hand-reconciled representative cases for the corporate-action reconciliation of 2026-11-25 (HISTORICAL REPLAY; reads the held daily files, the
evidence table and the frozen benchmark labels; writes <research>/ca-reconcile-20261125/cases.json). For each case: the entry holding (one share at the
raw open of t+1), every event in the window with its source and evidence quality, the resulting shares or entitlement, the exit value under the declared
target, and which evidence existed at issuance (an exchange notice announced before the origin's 15:30 IST close) vs later."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import liquid250_benchmark_20261125 as L            # noqa: E402
import ca_reconcile_20261125 as CR                   # noqa: E402

CASES = [("SPLIT", "TATASTEEL", "2022-07-04"), ("BONUS", "BPCL", None), ("RIGHTS", "M&MFIN", None), ("MERGER_UNKNOWN_PROCEEDS", "HDFC", "2023-06-19"),
         ("DIVIDEND_WINDOW", None, None), ("DEMERGER_ENTITLEMENT_UNRESOLVED", "VEDL", "2026-04-06"), ("PROVIDER_WRONG_DATE", "TATACOMM", "2019-08-26"),
         ("GENUINE_CRASH", "YESBANK", "2020-02-17")]


def main() -> int:
    c = L.ctx()
    bp, p, info, row_of, st_of = c["bp"], c["p"], c["info"], c["row_of"], c["st_of"]
    dates = list(bp.dates)
    ix = {d: i for i, d in enumerate(dates)}
    raw = np.load(CR.OUT / "raw-panel.npz")
    O, C = raw["O"], raw["C"]
    lab = pd.read_csv(CR.OUT / "labels.csv.gz")
    ev = {(x["origin"], x["symbol"]): x for x in json.loads((CR.OUT / "evidence.json").read_text())["events"]}
    issued, avail = L.load_issued(), L.load_avail()
    exp = set(L.exposed())
    dv = pd.read_csv(CR.OUT / "dividends.csv.gz")
    out = []
    for kind, sym, origin in CASES:
        if sym is None:                                      # the largest dividend relative to the entry price among exposed rows
            best = None
            iss_rows = {o: {int(row_of[a]) for a in issued[o]} for o in exp}
            for r in dv.itertuples():
                for o in exp:
                    i = ix[o]
                    if int(r.k) in iss_rows[o] and i + 1 < r.s <= i + L.H and np.isfinite(O[r.k, i + 1]):
                        y = r.amount / O[r.k, i + 1]
                        if best is None or y > best[0]:
                            best = (y, int(r.k), o)
            _, kk, origin = best
            sym = bp.tickers[kk].split("#")[0]
        if origin is None:                                   # the first exposed origin whose window holds a matching record
            cands = sorted(o for (o, s_), x in ev.items() if s_ == sym and o in exp and any(kind.split("_")[0] in (rr["kind"] or "") for rr in x["records"]))
            origin = cands[0] if cands else None
        if origin is None:
            out.append({"case": kind, "symbol": sym, "result": "NO_EXPOSED_WINDOW_WITH_A_MATCHING_RECORD"})
            continue
        def is_iss(o):
            return o in issued and any(info[int(a)]["symbols"][-1] == sym for a in issued[o])
        if not is_iss(origin) and kind not in ("DIVIDEND_WINDOW", "PROVIDER_WRONG_DATE"):                               # the nearest exposed origin where the name was issued and the window holds evidence
            alt = sorted((o for (o, s_) in ev if s_ == sym and o in exp and is_iss(o) and ev[(o, s_)]["class"] != "NO_EVENT" and "SESSION_GAP_RESTORED" not in ev[(o, s_)]["status"] or (o, s_) == (None, None)),
                         key=lambda o: abs(ix[o] - ix[origin]))
            if not alt:
                out.append({"case": kind, "symbol": sym, "result": f"NOT_ISSUED_AT_{origin}_AND_NO_EXPOSED_WINDOW_WITH_EVIDENCE"})
                continue
            origin = alt[0]
        i = ix[origin]
        a = next(int(a) for a in issued[origin] if info[int(a)]["symbols"][-1] == sym)
        k = int(row_of[a])
        n_ = list(issued[origin]).index(a)
        y0, st0 = avail[origin]
        e = ev.get((origin, sym), {"events": [], "records": [], "status": ["NO_EVENT"], "class": "NO_EVENT", "share_log_adj": 0.0, "gap_log": 0.0})
        lrow = lab[(lab.origin == origin) & (lab.a == a)]
        o1, cx = O[k, i + 1], C[k, i + L.H]
        shares = float(np.exp(e.get("share_log_adj", 0.0)))
        cutoff = dt.datetime.fromisoformat(origin + "T15:30:00")
        recs = [{**r, "known_at_issuance": (r["announced"] is not None and dt.datetime.fromisoformat(r["announced"]) <= cutoff)} for r in e["records"]]
        divs = sum(r["amount"] or 0 for r in e["records"] if r["kind"] == "DIVIDEND" and r["source"] == "PROVIDER_RECORD")
        out.append({"case": kind, "symbol": sym, "origin": origin, "entry_session": dates[i + 1], "exit_session": dates[i + L.H],
                    "entry_holding": "1 share", "raw_entry_open": float(o1) if np.isfinite(o1) else None, "raw_exit_close": float(cx) if np.isfinite(cx) else None,
                    "events": e["events"], "records": recs, "status": e["status"], "class": e["class"],
                    "shares_at_exit": shares, "session_gap_factor": float(np.exp(e.get("gap_log", 0.0))),
                    "frozen_label_pct": float(L.pp(y0[n_])) if np.isfinite(y0[n_]) else None, "frozen_status": str(st0[n_]),
                    "reconciled_price_return_pct": float(L.pp(lrow.reconciled.iloc[0])) if len(lrow) else None,
                    "raw_chain_pct": float(L.pp(lrow.chain_raw.iloc[0])) if len(lrow) else None,
                    "dividends_per_share_in_window": divs, "shareholder_return_div_pct": (float(L.pp(lrow.reconciled.iloc[0])) + 100.0 * divs / o1) if len(lrow) and divs else None,
                    "store_raw_ret_pct": float((p.close[st_of[a], i + L.H] / p.open[st_of[a], i + 1] - 1) * 100) if st_of[a] >= 0 else None})
    (CR.OUT / "cases.json").write_text(json.dumps(out, indent=1, default=str))
    for x in out:
        print(json.dumps({k: x.get(k) for k in ("case", "symbol", "origin", "raw_entry_open", "raw_exit_close", "shares_at_exit", "session_gap_factor", "status", "frozen_label_pct", "frozen_status", "reconciled_price_return_pct", "raw_chain_pct", "dividends_per_share_in_window", "shareholder_return_div_pct", "store_raw_ret_pct")}, default=str))
        for r in x.get("records", []):
            print("    record", r["source"], r["kind"], r["ex_date"], r.get("multiplier"), r.get("amount"), "announced", r["announced"], "known_at_issuance", r["known_at_issuance"])
        for q in x.get("events", []):
            print("    event", q)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
