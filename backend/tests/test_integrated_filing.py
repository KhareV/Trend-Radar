"""NSE integrated-filing results: adapter to the parser's listing row, honest timestamps, and the paced collector's rules (stop on refusal, never a partial list, resume, refresh by missing quarter)."""
from __future__ import annotations

import gzip
import json
import sys
import urllib.error
from pathlib import Path

import pytest

from app.forecast import integrated_filing as IF

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
import nse_integrated_sync as NS  # noqa: E402


def row(seq="207709", qe="30-SEP-2026", cons="Consolidated", **kw):
    r = {"symbol": "AAA", "seq_Id": seq, "qe_Date": qe, "consolidated": cons, "type_Sub": "Original", "broadcast_Date": "30-Oct-2026 21:32:55", "creation_Date": "30-Oct-2026 21:32:55", "audited": "Un-Audited",
         "xbrl": "https://nsearchives.nseindia.in/corporate/xbrl/INTEGRATED_FILING_INDAS_1750537_30102026093254_WEB.xml", "ixbrl": "https://nsearchives.nseindia.in/corporate/ixbrl/INTEGRATED_FILING_INDAS_207709_30102026213255_iXBRL_WEB.html", "revised_Date": None}
    r.update(kw)
    return r


def test_a_list_row_maps_to_the_parser_row_with_a_derived_period_start_and_a_prefixed_id():
    m = IF.to_listing_row(row())
    assert m["seqNumber"] == "I207709" and m["toDate"] == "30-Sep-2026" and m["fromDate"] == "01-Jul-2026" and m["format"] == "New" and m["consolidated"] == "Consolidated" and m["broadCastDate"] == "30-Oct-2026 21:32:55"
    assert IF.to_listing_row(row(cons="Standalone"))["consolidated"] == "Non-Consolidated"
    assert IF.to_listing_row(row(qe="31-MAR-2026"))["fromDate"] == "01-Jan-2026" and IF.to_listing_row(row(qe="31-DEC-2025"))["fromDate"] == "01-Oct-2025"


@pytest.mark.parametrize("over", [{"qe_Date": "garbage"}, {"qe_Date": None}, {"consolidated": "Group"}, {"xbrl": None}, {"seq_Id": None}, {"broadcast_Date": None}, {"symbol": None}])
def test_a_row_missing_an_essential_field_is_dropped_not_repaired(over):
    assert IF.to_listing_row(row(**over)) is None


def test_the_embedded_file_name_times_are_returned_only_for_cross_checking():
    assert IF.xbrl_name_time(row()["ixbrl"]).isoformat() == "2026-10-30T21:32:55"
    assert IF.xbrl_name_time(row()["xbrl"]).isoformat() == "2026-10-30T09:32:54"           # a 12-hour clock without am/pm: never used as the publication time
    assert IF.xbrl_name_time("https://x/y.html") is None and IF.xbrl_name_time("_99999999999999_") is None


class Resp:
    def __init__(self, body: bytes):
        self.body = body
        self.headers = {"Content-Type": "application/xml"}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def listing(*rows) -> bytes:
    return json.dumps({"data": list(rows), "size": 20, "page": -1, "totalCount": len(rows)}).encode()


def run(tmp_path, behaviour, symbols=("AAA", "BBB"), **kw):
    seen = []

    def opener(req, timeout=0):
        seen.append(req.full_url)
        return behaviour(req.full_url)
    return NS.collect(list(symbols), tmp_path, delay=0, opener=opener, quiet=True, **kw), seen


