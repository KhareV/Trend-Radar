#!/usr/bin/env python3
"""Builds private-data/research/stock-context.json: for every stock of the research store, the measured inputs at the latest session (the research
system's own feature code: panelfeat, panelfeat_sector, delivery, announce, riskshadow), recent exchange announcements and an anonymous insider-trading
summary. Read by the stock page through app.forecast.stockcontext. Local files only; it writes nothing else and touches no journal, score or schedule.
Run by the refresh's journal step after scoring, or by hand: backend/.venv312/bin/python tools/personal/stock_context.py"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402
from app.data.universe import load_universe                     # noqa: E402
from app.forecast import announce as AN                         # noqa: E402
from app.forecast import delivery as DV                         # noqa: E402
from app.forecast import longrun as LR                          # noqa: E402
from app.forecast import panelfeat as PF                        # noqa: E402
from app.forecast import panelfeat_sector as PS                 # noqa: E402
from app.forecast import riskshadow as RS                       # noqa: E402
from app.forecast import stockcontext as SC                     # noqa: E402
from app.forecast.longhist import load_store                    # noqa: E402

BASE = trhome.research()                # fail-closed single root (trhome.py)
OUT = BASE / "stock-context.json"


def main() -> int:
    t0 = time.time()
    store = BASE / "history-max"
    p = load_store(store)
    origin = len(p.dates) - 1
    f = PF.compute(p)
    sec = {u.ticker: u.sector for u in load_universe()}
    sectors = [sec.get(t, "Unknown") for t in p.tickers]
    traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
    cols = dict(f["X"])
    cols.update(PS.compute(p, f, sectors))
    cols.update(DV.compute(p, traded, deliv))
    cols.update(AN.compute(p, AN.load_events(BASE / "nse-announcements", p.tickers, p.dates)))
    cols["traded_value"] = np.exp(cols["log_traded_value"])
    risk_origins = [i for i in LR.Study(p, f, "shadow", len(p.dates)).origins if p.dates[i] >= "2012-01-01"]
    fc = RS.forecast(RS.Built(p), f["eligible"], origin, risk_origins)["RIDGE_RISK"]
    rv = np.full(p.close.shape, np.nan)
    rv[:, origin] = np.sqrt(np.where(fc > 0, fc, np.nan))                  # daily volatility; the module annualises it
    cols["risk_forecast_vol"] = rv
    stocks = SC.build(p, cols, f["eligible"], sectors, origin)
    asof = dt.date.fromisoformat(p.dates[origin])
    for t, row in stocks.items():
        sym = t[:-3] if t.endswith(".NS") else t
        row["announcements"] = SC.recent_announcements(BASE / "nse-announcements", sym)
        row["insider_trading"] = SC.insider_summary(BASE / "news" / "nse-pit", sym, asof)
    doc = {"schema": SC.SCHEMA, "as_of_session": p.dates[origin], "built_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "sources": {"prices": "local research store history-max (provider-adjusted, exchange-verified price-basis corrections applied)", "delivery": "NSE MTO delivery files",
                       "announcements": "NSE corporate announcements (local store)", "insider_trading": "NSE insider-trading disclosures (local store, last 180 days, no names)",
                       "sectors": "current static sector of the configured universe (not point-in-time)", "risk_forecast": "RIDGE_RISK, preregistration-long-v9.json (experimental, not validated)"},
           "eligible_count": int(f["eligible"][:, origin].sum()), "stocks": stocks}
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, allow_nan=False))
    os.replace(tmp, OUT)
    print(json.dumps({"as_of_session": doc["as_of_session"], "stocks": len(stocks), "eligible": doc["eligible_count"], "seconds": round(time.time() - t0, 1), "path": str(OUT)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
