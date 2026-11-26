"""Controlled event taxonomy, deterministic classification rules and the separate event clocks.

An event keeps *five* things apart: when it occurred (as reported), when it takes effect, when it was published, when it was disseminated and
when this system could first use it. An ambiguous clock blocks point-in-time promotion (``pit_eligible``) instead of being repaired by guessing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum, IntEnum
import re

from app.context.documents import SourceType, local_date

TAXONOMY_VERSION = "EVENT_TAXONOMY_V1"
RULE_VERSION = "EVENT_RULES_V1"


class EventType(str, Enum):
    QUARTERLY_RESULTS = "QUARTERLY_RESULTS"
    ANNUAL_RESULTS = "ANNUAL_RESULTS"
    GUIDANCE = "GUIDANCE"
    CAPITAL_ALLOCATION = "CAPITAL_ALLOCATION"
    MERGER_ACQUISITION = "MERGER_ACQUISITION"
    MANAGEMENT_CHANGE = "MANAGEMENT_CHANGE"
    ORDER_WIN = "ORDER_WIN"
    CONTRACT = "CONTRACT"
    OWNERSHIP = "OWNERSHIP"
    LITIGATION = "LITIGATION"
    GOVERNANCE = "GOVERNANCE"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    POLICY = "POLICY"
    MACRO_RELEASE = "MACRO_RELEASE"
    COMMODITY_MOVEMENT = "COMMODITY_MOVEMENT"
    UNKNOWN = "UNKNOWN"


class EventStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    WITHDRAWN = "WITHDRAWN"


class Authority(IntEnum):
    """How much a source type can establish. A news report never outranks the filing it reports."""
    NEWS = 1
    OFFICIAL = 3


def authority_of(source_type: SourceType) -> Authority:
    return Authority.NEWS if source_type is SourceType.LICENSED_NEWS else Authority.OFFICIAL


# Ordered rules: every rule that matches yields one event of that type (at most one per type per document), in a stable order.
_RULES: tuple[tuple[EventType, re.Pattern[str]], ...] = tuple((kind, re.compile(pattern, re.I)) for kind, pattern in (
    (EventType.ANNUAL_RESULTS, r"financial results for the (?:financial )?year ended"),
    (EventType.QUARTERLY_RESULTS, r"financial results for the (?:quarter|half[- ]year|nine months) ended"),
    (EventType.GUIDANCE, r"\b(?:expects|expected to|guides|guidance|outlook)\b[^.]{0,120}\b(?:revenue|ebitda|margin|growth|profit)\b"),
    (EventType.CAPITAL_ALLOCATION, r"\b(?:recommended|declared|approved)\b[^.]{0,80}\bdividend\b|\bbuy-?back\b|\brights issue\b|\bpreferential (?:issue|allotment)\b"),
    (EventType.MERGER_ACQUISITION, r"\b(?:agreed to acquire|to acquire|acquisition of|merger with|amalgamation|demerger)\b"),
    (EventType.MANAGEMENT_CHANGE, r"\bappoint(?:ed|ment)\b[^.]{0,80}\b(?:chief executive|chief financial|managing director|chairman|company secretary)\b|\bresign(?:ed|ation)\b"),
    (EventType.ORDER_WIN, r"\b(?:received|bagged|secured|won)\b[^.]{0,80}\borders?\b"),
    (EventType.CONTRACT, r"\b(?:entered into|signed)\b[^.]{0,80}\b(?:agreement|contract|memorandum of understanding)\b"),
    (EventType.OWNERSHIP, r"\bpromoters?\b[^.]{0,80}\b(?:pledge[sd]?|sold|acquired|shareholding)\b|\bshareholding pattern\b"),
    (EventType.LITIGATION, r"\b(?:high court|supreme court|tribunal|nclt|show[- ]cause|notice from)\b"),
    (EventType.CORPORATE_ACTION, r"\b(?:stock split|sub-?division|bonus (?:issue|shares)|record date|face value)\b"),
    (EventType.POLICY, r"\b(?:government|ministry|rbi|sebi|cabinet)\b[^.]{0,80}\b(?:policy|notification|regulation|circular|guidelines)\b"),
    (EventType.COMMODITY_MOVEMENT, r"\b(?:crude|brent|gold|silver|steel|copper|aluminium)\b[^.]{0,60}\b(?:prices?|rose|fell|surged|declined)\b"),
    (EventType.GOVERNANCE, r"\b(?:board meeting|annual general meeting|extraordinary general meeting|independent director|related party|auditor)\b"),
))


@dataclass(frozen=True)
class Detection:
    event_type: EventType
    start: int
    end: int          # span of the sentence that triggered the rule, in the evidence view


_BOUNDARY = re.compile(r"(?<!\bRs)(?<!\bLtd)(?<!\bNo)(?<!\bMr)(?<!\bMrs)(?<!\bDr)(?<!\bInc)(?<!\bCo)\.(?=\s+[A-Z])|\n")


def _sentence_bounds(view: str, index: int) -> tuple[int, int]:
    """The sentence around ``index``. Abbreviations such as 'Rs.' and 'Ltd.' do not end a sentence."""
    start, end = 0, len(view)
    for match in _BOUNDARY.finditer(view):
        if match.end() <= index:
            start = match.end()
        else:
            end = match.start() + (1 if view[match.start()] == "." else 0)
            break
    while start < end and view[start].isspace():
        start += 1
    return start, min(end, start + 600)


def detect_events(view: str, source_type: SourceType) -> list[Detection]:
    """Deterministic classification. Text is data: nothing in it can add a rule, change a type or suppress a detection."""
    found: list[Detection] = []
    if source_type is SourceType.OFFICIAL_MACRO:
        end = min(len(view), 600)
        return [Detection(EventType.MACRO_RELEASE, 0, end)] if end > 0 else []
    for kind, pattern in _RULES:
        match = pattern.search(view)
        if match and not any(d.event_type is kind for d in found):
            start, end = _sentence_bounds(view, match.start())
            found.append(Detection(kind, start, end))
    return found or ([Detection(EventType.UNKNOWN, 0, min(len(view), 600))] if view else [])


@dataclass(frozen=True)
class EventClocks:
    occurred_date: date | None            # as the source reports it
    effective_date: date | None
    published_at: datetime | None         # original publication by the source
    disseminated_at: datetime | None      # separate dissemination instant, when the source gives one
    retrieved_at: datetime
    first_seen_at: datetime
    available_at: datetime                # when this system could first have used it


def classify_clocks(clocks: EventClocks) -> tuple[str, list[str], bool]:
    """(time_state, flags, pit_eligible). Ambiguity blocks point-in-time promotion; nothing is back-filled."""
    flags: list[str] = []
    if clocks.published_at is None:
        flags.append("PUBLICATION_UNKNOWN")
    if clocks.disseminated_at is None:
        flags.append("DISSEMINATION_NOT_STATED")                 # informational: absence of a separate dissemination instant is normal
    if clocks.occurred_date is not None and clocks.occurred_date > local_date(clocks.available_at):
        flags.append("OCCURRED_AFTER_AVAILABLE")
    if clocks.occurred_date is None:
        flags.append("OCCURRENCE_UNSTATED")
    if clocks.effective_date is not None and clocks.occurred_date is not None and clocks.effective_date < clocks.occurred_date:
        flags.append("EFFECTIVE_BEFORE_OCCURRED")
    blocking = {"PUBLICATION_UNKNOWN", "OCCURRED_AFTER_AVAILABLE", "EFFECTIVE_BEFORE_OCCURRED"}
    ambiguous = bool(blocking & set(flags))
    return ("AMBIGUOUS" if ambiguous else "CLEAR"), flags, not ambiguous


_MONTHS = {name: number for number, name in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"), 1)}
_DATE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)? (" + "|".join(_MONTHS) + r"),? (\d{4})\b", re.I)


def parse_text_date(fragment: str) -> date | None:
    match = _DATE.search(fragment)
    if not match:
        return None
    try:
        return date(int(match.group(3)), _MONTHS[match.group(2).lower()], int(match.group(1)))
    except ValueError:
        return None


_EFFECTIVE = re.compile(r"\bwith effect from\b[^.]{0,20}?(\d{1,2}(?:st|nd|rd|th)? [A-Za-z]+,? \d{4})", re.I)
_OCCURRED = re.compile(r"\b(?:held|dated|on) (?:on )?(\d{1,2}(?:st|nd|rd|th)? [A-Za-z]+,? \d{4})", re.I)


def effective_date_in(passage: str) -> date | None:
    match = _EFFECTIVE.search(passage)
    return parse_text_date(match.group(1)) if match else None


def occurred_date_in(passage: str) -> date | None:
    match = _OCCURRED.search(passage)
    return parse_text_date(match.group(1)) if match else None