def test_the_collector_stores_raw_lists_with_provenance_and_resumes_without_refetching(tmp_path, monkeypatch):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    out, seen = run(tmp_path, lambda u: Resp(listing(row())))
    assert out == {"fetched": 2, "stopped": None, "queue": 2} and "symbol=AAA" in seen[0] and "Integrated%20Filing-%20Financials" in seen[0]
    man = [json.loads(l) for l in (tmp_path / "manifest.ndjson").read_text().splitlines()]
    assert [m["symbol"] for m in man] == ["AAA", "BBB"] and all(len(m["sha256"]) == 64 and m["fetched_utc"].endswith("Z") for m in man)
    assert json.loads(gzip.decompress((tmp_path / "AAA.json.gz").read_bytes()))["data"][0]["seq_Id"] == "207709"
    out2, seen2 = run(tmp_path, lambda u: Resp(listing(row())))
    assert out2["fetched"] == 0 and seen2 == []


@pytest.mark.parametrize("code", [401, 403, 429])
def test_a_refusal_stops_everything_and_nothing_after_it_is_requested(tmp_path, monkeypatch, code):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    def behaviour(u):
        if "BBB" in u:
            raise urllib.error.HTTPError(u, code, "no", {}, None)
        return Resp(listing(row()))
    out, seen = run(tmp_path, behaviour, symbols=("AAA", "BBB", "CCC"))
    assert out["stopped"] == f"HTTP_{code}" and out["fetched"] == 1 and not any("CCC" in u for u in seen) and not (tmp_path / "BBB.json.gz").exists()


@pytest.mark.parametrize("body", [b"<html>Access Denied</html>", b"[]", b'{"data": "x"}'])
def test_a_block_page_or_a_wrong_shape_is_never_stored(tmp_path, monkeypatch, body):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    out, _ = run(tmp_path, lambda u: Resp(body))
    assert out["stopped"] == "NOT_JSON_OR_NOT_A_LIST" and out["fetched"] == 0 and not list(tmp_path.glob("*.json.gz"))


def test_transient_errors_are_retried_then_stop_after_five(tmp_path, monkeypatch):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    out, seen = run(tmp_path, lambda u: (_ for _ in ()).throw(TimeoutError()), symbols=("AAA",))
    assert out["stopped"] == "REPEATED_ERRORS" and len(seen) == 5


def test_refresh_by_missing_quarter_polls_only_securities_that_lack_it(tmp_path, monkeypatch):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    run(tmp_path, lambda u: Resp(listing(row(qe="30-SEP-2026"))) if "AAA" in u else Resp(listing(row(qe="30-JUN-2026"))))
    assert NS.stored_quarters("AAA", tmp_path) == {"2026-09-30"} and NS.stored_quarters("BBB", tmp_path) == {"2026-06-30"} and NS.stored_quarters("ZZZ", tmp_path) == set()
    out, seen = run(tmp_path, lambda u: Resp(listing(row(qe="30-SEP-2026"))), missing_quarter="2026-09-30")
    assert out["fetched"] == 1 and len(seen) == 1 and "symbol=BBB" in seen[0]


def test_the_documents_collector_reads_both_listings_and_can_be_limited_to_some_securities(tmp_path, monkeypatch):
    import nse_results_docs_sync as DS
    (tmp_path / "nse-integrated").mkdir()
    (tmp_path / "nse-results").mkdir()
    (tmp_path / "nse-integrated" / "AAA.json.gz").write_bytes(gzip.compress(listing(row(), row(seq="2", cons="Standalone"), row(seq="3", qe="bad"))))
    old = {"seqNumber": "55", "symbol": "AAA", "fromDate": "01-Oct-2024", "toDate": "31-Dec-2024", "consolidated": "Consolidated", "format": "New", "broadCastDate": "20-Jan-2025 11:00:00", "xbrl": "https://x/55.xml"}
    (tmp_path / "nse-results" / "AAA.json.gz").write_bytes(gzip.compress(json.dumps([old]).encode()))
    monkeypatch.setattr(DS, "LISTING", tmp_path / "nse-results")
    monkeypatch.setattr(DS, "INTEGRATED", tmp_path / "nse-integrated")
    rows = DS.load_listing()
    assert sorted(r["seqNumber"] for r in rows) == ["55", "I2", "I207709"]                      # the row with an unreadable quarter end is dropped
    assert len(DS.pilot_rows(rows)) == 2                                                      # consolidated preferred per (symbol, period): one Sep-2026 row (consolidated) + one Dec-2024 row; the standalone twin is not in scope
    monkeypatch.setattr(DS, "DOCS", tmp_path / "docs")
    seen = []

    def fake(req, timeout=0):
        seen.append(req.full_url)
        return Resp(b"<?xml version='1.0'?><x/>")
    monkeypatch.setattr(DS.urllib.request, "urlopen", fake)
    monkeypatch.setattr(DS.time, "sleep", lambda s: None)
    out = DS.collect("all", quiet=True, only_symbols={"ZZZ"})
    assert out["fetched"] == 0 and seen == []
    out = DS.collect("all", quiet=True, only_symbols={"AAA"})
    assert out["fetched"] == 2 and len(seen) == 2


