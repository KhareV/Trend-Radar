"""Measured inputs of ONE stock for its stock page: the quantities the research system computes from the local stores at the latest session (price,
risk, liquidity, NSE delivery, sector-relative and exchange-announcement features, the experimental risk forecast), each with its percentile among
the eligible stocks, plus recent exchange announcements and an anonymous summary of insider-trading disclosures. Built once per refresh by
tools/personal/stock_context.py into one JSON file; the service only reads it. Context for a person reading the page: nothing here changes a score,
a forecast or a journal record, and none of it is a forecast."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import math
from pathlib import Path

import numpy as np

SCHEMA = "TR_STOCK_CONTEXT_V1"
DAYS_PER_YEAR = 252

# (group, key, label, unit, transform, meaning)  unit: pct = fraction shown in percent, ann = daily sd annualised, num = plain number, inr = rupees
ITEMS = (
    ("Momentum and trend", "mom21", "Return, last 21 sessions", "pct", None, "close today / close 21 sessions ago - 1"),
    ("Momentum and trend", "mom63", "Return, last 63 sessions", "pct", None, "about three months"),
    ("Momentum and trend", "mom126", "Return, last 126 sessions", "pct", None, "about six months"),
    ("Momentum and trend", "mom12_1", "12-1 momentum", "pct", None, "return from 252 to 21 sessions ago (skips the latest month)"),
    ("Momentum and trend", "rev5", "Last 5 sessions, reversed", "pct", None, "minus the 5-session return (higher = fell more recently)"),
    ("Momentum and trend", "prox252", "Close / 52-week high", "pct", None, "100% = at the 52-week closing high"),
    ("Momentum and trend", "dist_low252", "Above the 52-week low", "pct", None, "close / 52-week closing low - 1"),
    ("Momentum and trend", "ma50_gap", "Close vs 50-session average", "pct", None, "close / 50-session moving average - 1"),
    ("Momentum and trend", "ma50_200_gap", "50- vs 200-session average", "pct", None, "50-session average / 200-session average - 1"),
    ("Momentum and trend", "max_ret21", "Largest one-day gain, 21 sessions", "pct", None, "the biggest single-day rise in the last month"),
    ("Risk", "vol21", "Volatility, 21 sessions (annualised)", "ann", None, "standard deviation of daily log returns x sqrt(252)"),
    ("Risk", "vol63", "Volatility, 63 sessions (annualised)", "ann", None, ""),
    ("Risk", "vol252", "Volatility, 252 sessions (annualised)", "ann", None, ""),
    ("Risk", "downside_vol63", "Downside volatility, 63 sessions (annualised)", "ann", None, "standard deviation of the falling days only"),
    ("Risk", "beta63", "Beta to the Nifty 50, 63 sessions", "num", None, "sensitivity of daily returns to the index"),
    ("Risk", "idio_vol63", "Stock-specific volatility, 63 sessions (annualised)", "ann", None, "the part of daily variation the index does not explain"),
    ("Risk", "skew63", "Skewness of daily returns, 63 sessions", "num", None, "positive = more large up-days than down-days"),
    ("Risk", "range21", "Average daily high-low range, 21 sessions", "pct", None, "(high - low) / close"),
    ("Risk", "risk_forecast_vol", "Forecast volatility, next 20 sessions (annualised; experimental)", "ann", None, "the ridge risk model of the research journal (preregistration-long-v9.json); not validated"),
    ("Liquidity and delivery", "traded_value", "Median daily traded value, 63 sessions", "inr", None, "raw close x volume, median over 63 sessions"),
    ("Liquidity and delivery", "volume_trend", "Volume, last month vs last year", "pct", "expm1", "mean volume over 21 sessions / mean over 252 sessions - 1"),
    ("Liquidity and delivery", "dp21", "NSE delivery share, 21 sessions", "pct", "per100", "delivered quantity / traded quantity, exchange MTO files"),
    ("Liquidity and delivery", "dp_surge", "Delivery share, last week vs quarter", "pp", None, "5-session minus 63-session mean delivery share, percentage points"),
    ("Liquidity and delivery", "dp_signed21", "Delivery on up days vs down days", "pp", None, "mean of delivery share x the sign of the day's return"),
    ("Sector", "sec_mom63", "Sector median return, 63 sessions", "pct", None, "median 63-session return of the stock's current sector"),
    ("Sector", "rel_mom63", "Return vs sector median, 63 sessions", "pct", None, ""),
    ("Sector", "rel_mom126", "Return vs sector median, 126 sessions", "pct", None, ""),
    ("Sector", "rel_mom12_1", "12-1 momentum vs sector median", "pct", None, ""),
    ("Sector", "sec_breadth", "Sector stocks up over 63 sessions", "pct", None, "share of the sector's eligible stocks with a positive 63-session return"),
    ("Exchange announcements", "ann_cnt21", "Announcements, last 21 sessions", "num", "count", "NSE corporate announcements assigned to the last 21 sessions"),
    ("Exchange announcements", "mgmt63", "Management changes, last 63 sessions", "num", None, "rule-tagged director / KMP / auditor changes"),
    ("Exchange announcements", "neg21", "Negative-keyword announcements, 21 sessions", "num", None, "rule-tagged words such as penalty, default, investigation (not a judgement)"),
    ("Exchange announcements", "pos21", "Positive-keyword announcements, 21 sessions", "num", None, "rule-tagged words such as order win, buyback (not a judgement)"),
)


def _value(key: str, raw: float, transform: str | None) -> float:
    if transform == "expm1":
        return math.expm1(raw)
    if transform == "per100":
        return raw / 100.0
    if transform == "count":
        return round(math.expm1(raw))
    return raw


def build(panel, columns: dict[str, np.ndarray], eligible: np.ndarray, sectors: list[str], origin: int) -> dict:
    """{ticker: {"sector", "eligible", "items": [{group, key, label, unit, value, percentile, meaning}]}} at session `origin`; a percentile is among the
    eligible stocks with a finite value (100 = highest value, not 'best'); a missing value stays missing."""
    out = {}
    el = eligible[:, origin]
    pct = {}
    for k, arr in columns.items():
        v = arr[:, origin].astype(float)
        ok = el & np.isfinite(v)
        p = np.full(len(v), np.nan)
        if ok.sum() >= 2:
            from scipy.stats import rankdata
            p[ok] = 100.0 * (rankdata(v[ok]) - 0.5) / ok.sum()                   # ties share their average rank (many stocks have zero announcements)
        pct[k] = p
    for a, t in enumerate(panel.tickers):
        items = []
        for group, key, label, unit, tf, meaning in ITEMS:
            if key not in columns:
                continue
            raw = float(columns[key][a, origin])
            if not math.isfinite(raw):
                val = None
            else:
                val = _value(key, raw, tf)
                if unit == "ann":
                    val = val * math.sqrt(DAYS_PER_YEAR)
            items.append({"group": group, "key": key, "label": label, "unit": unit, "value": None if val is None else round(float(val), 6),
                          "percentile": None if not math.isfinite(pct[key][a]) else round(float(pct[key][a]), 1), "meaning": meaning})
        out[t] = {"sector": sectors[a], "eligible": bool(el[a]), "items": items}
    return out


def recent_announcements(store: Path, symbol: str, limit: int = 8) -> list[dict]:
    """the latest exchange announcements of one issuer from the local store (newest first): time, category and the subject line, shortened."""
    from .announce import known_time
    p = store / f"{symbol}.json.gz"
    if not p.exists():
        return []
    recs = json.loads(gzip.decompress(p.read_bytes()))
    rows = []
    for r in recs:
        t = known_time(r)
        if t is None:
            continue
        subject = " ".join(str(r.get("attchmntText") or "").split())
        rows.append({"time_ist": t.isoformat(timespec="minutes"), "category": str(r.get("desc") or "")[:80], "subject": subject[:220] + ("…" if len(subject) > 220 else "")})
    return sorted(rows, key=lambda x: x["time_ist"], reverse=True)[:limit]


def insider_summary(store: Path, symbol: str, asof: dt.date, days: int = 180) -> dict | None:
    """an anonymous summary of insider-trading disclosures of one issuer over the last `days` days (by person category and transaction mode; no names):
    count, shares and rupee value. None when nothing is stored for the issuer."""
    p = store / f"{symbol}.json.gz"
    if not p.exists():
        return None
    d = json.loads(gzip.decompress(p.read_bytes()))
    recs = d if isinstance(d, list) else d.get("data", [])
    since = asof - dt.timedelta(days=days)
    groups: dict[tuple[str, str], dict] = {}
    for r in recs:
        try:
            day = dt.datetime.strptime(str(r.get("acqtoDt") or r.get("acqfromDt")), "%d-%b-%Y").date()
        except ValueError:
            continue
        if not since <= day <= asof:
            continue
        cat = "Promoter or promoter group" if str(r.get("personCategory")) in ("Promoters", "Promoter Group") else ("Director or key managerial person" if str(r.get("personCategory")) in ("Director", "Key Managerial Personnel", "KMP") else "Other insiders")
        g = groups.setdefault((cat, str(r.get("acqMode") or "Unknown")), {"category": cat, "mode": str(r.get("acqMode") or "Unknown"), "disclosures": 0, "shares": 0.0, "value_inr": 0.0})
        g["disclosures"] += 1
        for f, k in (("secAcq", "shares"), ("secVal", "value_inr")):
            try:
                g[k] += float(r.get(f) or 0)
            except ValueError:
                pass
    rows = sorted(groups.values(), key=lambda g: (-g["disclosures"], g["category"], g["mode"]))
    return {"days": days, "from": since.isoformat(), "to": asof.isoformat(), "disclosures_on_record": len(recs), "groups": rows}


def read(path: Path, ticker: str) -> dict | None:
    """one stock's block from the built file (with the file's provenance), or None when the file or the stock is absent."""
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    if doc.get("schema") != SCHEMA:
        return None
    row = (doc.get("stocks") or {}).get(ticker)
    if row is None:
        return None
    return {"as_of_session": doc.get("as_of_session"), "built_utc": doc.get("built_utc"), "sources": doc.get("sources"), **row}
