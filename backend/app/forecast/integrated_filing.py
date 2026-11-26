"""NSE INTEGRATED FILING results (the successor of the quarterly results listing from the March 2025 quarter): the exchange's own list `api/integrated-filing-results` gives, per filing, the broadcast
timestamp (IST), the quarter end, the basis (Consolidated / Standalone), the version type (Original / revision), a filing id and the direct links to the XBRL instance and the iXBRL page. This module only ADAPTS
a list row to the listing-row shape the as-filed parser (earnings.py) already reads; nothing is interpreted here. Figures come from the XBRL instance (same element names and period contexts as the older results
XBRL: OneD = the quarter, FourD = the year to date, units INR); a missing or unparsable field leaves the filing unusable, never guessed; a REVISION row has no broadcast stamp and is published at its `revised_Date` (a later version: it takes effect only from its own session). Ids are prefixed `I` so they never collide with the older listing's ids."""
from __future__ import annotations

import datetime as dt
import re

PREFIX = "I"
_MON = {m: i + 1 for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"))}


def _qe(s: str | None) -> dt.date | None:
    m = re.match(r"^(\d{1,2})-([A-Za-z]{3})-(\d{4})$", (s or "").strip())
    if not m or m.group(2).upper() not in _MON:
        return None
    try:
        return dt.date(int(m.group(3)), _MON[m.group(2).upper()], int(m.group(1)))
    except ValueError:
        return None


def quarter_start(end: dt.date) -> dt.date:
    """first day of the three-month period ending on `end` (a calendar month-end)."""
    y, m = end.year, end.month - 2
    if m < 1:
        y, m = y - 1, m + 12
    return dt.date(y, m, 1)


def to_listing_row(r: dict) -> dict | None:
    """a list row -> the older listing-row shape; None when an essential field is missing (quarter end, basis, XBRL link, filing id, broadcast time)."""
    end = _qe(r.get("qe_Date"))
    revision = str(r.get("type_Sub") or "").strip().lower() == "revision"
    published = r.get("revised_Date") if revision else r.get("broadcast_Date")          # a revision carries no broadcast stamp: its publication time is its revision time
    cons = {"Consolidated": "Consolidated", "Standalone": "Non-Consolidated"}.get(str(r.get("consolidated") or "").strip())
    if end is None or cons is None or not r.get("xbrl") or not r.get("seq_Id") or not published or not r.get("symbol"):
        return None
    return {"seqNumber": f"{PREFIX}{r['seq_Id']}", "symbol": r["symbol"], "fromDate": quarter_start(end).strftime("%d-%b-%Y"), "toDate": end.strftime("%d-%b-%Y"), "consolidated": cons, "format": "New",
            "broadCastDate": published, "exchdisstime": r.get("creation_Date") if not revision else published, "filingDate": r.get("creation_Date") if not revision else published, "xbrl": r["xbrl"], "resultDetailedDataLink": r.get("ixbrl"),
            "audited": r.get("audited"), "version": r.get("type_Sub"), "revised": r.get("revised_Date"), "revision_remark": r.get("revision_Remark"), "source": "integrated-filing"}


def xbrl_name_time(url: str) -> dt.datetime | None:
    """the filing time embedded in the XBRL file name (`..._ddmmyyyyHHMMSS_WEB.xml`, a 12-hour clock without am/pm) and in the iXBRL name (24-hour): returned as given, for CROSS-CHECKING the broadcast stamp only."""
    m = re.search(r"_(\d{2})(\d{2})(\d{4})(\d{2})(\d{2})(\d{2})_", url or "")
    if not m:
        return None
    try:
        return dt.datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), int(m.group(4)), int(m.group(5)), int(m.group(6)))
    except ValueError:
        return None
