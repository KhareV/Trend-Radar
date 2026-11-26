"""NSE corporate-announcement features and event tagging for the long-history study (docs/forecasting/preregistration-long-v8.json). The feed is downloaded by tools/personal/nse_announcements_backfill.py into the private research
store. Tagging is deterministic (category label plus fixed word stems); no text is sent to any AI provider. Timing is conservative: the later of `an_dt` and `exchdisstime`, IST; a time after 15:30 or a date-only time stamp (00:00:00)
belongs to the NEXT session; an announcement is usable at origin t only if its assigned session is <= t. Every feature at session t is a trailing function of sessions <= t (`tests/test_announce.py` poisons later announcements and
prices and requires identical features up to t)."""
from __future__ import annotations

import bisect
import datetime as dt
import gzip
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .longhist import LongPanel

CLASSIFIER_VERSION = "v8.1-2026-11-20"           # bump whenever a group rule, lexicon or the timing rule changes (the version is recorded by every sync)
NEW_FEATURES = ("ann_cnt21", "ann_surge", "res_ret2", "neg21", "pos21", "mgmt63")
CLOSE = dt.time(15, 30, 0)
_FMT = "%d-%b-%Y %H:%M:%S"

RESULTS = {"outcome of board meeting", "financial result updates", "publish audited results", "financial results", "integrated filing- financials"}
MGMT = {"change in director(s)", "change in management", "cessation", "resignation", "resignation of director/kmp/smp", "change in auditors", "appointment"}
ACQ = {"acquisition", "agreements", "amalgamation/merger", "scheme of arrangement", "awarding of orders/contracts", "bagging/receiving of orders/contracts"}
PAYOUT = {"dividend", "buyback", "bonus", "split"}
NEG = re.compile(r"downgrad|default|fraud|arrest|penalt|show cause|search and seizure|raid|insolvenc|nclt|winding up|suspension|delist|qualified opinion|adverse|demand notice|attachment|investigation|litigation|moratorium")
POS = re.compile(r"upgrad|bagging|awarded|new order|order win|approval received|buyback|record profit")
GROUPS = ("RESULTS", "CREDIT_RATING", "MGMT_CHANGE", "ACQ_AGREEMENT", "PAYOUT", "NEG_LEXICON", "POS_LEXICON")


def tag(desc: str | None, text: str | None) -> frozenset[str]:
    d = (desc or "").strip().lower()
    blob = f"{d} {(text or '').lower()}"
    out = set()
    if d in RESULTS:
        out.add("RESULTS")
    if "credit rating" in d:
        out.add("CREDIT_RATING")
    if d in MGMT:
        out.add("MGMT_CHANGE")
    if d in ACQ:
        out.add("ACQ_AGREEMENT")
    if d in PAYOUT:
        out.add("PAYOUT")
    if NEG.search(blob):
        out.add("NEG_LEXICON")
    if POS.search(blob):
        out.add("POS_LEXICON")
    return frozenset(out)


