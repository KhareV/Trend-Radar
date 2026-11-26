from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
import refresh_all as RA      # noqa: E402
from app.forecast import sessions as SE      # noqa: E402

IST = ZoneInfo("Asia/Kolkata")


def at(y, m, d, h, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=IST)


def test_expected_session_waits_for_the_close_and_skips_weekends():
    assert SE.expected_session(at(2026, 11, 19, 22)) == dt.date(2026, 11, 19)       # Thursday evening: today
    assert SE.expected_session(at(2026, 11, 19, 11)) == dt.date(2026, 11, 18)       # Thursday midday: yesterday
    assert SE.expected_session(at(2026, 11, 21, 22)) == dt.date(2026, 11, 20)       # Saturday: Friday
    assert SE.expected_session(at(2026, 11, 23, 10)) == dt.date(2026, 11, 20)       # Monday morning: Friday


def test_json_tail_reads_the_last_top_level_object_only():
    text = 'origin 2026-11-19 eligible 480\n{\n "origin": "2026-11-19",\n "records_written": 12,\n "nested": {\n  "a": 1\n }\n}\n'
    assert RA._json_tail(text)["records_written"] == 12
    assert RA._json_tail("no json here") == {}
    assert RA._json_tail('symbols: 5\n{\n "fetched": 3,\n "stopped": null,\n "failed": []\n}') == {"fetched": 3, "stopped": None, "failed": []}


def test_scan_latest_session_is_read_from_the_scan_export_not_from_a_caller(tmp_path):
    import json
    (tmp_path / "stocks").mkdir()
    (tmp_path / "status.json").write_text(json.dumps({"status": "completed", "finished_at": "2026-11-19 16:34:21"}))
    for i, d in enumerate(("2026-11-19", "2026-11-19", "2026-11-18")):
        (tmp_path / "stocks" / f"S{i}_NS.json").write_text(json.dumps({"chart": {"candles": {"time": d}}}))
    top, share, status = RA.scan_latest_session(tmp_path)
    assert top == dt.date(2026, 11, 19) and abs(share - 2 / 3) < 1e-9 and status["status"] == "completed"
    assert RA.scan_latest_session(tmp_path / "missing")[0] is None


def test_prices_step_is_stale_when_the_scan_does_not_reach_the_expected_session(monkeypatch, tmp_path):
    import json
    (tmp_path / "stocks").mkdir()
    (tmp_path / "status.json").write_text(json.dumps({"status": "completed", "finished_at": "x"}))
    for i in range(10):
        (tmp_path / "stocks" / f"S{i}_NS.json").write_text(json.dumps({"chart": {"candles": {"time": "2026-11-18"}}}))
    monkeypatch.setattr(RA, "SCAN_EXPORT", tmp_path)
    monkeypatch.setattr(RA, "scan_latest_session", lambda export=tmp_path, _f=RA.scan_latest_session: _f(tmp_path))
    monkeypatch.setattr(RA, "expected_session", lambda now=None: dt.date(2026, 11, 19))
    r = RA.step_prices()
    assert r.status == "STALE" and "expected session 2026-11-19" in r.error
    monkeypatch.setattr(RA, "expected_session", lambda now=None: dt.date(2026, 11, 18))
    assert RA.step_prices().status == "OK"


def test_scan_latest_session_ignores_the_exporters_ticker_index_and_any_non_payload_file(tmp_path):
    """the real export holds stocks/index.json (a LIST of tickers); reading it as a stock payload crashed the prices step on 21 Nov 2026 and skipped every later step."""
    import json
    (tmp_path / "stocks").mkdir()
    (tmp_path / "status.json").write_text(json.dumps({"status": "completed", "finished_at": "2026-11-21 20:09:00"}))
    (tmp_path / "stocks" / "index.json").write_text(json.dumps(["A.NS", "B.NS"]))
    (tmp_path / "stocks" / "NOTDICT_NS.json").write_text(json.dumps(["unexpected"]))
    (tmp_path / "stocks" / "BROKEN_NS.json").write_text("{not json")
    for i in range(3):
        (tmp_path / "stocks" / f"S{i}_NS.json").write_text(json.dumps({"chart": {"candles": [{"time": "2026-11-19"}, {"time": "2026-11-20"}]}}))
    top, share, status = RA.scan_latest_session(tmp_path)
    assert top == dt.date(2026, 11, 20) and share == 1.0 and status["status"] == "completed"


def test_earnings_step_is_stale_when_the_source_delivers_no_new_quarter_even_though_the_fetch_pass_succeeded(tmp_path, monkeypatch):
    import gzip
    import json
    import sys
    import types
    recs = tmp_path / "records.json.gz"
    recs.write_bytes(gzip.compress(json.dumps([{"publish": "2025-03-07 10:00:00"}, {"publish": "2024-11-04 17:00:00"}, {"publish": "bad"}, {}]).encode()))
    assert RA.earnings_newest_publication(recs) == dt.date(2025, 3, 7)
    assert RA.earnings_newest_publication(tmp_path / "missing") is None
    fake = types.SimpleNamespace(run=lambda: {"stopped": None, "docs_fetched": 0, "watermark": "2026-11-19", "parser": "e1"})
    monkeypatch.setitem(sys.modules, "nse_results_incremental", fake)
    monkeypatch.setitem(sys.modules, "integrated_coverage", types.SimpleNamespace(run=lambda today=None: {"gate": {"open": False}}))
    stale = RA.step_earnings(dt.date(2026, 11, 21), recs)
    assert stale.status == "STALE" and stale.last_event_time == "2025-03-07" and "no newer quarter" in stale.error
    assert RA.step_earnings(dt.date(2025, 5, 1), recs).status == "OK"                                       # 55 days after the newest filing: current
    assert RA.step_earnings(dt.date(2026, 11, 21), tmp_path / "missing").status == "STALE"                    # no store at all is not 'up to date'
    monkeypatch.setitem(sys.modules, "nse_results_incremental", types.SimpleNamespace(run=lambda: {"stopped": "HTTP_429", "docs_fetched": 3, "watermark": "x", "parser": "e1"}))
    assert RA.step_earnings(dt.date(2025, 5, 1), recs).status == "STALE"


def test_the_journal_step_note_states_whether_the_input_snapshot_was_retained():
    assert RA.snapshot_note({"input_snapshot": {"status": "RETAINED", "manifest_sha256": "abcd1234"}}) == "input snapshot retained abcd1234"
    failed = RA.snapshot_note({"input_snapshot": {"status": "FAILED", "error": "FAILED: OSError: [Errno 28] No space left on device"}})
    assert failed == "INPUT SNAPSHOT NOT RETAINED (OSError)" and len(failed) <= 64            # the status field keeps 64 characters
    assert RA.snapshot_note({}) == "input snapshot not attempted"


def test_the_journal_step_note_flags_a_range_that_was_not_issued():
    ok = {"input_snapshot": {"status": "RETAINED", "manifest_sha256": "abcd1234"}, "distribution": {"records_written": 4, "fit_mode": "REUSE"}}
    assert RA.journal_note(ok) == "input snapshot retained abcd1234"
    gap = {**ok, "distribution": {"records_written": 0, "abstained": "FIT_PROVENANCE_UNVERIFIED", "reason": "the saved fit cannot be verified"}}
    assert RA.journal_note(gap).startswith("RANGE NOT ISSUED (FIT_PROVENANCE_UNVERIFIED)")
    assert RA.journal_note({**ok, "distribution": {"error": "ValueError: x"}}).startswith("RANGE NOT ISSUED (ERROR)")
