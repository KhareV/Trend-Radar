from __future__ import annotations

import datetime as dt
import gzip
import json
from types import SimpleNamespace

import numpy as np

from app.forecast import announce as AN

DATES = tuple((dt.date(2024, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(0, 400) if (dt.date(2024, 1, 1) + dt.timedelta(days=i)).weekday() < 5)


def _t(s: str) -> dt.datetime:
    return dt.datetime.strptime(s, "%d-%b-%Y %H:%M:%S")


def test_session_assignment_is_conservative():
    d = DATES
    mon = d.index("2024-01-08")
    assert AN.assign_session(_t("08-Jan-2024 10:00:00"), d) == mon          # during the session
    assert AN.assign_session(_t("08-Jan-2024 15:29:59"), d) == mon          # one second before the close
    assert AN.assign_session(_t("08-Jan-2024 15:30:00"), d) == mon + 1      # exactly 15:30:00 is also a legacy placeholder: treated as after the close
    assert AN.assign_session(_t("08-Jan-2024 15:30:01"), d) == mon + 1      # after the close
    assert AN.assign_session(_t("08-Jan-2024 00:00:00"), d) == mon + 1      # date-only stamp: treated as after the close
    assert AN.assign_session(_t("06-Jan-2024 11:00:00"), d) == mon          # Saturday: next session
    assert AN.assign_session(_t("31-Dec-2030 11:00:00"), d) is None


def test_known_time_takes_the_later_stamp_and_survives_a_missing_one():
    assert AN.known_time({"an_dt": "08-Jan-2024 10:00:00", "exchdisstime": "08-Jan-2024 16:00:00"}) == _t("08-Jan-2024 16:00:00")
    assert AN.known_time({"an_dt": "08-Jan-2024 10:00:00", "exchdisstime": "-"}) == _t("08-Jan-2024 10:00:00")
    assert AN.known_time({"an_dt": None, "exchdisstime": "-"}) is None


def test_tags_follow_the_registered_rules():
    assert AN.tag("Outcome of Board Meeting", "") == {"RESULTS"}
    assert "NEG_LEXICON" in AN.tag("Updates", "Credit rating downgraded by agency")
    assert {"CREDIT_RATING", "NEG_LEXICON"} <= AN.tag("Credit Rating", "downgrade of long term rating")
    assert AN.tag("Loss of Share Certificates", "") == frozenset()
    assert "POS_LEXICON" in AN.tag("Press Release", "company bagging new order worth 100 cr")


def test_load_events_reads_files_and_skips_unknown_symbols(tmp_path):
    rows = [{"an_dt": "08-Jan-2024 16:00:00", "exchdisstime": "-", "desc": "Outcome of Board Meeting", "attchmntText": "results"}, {"an_dt": "bad", "exchdisstime": "-", "desc": "x", "attchmntText": ""}]
    (tmp_path / "AAA.json.gz").write_bytes(gzip.compress(json.dumps(rows).encode()))
    ev = AN.load_events(tmp_path, ("AAA.NS", "BBB.NS"), DATES)
    assert ev == [(0, DATES.index("2024-01-08") + 1, frozenset({"RESULTS"}))]


def _panel(seed=0, N=6, D=len(DATES)):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal((N, D)), axis=1))
    b = 1000 * np.exp(np.cumsum(0.005 * rng.standard_normal(D)))
    return SimpleNamespace(close=c, bench=b)