# ---- coverage measurement and the registered gate for current earnings output -------------------------------------------------------------------------------------------------------------------------------
import datetime as dt

import integrated_coverage as IC


def rec(sym, seq, period_end, basis="CONSOLIDATED", net=1.0, sales_key="revenue_ops", flags=(), publish="2026-10-30 21:32:55", comp=None):
    return {"seq": seq, "symbol": sym, "basis": basis, "period_end": period_end, "publish": publish, "publish_quality": "BOTH", "flags": list(flags), "sales_key": sales_key, "items": {"net_profit": net, "sales": 5.0}, "comp": comp or {}}


def lrow(sym, seq, qe, **kw):
    return row(seq=seq, qe=qe, symbol=sym, **kw)


def fixture():
    lists = {"AAA": [lrow("AAA", "1", "30-SEP-2026"), lrow("AAA", "9", "30-SEP-2025")], "BBB": [lrow("BBB", "2", "30-SEP-2026")], "BNK": [lrow("BNK", "4", "30-SEP-2026")],
             "UGL": [lrow("UGL", "5", "30-SEP-2026")], "NOF": [lrow("NOF", "6", "30-SEP-2026", xbrl=None)]}
    man = {"I1": {"status": "ok"}, "I9": {"status": "ok"}, "I2": {"status": "absent"}, "I4": {"status": "ok"}, "I5": {"status": "ok"}}
    recs = [rec("AAA", "I1", "30-Sep-2026"), rec("AAA", "I9", "30-Sep-2025"), rec("BNK", "I4", "30-Sep-2026", sales_key="total_income"), rec("UGL", "I5", "30-Sep-2026", flags=("UNIT_UNKNOWN",))]
    universe = {s: "x" for s in ("AAA", "BBB", "BNK", "CCC", "UGL", "NOF", "NEW")}
    first = {s: "2010-01-01" for s in universe} | {"NEW": "2026-11-01"}
    return recs, lists, man, universe, {"BNK"}, first


def test_coverage_counts_every_gap_by_cause_and_certifies_only_usable_figures():
    recs, lists, man, universe, banks, first = fixture()
    cov = IC.measure(dt.date(2026, 11, 22), recs, lists, man, universe, banks, first)
    q = cov["quarters"]["2026-09-30"]
    assert q["expected"] == 6 and q["listed"] == 5 and q["fetched"] == 3 and q["usable"] == 2                       # NEW was not in the store at the quarter end; NOF has a row without a link
    assert q["gap_counts"] == {"no_list_row": 1, "row_unreadable_or_no_link": 1, "document_absent_or_empty": 1, "unusable_or_missing_figures": 1}
    assert q["gap_examples"]["no_list_row"] == ["CCC"] and q["gap_examples"]["unusable_or_missing_figures"] == ["UGL"]       # a fetched document with a critical flag is NOT usable coverage
    assert q["usable_bank"] == 1 and q["expected_bank"] == 1 and q["yoy_computable"] == 1 and q["basis_consolidated"] == 2 and q["stamp_BOTH"] == 2
    assert q["usable_share_of_expected"] == round(2 / 6, 4) and q["deadline"] == "2026-11-14" and q["deadline_passed"] is True


