"""official policy events with content: deterministic extraction of the signed change and range, dates kept honest (effective date, announcement confirmed against scheduled meetings), anything inexact stays missing."""
from __future__ import annotations

from app.forecast import policyevents as PE


def table(year: int, rows: str) -> str:
    return (f'<h4>{year}</h4> <div class="data-table"> <table class="pubtables"> <thead> <tr> <th class="colhead" scope="col">Date</th> <th class="colhead" scope="col">Increase</th> <th class="colhead" scope="col">Decrease</th>'
            f' <th class="colhead" scope="col">Level (%)</th> </tr> </thead> <tbody> {rows} </tbody> </table> </div>')


def row(date: str, inc: str, dec: str, lvl: str, alt: bool = False) -> str:
    return (f'<tr{" class=\"alt\"" if alt else ""}> <td class="bold stub" nowrap="nowrap" scope="row">{date}</td> <td class="stub" nowrap="nowrap">{inc}</td> <td class="stub" nowrap="nowrap">{dec}</td> <td class="stub" nowrap="nowrap">{lvl}</td> </tr>')


HTML = (table(2023, row("July 27", "25", "0", "5.25-5.50") + row("May 4", "25", "0", "5.00-5.25"))
        + table(2020, row("March 16", "0", "100", "0-0.25") + row('March 4<a href="#fn2" id="fnr2" name="fn2">*</a>', "0", "50", "1.00-1.25"))
        + table(2008, row("December 16", "...", "75-100", "0-0.25") + row("October 29", "...", "50", "1.00") + row("April 30", "...", "25", "2.00")))


def test_signed_change_and_range_are_read_exactly_with_units():
    ev = {e["effective_date"]: e for e in PE.parse_openmarket(HTML)}
    assert ev["2023-07-27"]["change_bp"] == 25 and (ev["2023-07-27"]["range_low"], ev["2023-07-27"]["range_high"]) == (5.25, 5.50)
    assert ev["2020-03-16"]["change_bp"] == -100 and ev["2020-03-16"]["range_high"] == 0.25
    assert ev["2020-03-04"]["change_bp"] == -50                                           # the footnote marker in the date cell does not break the date
    assert ev["2008-10-29"]["change_bp"] is None                                           # '...' in the Increase column is not a number: the row is not read as an exact figure (outside the study window anyway)
    assert ev["2008-10-29"]["range_low"] == ev["2008-10-29"]["range_high"] == 1.0


def test_anything_that_is_not_an_exact_figure_stays_missing():
    ev = {e["effective_date"]: e for e in PE.parse_openmarket(HTML)}
    assert ev["2008-12-16"]["change_bp"] is None                                          # '75-100': a range of cuts, never averaged
    bad = table(2021, row("June 16", "25", "25", "0.50") + row("July 28", "0", "0", "0.25") + row("May 5", "abc", "0", "0.25"))
    got = {e["effective_date"]: e["change_bp"] for e in PE.parse_openmarket(bad)}
    assert got == {"2021-05-05": None, "2021-06-16": None, "2021-07-28": None}           # both columns filled, no change, non-numeric


def test_malformed_rows_and_headers_are_dropped_not_repaired():
    bad = table(2022, row("Smarch 3", "25", "0", "1.00") + row("February 30", "25", "0", "1.00") + row("March 17", "25", "0", "0.25-0.50") + "<tr><td>March 18</td><td>25</td></tr>")
    assert [e["effective_date"] for e in PE.parse_openmarket(bad)] == ["2022-03-17"]
    assert PE.parse_openmarket("<html>no tables</html>") == []


def test_announcement_date_is_the_day_before_and_is_confirmed_against_scheduled_meetings():
    ev = PE.parse_openmarket(HTML)
    got = {e["effective_date"]: e for e in PE.with_announcement(ev, {"2023-07-26", "2023-05-03"})}
    assert got["2023-07-27"]["announcement_date"] == "2023-07-26" and got["2023-07-27"]["announcement_quality"] == "SCHEDULED_MEETING_CONFIRMED"
    assert got["2020-03-16"]["announcement_quality"] == "UNVERIFIED_ANNOUNCEMENT_DATE" and got["2020-03-16"]["announcement_date"] == "2020-03-15"       # an emergency action is not confirmed by the schedule
    assert "basis points" in got["2023-07-27"]["units"]
    same = {e["effective_date"]: e for e in PE.with_announcement(PE.parse_openmarket(table(2019, row("July 31", "0", "25", "2.00-2.25"))), {"2019-07-31"})}
    assert same["2019-07-31"]["announcement_quality"] == "SCHEDULED_MEETING_SAME_DAY" and same["2019-07-31"]["announcement_date"] == "2019-07-31"


def test_latest_event_ignores_rows_without_an_exact_change_and_the_hash_is_stable():
    ev = PE.with_announcement(PE.parse_openmarket(HTML), set())
    assert PE.latest_event(ev)["effective_date"] == "2023-07-27"
    assert PE.latest_event([]) is None and PE.latest_event([{"effective_date": "2024-01-01", "change_bp": None}]) is None
    assert PE.table_sha256(HTML) == PE.table_sha256(HTML) and PE.table_sha256(HTML) != PE.table_sha256(HTML + " ")


def test_sync_keeps_raw_provenance_is_idempotent_and_never_writes_an_empty_table(tmp_path, monkeypatch):
    import datetime as dt
    import json
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
    import fed_events_sync as FS
    now = dt.datetime(2026, 11, 21, 15, 0, tzinfo=dt.timezone.utc)
    (tmp_path / "fomc-schedule.json").write_text(json.dumps({"meetings": [{"end": "2023-07-26"}]}))
    r1 = FS.run(HTML, now, tmp_path)
    assert r1["status"] == "OK" and r1["latest"] == "2023-07-27"
    doc = json.loads((tmp_path / "fed-rate-events.json").read_text())
    assert doc["raw_sha256"] == PE.table_sha256(HTML) and (tmp_path / doc["raw_file"]).exists() and doc["first_seen_utc"].startswith("2026-11-21")
    ev = {e["effective_date"]: e for e in doc["events"]}
    assert ev["2023-07-27"]["announcement_quality"] == "SCHEDULED_MEETING_CONFIRMED" and ev["2023-05-04"]["announcement_quality"] == "UNVERIFIED_ANNOUNCEMENT_DATE"
    later = dt.datetime(2026, 11, 28, 15, 0, tzinfo=dt.timezone.utc)
    assert FS.run(HTML, later, tmp_path)["status"] == "UNCHANGED"
    assert json.loads((tmp_path / "fed-rate-events.json").read_text())["first_seen_utc"].startswith("2026-11-21")                 # first seen is never rewritten
    before = (tmp_path / "fed-rate-events.json").read_text()
    assert FS.run("<html>damaged</html>", later, tmp_path)["status"] == "FAILED" and (tmp_path / "fed-rate-events.json").read_text() == before
