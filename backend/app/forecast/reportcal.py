"""Issuer REPORTING CALENDAR known at a forecast cutoff (study D2-at-cutoff, 22 Nov 2026; research only, nothing here is journaled or shown).
One question: could a results date reconstructed from filings that had ALREADY ARRIVED at the cutoff have told which stocks report inside the next 20 sessions? Two sides are kept apart:
  * PREDICTOR side (`known_flag`): uses only first disclosures with a timestamp at or before the cutoff. The actual future filing date is never an input. A filing that is missing from the store never means "no event";
    it leaves the stock in the NO_PRIOR class.
  * LABEL side (`label_class`): uses the actual first disclosure after the cutoff, ONLY to score whether a window contained a release. Identical to the diagnostic that reproduced 457 / 431 qualifying origins (timing classes
    INSIDE / PRE_ENTRY / AMBIGUOUS / NONE / UNKNOWN); the UNKNOWN rule looks to both sides of the origin and is therefore never used on the predictor side.
All timestamps are exchange (IST) wall-clock, naive; the cutoff is 15:30 IST on the origin session; entry is the 09:15 IST open of the next session; the window ends at 15:30 on session t+20."""
from __future__ import annotations

import bisect
import datetime as dt
import glob
import gzip
import json
import os
import re
from collections import defaultdict