def _parse(s: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.strptime((s or "").strip(), _FMT)
    except ValueError:
        return None


def known_time_quality(rec: dict) -> tuple[dt.datetime | None, str]:
    """(time, quality): BOTH = announcement and dissemination stamps present (later one used); AN_ONLY = only the announcement stamp exists (all of 2007-2019 and part of 2020: no independent dissemination time);
    NONE = unparseable. A stamp of 00:00:00 or exactly 15:30:00 is also treated as a possible placeholder by `assign_session`."""
    a, b = _parse(rec.get("an_dt")), _parse(rec.get("exchdisstime"))
    if a is None and b is None:
        return None, "NONE"
    if a is not None and b is not None:
        return max(a, b), "BOTH"
    return (a or b), "AN_ONLY"


def known_time(rec: dict) -> dt.datetime | None:
    """the later of the announcement time and the dissemination time (when parseable)."""
    a, b = _parse(rec.get("an_dt")), _parse(rec.get("exchdisstime"))
    cand = [x for x in (a, b) if x is not None]
    return max(cand) if cand else None


def assign_session(t: dt.datetime, dates: tuple[str, ...]) -> int | None:
    """index of the first session whose close is at or after the moment the announcement was public; a date-only (00:00:00) time stamp is treated as after the close of that day."""
    day = t.date().isoformat()
    i = bisect.bisect_left(dates, day)
    if i >= len(dates):
        return None
    if dates[i] == day:
        if t.time() == dt.time(0, 0, 0) or t.time() >= CLOSE:           # a placeholder (00:00:00) and the boundary 15:30:00 (also used as a placeholder in legacy records) belong to the NEXT session
            i += 1
        if i >= len(dates):
            return None
    return i


def load_events(store: Path, tickers: tuple[str, ...], dates: tuple[str, ...], single_stamp_delay: int = 0) -> list[tuple[int, int, frozenset[str]]]:
    """(security index, assigned session, groups) for every parseable announcement of a panel security, sorted by (security, session)."""
    out: list[tuple[int, int, frozenset[str]]] = []
    for k, t in enumerate(tickers):
        fn = store / f"{t[:-3] if t.endswith('.NS') else t}.json.gz"
        if not fn.exists():
            continue
        try:
            rows = json.loads(gzip.decompress(fn.read_bytes()))
        except (OSError, EOFError, ValueError):
            continue
        for r in rows if isinstance(rows, list) else []:
            ts, q = known_time_quality(r)
            if ts is None:
                continue
            s = assign_session(ts, dates)
            if s is not None and q != "BOTH":
                s += single_stamp_delay                                  # sensitivity: records with no independent dissemination time may have been public later than their stamp
            if s is not None and s < len(dates):
                out.append((k, s, tag(r.get("desc"), r.get("attchmntText"))))
    out.sort(key=lambda e: (e[0], e[1]))
    return out


def load_events_from_store(store, tickers: tuple[str, ...], dates: tuple[str, ...], retrieved_until: str | None = None, single_stamp_delay: int = 0) -> list[tuple[int, int, frozenset[str]]]:
    """the same events as `load_events`, read from the append-only store (latest version of each record). `retrieved_until` (ISO UTC) drops every record the application first retrieved AFTER that moment: a prospective
    feature must not use a record that was not in hand yet, whatever its own time stamp says."""
    idx = {(t[:-3] if t.endswith(".NS") else t): k for k, t in enumerate(tickers)}
    out: list[tuple[int, int, frozenset[str]]] = []
    for r, retrieved in store.iter_current():
        k = idx.get(r.get("symbol"))
        if k is None or (retrieved_until is not None and retrieved > retrieved_until):
            continue
        ts, q = known_time_quality(r)
        if ts is None:
            continue
        s = assign_session(ts, dates)
        if s is not None and q != "BOTH":
            s += single_stamp_delay
        if s is not None and s < len(dates):
            out.append((k, s, tag(r.get("desc"), r.get("attchmntText"))))
    out.sort(key=lambda e: (e[0], e[1]))
    return out


def load_events_known_at(store, tickers: tuple[str, ...], dates: tuple[str, ...], known_until: str, single_stamp_delay: int = 0) -> dict:
    """POINT-IN-TIME version of load_events_from_store (audit 2026-11-24 I05, for FUTURE studies; the frozen studies keep the legacy reader):
    the latest version of each record among those retrieved by `known_until`, so a valid original is kept when a correction arrives later.
    Returns {"events", "observed_through_utc", "unobserved_from_session"}: sessions at or after `unobserved_from_session` have NO observed vintage and
    must be treated as unknown, not as zero events; None for observed_through_utc means there is no vintage at all (every session unknown)."""
    from . import announce_store as AS
    idx = {(t[:-3] if t.endswith(".NS") else t): k for k, t in enumerate(tickers)}
    out: list[tuple[int, int, frozenset[str]]] = []
    for r, _, _ in AS.iter_known(store, known_until):
        k = idx.get(r.get("symbol"))
        if k is None:
            continue
        ts, q = known_time_quality(r)
        if ts is None:
            continue
        s = assign_session(ts, dates)
        if s is not None and q != "BOTH":
            s += single_stamp_delay
        if s is not None and s < len(dates):
            out.append((k, s, tag(r.get("desc"), r.get("attchmntText"))))
    out.sort(key=lambda e: (e[0], e[1]))
    seen = AS.observed_through(store, known_until)
    unobserved = 0 if seen is None else next((i for i, d in enumerate(dates) if d > seen[:10]), len(dates))
    return {"events": out, "observed_through_utc": seen, "unobserved_from_session": unobserved}


def compute(p: LongPanel, events: list[tuple[int, int, frozenset[str]]]) -> dict[str, np.ndarray]:
    N, D = p.close.shape
    cnt = {g: np.zeros((N, D)) for g in ("ALL", "NEG_LEXICON", "POS_LEXICON", "MGMT_CHANGE")}
    res = np.full((N, D), np.nan)
    C, B = p.close, p.bench
    for k, e, groups in events:
        cnt["ALL"][k, e] += 1
        for g in ("NEG_LEXICON", "POS_LEXICON", "MGMT_CHANGE"):
            if g in groups:
                cnt[g][k, e] += 1
    for k, e, groups in events:                      # sorted by session within a security: a later event overwrites the earlier one from its own session on
        if "RESULTS" not in groups or e < 1:
            continue
        for t in range(e, min(e + 21, D)):
            u = min(e + 1, t)                         # the reaction window never reaches beyond t
            with np.errstate(all="ignore"):
                res[k, t] = (C[k, u] / C[k, e - 1] - 1.0) - (B[u] / B[e - 1] - 1.0)
    with np.errstate(all="ignore"):
        a = pd.DataFrame(cnt["ALL"].T)
        c21 = np.log1p(a.rolling(21, min_periods=1).sum())
        c252 = a.rolling(252, min_periods=252).sum()
        out = {
            "ann_cnt21": c21,
            "ann_surge": c21 - np.log1p(c252 / 12.0),
            "neg21": pd.DataFrame(cnt["NEG_LEXICON"].T).rolling(21, min_periods=1).sum(),
            "pos21": pd.DataFrame(cnt["POS_LEXICON"].T).rolling(21, min_periods=1).sum(),
            "mgmt63": pd.DataFrame(cnt["MGMT_CHANGE"].T).rolling(63, min_periods=1).sum(),
        }
    arr = {k: v.to_numpy().T for k, v in out.items()}
    arr["res_ret2"] = res
    return {k: arr[k] for k in NEW_FEATURES}