def test_features_are_causal_and_not_vacuous():
    p = _panel()
    cut = 150
    events = [(0, 40, frozenset({"RESULTS", "POS_LEXICON"})), (0, 100, frozenset({"RESULTS", "NEG_LEXICON"})), (1, 120, frozenset({"MGMT_CHANGE"})), (2, 148, frozenset({"RESULTS"})),
              (1, cut + 3, frozenset({"RESULTS", "NEG_LEXICON"})), (3, cut + 1, frozenset({"MGMT_CHANGE"})), (4, 20, frozenset())]
    base = AN.compute(p, events)
    c2, b2 = p.close.copy(), p.bench.copy()
    c2[:, cut + 1:] = 3.0
    b2[cut + 1:] = 9.0
    pois = AN.compute(SimpleNamespace(close=c2, bench=b2), [e for e in events if e[1] <= cut] + [(5, cut + 2, frozenset({"RESULTS"}))])
    for k in AN.NEW_FEATURES:
        a, b = base[k][:, : cut + 1], pois[k][:, : cut + 1]
        assert np.array_equal(np.isnan(a), np.isnan(b)) and np.allclose(a[np.isfinite(a)], b[np.isfinite(b)]), k
    assert base["neg21"][0, 100] == 1 and base["neg21"][0, 122] == 0 and base["mgmt63"][1, 130] == 1
    assert np.isfinite(base["res_ret2"][0, 100]) and np.isnan(base["res_ret2"][0, 125]) and np.isfinite(base["res_ret2"][0, 120])
    # the reaction at the event session uses only close(e), the next session adds close(e+1)
    e = 100
    assert np.isclose(base["res_ret2"][0, e], (p.close[0, e] / p.close[0, e - 1] - 1) - (p.bench[e] / p.bench[e - 1] - 1))
    assert np.isclose(base["res_ret2"][0, e + 3], (p.close[0, e + 1] / p.close[0, e - 1] - 1) - (p.bench[e + 1] / p.bench[e - 1] - 1))
    assert base["ann_cnt21"][4, 20] == np.log1p(1)


def test_store_reader_matches_the_file_reader_and_honours_the_retrieval_cutoff(tmp_path):
    from app.forecast import announce_store as AS
    rows = [{"symbol": "AAA", "seq_id": "1", "an_dt": "08-Jan-2024 16:00:00", "exchdisstime": "-", "desc": "Outcome of Board Meeting", "attchmntText": "results"},
            {"symbol": "AAA", "seq_id": "2", "an_dt": "09-Jan-2024 11:00:00", "exchdisstime": "-", "desc": "Updates", "attchmntText": "default on payment"}]
    (tmp_path / "AAA.json.gz").write_bytes(gzip.compress(json.dumps(rows).encode()))
    store = AS.Store(tmp_path / "store")
    store.ingest(rows[:1], "2024-01-08T11:00:00Z", "a")
    store.ingest(rows[1:], "2024-01-20T11:00:00Z", "b")                       # retrieved long after its own time stamp
    full = AN.load_events_from_store(store, ("AAA.NS", "BBB.NS"), DATES)
    assert full == AN.load_events(tmp_path, ("AAA.NS", "BBB.NS"), DATES)
    early = AN.load_events_from_store(store, ("AAA.NS",), DATES, retrieved_until="2024-01-10T00:00:00Z")
    assert early == [(0, DATES.index("2024-01-08") + 1, frozenset({"RESULTS"}))]          # the late-retrieved record is not usable yet


def test_timestamp_quality_and_the_single_stamp_delay_sensitivity(tmp_path):
    assert AN.known_time_quality({"an_dt": "08-Jan-2024 10:00:00", "exchdisstime": "08-Jan-2024 10:00:05"})[1] == "BOTH"
    assert AN.known_time_quality({"an_dt": "08-Jan-2024 10:00:00", "exchdisstime": "-"}) == (_t("08-Jan-2024 10:00:00"), "AN_ONLY")
    assert AN.known_time_quality({"an_dt": None, "exchdisstime": "-"}) == (None, "NONE")
    both = {"an_dt": "08-Jan-2024 10:00:00", "exchdisstime": "08-Jan-2024 10:00:05", "desc": "Outcome of Board Meeting", "attchmntText": "results"}
    single = {"an_dt": "09-Jan-2024 10:00:00", "exchdisstime": "-", "desc": "Outcome of Board Meeting", "attchmntText": "results"}
    (tmp_path / "AAA.json.gz").write_bytes(gzip.compress(json.dumps([both, single]).encode()))
    base = AN.load_events(tmp_path, ("AAA.NS",), DATES)
    delayed = AN.load_events(tmp_path, ("AAA.NS",), DATES, single_stamp_delay=1)
    assert [s for _, s, _ in base] == [DATES.index("2024-01-08"), DATES.index("2024-01-09")]
    assert [s for _, s, _ in delayed] == [DATES.index("2024-01-08"), DATES.index("2024-01-09") + 1]   # only the single-stamp record is delayed