OPEN, CLOSE = dt.time(9, 15), dt.time(15, 30)
MAX_LAG_DAYS = 200
QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))
_MON = {m: i + 1 for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"))}
CLASS_RANK = {"INSIDE": 3, "PRE_ENTRY": 2, "AMBIGUOUS": 1, "NONE": 0}


def parse_stamp(s):
    """'17-Feb-2025 22:32:13' | '17-Feb-2025 22:32' | '17-Feb-2025' -> (datetime, has_time) or (None, False). A date-only stamp is 00:00 and has no time."""
    s = (s or "").strip()
    for fmt, timed in (("%d-%b-%Y %H:%M:%S", True), ("%d-%b-%Y %H:%M", True), ("%d-%b-%Y", False)):
        try:
            d = dt.datetime.strptime(s, fmt)
            return d, timed and d.time() != dt.time(0)
        except ValueError:
            pass
    return None, False


def _period_end(s):
    m = re.match(r"^(\d{1,2})-([A-Za-z]{3})-(\d{4})$", (s or "").strip())
    if not m or m.group(2).upper() not in _MON:
        return None
    try:
        return dt.date(int(m.group(3)), _MON[m.group(2).upper()], int(m.group(1)))
    except ValueError:
        return None


def first_disclosures(old_rows, integrated_rows):
    """{period_end date: (tau, timed, source)}: the EARLIEST first-disclosure stamp per period end, from the older results listing (exchange dissemination time when present, else broadcast) and from the integrated-filing list
    (broadcast time of an ORIGINAL; revisions are not first disclosures). Disclosures more than 200 days after the period end are not used."""
    first = {}

    def take(pe, tau, timed, src):
        if pe is None or tau is None or not (0 <= (tau - dt.datetime.combine(pe, dt.time(0))).days <= MAX_LAG_DAYS):
            return
        if pe not in first or tau < first[pe][0]:
            first[pe] = (tau, timed, src)
    for r in old_rows or ():
        pe = _period_end(r.get("toDate")) if r.get("toDate") else None
        ed = (r.get("exchdisstime") or "").strip()
        tau, timed = parse_stamp(ed) if ed not in ("", "-") else (None, False)
        if tau is None:
            tau, timed = parse_stamp(r.get("broadCastDate"))
        take(pe, tau, timed, "results-listing")
    for r in integrated_rows or ():
        if str(r.get("type_Sub") or "").strip().lower() == "revision":
            continue
        tau, timed = parse_stamp(r.get("broadcast_Date"))
        take(_period_end(r.get("qe_Date")), tau, timed, "integrated-filing")
    return first


def load_events(results_dir, integrated_dir=None):
    """{symbol: {period_end: (tau, timed, source)}} from the two private local stores (no network)."""
    out = {}
    for fn in glob.glob(os.path.join(results_dir, "*.json.gz")):
        sym = os.path.basename(fn)[:-8]
        out.setdefault(sym, ([], []))[0].extend(json.load(gzip.open(fn)))
    if integrated_dir:
        for fn in glob.glob(os.path.join(integrated_dir, "*.json.gz")):
            sym = os.path.basename(fn)[:-8]
            d = json.load(gzip.open(fn))
            rows = d.get("data", []) if isinstance(d, dict) else d
            out.setdefault(sym, ([], []))[1].extend(rows)
    return {s: first_disclosures(a, b) for s, (a, b) in out.items()}


def shift_year(d: dt.date, years: int) -> dt.date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:                                           # 29 Feb
        return d.replace(year=d.year + years, day=28)


def quarter_ends_near(cutoff: dt.date, window_end: dt.date):
    """calendar quarter ends that could still produce a first disclosure in the window: ended at most 150 days before the cutoff, or end before the window does."""
    out = []
    for y in range(cutoff.year - 1, window_end.year + 1):
        for m, d in QUARTER_ENDS:
            e = dt.date(y, m, d)
            if cutoff - dt.timedelta(days=150) <= e < window_end:
                out.append(e)
    return out


def arrived(events: dict, period_end: dt.date, cutoff_dt: dt.datetime):
    """the first-disclosure record of `period_end` if it had ARRIVED (stamp at or before the cutoff), else None."""
    v = events.get(period_end)
    return v if v is not None and v[0] <= cutoff_dt else None


def market_lags(all_events: dict, cutoff_dt: dt.datetime) -> dict:
    """{period_end: median lag in days} of the first disclosures that had arrived by the cutoff, across issuers (the cheap issuer-agnostic reporting-season comparator)."""
    by = defaultdict(list)
    for ev in all_events.values():
        for pe, (tau, _t, _s) in ev.items():
            if tau <= cutoff_dt:
                by[pe].append((tau.date() - pe).days)
    out = {}
    for pe, v in by.items():
        if len(v) >= 30:
            v = sorted(v)
            out[pe] = v[len(v) // 2]
    return out


def known_flag(events: dict, mlag: dict, cutoff_date: dt.date, entry_date: dt.date, exit_date: dt.date, delta: int = 0):
    """AT-CUTOFF flag for one stock: returns (class, source) where class in F1 / F0 / NP and the market comparator M1 / M0.
    For each calendar quarter end E that could report in (entry_date, exit_date]:
      RESOLVED  the first disclosure of E had arrived by the cutoff            -> cannot fire again
      predicted date = E + (lag of the same quarter one year earlier, from a disclosure that had arrived by the cutoff)
      F1 if any non-resolved E has its predicted date inside [entry_date - delta, exit_date + delta]; F0 if a prior exists for every non-resolved E and none falls in; NP if some non-resolved E has no prior and no E fires.
    Market comparator: the same with the median lag of ALL issuers for E - 1 year, for every non-resolved E.
    Nothing after the cutoff is read; `events` entries stamped after the cutoff are ignored."""
    cutoff_dt = dt.datetime.combine(cutoff_date, CLOSE)
    f_hit = m_hit = False
    f_missing = False
    for e in quarter_ends_near(cutoff_date, exit_date):
        if arrived(events, e, cutoff_dt) is not None:
            continue
        prev = arrived(events, shift_year(e, -1), cutoff_dt)
        if prev is None:
            f_missing = True
        else:
            pred = e + dt.timedelta(days=(prev[0].date() - shift_year(e, -1)).days)
            if entry_date - dt.timedelta(days=delta) <= pred <= exit_date + dt.timedelta(days=delta):
                f_hit = True
        ml = mlag.get(shift_year(e, -1))
        if ml is not None:
            pm = e + dt.timedelta(days=ml)
            if entry_date - dt.timedelta(days=delta) <= pm <= exit_date + dt.timedelta(days=delta):
                m_hit = True
    f = "F1" if f_hit else ("NP" if f_missing else "F0")
    return f, ("M1" if m_hit else "M0")


def neighbour_quarter_end(e: dt.date, step: int) -> dt.date:
    """the calendar quarter end `step` (+1 / -1) quarters from the calendar quarter end `e`."""
    k = e.year * 4 + (e.month // 3 - 1) + step
    m, d = QUARTER_ENDS[k % 4]
    return dt.date(k // 4, m, d)


def sorted_events(evs: dict):
    """the (stamp, has_time) list the label side scans, sorted once per issuer."""
    return sorted(v[0:2] for v in evs.values())


def label_pair(evs: dict, dates, t: int, flat=None):
    """LABEL side only (uses disclosures after the cutoff and on both sides of the origin). Returns (original, with_holes):
    the ORIGINAL classes INSIDE / PRE_ENTRY / AMBIGUOUS / NONE / UNKNOWN are identical to the diagnostic that is being reproduced; `with_holes` returns HOLE instead of NONE when a calendar quarter whose first disclosure could fall in the
    window is MISSING from the store although the quarters on both sides of it are present: the absence of a record is then a coverage hole of the store and does not establish that no release happened (the older listing lacks 2022-06-30
    for about 70 issuers)."""
    if not evs:
        return "UNKNOWN", "UNKNOWN"
    flat = sorted_events(evs) if flat is None else flat
    d_t, d1, d20 = (dt.date.fromisoformat(dates[k]) for k in (t, t + 1, t + 20))
    sess = lambda x: bisect.bisect_left(dates, x.date().isoformat())
    before = any(t - 200 <= sess(x) <= t for x, _ in flat)
    after = any(t + 20 <= sess(x) <= t + 220 for x, _ in flat)
    if not (before and after):
        return "UNKNOWN", "UNKNOWN"
    lo, hi = dt.datetime.combine(d_t, CLOSE), dt.datetime.combine(d20, CLOSE)
    best = "NONE"
    for x, timed in flat:
        if timed:
            if not (lo < x <= hi):
                continue
            c = "PRE_ENTRY" if x <= dt.datetime.combine(d1, OPEN) else "INSIDE"
        else:
            dd = x.date()
            if dd <= d_t or dd > d20:
                continue
            c = "AMBIGUOUS" if dd in (d1, d20) else ("PRE_ENTRY" if dd < d1 else "INSIDE")
        if CLASS_RANK[c] > CLASS_RANK[best]:
            best = c
    if best == "NONE":
        for e in quarter_ends_near(d_t, d20):
            if e not in evs and neighbour_quarter_end(e, -1) in evs and neighbour_quarter_end(e, 1) in evs:
                return best, "HOLE"
    return best, best


def label_class(evs: dict, dates, t: int, holes: bool = False) -> str:
    a, b = label_pair(evs, dates, t)
    return b if holes else a


def predictions(events: dict, cutoff_date: dt.date, exit_date: dt.date):
    """[(quarter end, predicted first-disclosure date, source of the prior)] for every non-resolved target quarter that has a prior (diagnostics of boundary error; known_flag is the decision)."""
    cutoff_dt = dt.datetime.combine(cutoff_date, CLOSE)
    out = []
    for e in quarter_ends_near(cutoff_date, exit_date):
        if arrived(events, e, cutoff_dt) is not None:
            continue
        prev = arrived(events, shift_year(e, -1), cutoff_dt)
        if prev is not None:
            out.append((e, e + dt.timedelta(days=(prev[0].date() - shift_year(e, -1)).days), prev[2]))
    return out
