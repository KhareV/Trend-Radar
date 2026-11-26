"""as-filed result documents: pilot scope, immutable raw storage, pacing, honest user agent, stop rules (fake network only)."""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
import nse_results_docs_sync as DS      # noqa: E402


def row(seq, sym="AAA", to="31-Dec-2024", cons="Consolidated", fmt="New", bc="29-Jan-2025 11:00:00", link=None):
    return {"seqNumber": seq, "symbol": sym, "toDate": to, "fromDate": "01-Oct-2024", "consolidated": cons, "format": fmt, "broadCastDate": bc, "exchdisstime": None, "filingDate": None,
            "xbrl": link if link is not None else f"https://nsearchives.nseindia.in/corporate/xbrl/{seq}.xml", "resultDetailedDataLink": None}


class Resp:
    def __init__(self, body: bytes):
        self.body, self.headers = body, {"Content-Type": "application/xml"}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def world(monkeypatch, tmp_path):
    sleeps, seen = [], []
    monkeypatch.setattr(DS, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(DS.time, "sleep", lambda s: sleeps.append(s))
    return tmp_path, sleeps, seen


def install(monkeypatch, rows, behaviour, seen):
    monkeypatch.setattr(DS, "load_listing", lambda: rows)

    def fake(req, timeout=0):
        seen.append((req.full_url, req.get_header("User-agent")))
        return behaviour(req.full_url)
    monkeypatch.setattr(DS.urllib.request, "urlopen", fake)


XML = b'<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"/>'


def test_pilot_prefers_consolidated_keeps_all_versions_and_standalone_only():
    rows = [row("1", cons="Consolidated"), row("2", cons="Non-Consolidated"), row("3", cons="Consolidated", bc="30-Jan-2025 10:00:00"),              # period A: both bases, plus a resubmission of the consolidated one
            row("4", to="30-Sep-2024", cons="Non-Consolidated")]                                                                                  # period B: standalone only
    got = {r["seqNumber"] for r in DS.pilot_rows(rows)}
    assert got == {"1", "3", "4"}


def test_urls_and_stamps():
    assert DS.url_of(row("1")).endswith("1.xml")
    assert DS.url_of(row("2", link="https://nsearchives.nseindia.in/corporate/xbrl/-")) is None
    old = row("3", fmt="Old", link="https://nsearchives.nseindia.in/corporate/xbrl/-")
    old["resultDetailedDataLink"] = "https://nsearchives.nseindia.in/archives/financial_results/x.html"
    assert DS.url_of(old).endswith("x.html")
    assert DS.stamp(row("4")) == "2025-01-29 11:00:00" and DS.stamp({"broadCastDate": None, "exchdisstime": None, "filingDate": "27-Apr-2007 14:30"}) == "2007-04-27 14:30:00" and DS.stamp({}) == ""


def test_documents_are_stored_raw_with_hash_paced_and_with_an_honest_user_agent(world, monkeypatch):
    tmp, sleeps, seen = world
    install(monkeypatch, [row("1"), row("2", sym="BBB")], lambda u: Resp(XML), seen)
    out = DS.collect("1", quiet=True)
    assert out == {"fetched": 2, "stopped": None, "queue": 2}
    man = [json.loads(l) for l in (tmp / "docs" / "manifest.ndjson").read_text().splitlines()]
    assert [m["status"] for m in man] == ["ok", "ok"]
    for m in man:
        raw = gzip.decompress((tmp / "docs" / f"{m['seq']}.xml.gz").read_bytes())
        assert raw == XML and hashlib.sha256(raw).hexdigest() == m["sha256"]
    assert all(ua == "TrendRadar-personal-research/1.0 (local, single-user)" for _, ua in seen)
    assert sleeps and min(sleeps) >= 1.5 and len(sleeps) >= 2


def test_second_run_fetches_nothing_and_absent_documents_are_not_retried(world, monkeypatch):
    tmp, _, seen = world

    def behaviour(url):
        if url.endswith("2.xml"):
            raise urllib.error.HTTPError(url, 404, "nf", {}, None)
        return Resp(XML)
    install(monkeypatch, [row("1"), row("2", sym="BBB"), row("3", sym="CCC", link="https://nsearchives.nseindia.in/corporate/xbrl/-")], behaviour, seen)
    DS.collect("1", quiet=True)
    status = {json.loads(l)["seq"]: json.loads(l)["status"] for l in (tmp / "docs" / "manifest.ndjson").read_text().splitlines()}
    assert status == {"1": "ok", "2": "absent", "3": "no_link"}
    n = len(seen)
    assert DS.collect("1", quiet=True)["fetched"] == 0 and len(seen) == n


@pytest.mark.parametrize("code", [401, 403, 429])
def test_block_responses_stop_the_collection_at_once(world, monkeypatch, code):
    tmp, _, seen = world

    def behaviour(url):
        if url.endswith("2.xml"):
            raise urllib.error.HTTPError(url, code, "blocked", {}, None)
        return Resp(XML)
    install(monkeypatch, [row("1"), row("2", sym="BBB"), row("3", sym="CCC")], behaviour, seen)
    out = DS.collect("1", quiet=True)
    assert out["stopped"] == f"HTTP_{code}" and out["fetched"] == 1 and len(seen) == 2            # nothing after the refusal is requested
    assert [json.loads(l)["seq"] for l in (tmp / "docs" / "manifest.ndjson").read_text().splitlines()] == ["1"]


def test_a_block_page_with_status_200_stops_and_is_not_stored(world, monkeypatch):
    tmp, _, seen = world
    install(monkeypatch, [row("1"), row("2", sym="BBB")], lambda u: Resp(b"Access Denied - please verify you are human"), seen)
    out = DS.collect("1", quiet=True)
    assert out["stopped"] == "NOT_A_DOCUMENT" and len(seen) == 1 and not list((tmp / "docs").glob("*.gz"))


def test_repeated_transient_errors_stop_after_five(world, monkeypatch):
    tmp, _, seen = world
    install(monkeypatch, [row("1")], lambda u: (_ for _ in ()).throw(urllib.error.URLError("down")), seen)
    out = DS.collect("1", quiet=True)
    assert out["stopped"] == "REPEATED_ERRORS" and len(seen) == 5


def test_repeated_server_errors_stop_after_five_and_never_count_as_absent(world, monkeypatch):
    tmp, _, seen = world
    install(monkeypatch, [row("1")], lambda u: (_ for _ in ()).throw(urllib.error.HTTPError(u, 500, "boom", {}, None)), seen)
    out = DS.collect("1", quiet=True)
    assert out["stopped"] == "REPEATED_ERRORS" and len(seen) == 5 and not (tmp / "docs" / "manifest.ndjson").read_text().strip()


def test_incremental_trigger_lists_only_securities_with_a_recent_results_announcement(tmp_path):
    import datetime as dt

    import nse_results_incremental as NR
    from app.forecast import announce_store as AS
    s = AS.Store(tmp_path)
    mk = lambda sym, sid, day, desc: {"symbol": sym, "seq_id": sid, "an_dt": f"{day} 10:00:00", "exchdisstime": f"{day} 10:00:01", "desc": desc, "attchmntText": "Outcome of Board Meeting"}      # noqa: E731
    s.ingest([mk("AAA", "1", "18-Nov-2026", "Financial Results"), mk("BBB", "2", "18-Nov-2026", "Updates"), mk("CCC", "3", "01-Oct-2026", "Financial Results"), mk("DDD", "4", "17-Nov-2026", "Financial Results")], "2026-11-19T12:00:00Z", "t")
    assert NR.flagged_symbols(tmp_path, dt.date(2026, 11, 15)) == {"AAA", "DDD"}            # a recent non-results announcement and an old results announcement do not trigger
    assert NR.flagged_symbols(tmp_path, dt.date(2026, 9, 1)) == {"AAA", "CCC", "DDD"}


def test_an_empty_200_response_is_recorded_as_empty_and_collection_continues(world, monkeypatch):
    tmp, _, seen = world
    install(monkeypatch, [row("1"), row("2", sym="BBB")], lambda u: Resp(b"" if u.endswith("/1.xml") else b"<?xml version='1.0'?><x/>"), seen)
    out = DS.collect("1", quiet=True)
    man = [json.loads(l) for l in (tmp / "docs" / "manifest.ndjson").read_text().splitlines()]
    assert out["stopped"] is None and len(seen) == 2
    assert man[0]["status"] == "empty" and "sha256" not in man[0] and not list((tmp / "docs").glob("1.*"))
    assert man[1]["status"] == "ok"