def test_quarters_appear_only_once_their_filing_window_has_opened():
    assert [q.isoformat() for q in IC.quarter_ends(dt.date(2026, 11, 22))][-1] == "2026-09-30" and [q.isoformat() for q in IC.quarter_ends(dt.date(2026, 10, 5))][-1] == "2026-06-30"
    assert IC.quarter_ends(dt.date(2025, 4, 5)) == [] and [q.isoformat() for q in IC.quarter_ends(dt.date(2025, 4, 10))] == ["2025-03-31"]


def test_the_gate_for_current_earnings_output_needs_high_coverage_in_every_recent_quarter():
    def cov(shares, passed=(True, True, True, True)):
        qs = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
        return {"quarters": {q: {"usable_share_of_expected": s, "deadline_passed": p} for q, s, p in zip(qs, shares, passed)}}
    today = dt.date(2026, 11, 22)
    assert IC.gate(cov([0.9, 0.9, 0.9, 0.9]), today)["open"] is True
    assert IC.gate(cov([0.9, 0.9, 0.9, 0.84]), today)["open"] is False                  # the latest quarter below 0.85
    assert IC.gate(cov([0.79, 0.9, 0.9, 0.9]), today)["open"] is False                  # one of the last four below 0.80
    assert IC.gate(cov([0.9, 0.9, 0.9, 0.9], (True, True, True, False)), today) == {"open": False, "reason": "fewer than four completed quarters to measure"}       # an open window does not count


# ---- the weekly refresh pass --------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_the_latest_open_quarter_follows_the_filing_window():
    f = NS.latest_open_quarter
    assert f(dt.date(2026, 11, 22)) == dt.date(2026, 9, 30) and f(dt.date(2026, 10, 9)) == dt.date(2026, 6, 30) and f(dt.date(2026, 10, 10)) == dt.date(2026, 9, 30)
    assert f(dt.date(2025, 4, 9)) is None and f(dt.date(2025, 4, 10)) == dt.date(2025, 3, 31)


def test_the_weekly_pass_polls_only_laggards_never_fetched_first_and_least_recently_polled_first(tmp_path, monkeypatch):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    run(tmp_path, lambda u: Resp(listing(row(qe="30-SEP-2026"))) if "AAA" in u else Resp(listing(row(qe="30-JUN-2026"))), symbols=("AAA", "BBB", "CCC"))
    man = tmp_path / "manifest.ndjson"
    rows = [json.loads(l) for l in man.read_text().splitlines()]
    rows[1]["fetched_utc"] = "2026-11-01T00:00:00Z"                                 # BBB polled earlier than CCC
    man.write_text("".join(json.dumps(r) + "\n" for r in rows))
    seen = []

    def opener(req, timeout=0):
        seen.append(req.full_url.split("symbol=")[1])
        return Resp(listing(row(qe="30-SEP-2026")))
    out = NS.refresh(dt.date(2026, 11, 22), directory=tmp_path, symbols=["AAA", "BBB", "CCC", "NEW"], delay=0, opener=opener)
    assert seen == ["NEW", "BBB", "CCC"] and out == {"polled": 3, "quarter": "2026-09-30", "stopped": None, "fetched": 3}           # AAA already has the quarter: no request


