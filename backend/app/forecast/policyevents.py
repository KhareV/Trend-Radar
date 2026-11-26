"""Official policy events WITH CONTENT (news amendment of 20 Nov 2026): the US Federal Reserve's published table of federal-funds target-rate changes (https://www.federalreserve.gov/monetarypolicy/openmarket.htm). Where
newsfeat.py knows only WHEN a scheduled FOMC statement arrives, this module extracts WHAT it announced: the signed change in basis points and the new target range, with units, from the official table.
Extraction is deterministic (no model reads the page); a row whose figures are not exact numbers stays missing (the older pre-2008 rows give ranges such as '75-100' or '...': never guessed).
Dates: the table lists the EFFECTIVE date of a change. A scheduled meeting's statement is released at about 14:00 US Eastern on the previous calendar day, so the announcement date is the effective date minus one day,
CONFIRMED against the stored scheduled-meeting calendar; an event with no matching scheduled meeting (emergency action) keeps `announcement_quality` UNVERIFIED and is reported, not trusted as precisely timed.
The change is an ANNOUNCED change, never a 'surprise': no pre-release expectation (futures) is used."""
from __future__ import annotations

import datetime as dt
import hashlib
import re

SOURCE_URL = "https://www.federalreserve.gov/monetarypolicy/openmarket.htm"
_MONTHS = {m: i + 1 for i, m in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"))}
_YEAR_BLOCK = re.compile(r"<h4>\s*(\d{4})\s*</h4>(.*?)</table>", re.S)
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S)
_TAG = re.compile(r"<[^>]+>")
_NUM = re.compile(r"^\d+$")
_RANGE = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$")
_LEVEL = re.compile(r"^\d+(?:\.\d+)?$")


def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", _TAG.sub("", cell)).replace("&nbsp;", " ").strip()


def parse_openmarket(html: str) -> list[dict]:
    """one dict per table row: effective_date, change_bp (signed int, or None when the row gives no exact figure), range_low / range_high (percent, or None), raw cells. Rows whose date cannot be read are dropped, never repaired."""
    out: list[dict] = []
    for ym in _YEAR_BLOCK.finditer(html):
        year = int(ym.group(1))
        for rm in _ROW.finditer(ym.group(2)):
            cells = [_text(c) for c in _CELL.findall(rm.group(1))]
            if len(cells) != 4 or cells[0].lower() == "date":
                continue
            m = re.match(r"^([A-Z][a-z]+)\s+(\d{1,2})\s*\*?$", cells[0])
            if not m or m.group(1) not in _MONTHS:
                continue
            try:
                eff = dt.date(year, _MONTHS[m.group(1)], int(m.group(2)))
            except ValueError:
                continue
            inc, dec, lvl = (c.replace("*", "").strip() for c in cells[1:])
            if _NUM.match(inc) and _NUM.match(dec) and (int(inc) == 0) != (int(dec) == 0):
                change = int(inc) - int(dec)
            else:
                change = None                                                     # '...', a range such as '75-100', both columns filled, or no change: not an exact figure
            rg = _RANGE.match(lvl)
            low, high = (float(rg.group(1)), float(rg.group(2))) if rg else ((float(lvl), float(lvl)) if _LEVEL.match(lvl) else (None, None))
            out.append({"effective_date": eff.isoformat(), "change_bp": change, "range_low": low, "range_high": high, "raw": cells})
    return sorted(out, key=lambda r: r["effective_date"])


def with_announcement(rows: list[dict], scheduled_ends: set[str]) -> list[dict]:
    """add the announcement date (effective date minus one calendar day) and whether a SCHEDULED meeting confirms it. The statement is released at about 14:00 US Eastern that day."""
    out = []
    for r in rows:
        eff = dt.date.fromisoformat(r["effective_date"])
        ann = (eff - dt.timedelta(days=1)).isoformat()
        if ann in scheduled_ends:
            q = "SCHEDULED_MEETING_CONFIRMED"
        elif eff.isoformat() in scheduled_ends:
            ann, q = eff.isoformat(), "SCHEDULED_MEETING_SAME_DAY"
        else:
            q = "UNVERIFIED_ANNOUNCEMENT_DATE"
        out.append({**r, "announcement_date": ann, "announcement_quality": q, "units": "basis points of the federal funds target (upper and lower bound move together)"})
    return out


def table_sha256(html: str) -> str:
    return hashlib.sha256(html.encode("utf-8")).hexdigest()


def latest_event(events: list[dict]) -> dict | None:
    """the newest event with an exact change figure (display context)."""
    ev = [e for e in events if e.get("change_bp") is not None]
    return max(ev, key=lambda e: e["effective_date"]) if ev else None
