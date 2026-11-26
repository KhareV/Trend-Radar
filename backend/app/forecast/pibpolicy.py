"""Domestic monetary-policy events read from Government of India Press Information Bureau (PIB) publications that the owner named as source checks. Deterministic extraction (no model reads the page): the publication time stamp of the
document, the committee meeting number, the announced change of the policy repo rate in basis points and the new level. The PIB time is the EARLIEST DEMONSTRATED AVAILABILITY FROM THAT DOCUMENT: the decision itself was announced earlier
the same day by the central bank, whose own host refuses automated access (HTTP 418), so nothing earlier than the PIB stamp is claimed. A stance category is extracted only when the document states one; otherwise it stays missing.
An ANNOUNCED change is not an expectation-based surprise: no pre-release expectation is available here."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import re

_MONTHS = {m: i + 1 for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"))}
_STAMP = re.compile(r"(?:Posted On:|Ministry of [A-Za-z ]+?)\s*(\d{1,2})\s+([A-Z]{3})\s+(\d{4})\s*,?\s*(\d{1,2}):(\d{2})\s*([AP]M)", re.I)
_MEETING = re.compile(r"(\d{1,3})\s*(?:st|nd|rd|th)\s+meeting", re.I)
_CHANGE = re.compile(r"(reduc\w*|cut\w*|rais\w*|increas\w*|hik\w*)[^.]{0,60}?(?:policy\s+)?repo\s+rate[^.]{0,80}?by\s+(\d{1,3})\s*(?:basis points|bps)[^.]{0,60}?(?:to|at)\s+(\d{1,2}(?:\.\d{1,2})?)\s*(?:per cent|%)", re.I)
_CHANGE2 = re.compile(r"(?:policy\s+)?repo\s+rate\s+(?:is\s+(?:being\s+)?)?(reduc\w*|cut|rais\w*|increas\w*|hik\w*)[^.]{0,40}?by\s+(\d{1,3})\s*(?:basis points|bps)[^.]{0,60}?(?:to|at)\s+(\d{1,2}(?:\.\d{1,2})?)\s*(?:per cent|%)", re.I)
_STANCE = re.compile(r"stance[^.]{0,120}?(accommodative|neutral|withdrawal of accommodation|calibrated tightening)", re.I)


def to_text(raw: bytes | str) -> str:
    t = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", t, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def parse(raw: bytes | str) -> dict:
    """{published_ist, meeting, change_bp, repo_rate_after, direction, stance, flags}; any field the document does not state exactly stays None (never guessed)."""
    txt = to_text(raw)
    out: dict = {"published_ist": None, "meeting_number": None, "change_bp": None, "repo_rate_after_percent": None, "stance": None, "flags": []}
    m = _STAMP.search(txt)
    if m and m.group(2).upper() in _MONTHS:
        h = int(m.group(4)) % 12 + (12 if m.group(6).upper() == "PM" else 0)
        out["published_ist"] = dt.datetime(int(m.group(3)), _MONTHS[m.group(2).upper()], int(m.group(1)), h, int(m.group(5))).strftime("%Y-%m-%d %H:%M")
    else:
        out["flags"].append("NO_PUBLICATION_STAMP")
    mm = _MEETING.search(txt)
    out["meeting_number"] = int(mm.group(1)) if mm else None
    ch = _CHANGE.search(txt) or _CHANGE2.search(txt)
    if ch:
        verb, bp, lvl = ch.group(1).lower(), int(ch.group(2)), float(ch.group(3))
        out["change_bp"] = -bp if verb.startswith(("reduc", "cut")) else bp
        out["repo_rate_after_percent"] = lvl
    else:
        out["flags"].append("NO_EXACT_RATE_CHANGE")
    st = _STANCE.search(txt)
    out["stance"] = st.group(1).lower() if st else None
    if out["stance"] is None:
        out["flags"].append("STANCE_NOT_STATED_IN_DOCUMENT")
    return out


def first_reacting_session(published_ist: str, dates: tuple[str, ...]) -> int | None:
    """index of the first session whose 09:15 IST open is after the publication stamp (a document stamped after 09:15 on a session day reacts on the next session); None when beyond the data."""
    ts = dt.datetime.strptime(published_ist, "%Y-%m-%d %H:%M")
    for k, d in enumerate(dates):
        if dt.datetime.fromisoformat(d + "T09:15:00") > ts:
            return k
    return None


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()