def test_the_weekly_pass_costs_nothing_outside_the_window_and_respects_the_cap_and_the_give_up_date(tmp_path, monkeypatch):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    def boom(*a, **k):
        raise AssertionError("no request expected")
    assert NS.refresh(dt.date(2025, 3, 31), directory=tmp_path, symbols=["A"], opener=boom)["polled"] == 0                           # before the first integrated quarter's window
    (tmp_path / "manifest.ndjson").write_text(json.dumps({"symbol": "A", "fetched_utc": "2026-10-01T00:00:00Z", "n": 1, "sha256": "x"}) + "\n")
    (tmp_path / "A.json.gz").write_bytes(gzip.compress(listing(row(qe="30-JUN-2026"))))
    assert NS.refresh(dt.date(2026, 12, 20), directory=tmp_path, symbols=["A"], opener=boom)["polled"] == 0                           # more than 30 days after the Sep-2026 deadline (14 Nov): laggards are given up on
    seen = []
    out = NS.refresh(dt.date(2026, 11, 22), cap=2, directory=tmp_path, symbols=["N1", "N2", "N3", "A"], delay=0, opener=lambda req, timeout=0: (seen.append(req.full_url), Resp(listing(row())))[1])
    assert out["polled"] == 2 and len(seen) == 2


def test_a_revision_row_is_published_at_its_revision_time_not_dropped():
    rev = row(seq="173908", qe="31-MAR-2026", cons="Standalone", type_Sub="Revision", broadcast_Date=None, revised_Date="11-JUL-2026 16:52:16", revision_Remark="re-submitting")
    m = IF.to_listing_row(rev)
    assert m["seqNumber"] == "I173908" and m["broadCastDate"] == "11-JUL-2026 16:52:16" and m["version"] == "Revision" and m["revision_remark"] == "re-submitting"
    assert IF.to_listing_row(row(type_Sub="Revision", broadcast_Date="30-Oct-2026 21:32:55", revised_Date=None)) is None            # a revision with no revision time has no publication time: unusable, never borrowed from the original
    assert IF.to_listing_row(row())["broadCastDate"] == "30-Oct-2026 21:32:55"                                                     # an original keeps its broadcast stamp


def test_a_failed_coverage_measurement_writes_a_closed_gate_never_leaves_an_old_open_one(tmp_path, monkeypatch):
    f = tmp_path / "integrated-coverage.json"
    f.write_text(json.dumps({"gate": {"open": True}}))                                         # an old, open file
    monkeypatch.setattr(IC, "_measure_from_store", lambda today: (_ for _ in ()).throw(FileNotFoundError("records.json.gz")))
    out = IC.run(dt.date(2026, 11, 22), f)
    assert out["gate"]["open"] is False and "FileNotFoundError" in out["gate"]["reason"]
    assert json.loads(f.read_text())["gate"]["open"] is False
    recs, lists, man, universe, banks, first = fixture()
    monkeypatch.setattr(IC, "_measure_from_store", lambda today: IC.measure(today, recs, lists, man, universe, banks, first))
    assert IC.run(dt.date(2026, 11, 22), f)["gate"]["open"] is False                          # 2 usable of 6 expected: closed on the numbers


# ---- revisions: the gap in the normal incremental path, and the bounded revisit that closes it ---------------------------------------------------------------------------------------------------------
def _seed(tmp_path, per_symbol: dict, fetched: dict):
    (tmp_path).mkdir(exist_ok=True)
    man = []
    for s, rows in per_symbol.items():
        (tmp_path / f"{s}.json.gz").write_bytes(gzip.compress(listing(*rows)))
        man.append(json.dumps({"symbol": s, "fetched_utc": fetched[s], "n": len(rows), "sha256": "x"}))
    (tmp_path / "manifest.ndjson").write_text("\n".join(man) + "\n")


def test_the_normal_incremental_path_never_looks_again_at_an_issuer_that_already_has_the_latest_quarter(tmp_path):
    """the demonstrated gap: a revision published after the original does not make the issuer 'missing the latest quarter', so the weekly pass does not poll it."""
    _seed(tmp_path, {"AAA": [row(seq="1", qe="30-SEP-2026", symbol="AAA")]}, {"AAA": "2026-11-10T00:00:00Z"})
    seen = []
    out = NS.refresh(dt.date(2026, 11, 22), directory=tmp_path, symbols=["AAA"], delay=0, opener=lambda req, timeout=0: (seen.append(req.full_url), Resp(listing(row(seq="1", qe="30-SEP-2026", symbol="AAA"), row(seq="2", qe="30-SEP-2026", symbol="AAA", type_Sub="Revision", broadcast_Date=None, revised_Date="20-NOV-2026 10:00:00"))))[1])
    assert out["polled"] == 0 and seen == []                                              # the revision exists at the exchange and stays undiscovered by this pass


def test_the_bounded_revisit_discovers_a_late_revision_for_a_complete_issuer_and_keeps_the_earlier_list(tmp_path, monkeypatch):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    orig = row(seq="1", qe="30-SEP-2026", symbol="AAA")
    _seed(tmp_path, {"AAA": [orig]}, {"AAA": "2026-11-10T00:00:00Z"})
    rev = row(seq="2", qe="30-SEP-2026", symbol="AAA", type_Sub="Revision", broadcast_Date=None, revised_Date="20-NOV-2026 10:00:00")
    out = NS.revisit(dt.date(2026, 11, 22), directory=tmp_path, symbols=["AAA"], delay=0, opener=lambda req, timeout=0: Resp(listing(orig, rev)))
    assert out == {"polled": 1, "stopped": None, "fetched": 1, "new_rows": 1}
    stored = json.loads(gzip.decompress((tmp_path / "AAA.json.gz").read_bytes()))["data"]
    assert {r["seq_Id"] for r in stored} == {"207709", "2"} or len(stored) == 2
    assert len(list((tmp_path / "_versions").glob("AAA.*.json.gz"))) == 1                  # the list as it was before the revision is kept
    assert json.loads(gzip.decompress(next((tmp_path / "_versions").glob("AAA.*.json.gz")).read_bytes()))["data"][0]["type_Sub"] == "Original"
    last = [json.loads(l) for l in (tmp_path / "manifest.ndjson").read_text().splitlines()][-1]
    assert last["new_rows"] == 1 and IF.to_listing_row(rev)["broadCastDate"] == "20-NOV-2026 10:00:00"
    again = NS.revisit(dt.date(2026, 11, 23), directory=tmp_path, symbols=["AAA"], delay=0, opener=lambda req, timeout=0: Resp(listing(orig, rev)))
    assert again["new_rows"] == 0 and len(list((tmp_path / "_versions").glob("AAA.*.json.gz"))) == 1          # an unchanged list adds no row and no new vintage


def test_the_revisit_is_bounded_recent_issuers_first_and_a_slow_sweep_for_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(NS.time, "sleep", lambda s: None)
    recent = {f"R{k}": [row(seq=f"r{k}", qe="30-SEP-2026", symbol=f"R{k}")] for k in range(5)}
    old = {f"O{k}": [row(seq=f"o{k}", qe="30-SEP-2025", symbol=f"O{k}", broadcast_Date="30-Oct-2025 21:32:55")] for k in range(4)}
    fetched = {**{s: f"2026-11-0{k + 1}T00:00:00Z" for k, s in enumerate(recent)}, **{s: f"2026-10-0{k + 1}T00:00:00Z" for k, s in enumerate(old)}}
    _seed(tmp_path, {**recent, **old}, fetched)
    seen = []
    out = NS.revisit(dt.date(2026, 11, 22), directory=tmp_path, symbols=[*recent, *old], recent_cap=2, sweep_cap=1, delay=0,
                     opener=lambda req, timeout=0: (seen.append(req.full_url.split("symbol=")[1]), Resp(listing(row(seq="z"))))[1])
    assert seen == ["R0", "R1", "O0"] and out["polled"] == 3                              # the two least recently polled recent issuers, then the least recently polled other one
    assert NS.revisit(dt.date(2026, 11, 22), directory=tmp_path, symbols=[], delay=0) == {"polled": 0, "stopped": None, "fetched": 0, "new_rows": 0}
